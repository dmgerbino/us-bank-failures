#!/usr/bin/env python3
"""Build a failed bank's data.json from FDIC call report data.

    python3 scripts/fetch_bank.py --slug nano-banc [--quarters 20] [--out path/to/data.json]

Reads the bank's row in data/failures.json (cert, closing date, resolution
facts), pulls quarterly call report data from the FDIC BankFind API, and writes:

  bank        name, cert, RSSD, charter class, regulator, holding company
  failure     closing date, acquirer, regulator, assets, deposits, assets purchased,
              estimated cost to the Deposit Insurance Fund, sources
  quarters    the last N quarters filed before the closing date, each with the
              raw fields ($ thousands, year-to-date income as filed), the derived
              quarterly income figures, and the computed metrics
  series      one list per chart metric: [{quarter, value}], in $ millions or percent
  facts       named values the narrative may cite as {fact_key} placeholders
  checks      data-quality results: pass, warn or fail, with detail

All arithmetic happens here, so verify.py can recompute it from the raw fields.
"""
import argparse
import datetime as dt
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fdic  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def qlabel(repdte):
    d = dt.date(int(repdte[:4]), int(repdte[4:6]), int(repdte[6:]))
    return f"Q{(d.month - 1) // 3 + 1} {d.year}"


def n(v):
    return 0.0 if v is None else float(v)


def pct(a, b):
    return None if not b else round(100.0 * a / b, 2)


def compute(rows):
    """rows: call report records, oldest first, including one extra quarter at the
    start for averages. Returns per-quarter dicts for rows[1:]."""
    out = []
    for i in range(1, len(rows)):
        r, p = rows[i], rows[i - 1]
        same_year = r["REPDTE"][:4] == p["REPDTE"][:4]
        q = {}
        for f in fdic.YTD_FIELDS:   # year-to-date as filed -> this quarter alone
            q[f] = n(r.get(f)) - (n(p.get(f)) if same_year else 0.0)
        avg = lambda f: (n(r.get(f)) + n(p.get(f))) / 2
        tce_plus_acl = n(r.get("EQ")) - n(r.get("INTAN")) + n(r.get("LNATRES"))
        bad = n(r.get("NALNLS")) + n(r.get("P9ASSET")) + n(r.get("ORE"))
        cblr = int(n(r.get("CBLRIND"))) == 1
        m = {
            "texas_ratio": pct(bad, tce_plus_acl),
            "nonaccrual_m": round(n(r.get("NALNLS")) / 1000, 3),
            "allowance_m": round(n(r.get("LNATRES")) / 1000, 3),
            "reserve_coverage": pct(n(r.get("LNATRES")), n(r.get("NALNLS"))),
            "npl_ratio": pct(n(r.get("NCLNLS")), n(r.get("LNLSGR"))),
            "nim": pct(q["NIM"] * 4, avg("ERNAST")),
            "deposit_cost": pct(q["EDEP"] * 4, avg("DEPIDOM")),
            "asset_yield": pct(q["INTINC"] * 4, avg("ERNAST")),
            "brokered_share": pct(n(r.get("BRO")), n(r.get("DEP"))),
            "noninterest_share": pct(n(r.get("DEPNIDOM")), n(r.get("DEP"))),
            "uninsured_share": pct(n(r.get("DEPUNINS")), n(r.get("DEP"))),
            "net_income_m": round(q["NETINC"] / 1000, 3),
            "provision_m": round(q["ELNATR"] / 1000, 3),
            "net_chargeoffs_m": round(q["NTLNLS"] / 1000, 3),
            "leverage_ratio": round(n(r.get("RBC1AAJ")), 2) if r.get("RBC1AAJ") is not None else None,
            "total_rbc_ratio": None if cblr or r.get("RBCRWAJ") is None else round(n(r.get("RBCRWAJ")), 2),
            "equity_m": round(n(r.get("EQ")) / 1000, 3),
            "retained_m": round(n(r.get("EQUPTOT")) / 1000, 3),
            "assets_m": round(n(r.get("ASSET")) / 1000, 3),
            "loans_m": round(n(r.get("LNLSGR")) / 1000, 3),
            "deposits_m": round(n(r.get("DEP")) / 1000, 3),
            "brokered_m": round(n(r.get("BRO")) / 1000, 3),
            "cre_share": pct(n(r.get("LNRE")) - n(r.get("LNRERES")), n(r.get("LNLSGR"))),
        }
        out.append({"quarter": qlabel(r["REPDTE"]), "repdte": r["REPDTE"], "raw": r,
                    "quarterly": {k: round(v, 1) for k, v in q.items()}, "metrics": m,
                    "cblr": cblr, "prev_repdte": p["REPDTE"]})
    return out


