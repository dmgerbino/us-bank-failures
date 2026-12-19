#!/usr/bin/env python3
"""Match inspector general failure reviews to data/failures.json.

Covers the FDIC OIG (banks the FDIC supervised) and the Treasury OIG (banks the
OCC chartered: national banks and federal savings associations).

    python3 scripts/fetch_oig.py

Reads the OIG's bank-failures list (www.fdicoig.gov; the bare fdicoig.gov and
oversight.gov hosts may be blocked, so links are rewritten to www), matches each
failed bank review, in-depth review or material loss review to a failure by
name, and records it under "oig_reviews" with its title, date, page and PDF.

Prints one JSON line per review not seen before, so a scheduled run can
refresh that bank's report with the review's findings (cite the PDF).
For Fed member banks, look for Federal Reserve OIG reviews by search.
"""
import html
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fdic  # noqa: E402
import changes  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATH = os.path.join(ROOT, "data", "failures.json")
BASE = "https://www.fdicoig.gov"
LIST = f"{BASE}/reports-publications/bank-failures"
KINDS = ("failed-bank-review", "depth-review", "material-loss-review")
STOP = {"the", "bank", "savings", "and", "trust", "of", "national", "federal", "association", "loan", "fsb", "co", "company"}


def words(s):
    return {w for w in re.sub(r"[^a-z0-9 ]", " ", s.lower()).split() if w not in STOP}


KIND_WORDS = {"failed-bank-review": "failed bank review", "depth-review": "in-depth review",
              "material-loss-review": "material loss review"}


def log_review(f, rec):
    who = "Treasury" if rec.get("office") == "Treasury OIG" else "FDIC"
    changes.add(f'Linked the {who} inspector general\'s {KIND_WORDS[rec["kind"]]} of {f["bank"]} '
                f'to the failure list.', "Data")


def main():
    fails = json.load(open(PATH))
    links = set()
    for page in range(0, 3):
        s = fdic.get(f"{LIST}?page={page}").decode("utf-8", "replace")
        found = set(re.findall(r'href="(/reports-publications/bank-failures/[a-z0-9-]+)"', s))
        if not found - links:
            break
        links |= found
    new = 0
    for href in sorted(links):
        slug = href.rsplit("/", 1)[1]
        if not slug.startswith(KINDS):
            continue
        name_part = re.sub(r"^(failed-bank-review|depth-review|material-loss-review)-", "", slug)
        parts = set(name_part.split("-"))
        # A match needs at least two of the bank's distinctive name words (or all,
        # if it has fewer), so "Community Bank and Trust" doesn't match every
        # other community bank.
        def score(f):
            w = words(f["bank"])
            hit = len(w & parts)
            return hit if hit >= min(2, len(w)) else 0
        f = max(fails, key=score, default=None)
        if not f or not score(f):
            continue
        page_url = BASE + href
        known = {r["page"] for r in f.get("oig_reviews", [])}
        if page_url in known:
            continue
        raw = fdic.get(page_url).decode("utf-8", "replace")
        pdf = re.search(r'href="([^"]+\.pdf)"', raw)
        when = re.search(r'<time[^>]*datetime="(\d{4}-\d{2}-\d{2})', raw)
        title = re.search(r"<title>([^<|]+)", raw)
        if not when or when.group(1) < f["closed"]:
            continue   # a review published before this bank closed is about another bank
        kind = next(k for k in KINDS if slug.startswith(k))
        rec = {"kind": kind, "title": html.unescape(title.group(1)).strip() if title else slug,
               "date": when.group(1) if when else None, "page": page_url,
               "pdf": (BASE + pdf.group(1)) if pdf and pdf.group(1).startswith("/") else (pdf.group(1) if pdf else None)}
        f.setdefault("oig_reviews", []).append(rec)
        new += 1
        print(json.dumps({"new_review": f["bank"], "slug": f.get("slug"), **rec}))
        log_review(f, rec)
    new += treasury(fails)
    with open(PATH, "w") as fh:
        json.dump(fails, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    print(f"{new} new OIG review(s) matched.", file=sys.stderr)


TREASURY = "https://oig.treasury.gov"
TREASURY_LIST = f"{TREASURY}/reports/audit-and-evaluation"


def treasury(fails):
    """Treasury OIG reviews of OCC-chartered failures, from its full report table."""
    s = fdic.get(TREASURY_LIST).decode("utf-8", "replace")
    rows = re.findall(r'<tr[^>]*data-agency=OCC[^>]*data-sort-name="([^"]+)".*?datetime=(\d{4}-\d{2}-\d{2}).*?<a href=([^\s>]+)>',
                      s, re.S)
    new = 0
    for title, when, href in rows:
        title = html.unescape(title)
        if not re.search(r"failed bank|material loss|in-depth review", title, re.I):
            continue
        name = re.split(r"[–-]\s*(?=[A-Z])", title)[-1]
        parts = words(name)
        def score(f):
            w = words(f["bank"])
            hit = len(w & parts)
            return hit if hit >= min(2, len(w)) else 0
        f = max(fails, key=score, default=None)
        if not f or not score(f) or when < f["closed"]:
            continue
        url = href.strip('"') if href.startswith("http") else TREASURY + href.strip('"')
        if url in {r.get("pdf") for r in f.get("oig_reviews", [])}:
            continue
        kind = ("material-loss-review" if re.search("material loss", title, re.I)
                else "depth-review" if re.search("in-depth", title, re.I) else "failed-bank-review")
        rec = {"kind": kind, "office": "Treasury OIG", "title": title, "date": when, "page": TREASURY_LIST, "pdf": url}
        f.setdefault("oig_reviews", []).append(rec)
        new += 1
        print(json.dumps({"new_review": f["bank"], "slug": f.get("slug"), **rec}))
        log_review(f, rec)
    return new


if __name__ == "__main__":
    main()
