import json
from datetime import date, datetime, timedelta
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient

from bustracker import api, db
from bustracker.schedule import JST

TODAY = date(2026, 12, 15)
NOON = datetime(2026, 12, 15, 12, 0, tzinfo=JST)
TRIP = "平日_12時00分_系統39"
HALFWAY = NOON + timedelta(seconds=300)


@pytest.fixture
def client(conn, pg_url, monkeypatch):
    monkeypatch.setattr(db, "DATABASE_URL", pg_url)
    conn.execute("drop schema if exists analytics cascade")
    conn.commit()
    api.load_feed.cache_clear()
    api.osm.cache_clear()
    api.stops_geojson.cache_clear()
    api.live_cache.until = 0
    with TestClient(api.app) as client:
        yield client


def add_feed(conn, operator, start=12 * 3600, shape=True):
    """One trip north along 127.7 from 26.20 over 26.21 to 26.22, ten minutes per stop."""
    feed_id = conn.execute(
        "insert into raw.gtfs_feeds (operator, sha256)"
        " values (%s, gen_random_uuid()::text) returning feed_id",
        (operator,),
    ).fetchone()[0]
    conn.execute(
        "insert into raw.gtfs_routes values (%s, 'r1', '39', '南城線', '0a7B3f')", (feed_id,)
    )
    conn.execute(
        "insert into raw.gtfs_trips values (%s, %s, 'r1', 'weekday', '那覇', 0, 's1')",
        (feed_id, TRIP),
    )
    conn.execute("insert into raw.gtfs_service_dates values (%s, 'weekday', %s)", (feed_id, TODAY))
    for i in range(3):
        conn.execute(
            "insert into raw.gtfs_stops values (%s, %s, %s, %s, %s, 127.7)",
            (feed_id, f"s{i}", f"停留所{i}", f"Stop {i}", 26.2 + i / 100),
        )
        time = start + 600 * i
        conn.execute(
            "insert into raw.gtfs_stop_times values (%s, %s, %s, %s, %s, %s)",
            (feed_id, TRIP, i + 1, f"s{i}", time, time),
        )
    if shape:
        # A detour to the east between the first two stops.
        for i, point in enumerate(
            [(26.2, 127.7), (26.205, 127.71), (26.21, 127.7), (26.22, 127.7)]
        ):
            conn.execute(
                "insert into raw.gtfs_shapes values (%s, 's1', %s, %s, %s)", (feed_id, i, *point)
            )
    conn.commit()
    return feed_id


def add_bus(conn, operator, at, feed_id=None, vehicle="bus 1", lat=26.215, lon=127.7):
    conn.execute(
        "insert into raw.vehicle_positions"
        " (operator, vehicle_id, observed_at, fetched_at, feed_id, trip_id, route_id, lat, lon)"
        " values (%s, %s, %s, %s, %s, %s, 'r1', %s, %s)",
        (operator, vehicle, at, at, feed_id, feed_id and TRIP, lat, lon),
    )
    conn.commit()


def add_poll(conn, operator, at, ok=True):
    conn.execute(
        "insert into raw.feed_polls (operator, polled_at, ok) values (%s, %s, %s)",
        (operator, at, ok),
    )
    conn.commit()


def snapshot(now, operator):
    result = api.live_snapshot(now)
    info = next(o for o in result["operators"] if o["id"] == operator)
    return info, [v for v in result["vehicles"] if v["operator"] == operator]


def test_scheduled_bus_follows_the_shape(client, conn):
    add_feed(conn, "okinawabus")
    info, [bus] = snapshot(HALFWAY, "okinawabus")
    assert (info["status"], info["scheduled"], info["last_update"]) == ("schedule_only", 1, None)
    assert (bus["lat"], bus["lon"]) == pytest.approx((26.205, 127.71), abs=1e-4)
    assert (bus["state"], bus["trip_id"], bus["headsign"]) == ("scheduled", TRIP, "那覇")
    assert bus["route"] == {
        "id": "r1", "short_name": "39", "long_name": "南城線", "color": "#0a7B3f",
    }  # fmt: skip
    assert bus["next_stop"] == {"name_ja": "停留所1", "name_en": "Stop 1", "scheduled": "12:10"}
    assert bus["observed_at"] is bus["age_s"] is bus["delay_s"] is None


