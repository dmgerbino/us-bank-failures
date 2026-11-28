#!/usr/bin/env python3
"""Open Graph share cards (1200 x 630 PNG) for the U.S. Bank Failures site.

Same card system as bank-earnings-reports: Inter, pure black, and an empty
bottom band because X lays the site domain over the bottom of the image.
Needs cairosvg (python3 -m pip install cairosvg) and the Inter font.

    python3 scripts/og.py                 # home card and any missing bank cards
    python3 scripts/og.py --all           # re-render every card
    python3 scripts/og.py 2026/nano-banc  # re-render one bank's card

Inputs:
  data/failures.json        every U.S. failure: the home card's count, total and dots
  reports.json              published reports (slug, year, bank, closed, added, updated)
  <year>/<slug>/og.json     the bank card's figures (place, acquirer, assets, cost, notes)
  <year>/<slug>/data.json   facts table; the card reads its "texas_ratio" series
Outputs: og.png at the root (home) and <year>/<slug>/og.png for each bank.
"""
import datetime as dt
import json
import os
import re
import sys
from html import escape

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
W, H, PAD = 1200, 630, 64
# X lays the site domain over the bottom of a summary_large_image card,
# so the bottom SAFE_BOTTOM px stay plain background: no text, no chart.
SAFE_BOTTOM = 96
CONTENT_BOTTOM = H - SAFE_BOTTOM
# Bump when the card layout changes so the ?v= on og:image changes.
CARD_VERSION = "1"

BG, FG, MUTED, RULE = "#000000", "#F0EDEA", "#A39F99", "#25292E"
ACCENT = "#5B9BD5"   # brand blue: site name, place
LOSS = "#FF6B52"     # failure signal: count, Texas ratio
FONT = "Inter"
SITE = "dmgerbino.github.io/us-bank-failures"


def text(x, y, s, size, fill=FG, weight=400, anchor="start", ls=0):
    return (f'<text x="{x:.1f}" y="{y:.1f}" font-family="{FONT}" font-size="{size:g}" '
            f'font-weight="{weight}" fill="{fill}" text-anchor="{anchor}" '
            f'letter-spacing="{ls}">{escape(s)}</text>')


def check_safe_band(body):
    """Refuse any text baseline or chart point inside the bottom band X covers."""
    limit = CONTENT_BOTTOM - 12
    ys = [float(y) for y in re.findall(r'<text[^>]* y="([\d.]+)"', body)]
    ys += [float(y) for y in re.findall(r'\by[12]?="([\d.]+)"', body)]
    ys += [float(y) for y in re.findall(r'[ML]\s*[\d.]+,([\d.]+)', body)]
    ys += [float(c) + float(r) for c, r in re.findall(r'cy="([\d.]+)" r="([\d.]+)"', body)]
    bad = [y for y in ys if y > limit]
    if bad:
        raise ValueError(f"Card content at y={max(bad):.0f} enters the bottom {SAFE_BOTTOM}px kept clear for X.")


def svg_doc(body):
    check_safe_band(body)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" '
            f'viewBox="0 0 {W} {H}"><rect width="{W}" height="{H}" fill="{BG}"/>{body}</svg>')


def fmt_date(d):
    if isinstance(d, str):
        d = dt.date.fromisoformat(d)
    return d.strftime("%b %-d, %Y")


def money(m):
    return f"${m/1000:.1f}B" if m >= 1000 else f"${m:.0f}M"


CARDS = os.path.join(ROOT, "data", "cards.json")
TZ = "America/New_York"


def now_iso():
    """Current time in Eastern, with its UTC offset, e.g. 2026-11-28T00:45:12-05:00."""
    from zoneinfo import ZoneInfo
    return dt.datetime.now(ZoneInfo(TZ)).replace(microsecond=0).isoformat()


