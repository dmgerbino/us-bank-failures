#!/usr/bin/env python3
"""Render a failure report from data.json + narrative.json into report.html.

    python3 scripts/render_report.py --dir 2026/nano-banc [--out path/report.html]

Narrative text never types a figure. It cites computed facts as placeholders:
    {texas_last:pct1}  -> 209.8%        {nonaccrual_last_m:usd} -> $123M
    {est_cost_m:usd}   -> $114M         {worst_quarter}         -> Q3 2025
    {closed:date}      -> Sep 25, 2026  {nonaccrual_multiple:x} -> 17.1 times
    {ext.KEY}          -> an external fact from narrative.json "external", which
                          must carry its own source URL (cited in Method and sources)
Formats: pct0 pct1 pct2 usd usd0 usd1 usdabs usdk x date int raw (default raw). usdk shows $ millions in thousands, for very small banks.

narrative.json fields:
  headline     one-line finding (home list, og:description)
  dek          two or three sentences under the title
  sections     {texas|credit|margin|funding|income|capital|resolution: {h2, p}}
               each h2 states the finding; p explains it
  annotations  [{chart, series?, quarter, text, dx, dy, anchor, wide_only?}]
  timeline     [{date: YYYY-MM-DD | YYYY-MM | YYYY, text, url}]  regulatory and enforcement events
  notes        extra data notes (strings, placeholders allowed)
  external     {KEY: {value, label, url}}
"""
import argparse
import datetime as dt
import html
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEMPLATE = os.path.join(ROOT, "templates", "report.html")
TOKEN = re.compile(r"\{(ext\.)?([a-z0-9_]+)(?::([a-z0-9]+))?\}")
SECTION_ORDER = ["credit", "margin", "funding", "income", "capital", "resolution"]


def fmt_value(v, f):
    if v is None:
        raise ValueError("placeholder has no value")
    if f in ("pct0", "pct1", "pct2"):
        return f"{float(v):.{f[-1]}f}%"
    if f == "usdk":     # tiny banks: $ millions shown in thousands, e.g. 0.067 -> $67,000
        a, sign = abs(float(v)), "−" if float(v) < 0 else ""
        return f"{sign}${round(a * 1000):,},000"
    if f == "usdabs":   # magnitude only, for "lost $75.3 million"
        return fmt_value(abs(float(v)), "usd1")
    if f in ("usd", "usd0", "usd1"):
        a, sign = abs(float(v)), "−" if float(v) < 0 else ""
        if a >= 1000:
            return f"{sign}${a/1000:.2f}".rstrip("0").rstrip(".") + " billion"
        if f == "usd0" or (f == "usd" and a >= 100):
            return f"{sign}${a:.0f} million"
        return f"{sign}${a:.1f} million"
    if f == "x":
        return f"{float(v):.1f} times".replace(".0 times", " times")
    if f == "int":
        return f"{int(round(float(v))):,}"
    if f == "date":
        return dt.date.fromisoformat(v).strftime("%B %-d, %Y")
    return str(v)


def fill(text, facts, external):
    def sub(m):
        ext, key, f = m.group(1), m.group(2), m.group(3) or "raw"
        if ext:
            if key not in external:
                raise KeyError(f"unknown external fact {{ext.{key}}}")
            return str(external[key]["value"])
        if key not in facts:
            raise KeyError(f"unknown fact {{{key}}}")
        try:
            return fmt_value(facts[key], f)
        except ValueError:
            raise ValueError(f"fact {{{key}}} is empty for this bank; rewrite that sentence")
    return TOKEN.sub(sub, text)


def esc(s):
    return html.escape(s, quote=False)


