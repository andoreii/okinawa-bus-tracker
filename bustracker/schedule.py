from bisect import bisect_right
from datetime import date, datetime, timedelta
from itertools import accumulate, pairwise
from math import atan2, cos, degrees, hypot, inf, radians
from zoneinfo import ZoneInfo

JST = ZoneInfo("Asia/Tokyo")
METRES_PER_DEGREE = 111_195
OFF_ROUTE_M = 300
TERMINUS_M = 100
GPS_ERROR_M = 30
PLAUSIBLE_DELAY_S = 900

Point = tuple[float, float]  # lat, lon
Times = list[tuple[int, int]]  # arrival, departure in service seconds


def service_seconds(now: datetime, day: date) -> float:
    return (now - datetime(day.year, day.month, day.day, tzinfo=JST)).total_seconds()


def service_days(now: datetime) -> list[date]:
    """The dates whose trips can be running now: after midnight, yesterday's still are."""
    today = now.astimezone(JST).date()
    return [today, today - timedelta(days=1)]


def service_day(now: datetime, start: int, end: int) -> date:
    """The service date that puts now inside, or closest to, a trip's running time."""

    def distance(day):
        t = service_seconds(now, day)
        return max(start - t, t - end, 0)

    return min(service_days(now), key=distance)


def hhmm(seconds: int) -> str:
    return f"{seconds // 3600 % 24:02}:{seconds // 60 % 60:02}"


def offset_m(a: Point, b: Point) -> tuple[float, float]:
    """Metres east and north from a to b; flat-earth is fine at bus route scale."""
    return (
        (b[1] - a[1]) * METRES_PER_DEGREE * cos(radians(a[0])),
        (b[0] - a[0]) * METRES_PER_DEGREE,
    )


def measure(line: list[Point]) -> list[float]:
    """Metres from the start of the line to each of its points."""
    return list(accumulate((hypot(*offset_m(a, b)) for a, b in pairwise(line)), initial=0.0))


def project(line: list[Point], marks: list[float], point: Point) -> list[tuple[float, float]]:
    """For each segment of the line: metres along to its closest point, and metres off it."""
    lat, lon = point
    kx = METRES_PER_DEGREE * cos(radians(lat))
    xy = [((b - lon) * kx, (a - lat) * METRES_PER_DEGREE) for a, b in line]
    result = []
    for ((ax, ay), (bx, by)), start in zip(pairwise(xy), marks):
        dx, dy = bx - ax, by - ay
        square = dx * dx + dy * dy
        share = min(1.0, max(0.0, -(ax * dx + ay * dy) / square)) if square else 0.0
        result.append((start + share * square**0.5, hypot(ax + share * dx, ay + share * dy)))
    return result


def match_stops(line: list[Point], marks: list[float], stops: list[Point]) -> list[float]:
    """Metres along the line of each stop, never going backwards.

    Taking the nearest point stop by stop breaks where a route loops or crosses itself, so
    this picks the in-order assignment with the least total squared distance.
    """
    projections = [project(line, marks, stop) for stop in stops]
    costs = [off * off for _, off in projections[0]]
    choices = []
    for before, projection in pairwise(projections):
        best, best_segment = inf, 0
        row, choice = [], []
        for segment, (cost, (along, off)) in enumerate(zip(costs, projection)):
            # Two stops on one segment can still be out of order, so going back costs too.
            back = max(0.0, before[segment][0] - along)
            stay = cost + back * back
            row.append(min(best, stay) + off * off)
            choice.append(segment if stay < best else best_segment)
            if cost < best:
                best, best_segment = cost, segment
        costs = row
        choices.append(choice)
    segment = costs.index(min(costs))
    result = [projections[-1][segment][0]]
    for projection, choice in zip(reversed(projections[:-1]), reversed(choices)):
        segment = choice[segment]
        result.append(projection[segment][0])
    return list(accumulate(reversed(result), max))


def point_at(line: list[Point], marks: list[float], along: float) -> tuple[Point, float | None]:
    """Position and bearing at a distance along the line."""
    i = min(max(bisect_right(marks, along) - 1, 0), len(line) - 2)
    a, b = line[i], line[i + 1]
    length = marks[i + 1] - marks[i]
    if not length:
        return a, None
    share = min(1.0, max(0.0, (along - marks[i]) / length))
    bearing = degrees(atan2(*offset_m(a, b))) % 360
    return (a[0] + share * (b[0] - a[0]), a[1] + share * (b[1] - a[1])), bearing


def distance_at(times: Times, stop_marks: list[float], t: float) -> float:
    """Where the timetable puts the bus at time t, in metres along its line."""
    i = max(bisect_right(times, t, key=lambda time: time[0]) - 1, 0)
    departure = times[i][1]
    if t <= departure or i == len(times) - 1:
        return stop_marks[i]
    share = (t - departure) / (times[i + 1][0] - departure)
    return stop_marks[i] + share * (stop_marks[i + 1] - stop_marks[i])


def time_at(times: Times, stop_marks: list[float], along: float) -> float:
    """When the timetable puts the bus at a distance along its line."""
    i = min(max(bisect_right(stop_marks, along) - 1, 0), len(times) - 2)
    gap = stop_marks[i + 1] - stop_marks[i]
    share = min(1.0, max(0.0, (along - stop_marks[i]) / gap)) if gap else 0.0
    return times[i][1] + share * (times[i + 1][0] - times[i][1])


def locate(
    line: list[Point],
    marks: list[float],
    times: Times,
    stop_marks: list[float],
    point: Point,
    t: float,
) -> float | None:
    """Metres along the trip of a real bus, or None when it is off the route or unclear.

    A road can be used twice by one trip; of the passes that fit the position equally well,
    this takes the one closest to the timetable, unless a second one is just as believable.
    """
    projection = project(line, marks, point)
    offs = [inf, *(off for _, off in projection), inf]
    nearest = min(offs)
    if nearest > OFF_ROUTE_M:
        return None
    # One metre of slack: at a turning point both directions are the same distance away.
    passes = [
        along
        for i, (along, off) in enumerate(projection, 1)
        if off <= nearest + GPS_ERROR_M and off <= min(offs[i - 1], offs[i + 1]) + 1
    ]
    planned = {along: time_at(times, stop_marks, along) for along in passes}
    best = min(passes, key=lambda along: abs(t - planned[along]))
    unclear = any(
        abs(t - other) < PLAUSIBLE_DELAY_S and abs(other - planned[best]) > 60
        for other in planned.values()
    )
    return None if unclear else best


def delay(times: Times, stop_marks: list[float], along: float, t: float) -> int | None:
    """Seconds late (negative: early), to the minute, because timetables are no finer."""
    if t < times[0][1]:
        return None
    if along < stop_marks[0] + TERMINUS_M or along > stop_marks[-1] - TERMINUS_M:
        return None
    late = t - time_at(times, stop_marks, along)
    for (arrival, departure), mark in zip(times, stop_marks):
        if departure > arrival and abs(along - mark) <= GPS_ERROR_M:
            late = max(t - departure, 0) + min(t - arrival, 0)
    return 60 * round(late / 60)
