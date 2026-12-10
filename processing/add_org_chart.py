"""Add the org-chart tree to the website data and correct the chair record.

Reads website/data/data.json, applies two changes, and writes both
website/data/data.json and website/data/data.js (the file the page loads):

1. Girish Mathrubootham is marked as a former Executive Chairman. Freshworks
   announced he stepped down as chairman effective 1 Dec 2025; Roxanne Austin
   became Chairperson. The official leadership page still lists him, so the
   record is corrected here and the source is kept.
2. An `org_chart` list is added. Every node is a person or organisation already
   in the dataset, with its own source. Tiers that have no publicly verifiable
   names are kept as empty tiers. No names are invented for them.

The script is idempotent: running it twice gives the same output.
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA_JSON = ROOT / "website" / "data" / "data.json"
DATA_JS = ROOT / "website" / "data" / "data.js"

# Tier order is the order the user specified. Each tier sits below the one above it.
TIERS = [
    ("Chairman", 1),
    ("CEO", 2),
    ("Directors", 3),
    ("Stakeholders", 4),
    ("Project Manager", 5),
    ("Manager", 6),
    ("TL", 7),
    ("Senior employees", 8),
    ("Junior employees", 9),
]

EMPTY_TIER_NOTE = (
    "No publicly verifiable names found for this tier yet. Names are added only with a source "
    "URL, so this tier stays empty rather than being filled with guesses."
)


def person_node(p, tier, level, sub=""):
    return {
        "tier": tier,
        "level": level,
        "sub": sub,
        "kind": "person",
        "id": p["person_id"],
        "name": p["name"],
        "designation": p["designation"],
        "linkedin_url": p.get("linkedin_url") or "",
        "source_url": p.get("source_url") or "",
    }


def org_node(o, source_url, tier, level, sub=""):
    return {
        "tier": tier,
        "level": level,
        "sub": sub,
        "kind": "organisation",
        "id": o["org_id"],
        "name": o["name"],
        "designation": o["org_type"],
        "linkedin_url": "",
        "source_url": source_url,
    }


def build(d):
    people = {p["person_id"]: p for p in d["people"]}
    orgs = {o["org_id"]: o for o in d["organisations"]}
    sources = {s["source_id"]: s.get("url", "") for s in d["sources"]}

    # 1. Chair correction
    g = people["girish-mathrubootham"]
    g["status"] = "Former (stepped down as Executive Chairman, effective 1 Dec 2025)"
    g["designation"] = "Founder; former Executive Chairman"
    g["is_board_member"] = False
    g["source_url"] = g.get("source_url") or "https://www.outlookbusiness.com/news/freshworks-founder-girish-mathrubootham-to-step-down-as-executive-chairman-in-dec"

    chair = people["roxanne-austin"]
    assert chair["designation"] == "Chairperson of the Board", chair["designation"]

    # 2. Org tree
    chairman = [person_node(chair, "Chairman", 1)]
    ceo = [person_node(people["dennis-woodside"], "CEO", 2)]

    current_board = [
        p for p in d["people"]
        if p["is_board_member"] and p["status"].startswith("Current")
        and p["person_id"] not in ("roxanne-austin", "dennis-woodside")
    ]
    exec_team = [
        p for p in d["people"]
        if p["group"] == "Executive Team" and p["status"].startswith("Current")
        and p["person_id"] != "dennis-woodside"
    ]
    directors = (
        [person_node(p, "Directors", 3, "Board director") for p in current_board]
        + [person_node(p, "Directors", 3, "C-suite / executive team") for p in exec_team]
    )

    investor_ids = [o for o in d["organisations"] if o["org_type"].startswith("Investor")]
    stakeholders = [
        org_node(o, sources.get(o["source_id"], ""), "Stakeholders", 4, "Investor")
        for o in investor_ids
    ]

    nodes = chairman + ceo + directors + stakeholders
    tiers_out = []
    for name, level in TIERS:
        members = [n for n in nodes if n["tier"] == name]
        tiers_out.append({
            "tier": name,
            "level": level,
            "count": len(members),
            "note": "" if members else EMPTY_TIER_NOTE,
            "members": members,
        })

    # Sanity checks requested by the brief: exactly one Chairman and one CEO.
    assert len([n for n in nodes if n["tier"] == "Chairman"]) == 1
    assert len([n for n in nodes if n["tier"] == "CEO"]) == 1

    d["org_chart"] = {
        "tiers": tiers_out,
        "rule": "Chairman -> CEO -> Directors -> Stakeholders -> Project Manager -> Manager -> TL -> Senior employees -> Junior employees",
        "note": (
            "Only one Chairman and one CEO appear. Directors include current board members and the "
            "executive team, as published on Freshworks' leadership page. Stakeholders are investors "
            "from Wikipedia."
        ),
    }
    return d


def main():
    d = json.loads(DATA_JSON.read_text(encoding="utf-8"))
    d = build(d)
    text = json.dumps(d, ensure_ascii=False, separators=(",", ":"))
    DATA_JSON.write_text(text, encoding="utf-8")
    DATA_JS.write_text("window.FW_DATA = " + text + ";\n", encoding="utf-8")
    counts = {t["tier"]: t["count"] for t in d["org_chart"]["tiers"]}
    print("org chart tiers:", counts)


if __name__ == "__main__":
    main()
