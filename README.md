# Flight Atlas

Personal flight maps you can zoom into by region or country, one public page per person.

```
docs/                      ← the public website (GitHub Pages serves this folder)
  index.html               ← landing page listing everyone (generated)
  data/                    ← map shapes + airport database (shared)
  <slug>/index.html        ← that person's map (generated)
  <slug>/flights.json      ← that person's flights (edit this)
template/                  ← page templates; edit these, then run build.py
users.json                 ← who has a page: [{ "slug", "name", "flightmemory" }]
sync, sync.py              ← one-command sync from FlightMemory + publish
build.py                   ← regenerates docs/ pages from the templates
tools/import_flightmemory.py  ← turns a FlightMemory flight list (sources/*.txt) into flights.json
tools/airline_codes.json      ← airline code → name lookup used by the importer
sources/                   ← raw flight lists copied from FlightMemory (kept on this Mac only, not published)
```

## Syncing from FlightMemory

Update flights on FlightMemory as usual, then run:

```
~/code/flight-atlas/sync
```

It signs in to FlightMemory for everyone in `users.json` (read only), refreshes their
`docs/<slug>/flights.json`, adds any new airports, rebuilds, commits and pushes.
If nothing changed it says so and publishes nothing. Options:

- `./sync --dry-run`  show what would change, write nothing
- `./sync --setup`    save or change the FlightMemory passwords and the logbook passwords (stored in the macOS keychain, never in this repo). The logbook password unlocks dates, flight numbers, tail numbers, seats and classes on the site; see logbook.py
- `./sync --force`    accept a sync that removes more than 10% of someone's flights

## Common tasks

- **Add or fix a flight:** edit `docs/<slug>/flights.json`. Each flight looks like
  `{"id":"x1","date":"2026-12-01","from":"JFK","to":"LHR","airline":"Virgin Atlantic","flight":"4","aircraft":"Airbus 350-1000","cls":"Business"}`.
  `from`/`to` must be IATA codes present in `docs/data/airports.json`.
- **Add a person:** add them to `users.json`, then `python3 build.py`.
- **Change the page design:** edit `template/atlas.html` or `template/landing.html`, then `python3 build.py`.
- **Preview locally:** `python3 -m http.server 8765 --directory docs`, then open http://localhost:8765/.

## Publishing on GitHub Pages (one-time setup)

1. Create an empty repository on github.com (for example `flight-atlas`). Public repos get Pages for free.
2. Push this folder:
   ```
   git remote add origin https://github.com/<you>/flight-atlas.git
   git push -u origin main
   ```
3. On GitHub: **Settings → Pages → Build and deployment → Source: Deploy from a branch**, branch `main`, folder `/docs`, Save.
4. After a minute the site is live at `https://<you>.github.io/flight-atlas/`, with each person at `https://<you>.github.io/flight-atlas/<slug>/`.

After that, every `git push` updates the site.

Map data: Natural Earth via world-atlas (1:50m, with the Maldives from the 1:10m map, as the 1:50m one has only two of its islands); airports from OurAirports (public domain).