def table(quarters, cols):
    head = "".join(f"<th>{esc(lbl)}</th>" for lbl, _, _ in cols)
    rows = []
    for q in quarters:
        cells = []
        for _, key, f in cols:
            v = q["metrics"][key]
            cells.append("<td>n/a</td>" if v is None else f"<td>{fmt_value(v, f).replace(' million', 'M').replace(' billion', 'B')}</td>")
        rows.append(f"<tr><td>{q['quarter']}</td>{''.join(cells)}</tr>")
    return (f'<details class="tbl"><summary>Show the numbers</summary><div class="tbl-wrap"><table class="data">'
            f'<thead><tr><th>Quarter</th>{head}</tr></thead><tbody>{"".join(rows)}</tbody></table></div></details>')


def chart_meta(d):
    """Captions, screen-reader text and default readouts, written from the data."""
    F, b = d["facts"], d["bank"]["name"]
    p1 = lambda v: "n/a" if v is None else f"{v:.1f}%"
    u = lambda v: fmt_value(v, "usd").replace(" million", "M").replace(" billion", "B")
    cap = {
        "texas": "Texas ratio: problem assets as a share of tangible equity plus loan loss reserves",
        "credit": "Nonaccrual loans vs. allowance for credit losses",
        "margin": "Cost of interest-bearing deposits vs. net interest margin, annualized by quarter",
        "funding": "Share of total deposits",
        "income": "Quarterly net income",
        "capital": "Regulatory capital ratios. Dashed lines mark the well-capitalized minimums"
                   + (": 10% total risk-based, 5% leverage" if any(v["value"] is not None for v in d["series"]["total_rbc_ratio"]) else ": 5% leverage")
                   + (", and 9% leverage for quarters in the community bank leverage ratio framework." if F.get("cblr_quarters") else "."),
    }
    aria = {
        "texas": f"Line chart: {b} Texas ratio went from {p1(F['texas_first'])} in {F['first_quarter']} to {p1(F['texas_last'])} in {F['last_quarter']}.",
        "credit": f"Line chart: nonaccrual loans went from {u(F['nonaccrual_first_m'])} to {u(F['nonaccrual_last_m'])}; reserves from {u(F['allowance_first_m'])} to {u(F['allowance_last_m'])}.",
        "margin": f"Line chart: deposit cost went from {p1(F['deposit_cost_first'])} to {p1(F['deposit_cost_last'])}; net interest margin from {p1(F['nim_first'])} to {p1(F['nim_last'])}.",
        "funding": f"Line chart: non-interest-bearing deposits went from {p1(F['noninterest_first'])} to {p1(F['noninterest_last'])} of deposits; brokered deposits from {p1(F['brokered_first'])} to {p1(F['brokered_last'])}.",
        "income": f"Bar chart of quarterly net income; the largest loss was {u(F['worst_net_income_m'])} in {F['worst_quarter']}.",
        "capital": f"Line chart: Tier 1 leverage ratio went from {p1(F['leverage_first'])} to {p1(F['leverage_last'])}, peaking at {p1(F['leverage_peak'])} in {F['leverage_peak_quarter']}.",
    }
    readout = {
        "texas": f"Tap or hover a chart for any quarter. {F['n_quarters']} quarters of call reports, {F['first_quarter']} to {F['last_quarter']}.",
        "credit": f"Reserves covered {p1(F['coverage_last'])} of nonaccrual loans in {F['last_quarter']}.",
        "margin": f"Earning assets yielded {p1(F['asset_yield_last'])} in {F['last_quarter']}.",
        "funding": f"Brokered deposits peaked at {p1(F['brokered_peak'])} of deposits in {F['brokered_peak_quarter']}.",
        "income": f"Cumulative net income, {F['first_quarter']} to {F['last_quarter']}: {u(F['cum_net_income_m'])}.",
        "capital": f"Equity went from {u(F['equity_first_m'])} to {u(F['equity_last_m'])}.",
    }
    return {k: {"caption": cap[k], "aria": aria[k], "readout": readout[k]} for k in cap}


