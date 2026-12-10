"""Scrape the official Freshworks leadership page.

The page is a Next.js app; its CMS content (cards + bio pop-ups) is embedded as
JSON in __NEXT_DATA__, which is more reliable than parsing styled-component HTML.
Output: data/raw/leadership_people.json
"""
from __future__ import annotations

from common import RAW, fetch, next_data, now_iso, rich_links, rich_text, save_raw, write_json

URL = "https://www.freshworks.com/company/leadership/"


def image_url(media: dict | None) -> str | None:
    if not media:
        return None
    imgs = media.get("bynderImage") or []
    if imgs:
        thumbs = imgs[0].get("thumbnails", {})
        return thumbs.get("webimage") or imgs[0].get("original")
    return None


def run() -> dict:
    html = fetch(URL, browser=True).text
    save_raw("leadership_page.html", html)
    comps = next_data(html)["props"]["pageProps"]["pageProps"]["componentsCollection"]["items"]

    # Bio pop-ups live as separate components; cards reference them by modalId.
    modals = {c.get("internalName"): c for c in comps if c.get("__typename") == "ComponentStaticModalPopup"}
    used_modals: set[str] = set()

    people, grid_names = [], set()
    for comp in comps:
        if comp.get("__typename") != "ComponentCardGrid":
            continue
        name = comp.get("internalName", "")
        group = "Executive Team" if "executive" in name else "Board of Directors" if "director" in name else name
        for card in comp["cardsCollection"]["items"]:
            modal = None
            for cta in (card.get("ctaGroupCollection") or {}).get("items", []):
                mid = (cta.get("cta") or {}).get("modalId")
                modal = cta.get("modal") or modals.get(mid) or modal
                if mid:
                    used_modals.add(mid)
            if modal and modal.get("internalName"):
                used_modals.add(modal["internalName"])
            if not (modal or {}).get("body"):
                # fall back to a stand-alone pop-up with the same person's name
                modal = next((m for m in modals.values() if (m.get("heading") or "").strip() == card.get("heading", "").strip()
                              and m.get("body")), modal)
            body_json = (modal or {}).get("body", {}).get("json", {})
            links = rich_links(body_json)
            people.append({
                "name": card.get("heading", "").strip(),
                "title_raw": (card.get("body") or "").strip(),
                "group": group,
                "bio_raw": rich_text(body_json).strip() or None,
                "linkedin_url": next((l for l in links if "linkedin.com" in l), None),
                "other_links": [l for l in links if "linkedin.com" not in l],
                "photo_url": image_url(card.get("mediaReference")) or image_url((modal or {}).get("image")),
                "source": "freshworks.com/leadership (official)",
                "source_url": URL,
                "scraped_at": now_iso(),
            })
            grid_names.add(card.get("heading", "").strip())

    # Bio pop-ups that exist in the CMS but have no visible card: likely former
    # members. Kept separately so the processing step can flag them, not show them as current.
    unlisted = []
    for key, comp in modals.items():
        nm = (comp.get("heading") or "").strip()
        if key not in used_modals and nm and nm not in grid_names and nm not in {u["name"] for u in unlisted}:
            body_json = comp.get("body", {}).get("json", {})
            unlisted.append({"name": nm, "bio_raw": rich_text(body_json).strip(),
                             "linkedin_url": next((l for l in rich_links(body_json) if "linkedin" in l), None),
                             "photo_url": image_url(comp.get("image")), "source_url": URL, "note": "bio present in page CMS but no visible card"})

    out = {"source_url": URL, "scraped_at": now_iso(), "people": people, "unlisted_profiles": unlisted}
    write_json(RAW / "leadership_people.json", out)
    print(f"[leadership] {len(people)} people on page, {len(unlisted)} unlisted bio pop-ups")
    return out


if __name__ == "__main__":
    run()
