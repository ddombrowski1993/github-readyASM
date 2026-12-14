"""Small vector figures from the already audience-filtered report rows."""

from math import cos, radians

NAVY = "#153553"
GREEN = "#05775D"


def draw_visual(page, table, y, left, usable):
    rows = table["rows"]
    page.saveState()
    try:
        if table["visual"] == "stops":
            return stops(page, rows, y, left, usable)
        return distance(page, rows, y, left, usable)
    finally:
        page.restoreState()


def distance(page, rows, y, x, width):
    measured = [r["Miles"] for r in rows if isinstance(r.get("Miles"), (int, float))]
    if not measured:
        return y
    height = 112
    baseline = y - height - 30
    maximum = max(measured)
    stride = (width - 48) / len(rows)
    page.setFillColor(NAVY)
    page.setFont("Helvetica-Bold", 10)
    page.drawString(x, y - 10, "Reported miles by period   /   Gray ticks indicate unavailable mileage")
    page.setFont("Helvetica", 8)
    page.drawString(x, baseline + height - 3, f"{maximum:,.1f}")
    page.drawString(x, baseline, "0")
    page.setStrokeColor("#D4E0E4")
    page.line(x + 45, baseline, x + width, baseline)
    for i, r in enumerate(rows):
        pos = x + 46 + i * stride
        miles = r.get("Miles")
        page.setFillColor(GREEN if miles is not None else "#8795A4")
        if miles is not None:
            page.rect(pos, baseline, stride * 0.8, height * miles / (maximum or 1), stroke=0, fill=1)
        else:
            page.rect(pos, baseline - 3, stride * 0.8, 3, stroke=0, fill=1)
        if i % max(1, int(75 / stride) + 1) == 0:
            page.setFillColor(NAVY)
            page.drawString(pos, baseline - 14, str(r.get("Date") or r.get("Start"))[:10])
    return baseline - 25


def stops(page, rows, y, x, width):
    points = [r for r in rows if r.get("Kind") == "stop"]
    visible = [r for r in points if r.get("Lat") is not None and r.get("Lon") is not None]
    if not visible or len({(r["Vehicle"], r["Date"]) for r in points}) != 1:
        return y
    bottom = y - 175
    page.setFillColor(NAVY)
    page.setFont("Helvetica-Bold", 10)
    page.drawString(x, y - 12, "Recorded stop order   /   North up   /   Lines connect recorded locations only")
    page.setFillColor("#EFF6F7")
    page.rect(x, bottom, width, 150, fill=1, stroke=0)
    latitudes = [r["Lat"] for r in visible]
    longitudes = [r["Lon"] for r in visible]
    latitude = (max(latitudes) + min(latitudes)) / 2
    longitude = (max(longitudes) + min(longitudes)) / 2
    ratio = cos(radians(latitude))
    scale = min(
        (width - 42) / max((max(longitudes) - min(longitudes)) * ratio, 1e-6),
        112 / max(max(latitudes) - min(latitudes), 1e-6),
    )
    positions, previous = {}, None
    for row in sorted(points, key=lambda r: r["Number"]):
        if row["Lat"] is None or row["Lon"] is None:
            previous = None
            continue
        pos = (
            x + width / 2 + scale * (row["Lon"] - longitude) * ratio,
            bottom + 75 + scale * (row["Lat"] - latitude),
        )
        if previous:
            page.setStrokeColor("#80A8A3")
            page.line(*previous, *pos)
        positions.setdefault(pos, []).append(row["Number"])
        previous = pos
    for (cx, cy), numbers in positions.items():
        page.setFillColor(GREEN)
        page.circle(cx, cy, 10, fill=1, stroke=0)
        page.setFillColor("#FFFFFF")
        page.setFont("Helvetica-Bold", 8)
        page.drawCentredString(cx, cy - 3, str(numbers[0]) + ("+" if len(numbers) > 1 else ""))
    page.setFillColor(NAVY)
    page.setFont("Helvetica", 8)
    page.drawString(
        x,
        bottom - 11,
        "+ repeated location. Private and unavailable coordinates omitted. See numbered records for times and location sources.",
    )
    return bottom - 22