TABLES = {
    "texas": [("Texas ratio", "texas_ratio", "pct1")],
    "credit": [("Nonaccrual", "nonaccrual_m", "usd1"), ("Reserves", "allowance_m", "usd1"), ("Coverage", "reserve_coverage", "pct0")],
    "margin": [("Deposit cost", "deposit_cost", "pct2"), ("NIM", "nim", "pct2"), ("Asset yield", "asset_yield", "pct2")],
    "funding": [("Non-interest", "noninterest_share", "pct1"), ("Brokered", "brokered_share", "pct1")],
    "income": [("Net income", "net_income_m", "usd1"), ("Provision", "provision_m", "usd1")],
    "capital": [("Leverage", "leverage_ratio", "pct2"), ("Total risk-based", "total_rbc_ratio", "pct2"), ("Equity", "equity_m", "usd1")],
}


def figure(key, meta, quarters):
    return (f'<figure><figcaption>{esc(meta["caption"])}</figcaption>'
            f'<div class="chart" id="c-{key}"></div>'
            f'<p class="readout" id="c-{key}-readout" aria-live="polite"></p>'
            f'{table(quarters, TABLES[key])}</figure>')


def resolution_block(d, fill_):
    F, fail = d["facts"], d["failure"]
    assets = F.get("fdic_assets_m") or F["assets_last_m"]
    cost, bought = F.get("est_cost_m"), F.get("assets_purchased_m")
    u = lambda v: fmt_value(v, "usd").replace(" million", "M").replace(" billion", "B")
    rows = []
    if bought:
        kept = max(assets - bought, 0)
        rows.append(f'<div class="split-row"><p class="split-title">Total assets, {u(assets)}</p>'
                    f'<div class="bar"><div class="seg keep" style="flex:{bought}"></div><div class="seg lose" style="flex:{kept}"></div></div>'
                    f'<div class="legend"><div>Bought by {esc(fail["acquirer"])}<strong>{u(bought)}</strong></div>'
                    f'<div class="right">Kept by the FDIC<strong>{u(kept)}</strong></div></div></div>')
        base, base_lbl = kept, "FDIC retained pool"
    else:
        base, base_lbl = assets, "Total assets"
    if cost:
        rest = max(base - cost, 0)
        rows.append(f'<div class="split-row"><p class="split-title">{base_lbl}, {u(base)}</p>'
                    f'<div class="bar"><div class="seg hatch" style="flex:{cost}"></div><div class="seg dim" style="flex:{rest}"></div></div>'
                    f'<div class="legend"><div>Est. cost to insurance fund<strong>{u(cost)}</strong></div>'
                    f'<div class="right">Remainder<strong>{u(rest)}</strong></div></div></div>')
    label = "; ".join(filter(None, [
        f"Of {u(assets)} in assets, {fail['acquirer']} bought {u(bought)} and the FDIC kept {u(assets - bought)}" if bought else None,
        f"the FDIC estimates a {u(cost)} cost to the Deposit Insurance Fund" if cost else None]))
    note = esc(f"{fail.get('cost_source') or 'FDIC'}; assets {fail.get('assets_as_of') or 'as reported'}.")
    return (f'<figure><figcaption>Resolution, $ millions</figcaption>'
            f'<div class="split" role="img" aria-label="{html.escape(label, quote=True)}.">{"".join(rows)}</div>'
            f'<p class="readout">Source: {note}</p></figure>')


