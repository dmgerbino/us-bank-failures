#!/usr/bin/env python3
"""Shared FDIC data access for the bank-failures pipeline. Standard library only.

Sources, in the order they are trusted:
  1. FDIC failed bank list CSV (www.fdic.gov/bank-failures/download-data.csv):
     the authoritative list of failures. The BankFind failures API can lag by
     weeks, so it is never used to decide whether a bank failed.
  2. The bank's FDIC failure page and its "Official Press Release": closing
     regulator, assets and deposits as of the last report, assets purchased,
     and the FDIC's preliminary estimate of the cost to the Deposit Insurance Fund.
  3. FDIC BankFind API (api.fdic.gov/banks): institution details, quarterly
     call report data (financials), and updated cost estimates once the
     failures index catches up.
"""
import csv
import datetime as dt
import html
import io
import json
import re
import time
import urllib.parse
import urllib.request

API = "https://api.fdic.gov/banks"
FDIC = "https://www.fdic.gov"
LIST_CSV = f"{FDIC}/bank-failures/download-data.csv"
LIST_PAGE = f"{FDIC}/bank-failures/failed-bank-list"
UA = {"User-Agent": "us-bank-failures/1.0 (+https://dmgerbino.github.io/us-bank-failures/)"}


def get(url, tries=3):
    last = None
    for k in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=90) as r:
                return r.read()
        except Exception as e:  # network hiccup: back off and retry
            last = e
            time.sleep(2 * (k + 1))
    raise RuntimeError(f"Could not fetch {url}: {last}")


def api(endpoint, **params):
    params.setdefault("format", "json")
    url = f"{API}/{endpoint}?" + urllib.parse.urlencode(params, safe=":[]\",* ")
    return json.loads(get(url))


def page_text(raw):
    """Visible text of an fdic.gov page's <main>."""
    s = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else raw
    m = re.search(r"<main.*?</main>", s, re.S)
    return html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", m.group(0) if m else s))).strip()


# ------------------------------------------------------------ failure list
def failed_banks(since="2025-01-01"):
    """Every failure on the FDIC list closed on or after `since`, newest first."""
    raw = get(LIST_CSV)
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:  # the FDIC file is sometimes cp1252 (non-breaking spaces)
        text = raw.decode("cp1252", "replace")
    rows = []
    for r in csv.DictReader(io.StringIO(text)):
        r = {k.replace("\xa0", "").strip(): (v or "").replace("\xa0", " ").strip() for k, v in r.items()}
        closed = dt.datetime.strptime(r["Closing Date"], "%d-%b-%y").date()
        if closed.isoformat() < since:
            continue
        rows.append({"bank": r["Bank Name"], "city": r["City"], "state": r["State"],
                     "cert": int(r["Cert"]), "acquirer": r["Acquiring Institution"],
                     "closed": closed.isoformat(), "fund": r["Fund"]})
    rows.sort(key=lambda r: r["closed"], reverse=True)
    return rows


def failure_page_urls():
    """Map bank name -> its fdic.gov failure page, from the list page's links."""
    out = {}
    for p in range(0, 3):
        s = get(f"{LIST_PAGE}?page={p}").decode("utf-8", "replace")
        for href, name in re.findall(r'<a href="(/bank-failures/failed-bank-list/[^"]+)"[^>]*>([^<]+)</a>', s):
            out.setdefault(html.unescape(name).strip(), FDIC + href)
    return out


def failure_details(page_url):
    """Closing regulator, press release URL and its figures, from the failure page."""
    raw = get(page_url).decode("utf-8", "replace")
    t = page_text(raw)
    out = {"failure_page": page_url}
    m = re.search(r"was closed by (?:the )?(.+?)\. The Federal Deposit", t)
    out["regulator"] = re.sub(r"\s*\([A-Z]+\)$", "", m.group(1).strip()) if m else None
    a = re.search(r'<a href="([^"]+)"[^>]*>[^<]*Official Press Release', raw)
    if not a:
        return out
    pr = a.group(1) if a.group(1).startswith("http") else FDIC + a.group(1)
    out["press_release"] = pr
    t = page_text(get(pr))
    out.update(parse_press_release(t))
    return out


