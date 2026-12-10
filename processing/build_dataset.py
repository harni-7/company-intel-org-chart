"""Step 4 of processing: merge every source into one categorised dataset and export it.

Outputs (data/processed/):
  freshworks_intel.db      SQLite database (tables below; schema in docs/DATA_DICTIONARY.md)
  csv/*.csv                one CSV per table (also the Power BI import set)
  freshworks_intel.xlsx    every table as an Excel sheet
  freshworks_intel.json    everything nested, for APIs / review
  ../../website/data/data.json   the payload the dashboard reads
Also runs cross-source consistency checks and a missing-information report.
"""
from __future__ import annotations

import json
import shutil
import re
import sqlite3
from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
RAW, INTERIM, PROCESSED = ROOT / "data" / "raw", ROOT / "data" / "interim", ROOT / "data" / "processed"
WEB_DATA = ROOT / "website" / "data"
AS_OF_YEAR = date.today().year

REGION = {"United States": "Americas", "Canada": "Americas", "Brazil": "Americas", "Mexico": "Americas",
          "India": "APAC", "Australia": "APAC", "Singapore": "APAC", "Japan": "APAC",
          "United Kingdom": "EMEA", "Germany": "EMEA", "France": "EMEA", "Netherlands": "EMEA", "UAE": "EMEA"}
SOCIAL_NAMES = {"linkedin": "LinkedIn", "twitter": "X (Twitter)", "facebook": "Facebook",
                "youtube": "YouTube", "instagram": "Instagram"}


