#!/usr/bin/env python3
"""Sync everyone's flights from FlightMemory and publish the site.

    ./sync              fetch all flights, rebuild, commit and push if anything changed
    ./sync --dry-run    fetch and report what changed, but don't write, commit or push
    ./sync --setup      store each person's FlightMemory and logbook passwords in the macOS keychain
                        (asks before changing a saved one)
    ./sync --setup-flightmemory   re-enter the FlightMemory passwords only
    ./sync --force      accept a sync that would remove many flights (normally refused)

Passwords never live in this project: they are read from the macOS keychain
(service "flight-atlas-flightmemory", account = FlightMemory username; and
service "flight-atlas-logbook", account = site slug, for the password that
hides dates and flight numbers on the public site; see logbook.py).
Uses only the Python standard library.
"""
import csv
import html.parser
import http.cookiejar
import itertools
import json
import re
import subprocess
import sys
import urllib.parse
import urllib.request
from pathlib import Path

import logbook
import spreadsheet

ROOT = Path(__file__).resolve().parent
DOCS = ROOT / "docs"
SOURCES = ROOT / "sources"
CACHE = ROOT / "dl"                          # git-ignored downloads (OurAirports, OpenFlights)
AIRPORTS_JSON = DOCS / "data" / "airports.json"
AIRLINE_CODES = ROOT / "tools" / "airline_codes.json"
AIRLINE_NAMES = ROOT / "tools" / "airline_names.json"   # preferred spelling for each airline
KEYCHAIN_SERVICE = "flight-atlas-flightmemory"
LOGBOOK_SERVICE = "flight-atlas-logbook"
BASE = "https://www.flightmemory.com"
PAGE = 50
CLASSES = {"economy": "Economy", "economyplus": "Premium Economy", "premium economy": "Premium Economy", "business": "Business", "first": "First"}
USER_AGENT = "flight-atlas-sync/1.0"


def say(msg=""):
    print(msg, flush=True)


# ---------------------------------------------------------------- keychain

def keychain_password(account, service=KEYCHAIN_SERVICE):
    r = subprocess.run(["security", "find-generic-password", "-s", service, "-a", account, "-w"],
                       capture_output=True, text=True)
    return r.stdout.rstrip("\n") if r.returncode == 0 else None


def setup(users, only=None):
    say("Stores passwords in your Mac's keychain. Typing is hidden.\n")
    for u in users:
        for service, acct, what in [(KEYCHAIN_SERVICE, u.get("flightmemory"), "FlightMemory password for"),
                                    (LOGBOOK_SERVICE, u["slug"], "Logbook password (unlocks dates, flight numbers, tail numbers, seats and classes on the site) for")]:
            if not acct or (only and service != only):
                continue
            if keychain_password(acct, service) is not None and only != service and \
                    input(f"{what} {acct} is saved. Change it? [y/N] ").strip().lower() not in ("y", "yes"):
                continue
            say(f"{what} {acct}:")
            subprocess.run(["security", "add-generic-password", "-U", "-s", service, "-a", acct, "-w"])
            say()
    say("Done. Now run ./sync")


# ---------------------------------------------------------------- FlightMemory

