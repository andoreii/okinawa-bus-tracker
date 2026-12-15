import io
import zipfile
from datetime import date

import pytest

from bustracker.load_gtfs import load

BASE = {
    "routes.txt": "route_id,route_short_name,route_long_name\nr1,10,Line\n",
    "stops.txt": (
        "stop_id,stop_name,stop_lat,stop_lon\n"
        "a,那覇,26.2,127.6\nb,首里,26.21,127.7\nc,名護,26.5,127.9\nd,糸満,26.1,127.6\n"
    ),
    "trips.txt": "route_id,service_id,trip_id\nr1,wd,t1\n",
    "stop_times.txt": (
        "trip_id,arrival_time,departure_time,stop_id,stop_sequence\n"
        "t1,25:10:00,25:10:00,d,4\nt1,23:50:00,23:51:00,a,1\nt1,,,b,2\nt1,,,c,3\n"
    ),
    "calendar.txt": (
        "service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,start_date,end_date\n"
        "wd,1,1,1,1,1,0,0,20261214,20261220\n"
    ),
    "calendar_dates.txt": (
        "service_id,date,exception_type\nwd,20261216,2\nwd,20261220,1\nextra,20261231,1\n"
    ),
}


def gtfs(**changes) -> bytes:
    """A zip of BASE; name=text replaces a file, name=None leaves it out."""
    files = BASE | {f"{name}.txt": text for name, text in changes.items()}
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name, text in files.items():
            if text is not None:
                z.writestr(zipfile.ZipInfo(name), text.encode("utf-8-sig"))
    return out.getvalue()


def rows(conn, sql):
    return conn.execute(sql).fetchall()


def test_service_dates(conn):
    load(conn, "x", gtfs())
    assert rows(
        conn, "select service_id, service_date from raw.gtfs_service_dates order by 1, 2"
    ) == [
        ("extra", date(2026, 12, 31)),
        ("wd", date(2026, 12, 14)),
        ("wd", date(2026, 12, 15)),
        ("wd", date(2026, 12, 17)),
        ("wd", date(2026, 12, 18)),
        ("wd", date(2026, 12, 20)),
    ]


@pytest.mark.parametrize("calendar", [None, "", BASE["calendar.txt"].split("\n")[0] + "\n"])
def test_only_calendar_dates(conn, calendar):
    load(conn, "x", gtfs(calendar=calendar))
    assert rows(conn, "select count(*) from raw.gtfs_service_dates") == [(2,)]


def test_times_after_midnight_and_untimed_stops(conn):
    load(conn, "x", gtfs())
    assert rows(
        conn,
        "select stop_id, arrival_s, departure_s from raw.gtfs_stop_times order by stop_sequence",
    ) == [("a", 85800, 85860), ("b", 87440, 87440), ("c", 89020, 89020), ("d", 90600, 90600)]


def test_drop_off_only(conn):
    times = (
        "trip_id,arrival_time,departure_time,stop_id,stop_sequence,pickup_type\n"
        "t1,8:00:00,8:00:00,a,1,\nt1,8:10:00,8:10:00,b,2,0\nt1,8:20:00,8:20:00,c,3,1\n"
    )
    load(conn, "x", gtfs(stop_times=times))
    assert rows(conn, "select stop_id, pickup from raw.gtfs_stop_times order by stop_sequence") == [
        ("a", True),
        ("b", True),
        ("c", False),
    ]


@pytest.mark.parametrize(
    "translations",
    [
        (
            "table_name,field_name,language,translation,record_id,record_sub_id,field_value\n"
            "stops,stop_name,ja-Hrkt,なは,,,那覇\nstops,stop_name,en,Naha,,,那覇\n"
            "routes,route_long_name,en,Wrong,,,首里\nstops,stop_name,en,Nago,c,,\n"
        ),
        "trans_id,lang,translation\n那覇,ja-Hrkt,なは\n那覇,en,Naha\n名護,en,Nago\n",
    ],
)
def test_english_names(conn, translations):
    load(conn, "x", gtfs(translations=translations))
    assert rows(conn, "select name_ja, name_en from raw.gtfs_stops order by stop_id") == [
        ("那覇", "Naha"),
        ("首里", None),
        ("名護", "Nago"),
        ("糸満", None),
    ]


def test_reload_is_idempotent(conn):
    first = load(conn, "x", gtfs())
    assert load(conn, "x", gtfs()) == first
    assert rows(conn, "select count(*) from raw.gtfs_stop_times") == [(4,)]
    assert load(conn, "x", gtfs(calendar=None)) != first
    assert load(conn, "x", gtfs()) == first


@pytest.mark.parametrize("bad", [b'{"message":"API rate limit exceeded"}', gtfs(stop_times="")])
def test_bad_file_leaves_nothing(conn, bad):
    with pytest.raises((zipfile.BadZipFile, ValueError)):
        load(conn, "x", bad)
    with pytest.raises(ValueError):  # fails in the last table, after the others were copied
        load(conn, "x", gtfs(calendar_dates="service_id,date,exception_type\nwd,nonsense,1\n"))
    assert rows(conn, "select count(*) from raw.gtfs_feeds") == [(0,)]
