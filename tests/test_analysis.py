import os
import subprocess
from datetime import datetime, timedelta
from math import cos, radians

from psycopg.conninfo import conninfo_to_dict

LAT, LON = 26.2, 127.7
DAY0 = datetime.fromisoformat("2026-12-08T00:00:00+09:00")
DAY1, DAY2 = DAY0 + timedelta(days=1), DAY0 + timedelta(days=2)
DATES = [DAY0.date() + timedelta(days=n) for n in range(-1, 4)]
MINUTE = timedelta(minutes=1)

STOPS = {"A": 0, "B": 1000, "C": 2000}  # metres along a straight road
TRIPS = {
    # trip: route, then each stop with its scheduled time
    "loop": ("R1", "A 12:00, B 12:05, C 12:10, B 12:15, A 12:20"),
    "morning": ("R2", "A 08:00, B 08:05, C 08:10"),
    "skip": ("R2", "A 13:00, B 13:05, C 13:10"),
    "missing": ("R2", "A 14:00, B 14:05, C 14:10"),
    "night": ("R2", "A 23:50, B 24:05, C 24:20"),
}


def seconds(clock):
    h, m, s = (*map(int, clock.split(":")), 0)[:3]
    return h * 3600 + m * 60 + s


def lon(metres):
    return LON + metres / (111_194.93 * cos(radians(LAT)))


def add_timetable(conn, loaded_at, route_name, shift_s=0):
    feed_id = conn.execute(
        "insert into raw.gtfs_feeds (operator, sha256, loaded_at) values ('nanjo', %s, %s)"
        " returning feed_id",
        (route_name, loaded_at),
    ).fetchone()[0]
    cur = conn.cursor()
    cur.executemany(
        "insert into raw.gtfs_routes (feed_id, route_id, short_name, long_name)"
        " values (%s, %s, '7', %s)",
        [(feed_id, route, route_name) for route in ("R1", "R2")],
    )
    cur.executemany(
        "insert into raw.gtfs_stops (feed_id, stop_id, name_ja, lat, lon)"
        " values (%s, %s, %s, %s, %s)",
        [(feed_id, stop, stop, LAT, lon(metres)) for stop, metres in STOPS.items()],
    )
    cur.executemany(
        "insert into raw.gtfs_service_dates values (%s, 'daily', %s)",
        [(feed_id, date) for date in DATES],
    )
    for trip, (route, calls) in TRIPS.items():
        cur.execute(
            "insert into raw.gtfs_trips (feed_id, trip_id, route_id, service_id)"
            " values (%s, %s, %s, 'daily')",
            (feed_id, trip, route),
        )
        for sequence, call in enumerate(calls.split(", "), 1):
            stop, clock = call.split()
            s = seconds(clock) + shift_s
            cur.execute(
                "insert into raw.gtfs_stop_times values (%s, %s, %s, %s, %s, %s)",
                (feed_id, trip, sequence, stop, s, s),
            )
    return feed_id


def drive(conn, feed_id, trip, day, track, start_date=None):
    """track: "12:01:00 0, 12:02:00 300" is the clock and the metres along the road."""
    for point in track.split(", "):
        clock, metres = point.split()
        at = day + timedelta(seconds=seconds(clock))
        conn.execute(
            "insert into raw.vehicle_positions"
            " (operator, vehicle_id, observed_at, fetched_at, feed_id, trip_id, start_date,"
            " lat, lon) values ('nanjo', %s, %s, %s, %s, %s, %s, %s, %s)",
            (f"{feed_id} {trip}", at, at, feed_id, trip, start_date, LAT, lon(int(metres))),
        )


def add_poll(conn, operator, at, ok=True, vehicles=0):
    conn.execute(
        "insert into raw.feed_polls (operator, polled_at, ok, vehicles) values (%s, %s, %s, %s)",
        (operator, at, ok, vehicles if ok else None),
    )


