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
import re
import shutil
import sqlite3
from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd

import add_org_chart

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
    workforce = load(RAW / "workforce.json")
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
        {"source_id": "sec_workforce", "name": "Freshworks FY2025 Form 10-K — Human Capital",
         "url": workforce["source_url"], "method": "Reported headcount", "type": "Regulatory filing"},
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
    prev_fin = fin["annual"][-2] if len(fin["annual"]) >= 2 else None
    ipo = next(({"date": d, "form": f} for f, d in zip(sec_sub["filings"]["recent"]["form"], sec_sub["filings"]["recent"]["filingDate"])
                if f == "424B4"), None)
    latest_rev_growth = round(100 * (latest["revenue"] / prev_fin["revenue"] - 1), 1) if prev_fin else None
    latest_net_margin = round(100 * latest["net_income"] / latest["revenue"], 1) if latest.get("revenue") else None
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
        "employees_approx": workforce["employees_approx"],
        "employees_as_of": workforce["as_of"], "industry": ib.get("industry"), "industry_tags": ", ".join(co["industry_tags"]),
        "business_model": co["business_model"], "summary_short": co["summary_short"], "summary_long": co["summary_long"],
        "latest_fiscal_year": latest["fiscal_year"], "latest_revenue_usd": latest["revenue"],
        "latest_net_income_usd": latest["net_income"], "latest_revenue_growth_pct": latest_rev_growth,
        "latest_net_margin_pct": latest_net_margin, "product_count": len(co["product_categories"]),
        "ipo_prospectus_date": ipo["date"] if ipo else None,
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

    # ------------------------------------------------------------ automated financial insights
    first_fin, prev_fin, last_fin = financials[0], financials[-2], financials[-1]
    span_years = last_fin["fiscal_year"] - first_fin["fiscal_year"]
    cagr_pct = round(((last_fin["revenue"] / first_fin["revenue"]) ** (1 / span_years) - 1) * 100, 2) if span_years > 0 else None
    rd_pct = round(100 * last_fin["rd_expense"] / last_fin["revenue"], 1) if last_fin.get("rd_expense") else None
    sm_pct = round(100 * last_fin["sales_marketing_expense"] / last_fin["revenue"], 1) if last_fin.get("sales_marketing_expense") else None
    growth_delta = round((last_fin["revenue_growth_pct"] or 0) - (prev_fin["revenue_growth_pct"] or 0), 1)
    margin_delta = round(last_fin["net_margin_pct"] - prev_fin["net_margin_pct"], 1)
    fin_insights = [
        f"Revenue grew {last_fin['revenue_growth_pct']}% YoY in FY{last_fin['fiscal_year']} "
        f"from US${prev_fin['revenue'] / 1e6:.1f}M to US${last_fin['revenue'] / 1e6:.1f}M.",
        f"{span_years}-year revenue CAGR (FY{first_fin['fiscal_year']}–FY{last_fin['fiscal_year']}) is {cagr_pct:.1f}% "
        f"({last_fin['revenue'] / first_fin['revenue']:.1f}x scale-up).",
        (
            f"Revenue growth {'accelerated' if growth_delta > 0 else 'moderated'} by {abs(growth_delta):.1f} pp "
            f"(from {prev_fin['revenue_growth_pct']}% in FY{prev_fin['fiscal_year']} to {last_fin['revenue_growth_pct']}% in FY{last_fin['fiscal_year']})."
        ),
        (
            f"Company moved from a net loss of US${abs(prev_fin['net_income']) / 1e6:.1f}M in FY{prev_fin['fiscal_year']} "
            f"to a net profit of US${last_fin['net_income'] / 1e6:.1f}M in FY{last_fin['fiscal_year']} "
            f"(net margin improved by +{margin_delta:.1f} pp to {last_fin['net_margin_pct']}%)."
            if prev_fin["net_income"] < 0 <= last_fin["net_income"]
            else f"Net margin shifted by {margin_delta:+.1f} pp to {last_fin['net_margin_pct']}% in FY{last_fin['fiscal_year']}."
        ),
        f"Operating margin expanded to {last_fin['operating_margin_pct']}% in FY{last_fin['fiscal_year']} "
        f"(from {first_fin['operating_margin_pct']}% in FY{first_fin['fiscal_year']}); R&D was {rd_pct}% and S&M was {sm_pct}% of revenue.",
    ]

    # ------------------------------------------------------------ automated data quality monitoring
    person_ids = {r["person_id"] for r in people}
    org_ids = set(orgs.keys())
    valid_nodes = person_ids | org_ids | {"freshworks"}
    missing_desig = sum(1 for r in people if not (r.get("designation") or "").strip())
    dup_ids = len(people) - len(person_ids)
    dup_names = len(people) - len({r["name"].strip().lower() for r in people})
    bad_years = sum(1 for r in people if r.get("joined_year") and not (company["founded_year"] <= int(r["joined_year"]) <= AS_OF_YEAR + 1))
    missing_src = sum(1 for r in people if not r.get("source_url"))
    orphan_rels = sum(1 for r in rels if r["source_id_node"] not in valid_nodes or r["target_id_node"] not in valid_nodes)
    fiscal_years = [f["fiscal_year"] for f in financials]
    expected_years = list(range(first_fin["fiscal_year"], last_fin["fiscal_year"] + 1))
    complete_financials = fiscal_years == expected_years and all(f.get("revenue") is not None for f in financials)
    missing_coords = sum(1 for o in offices if o.get("latitude") is None or o.get("longitude") is None)
    missing_li_current = sum(1 for r in people if r["status"].startswith("Current") and not r.get("linkedin_url"))

    dq_checks = [
        {"check": "Non-empty designations", "category": "Completeness", "status": "Pass" if missing_desig == 0 else "Fail",
         "detail": f"{len(people) - missing_desig}/{len(people)} people have a standardised designation"},
        {"check": "Unique person IDs & names", "category": "Uniqueness", "status": "Pass" if dup_ids == 0 and dup_names == 0 else "Fail",
         "detail": f"{dup_ids} duplicate IDs, {dup_names} duplicate names across {len(people)} records"},
        {"check": "Joining year bounds (2010–present)", "category": "Validity", "status": "Pass" if bad_years == 0 else "Fail",
         "detail": f"{bad_years} out-of-range joining years"},
        {"check": "Source URL attribution", "category": "Provenance", "status": "Pass" if missing_src == 0 else "Fail",
         "detail": f"{len(people) - missing_src}/{len(people)} people linked to a verified source URL"},
        {"check": "Relationship graph integrity", "category": "Integrity", "status": "Pass" if orphan_rels == 0 else "Fail",
         "detail": f"{len(rels) - orphan_rels}/{len(rels)} relationships connect valid entity IDs"},
        {"check": "Financial series completeness", "category": "Completeness", "status": "Pass" if complete_financials else "Fail",
         "detail": f"{len(financials)} rows for {len(expected_years)} expected fiscal years (FY{first_fin['fiscal_year']}–FY{last_fin['fiscal_year']})"},
        {"check": "Office geocoding coverage", "category": "Completeness", "status": "Pass" if missing_coords == 0 else "Warning",
         "detail": f"{len(offices) - missing_coords}/{len(offices)} offices have valid lat/lon coordinates"},
        {"check": "Current leadership LinkedIn coverage", "category": "Coverage", "status": "Pass" if missing_li_current == 0 else "Warning",
         "detail": f"{sum(1 for r in people if r['status'].startswith('Current') and r.get('linkedin_url'))}/{sum(1 for r in people if r['status'].startswith('Current'))} current leaders have verified LinkedIn URLs"},
        {"check": "AI fact verification gate", "category": "Accuracy", "status": "Pass" if verification["pass_rate"] >= 0.99 else "Warning",
         "detail": f"{verification['passed']}/{verification['checks']} AI-extracted facts verified in scraped text"},
    ]
    passed_checks = sum(1 for c in dq_checks if c["status"] == "Pass")
    warn_checks = sum(1 for c in dq_checks if c["status"] == "Warning")
    fail_checks = sum(1 for c in dq_checks if c["status"] == "Fail")
    quality_score = round(100 * passed_checks / len(dq_checks), 1)
    def valid_profile(person):
        year = person.get("joined_year")
        return (
            bool((person.get("designation") or "").strip())
            and bool(person.get("source_url"))
            and (year is None or company["founded_year"] <= int(year) <= AS_OF_YEAR + 1)
        )

    profile_rows = sum(valid_profile(person) for person in people)
    quality_monitoring = {
        "score_pct": quality_score,
        "total_checks": len(dq_checks),
        "passed": passed_checks,
        "warnings": warn_checks,
        "errors": fail_checks,
        "freshness": now,
        "last_source_fetch": max(
            (json.loads(line)["fetched_at"] for line in (RAW / "sources.jsonl").read_text().splitlines() if line.strip()),
            default=None,
        ),
        "profiles_validated": profile_rows,
        "profiles_total": len(people),
        "checks": dq_checks,
    }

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
        prior_employers = pd.read_sql_query("SELECT * FROM v_top_prior_employers", con)

    # Additional analytical report CSVs for direct download
    exec_report = tables["people"][[
        "person_id", "name", "designation", "role_category", "function", "group", "status",
        "joined_year", "tenure_years", "linkedin_url", "previous_companies_count",
        "education_count", "board_seats_count", "data_completeness_pct", "source_url",
    ]]
    exec_report.to_csv(PROCESSED / "csv" / "executive_analysis.csv", index=False)

    fin_report = tables["financials"].copy()
    fin_report["revenue_musd"] = (fin_report["revenue"] / 1e6).round(2)
    fin_report["net_income_musd"] = (fin_report["net_income"] / 1e6).round(2)
    fin_report.to_csv(PROCESSED / "csv" / "financial_analysis.csv", index=False)

    prior_employers.to_csv(PROCESSED / "csv" / "top_prior_employers.csv", index=False)

    top_orgs_report = tables["organisations"][tables["organisations"]["linked_people"] >= 1].head(20)
    top_orgs_report.to_csv(PROCESSED / "csv" / "top_organisations.csv", index=False)

    # Dedicated Executive Analysis Excel report
    with pd.ExcelWriter(PROCESSED / "executive_analysis.xlsx", engine="openpyxl") as xl:
        for sheet_name, df in (
            ("executives", exec_report),
            ("education", tables["person_education"]),
            ("experience", tables["person_experience"]),
            ("top_organisations", top_orgs_report),
            ("top_prior_employers", prior_employers),
        ):
            df.to_excel(xl, sheet_name=sheet_name[:31], index=False)
            ws = xl.sheets[sheet_name[:31]]
            for col in ws.columns:
                width = min(60, max(10, *(len(str(c.value or "")) for c in col[:50])))
                ws.column_dimensions[col[0].column_letter].width = width
            ws.freeze_panes = "A2"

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
    payload["top_prior_employers"] = prior_employers.to_dict(orient="records")
    payload["ai_verification"] = {k: verification[k] for k in ("checks", "passed", "pass_rate", "by_task")}
    payload["financial_insights"] = {"cagr_pct": cagr_pct, "statements": fin_insights}
    payload["quality_monitoring"] = quality_monitoring
    payload["generated_at"] = now
    payload["workforce"] = workforce
    payload = add_org_chart.build(payload)
    (PROCESSED / "freshworks_intel.json").write_text(json.dumps(payload, indent=1, ensure_ascii=False))
    WEB_DATA.mkdir(parents=True, exist_ok=True)
    (WEB_DATA / "data.json").write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")))
    (WEB_DATA / "data.js").write_text("window.FW_DATA = " + json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + ";\n")
    # downloadable copies of the dataset for the website's "Download" panel
    dl = ROOT / "website" / "downloads"
    shutil.rmtree(dl, ignore_errors=True)
    shutil.copytree(PROCESSED / "csv", dl / "csv")
    for f in ("freshworks_intel.xlsx", "executive_analysis.xlsx", "freshworks_intel.db", "freshworks_intel.json"):
        shutil.copy2(PROCESSED / f, dl / f)

    counts = {k: len(v) for k, v in tables.items()}
    print(f"[build] {counts}")
    print(f"[build] data quality: {pd.DataFrame(issues)['issue_type'].value_counts().to_dict()}")
    return payload


if __name__ == "__main__":
    run()
