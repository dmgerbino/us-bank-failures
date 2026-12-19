#!/usr/bin/env python3
"""Publish U.S. bank failure reports to this GitHub Pages site. Standard library only
(rendering share cards needs cairosvg; see scripts/og.py).

Add (or refresh) one failed bank. A report folder is <year>/<slug>/ holding
data.json (scripts/fetch_bank.py), narrative.json (written per bank) and
report.html (scripts/render_report.py), already passed by scripts/verify.py:
  python3 scripts/publish.py add --slug nano-banc --dir 2026/nano-banc [--preliminary]

  It writes data.csv, the Method and sources section, the share card figures
  (og.json) and the card, adds the bank to reports.json and rebuilds the site.
  --preliminary marks a report whose figures could not all be verified: the page
  gets noindex and a visible notice, and the home list labels it.

Rebuild every page and the home and year indexes from what is in the repo:
  python3 scripts/publish.py build

Re-render share cards (all, or one) and rebuild:
  python3 scripts/publish.py og [--slug 2026/nano-banc]

Change log (data/changes.json, shown at /changes/ and linked from every page's
footer). `add` logs its own line: a new report, a report marked final, or
"Updated the <bank> report" (pass --change "what changed" to say more). build
and og take --change too. Any other change to the site gets a line by hand:
  python3 scripts/publish.py log --area Site "Made the year labels larger."
Before every commit:
  python3 scripts/publish.py check
fails when the site changed but the log didn't, or the Changes page is stale.

data/failures.json is the list of every U.S. failure (with or without a report).
It sets the home card's count, so add each new closing there first, even before
its report exists.
"""
import argparse, csv, html, json, os, re, shutil, subprocess, sys
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import changes  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MANIFEST = os.path.join(ROOT, "reports.json")
FAILURES = os.path.join(ROOT, "data", "failures.json")
SITE_TITLE = "U.S. Bank Failures"
SITE_URL = "https://dmgerbino.github.io/us-bank-failures/"
SITE_DESC = "Every U.S. bank failure, with a report charting the call report data that led to it."
AUTHOR = "David Gerbino"
AUTHOR_URL = "https://dmgerbino.com"
CARDS = os.path.join(ROOT, "data", "cards.json")
OG_MARK = ("<!-- pub:og -->", "<!-- /pub:og -->")
METHOD_TEMPLATE = os.path.join(ROOT, "templates", "method-and-sources.html")
METHOD_MARK = ("<!-- pub:method -->", "<!-- /pub:method -->")
MAX_BYTES = 50 * 1024 * 1024
# Dark is the default on every page; light only when the reader picks it with the
# toggle. The choice is stored per browser under one key for the whole site.
THEME_KEY = "usbf-theme"
THEME_HEAD = ('<script>(function(){var t=null;try{t=localStorage.getItem("%s")}catch(e){}'
              'document.documentElement.setAttribute("data-theme",t==="light"?"light":"dark")})()</script>' % THEME_KEY)
CHANGES_MARK = ("<!-- pub:changes -->", "<!-- /pub:changes -->")
# Repository files that aren't part of the published site; changing only these
# needs no change-log line (they may still get one).
NOT_SITE = ("README.md", ".gitignore", "skill/", "scripts/__pycache__/")
CDN_D3 = re.compile(r'<script[^>]+src="https://[^"]*d3[^"]*\.js"[^>]*></script>')


def load(path=MANIFEST):
    return json.load(open(path)) if os.path.exists(path) else []


def save(rows):
    with open(MANIFEST, "w") as f:
        json.dump(rows, f, indent=2)
        f.write("\n")


def fmt_date(s):
    return date.fromisoformat(s).strftime("%b %-d, %Y")


def money(m):
    return f"${m/1000:.1f}B" if m >= 1000 else f"${m:.1f}M"