def test_scheduled_bus_without_a_shape_goes_straight(client, conn):
    add_feed(conn, "okinawabus", shape=False)
    _, [bus] = snapshot(HALFWAY, "okinawabus")
    assert (bus["lat"], bus["lon"], bus["bearing"]) == pytest.approx((26.205, 127.7, 0))


def test_scheduled_bus_only_while_its_trip_runs(client, conn):
    add_feed(conn, "okinawabus")
    for now in (NOON - timedelta(seconds=1), NOON + timedelta(seconds=1201)):
        assert snapshot(now, "okinawabus")[1] == []
    assert snapshot(HALFWAY + timedelta(days=1), "okinawabus")[1] == []


def test_trip_past_midnight_runs_on_the_previous_service_date(client, conn):
    add_feed(conn, "okinawabus", start=86400 + 600)
    _, [bus] = snapshot(datetime(2026, 12, 16, 0, 15, tzinfo=JST), "okinawabus")
    assert bus["next_stop"]["scheduled"] == "00:20"
    assert snapshot(datetime(2026, 12, 15, 0, 15, tzinfo=JST), "okinawabus")[1] == []


def test_only_the_newest_timetable_is_drawn(client, conn):
    add_feed(conn, "okinawabus")
    assert len(snapshot(HALFWAY, "okinawabus")[1]) == 1
    add_feed(conn, "okinawabus", start=20 * 3600)
    assert snapshot(HALFWAY, "okinawabus")[1] == []


def test_live_bus_with_delay(client, conn):
    feed_id = add_feed(conn, "nanjo")
    add_feed(conn, "nanjo", start=20 * 3600)  # the bus is still on the older timetable
    now = NOON + timedelta(seconds=1080)  # scheduled at 900 s where the bus is
    add_poll(conn, "nanjo", now)
    add_bus(conn, "nanjo", now - timedelta(seconds=300), feed_id, lat=26.2)
    add_bus(conn, "nanjo", now, feed_id)
    info, [bus] = snapshot(now, "nanjo")
    assert (info["status"], info["live"], info["last_update"]) == ("live", 1, now.isoformat())
    assert (bus["state"], bus["age_s"], bus["delay_s"]) == ("live", 0, 180)
    assert bus["next_stop"]["scheduled"] == "12:20"


def test_live_bus_without_a_trip_has_no_delay(client, conn):
    add_feed(conn, "nanjo")
    add_poll(conn, "nanjo", HALFWAY)
    add_bus(conn, "nanjo", HALFWAY)
    _, [bus] = snapshot(HALFWAY, "nanjo")
    assert bus["state"] == "live"
    assert bus["trip_id"] is bus["route"] is bus["delay_s"] is bus["next_stop"] is None


def test_live_stale_and_omitted(client, conn):
    ages = {"a": 0, "b": 120, "c": 121, "d": 3600, "e": 3601}
    add_poll(conn, "nanjo", NOON)
    for vehicle, age in ages.items():
        add_bus(conn, "nanjo", NOON - timedelta(seconds=age), vehicle=vehicle)
    info, buses = snapshot(NOON, "nanjo")
    assert {bus["key"][-1]: bus["state"] for bus in buses} == {
        "a": "live", "b": "live", "c": "stale", "d": "stale",
    }  # fmt: skip
    assert (info["live"], info["stale"], info["scheduled"]) == (2, 2, 0)


