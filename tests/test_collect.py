import threading
import time
from datetime import UTC, date, datetime, timedelta
from email.utils import format_datetime

import httpx
import psycopg
import pytest
from google.transit import gtfs_realtime_pb2
from test_load_gtfs import gtfs

from bustracker import collect, db
from bustracker.operators import Operator

NOW = int(time.time()) - 30
GOOD = Operator("good", "", "", "https://good/static", "https://good/live", 0.05)
BAD = Operator("bad", "", "", "https://bad/static", "https://bad/live", 0.05)


@pytest.fixture(autouse=True)
def database(conn, pg_url, monkeypatch):
    monkeypatch.setattr(db, "DATABASE_URL", pg_url)


def bus(id="bus1", lat=26.2, lon=127.7, timestamp=NOW, entity_id="e", **trip):
    e = gtfs_realtime_pb2.FeedEntity(id=entity_id)
    e.vehicle.vehicle.id = id
    e.vehicle.position.latitude = lat
    e.vehicle.position.longitude = lon
    e.vehicle.timestamp = timestamp
    if trip:
        e.vehicle.trip.MergeFrom(gtfs_realtime_pb2.TripDescriptor(**trip))
    return e


def message(*entities) -> bytes:
    feed = gtfs_realtime_pb2.FeedMessage(entity=entities)
    feed.header.gtfs_realtime_version = "2.0"
    feed.header.timestamp = NOW + 1
    return feed.SerializeToString()


def client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def poll(*entities):
    response = httpx.Response(200, content=message(*entities))
    collect.store(*collect.fetch(client(lambda _: response), GOOD)[:2])


def rows(conn, sql):
    conn.rollback()  # a fresh snapshot
    return conn.execute(sql).fetchall()


def test_duplicate_position_is_stored_once(conn):
    poll(bus(entity_id="1"))
    poll(bus(entity_id="2"))
    poll(bus(timestamp=NOW + 15))
    assert rows(conn, "select count(*) from raw.vehicle_positions") == [(2,)]
    assert (
        rows(conn, "select ok, http_status, vehicles from raw.feed_polls") == [(True, 200, 1)] * 3
    )


def test_trip_is_optional(conn):
    poll(
        bus("a"),
        bus("b", trip_id="t1"),
        bus("c", trip_id="t2", start_date="20261215", route_id="r"),
    )
    assert rows(
        conn,
        "select vehicle_id, trip_id, start_date, route_id from raw.vehicle_positions order by 1",
    ) == [("a", None, None, None), ("b", "t1", None, None), ("c", "t2", date(2026, 12, 15), "r")]


def test_bad_entities_are_skipped(conn):
    no_position = gtfs_realtime_pb2.FeedEntity(id="x")
    no_position.vehicle.vehicle.id = "x"
    poll(
        bus("zero", lat=0, lon=0),
        bus("tokyo", lat=35.6, lon=139.7),
        bus("future", timestamp=NOW + 86400),
        bus("milliseconds", timestamp=NOW * 1000),
        no_position,
        bus("no time", timestamp=0),
        bus("", entity_id="entity"),
    )
    assert rows(
        conn,
        "select vehicle_id, extract(epoch from observed_at)::int from raw.vehicle_positions order by 1",
    ) == [("entity", NOW), ("no time", NOW + 1)]


def test_no_vehicles_is_ok(conn):
    poll()
    assert rows(conn, "select ok, vehicles, error from raw.feed_polls") == [(True, 0, None)]


LIMIT = b'{"message":"API rate limit exceeded"}'


@pytest.mark.parametrize(
    ("response", "pause"),
    [
        (httpx.Response(429, content=LIMIT, headers={"retry-after": "7"}), 7),
        (httpx.Response(429), 60),
        (httpx.Response(200, content=LIMIT), 60),
        (httpx.Response(500), 0),
        (httpx.Response(200, content=b""), 0),
        (httpx.Response(200, content=b"<html>"), 0),
    ],
)
def test_failed_poll_is_recorded(conn, response, pause):
    row, positions, wait = collect.fetch(client(lambda _: response), GOOD)
    collect.store(row, positions)
    assert wait == pause
    [(ok, status, vehicles, error)] = rows(
        conn, "select ok, http_status, vehicles, error from raw.feed_polls"
    )
    assert (ok, status, vehicles) == (False, response.status_code, None)
    assert error


def test_retry_after_date():
    later = format_datetime(datetime.now(UTC) + timedelta(seconds=100), usegmt=True)
    assert 95 < collect.retry_after(later) <= 100


def run_until(done, *ops, handler):
    stop = threading.Event()
    threads = [threading.Thread(target=collect.run, args=(op, client(handler), stop)) for op in ops]
    for t in threads:
        t.start()
    deadline = time.monotonic() + 10
    while not done() and time.monotonic() < deadline:
        time.sleep(0.05)
    stop.set()
    for t in threads:
        t.join(5)
        assert not t.is_alive()
    assert done()


def test_one_feed_failing_does_not_stop_another(conn):
    def handler(request):
        if request.url.host == "bad":
            raise httpx.ConnectError("down")
        if request.url.path == "/static":
            return httpx.Response(200, content=gtfs())
        return httpx.Response(200, content=message(bus(trip_id="t1")))

    def done():
        counts = dict(rows(conn, "select operator, count(*) from raw.feed_polls group by 1"))
        return counts.get("good", 0) >= 3 and counts.get("bad", 0) >= 3

    run_until(done, BAD, GOOD, handler=handler)
    assert rows(conn, "select distinct operator, ok from raw.feed_polls order by 1") == [
        ("bad", False),
        ("good", True),
    ]
    assert rows(
        conn,
        "select p.operator, f.operator from raw.vehicle_positions p join raw.gtfs_feeds f using (feed_id)",
    ) == [("good", "good")]


def test_polls_wait_for_the_database(conn, monkeypatch):
    attempts = []

    def flaky():
        attempts.append(1)
        if len(attempts) <= 4:  # the timetable check and the first three polls
            raise psycopg.OperationalError("the database system is shutting down")
        return db.connect()

    monkeypatch.setattr(collect, "connect", flaky)
    monkeypatch.setattr("bustracker.load_gtfs.connect", flaky)
    served = []

    def handler(request):
        if request.url.path == "/static":
            return httpx.Response(200, content=gtfs())
        served.append(1)
        return httpx.Response(200, content=message(bus(timestamp=NOW - 100 + len(served))))

    run_until(
        lambda: rows(conn, "select count(*) from raw.feed_polls")[0][0] >= 4, GOOD, handler=handler
    )
    assert rows(conn, "select count(*) from raw.vehicle_positions") == [(len(served),)]


def test_rows_the_database_refuses_do_not_block_later_polls(conn):
    good = collect.parse("good", None, message(bus()), datetime.now(UTC))
    pending = collect.deque()
    for seconds, positions in enumerate([[good[0] | {"stop_sequence": 2**31}], good]):
        row = {"operator": "good", "polled_at": datetime.fromtimestamp(NOW + seconds, UTC)}
        row |= {"ok": True, "http_status": 200, "vehicles": 1, "error": None}
        pending.append((row, positions))
    collect.flush(pending)
    assert rows(conn, "select ok from raw.feed_polls order by polled_at") == [(False,), (True,)]
    assert rows(conn, "select count(*) from raw.vehicle_positions") == [(1,)]
