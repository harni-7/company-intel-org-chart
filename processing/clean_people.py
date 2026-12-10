"""Step 1 of processing: deterministic cleaning + de-duplication of scraped people.

- strips link captions ("Linkedin bio") and whitespace noise from bios
- normalises names (removes nicknames in brackets, initials spacing) to build a person_id
- merges duplicates: the same person listed in several groups (e.g. CEO who is also a Director)
- keeps the CMS-only bios (no visible card) separately, flagged as `listing_status = not_listed`
Output: data/interim/people_clean.json
"""
from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw"
INTERIM = ROOT / "data" / "interim"


def normalise_name(name: str) -> str:
    name = unicodedata.normalize("NFKC", name)
    name = re.sub(r"\(.*?\)", "", name)          # "Johanna Jackman (JJ)" -> "Johanna Jackman"
    name = re.sub(r"\s+", " ", name).strip()
    return name


def person_id(name: str) -> str:
    base = normalise_name(name).lower()
    base = re.sub(r"\b[a-z]\.\s*", "", base)    # drop middle initials: "roxanne s. austin" -> "roxanne austin"
    return re.sub(r"[^a-z0-9]+", "-", base).strip("-")


def clean_bio(bio: str | None) -> str | None:
    if not bio:
        return None
    bio = re.sub(r"\n?\s*Linkedin bio\s*$", "", bio, flags=re.I)
    bio = bio.replace(" ", " ")
    bio = re.sub(r"[ \t]+", " ", bio)
    bio = re.sub(r"\n{2,}", "\n", bio).strip()
    return bio


def run() -> list[dict]:
    raw = json.loads((RAW / "leadership_people.json").read_text())
    merged: dict[str, dict] = {}
    duplicates_removed = 0

    for p in raw["people"]:
        pid = person_id(p["name"])
        rec = merged.get(pid)
        if rec is None:
            merged[pid] = {
                "person_id": pid,
                "name": normalise_name(p["name"]),
                "groups": [p["group"]],
                "titles_raw": [p["title_raw"]],
                "bio": clean_bio(p["bio_raw"]),
                "linkedin_url": p["linkedin_url"],
                "photo_url": p["photo_url"],
                "listing_status": "listed",
                "source_urls": [p["source_url"]],
                "scraped_at": p["scraped_at"],
            }
        else:  # duplicate card for the same person (e.g. exec team + board)
            duplicates_removed += 1
            rec["groups"].append(p["group"])
            rec["titles_raw"].append(p["title_raw"])
            rec["linkedin_url"] = rec["linkedin_url"] or p["linkedin_url"]
            rec["bio"] = rec["bio"] or clean_bio(p["bio_raw"])

    for u in raw["unlisted_profiles"]:
        pid = person_id(u["name"])
        if pid in merged:
            continue
        merged[pid] = {
            "person_id": pid, "name": normalise_name(u["name"]), "groups": [], "titles_raw": [],
            "bio": clean_bio(u["bio_raw"]), "linkedin_url": u["linkedin_url"], "photo_url": u.get("photo_url"),
            "listing_status": "not_listed", "source_urls": [u["source_url"]], "scraped_at": raw["scraped_at"],
            "note": u["note"],
        }

    people = list(merged.values())
    INTERIM.mkdir(parents=True, exist_ok=True)
    (INTERIM / "people_clean.json").write_text(json.dumps(people, indent=2, ensure_ascii=False))
    print(f"[clean] {len(raw['people'])} cards + {len(raw['unlisted_profiles'])} unlisted bios -> "
          f"{len(people)} unique people ({duplicates_removed} duplicate cards merged)")
    return people


if __name__ == "__main__":
    run()