def test_down_feed_falls_back_to_scheduled(client, conn):
    feed_id = add_feed(conn, "nanjo")
    assert snapshot(HALFWAY, "nanjo")[0]["status"] == "down"  # never polled

    add_poll(conn, "nanjo", HALFWAY - timedelta(seconds=181))
    add_poll(conn, "nanjo", HALFWAY, ok=False)
    info, [bus] = snapshot(HALFWAY, "nanjo")
    assert (info["status"], info["scheduled"], bus["state"]) == ("down", 1, "scheduled")

    add_poll(conn, "nanjo", HALFWAY - timedelta(seconds=10))  # answers, but without buses
    assert snapshot(HALFWAY, "nanjo")[0]["status"] == "down"
    assert snapshot(HALFWAY + timedelta(seconds=160), "nanjo")[0]["status"] == "down"

    add_bus(conn, "nanjo", HALFWAY, feed_id)
    info, [bus] = snapshot(HALFWAY, "nanjo")
    assert (info["status"], bus["state"]) == ("live", "live")


def test_down_feed_does_not_draw_a_seen_bus_twice(client, conn):
    feed_id = add_feed(conn, "nanjo")
    add_bus(conn, "nanjo", HALFWAY - timedelta(minutes=4), feed_id)
    info, [bus] = snapshot(HALFWAY, "nanjo")
    assert (info["status"], bus["state"]) == ("down", "stale")


def test_quiet_feed_is_live_when_nothing_is_scheduled(client, conn):
    add_feed(conn, "nanjo")
    night = NOON + timedelta(hours=12)
    add_poll(conn, "nanjo", night)
    assert snapshot(night, "nanjo")[0]["status"] == "live"


def test_live_is_cached(client, conn, monkeypatch):
    calls = []
    real = api.live_snapshot
    monkeypatch.setattr(api, "live_snapshot", lambda now: calls.append(now) or real(now))
    first, second = client.get("/api/live"), client.get("/api/live")
    assert first.status_code == 200 and first.content == second.content
    assert len(first.json()["operators"]) == len(api.OPERATORS)
    assert len(calls) == 1


@pytest.mark.parametrize("shape, points", [(True, 4), (False, 3)])
def test_trip(client, conn, shape, points):
    add_feed(conn, "okinawabus", shape=shape)
    trip = client.get(f"/api/trip/okinawabus/{quote(TRIP, safe='')}").json()
    assert (trip["trip_id"], trip["route"]["short_name"]) == (TRIP, "39")
    assert len(trip["shape"]) == points
    assert trip["shape"][0] == [127.7, 26.2]
    assert trip["stops"][1] == {
        "key": "okinawabus/s1", "sequence": 2, "name_ja": "停留所1", "name_en": "Stop 1",
        "lat": 26.21, "lon": 127.7, "scheduled": "12:10",
    }  # fmt: skip


def osm_stop(lat, routes=()):
    return {"name_ja": None, "name_en": None, "lat": lat, "lon": 127.7, "routes": list(routes)}


def test_stops_leave_out_openstreetmap_twins(client, conn, monkeypatch, tmp_path):
    add_feed(conn, "nanjo")
    stops = tmp_path / "stops.json"
    stops.write_text(json.dumps([osm_stop(26.2003), osm_stop(26.2009)]))  # 33 m and 100 m away
    monkeypatch.setattr(api.osm_stops, "FILE", stops)
    features = client.get("/api/stops").json()["features"]
    assert [(f["properties"]["name"], f["properties"]["timetable"]) for f in features] == [
        ("Stop 0", True),
        ("Stop 1", True),
        ("Stop 2", True),
        ("", False),
    ]
    assert features[0]["geometry"]["coordinates"] == [127.7, 26.2]


