"""Resolve active BET boundary and marker colors before applying map filters."""
import re
from itertools import count


def _swatches():
    yield from ("#2563eb", "#007d57", "#9b46d5", "#bd4c06", "#078392", "#b12667",
                "#386514", "#845121", "#db2828", "#46529b", "#ab7900", "#008f89")
    for n in count(1):
        yield f"#{(n * 0x9e3779) & 0xffffff:06x}"


def bet_colors(areas, stores):
    """Annotate response copies only. The oldest boundary sets its team's dot."""
    used = {"#000000", "#ffffff", "#717780", "#9ca3af"}
    saved = {(area.get("color") or "").lower() for area in areas}
    choices = (color for color in _swatches() if color not in used and color not in saved)
    teams = {}
    for area in sorted(areas, key=lambda item: item["id"]):
        color = (area.get("color") or "").lower()
        if color in used or not re.fullmatch("#[0-9a-f]{6}", color):
            color = next(choices)
        used.add(color)
        area["display_color"] = color
        if area["team_id"]:
            teams.setdefault(area["team_id"], color)
    for team in sorted({s["bet_team_id"] for s in stores if s["bet_team_id"] and
                        s["latitude"] is not None and s["longitude"] is not None and
                        -90 <= s["latitude"] <= 90 and -180 <= s["longitude"] <= 180}):
        if team not in teams:
            teams[team] = next(choices)
            used.add(teams[team])
    return teams
