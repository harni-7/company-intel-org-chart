# Data dictionary

All tables live in `data/processed/freshworks_intel.db` and as CSVs in `data/processed/csv/`.
`source_id` / `evidence_source` values refer to the `sources` table.

## company (1 row)
| Column | Description |
|---|---|
| company_id, name, legal_name | Identifiers (`legal_name` from SEC) |
| ticker, exchange, cik, sic_code, sic_description, state_of_incorporation, filer_category | SEC EDGAR profile |
| founded_year, founded_city, former_name, founders | AI-extracted from Wikipedia, verified |
| hq_city, hq_address, hq_phone | Contact page; cross-checked with the SEC business address |
| website, tagline | Official site |
| customers, countries_served | About-page KPIs |
| employees_approx, employees_as_of | Wikipedia infobox |
| industry, industry_tags, business_model, summary_short, summary_long | Infobox + AI profile (numbers verified) |
| latest_fiscal_year, latest_revenue_usd, latest_net_income_usd | SEC XBRL |
| ipo_prospectus_date | Filing date of the 424B4 prospectus (SEC) |
| office_count, data_as_of | Derived |

## people (21 rows)
| Column | Description |
|---|---|
| person_id | Normalised slug of the name (middle initials and nicknames removed); primary key |
| name | Display name |
| designation | Standardised designation (official card title for current people) |
| title_on_official_page | Raw title(s) on the leadership cards, joined with " / " |
| designation_acronyms | CEO, CFO, COO, CTO, CMO, CPO, CLO, CSO, CRO, CPTO (AI) |
| role_category | CEO · Founder · C-Suite Executive · Interim Executive · Board Chair · Independent Director (AI) |
| function | Business function (AI): Executive Leadership, Finance & Operations, Technology & Engineering, Product, Marketing, Sales & Revenue, People & HR, Legal & Compliance, Strategy & Corporate Development, Board Governance |
| seniority_tier | 1 = CEO / chair / founder, 2 = C-suite, 3 = director |
| group | Executive Team, Board of Directors, both, or not listed |
| is_executive, is_board_member, is_founder | Flags |
| status | `Current (official page)` or `Not currently listed` |
| joined_year, tenure_years | From the bio (AI, verified); tenure = current year − joined year |
| linkedin_url, photo_url | From the official bio and card |
| summary | AI 2-sentence summary (numbers verified) |
| bio | Cleaned official bio text |
| previous_companies_count, education_count, board_seats_count | Counts from the child tables |
| data_completeness_pct | % of key fields present (joining year not expected for directors) |
| source_id, source_url, scraped_at | Provenance |

## person_experience (83) / person_education (30)
`person_id`, `organisation`, `relation` (Previous / other employer · Board seat) — `person_id`, `institution`, `degree`.

## offices (12)
`office_id`, `city`, `label`, `country`, `country_code`, `region` (Americas / APAC / EMEA), `is_hq`, `address`,
`phone`, `latitude`, `longitude`, `source_id`.

## products (11)
`product_id`, `product`, `category` (IT Service Management · Customer Service · CRM & Sales · Marketing ·
Platform & AI), `audience`, `url`, `source_id`.

## financials (7)
`fiscal_year`, `revenue`, `gross_profit`, `operating_income`, `net_income`, `rd_expense`, `sales_marketing_expense`
(US$, full-year 10-K values; the most recently filed figure wins when a year is restated),
`gross_margin_pct`, `operating_margin_pct`, `net_margin_pct`, `revenue_growth_pct`, `source_id`.

## organisations (85)
`org_id`, `name`, `org_type` (Investor (type) · Acquired company · Comparable company · Former employer ·
Board affiliation), `source_id`, `linked_people` (number of Freshworks people connected).

## relationships (117)
Network edges: `source_id_node`, `source_type`, `target_id_node`, `target_type`, `relationship`
(Acquired · Invested in · Comparable to · Founded · Executive · Board member · Former / unlisted ·
Previously worked at · Board seat · Partner at investor), `year`, `detail`, `evidence_source`.

## timeline (22)
`year`, `month`, `category`, `description`, `source_id`.

## data_quality (25)
`issue_type` (Conflict · Stale record · Missing · Cross-check passed), `entity`, `field`, `detail`, `resolution`, `severity`.

## sources (8) · kpis (4) · social_links (4)
Provenance (name, URL, collection method, type), headline figures, official social profiles.

## Files outside the database
| File | Content |
|---|---|
| `data/processed/ai_verification_report.json` | Every AI fact checked, pass/fail per task |
| `data/processed/pipeline_run.json` | Stage timings of the last pipeline run |
| `data/raw/sources.jsonl` | Log of every HTTP request (URL, status, bytes, time) |
| `data/ai_cache/<task>/<hash>.json` | Prompt, model, response and provenance for every AI call |