class Rows(html.parser.HTMLParser):
    """Collects table rows as lists of cells; each cell is a list of its text pieces."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows, self.stack = [], []        # stack of open rows: [cells, current cell or None]

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.stack.append([[], None])
        elif tag in ("td", "th") and self.stack:
            row = self.stack[-1]
            row[1] = []
            row[0].append(row[1])

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self.stack:
            self.stack[-1][1] = None
        elif tag == "tr" and self.stack:
            self.rows.append(self.stack.pop()[0])

    def handle_data(self, data):
        if self.stack and self.stack[-1][1] is not None:
            s = re.sub(r"[\s ]+", " ", data).strip()
            if s:
                self.stack[-1][1].append(s)


def decode(raw):
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("iso-8859-1")


class FlightMemory:
    def __init__(self, username, password):
        self.username = username
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self.opener.addheaders = [("User-Agent", USER_AGENT)]
        self._login(password)

    def _get(self, url, data=None):
        body = urllib.parse.urlencode(data).encode() if data else None
        with self.opener.open(url, body, timeout=60) as r:
            return decode(r.read())

    def _login(self, password):
        page = self._get(BASE + "/signin/", {"go": "login", "username": self.username, "passwort": password})
        if "go=check" in page:                    # "your userdata is correct" interstitial
            page = self._get(BASE + "/signin/?go=check")
        if "go=logout" not in page:
            raise SystemExit(f"Could not sign in to FlightMemory as {self.username}. "
                             f"Check the password with ./sync --setup")

    def flights(self):
        found = {}
        pos = 0
        while True:
            p = Rows()
            p.feed(self._get(f"{BASE}/signin/?go=flugdaten&dbpos={pos}"))
            new = 0
            for cells in p.rows:
                if len(cells) < 10 or not cells[0] or not re.fullmatch(r"\d+", cells[0][0]):
                    continue
                n = int(cells[0][0])
                if n not in found:
                    new += 1
                found[n] = cells[:10]
            if not new:
                break
            pos += PAGE
        return [to_record(n, c) for n, c in sorted(found.items())]


def aircraft_name(name):
    """FlightMemory spells McDonnell Douglas types "McDonnell Douglas-10-30", "McDonnell Douglas-82".
    Use the usual names instead: DC-9 and DC-10 for the Douglas-era models, MD- for the rest."""
    m = re.fullmatch(r"McDonnell Douglas-(\d+)(-\d+)?", name.strip())
    if not m:
        return name
    model, series = m.group(1), m.group(2) or ""
    return ("DC-" if model in ("8", "9", "10") else "MD-") + model + series


def airport_code(code):
    """FlightMemory marks closed airports with an extra X, sometimes in front (XUIO) and
    sometimes at the end (DENX). Always put it at the end: the real code first, then X."""
    code = code.strip().upper()
    return code[1:] + "X" if re.fullmatch(r"X[A-Z]{3}", code) else code


def to_record(n, c):
    first = lambda cell: cell[0] if cell else ""
    raw = first(c[1])
    m = re.match(r"(\d\d)-(\d\d)-(\d{4})", raw)
    date = f"{m.group(3)}-{m.group(1)}-{m.group(2)}" if m else (re.search(r"\d{4}", raw).group(0) if re.search(r"\d{4}", raw) else "")
    al = c[7]
    airline, fno = "", ""
    if len(al) >= 2:
        airline, fno = al[0], al[1]
    elif len(al) == 1:
        (fno, airline) = (al[0], "") if al[0].isdigit() else ("", al[0])
    # The cell reads seat, class, then "Passenger/Crew/Cockpit" and the trip purpose ("Business" or
    # "Personal"), so only look before the role: a business trip in economy is not Business class.
    seat_cls = list(itertools.takewhile(lambda p: p.lower() not in ("passenger", "crew", "cockpit", "pilot/cockpit"), c[9]))
    cls = next((CLASSES[s.lower()] for s in seat_cls if s.lower() in CLASSES), "")
    seat = spreadsheet.clean_seat(first(c[9]).split("/")[0])      # "29A/Window"
    # The aircraft cell is the type, then the tail number when one was logged (N518DQ, D-ANRA).
    reg = c[8][1].strip().upper() if len(c[8]) > 1 else ""
    if re.match(r"[AB]\d{3}-", reg):             # a type typed into the tail number box (B737-824)
        reg = ""
    return {
        "no": n, "date": date, "from": airport_code(first(c[2])), "to": airport_code(first(c[4])),
        "airline": airline, "flight": fno, "aircraft": first(c[8]), "reg": reg, "seat": seat, "class": cls,
        "from_place": " / ".join(c[3]), "to_place": " / ".join(c[5]),
    }


# ---------------------------------------------------------------- reference data

def ensure_download(name, url):
    path = CACHE / name
    if not path.exists():
        CACHE.mkdir(exist_ok=True)
        say(f"  downloading {name} …")
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": USER_AGENT}), timeout=120) as r:
            path.write_bytes(r.read())
    return path


def fill_airports(codes, places):
    """Add airports missing from airports.json using OurAirports. Returns codes still unknown."""
    data = json.loads(AIRPORTS_JSON.read_text())
    have = {a[0] for a in data["airports"]}
    missing = sorted(c for c in codes if c and c not in have)
    if not missing:
        return [], []
    src = ensure_download("airports.csv", "https://davidmegginson.github.io/ourairports-data/airports.csv")
    names = ensure_download("countries.csv", "https://davidmegginson.github.io/ourairports-data/countries.csv")
    cn = {r["code"]: r["name"] for r in csv.DictReader(open(names, encoding="utf8"))}
    best = {}
    rank = {"large_airport": 0, "medium_airport": 1, "small_airport": 2, "closed": 4}
    for r in csv.DictReader(open(src, encoding="utf8")):
        code = r["iata_code"].strip()
        if code in missing and (code not in best or rank.get(r["type"], 3) < rank.get(best[code]["type"], 3)):
            best[code] = r
    added = []
    for code in missing:
        r = best.get(code)
        if not r:
            continue
        data["airports"].append([code, r["name"], r["municipality"], r["iso_country"],
                                 round(float(r["latitude_deg"]), 3), round(float(r["longitude_deg"]), 3), 0])
        data["countries"].setdefault(r["iso_country"], cn.get(r["iso_country"], r["iso_country"]))
        added.append(f"{code} ({r['name']})")
    AIRPORTS_JSON.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")))
    unknown = [f"{c} ({places.get(c, '?')})" for c in missing if c not in best]
    return added, unknown


def airline_namer():
    codes = json.loads(AIRLINE_CODES.read_text())
    openflights = {}
    unknown = set()

    aliases = json.loads(AIRLINE_NAMES.read_text()) if AIRLINE_NAMES.exists() else {}

    def name(a, date=""):
        n = lookup(a, date)
        return aliases.get(n, n)

    def lookup(a, date=""):
        a = a.strip()
        if a in codes:
            v = codes[a]
            if isinstance(v, list):          # code reused over time: [[since-date, name], ...], oldest first
                return next((n for since, n in reversed(v) if (date or "9999") >= since), v[0][1])
            return v
        if re.fullmatch(r"[A-Z0-9]{2}", a):
            if not openflights:
                path = ensure_download("airlines.dat", "https://raw.githubusercontent.com/jpatokal/openflights/master/data/airlines.dat")
                for r in csv.reader(open(path, encoding="utf8")):
                    if len(r) > 7 and r[3] and r[3] != "\\N" and r[3] not in openflights:
                        openflights[r[3]] = r[1]
            if a in openflights:
                codes[a] = openflights[a]
                AIRLINE_CODES.write_text(json.dumps(codes, indent=1, ensure_ascii=False) + "\n")
                unknown.add(f"{a} → {openflights[a]} (guessed; fix in tools/airline_codes.json if wrong)")
                return openflights[a]
            unknown.add(f"{a} (no match, shown as the code)")
        return a

    def code(a, shown):
        """The airline's two-letter code: the one logged, or looked up from the name shown."""
        a = a.strip()
        if re.fullmatch(r"[A-Z0-9]{2}", a):
            return a
        found = {c for c, v in codes.items() for n in ([x[1] for x in v] if isinstance(v, list) else [v])
                 if aliases.get(n, n) == shown}
        return found.pop() if len(found) == 1 else ""

    return name, code, unknown