def stamp(png_path):
    """Record when a card was rendered. Pages use it as their publish/modified time
    and in the og:image ?v= so social sites refetch the new card."""
    rel = os.path.relpath(png_path, ROOT)
    if rel.startswith(".."):   # a test render outside the site: nothing to record
        return now_iso()
    times = json.load(open(CARDS)) if os.path.exists(CARDS) else {}
    times[rel] = now_iso()
    with open(CARDS, "w") as f:
        json.dump(dict(sorted(times.items())), f, indent=2)
        f.write("\n")
    return times[rel]


def render(svg, png_path):
    try:
        import cairosvg
    except ImportError:
        sys.exit("Rendering share cards needs cairosvg: python3 -m pip install cairosvg")
    cairosvg.svg2png(bytestring=svg.encode(), write_to=png_path, output_width=W, output_height=H)
    stamp(png_path)
    return png_path


# ------------------------------------------------------------------ home card
def home_card(year, failures, today):
    """failures: dicts from data/failures.json closed in `year`."""
    n = len(failures)
    b = [f'<rect x="{PAD}" y="52" width="8" height="140" rx="4" fill="{LOSS}"/>']
    b.append(text(PAD + 40, 134, "U.S. Bank Failures", 96, weight=700, ls=-2))
    b.append(text(PAD + 40, 184, "Every closure, charted from call report data.", 32, MUTED))

    if n == 0:
        # Before the year's first failure: say so, and carry last year's total.
        prior = [f for f in load_failures() if f["closed"].startswith(str(year - 1))]
        b.append(text(PAD + 40, 300, f"No U.S. banks closed yet in {year}", 48, FG, 700, ls=-0.5))
        b.append(text(PAD + 40, 348, f"{len(prior)} closed in {year - 1}, "
                      f"{money(sum(f['assets_m'] for f in prior))} in assets", 30, MUTED))
    else:
        total = sum(f["assets_m"] for f in failures)
        num = str(n)
        b.append(text(PAD + 32, 362, num, 176, LOSS, 700, ls=-6))
        nx = PAD + 32 + 100 * len(num) + 24
        word = "bank" if n == 1 else "banks"
        last = max(dt.date.fromisoformat(f["closed"]) for f in failures)
        b.append(text(nx, 300, f"{word} closed in {year}", 44, FG, 700, ls=-0.5))
        b.append(text(nx, 344, f"through {last.strftime('%b %-d')}, {money(total)} in assets", 30, MUTED))

        # Year strip: one dot per failure, area scaled to assets.
        x0, x1, y = PAD + 72, W - PAD - 72, 416
        b.append(text(PAD, y + 9, "Jan", 24, MUTED, 500))
        b.append(text(W - PAD, y + 9, "Dec", 24, MUTED, 500, "end"))
        b.append(f'<line x1="{x0}" y1="{y}" x2="{x1}" y2="{y}" stroke="{RULE}" stroke-width="2"/>')
        jan1 = dt.date(year, 1, 1)
        days = (dt.date(year, 12, 31) - jan1).days
        amax = max(f["assets_m"] for f in failures)
        biggest = max(failures, key=lambda f: f["assets_m"])
        for f in sorted(failures, key=lambda f: -f["assets_m"]):
            cx = x0 + (x1 - x0) * (dt.date.fromisoformat(f["closed"]) - jan1).days / days
            r = max(6, 26 * (f["assets_m"] / amax) ** 0.5)
            b.append(f'<circle cx="{cx:.1f}" cy="{y}" r="{r:.1f}" fill="{LOSS}" '
                     f'fill-opacity="0.85" stroke="{BG}" stroke-width="2"/>')
            if f is biggest:
                label = f'{f.get("short") or f["bank"]}, {money(f["assets_m"])}'
                if cx - r - 14 > 560:   # room to the left of the dot
                    b.append(text(cx - r - 14, y - 14, label, 24, FG, 500, "end"))
                else:
                    b.append(text(cx + r + 14, y - 14, label, 24, FG, 500))

    b.append(f'<line x1="{PAD}" y1="464" x2="{W-PAD}" y2="464" stroke="{RULE}" stroke-width="2"/>')
    b.append(text(PAD, 510, "By @dmgerbino", 30, FG, 600))
    b.append(text(W - PAD, 510, SITE, 30, ACCENT, 500, "end"))
    return svg_doc("".join(b))


