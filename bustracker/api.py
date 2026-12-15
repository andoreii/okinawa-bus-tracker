import json
import math
import re
import threading
import time
from collections import Counter, defaultdict
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from datetime import time as clock_time
from functools import lru_cache
from itertools import groupby
from operator import itemgetter
from pathlib import Path
from types import SimpleNamespace

import psycopg
from fastapi import FastAPI, HTTPException, Response
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from psycopg.rows import dict_row
from psycopg.types.numeric import FloatLoader
from psycopg_pool import ConnectionPool

from bustracker import db, osm_stops, schedule
from bustracker.operators import OPERATORS
from bustracker.schedule import JST

LIVE_S = 120
STALE_S = 3600
POLL_TIMEOUT_S = 180
CACHE_S = 5
SAME_STOP_M = 60
SAME_POLE_M = 10  # more would mix in the stop across the road
DEPARTURES = 10
DEPARTURE_DAYS = 7
WEB = Path(__file__).parent.parent / "web"


@asynccontextmanager
async def lifespan(app: FastAPI):
    global pool
    with ConnectionPool(
        db.DATABASE_URL,
        open=False,
        timeout=3,
        check=ConnectionPool.check_connection,
        # JSON would turn a Decimal into a string.
        configure=lambda conn: conn.adapters.register_loader("numeric", FloatLoader),
    ) as pool:
        yield


app = FastAPI(title="Okinawa bus tracker", lifespan=lifespan)
app.add_middleware(GZipMiddleware)
pool: ConnectionPool


@app.exception_handler(psycopg.OperationalError)
def database_down(request, error):
    return JSONResponse({"ok": False, "error": "database unavailable"}, 503)


def rows(sql: str, *params) -> list[dict]:
    with pool.connection() as conn:
        return conn.cursor(row_factory=dict_row).execute(sql, params).fetchall()


def iso(moment: datetime | None) -> str | None:
    return moment and moment.astimezone(JST).isoformat(timespec="seconds")


def newest_feeds() -> dict[str, int]:
    found = rows("select operator, max(feed_id) as feed_id from raw.gtfs_feeds group by operator")
    return {row["operator"]: row["feed_id"] for row in found}


# A timetable never changes within a feed_id, so it is read once and kept.
@lru_cache(maxsize=64)
def load_feed(feed_id: int) -> SimpleNamespace:
    routes = {
        r["route_id"]: {
            "id": r["route_id"],
            "short_name": r["short_name"],
            "long_name": r["long_name"],
            "color": css_color(r["color"]),
        }
        for r in rows("select * from raw.gtfs_routes where feed_id = %s", feed_id)
    }
    stops = {
        r["stop_id"]: r for r in rows("select * from raw.gtfs_stops where feed_id = %s", feed_id)
    }
    shapes = defaultdict(list)
    for r in rows(
        "select shape_id, lat, lon from raw.gtfs_shapes where feed_id = %s"
        " order by shape_id, sequence",
        feed_id,
    ):
        shapes[r["shape_id"]].append((r["lat"], r["lon"]))
    trips = {
        r["trip_id"]: r for r in rows("select * from raw.gtfs_trips where feed_id = %s", feed_id)
    }
    times = rows(
        "select trip_id, stop_sequence, stop_id, arrival_s, departure_s, pickup"
        " from raw.gtfs_stop_times"
        " where feed_id = %s order by trip_id, stop_sequence",
        feed_id,
    )
    services = defaultdict(list)
    boardings = defaultdict(list)
    for trip_id, group in groupby(times, itemgetter("trip_id")):
        calls = [call for call in group if call["stop_id"] in stops]
        if trip_id not in trips or len(calls) < 2:
            trips.pop(trip_id, None)
            continue
        trip = trips[trip_id]
        trip["sequences"] = [call["stop_sequence"] for call in calls]
        trip["stop_ids"] = tuple(call["stop_id"] for call in calls)
        trip["times"] = [(call["arrival_s"], call["departure_s"]) for call in calls]
        services[trip["service_id"]].append(trip)
        for call in calls[:-1]:
            if call["pickup"]:
                boardings[call["stop_id"]].append((trip, call["departure_s"]))
    dates = defaultdict(list)
    for r in rows(
        "select service_date, service_id from raw.gtfs_service_dates where feed_id = %s", feed_id
    ):
        dates[r["service_date"]].append(r["service_id"])
    return SimpleNamespace(
        routes=routes,
        stops=stops,
        shapes=shapes,
        trips={trip_id: trip for trip_id, trip in trips.items() if "times" in trip},
        services=services,
        boardings=boardings,
        dates=dates,
        lines={},
    )


