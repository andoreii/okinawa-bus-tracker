import argparse
import logging
import signal
import threading
import time
from collections import deque
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime

import httpx
import psycopg
from google.transit import gtfs_realtime_pb2

from bustracker.db import connect, migrate
from bustracker.load_gtfs import day, refresh
from bustracker.operators import OPERATORS, Operator

log = logging.getLogger(__name__)

TIMETABLE_CHECK_S = 24 * 3600
TIMETABLE_RETRY_S = 600
RATE_LIMIT_PAUSE_S = 60

# Until this process has checked the timetable itself, use the newest stored one.
INSERT_POSITION = """
insert into raw.vehicle_positions
    (operator, vehicle_id, observed_at, fetched_at, feed_id, trip_id, start_date, route_id,
     lat, lon, bearing, stop_sequence)
values
    (%(operator)s, %(vehicle_id)s, %(observed_at)s, %(fetched_at)s,
     coalesce(%(feed_id)s, (select feed_id from raw.gtfs_feeds where operator = %(operator)s
                            order by loaded_at desc limit 1)),
     %(trip_id)s, %(start_date)s, %(route_id)s, %(lat)s, %(lon)s, %(bearing)s, %(stop_sequence)s)
on conflict do nothing
"""
INSERT_POLL = """
insert into raw.feed_polls (operator, polled_at, ok, http_status, vehicles, error)
values (%(operator)s, %(polled_at)s, %(ok)s, %(http_status)s, %(vehicles)s, %(error)s)
on conflict do nothing
"""


def parse(operator: str, feed_id: int | None, body: bytes, now: datetime) -> list[dict]:
    feed = gtfs_realtime_pb2.FeedMessage()
    feed.ParseFromString(body)
    if not feed.HasField("header"):  # an empty body parses without an error
        raise ValueError("feed has no header")
    latest = (now + timedelta(minutes=5)).timestamp()
    positions = []
    for entity in feed.entity:
        v = entity.vehicle
        p = v.position
        timestamp = v.timestamp or feed.header.timestamp
        vehicle_id = v.vehicle.id or entity.id
        if not (
            vehicle_id
            and v.HasField("position")
            and 24 <= p.latitude <= 28
            and 122.5 <= p.longitude <= 131.5
            and 0 < timestamp <= latest
        ):
            log.debug("%s: skipped entity %s", operator, entity.id)
            continue
        try:
            start_date = day(v.trip.start_date)
        except ValueError:
            start_date = None
        positions.append(
            {
                "operator": operator,
                "vehicle_id": vehicle_id,
                "observed_at": datetime.fromtimestamp(timestamp, UTC),
                "fetched_at": now,
                "feed_id": feed_id,
                "trip_id": v.trip.trip_id or None,
                "start_date": start_date,
                "route_id": v.trip.route_id or None,
                "lat": p.latitude,
                "lon": p.longitude,
                "bearing": p.bearing if p.HasField("bearing") else None,
                "stop_sequence": v.current_stop_sequence
                if v.HasField("current_stop_sequence")
                else None,
            }
        )
    return positions


def retry_after(value: str | None) -> float:
    """The header holds either seconds or a date."""
    try:
        if value and value.isdigit():
            seconds = int(value)
        else:
            seconds = (parsedate_to_datetime(value) - datetime.now(UTC)).total_seconds()
    except (TypeError, ValueError):
        return RATE_LIMIT_PAUSE_S
    return min(max(0, seconds), TIMETABLE_CHECK_S)


