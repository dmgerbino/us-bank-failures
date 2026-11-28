#!/usr/bin/env python3
"""Layout check for report pages: run before every push.

Loads each page at phone, tablet, laptop and desktop widths in light and dark,
and fails if
  - any two text labels in the same chart overlap,
  - any chart text sits outside its chart,
  - the page scrolls sideways.

    python3 scripts/check_layout.py                 # every report in reports.json
    python3 scripts/check_layout.py 2026/nano-banc  # one report
    python3 scripts/check_layout.py --shots DIR     # also save screenshots

Needs Playwright with Chromium (python3 -m pip install playwright; playwright install chromium).
Exit code 1 when anything fails, so a publishing run can stop on it.
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WIDTHS = [380, 768, 1024, 1366]
SCHEMES = ["light", "dark"]

PROBE = """() => {
  const out = {scroll: document.documentElement.scrollWidth - innerWidth, problems: []};
  document.querySelectorAll('svg').forEach((svg, si) => {
    const host = svg.closest('[id]');
    const where = host ? '#' + host.id : 'svg ' + si;
    const sb = svg.getBoundingClientRect();
    const labels = [...svg.querySelectorAll('text')]
      .filter(t => t.textContent.trim() && getComputedStyle(t).display !== 'none'
                   && !t.closest('[style*="display: none"]'))
      .map(t => ({t: t.textContent.trim(), r: t.getBoundingClientRect()}))
      .filter(l => l.r.width > 0);
    labels.forEach(l => {
      if (l.r.left < sb.left - 1 || l.r.right > sb.right + 1 || l.r.top < sb.top - 1 || l.r.bottom > sb.bottom + 1)
        out.problems.push(`${where}: "${l.t}" sits outside the chart`);
    });
    for (let i = 0; i < labels.length; i++)
      for (let j = i + 1; j < labels.length; j++) {
        const a = labels[i].r, b = labels[j].r;
        const ox = Math.min(a.right, b.right) - Math.max(a.left, b.left);
        const oy = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
        if (ox > 1 && oy > 1)
          out.problems.push(`${where}: "${labels[i].t}" overlaps "${labels[j].t}"`);
      }
  });
  return out;
}"""


def main():
    from playwright.sync_api import sync_playwright
    args = sys.argv[1:]
    shots = None
    if "--shots" in args:
        shots = args[args.index("--shots") + 1]
        args = [a for a in args if a not in ("--shots", shots)]
        os.makedirs(shots, exist_ok=True)
    slugs = args or [r["slug"] for r in json.load(open(os.path.join(ROOT, "reports.json")))]
    failed = 0
    with sync_playwright() as p:
        b = p.chromium.launch()
        for slug in slugs:
            url = "file://" + os.path.join(ROOT, slug, "index.html")
            for w in WIDTHS:
                for scheme in SCHEMES:
                    pg = b.new_page(viewport={"width": w, "height": 900}, color_scheme=scheme)
                    pg.goto(url)
                    pg.wait_for_timeout(600)
                    res = pg.evaluate(PROBE)
                    probs = list(res["problems"])
                    if res["scroll"] > 0:
                        probs.append(f"page scrolls sideways by {res['scroll']}px")
                    status = "PASS" if not probs else "FAIL"
                    print(f"{status} {slug} {w}px {scheme}")
                    for pr in probs:
                        print("   ", pr)
                    failed += bool(probs)
                    if shots:
                        pg.screenshot(path=os.path.join(shots, f"{slug.replace('/', '_')}-{w}-{scheme}.png"), full_page=True)
                    pg.close()
        b.close()
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