def _money(num, unit):
    v = float(num.replace(",", ""))
    return v * 1000 if unit.lower().startswith("b") else v


def parse_press_release(t):
    """Pull the standard figures from an FDIC failure press release ($ millions)."""
    out = {}
    m = re.search(r"As of ([A-Z][a-z]+\.? \d{1,2}, \d{4})", t)
    if m:
        out["as_of"] = m.group(1)
    for key, word in (("assets_m", "assets"), ("deposits_m", "deposits")):
        m = (re.search(rf"total {word} (?:of )?(?:approximately |about )?\$([\d.,]+) (million|billion)", t)
             or re.search(rf"\$([\d.,]+) (million|billion) (?:in )?total {word}", t))
        if m:
            out[key] = _money(m.group(1), m.group(2))
    m = re.search(r"purchase (?:approximately |about )?\$([\d.,]+) (million|billion) of the failed bank", t)
    if m:
        out["assets_purchased_m"] = _money(m.group(1), m.group(2))
    m = re.search(r"cost (?:to )?(?:the |its )?Deposit Insurance Fund(?: \(DIF\))?(?: related to the failure of [^.]*?)? "
                  r"(?:will be |is |of )?(?:approximately |about )?\$([\d.,]+) (million|billion)", t)
    if not m:
        m = re.search(r"cost[^.]{0,120}?\$([\d.,]+) (million|billion)", t)
    if m:
        out["est_cost_m"] = _money(m.group(1), m.group(2))
    m = re.search(r"for a ([\d.]+) percent premium", t)
    if m:
        out["deposit_premium_pct"] = float(m.group(1))
    return out


def api_failure(cert):
    """The BankFind failures record, if the index has caught up (cost is $ thousands)."""
    d = api("failures", filters=f"CERT:{cert}", fields="NAME,CERT,FAILDATE,COST,QBFASSET,QBFDEP,RESTYPE,RESTYPE1,SAVR,FIN")
    return d["data"][0]["data"] if d.get("data") else None


# --------------------------------------------------------- institution data
INST_FIELDS = "NAME,CITY,STALP,FED_RSSD,BKCLASS,REGAGNT,CHRTAGNT,ESTYMD,NAMEHCR,RSSDHCR,SPECGRPN,ASSET,ENDEFYMD"

# Call report fields used by every chart, check and table. $ thousands unless noted.
FIN_FIELDS = [
    "REPDTE", "ASSET", "DEP", "DEPDOM", "DEPNIDOM", "DEPIDOM", "BRO", "COREDEP", "DEPUNINS",
    "NTRTMLG", "NTRSMMDA", "LNLSGR", "LNLSNET", "LNATRES", "NALNLS", "NCLNLS", "P3ASSET", "P9ASSET",
    "ORE", "NTLNLS", "LNRE", "LNRECONS", "LNRENRES", "LNREMULT", "LNRERES", "LNCI", "LNCON",
    "EQ", "EQTOT", "INTAN", "EQSUR", "EQUPTOT", "EQCCOMPI", "CHBAL", "SC", "FREPO", "ERNAST",
    # income statement, year to date
    "INTINC", "EINTEXP", "EDEP", "NIM", "ELNATR", "NONII", "NONIX", "ESAL", "PTAXNETINC", "ITAX", "NETINC",
    # ratios as reported (percent)
    "NIMY", "ROA", "ROE", "RBC1AAJ", "RBCRWAJ", "IDT1CER", "CBLRIND", "RBCT1J", "RWAJT", "NCLNLSR",
]
YTD_FIELDS = ["INTINC", "EINTEXP", "EDEP", "NIM", "ELNATR", "NONII", "NONIX", "ESAL", "PTAXNETINC", "ITAX", "NETINC", "NTLNLS"]


def institution(cert):
    d = api("institutions", filters=f"CERT:{cert}", fields=INST_FIELDS)
    return d["data"][0]["data"] if d.get("data") else None


def financials(cert, limit=30):
    d = api("financials", filters=f"CERT:{cert}", fields=",".join(FIN_FIELDS),
            sort_by="REPDTE", sort_order="DESC", limit=limit)
    return [r["data"] for r in d.get("data", [])]
