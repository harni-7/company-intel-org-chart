# Freshworks Company Intelligence

This is my submission for the Stage-X Space Data Analyst assessment. The task was to pick a real
company, collect information about it from the web, clean it, store it in a database and show it
on a dashboard website. I picked **Freshworks** (Nasdaq: FRSH).

**Live website:** https://harni-7.github.io/company-intel-org-chart/

![Dashboard home page](docs/screenshots/01_home.png)

## What the website shows

- Company overview: profile, quick facts, headline KPIs (including YoY growth, net profit & margin), products, and Revenue vs. Net Income / Revenue Growth charts
- Leadership: all executives and board members with photos, titles, LinkedIn links, filters by designation/prior company/education, career movement view, and side-by-side executive comparison.
- Org chart: six levels ending in Employees. The final level combines SEC-reported FY2025 headcount with dated, company-published employee spotlights. Leadership cards open detailed profiles.
- Charts on the leadership team (roles, joining years, education, companies they worked at before)
- A network graph connecting people, investors, acquisitions and companies they share, with organisation search, relationship-type filters, and a SQL-ranked Top 10 prior employers table
- A map of the 12 offices with region, country, office-type, and city search filters that update the map and charts
- Revenue, net profit, margins, YoY growth, 6-year CAGR, and automated financial insights, a fiscal-year range filter, and annual revenue drill-down
- A timeline of company events
- Automated data quality monitoring (quality score, validated profiles, source freshness, and conflict/missing-field log)
- Download links for the full dataset, analytical CSVs, and printable PDF brief

## How I collected the data

| Source | How | What I got |
|---|---|---|
| freshworks.com leadership page | requests + BeautifulSoup | names, titles, photos, bios, LinkedIn links |
| freshworks.com about and contact pages | requests + BeautifulSoup | company numbers, products, office addresses |
| Wikipedia | MediaWiki API | founders, history, acquisitions, investors |
| Wikidata | Wikidata API | basic company identifiers |
| SEC EDGAR | data.sec.gov API and FY2025 Form 10-K | annual financials and FY2025 employee headcount |
| Freshworks employee spotlights | Curated articles | Names and roles as of the publication date |
| OpenStreetMap | Nominatim API | map coordinates for each office |

The leadership page was the hardest part. It is built with Next.js, so the normal HTML has
random class names, and the bios only appear in pop-ups. My first scraper found only 1 bio out of 17.
Then I noticed the page keeps all its content as JSON inside a `__NEXT_DATA__` script tag, so I read
that instead and matched each card to its pop-up. After that I got all 17.

I did not scrape LinkedIn because their terms don't allow it. The LinkedIn links come from the bios
on Freshworks' own website.

The scrapers wait between requests and save every raw response in `data/raw/` so the data can be
rebuilt without going online again.

## Where I used AI

I used Claude (Anthropic) to read each leader's bio and pull out structured fields: their role
category, department, joining year, previous companies, education and outside board seats. I also
used it to extract founders, acquisitions and investors from the Wikipedia article and to write
short summaries.

AI can make things up, so I wrote a checker (`processing/verify_ai.py`). It confirms that every
company name, school, year and number the AI returned actually appears in the original text, and
drops anything that doesn't. All 199 extracted facts passed. `tests/test_verify.py` checks that fake
facts get rejected.

I didn't have an API key on my machine. The saved AI answers in `data/ai_cache/` were generated with
Claude inside Claude Code using the same prompts the script sends. Running
`python run_pipeline.py --live-ai` calls the API directly. I also used Claude Code as a coding
assistant while building this project.

## Database

Everything goes into a SQLite database, `data/processed/freshworks_intel.db`. The same tables are
also exported as CSV, Excel and JSON.

| Table | Rows |
|---|---|
| people | 21 |
| person_experience | 83 |
| person_education | 30 |
| offices | 12 |
| products | 11 |
| financials | 7 |
| organisations | 85 |
| relationships | 117 |
| timeline | 22 |
| data_quality | 25 |