# ------------------------------------------------------------------ bank card
_FONTS = {}


def text_width(s, size, weight=400):
    """Rendered width of s in Inter at this size, measured from the font file."""
    import subprocess
    from PIL import ImageFont
    style = {400: "Regular", 500: "Medium", 600: "SemiBold", 700: "Bold"}[weight]
    if style not in _FONTS:
        path = subprocess.run(["fc-match", "-f", "%{file}", f"Inter:style={style}"],
                              capture_output=True, text=True).stdout.strip()
        if "Inter" not in os.path.basename(path):
            sys.exit("Share cards need the Inter font (fc-match found none). See the skill's setup step.")
        _FONTS[style] = path
    return ImageFont.truetype(_FONTS[style], 100).getlength(s) * size / 100


def short_acquirer(name):
    """Drop legal suffixes so the card line fits: 'First-Citizens Bank & Trust Company' -> 'First-Citizens Bank & Trust'."""
    s = re.sub(r",?\s+(Company|Co\.|Inc\.?|National Association|N\.A\.|fsb|FSB)$", "", name.strip())
    return re.sub(r"^The\s+", "", s)


def bank_card(c, updated=None):
    """c: name, place, closed, acquirer, texas (list), assets, assets_note, cost, cost_note, published."""
    room = W - 2 * PAD
    name_size = min(56, 56 * room / max(text_width(c["name"], 56, 700), 1))
    b = [text(PAD, 84, c["name"], round(name_size, 1), weight=700, ls=-1)]
    # Subtitle: place, closing date, acquirer. Shrink to fit; if still too long, drop the acquirer.
    place = c["place"]
    for tail in (f' · closed {fmt_date(c["closed"])}, deposits to {short_acquirer(c["acquirer"])}',
                 f' · closed {fmt_date(c["closed"])}'):
        width = text_width(place, 32, 600) + text_width(tail, 30, 400)
        scale = min(1.0, room / width)
        if scale >= 0.8:
            break
    b.append(f'<text x="{PAD}" y="130" font-family="{FONT}" font-size="{32 * scale:.1f}">'
             f'<tspan fill="{ACCENT}" font-weight="600">{escape(place)}</tspan>'
             f'<tspan fill="{MUTED}" font-size="{30 * scale:.1f}">{escape(tail)}</tspan></text>')

    vals = c["texas"]
    sx0, sy0, sw, sh = PAD, 168, W - 2 * PAD - 250, 176
    hi = max(max(vals), 110) * 1.02
    pts = [(sx0 + sw * i / (len(vals) - 1), sy0 + sh - sh * v / hi) for i, v in enumerate(vals)]
    y100 = sy0 + sh - sh * 100 / hi
    path = "M" + " L".join(f"{x:.1f},{y:.1f}" for x, y in pts)
    area = path + f" L{pts[-1][0]:.1f},{sy0+sh} L{pts[0][0]:.1f},{sy0+sh} Z"
    b.append(f'<defs><linearGradient id="g" x1="0" y1="0" x2="0" y2="1">'
             f'<stop offset="0" stop-color="{LOSS}" stop-opacity="0.22"/>'
             f'<stop offset="1" stop-color="{LOSS}" stop-opacity="0"/></linearGradient></defs>')
    b.append(f'<line x1="{sx0}" y1="{y100:.1f}" x2="{sx0+sw}" y2="{y100:.1f}" stroke="{MUTED}" '
             f'stroke-width="2" stroke-dasharray="2 8" stroke-linecap="round" opacity="0.7"/>')
    b.append(text(sx0, y100 - 12, "100% warning line", 22, MUTED))
    b.append(f'<path d="{area}" fill="url(#g)"/>')
    b.append(f'<path d="{path}" fill="none" stroke="{LOSS}" stroke-width="4" '
             f'stroke-linejoin="round" stroke-linecap="round"/>')
    ex, ey = pts[-1]
    b.append(f'<circle cx="{ex:.1f}" cy="{ey:.1f}" r="16" fill="{LOSS}" opacity="0.25"/>')
    b.append(f'<circle cx="{ex:.1f}" cy="{ey:.1f}" r="9" fill="{LOSS}" stroke="{BG}" stroke-width="3"/>')
    my = sy0 + 40
    years = round(len(vals) / 4)
    b.append(text(W - PAD, my, f'{vals[-1]:.0f}%', 56, LOSS, 700, "end", -1))
    b.append(text(W - PAD, my + 38, "Texas ratio,", 26, MUTED, 400, "end"))
    b.append(text(W - PAD, my + 70, f'up from {vals[0]:.0f}% in', 26, MUTED, 400, "end"))
    b.append(text(W - PAD, my + 102, f'{years} years' if years != 1 else "a year", 26, MUTED, 400, "end"))

    ny = 396
    b.append(text(PAD, ny, "Total assets", 28, MUTED, 500))
    b.append(text(PAD, ny + 62, c["assets"], 64, FG, 700, ls=-1))
    b.append(text(PAD, ny + 100, c["assets_note"], 28, MUTED))
    ex2 = PAD + 420
    b.append(text(ex2, ny, "Est. cost to FDIC fund", 28, MUTED, 500))
    b.append(text(ex2, ny + 62, c["cost"], 64, FG, 700, ls=-1))
    b.append(text(ex2, ny + 100, c["cost_note"], 28, MUTED))
    b.append(text(W - PAD, ny, "U.S. Bank Failures", 26, ACCENT, 600, "end"))
    b.append(text(W - PAD, ny + 34, "by @dmgerbino", 26, MUTED, 400, "end"))
    fy = ny + 100
    if updated:
        b.append(text(W - PAD, fy - 34, f"Updated {fmt_date(updated)}", 28, FG, 600, "end"))
        b.append(text(W - PAD, fy, f'First published {fmt_date(c["published"])}', 24, MUTED, 400, "end"))
    else:
        b.append(text(W - PAD, fy, f'Published {fmt_date(c["published"])}', 28, FG, 600, "end"))
    return svg_doc("".join(b))


