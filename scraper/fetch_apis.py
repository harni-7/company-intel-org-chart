"""Collect company data from public APIs (no scraping needed):

- Wikipedia MediaWiki API: infobox wikitext + plain-text article (unstructured text for AI extraction)
- Wikidata API: structured claims (HQ, ISIN, website) with labels resolved
- SEC EDGAR APIs: company profile, filing history, XBRL financial facts (revenue, net income ...)
- OpenStreetMap Nominatim: latitude/longitude for every office scraped from the contact page
Outputs: data/raw/wikipedia.json, wikidata.json, sec_profile.json, sec_financials.json, geocodes.json
"""
from __future__ import annotations

import json
import re
from collections import Counter

from common import RAW, fetch, now_iso, save_raw, write_json

WIKI_TITLE = "Freshworks"
WIKIDATA_ID = "Q117782453"   # linked from the Wikipedia article (wikibase_item)
SEC_CIK = "0001544522"       # Freshworks Inc., Nasdaq: FRSH


# ---------------------------------------------------------------- Wikipedia
def parse_infobox(wikitext: str) -> dict:
    """Turn '| key = value' infobox lines into a dict of cleaned plain text values."""
    start = wikitext.find("{{Infobox company")
    if start < 0:
        return {}
    depth, i = 0, start
    while i < len(wikitext):
        if wikitext.startswith("{{", i):
            depth += 1; i += 2; continue
        if wikitext.startswith("}}", i):
            depth -= 1; i += 2
            if depth == 0:
                break
            continue
        i += 1
    box = wikitext[start:i]
    fields, key = {}, None
    for line in box.split("\n"):
        m = re.match(r"\s*\|\s*([a-z_]+)\s*=\s*(.*)", line)
        if m:
            key = m.group(1)
            fields[key] = m.group(2)
        elif key:
            fields[key] += "\n" + line
    return {k: wiki_to_text(v) for k, v in fields.items() if v.strip()}


def wiki_to_text(v: str) -> str:
    v = re.sub(r"<ref[^>]*/>|<ref.*?</ref>", "", v, flags=re.S)
    v = re.sub(r"\{\{(?:increase|decrease)\}\}", "", v)
    v = re.sub(r"\{\{US\$\|([^|}]+)[^}]*\}\}", r"US$ \1", v)
    v = re.sub(r"\{\{Nasdaq\|([^}]+)\}\}", r"Nasdaq: \1", v)
    v = re.sub(r"\{\{Start date and age\|(\d{4})[^}]*\}\}", r"\1", v)
    v = re.sub(r"\{\{URL\|([^}|]+)[^}]*\}\}", r"\1", v)
    v = re.sub(r"\{\{(?:plainlist|unbulleted list)\s*\|", "", v)
    v = re.sub(r"\[\[(?:[^|\]]*\|)?([^\]]+)\]\]", r"\1", v)   # [[target|label]] -> label
    v = v.replace("}}", "").replace("{{", "")
    items = [s.strip(" *|") for s in re.split(r"\n|\|(?![^()]*\))", v)]
    return "; ".join(s for s in items if s)


def fetch_wikipedia() -> dict:
    api = "https://en.wikipedia.org/w/api.php"
    wikitext = fetch(api, params={"action": "parse", "page": WIKI_TITLE, "prop": "wikitext",
                                  "section": 0, "format": "json"}).json()["parse"]["wikitext"]["*"]
    extract_pages = fetch(api, params={"action": "query", "prop": "extracts", "explaintext": 1,
                                       "titles": WIKI_TITLE, "format": "json"}).json()["query"]["pages"]
    text = next(iter(extract_pages.values()))["extract"]
    out = {"source_url": f"https://en.wikipedia.org/wiki/{WIKI_TITLE}", "fetched_at": now_iso(),
           "infobox": parse_infobox(wikitext), "article_text": text}
    save_raw("wikipedia_infobox.wikitext", wikitext)
    write_json(RAW / "wikipedia.json", out)
    print(f"[wikipedia] infobox fields: {len(out['infobox'])}, article chars: {len(text)}")
    return out


# ---------------------------------------------------------------- Wikidata
PROPS = {"P31": "instance_of", "P159": "headquarters", "P856": "official_website", "P946": "isin",
         "P112": "founded_by", "P169": "ceo", "P355": "subsidiary", "P452": "industry", "P571": "inception"}


def fetch_wikidata() -> dict:
    api = "https://www.wikidata.org/w/api.php"
    ent = fetch(api, params={"action": "wbgetentities", "ids": WIKIDATA_ID, "props": "claims|labels|descriptions",
                             "languages": "en", "format": "json"}).json()["entities"][WIKIDATA_ID]
    claims, ids = {}, set()
    for pid, name in PROPS.items():
        for c in ent.get("claims", {}).get(pid, []):
            dv = c["mainsnak"].get("datavalue", {}).get("value")
            if isinstance(dv, dict) and "id" in dv:
                ids.add(dv["id"]); claims.setdefault(name, []).append({"qid": dv["id"]})
            elif isinstance(dv, dict) and "time" in dv:
                claims.setdefault(name, []).append({"value": dv["time"]})
            elif dv is not None:
                claims.setdefault(name, []).append({"value": dv})
    if ids:  # resolve Q-ids to English labels in one call
        labels = fetch(api, params={"action": "wbgetentities", "ids": "|".join(sorted(ids)), "props": "labels",
                                    "languages": "en", "format": "json"}).json()["entities"]
        for vals in claims.values():
            for v in vals:
                if "qid" in v:
                    v["value"] = labels.get(v["qid"], {}).get("labels", {}).get("en", {}).get("value", v["qid"])
    out = {"source_url": f"https://www.wikidata.org/wiki/{WIKIDATA_ID}", "fetched_at": now_iso(),
           "label": ent.get("labels", {}).get("en", {}).get("value"),
           "description": ent.get("descriptions", {}).get("en", {}).get("value"),
           "claims": claims, "properties_missing": [n for n in PROPS.values() if n not in claims]}
    write_json(RAW / "wikidata.json", out)
    print(f"[wikidata] properties found: {list(claims)}; missing: {out['properties_missing']}")
    return out