Column details are in [docs/DATA_DICTIONARY.md](docs/DATA_DICTIONARY.md).

## Interesting things I found

- Revenue grew from $172.4M (FY2019) to $838.8M (FY2025), about 30% a year, and FY2025 was the first
  year with a profit ($183.7M).
- The executive team is quite new: 4 of the 6 executives whose bios mention a joining year joined in
  2024 or later, and revenue is currently led by an interim officer.
- Several leaders have worked at the same companies before: CrowdStrike and SAP (3 people each),
  then Adobe, Dropbox, Salesforce and ServiceNow (2 each).
- One board member, Sameer Gandhi, is a partner at Accel, one of Freshworks' early investors.
- The sources don't always agree. Wikipedia still lists the founder as executive chairman and names a
  revenue chief who is no longer on the official page. One old bio says 67,000 customers while the
  website now says 74,000+. I logged these in the data quality table instead of picking one silently.

## Problems I ran into

- **Bios hidden in pop-ups:** solved by reading the `__NEXT_DATA__` JSON (explained above).
- **Board members had no photo on their cards:** the photos were inside the pop-ups, so I took them
  from there.
- **The CEO was listed twice** (as an executive and as a board member): I merged duplicates by name.
- **Wikidata had very little data** about Freshworks: I filled the gaps from Wikipedia and the SEC.
- **Office addresses geocoded with non-English country names:** fixed by asking the API for English.
- **Years showed up as 2015.0 in the exports:** fixed the column types.
- **My first map tile provider started asking for an API key:** I switched to OpenStreetMap tiles.

## How to run it

```bash
python -m venv .venv
source .venv/bin/activate          # on Windows: .venv\Scripts\activate
pip install -r requirements.txt

python run_pipeline.py             # scrape, process and build everything (takes about 90 seconds)
python run_pipeline.py --offline   # rebuild from the saved raw data without internet
python tests/test_verify.py
python tests/test_pipeline.py
python -m playwright install chromium
python tests/test_dashboard.py

python -m http.server 8811 --directory website    # then open http://localhost:8811
```

## Backend and scheduled updates

Run `uvicorn backend.main:app --host 127.0.0.1 --port 8000` with the project's installed dependencies. Swagger UI is at `http://127.0.0.1:8000/docs`. To use the API in the dashboard, set the `dashboard-api-url` meta tag in `website/index.html` to the full `/api/dashboard` URL. The dashboard falls back to the bundled snapshot if the API is unavailable.

GitHub Actions validates the offline build on pull requests. Each weekly scheduled run also attempts live collection with cached AI responses, checks data quality, and retains a change report and validated website candidate as Actions artifacts. Publishing a candidate requires reviewing and merging its generated dataset. GitHub Pages serves the frontend, and a separately hosted Python process can serve the API. Keep the generated SQLite and JSON snapshot together when deploying the API.

See [the architecture diagram and run commands](docs/ARCHITECTURE.md).

## Folders

```
scraper/        scripts that collect the data
processing/     cleaning, AI extraction, checking and building the database
data/raw/       saved responses from every source
data/ai_cache/  saved AI requests and answers
data/processed/ the final database and exports
website/        the dashboard website (HTML, CSS, JavaScript)
docs/           data dictionary and screenshots
tests/          AI verification, pipeline, API and dashboard checks
```

**Tools used:** Python (requests, BeautifulSoup, pandas, pydantic, anthropic), SQLite, HTML/CSS/JavaScript,
Chart.js, vis-network, Leaflet with OpenStreetMap, Playwright for screenshots, GitHub Pages for hosting.

---

Made by Harini D. All data comes from public sources (Freshworks website, Wikipedia, Wikidata,
SEC EDGAR, OpenStreetMap). This is a student project and is not connected to Freshworks Inc.