def css_color(color: str | None) -> str | None:
    digits = (color or "").removeprefix("#")
    return f"#{digits}" if re.fullmatch("[0-9a-fA-F]{6}", digits) else None


def trip_line(feed, trip) -> tuple:
    """The trip's line, metres along it per point, and metres along it per stop."""
    key = trip["shape_id"], trip["stop_ids"]
    if key not in feed.lines:
        stops = [(feed.stops[s]["lat"], feed.stops[s]["lon"]) for s in trip["stop_ids"]]
        line = [point for point, _ in groupby(feed.shapes.get(trip["shape_id"], []))]
        if len(line) < 2:
            marks = schedule.measure(stops)
            feed.lines[key] = stops, marks, marks
        else:
            marks = schedule.measure(line)
            feed.lines[key] = line, marks, schedule.match_stops(line, marks, stops)
    return feed.lines[key]


def running_trips(feed, now: datetime) -> list[tuple[dict, float]]:
    """Every trip on the road now, with the current time in its own service seconds."""
    return [
        (trip, t)
        for day in schedule.service_days(now)
        for t in [schedule.service_seconds(now, day)]
        for service_id in feed.dates.get(day, [])
        for trip in feed.services.get(service_id, [])
        if trip["times"][0][0] <= t <= trip["times"][-1][0]
    ]


def call_at(feed, trip, i: int) -> dict:
    stop = feed.stops[trip["stop_ids"][i]]
    return {
        "name_ja": stop["name_ja"],
        "name_en": stop["name_en"],
        "scheduled": schedule.hhmm(trip["times"][i][0]),
    }


def scheduled_vehicle(operator: str, feed, trip, t: float) -> dict:
    line, marks, stop_marks = trip_line(feed, trip)
    along = schedule.distance_at(trip["times"], stop_marks, t)
    (lat, lon), bearing = schedule.point_at(line, marks, along)
    upcoming = (i for i, (arrival, _) in enumerate(trip["times"]) if arrival > t)
    i = next(upcoming, None)
    return {
        "key": f"{operator}:trip:{trip['trip_id']}",
        "operator": operator,
        "state": "scheduled",
        "lat": round(lat, 6),
        "lon": round(lon, 6),
        "bearing": bearing and round(bearing, 1),
        "route": feed.routes.get(trip["route_id"]),
        "trip_id": trip["trip_id"],
        "headsign": trip["headsign"],
        "observed_at": None,
        "age_s": None,
        "delay_s": None,
        "next_stop": None if i is None else call_at(feed, trip, i),
    }


