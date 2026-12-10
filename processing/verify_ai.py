"""Step 3 of processing: verify every AI-extracted fact against the source text it came from.

The assignment says: "Verify AI-generated information against available sources. Do not invent
company details, executive names or designations." This step enforces that mechanically:
  - every organisation / institution / founder / investor name must appear in the source text
  - every year and number in an AI summary must appear in the source text
  - every categorised product must exist in the scraped product list
Facts that fail are removed from the dataset and listed in data/processed/ai_verification_report.json.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW, INTERIM, PROCESSED = ROOT / "data" / "raw", ROOT / "data" / "interim", ROOT / "data" / "processed"


def norm(s: str) -> str:
    s = s.lower().replace("’", "'").replace("—", "-")
    s = re.sub(r"[^a-z0-9$.%+' ]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def found(term: str, source: str) -> bool:
    return norm(term) in norm(source)


def numbers_in(text: str) -> list[str]:
    """Years and figures such as 2024, 74,000+, 838.8, 30 (commas removed)."""
    return [n.replace(",", "") for n in re.findall(r"\d[\d,]*(?:\.\d+)?", text)]


def check_numbers(summary: str, source: str) -> list[str]:
    src = source.replace(",", "")
    return [n for n in numbers_in(summary) if n not in src]


def run() -> dict:
    ai = json.loads((INTERIM / "ai_output.json").read_text())
    people = {p["person_id"]: p for p in json.loads((INTERIM / "people_clean.json").read_text())}
    wiki = json.loads((RAW / "wikipedia.json").read_text())
    site = json.loads((RAW / "company_site.json").read_text())

    report = {"checks": 0, "passed": 0, "failed": [], "by_task": {}}
    verified = {"people": {}, "entities": None, "company": None}

    def check(task: str, item: str, field: str, value, ok: bool):
        report["checks"] += 1
        t = report["by_task"].setdefault(task, {"checks": 0, "passed": 0})
        t["checks"] += 1
        if ok:
            report["passed"] += 1; t["passed"] += 1
        else:
            report["failed"].append({"task": task, "item": item, "field": field, "value": value})
        return ok

    # ---- people: list fields must appear in that person's bio + titles
    for pid, prof in ai["people"].items():
        src = (people[pid]["bio"] or "") + " " + " ".join(people[pid]["titles_raw"])
        v = dict(prof)
        for field in ("previous_companies", "other_board_seats"):
            v[field] = [x for x in prof[field] if check("person_profile", pid, field, x, found(x, src))]
        v["education"] = [e for e in prof["education"]
                          if check("person_profile", pid, "education.institution", e["institution"], found(e["institution"], src))]
        if prof["joined_freshworks_year"] is not None and not check(
                "person_profile", pid, "joined_freshworks_year", prof["joined_freshworks_year"],
                str(prof["joined_freshworks_year"]) in src):
            v["joined_freshworks_year"] = None
        if prof["bio_claimed_title"] and not check("person_profile", pid, "bio_claimed_title",
                                                   prof["bio_claimed_title"], found(prof["bio_claimed_title"], src)):
            v["bio_claimed_title"] = None
        bad = check_numbers(prof["summary"], src)
        v["summary_verified"] = check("person_profile", pid, "summary.numbers", bad, not bad)
        verified["people"][pid] = v

    # ---- web entities: names/years must appear in the Wikipedia article or infobox
    src = wiki["article_text"] + " " + json.dumps(wiki["infobox"], ensure_ascii=False)
    ent = dict(ai["entities"])
    ent["founders"] = [f for f in ent["founders"] if check("web_entities", "freshworks", "founders", f, found(f, src))]
    ent["former_names"] = [f for f in ent["former_names"] if check("web_entities", "freshworks", "former_names", f, found(f, src))]
    ent["competitors"] = [c for c in ent["competitors"] if check("web_entities", "freshworks", "competitors", c, found(c, src))]
    ent["investors"] = [i for i in ent["investors"] if check("web_entities", "freshworks", "investors", i["name"], found(i["name"], src))]
    ent["acquisitions"] = [a for a in ent["acquisitions"]
                           if check("web_entities", "freshworks", "acquisitions", a["company"], found(a["company"], src))
                           and (a["deal_value"] is None or check("web_entities", "freshworks", "acquisitions.deal_value",
                                                                 a["deal_value"], found(a["deal_value"], src)))]
    ent["timeline"] = [e for e in ent["timeline"]
                       if check("web_entities", "freshworks", "timeline.year", e["year"], str(e["year"]) in src)]
    for field in ("founded_year",):
        if ent[field] is not None and not check("web_entities", "freshworks", field, ent[field], str(ent[field]) in src):
            ent[field] = None
    verified["entities"] = ent

    # ---- company profile: products must exist in scrape; summary numbers must be in source
    co = dict(ai["company"])
    scraped_products = {p["name"] for p in site["about"]["footer_products"]}
    co["product_categories"] = [p for p in co["product_categories"]
                                if check("company_profile", "freshworks", "product", p["product"], p["product"] in scraped_products)]
    co_src = json.dumps(site["about"], ensure_ascii=False) + json.dumps(wiki["infobox"], ensure_ascii=False)
    for field in ("summary_short", "summary_long"):
        bad = check_numbers(co[field], co_src)
        co[f"{field}_verified"] = check("company_profile", "freshworks", f"{field}.numbers", bad, not bad)
    verified["company"] = co

    report["pass_rate"] = round(report["passed"] / report["checks"], 4) if report["checks"] else None
    PROCESSED.mkdir(parents=True, exist_ok=True)
    (PROCESSED / "ai_verification_report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False))
    (INTERIM / "ai_verified.json").write_text(json.dumps(verified, indent=2, ensure_ascii=False))
    print(f"[verify] {report['passed']}/{report['checks']} AI facts verified against source text; "
          f"{len(report['failed'])} removed")
    for f in report["failed"]:
        print("   x", f)
    return report


if __name__ == "__main__":
    run()
