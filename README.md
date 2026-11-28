# us-bank-failures
Destination for U.S. bank failure reports created by dmgerbino's `bank-failures` skill.

Live site: https://dmgerbino.github.io/us-bank-failures/ (GitHub Pages, branch `main`, folder `/`).

## Layout

- `index.html` — home page: every U.S. failure grouped by year, newest first, linked where a report exists. Generated.
- `<year>/index.html` — one page per year. Generated.
- `<year>/<slug>/` — one folder per failed bank, by year of closing, e.g. `2026/nano-banc/`:
  - `report.html` — the report as the skill made it (source).
  - `index.html` — the published page: report plus back link, share tags, structured data and data downloads. Generated.
  - `data.json` — facts table and quarterly series; `data.csv` is generated from it.
  - `og.json` + `og.png` — the bank's share card figures and image.
- `data/failures.json` — every U.S. failure, with or without a report. It drives the home and year lists and the home card's count. Add each closing here first. `fdic_confirmed: false` marks a closing reported in the news but not yet on the FDIC failed bank list.
- `reports.json` — published reports (slug, year, bank, closed, headline, added, updated, preliminary).
- `og.png` — home share card with the current year's failure count. Re-rendered on every publish.
- `assets/d3.min.js` — vendored D3 7.8.5. `publish.py` swaps any CDN D3 tag for this file, so old reports keep working.
- `templates/method-and-sources.html` — fixed Method and sources section for every report.
- `check.html` — phone width check: `check.html?slug=2026/nano-banc` loads a page at 380px in light and dark. noindex.

## Adding a failed bank

The `bank-failures` skill runs these steps. Data comes from the FDIC: the failed bank list and press releases for the failure facts, and BankFind call report data for every chart.

1. `python3 scripts/fetch_failures.py` — sync `data/failures.json` with the FDIC failed bank list (since 2025). Prints any new closings as JSON lines.
   Then `python3 scripts/fetch_oig.py` — match FDIC and Treasury inspector general reviews (failed bank, in-depth, material loss) to failures, recorded under `oig_reviews`. Prints any new ones; refresh those banks' reports to cite them.
2. `python3 scripts/fetch_bank.py --slug <slug>` — 20 quarters of call reports into `<year>/<slug>/data.json`: raw fields, quarterly flows, metrics, facts and data checks.
3. Write `<year>/<slug>/narrative.json` — headline, dek, one paragraph per chart, annotations, regulatory timeline. Every figure is a `{placeholder}` from the facts; outside facts go in `external` with a source URL. See `scripts/render_report.py` for the format.
4. `python3 scripts/render_report.py --dir <year>/<slug>` — fills `templates/report.html`.
5. `python3 scripts/verify.py --dir <year>/<slug>` — recomputes every metric independently, rejects typed numbers in the narrative, and checks the page carries exactly the data. Must print PASS.
6. `python3 scripts/publish.py add --slug <slug> --dir <year>/<slug> [--preliminary]` — method section, CSV, share card, home and year pages.
7. `python3 scripts/check_layout.py <year>/<slug>` — every line must read PASS.
8. Commit and push to `main`.

## Theme

Every page opens in dark mode (pure `#000000`), whatever the reader's system setting. Light mode appears only when the reader picks it with the toggle; the choice is saved in the browser under `usbf-theme` and applies across the whole site. `publish.py` puts a small script at the top of each page's `<head>` so there's no light flash before dark loads.

## Share cards

1200x630, Inter, pure black, matching bank-earnings-reports. The home card shows the current year's failure count, assets and a dot per failure; before the year's first failure it reads "No U.S. banks closed yet in <year>" with the prior year's total. A bank card shows the bank, place, closing date and acquirer, the Texas ratio over the 20 quarters before failure against the 100% line, total assets and the FDIC's estimated cost.

Every page carries `author` (David Gerbino) and `article:published_time` / `article:modified_time` tags, which LinkedIn's Post Inspector reads. `scripts/og.py` records each card's render time in `data/cards.json`. The home and year pages use the home card's render time as their publish date, so it updates every time the card is re-rendered (every publish). Bank pages keep their first publish time (`published_at` in `reports.json`) and use their card's render time as the modified time. The `?v=` on each `og:image` is the render time, so social sites fetch a new card when one is made.

Keep the bottom 96 px of every card empty: X lays the site domain over the bottom of a large-image card. `scripts/og.py` refuses to render anything there. Bump `CARD_VERSION` when the layout changes so social sites refetch.

Rendering needs `cairosvg` and the Inter font. The rest is standard-library Python.
