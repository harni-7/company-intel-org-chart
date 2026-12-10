"""Scrape company-level facts from freshworks.com.

- About page: tagline, headline KPIs (customers, countries), flagship products, social links
- Contact page: global office cards (city, address, phone, region tab)
- Footer (present on every page): product catalogue links
Output: data/raw/company_site.json
"""
from __future__ import annotations

import html as htmllib
import re

from bs4 import BeautifulSoup

from common import RAW, fetch, next_data, now_iso, save_raw, write_json

ABOUT = "https://www.freshworks.com/company/about/"
CONTACT = "https://www.freshworks.com/contact/"
SOCIAL = ("linkedin.com", "twitter.com", "x.com", "facebook.com", "instagram.com", "youtube.com")


def clean(text: str) -> str:
    text = re.sub(r"<br\s*/?>", "\n", text or "")
    text = htmllib.unescape(re.sub(r"<[^>]+>", "", text))
    return "\n".join(line.strip() for line in text.splitlines() if line.strip())


def walk(o):
    if isinstance(o, dict):
        yield o
        for v in o.values():
            yield from walk(v)
    elif isinstance(o, list):
        for v in o:
            yield from walk(v)


def scrape_about() -> dict:
    page = fetch(ABOUT, browser=True).text
    save_raw("about_page.html", page)
    soup = BeautifulSoup(page, "lxml")
    for s in soup(["script", "style", "noscript"]):
        s.decompose()
    text = re.sub(r"\s+", " ", soup.get_text(" "))

    headings = [h.get_text(" ", strip=True) for h in soup.find_all(["h1", "h2", "h3"])]
    # KPI phrases such as "74,000+ customers served in 120+ countries"
    kpis = []
    for m in re.finditer(r"(\d[\d,.]*\s?[KMB%+]*\+?)\s+([a-zA-Z][a-zA-Z ]{3,60}?)(?=\s\d|\*|\.|$)", text):
        val, label = m.group(1).strip(), m.group(2).strip()
        if any(w in label.lower() for w in ("customer", "countr", "hours", "faster", "employee", "resolution")):
            kpis.append({"value": val, "label": label})

    socials = sorted({a["href"] for a in soup.find_all("a", href=True) if any(s in a["href"] for s in SOCIAL)})

    # Footer product catalogue: the links listed under the "Products" heading
    products = []
    foot_head = next((h for h in soup.find_all(["h2", "h3"]) if h.get_text(strip=True) == "Products"), None)
    if foot_head:
        container = foot_head.find_parent(["div", "nav", "section"])
        for a in container.find_all("a", href=True) if container else []:
            label = a.get_text(" ", strip=True)
            if label and label not in {p["name"] for p in products}:
                products.append({"name": label, "url": a["href"] if a["href"].startswith("http")
                                 else "https://www.freshworks.com" + a["href"]})

    tagline = headings[0] if headings else None
    return {"tagline": tagline, "headings": headings, "kpis": kpis, "social_links": socials,
            "footer_products": products, "about_text": text[:6000], "source_url": ABOUT}


def scrape_offices() -> list[dict]:
    page = fetch(CONTACT, browser=True).text
    save_raw("contact_page.html", page)
    data = next_data(page)

    offices = []
    # Office cards are ComponentFeaturesCard objects named fw-contact-feature-card-<city>.
    # (The CMS does not tag them by region; processing derives region from country.)
    for o in walk(data):
        name = (o.get("internalName") or "").lower()
        if o.get("__typename") == "ComponentFeaturesCard" and "contact-feature-card" in name:
            heading = clean(o.get("heading", ""))
            lines = clean(o.get("subheading", "")).split("\n")
            phone = next((l for l in lines if re.match(r"^\+?\d[\d\s()-]{6,}$", l)), None)
            address = ", ".join(l.strip(" ,") for l in lines if l != phone)
            offices.append({"heading": heading, "address": address, "phone": phone,
                            "cms_id": name, "source_url": CONTACT})
    # de-duplicate (a card can appear under several region tabs)
    seen, unique = set(), []
    for o in offices:
        key = (o["heading"], o["address"])
        if key not in seen:
            seen.add(key)
            unique.append(o)
    return unique


def run() -> dict:
    about = scrape_about()
    offices = scrape_offices()
    out = {"scraped_at": now_iso(), "about": about, "offices": offices}
    write_json(RAW / "company_site.json", out)
    print(f"[company] {len(about['kpis'])} KPIs, {len(about['footer_products'])} footer products, "
          f"{len(about['social_links'])} social links, {len(offices)} offices")
    return out


if __name__ == "__main__":
    run()
