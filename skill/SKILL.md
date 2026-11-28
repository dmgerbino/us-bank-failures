---
name: bank-failures
description: Publish a data-backed report on a U.S. bank failure to dmgerbino.github.io/us-bank-failures from FDIC call report data; for named banks, FDIC links, backfills and scheduled checks.
---

# U.S. bank failure reports

David's workflow for turning each U.S. bank failure into a published report: twenty quarters of call report data charted in his design system, a regulatory timeline, and share cards, on GitHub Pages at https://dmgerbino.github.io/us-bank-failures/ (repo `dmgerbino/us-bank-failures`, branch `main`). U.S. FDIC-insured banks only; credit unions are out of scope.

The repo holds all the code. This skill says how to run it and how to write the one part that isn't code: each bank's `narrative.json`. Read the repo's `README.md` for file layout; don't duplicate its scripts. The copy of this skill in the repo (`skill/SKILL.md`) is the versioned source.

Do not offer or make video. David runs `/infographic-to-video-v2` himself; it can read `data.json`.

## Modes

- **Scheduled check** (Duet agent, or "check for new bank failures"): run setup, then `fetch_failures.py` and `fetch_oig.py`. Build a report for each failure without one, oldest first. For each new inspector general review that `fetch_oig.py` prints, refresh that bank's report: read the review's PDF, update the narrative and timeline to cite it, and clear `--preliminary` if the review closes the gap. If there is nothing new from either script, push nothing and finish with one line: "No new U.S. bank failures or reviews since <date of latest>."
- **Named bank or FDIC link**: build that bank's report (run `fetch_failures.py` first so it's in the list).
- **Backfill** ("backfill 2025"): build every failure in the range that has no report, oldest first, one commit per bank.
- **Refresh** ("update the Nano Banc report"): rerun the steps for that slug; `publish.py` keeps the first-published date and sets the updated date.

When nobody is watching (a scheduled run), never stop to ask. Take the defaults below and say what you did in the final summary.

## Setup (every run)

1. Clone the repo if it isn't here: `git clone --depth 1 https://github.com/dmgerbino/us-bank-failures` and work from its root.
2. Check the tools, installing what's missing:
   - `python3 -c "import cairosvg"` else `python3 -m pip install cairosvg` (add `--break-system-packages` if pip asks).
   - `python3 -c "import playwright"` and a Chromium for it, else `python3 -m pip install playwright && python3 -m playwright install chromium`.
   - `fc-list | grep -i "Inter"`; if missing, download Inter from the rsms/inter GitHub releases, unzip the .otf/.ttf files into `~/.fonts`, and run `fc-cache -f`. Share cards must render in Inter.
3. The run needs these hosts: `api.fdic.gov`, `www.fdic.gov`, `cdr.ffiec.gov`, `www.fdicoig.gov`, `oig.treasury.gov`, `dmgerbino.github.io`, `fonts.googleapis.com`, `fonts.gstatic.com`, and GitHub. Use `www.fdicoig.gov` for inspector general reports, including PDF links found elsewhere as `fdicoig.gov/...` or on `oversight.gov`; the same files are served from the www host. If an FDIC request is refused, stop and say which host was blocked; don't fall back to secondary sites for data.

## Steps for one bank

Work in `<year>/<slug>/` inside the repo. Slugs come from `data/failures.json`.

1. **Failure list.** `python3 scripts/fetch_failures.py`. It uses the FDIC failed bank list (authoritative; the BankFind failures API lags by weeks) and each bank's FDIC failure page and press release for regulator, assets, deposits, assets purchased and estimated fund cost. Any `gaps` it records go into the report's data notes.
2. **Call report data.** `python3 scripts/fetch_bank.py --slug <slug>`. Read its check lines. `fail` means the data contradicts itself: investigate, and publish only as preliminary (see Defaults). `warn` lines become data notes automatically; `info` lines don't.
3. **Research the story.** Read `data.json` facts and the quarterly metrics first; the narrative explains what the numbers show, not the other way round. Then look for, in this order:
   - The FDIC press release and failure page (already in `data.json` sources).
   - The closing regulator's release or order (state banking department, or OCC for national banks and federal savings associations).
   - Enforcement history: Federal Reserve enforcement actions and H.2 releases, OCC enforcement search, FDIC enforcement decisions, the state regulator's enforcement page.
   - Inspector general reviews, the best primary source on cause: the FDIC OIG for state nonmember banks and the Treasury OIG for OCC-chartered banks (`fetch_oig.py` finds both and records them in `data/failures.json` under `oig_reviews`; read the PDF), and the Fed OIG for state member banks (find by search). Failed bank reviews appear within a few months, in-depth and material loss reviews later; a scheduled run should check for new ones and refresh reports that lack them.
   - Reputable reporting (American Banker, the regional business press) only for context the regulators confirm.
   Search each source separately. Use primary documents for every dated event.