def run_checks(qs, failure):
    checks = []
    add = lambda cid, status, detail: checks.append({"id": cid, "status": status, "detail": detail})

    if len(qs) < 20:
        add("quarters", "warn", f"Only {len(qs)} quarters filed before closing; charts cover what exists.")
    else:
        add("quarters", "pass", f"{len(qs)} quarters, {qs[0]['quarter']} to {qs[-1]['quarter']}.")
    last = dt.date(int(qs[-1]["repdte"][:4]), int(qs[-1]["repdte"][4:6]), int(qs[-1]["repdte"][6:]))
    closed = dt.date.fromisoformat(failure["closed"])
    gap = (closed - last).days
    add("last_report", "pass" if gap <= 200 else "warn",
        f"Last call report {qs[-1]['quarter']} ({last.isoformat()}), {gap} days before closing.")

    # Net income should explain the change in retained earnings, less dividends.
    # Retained earnings should move with net income. Growing by less than income
    # looks like dividends to a parent (recorded as info); growing by more, or
    # falling by more than the loss, is unexplained (a warning in the data notes).
    gaps, divs = [], []
    m = lambda v: ("−" if v < 0 else "") + f"${abs(v)/1000:.1f} million"
    for p, q in zip(qs, qs[1:]):
        d_ret = n(q["raw"].get("EQUPTOT")) - n(p["raw"].get("EQUPTOT"))
        diff = d_ret - q["quarterly"]["NETINC"]
        if abs(diff) <= 1000:
            continue
        if diff < 0 and q["quarterly"]["NETINC"] > 0:
            divs.append(q["quarter"])
        else:
            gaps.append(f"In {q['quarter']}, retained earnings changed by {m(d_ret)} while net income was "
                        f"{m(q['quarterly']['NETINC'])}; the call report doesn't explain the {m(abs(diff))} difference")
    if len(gaps) > 3:
        gaps = gaps[:3] + [f"{len(gaps) - 3} more quarter(s) show similar gaps"]
    add("retained_vs_income", "warn" if gaps else "pass",
        ". ".join(gaps) + "." if gaps else "Net income explains the change in retained earnings, allowing for dividends.")
    if divs:
        add("dividends", "info", f"Retained earnings grew by less than net income in {len(divs)} quarter(s), "
                                 f"consistent with dividends paid ({divs[0]} to {divs[-1]}).")

    bad = [q["quarter"] for q in qs
           if abs(n(q["raw"].get("DEPNIDOM")) + n(q["raw"].get("DEPIDOM")) - n(q["raw"].get("DEPDOM"))) > 5]
    add("deposit_components", "fail" if bad else "pass",
        ("Interest-bearing plus non-interest-bearing deposits don't sum to domestic deposits in " + ", ".join(bad))
        if bad else "Deposit components sum to domestic deposits every quarter.")

    cb = [q["quarter"] for q in qs if q["cblr"]]
    add("cblr", "warn" if cb else "pass",
        (f"The bank used the community bank leverage ratio framework in {len(cb)} of {len(qs)} quarters "
         f"({cb[0]} to {cb[-1]}). In those quarters it reports no risk-based ratios, and well capitalized "
         f"means a leverage ratio above 9%, so the capital chart shows that line too.")
        if cb else "Risk-based capital ratios reported every quarter.")

    est = failure.get("assets_m")
    if est:
        last_assets = qs[-1]["metrics"]["assets_m"]
        diff = abs(last_assets - est) / est
        add("assets_match", "pass" if diff < 0.03 or failure.get("assets_as_of", "").startswith("last") else "warn",
            f"Last call report assets ${last_assets:,.1f}M vs FDIC release ${est:,.1f}M ({failure.get('assets_as_of')}).")
    for g in failure.get("gaps", []):
        add(f"missing_{g}", "warn", f"{g} not found in FDIC release or data.")
    return checks


