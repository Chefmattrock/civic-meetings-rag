"""
Generate jurisdictions_seed.csv from public reference data.

Defaults to Massachusetts-only for the current pilot. Pass --state to change
or --all-states to regenerate the nationwide file.
"""

import argparse
import csv
import io
import urllib.request
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parents[2] / "data"
OUTPUT = DATA_DIR / "jurisdictions_seed.csv"

PLACES_URL = (
    "https://raw.githubusercontent.com/grammakov/USA-cities-and-states"
    "/master/us_cities_states_counties.csv"
)

# Massachusetts has 39 cities; remaining incorporated places are towns.
MA_CITIES = frozenset(
    {
        "Agawam",
        "Amesbury",
        "Attleboro",
        "Barnstable",
        "Beverly",
        "Boston",
        "Cambridge",
        "Chelsea",
        "Chicopee",
        "Easthampton",
        "Everett",
        "Fall River",
        "Fitchburg",
        "Framingham",
        "Gardner",
        "Gloucester",
        "Greenfield",
        "Haverhill",
        "Holyoke",
        "Lawrence",
        "Leominster",
        "Lowell",
        "Lynn",
        "Malden",
        "Marlborough",
        "Medford",
        "Melrose",
        "Methuen",
        "New Bedford",
        "Newburyport",
        "Newton",
        "North Adams",
        "Northampton",
        "Peabody",
        "Pittsfield",
        "Quincy",
        "Revere",
        "Salem",
        "Somerville",
        "Southbridge",
        "Springfield",
        "Taunton",
        "Westfield",
        "West Springfield",
        "Weymouth",
        "Woburn",
        "Worcester",
    }
)

MA_COUNTIES = (
    "Barnstable",
    "Berkshire",
    "Bristol",
    "Dukes",
    "Essex",
    "Franklin",
    "Hampden",
    "Hampshire",
    "Middlesex",
    "Nantucket",
    "Norfolk",
    "Plymouth",
    "Suffolk",
    "Worcester",
)


def ma_jurisdiction_type(place_name: str) -> str:
    if place_name in MA_CITIES:
        return "city"
    return "town"


def download_places_and_counties(state_filter: str | None) -> list[dict[str, str]]:
    """Download places and counties, optionally limited to one state."""
    rows: list[dict[str, str]] = []
    try:
        with urllib.request.urlopen(PLACES_URL, timeout=60) as resp:
            content = resp.read().decode("utf-8", errors="replace")
        reader = csv.DictReader(io.StringIO(content), delimiter="|")
        city_seen: set[tuple[str, str]] = set()
        county_seen: set[tuple[str, str]] = set()

        for row in reader:
            city = (row.get("City") or "").strip()
            state = (row.get("State short") or "").strip().upper()
            county = (row.get("County") or "").strip()

            if state_filter and state != state_filter:
                continue

            if city and state and len(state) == 2:
                city_key = (city, state)
                if city_key not in city_seen:
                    city_seen.add(city_key)
                    jtype = ma_jurisdiction_type(city) if state == "MA" else "city"
                    rows.append(
                        {
                            "name": city,
                            "state": state,
                            "fips_code": "",
                            "jurisdiction_type": jtype,
                            "population": "",
                            "official_website": "",
                        }
                    )

            if county and state and len(state) == 2:
                county_name = county.title()
                county_key = (county_name, state)
                if county_key not in county_seen:
                    county_seen.add(county_key)
                    rows.append(
                        {
                            "name": county_name,
                            "state": state,
                            "fips_code": "",
                            "jurisdiction_type": "county",
                            "population": "",
                            "official_website": "",
                        }
                    )

        print(f"Downloaded {len(city_seen)} places and {len(county_seen)} counties")
    except Exception as e:
        print(f"Warning: could not download places: {e}")
    return rows


def embedded_ma_places() -> list[dict[str, str]]:
    """Ensure all MA counties are present even if download fails."""
    rows = [
        {
            "name": name,
            "state": "MA",
            "fips_code": "",
            "jurisdiction_type": "county",
            "population": "",
            "official_website": "",
        }
        for name in MA_COUNTIES
    ]
    rows.append(
        {
            "name": "Boston",
            "state": "MA",
            "fips_code": "25025",
            "jurisdiction_type": "city",
            "population": "",
            "official_website": "https://www.boston.gov",
        }
    )
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate jurisdictions seed CSV")
    parser.add_argument(
        "--state",
        default="MA",
        help="Two-letter state code to include (default: MA)",
    )
    parser.add_argument(
        "--all-states",
        action="store_true",
        help="Include all US states (nationwide seed)",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=OUTPUT,
        help="Where to write the CSV (default: data/jurisdictions_seed.csv, which replaces the shipped seed)",
    )
    args = parser.parse_args()

    state_filter = None if args.all_states else args.state.upper()

    args.output.parent.mkdir(parents=True, exist_ok=True)
    rows: list[dict[str, str]] = []
    if state_filter == "MA":
        rows.extend(embedded_ma_places())
    rows.extend(download_places_and_counties(state_filter))

    seen: set[tuple[str, str, str]] = set()
    unique: list[dict[str, str]] = []
    for row in rows:
        key = (row["name"], row["state"], row.get("fips_code") or "")
        if key in seen:
            continue
        seen.add(key)
        unique.append(row)

    fieldnames = ["name", "state", "fips_code", "jurisdiction_type", "population", "official_website"]
    with args.output.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(unique)

    scope = "all states" if args.all_states else state_filter
    print(f"Wrote {len(unique)} jurisdictions ({scope}) to {args.output}")


if __name__ == "__main__":
    main()