def render(d, n):
    F = d["facts"]
    ext = n.get("external", {})
    f = lambda s: fill(s, F, ext)
    meta = chart_meta(d)
    sec = n["sections"]
    out = []
    out.append(f'<section class="hero" style="padding-top:0"><h1>{esc(f(n.get("title") or "How " + d["bank"]["name"] + " failed"))}</h1>'
               f'<p class="dek">{esc(f(n["dek"]))}</p>')
    if "texas" in sec:
        out.append(f'<p>{esc(f(sec["texas"]["p"]))}</p>')
    out.append(figure("texas", meta["texas"], d["quarters"]) + "</section>")
    for key in SECTION_ORDER:
        if key not in sec:
            continue
        s = sec[key]
        body = resolution_block(d, f) if key == "resolution" else figure(key, meta[key], d["quarters"])
        out.append(f'<section><h2>{esc(f(s["h2"]))}</h2><p>{esc(f(s["p"]))}</p>{body}</section>')
    if n.get("timeline"):
        items = []
        for e in sorted(n["timeline"], key=lambda e: e["date"]):
            ln = len(e["date"])   # YYYY-MM-DD, YYYY-MM, or YYYY when only the year is known
            day = (dt.date.fromisoformat(e["date"]).strftime("%B %-d, %Y") if ln == 10
                   else dt.date.fromisoformat(e["date"] + "-01").strftime("%B %Y") if ln == 7
                   else e["date"])
            src = f' <a href="{html.escape(e["url"], quote=True)}" target="_blank" rel="noopener">Source</a>' if e.get("url") else ""
            items.append(f'<li><time datetime="{e["date"]}">{day}</time>{esc(f(e["text"]))}{src}</li>')
        out.append(f'<section><h2>{esc(f(n.get("timeline_h2") or "How regulators responded"))}</h2>'
                   f'<ol class="timeline">{"".join(items)}</ol></section>')

    notes = [f(x) for x in n.get("notes", [])]
    first, latest = F.get("est_cost_initial_m"), F.get("est_cost_m")
    if first and latest and abs(first - latest) / max(first, latest) > 0.1:
        u = lambda v: fmt_value(v, "usd")
        notes.append(f"The FDIC's estimate of the cost to the Deposit Insurance Fund has changed: its announcement at "
                     f"closing put it at {u(first)}; its latest published estimate is {u(latest)}. Estimates change as "
                     f"the FDIC sells the failed bank's assets. This report uses the latest.")
    for c in d["checks"]:
        if c["status"] in ("warn", "fail"):
            notes.append(c["detail"])
    foot = ['<h2>Data notes</h2>',
            f'<p>Figures are from the bank\'s call reports as published by the FDIC, {F["first_quarter"]} to {F["last_quarter"]}, '
            f'and from the FDIC\'s failure announcement. Income is filed year to date; quarterly figures are the differences.</p>',
            '<p>Texas ratio = (nonaccrual loans + loans 90 or more days past due + other real estate owned) / '
            '(equity capital − intangible assets + allowance for credit losses). Net interest margin, asset yield and '
            'deposit cost are each quarter\'s income or expense, annualized, over the average of that quarter\'s and the '
            'prior quarter\'s balances, so they differ slightly from the year-to-date ratios the FDIC publishes.</p>']
    if notes:
        foot.append("<ul>" + "".join(f"<li>{esc(x)}</li>" for x in notes) + "</ul>")

    payload = {"quarters": [q["quarter"] for q in d["quarters"]],
               "series": {k: [p["value"] for p in v] for k, v in d["series"].items()},
               "charts": {k: {"aria": v["aria"], "readout": v["readout"]} for k, v in meta.items()},
               "annotations": [dict(a, text=f(a["text"])) for a in n.get("annotations", [])]}
    title = f(n.get("title") or "How " + d["bank"]["name"] + " failed")
    t = open(TEMPLATE, encoding="utf-8").read()
    return (t.replace("__TITLE__", esc(title))
             .replace("__DESC__", html.escape(f(n["headline"]), quote=True))
             .replace("__BODY__", "\n".join(out))
             .replace("__NOTES__", "\n".join(foot))
             .replace("__DATA__", json.dumps(payload).replace("</", "<\\/")))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True, help="folder holding data.json and narrative.json")
    ap.add_argument("--out")
    a = ap.parse_args()
    d = json.load(open(os.path.join(a.dir, "data.json")))
    n = json.load(open(os.path.join(a.dir, "narrative.json")))
    try:
        page = render(d, n)
    except (KeyError, ValueError) as e:
        sys.exit(f"narrative.json: {e}")
    out = a.out or os.path.join(a.dir, "report.html")
    open(out, "w", encoding="utf-8").write(page)
    print(out)


if __name__ == "__main__":
    main()