def load(name: str):
    return json.loads(name.read_text())


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def run() -> dict:
    site = load(RAW / "company_site.json")
    lead = load(RAW / "leadership_people.json")
    wiki = load(RAW / "wikipedia.json")
    wd = load(RAW / "wikidata.json")
    sec = load(RAW / "sec_profile.json")
    fin = load(RAW / "sec_financials.json")
    sec_sub = load(RAW / "sec_submissions.json")
    geo = load(RAW / "geocodes.json")
    people_clean = load(INTERIM / "people_clean.json")
    ai = load(INTERIM / "ai_verified.json")
    ib = wiki["infobox"]
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")

    # ------------------------------------------------------------ sources
    sources = [
        {"source_id": "fw_leadership", "name": "Freshworks leadership page", "url": lead["source_url"],
         "method": "requests + BeautifulSoup; Next.js __NEXT_DATA__ JSON", "type": "Official website"},
        {"source_id": "fw_about", "name": "Freshworks about page", "url": site["about"]["source_url"],
         "method": "requests + BeautifulSoup (HTML)", "type": "Official website"},
        {"source_id": "fw_contact", "name": "Freshworks contact page (global offices)", "url": "https://www.freshworks.com/contact/",
         "method": "requests + BeautifulSoup; __NEXT_DATA__ JSON", "type": "Official website"},
        {"source_id": "wikipedia", "name": "Wikipedia - Freshworks", "url": wiki["source_url"],
         "method": "MediaWiki API (parse + extracts)", "type": "Public API"},
        {"source_id": "wikidata", "name": "Wikidata - Q117782453", "url": wd["source_url"],
         "method": "Wikidata wbgetentities API", "type": "Public API"},
        {"source_id": "sec_edgar", "name": "SEC EDGAR submissions + XBRL company facts", "url": fin["source_url"],
         "method": "data.sec.gov REST API", "type": "Regulatory filing API"},
        {"source_id": "nominatim", "name": "OpenStreetMap Nominatim geocoder", "url": "https://nominatim.openstreetmap.org/",
         "method": "REST API (1 request/second)", "type": "Public API"},
        {"source_id": "claude_ai", "name": "Claude Opus 5.5 (AI extraction)", "url": "https://www.anthropic.com/",
         "method": "Structured-output extraction, verified against source text", "type": "AI processing"},
    ]

    # ------------------------------------------------------------ company
    kpis, seen = [], set()
    for k in site["about"]["kpis"]:
        label = re.sub(r"\s+(in|of|for)$", "", k["label"]).strip()
        if (k["value"], label) not in seen:
            seen.add((k["value"], label)); kpis.append({"value": k["value"], "label": label, "source_id": "fw_about"})
    kpi_val = {k["label"].split()[0]: k["value"] for k in kpis}
    ent, co = ai["entities"], ai["company"]
    hq = next(o for o in site["offices"] if o["heading"].startswith("HQ"))
    latest = fin["annual"][-1]
    ipo = next(({"date": d, "form": f} for f, d in zip(sec_sub["filings"]["recent"]["form"], sec_sub["filings"]["recent"]["filingDate"])
                if f == "424B4"), None)
    employees = re.search(r"([\d,]+)", ib.get("num_employees", ""))
    company = {
        "company_id": "freshworks", "name": "Freshworks", "legal_name": sec["legal_name"],
        "ticker": sec["tickers"][0], "exchange": sec["exchanges"][0], "cik": sec["cik"],
        "sic_code": sec["sic"], "sic_description": sec["sic_description"],
        "state_of_incorporation": sec.get("state_of_incorporation"), "filer_category": sec["filer_category"],
        "founded_year": ent["founded_year"], "founded_city": ent["founded_city"], "former_name": ", ".join(ent["former_names"]),
        "founders": ", ".join(ent["founders"]),
        "hq_city": "San Mateo, California, United States", "hq_address": hq["address"], "hq_phone": hq["phone"],
        "website": "https://www.freshworks.com/", "tagline": site["about"]["tagline"],
        "customers": kpi_val.get("customers"), "countries_served": kpi_val.get("countries"),
        "employees_approx": int(employees.group(1).replace(",", "")) if employees else None,
        "employees_as_of": "2025", "industry": ib.get("industry"), "industry_tags": ", ".join(co["industry_tags"]),
        "business_model": co["business_model"], "summary_short": co["summary_short"], "summary_long": co["summary_long"],
        "latest_fiscal_year": latest["fiscal_year"], "latest_revenue_usd": latest["revenue"],
        "latest_net_income_usd": latest["net_income"], "ipo_prospectus_date": ipo["date"] if ipo else None,
        "office_count": len(site["offices"]), "data_as_of": now,
    }

    # ------------------------------------------------------------ people
    prof = ai["people"]
    people, experience, education = [], [], []
    for p in people_clean:
        a = prof[p["person_id"]]
        current = p["listing_status"] == "listed"
        groups = p["groups"]
        title_on_page = " / ".join(dict.fromkeys(p["titles_raw"])) or None
        rec = {
            "person_id": p["person_id"], "name": p["name"],
            "designation": a["standard_designation"] if current else (a["bio_claimed_title"] or a["standard_designation"]),
            "title_on_official_page": title_on_page,
            "designation_acronyms": ", ".join(a["designation_acronyms"]),
            "role_category": a["role_category"], "function": a["function"], "seniority_tier": a["seniority_tier"],
            "group": " & ".join(groups) if groups else "Not on current leadership page",
            "is_executive": "Executive Team" in groups, "is_board_member": "Board of Directors" in groups,
            "status": "Current (official page)" if current else "Not currently listed",
            "joined_year": a["joined_freshworks_year"],
            "tenure_years": (AS_OF_YEAR - a["joined_freshworks_year"]) if a["joined_freshworks_year"] and current else None,
            "linkedin_url": p["linkedin_url"], "photo_url": p["photo_url"],
            "summary": a["summary"], "bio": p["bio"],
            "previous_companies_count": len(a["previous_companies"]), "education_count": len(a["education"]),
            "board_seats_count": len(a["other_board_seats"]),
            "source_id": "fw_leadership", "source_url": p["source_urls"][0], "scraped_at": p["scraped_at"],
        }
        people.append(rec)
        for org in a["previous_companies"]:
            experience.append({"person_id": p["person_id"], "organisation": org, "relation": "Previous / other employer"})
        for org in a["other_board_seats"]:
            experience.append({"person_id": p["person_id"], "organisation": org, "relation": "Board seat"})
        for e in a["education"]:
            education.append({"person_id": p["person_id"], "institution": e["institution"], "degree": e["degree"]})

    # Co-founder named only on Wikipedia: added so "founders" is complete, marked with its source.
    for f in ent["founders"]:
        pid = slug(f)
        if pid not in {x["person_id"] for x in people}:
            people.append({"person_id": pid, "name": f, "designation": "Co-founder", "title_on_official_page": None,
                           "designation_acronyms": "", "role_category": "Founder", "function": "Executive Leadership",
                           "seniority_tier": 1, "group": "Founder (Wikipedia)", "is_executive": False, "is_board_member": False,
                           "status": "Not currently listed", "joined_year": ent["founded_year"], "tenure_years": None,
                           "linkedin_url": None, "photo_url": None,
                           "summary": f"{f} co-founded Freshworks (as Freshdesk) in {ent['founded_city']} in {ent['founded_year']}, "
                                      "according to Wikipedia. No official Freshworks bio is published.",
                           "bio": None, "previous_companies_count": 0, "education_count": 0, "board_seats_count": 0,
                           "source_id": "wikipedia", "source_url": wiki["source_url"], "scraped_at": wiki["fetched_at"]})
    for f in ent["founders"]:
        pid = slug(f)
        for r in people:
            if r["person_id"] == pid:
                r["is_founder"] = True
    for r in people:
        r.setdefault("is_founder", False)
        if r["is_founder"] and r["role_category"] != "Founder" and r["status"] != "Current (official page)":
            r["role_category"] = "Founder"

    # ------------------------------------------------------------ offices
    offices = []
    for o in site["offices"]:
        city = re.sub(r"^HQ:\s*", "", o["heading"])
        g = geo.get(city) or {}
        country = g.get("country") or city.split(",")[-1].strip()
        offices.append({"office_id": slug(city), "city": city.split(",")[0], "label": city, "country": country,
                        "country_code": g.get("country_code"), "region": REGION.get(country, "Other"),
                        "is_hq": o["heading"].startswith("HQ"), "address": o["address"], "phone": o["phone"],
                        "latitude": g.get("lat"), "longitude": g.get("lon"), "source_id": "fw_contact"})

    # ------------------------------------------------------------ products
    urls = {p["name"]: p["url"] for p in site["about"]["footer_products"]}
    products = [{"product_id": slug(p["product"]), "product": p["product"], "category": p["category"],
                 "audience": p["audience"], "url": urls.get(p["product"]), "source_id": "fw_about"}
                for p in co["product_categories"]]

    # ------------------------------------------------------------ financials
    financials = []
    prev = None
    for r in fin["annual"]:
        row = dict(r)
        row["gross_margin_pct"] = round(100 * r["gross_profit"] / r["revenue"], 1) if r.get("gross_profit") else None
        row["operating_margin_pct"] = round(100 * r["operating_income"] / r["revenue"], 1) if r.get("operating_income") is not None else None
        row["net_margin_pct"] = round(100 * r["net_income"] / r["revenue"], 1)
        row["revenue_growth_pct"] = round(100 * (r["revenue"] / prev - 1), 1) if prev else None
        row["source_id"] = "sec_edgar"
        prev = r["revenue"]
        financials.append(row)

    # ------------------------------------------------------------ organisations + relationships (network)
    orgs: dict[str, dict] = {}

    def org(name: str, kind: str, src: str):
        key = slug(name)
        if key not in orgs:
            orgs[key] = {"org_id": key, "name": name, "org_type": kind, "source_id": src}
        return key

    rels = []

    def rel(src_id, src_type, tgt_id, tgt_type, relation, year=None, source_id=None, detail=None):
        rels.append({"source_id_node": src_id, "source_type": src_type, "target_id_node": tgt_id,
                     "target_type": tgt_type, "relationship": relation, "year": year,
                     "detail": detail, "evidence_source": source_id})

    for a in ent["acquisitions"]:
        rel("freshworks", "Company", org(a["company"], "Acquired company", "wikipedia"), "Organisation", "Acquired",
            a["year"], "wikipedia", a["deal_value"])
    for i in ent["investors"]:
        rel(org(i["name"], f"Investor ({i['investor_type']})", "wikipedia"), "Organisation", "freshworks", "Company",
            "Invested in", None, "wikipedia")
    for c in ent["competitors"]:
        rel("freshworks", "Company", org(c, "Comparable company", "wikipedia"), "Organisation", "Comparable to",
            None, "wikipedia")
    for r in people:
        if r["is_founder"]:
            rel(r["person_id"], "Person", "freshworks", "Company", "Founded", ent["founded_year"], "wikipedia")
        if r["is_executive"]:
            rel(r["person_id"], "Person", "freshworks", "Company", "Executive", r["joined_year"], "fw_leadership", r["designation"])
        if r["is_board_member"]:
            rel(r["person_id"], "Person", "freshworks", "Company", "Board member", None, "fw_leadership",
                "Chair" if r["role_category"] == "Board Chair" else "Director")
        if r["status"] != "Current (official page)" and not r["is_founder"]:
            rel(r["person_id"], "Person", "freshworks", "Company", "Former / unlisted", r["joined_year"], "fw_leadership",
                r["designation"])
    investor_keys = {slug(i["name"]) for i in ent["investors"]}
    for e in experience:
        key = slug(e["organisation"])
        if key in investor_keys:   # e.g. a director who is a partner at an investor
            rel(e["person_id"], "Person", key, "Organisation", "Partner at investor", None, "fw_leadership")
            continue
        org(e["organisation"], "Board affiliation" if e["relation"] == "Board seat" else "Former employer", "fw_leadership")
        rel(e["person_id"], "Person", key, "Organisation",
            "Board seat" if e["relation"] == "Board seat" else "Previously worked at", None, "fw_leadership")
    # organisations linked to 2+ Freshworks people = shared networks
    link_counts: dict[str, set] = {}
    for r in rels:
        if r["source_type"] == "Person" and r["target_type"] == "Organisation":
            link_counts.setdefault(r["target_id_node"], set()).add(r["source_id_node"])
    for k, o in orgs.items():
        o["linked_people"] = len(link_counts.get(k, ()))

    # ------------------------------------------------------------ timeline
    timeline = [dict(e, source_id="wikipedia") for e in ent["timeline"]]
    if ipo:
        timeline.append({"year": int(ipo["date"][:4]), "month": datetime.strptime(ipo["date"], "%Y-%m-%d").strftime("%B"),
                         "category": "IPO", "description": f"IPO on Nasdaq ({company['ticker']}); final prospectus (424B4) filed {ipo['date']}",
                         "source_id": "sec_edgar"})
    for r in people:
        if r["joined_year"] and r["status"] == "Current (official page)":
            timeline.append({"year": r["joined_year"], "month": None, "category": "Leadership",
                             "description": f"{r['name']} joined Freshworks", "source_id": "fw_leadership"})
    month_ix = {m: i for i, m in enumerate(["January", "February", "March", "April", "May", "June", "July", "August",
                                            "September", "October", "November", "December"], 1)}
    timeline.sort(key=lambda e: (e["year"], month_ix.get(e["month"] or "", 0)))

    social = [{"platform": next((v for k, v in SOCIAL_NAMES.items() if k in u), "Other"), "url": u, "source_id": "fw_about"}
              for u in site["about"]["social_links"]]

    # ------------------------------------------------------------ data quality: conflicts + missing info
    issues = []

    def issue(kind, entity, field, detail, resolution, severity="Medium"):
        issues.append({"issue_type": kind, "entity": entity, "field": field, "detail": detail,
                       "resolution": resolution, "severity": severity})

    by_id = {p["person_id"]: p for p in people_clean}
    for r in people:
        a = prof.get(r["person_id"])
        if not a:
            continue
        page_titles = by_id[r["person_id"]]["titles_raw"]
        claimed = a["bio_claimed_title"]
        if claimed and page_titles and not any(claimed.lower() in t.lower() or t.lower() in claimed.lower() for t in page_titles):
            issue("Conflict", r["name"], "designation",
                  f"Card title '{page_titles[0]}' differs from bio title '{claimed}'",
                  "Card title shown as designation; bio wording kept in the profile", "Low")
        if r["status"] == "Not currently listed" and not r["is_founder"]:
            issue("Stale record", r["name"], "status",
                  f"Bio still in the page's CMS ('{claimed or a['standard_designation']}') but no visible card",
                  "Shown as 'Not currently listed', excluded from current-leadership counts")
    girish_ib = "Girish Mathrubootham" in ib.get("key_people", "")
    girish_listed = any(r["person_id"] == "girish-mathrubootham" and r["status"].startswith("Current") for r in people)
    if girish_ib and not girish_listed:
        issue("Conflict", "Girish Mathrubootham", "role",
              "Wikipedia infobox lists him as executive chairman; the official leadership page does not list him "
              "(board chair is Roxanne S. Austin)", "Official page treated as current; Wikipedia role kept in timeline", "High")
    for ev in ent["timeline"]:
        if "Ian Tickle" in ev["description"]:
            issue("Conflict", "Ian Tickle", "role",
                  f"Wikipedia: '{ev['description']}' ({ev['month']} {ev['year']}); official page now lists "
                  "Enrique Ortegon as interim revenue chief (appointed November 2026)",
                  "Official page treated as current; Ian Tickle marked not currently listed", "High")
    gbio = by_id.get("girish-mathrubootham", {}).get("bio") or ""
    m = re.search(r"over ([\d,]+) customers", gbio)
    if m and company["customers"]:
        issue("Conflict", "Freshworks", "customers",
              f"Founder bio says {m.group(1)} customers; about page says {company['customers']}",
              "About page figure used (current page; bio text is older)", "Low")
    m = re.search(r"(\d+) global locations", gbio)
    if m and int(m.group(1)) != len(offices):
        issue("Conflict", "Freshworks", "office_count",
              f"Founder bio says {m.group(1)} global locations; contact page lists {len(offices)} offices",
              "Contact page list used (it has full addresses)", "Low")
    # positive cross-checks (recorded so reviewers can see they were done)
    ib_rev = re.search(r"([\d.]+) million \((\d{4})\)", ib.get("revenue", ""))
    if ib_rev:
        sec_rev = next((f["revenue"] for f in financials if f["fiscal_year"] == int(ib_rev.group(2))), None)
        ok = sec_rev and abs(sec_rev / 1e6 - float(ib_rev.group(1))) < 0.1
        issue("Cross-check " + ("passed" if ok else "FAILED"), "Freshworks", "revenue",
              f"Wikipedia {ib_rev.group(2)} revenue US${ib_rev.group(1)}M vs SEC XBRL US${sec_rev / 1e6:.1f}M",
              "Values agree" if ok else "SEC value used", "Info" if ok else "High")
    sec_addr = sec["addresses"]["business"]["street1"].lower()
    ok = "delaware" in sec_addr and "delaware" in hq["address"].lower()
    issue("Cross-check " + ("passed" if ok else "FAILED"), "Freshworks", "headquarters",
          f"SEC business address '{sec['addresses']['business']['street1'].title()}, {sec['addresses']['business']['city'].title()}' "
          f"vs contact page '{hq['address']}'", "Values agree" if ok else "Contact page used", "Info" if ok else "Medium")

    for r in people:
        for field, label in (("linkedin_url", "LinkedIn profile"), ("photo_url", "Photo"), ("bio", "Official bio"),
                             ("joined_year", "Year joined Freshworks")):
            if r.get(field) in (None, ""):
                if field == "joined_year" and r["is_board_member"] and not r["is_executive"]:
                    continue   # directors' bios do not give joining years; not treated as missing
                issue("Missing", r["name"], field, f"{label} not available in collected sources",
                      "Left blank; flagged on dashboard", "Low")
    for pname in wd["properties_missing"]:
        issue("Missing", "Freshworks (Wikidata)", pname, f"Wikidata item has no '{pname}' statement",
              "Filled from Wikipedia / official site instead", "Info")

    completeness_fields = ["designation", "linkedin_url", "photo_url", "bio", "summary", "joined_year"]
    for r in people:
        relevant = [f for f in completeness_fields if not (f == "joined_year" and r["is_board_member"] and not r["is_executive"])]
        r["data_completeness_pct"] = round(100 * sum(r.get(f) not in (None, "") for f in relevant) / len(relevant))

    verification = load(PROCESSED / "ai_verification_report.json")

    # ------------------------------------------------------------ export
    tables = {
        "company": pd.DataFrame([company]),
        "people": pd.DataFrame(people),
        "person_experience": pd.DataFrame(experience),
        "person_education": pd.DataFrame(education),
        "offices": pd.DataFrame(offices),
        "products": pd.DataFrame(products),
        "financials": pd.DataFrame(financials),
        "organisations": pd.DataFrame(sorted(orgs.values(), key=lambda o: (-o["linked_people"], o["name"]))),
        "relationships": pd.DataFrame(rels),
        "timeline": pd.DataFrame(timeline),
        "kpis": pd.DataFrame(kpis),
        "social_links": pd.DataFrame(social),
        "data_quality": pd.DataFrame(issues),
        "sources": pd.DataFrame(sources),
    }
    for name, cols in {"people": ["joined_year", "tenure_years"], "relationships": ["year"], "timeline": ["year"]}.items():
        for c in cols:   # nullable integers, so years export as 2015 rather than 2015.0
            tables[name][c] = tables[name][c].astype("Int64")
    PROCESSED.mkdir(parents=True, exist_ok=True)
    (PROCESSED / "csv").mkdir(exist_ok=True)
    db_path = PROCESSED / "freshworks_intel.db"
    db_path.unlink(missing_ok=True)
    with sqlite3.connect(db_path) as con:
        for name, df in tables.items():
            df.to_sql(name, con, index=False)
            df.to_csv(PROCESSED / "csv" / f"{name}.csv", index=False)
        con.executescript((ROOT / "processing" / "views.sql").read_text())
    with pd.ExcelWriter(PROCESSED / "freshworks_intel.xlsx", engine="openpyxl") as xl:
        for name, df in tables.items():
            df.to_excel(xl, sheet_name=name[:31], index=False)
            ws = xl.sheets[name[:31]]
            for col in ws.columns:   # readable column widths
                width = min(60, max(10, *(len(str(c.value or "")) for c in col[:50])))
                ws.column_dimensions[col[0].column_letter].width = width
            ws.freeze_panes = "A2"

    payload = {k: json.loads(df.to_json(orient="records", force_ascii=False)) for k, df in tables.items()}
    payload["company"] = payload["company"][0]
    payload["ai_verification"] = {k: verification[k] for k in ("checks", "passed", "pass_rate", "by_task")}
    payload["generated_at"] = now
    (PROCESSED / "freshworks_intel.json").write_text(json.dumps(payload, indent=1, ensure_ascii=False))
    WEB_DATA.mkdir(parents=True, exist_ok=True)
    (WEB_DATA / "data.json").write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")))
    (WEB_DATA / "data.js").write_text("window.FW_DATA = " + json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + ";\n")
    # downloadable copies of the dataset for the website's "Download" panel
    dl = ROOT / "website" / "downloads"
    shutil.rmtree(dl, ignore_errors=True)
    shutil.copytree(PROCESSED / "csv", dl / "csv")
    for f in ("freshworks_intel.xlsx", "freshworks_intel.db", "freshworks_intel.json"):
        shutil.copy2(PROCESSED / f, dl / f)

    counts = {k: len(v) for k, v in tables.items()}
    print(f"[build] {counts}")
    print(f"[build] data quality: {pd.DataFrame(issues)['issue_type'].value_counts().to_dict()}")
    return payload


if __name__ == "__main__":
    run()
