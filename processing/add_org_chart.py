"""Build the hierarchical org-chart tree and correct the chair record.

Reads/updates the dataset payload (used both by build_dataset.py and standalone):
1. Girish Mathrubootham is marked as a former Executive Chairman. Freshworks
   announced he stepped down as chairman effective 1 Dec 2025; Roxanne Austin
   became Chairperson.
2. An `org_chart` hierarchy is constructed strictly from verified people and
   stakeholders present in the dataset (no empty placeholder tiers or guessed
   names):
   - Chairman (1): Roxanne S. Austin
   - CEO (1): Dennis Woodside
   - Directors & Executive Leadership (14): Board Directors + C-Suite Executives
   - Stakeholders (4): Institutional Investors
   - Founders & Former / Unlisted Leadership (5): Founders & non-current profiles in CMS

The transformation is idempotent: running it twice yields the same output.
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA_JSON = ROOT / "website" / "data" / "data.json"
DATA_JS = ROOT / "website" / "data" / "data.js"

TIERS = [
    ("Chairman", 1),
    ("CEO", 2),
    ("Directors & Executive Leadership", 3),
    ("Stakeholders", 4),
    ("Founders & Former Leadership", 5),
]


def person_node(p: dict, tier: str, level: int, sub: str = "") -> dict:
    """Convert a person record into an org-chart tree node."""
    return {
        "tier": tier,
        "level": level,
        "sub": sub,
        "kind": "person",
        "id": p["person_id"],
        "name": p["name"],
        "designation": p["designation"],
        "role_category": p.get("role_category") or "",
        "function": p.get("function") or "",
        "photo_url": p.get("photo_url") or "",
        "linkedin_url": p.get("linkedin_url") or "",
        "source_url": p.get("source_url") or "",
    }


def org_node(o: dict, source_url: str, tier: str, level: int, sub: str = "") -> dict:
    """Convert an organisation record into an org-chart stakeholder node."""
    return {
        "tier": tier,
        "level": level,
        "sub": sub,
        "kind": "organisation",
        "id": o["org_id"],
        "name": o["name"],
        "designation": o["org_type"],
        "role_category": o["org_type"],
        "function": "Stakeholder",
        "photo_url": "",
        "linkedin_url": "",
        "source_url": source_url,
    }


def build(d: dict) -> dict:
    """Apply the chair correction and attach the populated `org_chart` tree."""
    people = {p["person_id"]: p for p in d["people"]}
    sources = {s["source_id"]: s.get("url", "") for s in d["sources"]}

    # 1. Chair correction (idempotent)
    g = people["girish-mathrubootham"]
    g["status"] = "Former (stepped down as Executive Chairman, effective 1 Dec 2025)"
    g["designation"] = "Founder; former Executive Chairman"
    g["is_board_member"] = False
    g["source_url"] = (
        g.get("source_url")
        or "https://www.outlookbusiness.com/news/freshworks-founder-girish-mathrubootham-to-step-down-as-executive-chairman-in-dec"
    )

    chair = people["roxanne-austin"]
    assert chair["designation"] == "Chairperson of the Board", chair["designation"]
    ceo_rec = people["dennis-woodside"]

    # 2. Hierarchical org tree built only from verified records in the dataset
    chairman = [person_node(chair, "Chairman", 1, "Board Chair")]
    ceo = [person_node(ceo_rec, "CEO", 2, "Chief Executive")]

    current_board = sorted(
        [
            p for p in d["people"]
            if p["is_board_member"]
            and p["status"].startswith("Current")
            and p["person_id"] not in ("roxanne-austin", "dennis-woodside")
        ],
        key=lambda p: p["name"],
    )
    exec_team = sorted(
        [
            p for p in d["people"]
            if p["is_executive"]
            and p["status"].startswith("Current")
            and p["person_id"] != "dennis-woodside"
        ],
        key=lambda p: p["name"],
    )
    directors_and_execs = (
        [person_node(p, "Directors & Executive Leadership", 3, "Board of Directors") for p in current_board]
        + [person_node(p, "Directors & Executive Leadership", 3, "Executive Team (C-Suite)") for p in exec_team]
    )

    investors = sorted(
        [o for o in d["organisations"] if o["org_type"].startswith("Investor")],
        key=lambda o: o["name"],
    )
    stakeholders = [
        org_node(o, sources.get(o["source_id"], ""), "Stakeholders", 4, "Institutional Investors")
        for o in investors
    ]

    listed_ids = {chair["person_id"], ceo_rec["person_id"]} | {p["person_id"] for p in current_board} | {p["person_id"] for p in exec_team}
    remaining = sorted(
        [p for p in d["people"] if p["person_id"] not in listed_ids],
        key=lambda p: (not p.get("is_founder", False), p["name"]),
    )
    founders_and_former = [
        person_node(
            p,
            "Founders & Former Leadership",
            5,
            "Founders" if p.get("is_founder") else "Former / Unlisted Leadership",
        )
        for p in remaining
    ]

    nodes = chairman + ceo + directors_and_execs + stakeholders + founders_and_former
    tiers_out = []
    for name, level in TIERS:
        members = [n for n in nodes if n["tier"] == name]
        tiers_out.append({
            "tier": name,
            "level": level,
            "count": len(members),
            "note": "",
            "members": members,
        })

    assert len([n for n in nodes if n["tier"] == "Chairman"]) == 1
    assert len([n for n in nodes if n["tier"] == "CEO"]) == 1
    assert all(t["count"] > 0 for t in tiers_out)

    d["org_chart"] = {
        "tiers": tiers_out,
        "rule": "Chairman → CEO → Directors & Executive Leadership → Stakeholders → Founders & Former Leadership",
        "note": (
            "Hierarchy built strictly from all 21 verified people and 4 institutional investors in the dataset: "
            "one Chairperson of the Board, one CEO, current Independent Directors and C-Suite Executive Team, "
            "Institutional Investors (Stakeholders), and Founders / Former Leadership. Non-executive staff "
            "(such as Project Managers, Managers, Team Leads, or Senior/Junior employees) are not listed on "
            "Freshworks' public sources and are not invented."
        ),
    }
    return d


def main() -> None:
    d = json.loads(DATA_JSON.read_text(encoding="utf-8"))
    d = build(d)
    text = json.dumps(d, ensure_ascii=False, separators=(",", ":"))
    DATA_JSON.write_text(text, encoding="utf-8")
    DATA_JS.write_text("window.FW_DATA = " + text + ";\n", encoding="utf-8")
    counts = {t["tier"]: t["count"] for t in d["org_chart"]["tiers"]}
    print("org chart tiers:", counts)


if __name__ == "__main__":
    main()
