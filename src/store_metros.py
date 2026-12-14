"""Approximate planning groups using local city anchors, without geocoding requests."""

from collections import Counter
from functools import lru_cache
from math import isfinite

from src.city_anchors import city_center_for
from src.maps import haversine_miles

# Regional hubs for planning, not administrative boundaries. Nearby twin cities
# share a label but each remains a candidate for the nearest-center calculation.
HUBS = {
    "OH": "Cincinnati|Dayton|Columbus|Cleveland|Akron/Canton|Toledo|Youngstown",
    "IN": "Indianapolis|Fort Wayne|South Bend|Evansville",
    "KY": "Louisville|Lexington|Bowling Green",
    "WV": "Charleston|Huntington|Morgantown|Parkersburg",
    "MI": "Detroit|Grand Rapids|Lansing|Flint|Kalamazoo|Traverse City",
    "PA": "Pittsburgh|Erie|Harrisburg|Scranton|Philadelphia|Allentown",
    "IL": "Chicago|Peoria|Springfield|Rockford|Champaign",
    "WI": "Milwaukee|Madison|Green Bay",
    "MN": "Minneapolis/Saint Paul|Duluth",
    "MO": "Kansas City|Saint Louis|Springfield",
    "IA": "Des Moines|Cedar Rapids|Davenport",
    "TN": "Nashville|Memphis|Knoxville|Chattanooga",
    "GA": "Atlanta|Savannah|Augusta|Macon",
    "FL": "Tampa|Orlando|Miami|Jacksonville|Fort Myers|Tallahassee|Pensacola",
    "NC": "Charlotte|Raleigh/Durham|Greensboro|Asheville|Wilmington",
    "SC": "Greenville|Columbia|Charleston|Myrtle Beach",
    "VA": "Richmond|Norfolk|Roanoke",
    "DC": "Washington",
    "MD": "Baltimore",
    "NY": "New York|Buffalo|Rochester|Albany|Syracuse",
    "NJ": "Trenton|Atlantic City",
    "MA": "Boston|Springfield|Worcester",
    "CT": "Hartford|New Haven",
    "RI": "Providence",
    "ME": "Portland|Bangor",
    "NH": "Manchester",
    "VT": "Burlington",
    "AL": "Birmingham|Huntsville|Montgomery|Mobile",
    "MS": "Jackson|Gulfport",
    "LA": "New Orleans|Baton Rouge|Shreveport",
    "AR": "Little Rock|Fayetteville",
    "TX": "Dallas/Fort Worth|Houston|Austin|San Antonio|El Paso|Lubbock|Amarillo|Corpus Christi",
    "OK": "Oklahoma City|Tulsa",
    "KS": "Wichita|Topeka",
    "NE": "Omaha|Lincoln",
    "ND": "Fargo|Bismarck",
    "SD": "Sioux Falls|Rapid City",
    "MT": "Billings|Missoula",
    "WY": "Cheyenne|Casper",
    "CO": "Denver|Colorado Springs|Fort Collins",
    "NM": "Albuquerque|Santa Fe",
    "UT": "Salt Lake City",
    "ID": "Boise|Idaho Falls",
    "AZ": "Phoenix|Tucson|Flagstaff",
    "NV": "Las Vegas|Reno",
    "CA": "Los Angeles|San Diego|San Francisco/Oakland|San Jose|Sacramento|Fresno|Bakersfield|Riverside",
    "OR": "Portland|Eugene|Medford",
    "WA": "Seattle/Tacoma|Spokane|Yakima",
    "AK": "Anchorage|Fairbanks",
    "HI": "Honolulu",
}


@lru_cache(maxsize=1)
def centers():
    return [
        (lat, lon, f"{group}, {state}")
        for state, groups in HUBS.items()
        for group in groups.split("|")
        for city in group.split("/")
        for lat, lon in [city_center_for(city, state) or (None, None)]
        if lat is not None
    ]


def group_stores(rows):
    points = []
    for row in rows:
        lat, lon = row["latitude"], row["longitude"]
        row["metro"] = None
        if (
            lat is None
            or lon is None
            or not isfinite(lat)
            or not isfinite(lon)
            or abs(lat) > 90
            or abs(lon) > 180
            or (lat == lon == 0)
        ):
            row["latitude"] = row["longitude"] = None
            continue
        points.append(row)

    # Beyond 75 miles use a local store city as a hub. Pick the most represented
    # cities first so sparse regions don't produce a bubble for every suburb.
    hubs = list(centers())
    frequency = Counter((r["city"], r["state"]) for r in points)
    for row in sorted(
        points, key=lambda r: (-frequency[r["city"], r["state"]], r.get("id", r["store_number"]))
    ):
        lat, lon = row["latitude"], row["longitude"]
        distance, name = min(
            ((haversine_miles(lat, lon, y, x), name) for y, x, name in hubs if abs(lat - y) < 1.2),
            default=(float("inf"), None),
        )
        if distance > 75:
            name = ", ".join(filter(None, (row["city"], row["state"]))) if row["city"] else "Outlying stores"
            hubs.append((lat, lon, name))
        row["metro"] = name
    return rows
