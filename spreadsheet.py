"""Seats and classes from personal flight spreadsheets, which say more than FlightMemory does.

FlightMemory only knows Economy, Premium Economy, Business and First; the spreadsheets have the airline's
own name (Economy Plus, Comfort Plus, Business Polaris). Seats come from here when FlightMemory has none.

sources/spreadsheets.json (git-ignored, so the paths stay off the public site) maps a site slug to an .xls file:
    {"slug": "~/path/to/flights.xls"}
Its "flights" sheet has, from row 4: B date, D flight number, E-G airports, J seat, L class.
A third airport in G is a second leg flown in the same seat. A row with only G (no date) is the
next leg of the flight above, with its own seat.
"""
import collections
import datetime
import json
import re
from pathlib import Path

from tools import xls

SEAT = re.compile(r"\d{1,2}[A-L](?![A-Z])")
CLASS_NAMES = {                              # spreadsheet class -> name to show, where they differ
    "Economy extra legroom": "Extra Legroom",
    "Business <Premier>": "Business",
    "Business (Saga Premium)": "Saga Premium",
    "Business (Comfort)": "Comfort",
}


def digits(s):
    return re.sub(r"\D", "", str(s)).lstrip("0")


def clean_seat(seat):
    """A real seat number, or "". "6A&D" is two seats: keep the first. Quoted ones ("11A") are only
    roughly where someone sat on a plane without seat numbers."""
    m = SEAT.match(str(seat).strip().upper())
    return m.group(0) if m else ""


def legs(path):
    """Every leg in the spreadsheet: (date, flight number, from, to, seat, class)."""
    cells = xls.read(path)[0]["flights"]
    out, prev = [], None
    for r in range(3, max(r for r, _ in cells) + 1):
        row = [cells.get((r, c), ("",))[0] for c in range(12)]
        date, no, seat, cls = row[1], row[3], clean_seat(row[9]), str(row[11]).strip()
        no = digits(int(no) if isinstance(no, float) else no)
        cls = CLASS_NAMES.get(cls, cls)
        a, b, c = (str(row[k]).strip().upper() for k in (4, 5, 6))
        if isinstance(date, float) and a and b:
            day = (datetime.date(1899, 12, 30) + datetime.timedelta(int(date))).isoformat()
            out.append((day, no, a, b, seat, cls))
            if c:
                out.append((day, no, b, c, seat, cls))
            prev = (day, no, c or b)
        elif prev and c and not date and not a:
            prev = (prev[0], no or prev[1], prev[2])
            out.append((*prev, c, seat, cls))
            prev = (prev[0], prev[1], c)
    return out


def find(rows, f):
    """The spreadsheet leg for a flight, or None if that isn't clear."""
    same = [r for r in rows if r[0] == f["date"]]
    # Same airports; else same number and one airport the same (the sheet says IST for old Atatürk, ISL here).
    hit = [r for r in same if r[2:4] == (f["from"], f["to"])]
    if len(hit) > 1:
        hit = [r for r in hit if r[1] == digits(f["flight"])]
    if not hit:
        hit = [r for r in same if r[1] and r[1] == digits(f["flight"]) and (r[2] == f["from"] or r[3] == f["to"])]
    if not hit and re.fullmatch(r"\d{4}-\d\d-\d\d", f["date"]):     # a second leg after midnight has the first leg's date in the sheet
        day = (datetime.date.fromisoformat(f["date"]) - datetime.timedelta(1)).isoformat()
        hit = [r for r in rows if r[0] == day and r[1] and r[1:4] == (digits(f["flight"]), f["from"], f["to"])]
    return hit[0] if len({r[4:] for r in hit}) == 1 else None


def fill(flights, slug, sources, old):
    """Put the spreadsheet's class on each flight, and its seat where FlightMemory has none.
    If it can't be read, keep the ones already published. Returns notes to print."""
    conf = sources / "spreadsheets.json"
    path = json.loads(conf.read_text()).get(slug) if conf.exists() else None
    try:
        if not path:
            raise FileNotFoundError
        rows = legs(Path(path).expanduser())
    except Exception as e:
        key = lambda f: (f["date"], f["from"], f["to"], f["flight"])
        count, kept = collections.Counter(map(key, old)), 0
        before = {key(f): f for f in old if count[key(f)] == 1}      # old flights dated only by year can look alike
        for f in flights:
            b = before.get(key(f), {})
            seat, cls = f["seat"] or b.get("seat", ""), b.get("cls") or f["cls"]
            kept += (seat, cls) != (f["seat"], f["cls"])
            f["seat"], f["cls"] = seat, cls
        return [f"spreadsheet not read ({type(e).__name__}); kept the published seat or class on {kept} flights"] if path or kept else []
    start, notes = min(r[0] for r in rows), []
    for f in flights:
        r = find(rows, f)
        if r:
            f["seat"], f["cls"] = f["seat"] or r[4], r[5] or f["cls"]
        elif f["date"] >= start:
            notes.append(f"no spreadsheet row for {f['date']} {f['from']}-{f['to']}, so FlightMemory's class" + ("" if f["seat"] else " and no seat"))
    return notes