# ---------------------------------------------------------------- SEC EDGAR
def fetch_sec() -> tuple[dict, dict]:
    sub = fetch(f"https://data.sec.gov/submissions/CIK{SEC_CIK}.json", min_interval=0.2).json()
    save_raw("sec_submissions.json", sub)
    recent = sub["filings"]["recent"]
    forms = Counter(recent["form"])
    filings_by_year = Counter(d[:4] for d in recent["filingDate"])
    profile = {
        "source_url": f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={SEC_CIK}",
        "fetched_at": now_iso(), "legal_name": sub.get("name"), "cik": sub.get("cik"),
        "tickers": sub.get("tickers"), "exchanges": sub.get("exchanges"), "sic": sub.get("sic"),
        "sic_description": sub.get("sicDescription"), "state_of_incorporation": sub.get("stateOfIncorporation"),
        "fiscal_year_end": sub.get("fiscalYearEnd"), "filer_category": sub.get("category"),
        "former_names": sub.get("formerNames"), "addresses": sub.get("addresses"),
        "filing_counts_by_form": dict(forms.most_common()), "filing_counts_by_year": dict(sorted(filings_by_year.items())),
        "latest_10k": next(({"date": d, "accession": a, "doc": p} for f, d, a, p in
                            zip(recent["form"], recent["filingDate"], recent["accessionNumber"], recent["primaryDocument"])
                            if f == "10-K"), None),
    }
    write_json(RAW / "sec_profile.json", profile)

    facts = fetch(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{SEC_CIK}.json", min_interval=0.2).json()
    gaap = facts["facts"]["us-gaap"]
    metrics = {"revenue": ["RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues"],
               "gross_profit": ["GrossProfit"], "operating_income": ["OperatingIncomeLoss"],
               "net_income": ["NetIncomeLoss"], "rd_expense": ["ResearchAndDevelopmentExpense"],
               "sales_marketing_expense": ["SellingAndMarketingExpense"]}
    annual: dict[int, dict] = {}
    for metric, tags in metrics.items():
        for tag in tags:
            units = gaap.get(tag, {}).get("units", {}).get("USD", [])
            # full-year values reported in 10-K filings (duration ~ 1 year)
            for u in units:
                if u.get("form") == "10-K" and u.get("fp") == "FY" and u.get("start") and u.get("end"):
                    days = (int(u["end"][:4]) - int(u["start"][:4])) * 365 + (int(u["end"][5:7]) - int(u["start"][5:7])) * 30
                    if 330 <= days <= 400:
                        year = int(u["end"][:4])
                        row = annual.setdefault(year, {"fiscal_year": year})
                        # later filings restate earlier years; keep the most recently filed value
                        if metric not in row or u["filed"] >= row[f"_{metric}_filed"]:
                            row[metric] = u["val"]; row[f"_{metric}_filed"] = u["filed"]
            if any(metric in r for r in annual.values()):
                break
    rows = [{k: v for k, v in r.items() if not k.startswith("_")} for _, r in sorted(annual.items())]
    fin = {"source_url": f"https://data.sec.gov/api/xbrl/companyfacts/CIK{SEC_CIK}.json",
           "fetched_at": now_iso(), "currency": "USD", "annual": rows}
    write_json(RAW / "sec_financials.json", fin)
    print(f"[sec] {sub.get('name')} {sub.get('tickers')} | {sum(forms.values())} recent filings | "
          f"financial years: {[r['fiscal_year'] for r in rows]}")
    return profile, fin


# ---------------------------------------------------------------- Geocoding
def geocode_offices() -> dict:
    """Nominatim usage policy: max 1 request/second, identify the client. Results cached."""
    site = json.loads((RAW / "company_site.json").read_text())
    cache_path = RAW / "geocodes.json"
    cache = json.loads(cache_path.read_text()) if cache_path.exists() else {}
    for o in site["offices"]:
        city = re.sub(r"^HQ:\s*", "", o["heading"])
        if city in cache:
            continue
        query = city.replace(", CA", ", California").replace(", CO", ", Colorado") \
                    .replace(", WA", ", Washington").replace(", MA", ", Massachusetts")
        res = fetch("https://nominatim.openstreetmap.org/search",
                    params={"q": query, "format": "json", "limit": 1, "addressdetails": 1, "accept-language": "en"}, min_interval=1.1).json()
        if res:
            r = res[0]
            cache[city] = {"lat": float(r["lat"]), "lon": float(r["lon"]), "display_name": r["display_name"],
                           "country": r.get("address", {}).get("country"),
                           "country_code": r.get("address", {}).get("country_code", "").upper(),
                           "source": "OpenStreetMap Nominatim"}
        else:
            cache[city] = None
    write_json(cache_path, cache)
    print(f"[geocode] {sum(1 for v in cache.values() if v)}/{len(cache)} offices geocoded")
    return cache


def run() -> None:
    fetch_wikipedia()
    fetch_wikidata()
    fetch_sec()
    geocode_offices()


if __name__ == "__main__":
    run()
