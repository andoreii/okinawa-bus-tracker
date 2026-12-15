"""Bus stops from OpenStreetMap, for the routes whose operators publish no open timetable.

They change rarely, so they are kept as a file. Run `python -m bustracker.osm_stops` to renew it.
"""

import json
from pathlib import Path

import httpx

FILE = Path(__file__).with_suffix(".json")
QUERY = """[out:json][timeout:120];
node["highway"="bus_stop"](26.05,127.55,26.92,128.40);
out body;"""


def main() -> None:
    r = httpx.post(
        "https://overpass-api.de/api/interpreter",
        data={"data": QUERY},
        headers={"Accept": "application/json", "User-Agent": "okinawa-bus-tracker"},
        timeout=150,
    )
    r.raise_for_status()
    stops = [
        [n["tags"].get("name:en") or n["tags"].get("name"), round(n["lat"], 6), round(n["lon"], 6)]
        for n in r.json()["elements"]
    ]
    if not stops:
        raise SystemExit("no stops returned, file left as it was")
    lines = ",\n".join(json.dumps(stop, ensure_ascii=False) for stop in stops)
    FILE.write_text(f"[\n{lines}\n]\n")


if __name__ == "__main__":
    main()
