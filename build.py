#!/usr/bin/env python3
"""Build the public site in docs/ from template/ and users.json.

Run after changing the template or users.json:  python3 build.py
Flights live in docs/<slug>/flights.json and are never overwritten here.
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DOCS = ROOT / "docs"
users = json.loads((ROOT / "users.json").read_text())
atlas = (ROOT / "template" / "atlas.html").read_text()
landing = (ROOT / "template" / "landing.html").read_text()


def html_escape(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;").replace("'", "&#39;")


for u in users:
    slug, name = u["slug"], u["name"]
    assert slug.replace("-", "").replace("_", "").isalnum(), f"bad slug: {slug}"
    folder = DOCS / slug
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "index.html").write_text(atlas.replace("{{NAME}}", html_escape(name)))
    fl = folder / "flights.json"
    if not fl.exists():
        fl.write_text('{"version":1,"flights":[]}\n')
    print(f"built {slug}/ ({len(json.loads(fl.read_text())['flights'])} flights)")

users_json = json.dumps([{"slug": u["slug"], "name": u["name"]} for u in users]).replace("<", "\\u003c")
(DOCS / "index.html").write_text(landing.replace("{{USERS_JSON}}", users_json))
(DOCS / ".nojekyll").write_text("")
print("built index.html")