4. **Write `narrative.json`** (format below).
5. **Render and verify.** `python3 scripts/render_report.py --dir <year>/<slug>` then `python3 scripts/verify.py --dir <year>/<slug>`. Fix every FAIL at its source (usually a typed number in the narrative, or a placeholder whose fact is empty for this bank) and rerun until it prints PASS.
6. **Publish locally.** `python3 scripts/publish.py add --slug <slug> --dir <year>/<slug>` plus `--preliminary` when the Defaults call for it.
7. **Layout gate.** `python3 scripts/check_layout.py <year>/<slug>`. Every line must read PASS. Then look at the 380px screenshots yourself (`--shots DIR`): the check can't see text crossing a chart line or a cramped annotation. Fix annotations by moving them (`dx`, `dy`, `anchor`) or marking them `wide_only`.
8. **Push.** `git add -A && git commit -m "Add <bank> (<closed date>)" && git push origin main`. For a new closing, also push right after step 1 so the home page count and card update before the report is done.
9. **Confirm live.** Wait a minute or two, then fetch `https://dmgerbino.github.io/us-bank-failures/<year>/<slug>/` and check the title and `og:image` tag.

## narrative.json

All text is plain language, sentence case, active voice. Numbers carry the argument. Every figure on the page must come from `data.json`.

- **No typed numbers.** Write figures as placeholders: `{texas_last:pct1}`, `{nonaccrual_last_m:usd}`, `{net_income_2025_m:usdabs}`, `{closed:date}`, `{nonaccrual_multiple:x}`. Formats: pct0 pct1 pct2 usd usd0 usd1 usdabs usdk x date int raw (usdk shows very small banks in thousands: $67,000). The fact keys are in `data.json` under `facts`. Allowed literals: years, quarter names (Q3 2025), and the thresholds 100%, 10%, 9%, 8%, 5%, 4% and 3%. `verify.py` rejects anything else.
- **Outside facts** (a penalty amount, a capital requirement in an order) go in `external` as `{"value", "label", "url"}` and are cited as `{ext.key}`. The URL must be the primary source.
- **headline**: one sentence, the finding. It becomes the home-list line and the share description.
- **dek**: two or three sentences: who closed it and when, the two or three numbers that explain why, who took the deposits and the estimated fund cost.
- **sections**: `texas` (p only), then `credit`, `margin`, `funding`, `income`, `capital`, `resolution`, each with `h2` and `p`. Every h2 states that chart's finding, not its topic. Each p explains the chart in two to four sentences. Explain each supervisory threshold the first time it appears. Leave out a section only if its data is empty for this bank.
- **annotations**: at most one per chart, on the quarter where the story turns (`{"chart", "series", "quarter", "text", "dx", "dy", "anchor", "wide_only"}`). Notes that collide are dropped automatically; don't rely on any one to carry the story.
- **timeline**: dated regulatory and enforcement events, each with a primary-source `url`. Use `YYYY-MM-DD`, `YYYY-MM` when only the month is known, or `YYYY` when only the year is. Name an individual only as an order or release names them, in its framing ("the Federal Reserve barred…", "found liable in arbitration"), never "committed fraud" in your own voice. If no enforcement history exists, omit the timeline.
- **notes**: extra data notes only when needed; formula definitions are already in the template.

Interpretation is allowed when it's labeled as such ("which usually means a write-off of deferred tax assets"). Never invent a cause the data and the regulators don't support.

## Defaults (David approved these on Nov 28, 2026)

- **Unverifiable data in an unattended run:** publish with `--preliminary` and say why in the summary. Preliminary means any of these: a `fail` data check; no FDIC cost estimate or asset figure; fewer than eight quarters of call reports; or a story-relevant claim with no primary source. A preliminary page gets noindex and a visible notice. Rerun without `--preliminary` once the gap is closed.
- **Charts only;** no infographic or video.
- **Backfill scope:** all U.S. failures from 2025 on.
- **Dark mode by default** on every page; light only by the reader's toggle (already in the template and `publish.py`).

## Rules learned building this (don't relearn them)

- The secondary analysis that started this project had a wrong worst quarter, wrong capital path and wrong brokered peak. Never use a third-party analysis for figures; use it only as a lead.
- Income items in call reports are year to date. `fetch_bank.py` converts them; never chart a YTD figure as a quarter.
- A shrinking balance sheet can hold capital ratios up while equity falls. Say so when it happens.
- Call reports can look healthy right up to a failure caused by fraud or bad records (Pulaski Savings Bank, Santa Anna National Bank: near-zero Texas ratios, large losses). When the data shows no stress but the loss rate is high, say so plainly, explain what the regulators found instead, and add a note that the call reports may not reflect the bank's true condition.
- FDIC cost estimates change as assets are sold. `fetch_failures.py` keeps the closing-day estimate and the latest; the report adds a note automatically when they differ by more than 10%. Cite the latest.
- Leave out claims a primary source doesn't support: market comparisons ("banks were paying several times that"), superlatives ("cheapest this year"), and causes inferred from the data (call a jump in equity "rebuilt equity", not "new capital", unless a filing says so).
- Banks in the community bank leverage ratio framework are well capitalized above 9% leverage and report no risk-based ratios; the capital chart adds the 9% line automatically. Explain it in the capital paragraph.
- Share cards keep the bottom 96 px empty because X lays the domain over it; `og.py` enforces this.
- Every page carries author (David Gerbino) and article published and modified times for LinkedIn. The home page's publish time is the home card's render time.
- Chart margins are measured, labels avoid each other, year labels thin out, and labels carry a halo. Keep those when editing `templates/report.html`, and keep the four-width layout gate.

## Final summary

David reads it on his phone; when the run was scheduled, it's the notification he gets. Keep it short:
- New failures found, with links to each published page.
- For each report: the headline and two or three key numbers.
- Anything published as preliminary, and exactly why.
- Anything that failed (a blocked host, a push rejected), and what's needed to fix it.
If nothing new: one line. No recap of steps.