# -------------------------------------------------------------- repo plumbing
def load_failures():
    return json.load(open(os.path.join(ROOT, "data", "failures.json")))


def load_reports():
    p = os.path.join(ROOT, "reports.json")
    return json.load(open(p)) if os.path.exists(p) else []


def load_spec(slug):
    p = os.path.join(ROOT, slug, "og.json")
    return json.load(open(p)) if os.path.exists(p) else None


def home_png(today=None):
    today = today or dt.date.today()
    year = today.year
    rows = [f for f in load_failures() if f["closed"].startswith(str(year))]
    return render(home_card(year, rows, today), os.path.join(ROOT, "og.png"))


def bank_png(row):
    slug = row["slug"]
    spec = load_spec(slug)
    data = json.load(open(os.path.join(ROOT, slug, "data.json")))
    texas = [q["value"] for q in data["series"]["texas_ratio"]]
    c = dict(spec, name=row["bank"], closed=row["closed"], texas=texas,
             published=row["added"])
    return render(bank_card(c, row.get("updated")), os.path.join(ROOT, slug, "og.png"))


if __name__ == "__main__":
    args = sys.argv[1:]
    force = "--all" in args
    named = [a for a in args if not a.startswith("--")]
    home_png()
    for r in load_reports():
        png = os.path.join(ROOT, r["slug"], "og.png")
        if force or r["slug"] in named or not os.path.exists(png):
            bank_png(r)
    print("Share cards rendered.")
