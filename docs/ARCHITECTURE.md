# Architecture — Freshworks Company Intelligence Platform

## System Overview

The platform follows a dual-mode architecture so the static dashboard runs directly on **GitHub Pages** while an optional **FastAPI** backend exposes live SQLite REST endpoints for local or separately hosted analytical queries.

```mermaid
flowchart TD
    S["Public Data Sources\n(freshworks.com · SEC EDGAR · Wikipedia · Wikidata · OpenStreetMap)"]
    C["Python Collection\n(requests · BeautifulSoup · Public APIs)"]
    P["Processing & AI Verification\n(Pandas · Deduplication · Claude · Pydantic · verify_ai)"]
    DB["SQLite Database\n(data/processed/freshworks_intel.db + 9 SQL Views)"]
    EXP["Static Exports\n(CSV · Excel · JSON · website/data/data.js)"]
    API["FastAPI Backend (Optional)\n(backend/main.py · /api/* · Swagger /docs)"]
    UI["Interactive Frontend\n(HTML · CSS · JS · Chart.js · Leaflet · vis-network)"]
    GHP["GitHub Pages\n(https://harni-7.github.io/company-intel-org-chart/)"]

    S --> C --> P --> DB
    P --> EXP --> UI --> GHP
    DB --> API --> UI
    EXP --> API
```

## Components

| Layer | Files | Purpose |
|---|---|---|
| Scrapers | `scraper/*.py` | Collects official Freshworks pages, Wikipedia/Wikidata, SEC EDGAR 10-K XBRL, and OpenStreetMap geocodes |
| Processing | `processing/*.py`, `processing/views.sql` | Cleans & deduplicates records, runs cached/live AI extraction, verifies facts against source text, builds SQLite + CSV + Excel + JSON + `org_chart` |
| Tests | `tests/test_verify.py`, `tests/test_pipeline.py`, `tests/test_dashboard.py` | Verifies AI grounding rules, org-chart invariants, SQL views, financial metrics, and analytical exports |
| Backend API | `backend/main.py` | Read-only FastAPI endpoints with CORS and parameterized SQLite queries |
| CI & Deployment | `.github/workflows/pages.yml`, `.github/workflows/pipeline.yml` | Deploys `website/` to GitHub Pages on push and validates pull requests and archives quality-gated live candidates and change reports |

## Running Locally

```bash
# 1. Rebuild dataset & SQLite DB from cached raw sources
python run_pipeline.py --offline

# 2. Run test suite
python tests/test_verify.py
python tests/test_pipeline.py

# 3. Serve static frontend
python -m http.server 8811 --directory website

# 4. (Optional) Start FastAPI backend
uvicorn backend.main:app --reload
```


The API hosts the bundle through `GET /api/dashboard` and exposes resource endpoints backed by read-only SQLite. A separate Python host should package `backend/` and the generated `data/processed/freshworks_intel.{db,json}` files, install `requirements.txt`, and serve `uvicorn backend.main:app --host 0.0.0.0 --port 8000` (or the port assigned by the host). Configure HTTPS for the endpoint when using the GitHub Pages frontend. The allowed browser origins are defined in `backend/main.py`.

The Employees tier combines two curated public inputs under `data/raw/`. `workforce.json` records the aggregate headcount from the FY2025 filing. `employee_spotlights.json` records dated public examples with individual source links. The organisation levels are display groups.
