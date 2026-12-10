-- Analysis views created inside freshworks_intel.db (used for the dashboard and for SQL review).

-- Current leadership by designation category
CREATE VIEW IF NOT EXISTS v_leadership_by_category AS
SELECT role_category, COUNT(*) AS people
FROM people
WHERE status = 'Current (official page)'
GROUP BY role_category
ORDER BY people DESC;

-- Current leadership by business function
CREATE VIEW IF NOT EXISTS v_leadership_by_function AS
SELECT function, COUNT(*) AS people,
       SUM(is_executive) AS executives, SUM(is_board_member) AS board_members
FROM people
WHERE status = 'Current (official page)'
GROUP BY function
ORDER BY people DESC;

-- Offices by region and country
CREATE VIEW IF NOT EXISTS v_offices_by_region AS
SELECT region, country, COUNT(*) AS offices, MAX(is_hq) AS has_hq
FROM offices
GROUP BY region, country
ORDER BY region, offices DESC;

-- Organisations shared by two or more Freshworks leaders (talent network)
CREATE VIEW IF NOT EXISTS v_shared_organisations AS
SELECT o.name AS organisation, o.org_type, COUNT(DISTINCT r.source_id_node) AS freshworks_people,
       GROUP_CONCAT(DISTINCT p.name) AS people
FROM relationships r
JOIN organisations o ON o.org_id = r.target_id_node
JOIN people p ON p.person_id = r.source_id_node
WHERE r.source_type = 'Person'
GROUP BY o.org_id
HAVING COUNT(DISTINCT r.source_id_node) >= 2
ORDER BY freshworks_people DESC;

-- Top 10 prior employers across all Freshworks leaders
CREATE VIEW IF NOT EXISTS v_top_prior_employers AS
SELECT pe.organisation, COUNT(DISTINCT pe.person_id) AS executive_count,
       GROUP_CONCAT(DISTINCT p.name) AS executives
FROM person_experience pe
JOIN people p ON p.person_id = pe.person_id
WHERE pe.relation != 'Board seat'
GROUP BY pe.organisation
ORDER BY executive_count DESC, pe.organisation ASC
LIMIT 10;

-- Executive education institution distribution
CREATE VIEW IF NOT EXISTS v_education_distribution AS
SELECT institution, COUNT(DISTINCT person_id) AS people_count,
       GROUP_CONCAT(DISTINCT degree) AS degrees
FROM person_education
GROUP BY institution
ORDER BY people_count DESC, institution ASC;

-- Leadership profile completeness summary
CREATE VIEW IF NOT EXISTS v_profile_completeness AS
SELECT COUNT(*) AS total_people,
       SUM(CASE WHEN bio IS NOT NULL AND designation IS NOT NULL THEN 1 ELSE 0 END) AS complete_bios,
       SUM(CASE WHEN linkedin_url IS NOT NULL AND linkedin_url != '' THEN 1 ELSE 0 END) AS with_linkedin,
       ROUND(AVG(data_completeness_pct), 1) AS avg_completeness_pct
FROM people;

-- Revenue trend with margins
CREATE VIEW IF NOT EXISTS v_financial_trend AS
SELECT fiscal_year, ROUND(revenue / 1e6, 1) AS revenue_musd, ROUND(net_income / 1e6, 1) AS net_income_musd,
       gross_margin_pct, operating_margin_pct, net_margin_pct, revenue_growth_pct
FROM financials
ORDER BY fiscal_year;

-- Open data-quality items (conflicts, stale and missing records)
CREATE VIEW IF NOT EXISTS v_data_quality_summary AS
SELECT issue_type, severity, COUNT(*) AS items
FROM data_quality
GROUP BY issue_type, severity
ORDER BY items DESC;