def test_stop_lists_the_next_buses_to_board(client, conn, monkeypatch, tmp_path):
    feed_id = add_feed(conn, "okinawabus")
    stops = tmp_path / "stops.json"
    twin = osm_stop(26.2001, ["20", "39"]) | {"name_ja": "停留所0", "name_en": "Twin"}
    stops.write_text(json.dumps([twin, osm_stop(26.5, ["20"])]))
    monkeypatch.setattr(api.osm_stops, "FILE", stops)

    info = api.stop_info("okinawabus", "s0", NOON - timedelta(days=1))
    [bus] = info["departures"]
    assert (bus["at"], bus["trip_id"]) == ("2026-12-15T12:00:00+09:00", TRIP)
    assert (bus["route"]["short_name"], bus["to_ja"]) == ("39", "那覇")
    assert info["unlisted_routes"] == ["20"]  # 39 has a timetable
    assert api.stop_info("okinawabus", "s0", HALFWAY)["departures"] == []
    assert api.stop_info("okinawabus", "s2", NOON)["departures"] == []  # the trip ends here

    conn.execute("update raw.gtfs_stops set name_en = null where feed_id = %s", (feed_id,))
    conn.commit()
    api.load_feed.cache_clear()
    assert api.stop_info("okinawabus", "s0", NOON)["name_en"] == "Twin"

    other = api.stop_info("osm", "1", NOON)
    assert (other["departures"], other["unlisted_routes"]) == ([], ["20"])

    conn.execute("update raw.gtfs_stop_times set pickup = false where feed_id = %s", (feed_id,))
    conn.commit()
    api.load_feed.cache_clear()
    assert api.stop_info("okinawabus", "s0", NOON)["departures"] == []


def test_stop_keeps_late_buses_and_joins_operators_at_one_pole(client, conn):
    add_feed(conn, "nanjo")
    add_feed(conn, "okinawabus", start=13 * 3600)
    info = api.stop_info("okinawabus", "s0", HALFWAY)
    assert info["operators"] == ["okinawabus", "nanjo"]
    assert [(d["operator"], d["at"][11:16]) for d in info["departures"]] == [
        ("nanjo", "12:00"),  # has GPS, so it can still be on its way
        ("okinawabus", "13:00"),
    ]


@pytest.mark.parametrize("key", ["nanjo/nope", "nobody/s0", "osm/99999999", "osm/x"])
def test_unknown_stop(client, conn, key):
    add_feed(conn, "nanjo")
    assert client.get(f"/api/stop/{key}").status_code == 404


def test_unknown_trip(client, conn):
    add_feed(conn, "okinawabus")
    assert client.get("/api/trip/okinawabus/nope").status_code == 404
    assert client.get(f"/api/trip/nobody/{TRIP}").status_code == 404


def test_reliability_before_the_first_dbt_run(client):
    assert client.get("/api/reliability").json() == {
        "since": None, "routes": [], "hourly": [], "coverage": [], "health": [],
    }  # fmt: skip


def test_reliability(client, conn):
    conn.execute("create schema analytics")
    conn.execute(
        "create table analytics.feed_health as select 'nanjo' as operator, date '2026-12-15'"
        " as service_date, 10 as polls, 9 as ok_polls, 90.0 as ok_pct, 50 as positions,"
        " 2.5 as stale_pct"
    )
    conn.commit()
    result = client.get("/api/reliability").json()
    assert result["since"] == "2026-12-15"
    assert result["health"][0]["stale_pct"] == 2.5
    assert result["routes"] == []


def test_health(client, conn):
    assert client.get("/api/health").json() == {"ok": True, "last_poll": None}
    add_poll(conn, "nanjo", NOON)
    assert client.get("/api/health").json()["last_poll"] == "2026-12-15T12:00:00+09:00"


def test_unreachable_database(monkeypatch):
    monkeypatch.setattr(db, "DATABASE_URL", "postgresql://127.0.0.1:1/none")
    api.live_cache.until = 0
    with TestClient(api.app) as client:
        assert client.get("/api/health").status_code == 503
        assert client.get("/api/live").status_code == 503
