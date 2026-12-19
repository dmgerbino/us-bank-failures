#!/usr/bin/env python3
"""The site's change log: data/changes.json, shown on /changes/.

Every change to the published site gets one dated line in plain words, from a
new report down to a typography fix. publish.py writes the lines for the
changes it makes itself (a report added, refreshed or marked final), and
fetch_failures.py / fetch_oig.py write them for changes to the failure list.
Anything else (a template, a style, a recap, a correction) is logged by hand:

    python3 scripts/publish.py log --area Site "Made chart labels larger on phones."

Then `python3 scripts/publish.py check` before every commit: it fails when the
site changed and the log did not, or when the Changes page is out of date.

Standard library only. Dates are Eastern time, the site's home time zone.
"""
import json
import os
from datetime import datetime
from zoneinfo import ZoneInfo

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATH = os.path.join(ROOT, "data", "changes.json")
AREAS = ("Report", "Recap", "Site", "Data", "Method")
TZ = ZoneInfo("America/New_York")


def today():
    return datetime.now(TZ).date().isoformat()


def load():
    return json.load(open(PATH, encoding="utf-8")) if os.path.exists(PATH) else []


def save(rows):
    rows = sorted(rows, key=lambda r: r["date"], reverse=True)   # stable: same-day order kept
    with open(PATH, "w", encoding="utf-8") as f:
        json.dump(rows, f, indent=2, ensure_ascii=False)
        f.write("\n")


def add(text, area="Site", link=None, day=None):
    """Record one change. link = {"text": words in text to link, "url": site-relative URL}.
    The same line on the same day is recorded once, so reruns don't double up."""
    text = " ".join(text.split())
    if not text:
        raise ValueError("A change needs a description.")
    if area not in AREAS:
        raise ValueError(f"area must be one of {', '.join(AREAS)}, got {area!r}")
    day = day or today()
    rows = load()
    if any(r["date"] == day and r["text"] == text for r in rows):
        return False
    row = {"date": day, "area": area, "text": text}
    if link and link.get("url"):
        if link.get("text") and link["text"] not in text:
            raise ValueError(f"link text {link['text']!r} is not in the change text")
        row["link"] = {"text": link.get("text") or text, "url": link["url"]}
    rows.append(row)   # save() keeps newest day first, and a day's lines in the order made
    save(rows)
    return True