def facts_from(qs, failure):
    first, last = qs[0]["metrics"], qs[-1]["metrics"]
    s = lambda k: [q["metrics"][k] for q in qs]
    peak = lambda k: max(range(len(qs)), key=lambda i: qs[i]["metrics"][k] if qs[i]["metrics"][k] is not None else -1e18)
    trough = lambda k: min(range(len(qs)), key=lambda i: qs[i]["metrics"][k] if qs[i]["metrics"][k] is not None else 1e18)
    worst = trough("net_income_m")
    tr_cross = next((qs[i]["quarter"] for i, v in enumerate(s("texas_ratio")) if v is not None and v >= 100), None)
    f = {
        "first_quarter": qs[0]["quarter"], "last_quarter": qs[-1]["quarter"], "n_quarters": len(qs),
        "texas_first": first["texas_ratio"], "texas_last": last["texas_ratio"],
        "texas_cross_100": tr_cross,
        "nonaccrual_first_m": first["nonaccrual_m"], "nonaccrual_last_m": last["nonaccrual_m"],
        "allowance_first_m": first["allowance_m"], "allowance_last_m": last["allowance_m"],
        "coverage_first": first["reserve_coverage"], "coverage_last": last["reserve_coverage"],
        "npl_ratio_last": last["npl_ratio"],
        "nim_first": first["nim"], "nim_last": last["nim"],
        "deposit_cost_first": first["deposit_cost"], "deposit_cost_last": last["deposit_cost"],
        "asset_yield_last": last["asset_yield"],
        "brokered_first": first["brokered_share"], "brokered_last": last["brokered_share"],
        "brokered_peak": max(x for x in s("brokered_share") if x is not None),
        "brokered_peak_quarter": qs[peak("brokered_share")]["quarter"],
        "noninterest_first": first["noninterest_share"], "noninterest_last": last["noninterest_share"],
        "worst_quarter": qs[worst]["quarter"], "worst_net_income_m": qs[worst]["metrics"]["net_income_m"],
        "cum_net_income_m": round(sum(s("net_income_m")), 3),
        "leverage_first": first["leverage_ratio"], "leverage_last": last["leverage_ratio"],
        "leverage_peak": max(x for x in s("leverage_ratio") if x is not None),
        "leverage_peak_quarter": qs[peak("leverage_ratio")]["quarter"],
        "trbc_last": last["total_rbc_ratio"],
        "equity_first_m": first["equity_m"], "equity_last_m": last["equity_m"],
        "equity_prev_m": qs[-2]["metrics"]["equity_m"] if len(qs) > 1 else None,
        "assets_first_m": first["assets_m"], "assets_last_m": last["assets_m"],
        "assets_peak_m": max(s("assets_m")), "assets_peak_quarter": qs[peak("assets_m")]["quarter"],
        "loans_last_m": last["loans_m"], "deposits_last_m": last["deposits_m"],
        "cre_share_last": last["cre_share"],
        "uninsured_last": last["uninsured_share"],
        # resolution (FDIC)
        "closed": failure["closed"], "acquirer": failure["acquirer"], "regulator": failure.get("regulator"),
        "fdic_assets_m": failure.get("assets_m"), "fdic_deposits_m": failure.get("deposits_m"),
        "assets_purchased_m": failure.get("assets_purchased_m"), "est_cost_m": failure.get("est_cost_m"),
        "est_cost_initial_m": failure.get("est_cost_initial_m"),
        "cost_pct_assets": round(100 * failure["est_cost_m"] / failure["assets_m"], 1)
        if failure.get("est_cost_m") and failure.get("assets_m") else None,
    }
    f["texas_peak"] = max(x for x in s("texas_ratio") if x is not None)
    f["texas_peak_quarter"] = qs[peak("texas_ratio")]["quarter"]
    f["nonaccrual_peak_m"] = max(s("nonaccrual_m"))
    f["nonaccrual_peak_quarter"] = qs[peak("nonaccrual_m")]["quarter"]
    f["cblr_quarters"] = sum(1 for q in qs if q["cblr"])
    lev = s("leverage_ratio")
    below = next((i for i, v in enumerate(lev) if v is not None and v < 5), None)
    f["leverage_below_quarter"] = qs[below]["quarter"] if below is not None else None
    f["leverage_min"] = min(v for v in lev if v is not None)
    f["leverage_min_quarter"] = qs[trough("leverage_ratio")]["quarter"]
    # Loan mix at the last report (share of gross loans).
    r = qs[-1]["raw"]
    for key, field in (("multifamily", "LNREMULT"), ("nonres_cre", "LNRENRES"), ("construction", "LNRECONS"),
                       ("residential", "LNRERES"), ("ci", "LNCI"), ("consumer", "LNCON")):
        f[f"{key}_share_last"] = pct(n(r.get(field)), n(r.get("LNLSGR")))
    # The quarter before the last, for one-quarter collapses.
    if len(qs) > 1:
        pm = qs[-2]["metrics"]
        f.update({"prev_quarter": qs[-2]["quarter"], "texas_prev": pm["texas_ratio"],
                  "nonaccrual_prev_m": pm["nonaccrual_m"], "allowance_prev_m": pm["allowance_m"],
                  "leverage_prev": pm["leverage_ratio"], "trbc_prev": pm["total_rbc_ratio"],
                  "npl_ratio_prev": pm["npl_ratio"]})
    f["net_chargeoffs_last_m"] = qs[-1]["metrics"]["net_chargeoffs_m"]
    f["provision_last_m"] = qs[-1]["metrics"]["provision_m"]
    f["net_income_last_m"] = qs[-1]["metrics"]["net_income_m"]
    trbc = [v for v in s("total_rbc_ratio") if v is not None]
    if trbc:
        f["trbc_first"] = qs[0]["metrics"]["total_rbc_ratio"]
        f["trbc_peak"] = max(trbc)
    # Negative net interest margin: how many quarters, and since when (if it lasted to the end).
    nims = s("nim")
    f["nim_negative_quarters"] = sum(1 for v in nims if v is not None and v < 0)
    k = len(nims)
    while k > 0 and nims[k - 1] is not None and nims[k - 1] < 0:
        k -= 1
    f["nim_negative_since"] = qs[k]["quarter"] if k < len(nims) else None
    # Calendar-year totals for full years in the window ($ millions), e.g. net_income_2025_m.
    years = {}
    for q in qs:
        years.setdefault(q["quarter"][-4:], []).append(q)
    for y, qq in years.items():
        if len(qq) != 4:
            continue
        for key, field in (("net_income", "NETINC"), ("provision", "ELNATR"), ("nonint_exp", "NONIX"),
                           ("tax", "ITAX"), ("net_chargeoffs", "NTLNLS"), ("nonint_inc", "NONII"),
                           ("net_int_inc", "NIM")):
            f[f"{key}_{y}_m"] = round(sum(x["quarterly"][field] for x in qq) / 1000, 3)
    # The worst quarter, line by line ($ millions).
    wq = qs[worst]["quarterly"]
    for key, field in (("provision", "ELNATR"), ("nonint_exp", "NONIX"), ("tax", "ITAX"), ("pretax", "PTAXNETINC")):
        f[f"worst_{key}_m"] = round(wq[field] / 1000, 3)
    if f["equity_prev_m"] is not None:
        f["equity_drop_last_m"] = round(f["equity_prev_m"] - f["equity_last_m"], 3)
    if f["nonaccrual_first_m"]:
        f["nonaccrual_multiple"] = round(f["nonaccrual_last_m"] / f["nonaccrual_first_m"], 1)
    if f["deposit_cost_first"]:
        f["deposit_cost_multiple"] = round(f["deposit_cost_last"] / f["deposit_cost_first"], 1)
    return f


