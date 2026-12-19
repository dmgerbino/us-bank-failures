#!/usr/bin/env python3
"""Sync data/failures.json with the FDIC failed bank list.

    python3 scripts/fetch_failures.py              # failures since 2025-01-01
    python3 scripts/fetch_failures.py --since 2024-01-01

For every failure it records the FDIC list entry (name, city, state, cert,
acquirer, closing date, fund), the closing regulator, and from the FDIC press
release: assets and deposits as of the last report, assets purchased and the
estimated cost to the Deposit Insurance Fund. When the BankFind failures API
has a newer cost estimate, that one is used and the source says so.

Existing entries keep their slug, short name and report link. Prints the
closings that are new since the last sync (one JSON object per line), so a
scheduled run knows what to build. Exit code 0 either way.
"""
import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fdic  # noqa: E402
import changes  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATH = os.path.join(ROOT, "data", "failures.json")


def slugify(name):
    s = re.sub(r"^the\s+", "", name.strip(), flags=re.I)
    s = s.replace("&", " and ")
    s = re.sub(r",?\s+(fsb|n\.?a\.?|inc\.?)$", "", s, flags=re.I)
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def money(m):
    return f"${m/1000:.1f}B" if m >= 1000 else f"${m:.1f}M"


def log_changes(prev, row):
    """One change-log line for a new closing, or for FDIC figures that moved."""
    if not prev:
        changes.add(f'Added {row["bank"]} of {row["city"]}, {row["state"]}, closed {fdic_date(row["closed"])}, '
                    f'to the failure list.', "Data")
        return
    moved = []
    for key, label in (("assets_m", "assets"), ("deposits_m", "deposits"), ("est_cost_m", "the FDIC's estimated cost")):
        a, b = prev.get(key), row.get(key)
        if a is not None and b is not None and round(a, 1) != round(b, 1):
            moved.append(f"{label} from {money(a)} to {money(b)}")
        elif a is None and b is not None:
            moved.append(f"{label} of {money(b)} added")
    if moved:
        changes.add(f'Updated {row["bank"]} in the failure list with the FDIC\'s newest figures: '
                    + ", ".join(moved) + ".", "Data")


def fdic_date(s):
    from datetime import date
    return date.fromisoformat(s).strftime("%b %-d, %Y")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", default="2025-01-01")
    a = ap.parse_args()

    old = json.load(open(PATH)) if os.path.exists(PATH) else []
    by_cert = {f.get("cert"): f for f in old if f.get("cert")}
    by_key = {(f["bank"].lower(), f["closed"]): f for f in old}
    pages = fdic.failure_page_urls()
    new_rows, added = [], []

    for r in fdic.failed_banks(a.since):
        prev = by_cert.get(r["cert"]) or by_key.get((r["bank"].lower(), r["closed"])) or {}
        if prev and not prev.get("cert"):
            prev = dict(prev, slug=prev.get("slug"))
        row = dict(r)
        row["slug"] = prev.get("slug") or slugify(r["bank"])
        for keep in ("short", "oig_reviews"):   # set by hand or by fetch_oig.py; keep across syncs
            if prev.get(keep):
                row[keep] = prev[keep]
        page = pages.get(r["bank"])
        det = fdic.failure_details(page) if page else {}
        row["regulator"] = det.get("regulator")
        row["failure_page"] = page
        row["press_release"] = det.get("press_release")
        row["assets_m"] = det.get("assets_m")
        row["deposits_m"] = det.get("deposits_m")
        row["assets_as_of"] = det.get("as_of")
        row["assets_purchased_m"] = det.get("assets_purchased_m")
        row["est_cost_m"] = det.get("est_cost_m")
        row["est_cost_initial_m"] = det.get("est_cost_m")   # the press release's first estimate
        row["cost_source"] = "FDIC press release (preliminary)" if det.get("est_cost_m") is not None else None
        apif = fdic.api_failure(r["cert"])
        if apif:
            if apif.get("COST") is not None:
                row["est_cost_m"] = round(apif["COST"] / 1000, 1)
                row["cost_source"] = "FDIC BankFind failures data (latest estimate)"
            # Assets and deposits from the last quarterly report before failure, so
            # every bank is measured the same way; the press release can quote a
            # different date.
            if apif.get("QBFASSET"):
                row["assets_m"] = round(apif["QBFASSET"] / 1000, 1)
                row["assets_as_of"] = "last call report before failure"
            if apif.get("QBFDEP"):
                row["deposits_m"] = round(apif["QBFDEP"] / 1000, 1)
            row["resolution"] = apif.get("RESTYPE1")
        missing = [k for k in ("regulator", "assets_m", "est_cost_m") if row.get(k) is None]
        if missing:
            row["gaps"] = missing
        row["fdic_confirmed"] = True
        new_rows.append(row)
        log_changes(prev, row)
        if not prev:
            added.append(row)

    # Keep closings reported in the news but not yet on the FDIC list.
    listed = {r["cert"] for r in new_rows} | {(r["bank"].lower(), r["closed"]) for r in new_rows}
    for f in old:
        if (not f.get("fdic_confirmed") and f.get("cert") not in listed
                and (f["bank"].lower(), f["closed"]) not in listed and f["closed"] >= a.since):
            new_rows.append(f)

    new_rows.sort(key=lambda f: f["closed"], reverse=True)
    with open(PATH, "w") as fh:
        json.dump(new_rows, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    for r in added:
        print(json.dumps({"new": r["bank"], "cert": r["cert"], "closed": r["closed"], "slug": r["slug"]}))
    print(f"{len(new_rows)} failures since {a.since}; {len(added)} new.", file=sys.stderr)


if __name__ == "__main__":
    main()