def dbt_build(pg_url, tmp_path):
    server = conninfo_to_dict(pg_url)
    env = os.environ | {
        "PGHOST": server["host"],
        "PGPORT": server.get("port", "5432"),
        "PGUSER": server["user"],
        "PGPASSWORD": server.get("password", ""),
        "PGDATABASE": server["dbname"],
    }
    command = ["dbt", "build", "--project-dir", "dbt", "--profiles-dir", "dbt"]
    result = subprocess.run(
        [*command, "--target-path", tmp_path / "target", "--log-path", tmp_path / "logs"],
        check=False,
        env=env,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout
    return result.stdout


def test_delays_and_coverage(conn, pg_url, tmp_path):
    old = add_timetable(conn, DAY0, "Old name")
    new = add_timetable(conn, DAY2, "New name", shift_s=600)

    back = "12:12:00 2000, 12:13:00 1700, 12:15:00 1300, 12:17:00 1000, 12:18:00 700"
    back += ", 12:20:00 300, 12:21:00 0"
    out = "11:59:00 0, 12:00:00 0, 12:01:00 0, 12:02:00 300, 12:04:00 700, 12:06:00 1000"
    drive(conn, old, "loop", DAY0, f"{out}, 12:06:30 1000, 12:08:00 1500, 12:10:00 1800, {back}")
    # First seen after its first visit to B, so only the second visit may get a time.
    drive(conn, old, "loop", DAY1, f"12:11:00 1700, {back}")
    # Jumps over the circle of B in 40 s, and over the circle of C in 4 minutes.
    skip = "13:00:00 0, 13:01:00 300, 13:06:00 850, 13:06:40 1150, 13:08:00 1850, 13:12:00 2150"
    drive(conn, old, "skip", DAY0, skip, start_date=DAY0.date())
    night = "23:50:00 0, 23:51:00 300, 24:04:30 700, 24:06:00 1000, 24:18:30 1700, 24:20:00 2000"
    drive(conn, old, "night", DAY0, night)
    # Reports the trip but never leaves the first stop.
    drive(conn, old, "missing", DAY0, "13:59:00 0, 14:00:00 0, 14:01:00 0, 14:02:00 0")
    # More than two hours late: discarded.
    drive(conn, old, "skip", DAY1, "15:05:00 0, 15:06:00 300")
    # The same trip id means other times in the new timetable.
    drive(conn, new, "skip", DAY2, "13:08:30 0, 13:09:30 300, 13:20:30 700, 13:21:40 1000")
    drive(conn, None, "loop", DAY0, "12:05:00 1000")
    drive(conn, old, None, DAY0, "12:05:00 1000")

    # The collector starts on DAY0 at 11:30 and has an outage on DAY1 around the morning trip.
    for n in range(25 * 60 + 1):
        at = DAY0 + timedelta(hours=11, minutes=30) + n * MINUTE
        outage = DAY1 + timedelta(hours=7.5) <= at < DAY1 + timedelta(hours=8.5)
        add_poll(conn, "nanjo", at, ok=not outage)

    # One bus moves; the other repeats its position of 11:59:30 and is stale from 12:02 on.
    noon = DAY0 + timedelta(hours=12)
    for n in range(4):
        add_poll(conn, "tokyobus", noon + n * MINUTE, vehicles=2)
    add_poll(conn, "tokyobus", noon + 4 * MINUTE, ok=False)
    observed = [("moving", noon + n * MINUTE, noon + n * MINUTE) for n in range(4)]
    for vehicle, observed_at, fetched_at in [*observed, ("stuck", noon - MINUTE / 2, noon)]:
        conn.execute(
            "insert into raw.vehicle_positions"
            " (operator, vehicle_id, observed_at, fetched_at, lat, lon)"
            " values ('tokyobus', %s, %s, %s, %s, %s)",
            (vehicle, observed_at, fetched_at, LAT, LON),
        )
    conn.commit()

    assert "WARN=1 " in dbt_build(pg_url, tmp_path)  # the discarded delay

    def table(columns, name):
        return conn.execute(
            f"select {columns} from analytics.{name} order by 1, 2, 3, 4"
        ).fetchall()

    day0, day1, day2 = DAY0.date(), DAY1.date(), DAY2.date()
    assert table(
        "feed_id, trip_id, service_date, stop_sequence, stop_id, delay_s", "stop_arrivals"
    ) == [
        (old, "loop", day0, 1, "A", 60),
        (old, "loop", day0, 2, "B", 60),
        (old, "loop", day0, 3, "C", 120),
        (old, "loop", day0, 4, "B", 120),
        (old, "loop", day0, 5, "A", 60),
        (old, "loop", day1, 3, "C", 120),
        (old, "loop", day1, 4, "B", 120),
        (old, "loop", day1, 5, "A", 60),
        (old, "night", day0, 1, "A", 0),
        (old, "night", day0, 2, "B", 60),
        (old, "night", day0, 3, "C", 0),
        (old, "skip", day0, 1, "A", 0),
        (old, "skip", day0, 2, "B", 80),
        (new, "skip", day2, 1, "A", -90),
        (new, "skip", day2, 2, "B", 400),
    ]
    assert table(
        "operator, route_id, route_name, trips_observed, stop_arrivals,"
        " median_delay_s, p90_delay_s, on_time_pct",
        "route_reliability",
    ) == [
        ("nanjo", "R1", "7 New name", 2, 8, 90, 120, 100.0),
        ("nanjo", "R2", "7 New name", 3, 7, 0, 208, 71.4),
    ]
    assert table("operator, route_id, hour, stop_arrivals, median_delay_s", "hourly_delay") == [
        ("nanjo", "R1", 12, 8, 90),
        ("nanjo", "R2", 0, 2, 30),
        ("nanjo", "R2", 13, 4, 40),
        ("nanjo", "R2", 23, 1, 0),
    ]
    assert table(
        "operator, service_date, trips_scheduled, trips_observed, observed_pct", "trip_coverage"
    ) == [("nanjo", day0, 4, 3, 75.0), ("nanjo", day1, 1, 1, 100.0)]
    assert table(
        "operator, service_date, polls, ok_polls, ok_pct, positions, stale_pct", "feed_health"
    ) == [
        ("nanjo", day0, 750, 750, 100.0, 30, None),
        ("nanjo", day1, 751, 691, 92.0, 14, None),
        ("tokyobus", day0, 5, 4, 80.0, 5, 25.0),
    ]