SERIES = ["cblr", "texas_ratio", "nonaccrual_m", "allowance_m", "reserve_coverage", "nim", "deposit_cost", "asset_yield",
          "brokered_share", "noninterest_share", "net_income_m", "provision_m", "leverage_ratio",
          "total_rbc_ratio", "equity_m", "assets_m", "loans_m", "deposits_m"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--slug", required=True)
    ap.add_argument("--quarters", type=int, default=20)
    ap.add_argument("--out")
    a = ap.parse_args()

    fails = json.load(open(os.path.join(ROOT, "data", "failures.json")))
    failure = next((f for f in fails if f.get("slug") == a.slug), None)
    if not failure or not failure.get("cert"):
        sys.exit(f"{a.slug} is not in data/failures.json with a cert; run scripts/fetch_failures.py first.")
    cert = failure["cert"]
    inst = fdic.institution(cert) or {}
    rows = [r for r in fdic.financials(cert, limit=a.quarters + 8)
            if r["REPDTE"] < failure["closed"].replace("-", "")]
    rows.sort(key=lambda r: r["REPDTE"])
    rows = rows[-(a.quarters + 1):]
    if len(rows) < 3:
        sys.exit(f"Only {len(rows)} call reports found for cert {cert}.")
    qs = compute(rows)
    out = {
        "generated": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat(),
        "status": "verified-source",
        "basis": "FDIC BankFind call report data (FFIEC 031/041/051 as filed), $ thousands raw; "
                 "income items filed year to date and converted to quarterly; averages use adjacent quarter ends.",
        "bank": {"name": failure["bank"], "cert": cert, "rssd": inst.get("FED_RSSD"),
                 "city": failure["city"], "state": failure["state"], "charter_class": inst.get("BKCLASS"),
                 "federal_regulator": inst.get("REGAGNT"), "holding_company": inst.get("NAMEHCR"),
                 "established": inst.get("ESTYMD"), "specialty": inst.get("SPECGRPN")},
        "failure": {k: failure.get(k) for k in ("closed", "acquirer", "regulator", "fund", "assets_m", "deposits_m",
                                                  "assets_as_of", "assets_purchased_m", "est_cost_m", "est_cost_initial_m", "cost_source",
                                                  "resolution", "failure_page", "press_release")},
        "prior_raw": rows[0],   # the quarter before the first charted one, for averages and YTD
        "quarters": qs,
        "series": {k: [{"quarter": q["quarter"], "value": q["cblr"] if k == "cblr" else q["metrics"][k]} for q in qs]
                   for k in SERIES},
        "facts": facts_from(qs, failure),
        "checks": run_checks(qs, failure),
        "sources": [
            {"label": f"{failure['bank']} failed bank information (FDIC)", "url": failure.get("failure_page")},
            {"label": f"{failure['bank']} failure press release (FDIC)", "url": failure.get("press_release")},
            {"label": f"{failure['bank']} call report data, {qs[0]['quarter']} to {qs[-1]['quarter']} (FDIC BankFind)",
             "url": f"https://api.fdic.gov/banks/financials?filters=CERT:{cert}&sort_by=REPDTE&sort_order=DESC"},
            {"label": f"{failure['bank']} institution profile (FDIC BankFind)",
             "url": f"https://banks.data.fdic.gov/bankfind-suite/bankfind/details/{cert}"},
        ],
    }
    out["sources"] = [s for s in out["sources"] if s["url"]]
    path = a.out or os.path.join(ROOT, failure["closed"][:4], a.slug, "data.json")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as fh:
        json.dump(out, fh, indent=1, ensure_ascii=False)
        fh.write("\n")
    for c in out["checks"]:
        print(f"{c['status'].upper():4} {c['id']}: {c['detail']}")
    print(path)


if __name__ == "__main__":
    main()
