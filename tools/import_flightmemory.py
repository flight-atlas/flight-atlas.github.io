#!/usr/bin/env python3
"""Convert a FlightMemory flight list into docs/<slug>/flights.json.

Accepts either format saved in sources/:
  * TSV with a header row (no, date, from, to, airline, flight, aircraft, class, ...)
    -- what the in-browser export of FlightMemory's FlightData list produces.
  * The older space-separated text: <no> <YYYY-MM-DD> <FROM> <TO> <airline...> <flight no> <aircraft...> [class]

Two-letter airline codes are turned into names with tools/airline_codes.json.

Usage:  python3 tools/import_flightmemory.py sources/<slug>-flightmemory.txt <slug>
Replaces that user's flights.json and prints any airport codes missing from docs/data/airports.json.
"""
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
src, slug = Path(sys.argv[1]), sys.argv[2]
airports = {a[0] for a in json.loads((ROOT / "docs/data/airports.json").read_text())["airports"]}
codes = json.loads((ROOT / "tools/airline_codes.json").read_text())
CLASSES = {"Economy", "Premium Economy", "Business", "First"}


def clean(s):
    s = (s or "").replace("Â", "").replace(" ", " ").strip()
    return s


def airline_name(a, date=""):
    a = clean(a)
    v = codes.get(a, a)
    if isinstance(v, list):                  # code reused over time: [[since-date, name], ...], oldest first
        return next((n for since, n in reversed(v) if (date or "9999") >= since), v[0][1])
    return v


lines = src.read_text(encoding="utf8").splitlines()
rows = []
if lines and lines[0].startswith("no\t"):
    for r in csv.DictReader(lines, delimiter="\t"):
        rows.append((r["no"], r["date"], r["from"], r["to"], r["airline"], r["flight"], r["aircraft"], r["class"]))
else:
    for line in lines:
        t = line.split()
        if not t:
            continue
        rest = t[4:]
        cls = rest.pop() if rest and rest[-1] in CLASSES else ""
        i = next((i for i, x in enumerate(rest) if x.isdigit()), len(rest))
        rows.append((t[0], t[1], t[2], t[3], " ".join(rest[:i]), rest[i] if i < len(rest) else "", " ".join(rest[i + 1:]), cls))

flights, missing = [], set()
for n, date, frm, to, airline, fno, aircraft, cls in rows:
    flights.append({
        "id": f"fm{int(n):04d}", "date": clean(date), "from": clean(frm), "to": clean(to),
        "airline": airline_name(airline, clean(date)), "flight": clean(fno), "aircraft": clean(aircraft), "cls": clean(cls),
    })
    missing.update(c for c in (frm, to) if c not in airports)

out = ROOT / "docs" / slug / "flights.json"
out.parent.mkdir(parents=True, exist_ok=True)
out.write_text(json.dumps({"version": 1, "flights": flights}, ensure_ascii=False, separators=(",", ":")) + "\n")
print(f"wrote {len(flights)} flights to {out.relative_to(ROOT)}")
if missing:
    print("airports not in docs/data/airports.json:", ", ".join(sorted(missing)))
