from datetime import date, datetime

import pytest

from bustracker import schedule
from bustracker.schedule import JST

# 0.001 degrees of latitude is about 111 m.
STRAIGHT = [(26.2, 127.7), (26.22, 127.7)]
SQUARE = [(26.2, 127.7), (26.21, 127.7), (26.21, 127.71), (26.2, 127.71), (26.2, 127.7)]


def route(line, stops):
    marks = schedule.measure(line)
    return line, marks, schedule.match_stops(line, marks, stops)


def test_position_on_a_straight_line():
    line, marks, stop_marks = route(STRAIGHT, [(26.2, 127.7), (26.22, 127.7)])
    along = schedule.distance_at([(0, 0), (100, 100)], stop_marks, 25)
    (lat, lon), bearing = schedule.point_at(line, marks, along)
    assert (lat, lon) == pytest.approx((26.205, 127.7))
    assert bearing == pytest.approx(0)


def test_bus_waits_between_arrival_and_departure():
    times = [(0, 0), (100, 160), (260, 260)]
    marks = [0, 1000, 2000]
    assert [schedule.distance_at(times, marks, t) for t in (50, 100, 130, 160, 210, 260)] == [
        500, 1000, 1000, 1000, 1500, 2000,
    ]  # fmt: skip


def test_several_stops_in_the_same_minute():
    times, marks = [(0, 0), (0, 0), (60, 60)], [0, 300, 900]
    assert schedule.distance_at(times, marks, 30) == 600


def test_loop_starts_and_ends_at_the_same_stop():
    start, corner = SQUARE[0], SQUARE[2]
    line, marks, stop_marks = route(SQUARE, [start, corner, start])
    assert stop_marks == pytest.approx([0, marks[2], marks[4]])
    along = schedule.distance_at([(0, 0), (100, 100), (200, 200)], stop_marks, 150)
    (lat, lon), bearing = schedule.point_at(line, marks, along)
    assert (lat, lon) == pytest.approx((26.2, 127.71), abs=1e-3)
    assert 180 <= bearing <= 270


def test_stops_stay_in_order_where_the_shape_crosses_itself():
    figure_eight = [(26.2, 127.7), (26.22, 127.72), (26.22, 127.7), (26.2, 127.72)]
    crossing = (26.21, 127.71)
    _, marks, stop_marks = route(
        figure_eight, [figure_eight[0], crossing, figure_eight[1], crossing, figure_eight[3]]
    )
    assert stop_marks == sorted(stop_marks)
    assert stop_marks[1] < marks[1] < marks[2] < stop_marks[3]


def test_out_and_back_matches_each_direction():
    line = [(26.2, 127.7), (26.22, 127.7), (26.2, 127.7)]
    _, marks, stop_marks = route(line, [line[0], (26.21, 127.7), line[1], (26.21, 127.7), line[0]])
    assert stop_marks == pytest.approx([marks[2] * share for share in (0, 0.25, 0.5, 0.75, 1)])


def test_bearing_points_east_and_west():
    for end, expected in ((127.8, 90), (127.6, 270)):
        line = [(26.2, 127.7), (26.2, end)]
        assert schedule.point_at(line, schedule.measure(line), 10)[1] == pytest.approx(expected)


def test_after_midnight_belongs_to_the_day_before():
    now = datetime(2026, 12, 16, 0, 30, tzinfo=JST)
    assert schedule.service_seconds(now, date(2026, 12, 15)) == 88200
    assert schedule.service_day(now, 86000, 90000) == date(2026, 12, 15)
    assert schedule.service_day(now, 1800, 3600) == date(2026, 12, 16)
    assert schedule.hhmm(88200) == "00:30"


LINE = [(26.2, 127.7), (26.3, 127.7)]
MARKS = schedule.measure(LINE)
TIMES = [(0, 0), (500, 600), (1100, 1100)]
STOPS = schedule.match_stops(LINE, MARKS, [(26.2, 127.7), (26.25, 127.7), (26.3, 127.7)])


def late(point, t):
    along = schedule.locate(LINE, MARKS, TIMES, STOPS, point, t)
    return None if along is None else schedule.delay(TIMES, STOPS, along, t)


@pytest.mark.parametrize(
    "point, t, expected",
    [
        ((26.225, 127.7), 250, 0),
        ((26.225, 127.7), 550, 300),
        ((26.275, 127.7), 730, -120),
        ((26.25, 127.7), 550, 0),  # waiting at the middle stop
        ((26.25, 127.7), 660, 60),
        ((26.25, 127.7), 440, -60),
        ((26.225, 127.702), 250, 0),  # 200 m off
        ((26.225, 127.704), 250, None),  # 400 m off
        ((26.225, 127.7), -60, None),  # before departure
        ((26.2, 127.7), 300, None),  # first stop
        ((26.3, 127.7), 1300, None),  # last stop
    ],
)
def test_delay(point, t, expected):
    assert late(point, t) == expected


def test_delay_on_a_road_used_twice_follows_the_clock():
    line = [(26.2, 127.7), (26.3, 127.7), (26.2, 127.7)]
    marks = schedule.measure(line)
    times = [(0, 0), (2000, 2000), (4000, 4000)]
    for t, expected in ((600, 0.125), (3400, 0.875)):
        along = schedule.locate(line, marks, times, schedule.measure(line), (26.225, 127.7), t)
        assert along == pytest.approx(marks[2] * expected, rel=1e-3)


def test_no_position_where_two_passes_are_equally_believable():
    line = [(26.2, 127.7), (26.3, 127.7), (26.2, 127.7)]
    marks = schedule.measure(line)
    times = [(0, 0), (2000, 2000), (4000, 4000)]
    assert schedule.locate(line, marks, times, marks, (26.29, 127.7), 2000) is None