# ------------------------------------------------------------ method section
def render_method(method, sources):
    if not method or not method.strip():
        sys.exit("--method is required: one paragraph ending with the date the data was read.")
    if not sources:
        sys.exit('At least one --source "Label|URL" is required.')
    items = []
    for s in sources:
        if "|" not in s:
            sys.exit(f'--source must be "Label|URL", got: {s}')
        label, url = (x.strip() for x in s.rsplit("|", 1))
        if not label or not re.match(r"https?://", url):
            sys.exit(f"--source needs a plain-English label and an http(s) URL, got: {s}")
        items.append(f'<li><a href="{html.escape(url, quote=True)}" target="_blank" rel="noopener">'
                     f'{html.escape(label, quote=False)}</a></li>')
    t = open(METHOD_TEMPLATE, encoding="utf-8").read()
    t = re.sub(r"<!--(?! /?pub:method).*?-->\n?", "", t, flags=re.S)
    text = re.sub(r"\s*Not investment advice\.?\s*$", "", " ".join(method.split()))
    return (t.replace("{{METHOD}}", html.escape(text, quote=False))
             .replace("{{SOURCES}}", "\n".join(items)).strip())


def swap_method(src, block):
    a, b = METHOD_MARK
    i = src.find(a)
    if i >= 0:
        return src[:i] + block + src[src.find(b, i) + len(b):]
    for tag in ("</footer>", "</main>", "</body>"):
        k = src.rfind(tag)
        if k >= 0:
            return src[:k] + block + "\n" + src[k:]
    return src + block


def set_method(slug, method, sources):
    p = os.path.join(ROOT, slug, "report.html")
    src = open(p, encoding="utf-8").read()
    open(p, "w", encoding="utf-8").write(swap_method(src, render_method(method, sources)))


# --------------------------------------------------------------- share tags
def card_version():
    m = re.search(r'^CARD_VERSION = "([^"]+)"', open(os.path.join(ROOT, "scripts", "og.py")).read(), re.M)
    return m.group(1) if m else "1"


def card_time(rel):
    """When scripts/og.py last rendered this card (ISO 8601 with offset)."""
    times = json.load(open(CARDS)) if os.path.exists(CARDS) else {}
    if rel not in times:
        sys.exit(f"No render time for {rel} in data/cards.json; run python3 scripts/publish.py og")
    return times[rel]


def version(ts):
    """Compact cache-buster from a render time: 20261128T004512-1."""
    return re.sub(r"[-:]", "", ts[:19]) + "-" + card_version()


def og_tags(title, desc, url, image, alt, published, modified, kind="article"):
    """Open Graph, Twitter, author and date tags. published/modified are ISO 8601 times."""
    e = lambda x: html.escape(x, quote=True)
    tags = [
        ("name", "author", AUTHOR), ("property", "article:author", AUTHOR),
        ("property", "article:published_time", published),
        ("property", "article:modified_time", modified),
        ("property", "og:updated_time", modified),
        ("name", "publish_date", published),
        ("property", "og:publish_date", published),
        ("property", "og:type", kind), ("property", "og:site_name", SITE_TITLE),
        ("property", "og:title", title), ("property", "og:description", desc),
        ("property", "og:url", url), ("property", "og:image", image),
        ("property", "og:image:width", "1200"), ("property", "og:image:height", "630"),
        ("property", "og:image:alt", alt),
        ("name", "twitter:card", "summary_large_image"), ("name", "twitter:title", title),
        ("name", "twitter:description", desc), ("name", "twitter:image", image),
        ("name", "twitter:image:alt", alt),
    ]
    return (OG_MARK[0] + "\n" + "\n".join(f'<meta {k}="{n}" content="{e(v)}">' for k, n, v in tags)
            + "\n" + OG_MARK[1])


def bank_head(slug, row):
    rendered = card_time(f"{slug}/og.png")
    published = row.get("published_at") or rendered
    title = f'{row["bank"]} failure, {fmt_date(row["closed"])}'
    url = f"{SITE_URL}{slug}/"
    out = [og_tags(title, row["headline"], url, f"{url}og.png?v={version(rendered)}",
                   f'{row["bank"]} failure card: Texas ratio, total assets and estimated cost to the FDIC fund',
                   published, rendered)]
    out.append(f'<link rel="canonical" href="{url}">')
    ld = {"@context": "https://schema.org", "@type": "Article", "headline": title,
          "description": row["headline"], "datePublished": published,
          "dateModified": rendered, "url": url,
          "image": f"{url}og.png", "author": {"@type": "Person", "name": AUTHOR, "url": AUTHOR_URL},
          "about": {"@type": "BankOrCreditUnion", "name": row["bank"],
                    "address": f'{row["city"]}, {row["state"]}'}}
    ds = {"@context": "https://schema.org", "@type": "Dataset", "name": f'{row["bank"]} call report series',
          "description": f'Quarterly call report figures for {row["bank"]} before its failure.',
          "url": url, "creator": {"@type": "Person", "name": AUTHOR, "url": AUTHOR_URL},
          "distribution": [{"@type": "DataDownload", "encodingFormat": "application/json", "contentUrl": f"{url}data.json"},
                           {"@type": "DataDownload", "encodingFormat": "text/csv", "contentUrl": f"{url}data.csv"}]}
    for obj in (ld, ds):
        out.append('<script type="application/ld+json">' + json.dumps(obj) + "</script>")
    if row.get("preliminary"):
        out.append('<meta name="robots" content="noindex">')
    return "\n".join(out)


