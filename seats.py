"""Seat numbers from a personal spreadsheet, for people whose FlightMemory has none.

sources/seats.json (git-ignored, so the path stays off the public site) maps a site slug to an .xls file:
    {"slug": "~/path/to/flights.xls"}
Its "flights" sheet has, from row 4: B date, D flight number, E-G airports, J seat.
A third airport in G is a second leg flown in the same seat. A row with only G (no date) is the
next leg of the flight above, with its own seat.
"""
import datetime
import json
import re
from pathlib import Path

from tools import xls

SEAT = re.compile(r"\d{1,2}[A-L](?![A-Z])")


def digits(s):
    return re.sub(r"\D", "", str(s)).lstrip("0")


def clean(seat):
    """A real seat number, or "". "6A&D" is two seats: keep the first. Quoted ones ("11A") are only
    roughly where someone sat on a plane without seat numbers."""
    m = SEAT.match(str(seat).strip().upper())
    return m.group(0) if m else ""


def legs(path):
    """Every leg in the spreadsheet: (date, flight number, from, to, seat)."""
    cells = xls.read(path)[0]["flights"]
    out, prev = [], None
    for r in range(3, max(r for r, _ in cells) + 1):
        row = [cells.get((r, c), ("",))[0] for c in range(10)]
        date, no, seat = row[1], row[3], clean(row[9])
        no = digits(int(no) if isinstance(no, float) else no)
        a, b, c = (str(row[k]).strip().upper() for k in (4, 5, 6))
        if isinstance(date, float) and a and b:
            day = (datetime.date(1899, 12, 30) + datetime.timedelta(int(date))).isoformat()
            out.append((day, no, a, b, seat))
            if c:
                out.append((day, no, b, c, seat))
            prev = (day, no, c or b)
        elif prev and c and not date and not a:
            prev = (prev[0], no or prev[1], prev[2])
            out.append((*prev, c, seat))
            prev = (prev[0], prev[1], c)
    return out


def fill(flights, slug, sources, old):
    """Give flights without a seat the spreadsheet's. If it can't be read, keep the seats already
    published. Returns notes to print."""
    conf = sources / "seats.json"
    path = json.loads(conf.read_text()).get(slug) if conf.exists() else None
    if not path and not any(f.get("seat") for f in old):
        return []
    try:
        if not path:
            raise FileNotFoundError("sources/seats.json")
        rows = legs(Path(path).expanduser())
    except Exception as e:
        key = lambda f: (f["date"], f["from"], f["to"], f["flight"])
        before = {key(f): f.get("seat", "") for f in old}
        lost = [f for f in flights if not f["seat"] and before.get(key(f))]
        for f in lost:
            f["seat"] = before[key(f)]
        return [f"seat spreadsheet not read ({type(e).__name__}); kept {len(lost)} seats already published"] if path or lost else []
    notes = []
    for f in flights:
        if f["seat"]:
            continue
        same = [r for r in rows if r[0] == f["date"]]
        # Same airports; else same number and one airport the same (the sheet says IST for old Atatürk, ISL here).
        hit = [r for r in same if r[2:4] == (f["from"], f["to"])]
        if len(hit) > 1:
            hit = [r for r in hit if r[1] == digits(f["flight"])]
        if not hit:
            hit = [r for r in same if r[1] and r[1] == digits(f["flight"]) and (r[2] == f["from"] or r[3] == f["to"])]
        if len(hit) == 1:
            f["seat"] = hit[0][4]
        else:
            notes.append(f"no spreadsheet row for {f['date']} {f['from']}-{f['to']}, so no seat")
    return notes
