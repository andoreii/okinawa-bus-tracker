# Okinawa bus tracker

A live map of buses in Okinawa, Japan, and a running measurement of how late they are.

![Map of Okinawa with live, old and timetable buses](docs/map.png)

Several bus operators in Okinawa publish open data, but the live feeds only say where a bus is
right now. They keep no history, so they cannot tell you which routes run late. This project
saves every position, works out when each bus reached each stop, and compares that with the
timetable.

## What it covers

| Operator | Live positions | Timetable |
|---|---|---|
| Nanjo N-Bus | yes | yes |
| Tokyo Bus (Okinawa routes) | yes | yes |
| Iriomote Kotsu | yes | yes |
| Yanbaru Express Bus | feed is online but was empty in December 2026 | yes |
| Okinawa Bus | none found | yes, but without the routes it shares with Ryukyu Bus |
| Toyo Bus | none found | yes |
| 14 town, shuttle and highway buses | none found | yes |
| Naha Bus, Ryukyu Bus | none found | none found |

The map never mixes the two kinds of data up. A bus is **live** (GPS from the last 2 minutes),
**stale** (the last GPS is up to an hour old) or **scheduled** (no GPS, placed where the timetable
says it should be).

Bus stops fade in as you zoom. Select one to see its next buses, with the delay where a bus sends GPS.
Stops with no open timetable show their route numbers only. Those come from OpenStreetMap
(`python -m bustracker.osm_stops` renews them).

## How it works

```mermaid
flowchart LR
    live[Live feeds<br>GTFS-Realtime] -->|every 15 s| collector
    static[Timetables<br>GTFS] -->|daily check| collector
    collector --> raw[(Postgres<br>raw tables)]
    raw -->|dbt, hourly| marts[(Delay tables)]
    raw --> api[FastAPI]
    marts --> api
    api --> map[Map<br>MapLibre]
```

- **Collector** (`bustracker/collect.py`): polls each feed on its own thread. It records every
  poll, including failures, respects rate limits, and queues data in memory while the database
  is away.
- **Timetables** (`bustracker/load_gtfs.py`): each version is stored separately. Operators reuse
  and replace trip ids, so every position is tied to the timetable that was current when it was
  saved.
- **Analysis** (`dbt/`): turns positions into arrivals, delays, route reliability, trip coverage
  and feed health.
- **API and map** (`bustracker/api.py`, `web/`): live, stale and scheduled buses, route lines and
  the reliability table.

![One bus with its route, stops and delay](docs/route.png)

## How a delay is measured

Positions arrive every 15 seconds or so, and a bus can cross a stop between two of them. An
arrival is therefore the moment the straight line between two positions first comes within 80 m
of the stop. At the first stop it is the last moment in range, because buses wait there.

- The two positions must be at most 2 minutes apart. Longer gaps give no arrival, not a guess.
- Routes that pass a stop twice are matched by stop order. Matching by the timetable would make
  late buses look on time.
- Delays over 30 minutes early or an hour late are dropped. The case seen so far was a bus still
  logged in to a trip it had finished.
- A trip counts as missing only if the collector was running for the whole trip.

On time means from 1 minute early to 5 minutes late.

## Run it

With Docker:

```bash
docker compose up -d --build
```

Then open http://localhost:8000. Buses appear after the first poll, delays after the first
hourly analysis run that has enough data.

Tests start their own Postgres, so they need only [uv](https://docs.astral.sh/uv/):

```bash
uv run pytest
```

## Known limits

- Routes 20, 28, 29, 62, 120 and 228 through Kadena are missing. Ryukyu Bus runs them, some jointly
  with Okinawa Bus, and no open timetable includes them.
- Okinawa Bus, Toyo Bus, Naha Bus and Ryukyu Bus have no open live feed. The reliability numbers
  describe the smaller operators, not Okinawa as a whole.
- Delay needs GPS and a trip id. Some Tokyo Bus vehicles report no trip.
- A timetable change is noticed within a day, so delays can be wrong on the day of a change.
- The analysis rebuilds everything each time. That is fine for months of data, not for years.

## Data

Live positions and timetables come from [OTTOP](https://www.ottop.org/gtfs-opendata) and the
[GTFS Data Repository](https://gtfs-data.jp) (Yanbaru Express Bus), licensed by the operators
under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). `bustracker/osm_stops.json` is
© [OpenStreetMap contributors](https://www.openstreetmap.org/copyright), under the
[ODbL](https://opendatacommons.org/licenses/odbl/). Delays and scheduled positions
are calculated by this project and are not official.