PUB_CSS = """<style>
.pub-nav{max-width:760px;margin:0 auto;padding:12px 16px 0;font:600 .875rem/1.4 var(--sans,system-ui,-apple-system,sans-serif)}
.pub-nav a{color:var(--color-secondary,#2C4A6E)}
.pub-pre{max-width:760px;margin:8px auto 0;padding:0 16px;font:.875rem/1.5 var(--sans,system-ui,sans-serif);color:var(--color-warning,#7A4F00)}
.pub-pre span{display:block;background:var(--color-warning-lt,#FFF4DC);border:1px solid var(--color-border,#E2DFD8);border-radius:8px;padding:8px 16px}
.pub-dl{font-size:.875rem}
</style>"""


def build_page(slug, row):
    d = os.path.join(ROOT, slug)
    src = open(os.path.join(d, "report.html"), encoding="utf-8").read()
    depth = "../" * slug.count("/") + "../"
    src = CDN_D3.sub(f'<script src="{depth}assets/d3.min.js"></script>', src)
    hd = re.search(r"<head[^>]*>", src, re.I)
    src = src[:hd.end()] + "\n" + THEME_HEAD + src[hd.end():]
    h = re.search(r"</head>", src, re.I)
    src = src[:h.start()] + bank_head(slug, row) + "\n" + src[h.start():]
    nav = PUB_CSS + f'<nav class="pub-nav"><a href="{depth}">← All U.S. bank failures</a></nav>'
    if row.get("preliminary"):
        nav += ('<p class="pub-pre" role="note"><span>Preliminary: published for review. The figures come from '
                'the bank\'s call reports and passed automated checks, but the report has not had its final read. '
                'See the data notes at the end.</span></p>')
    m = re.search(r"<body[^>]*>", src, re.I)
    src = src[:m.end()] + "\n" + nav + "\n" + src[m.end():]
    dl = ('<p class="pub-dl">Download the data: <a href="data.json">JSON</a>, '
          '<a href="data.csv">CSV</a></p>')
    k = src.find(METHOD_MARK[0])
    if k >= 0:
        src = src[:k] + dl + "\n" + src[k:]
    src = add_changes_link(src, depth)
    open(os.path.join(d, "index.html"), "w", encoding="utf-8").write(src)


def changes_link(root):
    return (f'{CHANGES_MARK[0]}<p class="pub-chg"><a href="{root}changes/">Change log</a>: '
            f'every change to this site, by date.</p>{CHANGES_MARK[1]}')


def add_changes_link(src, root):
    """Put the change log link at the end of the page's footer (once; rebuilds replace it)."""
    src = re.sub(re.escape(CHANGES_MARK[0]) + r".*?" + re.escape(CHANGES_MARK[1]) + r"\n?", "", src, flags=re.S)
    k = src.rfind("</footer>")
    if k < 0:
        k = src.rfind("</body>")
    return src[:k] + changes_link(root) + "\n" + src[k:]


