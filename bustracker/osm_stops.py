"""Bus stops from OpenStreetMap, for the routes whose operators publish no open timetable.

They change rarely, so they are kept as a file. Run `python -m bustracker.osm_stops` to renew it.
"""

import json
from collections import defaultdict
from pathlib import Path

import httpx

FILE = Path(__file__).with_suffix(".json")
QUERY = """[out:json][timeout:120][bbox:26.05,127.55,26.92,128.40];
(node["highway"="bus_stop"];rel["type"="route"]["route"="bus"];);
out body;"""


def number_first(route: str) -> tuple:
    return (not route.isdigit(), int(route) if route.isdigit() else 0, route)


def main() -> None:
    r = httpx.post(
        "https://overpass-api.de/api/interpreter",
        data={"data": QUERY},
        headers={"Accept": "application/json", "User-Agent": "okinawa-bus-tracker"},
        timeout=150,
    )
    r.raise_for_status()
    found = r.json()["elements"]
    routes = defaultdict(set)
    for relation in found:
        if relation["type"] == "relation" and "ref" in relation["tags"]:
            for member in relation["members"]:
                routes[member["type"], member["ref"]].add(relation["tags"]["ref"])
    stops = [
        {
            "name_ja": n["tags"].get("name"),
            "name_en": n["tags"].get("name:en"),
            "lat": round(n["lat"], 6),
            "lon": round(n["lon"], 6),
            "routes": sorted(routes["node", n["id"]], key=number_first),
        }
        for n in found
        if n["type"] == "node"
    ]
    if not stops or not routes:
        raise SystemExit("stops or routes missing in the answer, file left as it was")
    lines = ",\n".join(json.dumps(stop, ensure_ascii=False) for stop in stops)
    FILE.write_text(f"[\n{lines}\n]\n")


if __name__ == "__main__":
    main()