# ---------------------------------------------------------------- main

def git(*args, check=True):
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=check)


def main():
    args = set(sys.argv[1:])
    users = json.loads((ROOT / "users.json").read_text())
    if "--setup" in args:
        return setup(users)
    if "--setup-flightmemory" in args:
        return setup(users, only=KEYCHAIN_SERVICE)
    dry, force = "--dry-run" in args, "--force" in args

    namer, coder, airline_notes = airline_namer()
    summary = []
    for u in users:
        slug, acct = u["slug"], u.get("flightmemory")
        if not acct:
            continue
        pw = keychain_password(acct)
        lpw = keychain_password(slug, LOGBOOK_SERVICE)
        if pw is None or lpw is None:
            raise SystemExit(f"No saved {'FlightMemory' if pw is None else 'logbook'} password for {acct}. Run: ./sync --setup")
        say(f"{acct}: signing in and reading flights …")
        recs = FlightMemory(acct, pw).flights()
        if not recs:
            raise SystemExit(f"{acct}: FlightMemory returned no flights; nothing changed.")

        out = DOCS / slug / "flights.json"
        old_doc = json.loads(out.read_text()) if out.exists() else None
        old = logbook.unseal(old_doc, lpw) if old_doc else []
        if old is None:
            raise SystemExit(f"{slug}: the saved logbook password doesn't open the published logbook. "
                             f"Fix it with ./sync --setup")
        if len(recs) < len(old) * 0.9 and not force:
            raise SystemExit(f"{acct}: FlightMemory has {len(recs)} flights but the site has {len(old)}. "
                             f"If that's right (you deleted flights), run ./sync --force")

        places = {}
        for r in recs:
            places.setdefault(r["from"], r["from_place"])
            places.setdefault(r["to"], r["to_place"])
        added, unknown = ([], []) if dry else fill_airports(places.keys(), places)

        flights = [{
            "id": f"fm{r['no']:04d}", "date": r["date"], "from": r["from"], "to": r["to"],
            "airline": namer(r["airline"], r["date"]), "code": "", "flight": r["flight"], "aircraft": aircraft_name(r["aircraft"]), "reg": r["reg"], "seat": r["seat"], "cls": r["class"],
        } for r in recs]
        for f, r in zip(flights, recs):
            f["code"] = coder(r["airline"], f["airline"])
        sheet_notes = spreadsheet.fill(flights, slug, SOURCES, old)

        key = lambda f: (f["date"], f["from"], f["to"], f["flight"])
        old_keys, new_keys = {key(f) for f in old}, {key(f) for f in flights}
        plus, minus = len(new_keys - old_keys), len(old_keys - new_keys)
        changed = flights != old
        summary.append((acct, len(flights), plus, minus, changed))
        say(f"  {len(flights)} flights" + (f" (+{plus} new, -{minus} removed)" if plus or minus else "")
            + ("" if changed or plus or minus else ", no changes"))
        for a in sheet_notes:
            say(f"  ! {a}")
        for a in added:
            say(f"  added airport {a}")
        for a in unknown:
            say(f"  ! unknown airport {a}: its flights won't show on the map")

        if not dry:
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(json.dumps(logbook.seal(flights, lpw, old_doc), ensure_ascii=False, separators=(",", ":")) + "\n")
            SOURCES.mkdir(exist_ok=True)
            cols = ["no", "date", "from", "to", "airline", "flight", "aircraft", "reg", "seat", "class", "from_place", "to_place"]
            lines = ["\t".join(cols)] + ["\t".join(str(r[c]).replace("\t", " ") for c in cols) for r in recs]
            (SOURCES / f"{acct}-flightmemory.txt").write_text("\n".join(lines) + "\n", encoding="utf8")

    for note in sorted(airline_notes):
        say(f"  airline code {note}")

    if dry:
        say("\nDry run: nothing written.")
        return

    subprocess.run([sys.executable, str(ROOT / "build.py")], cwd=ROOT, check=True, capture_output=True)
    if not git("status", "--porcelain").stdout.strip():
        say("\nAlready up to date. Nothing to publish.")
        return
    parts = [f"{a} {n}" + (f" (+{p}/-{m})" if p or m else "") for a, n, p, m, _ in summary]
    git("add", "-A")
    git("commit", "-q", "-m", "Sync from FlightMemory: " + ", ".join(parts))
    say("\nPublishing to GitHub …")
    r = git("push", check=False)
    if r.returncode != 0:
        raise SystemExit("Saved locally, but the upload to GitHub failed:\n" + r.stderr.strip())
    say("Done. The site updates in about a minute: https://flight-atlas.github.io/")


if __name__ == "__main__":
    main()