def observed_vehicle(row: dict, now: datetime) -> dict:
    feed = row["feed_id"] and load_feed(row["feed_id"])
    trip = feed and feed.trips.get(row["trip_id"])
    route_id = trip["route_id"] if trip else row["route_id"]
    age = max(0, int((now - row["observed_at"]).total_seconds()))
    delay = next_stop = None
    if trip and age <= LIVE_S:
        line, marks, stop_marks = trip_line(feed, trip)
        times = trip["times"]
        day = row["start_date"] or schedule.service_day(
            row["observed_at"], times[0][0], times[-1][1]
        )
        t = schedule.service_seconds(row["observed_at"], day)
        along = schedule.locate(line, marks, times, stop_marks, (row["lat"], row["lon"]), t)
        if along is not None:
            delay = schedule.delay(times, stop_marks, along, t)
            i = next((i for i, mark in enumerate(stop_marks) if mark > along), None)
            next_stop = None if i is None else call_at(feed, trip, i)
    return {
        "key": f"{row['operator']}:bus:{row['vehicle_id']}",
        "operator": row["operator"],
        "state": "live" if age <= LIVE_S else "stale",
        "lat": row["lat"],
        "lon": row["lon"],
        "bearing": row["bearing"] and round(row["bearing"], 1),
        "route": feed.routes.get(route_id) if feed else None,
        "trip_id": row["trip_id"],
        "headsign": trip["headsign"] if trip else None,
        "observed_at": iso(row["observed_at"]),
        "age_s": age,
        "delay_s": delay,
        "next_stop": next_stop,
    }


def live_snapshot(now: datetime) -> dict:
    feeds = newest_feeds()
    observed = defaultdict(list)
    for row in rows(
        "select distinct on (operator, vehicle_id) * from raw.vehicle_positions"
        " where observed_at between %s and %s order by operator, vehicle_id, observed_at desc",
        now - timedelta(seconds=STALE_S),
        now + timedelta(minutes=1),  # bus clocks run slightly ahead
    ):
        observed[row["operator"]].append(observed_vehicle(row, now))
    polled = {
        row["operator"]: row["polled_at"]
        for row in rows(
            "select operator, (select max(polled_at) from raw.feed_polls p"
            " where p.operator = o.operator and ok) as polled_at"
            " from unnest(%s::text[]) as o(operator)",
            list(OPERATORS),
        )
    }
    operators, vehicles = [], []
    for operator in OPERATORS.values():
        feed = load_feed(feeds[operator.id]) if operator.id in feeds else None
        running = running_trips(feed, now) if feed else []
        buses = observed[operator.id]
        last_poll = polled[operator.id]
        if not operator.live_url:
            status = "schedule_only"
        elif not last_poll or (now - last_poll).total_seconds() > POLL_TIMEOUT_S:
            status = "down"
        else:
            status = "down" if running and not buses else "live"
        if status != "live":
            seen = {bus["trip_id"] for bus in buses}
            buses += [
                scheduled_vehicle(operator.id, feed, trip, t)
                for trip, t in running
                if trip["trip_id"] not in seen
            ]
        states = Counter(bus["state"] for bus in buses)
        operators.append(
            {
                "id": operator.id,
                "name_en": operator.name_en,
                "name_ja": operator.name_ja,
                "status": status,
                "last_update": iso(last_poll),
                **{state: states[state] for state in ("live", "stale", "scheduled")},
            }
        )
        vehicles += buses
    return {"generated_at": iso(now), "operators": operators, "vehicles": vehicles}


live_lock = threading.Lock()
live_cache = SimpleNamespace(until=0.0, body=b"", error=None)


# The lock makes one request rebuild the answer while the others wait for it. Failures are
# kept too, or a dead database would cost every waiting request its own connection timeout.
@app.get("/api/live")
def live() -> Response:
    with live_lock:
        if time.monotonic() >= live_cache.until:
            live_cache.error = None
            try:
                snapshot = live_snapshot(datetime.now(JST))
                live_cache.body = json.dumps(snapshot, ensure_ascii=False).encode()
            except psycopg.OperationalError as error:
                live_cache.error = error
            live_cache.until = time.monotonic() + CACHE_S
        if live_cache.error:
            raise live_cache.error
        return Response(live_cache.body, media_type="application/json")


@lru_cache(maxsize=1)
def osm() -> list[dict]:
    return json.loads(osm_stops.FILE.read_text())


def apart(a: dict, b: dict) -> float:
    return math.hypot(*schedule.offset_m((a["lat"], a["lon"]), (b["lat"], b["lon"])))


