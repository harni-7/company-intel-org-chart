"""Step 2 of processing: AI extraction, categorisation and summarisation with Claude.

Three structured-output tasks (schemas below are enforced by the API and re-validated with Pydantic):
  1. person_profile   - one call per person: standard designation, role category, function,
                        seniority tier, joining year, previous employers, education, board seats, summary
  2. web_entities     - unstructured Wikipedia article -> founders, acquisitions, investors,
                        leadership events, product launches, competitors
  3. company_profile  - about-page text + infobox + product list -> summary, product categories

Every response is cached in data/ai_cache/<task>/<input-hash>.json, so the pipeline is
reproducible and re-runs cost nothing. Modes:
  python ai_enrich.py            replay from cache; fail loudly if a cached answer is missing
  python ai_enrich.py --live     call the Claude API for anything not cached (needs `ant auth login`
                                 or ANTHROPIC_API_KEY)
  python ai_enrich.py --export   write the pending prompts to data/ai_cache/_pending/ for review
The AI never sees the internet here: it only sees text we scraped, and verify_ai.py checks
every extracted fact against that text afterwards.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal, Optional

from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parent.parent
RAW, INTERIM, CACHE = ROOT / "data" / "raw", ROOT / "data" / "interim", ROOT / "data" / "ai_cache"
MODEL = "claude-opus-5-5"

SYSTEM = (
    "You are a data-extraction assistant for a company-intelligence dataset. "
    "Use ONLY the text provided in the user message. Never add facts from memory. "
    "If a field is not stated in the text, return null or an empty list. "
    "Copy organisation and institution names exactly as they are written in the text."
)


# ------------------------------------------------------------------ schemas
Function = Literal["Executive Leadership", "Finance & Operations", "Technology & Engineering", "Product",
                   "Marketing", "Sales & Revenue", "People & HR", "Legal & Compliance",
                   "Strategy & Corporate Development", "Board Governance"]
RoleCategory = Literal["CEO", "Founder", "C-Suite Executive", "Interim Executive", "Board Chair",
                       "Independent Director", "Executive Director"]


class Education(BaseModel):
    institution: str
    degree: Optional[str] = None


class PersonProfile(BaseModel):
    standard_designation: str = Field(description="Designation as stated, expanded (e.g. 'Chief Financial Officer')")
    designation_acronyms: list[str] = Field(description="CEO, CFO, COO, CTO, CMO, CPO, CLO, CSO, CRO ... that apply")
    role_category: RoleCategory
    function: Function
    seniority_tier: int = Field(ge=1, le=3, description="1 = CEO/Founder/Chair, 2 = C-suite, 3 = director")
    joined_freshworks_year: Optional[int] = None
    previous_companies: list[str] = Field(description="Employers before Freshworks, as written")
    education: list[Education]
    other_board_seats: list[str] = Field(description="Current or past boards outside Freshworks, as written")
    bio_claimed_title: Optional[str] = Field(None, description="Freshworks title the bio text itself states")
    summary: str = Field(description="Two sentences, max 45 words, factual, from the text only")


class Acquisition(BaseModel):
    company: str
    year: Optional[int] = None
    description: Optional[str] = None
    deal_value: Optional[str] = None


class Investor(BaseModel):
    name: str
    investor_type: Literal["Venture Capital", "Corporate VC", "Growth Equity / Hedge Fund", "Other"]


class Event(BaseModel):
    year: int
    month: Optional[str] = None
    category: Literal["Founding", "Funding", "Acquisition", "Product Launch", "Leadership", "Rebrand",
                      "Headquarters", "Legal", "Financial", "IPO"]
    description: str


class WebEntities(BaseModel):
    founders: list[str]
    founded_year: Optional[int]
    founded_city: Optional[str]
    former_names: list[str]
    acquisitions: list[Acquisition]
    investors: list[Investor]
    competitors: list[str]
    timeline: list[Event]


class ProductCategory(BaseModel):
    product: str
    category: Literal["IT Service Management", "Customer Service", "CRM & Sales", "Marketing",
                      "Platform & AI", "Other"]
    audience: Optional[str] = None


class CompanyProfile(BaseModel):
    summary_short: str = Field(description="One sentence, max 30 words")
    summary_long: str = Field(description="One paragraph, max 110 words, facts from the text only")
    business_model: str
    industry_tags: list[str]
    product_categories: list[ProductCategory]


# ------------------------------------------------------------------ prompts
def person_prompt(p: dict) -> str:
    return (f"Extract a structured profile for this person.\n\nName: {p['name']}\n"
            f"Titles shown on the official leadership page: {'; '.join(p['titles_raw']) or 'none (bio has no visible card)'}\n"
            f"Groups: {'; '.join(p['groups']) or 'none'}\n\nOfficial bio text:\n{p['bio'] or '(no bio)'}")


def entities_prompt(wiki: dict) -> str:
    return ("Extract founders, founding year/city, former company names, acquisitions, investors, competitors "
            "(the 'See also' list names comparable companies) and a dated timeline of events from this Wikipedia "
            f"article about Freshworks.\n\nInfobox:\n{json.dumps(wiki['infobox'], indent=1)}\n\n"
            f"Article text:\n{wiki['article_text']}")


def company_prompt(site: dict, wiki: dict) -> str:
    a = site["about"]
    return ("Write a company profile for Freshworks and categorise each product.\n\n"
            f"Tagline: {a['tagline']}\nSection headings: {'; '.join(a['headings'][:15])}\n"
            f"Headline figures: {json.dumps(a['kpis'])}\n"
            f"Products listed on the website: {', '.join(p['name'] for p in a['footer_products'] if p['name'] != 'What’s New')}\n"
            f"Wikipedia infobox: {json.dumps({k: wiki['infobox'].get(k) for k in ('industry', 'products', 'services', 'founded', 'hq_location', 'num_employees', 'revenue', 'traded_as')})}")


# ------------------------------------------------------------------ cache + API
def key_for(task: str, prompt: str, schema: type[BaseModel]) -> str:
    blob = json.dumps({"task": task, "model": MODEL, "system": SYSTEM, "prompt": prompt,
                       "schema": schema.model_json_schema()}, sort_keys=True)
    return hashlib.sha256(blob.encode()).hexdigest()[:16]


def call_claude(prompt: str, schema: type[BaseModel]) -> tuple[dict, str]:
    import anthropic
    client = anthropic.Anthropic()
    try:
        resp = client.messages.parse(model=MODEL, max_tokens=16000, system=SYSTEM,
                                     output_config={"effort": "medium"},
                                     messages=[{"role": "user", "content": prompt}], output_format=schema)
    except anthropic.AuthenticationError:
        sys.exit("Claude API: no valid credentials. Run `ant auth login` or set ANTHROPIC_API_KEY.")
    except anthropic.RateLimitError:
        sys.exit("Claude API: rate limited after retries; try again later.")
    except anthropic.APIStatusError as e:
        sys.exit(f"Claude API error {e.status_code}: {e.message}")
    except anthropic.APIConnectionError:
        sys.exit("Claude API: network error.")
    if resp.stop_reason == "refusal":
        raise RuntimeError("Model declined the request")
    return resp.parsed_output.model_dump(), resp._request_id or ""


def run_task(task: str, item_id: str, prompt: str, schema: type[BaseModel], mode: str) -> dict | None:
    key = key_for(task, prompt, schema)
    path = CACHE / task / f"{key}.json"
    if path.exists():
        cached = json.loads(path.read_text())
        return schema.model_validate(cached["response"]).model_dump()   # re-validate cached answer
    if mode == "export":
        pend = CACHE / "_pending" / f"{task}__{key}.json"
        pend.parent.mkdir(parents=True, exist_ok=True)
        pend.write_text(json.dumps({"task": task, "item_id": item_id, "key": key, "model": MODEL, "system": SYSTEM,
                                    "prompt": prompt, "schema": schema.model_json_schema()}, indent=1, ensure_ascii=False))
        return None
    if mode != "live":
        sys.exit(f"[ai] no cached answer for {task}/{item_id} (key {key}). Re-run with --live or --export.")
    data, request_id = call_claude(prompt, schema)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"task": task, "item_id": item_id, "key": key, "model": MODEL,
                                "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                "generated_via": "Claude API (anthropic SDK, structured outputs)",
                                "request_id": request_id, "prompt": prompt, "response": data},
                               indent=1, ensure_ascii=False))
    return data


def run(mode: str = "cache") -> dict:
    people = json.loads((INTERIM / "people_clean.json").read_text())
    wiki = json.loads((RAW / "wikipedia.json").read_text())
    site = json.loads((RAW / "company_site.json").read_text())

    out = {"model": MODEL, "people": {}, "entities": None, "company": None}
    for p in people:
        out["people"][p["person_id"]] = run_task("person_profile", p["person_id"], person_prompt(p), PersonProfile, mode)
    out["entities"] = run_task("web_entities", "freshworks", entities_prompt(wiki), WebEntities, mode)
    out["company"] = run_task("company_profile", "freshworks", company_prompt(site, wiki), CompanyProfile, mode)

    if mode == "export":
        print(f"[ai] prompts written to {CACHE / '_pending'}")
        return out
    (INTERIM / "ai_output.json").write_text(json.dumps(out, indent=2, ensure_ascii=False))
    print(f"[ai] {len(out['people'])} person profiles, {len(out['entities']['acquisitions'])} acquisitions, "
          f"{len(out['entities']['investors'])} investors, {len(out['company']['product_categories'])} products categorised")
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--live", action="store_true", help="call the Claude API for uncached items")
    g.add_argument("--export", action="store_true", help="write pending prompts instead of calling the API")
    args = ap.parse_args()
    run("live" if args.live else "export" if args.export else "cache")