def fetch(
    client: httpx.Client, op: Operator, feed_id: int | None = None
) -> tuple[dict, list[dict], float]:
    """Returns the poll row, the positions and how long the server asked us to stay away."""
    now = datetime.now(UTC)
    status = error = None
    positions, pause = [], 0
    try:
        r = client.get(op.live_url)
        status = r.status_code
        # OTTOP also sends its rate limit message with status 200.
        if status == 429 or (r.content.startswith(b"{") and b"rate limit" in r.content):
            pause = retry_after(r.headers.get("retry-after"))
            raise ValueError(f"rate limited, pausing {pause:.0f} s")
        r.raise_for_status()
        positions = parse(op.id, feed_id, r.content, now)
    except Exception as e:  # noqa: BLE001 - whatever a feed does, the poll is recorded
        error = f"{type(e).__name__}: {e}"
        log.warning("%s: poll failed: %s", op.id, error)
    poll = {
        "operator": op.id,
        "polled_at": now,
        "ok": error is None,
        "http_status": status,
        "vehicles": None if error else len(positions),
        "error": error,
    }
    return poll, positions, pause


def store(poll: dict, positions: list[dict]) -> None:
    new = 0
    with connect() as conn, conn.cursor() as cur:
        if positions:
            cur.executemany(INSERT_POSITION, positions)
            new = cur.rowcount
        cur.execute(INSERT_POLL, poll)
    if poll["ok"]:
        log.info("%s: %d vehicles, %d new positions", poll["operator"], len(positions), new)


def flush(pending: deque) -> None:
    """Store waiting polls, oldest first. They stay queued while the database is away."""
    while pending:
        poll, positions = pending[0]
        try:
            store(poll, positions)
        except psycopg.OperationalError as e:
            log.warning(
                "%s: database away, %d polls waiting: %s", poll["operator"], len(pending), e
            )
            return
        except Exception as e:
            log.exception("%s: poll could not be stored", poll["operator"])
            if positions:  # keep the failure on record, without the rows the database refused
                error = f"{type(e).__name__}: {e}"
                pending[0] = (poll | {"ok": False, "vehicles": None, "error": error}, [])
                continue
        pending.popleft()


def run(op: Operator, client: httpx.Client, stop: threading.Event, offset: float = 0) -> None:
    """Keep one operator's timetable and positions up to date until stopped."""
    start = time.monotonic() + offset
    next_check = feed_id = None
    pending = deque(maxlen=1000)  # about four hours of polls at 15 s
    stop.wait(offset)
    while not stop.is_set():
        if next_check is None or time.monotonic() >= next_check:
            try:
                feed_id = refresh(client, op)
                next_check = time.monotonic() + TIMETABLE_CHECK_S
            except Exception:
                log.exception("%s: timetable check failed", op.id)
                next_check = time.monotonic() + TIMETABLE_RETRY_S
        pause = 0
        if op.live_url:
            poll, positions, pause = fetch(client, op, feed_id)
            pending.append((poll, positions))
            flush(pending)
        # Waiting for the next multiple of poll_s keeps the operators' offsets apart.
        stop.wait(max(pause, op.poll_s - (time.monotonic() - start) % op.poll_s))
    if pending:
        log.error("%s: stopped with %d polls not stored", op.id, len(pending))


def main() -> None:
    parser = argparse.ArgumentParser(description="Collect bus positions.")
    parser.add_argument("--once", action="store_true", help="poll each feed once and exit")
    once = parser.parse_args().once
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)

    with httpx.Client(timeout=10, follow_redirects=True) as client:
        if once:
            with connect() as conn:
                migrate(conn)
            for op in OPERATORS.values():
                if op.live_url:
                    store(*fetch(client, op)[:2])
                    time.sleep(1)
            return

        stop = threading.Event()
        for sig in (signal.SIGINT, signal.SIGTERM):
            signal.signal(sig, lambda *_: stop.set())
        while not stop.is_set():
            try:
                with connect() as conn:
                    migrate(conn)
                break
            except psycopg.OperationalError as e:
                log.warning("waiting for the database: %s", e)
                time.sleep(5)
        threads = [
            threading.Thread(target=run, args=(op, client, stop, 2.5 * i))
            for i, op in enumerate(OPERATORS.values())
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
    log.info("stopped")


if __name__ == "__main__":
    main()