@lru_cache(maxsize=1)
def stops_geojson(feeds: tuple[tuple[str, int], ...]) -> bytes:
    """Every stop with an open timetable, then the OpenStreetMap stops that are not near one."""
    stops = [
        (f"{operator}/{stop['stop_id']}", stop, True)
        for operator, feed_id in feeds
        for stop in load_feed(feed_id).stops.values()
    ]
    cells = defaultdict(list)  # about 100 m wide, so a stop within 60 m is in the next cell at most
    for _, stop, _ in stops:
        cells[round(stop["lat"] * 1000), round(stop["lon"] * 1000)].append(stop)
    for i, stop in enumerate(osm()):
        near = (
            other
            for y in (-1, 0, 1)
            for x in (-1, 0, 1)
            for other in cells.get(
                (round(stop["lat"] * 1000) + y, round(stop["lon"] * 1000) + x), []
            )
        )
        if all(apart(stop, other) > SAME_STOP_M for other in near):
            stops.append((f"osm/{i}", stop, False))
    features = [
        {
            "type": "Feature",
            "properties": {
                "key": key,
                "name": stop["name_en"] or stop["name_ja"] or "",
                "timetable": timetable,
            },
            "geometry": {"type": "Point", "coordinates": [stop["lon"], stop["lat"]]},
        }
        for key, stop, timetable in stops
    ]
    collection = {"type": "FeatureCollection", "features": features}
    return json.dumps(collection, ensure_ascii=False).encode()


@app.get("/api/stops")
def stops() -> Response:
    feeds = newest_feeds()
    body = stops_geojson(tuple((o, feeds[o]) for o in OPERATORS if o in feeds))
    return Response(body, media_type="application/geo+json")


def departures(operator: str, feed, stop_id: str, now: datetime) -> list[dict]:
    """The next buses to board here. With GPS also those of the last hour: they may be late."""
    since = now - timedelta(hours=1) if OPERATORS[operator].live_url else now
    found = []
    for ahead in range(-1, DEPARTURE_DAYS + 1):
        day = now.astimezone(JST).date() + timedelta(days=ahead)
        running = feed.dates.get(day, [])
        for trip, seconds in feed.boardings.get(stop_id, []):
            at = datetime.combine(day, clock_time(), JST) + timedelta(seconds=seconds)
            if at >= since and trip["service_id"] in running:
                found.append((at, trip))
    found.sort(key=itemgetter(0))
    past = sum(at < now for at, _ in found)
    return [
        {
            "operator": operator,
            "trip_id": trip["trip_id"],
            "route": feed.routes.get(trip["route_id"]),
            "to_ja": trip["headsign"] or feed.stops[trip["stop_ids"][-1]]["name_ja"],
            "to_en": None if trip["headsign"] else feed.stops[trip["stop_ids"][-1]]["name_en"],
            "at": iso(at),
        }
        for at, trip in found[: past + DEPARTURES]
    ]


def stop_info(source: str, stop_id: str, now: datetime) -> dict | None:
    feeds = {o: load_feed(f) for o, f in newest_feeds().items() if o in OPERATORS}
    if source == "osm":
        stop = osm()[int(stop_id)] if stop_id.isdecimal() and int(stop_id) < len(osm()) else None
        here, unlisted = [], stop and stop["routes"]
    else:
        stop = feeds[source].stops.get(stop_id) if source in feeds else None
        here = stop and [(source, stop_id)] + [
            (operator, other["stop_id"])
            for operator, feed in feeds.items()
            if operator != source
            for other in feed.stops.values()
            if apart(stop, other) <= SAME_POLE_M
        ]
        # Only routes that no loaded timetable knows, or a moved stop would look like a gap.
        known = {route["short_name"] for feed in feeds.values() for route in feed.routes.values()}
        unlisted = stop and sorted(
            {r for o in osm() if apart(stop, o) <= SAME_STOP_M for r in o["routes"]} - known,
            key=osm_stops.number_first,
        )
    if not stop:
        return None
    # Many timetables have no English names, but another source often has one for the same stop.
    twins = [stop, *(feeds[o].stops[s] for o, s in here)]
    twins += [other for other in osm() if apart(stop, other) <= SAME_STOP_M]
    english = (t["name_en"] for t in twins if t["name_ja"] == stop["name_ja"] and t["name_en"])
    return {
        "key": f"{source}/{stop_id}",
        **{field: stop[field] for field in ("name_ja", "lat", "lon")},
        "name_en": next(english, None),
        "operators": list(dict.fromkeys(operator for operator, _ in here)),
        "departures": sorted(
            (d for o, s in here for d in departures(o, feeds[o], s, now)), key=itemgetter("at")
        ),
        "unlisted_routes": unlisted,
    }