def write_csv(slug):
    data = json.load(open(os.path.join(ROOT, slug, "data.json")))
    series = data["series"]
    quarters = [p["quarter"] for p in next(iter(series.values()))]
    with open(os.path.join(ROOT, slug, "data.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["quarter"] + list(series))
        for i, q in enumerate(quarters):
            w.writerow([q] + [series[k][i]["value"] for k in series])


# ------------------------------------------------------------------ indexes
INDEX_CSS = """
:root{--bg:#000000;--surface:#0D0D0D;--fg:#F0EDEA;--muted:#A39F99;--rule:#1F1F1F;--accent:#5B9BD5;--loss:#FF6B52;--warn:#F5A623;--knob:#F0EDEA;color-scheme:dark}
:root[data-theme="light"]{--bg:#F7F6F3;--surface:#FFFFFF;--fg:#1A1918;--muted:#5C5750;--rule:#E2DFD8;--accent:#2C4A6E;--loss:#C8412D;--warn:#7A4F00;--knob:#FFFFFF;color-scheme:light}
.top{display:flex;justify-content:flex-end;align-items:center;gap:8px;font-size:.875rem;color:var(--muted);margin-bottom:16px}
.toggle{position:relative;display:inline-block;width:52px;height:28px;cursor:pointer}
.toggle input{position:absolute;opacity:0;width:100%;height:100%;margin:0;cursor:pointer}
.toggle-track{position:absolute;inset:0;border-radius:14px;background:var(--rule);border:1px solid var(--rule)}
.toggle-track::after{content:'';position:absolute;top:2px;left:2px;width:22px;height:22px;border-radius:50%;background:var(--knob);border:1px solid var(--rule);transition:transform .28s cubic-bezier(.34,1.56,.64,1)}
.toggle input:checked+.toggle-track::after{transform:translateX(24px)}
.toggle input:focus-visible+.toggle-track{outline:3px solid var(--accent);outline-offset:2px}
@media (prefers-reduced-motion:reduce){.toggle-track::after{transition:none}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);font:1rem/1.5 system-ui,-apple-system,"Segoe UI",sans-serif;font-variant-numeric:tabular-nums}
main{max-width:46rem;margin:0 auto;padding:2rem max(16px,env(safe-area-inset-right,0px)) 4rem max(16px,env(safe-area-inset-left,0px))}
h1{font-size:1.953rem;line-height:1.2;margin:0 0 .5rem;text-wrap:balance}
h2{font-size:1.25rem;margin:2rem 0 .25rem;display:flex;align-items:baseline;gap:8px}
h2 a{color:inherit;text-decoration:none}
h2 .ct{font-size:.875rem;font-weight:500;color:var(--muted)}
.sub{color:var(--muted);margin:0 0 1rem;max-width:60ch}
.yr{color:var(--muted);font-size:.875rem;margin:0 0 12px}
ul{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:8px}
.it{display:flex;flex-direction:column;gap:2px;background:var(--surface);border:1px solid var(--rule);border-radius:12px;padding:12px 16px;color:inherit;text-decoration:none;min-width:0}
a.it{border-left:4px solid var(--loss)}
a.it:hover,a.it:focus-visible{border-color:var(--accent);border-left-color:var(--loss)}
a.it:focus-visible{outline:3px solid var(--accent);outline-offset:2px}
a.it.rc,a.it.rc:hover,a.it.rc:focus-visible{border-left-color:var(--accent)}
.nm{font-weight:650}
a.it .nm{color:var(--accent);text-decoration:underline;text-underline-offset:2px}
.mt{color:var(--muted);font-size:.875rem}
.hl{margin-top:4px;line-height:1.4}
.tag{font-size:.875rem;color:var(--warn);margin-left:8px;white-space:nowrap}
.none{color:var(--muted);font-size:.875rem}
footer{margin-top:2.5rem;color:var(--muted);font-size:.875rem}
footer a{color:var(--accent)}
footer p{margin:.5rem 0 0}
.chg{background:var(--surface);border:1px solid var(--rule);border-radius:12px;padding:0 16px;gap:0}
.chg li{padding:12px 0;border-top:1px solid var(--rule);display:flex;flex-direction:column;gap:2px;line-height:1.45}
.chg li:first-child{border-top:0}
.chg .ar{font-size:.875rem;font-weight:600;color:var(--muted)}
.chg a{color:var(--accent);text-underline-offset:2px}
"""


def year_section(year, fails, reports, prefix, heading_link=True):
    by_slug = {r["slug"]: r for r in reports}
    fails = sorted(fails, key=lambda f: f["closed"], reverse=True)
    total = sum(f["assets_m"] for f in fails)
    items = []
    for f in fails:
        slug = f"{year}/{f['slug']}" if f.get("slug") else None
        r = by_slug.get(slug)
        meta = (f'{html.escape(f["city"])}, {f["state"]} · closed {fmt_date(f["closed"])} · '
                f'{money(f["assets_m"])} in assets')
        if not f.get("fdic_confirmed", True):
            meta += ' <span class="tag">Reported; not yet on the FDIC list</span>'
        if r:
            pre = ' <span class="tag">Preliminary</span>' if r.get("preliminary") else ""
            items.append(f'<li><a class="it" href="{prefix}{slug}/"><span class="nm">{html.escape(f["bank"])}</span>'
                         f'<span class="mt">{meta}{pre}</span>'
                         f'<span class="hl">{html.escape(r["headline"])}</span></a></li>')
        else:
            items.append(f'<li><div class="it"><span class="nm">{html.escape(f["bank"])}</span>'
                         f'<span class="mt">{meta}</span><span class="none">Report not published yet</span></div></li>')
    word = "failure" if len(fails) == 1 else "failures"
    title = f'<a href="{prefix}{year}/">{year}</a>' if heading_link else str(year)
    return (f'<section aria-labelledby="y{year}"><h2 id="y{year}">{title} '
            f'<span class="ct">{len(fails)} {word}, {money(total)} in assets</span></h2>'
            f'<ul>{"".join(items)}</ul></section>')


def page(title, desc, url, image, body, stamp, kind="website", root="", log_link=True):
    ld = {"@context": "https://schema.org", "@type": "CollectionPage", "name": title,
          "description": desc, "url": url, "image": image.split("?")[0],
          "datePublished": stamp, "dateModified": stamp,
          "author": {"@type": "Person", "name": AUTHOR, "url": AUTHOR_URL}}
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
{THEME_HEAD}
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>{html.escape(title)}</title>
<meta name="description" content="{html.escape(desc, quote=True)}">
<link rel="canonical" href="{url}">
{og_tags(title, desc, url, image, "U.S. Bank Failures by @dmgerbino: count of bank closures this year", stamp, stamp, kind)}
<script type="application/ld+json">{json.dumps(ld)}</script>
<style>{INDEX_CSS}</style></head><body><main>
<div class="top"><span id="theme-label" aria-live="polite">Dark mode</span>
<label class="toggle" for="theme-toggle"><input type="checkbox" id="theme-toggle" role="switch" aria-label="Dark mode" aria-checked="true" checked><span class="toggle-track"></span></label></div>
{body}
<footer>By <a href="https://dmgerbino.com">dmgerbino.com</a>. Failure list from the FDIC; reports built from call report data. Not investment advice.{"" if not log_link else chr(10) + changes_link(root)}</footer>
</main>
<script>(function(){{var r=document.documentElement,t=document.getElementById("theme-toggle"),l=document.getElementById("theme-label");
function a(d){{r.setAttribute("data-theme",d?"dark":"light");t.checked=d;t.setAttribute("aria-checked",String(d));l.textContent=d?"Dark mode":"Light mode"}}
a(r.getAttribute("data-theme")!=="light");
t.addEventListener("change",function(){{a(t.checked);try{{localStorage.setItem("{THEME_KEY}",t.checked?"dark":"light")}}catch(e){{}}}})}})()</script>
</body></html>
"""


def recap_section():
    """A link to each year's recap page (recap/<year>/index.html), newest first."""
    d = os.path.join(ROOT, "recap")
    items = []
    for y in sorted(os.listdir(d) if os.path.isdir(d) else [], reverse=True):
        f = os.path.join(d, y, "index.html")
        if not os.path.isfile(f):
            continue
        src = open(f, encoding="utf-8").read()
        t = re.search(r"<title>(.*?)</title>", src, re.S)
        m = re.search(r'<meta property="og:description" content="(.*?)"', src, re.S)
        if not t:
            continue
        items.append(f'<li><a class="it rc" href="recap/{y}/"><span class="nm">{t.group(1).strip()}</span>'
                     + (f'<span class="hl">{m.group(1).strip()}</span>' if m else "") + '</a></li>')
    if not items:
        return ""
    return f'<section aria-label="Recap"><ul>{"".join(items)}</ul></section>'


def build_index(rows):
    fails = load(FAILURES)
    years = sorted({f["closed"][:4] for f in fails}, reverse=True)
    # The home card is re-rendered on every publish; its render time is the
    # publish date of the home and year pages and the image's cache-buster.
    stamp = card_time("og.png")
    image = f"{SITE_URL}og.png?v={version(stamp)}"
    sections = [year_section(y, [f for f in fails if f["closed"].startswith(y)], rows, "") for y in years]
    body = (f"<h1>{SITE_TITLE}</h1><p class=\"sub\">Every U.S. bank closed by regulators, by year. "
            f"Each report charts the bank's last five years of call report data. Newest first.</p>"
            + recap_section() + "".join(sections))
    open(os.path.join(ROOT, "index.html"), "w", encoding="utf-8").write(page(SITE_TITLE, SITE_DESC, SITE_URL, image, body, stamp))
    for y in years:
        os.makedirs(os.path.join(ROOT, y), exist_ok=True)
        yf = [f for f in fails if f["closed"].startswith(y)]
        t = f"U.S. bank failures in {y}"
        d = f"All {len(yf)} U.S. bank failures in {y}, with reports charting the data behind each."
        body = (f'<nav class="yr"><a href="../">← All years</a></nav><h1>{t}</h1>'
                + year_section(y, yf, rows, "../", heading_link=False))
        open(os.path.join(ROOT, y, "index.html"), "w", encoding="utf-8").write(
            page(t, d, f"{SITE_URL}{y}/", image, body, stamp, root="../"))
    build_changes(stamp, image)
    for y in os.listdir(os.path.join(ROOT, "recap")) if os.path.isdir(os.path.join(ROOT, "recap")) else []:
        f = os.path.join(ROOT, "recap", y, "index.html")
        if os.path.isfile(f):
            src = open(f, encoding="utf-8").read()
            out = add_changes_link(src, "../../")
            if out != src:
                open(f, "w", encoding="utf-8").write(out)
    open(os.path.join(ROOT, ".nojekyll"), "w").close()


CHANGES_TITLE = "Change log"
CHANGES_DESC = ("Every change to the U.S. Bank Failures site, by date: new reports, corrections, "
                "data refreshes and design changes, down to typography.")


def changes_html(stamp, image):
    rows = changes.load()
    days = []
    for r in rows:
        if not days or days[-1][0] != r["date"]:
            days.append((r["date"], []))
        days[-1][1].append(r)
    secs = []
    for day, items in days:
        lis = []
        for r in items:
            t = html.escape(r["text"], quote=False)
            if r.get("link"):
                lt = html.escape(r["link"]["text"], quote=False)
                t = t.replace(lt, f'<a href="../{html.escape(r["link"]["url"], quote=True)}">{lt}</a>', 1)
            lis.append(f'<li><span class="ar">{html.escape(r["area"])}</span><span>{t}</span></li>')
        word = "change" if len(items) == 1 else "changes"
        secs.append(f'<section aria-labelledby="d{day}"><h2 id="d{day}">{fmt_date(day)} '
                    f'<span class="ct">{len(items)} {word}</span></h2><ul class="chg">{"".join(lis)}</ul></section>')
    body = (f'<nav class="yr"><a href="../">← All U.S. bank failures</a></nav><h1>{CHANGES_TITLE}</h1>'
            f'<p class="sub">Every change to this site, newest first: new reports, corrections, data refreshes '
            f'and design changes, down to typography. Dates are Eastern time.</p>'
            + "".join(secs)
            + '<p class="mt" style="margin-top:1.5rem">Download the log: <a href="../data/changes.json">JSON</a></p>')
    return page(f"{CHANGES_TITLE}: {SITE_TITLE}", CHANGES_DESC, f"{SITE_URL}changes/", image, body, stamp,
                root="../", log_link=False)


def build_changes(stamp, image):
    os.makedirs(os.path.join(ROOT, "changes"), exist_ok=True)
    open(os.path.join(ROOT, "changes", "index.html"), "w", encoding="utf-8").write(changes_html(stamp, image))


def check_sizes():
    big = [os.path.join(dp, f) for dp, _, fs in os.walk(ROOT) if "/.git" not in dp
           for f in fs if os.path.getsize(os.path.join(dp, f)) > MAX_BYTES]
    if big:
        sys.exit("Files over 50 MB: " + ", ".join(big))


# ----------------------------------------------------------------- commands
def render_cards(rows, slugs=(), force=False):
    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    import og
    og.home_png()  # the count can change with any publish
    for r in rows:
        png = os.path.join(ROOT, r["slug"], "og.png")
        if force or r["slug"] in slugs or not os.path.exists(png):
            og.bank_png(r)


def money_card(m):
    return f"${m/1000:.2f}B" if m >= 1000 else f"${m:.0f}M" if m >= 100 else f"${m:.1f}M"


def method_text(d, read_on):
    F, fail = d["facts"], d["failure"]
    cost = (f"The estimated cost to the Deposit Insurance Fund is from the {fail['cost_source']}"
            if fail.get("cost_source") else "The FDIC had not published a cost estimate")
    return (f"Quarterly figures cover {F['first_quarter']} to {F['last_quarter']} and come from "
            f"{d['bank']['name']}'s call reports as published by the FDIC (BankFind), in thousands of dollars as filed. "
            f"Income items are filed year to date and converted to single quarters; margins and deposit costs use "
            f"average balances. The Texas ratio and other ratios are computed from the call report lines (definitions "
            f"in Data notes), and every figure was recomputed independently before publishing. {cost}; assets and "
            f"deposits at failure are from the FDIC's failure announcement. Regulatory events link to the regulators' "
            f"releases. Data was read on {read_on}.")


def cmd_add(a):
    """Publish a report folder made by fetch_bank.py + render_report.py (and passed by verify.py)."""
    src = os.path.abspath(a.dir)
    d = json.load(open(os.path.join(src, "data.json")))
    n = json.load(open(os.path.join(src, "narrative.json")))
    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    from render_report import fill
    F, fail, bank = d["facts"], d["failure"], d["bank"]
    year = fail["closed"][:4]
    slug = f"{year}/{a.slug}"
    if not any(f.get("slug") == a.slug and f["closed"] == fail["closed"] for f in load(FAILURES)):
        sys.exit(f"{a.slug} (closed {fail['closed']}) is not in data/failures.json; run scripts/fetch_failures.py.")
    dest = os.path.join(ROOT, slug)
    os.makedirs(dest, exist_ok=True)
    for name in ("data.json", "narrative.json", "report.html"):
        if os.path.abspath(os.path.join(src, name)) != os.path.abspath(os.path.join(dest, name)):
            shutil.copyfile(os.path.join(src, name), os.path.join(dest, name))
    write_csv(slug)

    import og
    read_on = date.today().strftime("%b %-d, %Y")
    sources = [f'{s["label"]}|{s["url"]}' for s in d["sources"]]
    for e in n.get("external", {}).values():
        sources.append(f'{e["label"]}|{e["url"]}')
    seen, uniq = set(), []
    for s in sources:
        if s.rsplit("|", 1)[1] not in seen:
            seen.add(s.rsplit("|", 1)[1]); uniq.append(s)
    set_method(slug, method_text(d, read_on), uniq)

    cost = F.get("est_cost_m")
    spec = {"place": f'{bank["city"]}, {bank["state"]}', "acquirer": fail["acquirer"],
            "assets": money_card(F["assets_last_m"]), "assets_note": f'{F["last_quarter"]} call report',
            "cost": money_card(cost) if cost else "Pending",
            "cost_note": ("FDIC latest estimate" if "latest" in (fail.get("cost_source") or "") else "FDIC estimate")
                         if cost else "FDIC has not estimated it yet"}
    json.dump(spec, open(os.path.join(dest, "og.json"), "w"), indent=2, ensure_ascii=False)

    rows = load()
    today = date.today().isoformat()
    row = {"slug": slug, "year": int(year), "bank": bank["name"], "city": bank["city"], "state": bank["state"],
           "closed": fail["closed"], "acquirer": fail["acquirer"],
           "headline": fill(n["headline"], F, n.get("external", {})), "added": today,
           "published_at": og.now_iso()}
    if a.preliminary:
        row["preliminary"] = True
    old = next((r for r in rows if r["slug"] == slug), None)
    if old:
        row["added"] = old["added"]
        row["published_at"] = old.get("published_at") or row["published_at"]
        if row["added"] != today:
            row["updated"] = today
    rows = [r for r in rows if r["slug"] != slug] + [row]
    save(rows)
    link = {"text": bank["name"], "url": f"{slug}/"}
    if not old:
        changes.add(f'Added a report on {bank["name"]}, closed {fmt_date(fail["closed"])}'
                    + (", published as preliminary for review." if a.preliminary else "."), "Report", link)
    elif old.get("preliminary") and not a.preliminary:
        changes.add(f'Marked the {bank["name"]} report final after review.', "Report", link)
    elif a.preliminary and not old.get("preliminary"):
        changes.add(f'Marked the {bank["name"]} report preliminary again while its figures are checked.', "Report", link)
    lines = list(a.change)
    if old and not lines and bool(old.get("preliminary")) == bool(a.preliminary):
        lines = [f'Updated the {bank["name"]} report.']
    for c in lines:
        changes.add(c, a.area, link if bank["name"] in c else None)
    render_cards(rows, slugs=[slug])
    cmd_build(None)


def log_changes(a):
    for c in getattr(a, "change", None) or []:
        changes.add(c, a.area)


def cmd_og(a):
    log_changes(a)
    rows = load()
    render_cards(rows, slugs=a.slug, force=not a.slug)
    cmd_build(None)


def cmd_log(a):
    link = {"text": a.link_text, "url": a.link} if a.link else None
    if not changes.add(a.text, a.area, link):
        print("Already logged today.")
    cmd_build(None)


def git(*args):
    return subprocess.run(["git", "-C", ROOT, *args], capture_output=True, text=True).stdout


def cmd_check(_):
    """Fail if the site changed without a change-log line, or the Changes page is out of date."""
    bad = []
    stamp = card_time("og.png")
    want = changes_html(stamp, f"{SITE_URL}og.png?v={version(stamp)}")
    have_p = os.path.join(ROOT, "changes", "index.html")
    if not os.path.exists(have_p) or open(have_p, encoding="utf-8").read() != want:
        bad.append("The Changes page is out of date: run python3 scripts/publish.py build.")
    paths = {l[3:].split(" -> ")[-1].strip('"') for l in git("status", "--porcelain", "-uall").splitlines() if l.strip()}
    if git("rev-parse", "--abbrev-ref", "@{upstream}").strip():
        paths |= set(git("diff", "--name-only", "@{upstream}", "HEAD").split())
    site = sorted(p for p in paths if not p.startswith(NOT_SITE) and p not in ("data/changes.json", "changes/index.html"))
    if site and "data/changes.json" not in paths:
        bad.append("The site changed but data/changes.json didn't. Log each change with "
                   "python3 scripts/publish.py log --area <Area> \"What changed\". Changed: " + ", ".join(site[:8])
                   + (" …" if len(site) > 8 else ""))
    if bad:
        sys.exit("\n".join("FAIL " + b for b in bad))
    print("PASS change log")


def cmd_build(a):
    if a is not None:
        log_changes(a)
    rows = load()
    for r in rows:
        build_page(r["slug"], r)
    build_index(rows)
    check_sizes()
    print(f"Built {len(rows)} report page(s), the home page and the year pages")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest="cmd", required=True)
    p = sp.add_parser("add", help="Publish a verified report folder (data.json, narrative.json, report.html)")
    p.add_argument("--slug", required=True)
    p.add_argument("--dir", required=True)
    p.add_argument("--preliminary", action="store_true")
    def change_args(q, area):
        q.add_argument("--change", action="append", default=[],
                       help="A change-log line in plain words (repeatable)")
        q.add_argument("--area", default=area, choices=changes.AREAS)
    change_args(p, "Report")
    p.set_defaults(fn=cmd_add)
    b = sp.add_parser("build")
    change_args(b, "Site")
    b.set_defaults(fn=cmd_build)
    o = sp.add_parser("og")
    o.add_argument("--slug", action="append", default=[])
    change_args(o, "Site")
    o.set_defaults(fn=cmd_og)
    lg = sp.add_parser("log", help="Add one line to the change log and rebuild the Changes page")
    lg.add_argument("text")
    lg.add_argument("--area", default="Site", choices=changes.AREAS)
    lg.add_argument("--link", help="Site-relative URL to link, e.g. 2026/nano-banc/")
    lg.add_argument("--link-text", help="The words in the line to put the link on")
    lg.set_defaults(fn=cmd_log)
    sp.add_parser("check", help="Before every commit: the change log covers the site's changes").set_defaults(fn=cmd_check)
    a = ap.parse_args()
    a.fn(a)
