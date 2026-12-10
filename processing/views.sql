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

-- Revenue trend with margins
CREATE VIEW IF NOT EXISTS v_financial_trend AS
SELECT fiscal_year, ROUND(revenue / 1e6, 1) AS revenue_musd, ROUND(net_income / 1e6, 1) AS net_income_musd,
       gross_margin_pct, operating_margin_pct, revenue_growth_pct
FROM financials
ORDER BY fiscal_year;

-- Open data-quality items (conflicts, stale and missing records)
CREATE VIEW IF NOT EXISTS v_data_quality_summary AS
SELECT issue_type, severity, COUNT(*) AS items
FROM data_quality
GROUP BY issue_type, severity
ORDER BY items DESC;