@app.get("/api/stop/{source}/{stop_id:path}")
def stop_detail(source: str, stop_id: str) -> dict:
    info = stop_info(source, stop_id, datetime.now(JST))
    if not info:
        raise HTTPException(404, "unknown stop")
    return info


@app.get("/api/trip/{operator}/{trip_id:path}")
def trip_detail(operator: str, trip_id: str) -> dict:
    # A running bus can still be on the previous timetable.
    seen = rows(
        "select feed_id from raw.vehicle_positions where observed_at > now() - interval '1 hour'"
        " and operator = %s and trip_id = %s and feed_id is not null"
        " order by observed_at desc limit 1",
        operator,
        trip_id,
    )
    feed_id = seen[0]["feed_id"] if seen else newest_feeds().get(operator)
    feed = feed_id and load_feed(feed_id)
    trip = feed and feed.trips.get(trip_id)
    if not trip:
        raise HTTPException(404, "unknown trip")
    line, _, _ = trip_line(feed, trip)
    return {
        "operator": operator,
        "trip_id": trip_id,
        "route": feed.routes.get(trip["route_id"]),
        "headsign": trip["headsign"],
        "shape": [[lon, lat] for lat, lon in line],
        "stops": [
            {
                "key": f"{operator}/{stop_id}",
                "sequence": sequence,
                "lat": feed.stops[stop_id]["lat"],
                "lon": feed.stops[stop_id]["lon"],
                **call_at(feed, trip, i),
            }
            for i, (sequence, stop_id) in enumerate(zip(trip["sequences"], trip["stop_ids"]))
        ],
    }


def analytics(sql: str) -> list[dict]:
    try:
        return rows(sql)
    except psycopg.errors.UndefinedTable:  # dbt has not run yet
        return []


@app.get("/api/reliability")
def reliability() -> dict:
    health = analytics(
        "select operator, service_date, polls, ok_polls, ok_pct, positions, stale_pct"
        " from analytics.feed_health order by service_date, operator"
    )
    return {
        "since": health[0]["service_date"] if health else None,
        "routes": analytics(
            "select operator, route_id, route_name, trips_observed, stop_arrivals,"
            " median_delay_s, p90_delay_s, on_time_pct"
            " from analytics.route_reliability order by operator, route_id"
        ),
        "hourly": analytics(
            "select operator, route_id, hour, stop_arrivals, median_delay_s"
            " from analytics.hourly_delay order by operator, route_id, hour"
        ),
        "coverage": analytics(
            "select operator, service_date, trips_scheduled, trips_observed, observed_pct"
            " from analytics.trip_coverage order by service_date, operator"
        ),
        "health": health,
    }


@app.get("/api/health")
def health() -> dict:
    last_poll = rows(
        "select max((select max(polled_at) from raw.feed_polls p where p.operator = o.operator))"
        " as polled_at from unnest(%s::text[]) as o(operator)",
        list(OPERATORS),
    )[0]["polled_at"]
    return {"ok": True, "last_poll": iso(last_poll)}


app.mount("/", StaticFiles(directory=WEB, html=True, check_dir=False))
