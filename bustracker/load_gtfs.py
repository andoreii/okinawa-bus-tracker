import csv
import hashlib
import io
import logging
import sys
import time
import zipfile
from collections import defaultdict
from datetime import datetime, timedelta
from itertools import pairwise

import httpx
import psycopg

from bustracker.db import connect, migrate
from bustracker.operators import OPERATORS, Operator

log = logging.getLogger(__name__)

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
FILES = [
    "routes",
    "stops",
    "trips",
    "stop_times",
    "shapes",
    "calendar",
    "calendar_dates",
    "translations",
    "frequencies",
]


def read(z: zipfile.ZipFile, name: str) -> list[dict]:
    if name not in z.namelist():
        return []
    with z.open(name) as f:
        rows = csv.DictReader(io.TextIOWrapper(f, "utf-8-sig", newline=""))
        return [{k: v or None for k, v in row.items()} for row in rows]


def seconds(text: str | None) -> int | None:
    if not text:
        return None
    h, m, s = text.split(":")
    return int(h) * 3600 + int(m) * 60 + int(s)


def day(text: str):
    return datetime.strptime(text, "%Y%m%d").date()


def service_dates(calendar: list[dict], exceptions: list[dict]) -> set[tuple]:
    dates = set()
    for r in calendar:
        d, end = day(r["start_date"]), day(r["end_date"])
        while d <= end:
            if r[WEEKDAYS[d.weekday()]] == "1":
                dates.add((r["service_id"], d))
            d += timedelta(days=1)
    for r in exceptions:
        change = dates.add if r["exception_type"] == "1" else dates.discard
        change((r["service_id"], day(r["date"])))
    return dates


def english_stop_names(translations: list[dict]) -> dict[str, str]:
    """English names keyed by stop_id or by Japanese name, whichever the file uses."""
    names = {}
    for r in translations:
        if "trans_id" in r:  # layout before 2020
            key, lang = r["trans_id"], r["lang"]
        elif (r["table_name"], r["field_name"]) == ("stops", "stop_name"):
            key, lang = r.get("record_id") or r.get("field_value"), r["language"]
        else:
            continue
        if key and r["translation"] and (lang or "").lower().split("-")[0] == "en":
            names[key] = r["translation"]
    return names


def stop_times(rows: list[dict]):
    """Untimed stops get evenly spaced times between their timed neighbours.

    GTFS requires a time at both ends of a trip; untimed stops outside them are dropped.
    """
    trips = defaultdict(list)
    for r in rows:
        trips[r["trip_id"]].append(r)
    for trip_id, stops in trips.items():
        stops.sort(key=lambda r: int(r["stop_sequence"]))
        times = []
        for r in stops:
            arrival, departure = seconds(r["arrival_time"]), seconds(r["departure_time"])
            times.append(
                (
                    departure if arrival is None else arrival,
                    arrival if departure is None else departure,
                )
            )
        timed = [i for i, t in enumerate(times) if t[0] is not None]
        for a, b in pairwise(timed):
            start, end = times[a][1], times[b][0]
            for i in range(a + 1, b):
                times[i] = (round(start + (end - start) * (i - a) / (b - a)),) * 2
        for r, (arrival, departure) in zip(stops, times):
            if arrival is not None:
                pickup = r.get("pickup_type") != "1"
                yield trip_id, r["stop_sequence"], r["stop_id"], arrival, departure, pickup


def load(conn: psycopg.Connection, operator: str, data: bytes) -> int:
    """Store a timetable zip unless this exact file is already stored. Returns its feed_id."""
    sha = hashlib.sha256(data).hexdigest()
    with conn.transaction():
        known = conn.execute(
            "select feed_id from raw.gtfs_feeds where operator = %s and sha256 = %s",
            (operator, sha),
        ).fetchone()
        if known:
            return known[0]

        with zipfile.ZipFile(io.BytesIO(data)) as z:
            tables = {name: read(z, f"{name}.txt") for name in FILES}
        # A half-written file must not replace a good timetable.
        for name in ("routes", "stops", "trips", "stop_times"):
            if not tables[name]:
                raise ValueError(f"{operator}: {name}.txt is missing or empty")
        if tables["frequencies"]:
            log.warning("%s: frequencies.txt has rows, they are not supported", operator)

        feed_id = conn.execute(
            "insert into raw.gtfs_feeds (operator, sha256) values (%s, %s) returning feed_id",
            (operator, sha),
        ).fetchone()[0]

        def copy(table, columns, rows):
            sql = f"copy raw.{table} (feed_id, {columns}) from stdin"
            with conn.cursor() as cur, cur.copy(sql) as out:
                for row in rows:
                    out.write_row((feed_id, *row))

        copy(
            "gtfs_routes",
            "route_id, short_name, long_name, color",
            (
                (
                    r["route_id"],
                    r.get("route_short_name"),
                    r.get("route_long_name"),
                    r.get("route_color"),
                )
                for r in tables["routes"]
            ),
        )
        english = english_stop_names(tables["translations"])
        copy(
            "gtfs_stops",
            "stop_id, name_ja, name_en, lat, lon",
            (
                (
                    r["stop_id"],
                    r["stop_name"],
                    english.get(r["stop_id"]) or english.get(r["stop_name"]),
                    r["stop_lat"],
                    r["stop_lon"],
                )
                for r in tables["stops"]
                if r["stop_name"] and r["stop_lat"]  # optional for station entrances and nodes
            ),
        )
        copy(
            "gtfs_trips",
            "trip_id, route_id, service_id, headsign, direction_id, shape_id",
            (
                (
                    r["trip_id"],
                    r["route_id"],
                    r["service_id"],
                    r.get("trip_headsign"),
                    r.get("direction_id"),
                    r.get("shape_id"),
                )
                for r in tables["trips"]
            ),
        )
        copy(
            "gtfs_stop_times",
            "trip_id, stop_sequence, stop_id, arrival_s, departure_s, pickup",
            stop_times(tables["stop_times"]),
        )
        copy(
            "gtfs_shapes",
            "shape_id, sequence, lat, lon",
            (
                (r["shape_id"], r["shape_pt_sequence"], r["shape_pt_lat"], r["shape_pt_lon"])
                for r in tables["shapes"]
            ),
        )
        copy(
            "gtfs_service_dates",
            "service_id, service_date",
            service_dates(tables["calendar"], tables["calendar_dates"]),
        )
    log.info("%s: loaded timetable %s as feed %s", operator, sha[:12], feed_id)
    return feed_id


def refresh(client: httpx.Client, op: Operator) -> int:
    r = client.get(op.gtfs_url, timeout=60, follow_redirects=True)
    r.raise_for_status()
    with connect() as conn:
        return load(conn, op.id, r.content)


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    with connect() as conn:
        migrate(conn)
    failed = 0
    with httpx.Client() as client:
        for op in OPERATORS.values():
            try:
                log.info("%s: current feed is %s", op.id, refresh(client, op))
            except Exception:
                log.exception("%s: timetable not loaded", op.id)
                failed = 1
            time.sleep(1)  # most files come from one rate-limited host
    return failed


if __name__ == "__main__":
    sys.exit(main())
