"""Pipeline, org-chart, financial-insights, quality-monitoring, and SQL view checks.

Run: python tests/test_pipeline.py
"""
import importlib.util
import json
import py_compile
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_JSON = ROOT / "website" / "data" / "data.json"
DB_PATH = ROOT / "data" / "processed" / "freshworks_intel.db"


def main() -> None:
    d = json.loads(DATA_JSON.read_text(encoding="utf-8"))

    # Org-chart invariants: 1 Chairman, 1 CEO, all 21 verified people, zero empty tiers
    tiers = d["org_chart"]["tiers"]
    tier_names = [t["tier"] for t in tiers]
    assert tier_names == [
        "Chairman",
        "CEO",
        "Directors & Executive Leadership",
        "Stakeholders",
        "Founders & Former Leadership",
    ], tier_names
    assert tiers[0]["count"] == 1 and tiers[0]["members"][0]["name"] == "Roxanne S. Austin"
    assert tiers[1]["count"] == 1 and tiers[1]["members"][0]["name"] == "Dennis Woodside"
    assert all(t["count"] > 0 for t in tiers), "No empty placeholder tiers allowed"
    person_nodes = [m for t in tiers for m in t["members"] if m["kind"] == "person"]
    assert len(person_nodes) == len(d["people"]) == 21
    assert sum(1 for m in person_nodes if m["linkedin_url"]) >= 17

    # Financial insights & quality monitoring
    assert d["financial_insights"]["cagr_pct"] > 0
    assert len(d["financial_insights"]["statements"]) >= 4
    qm = d["quality_monitoring"]
    assert qm["total_checks"] == len(qm["checks"]) >= 8
    assert 0 <= qm["score_pct"] <= 100
    assert qm["errors"] == 0

    # Analytical CSV & Excel exports exist
    for csv_name in ("executive_analysis.csv", "financial_analysis.csv", "top_organisations.csv"):
        assert (ROOT / "website" / "downloads" / "csv" / csv_name).is_file(), csv_name
    assert (ROOT / "website" / "downloads" / "executive_analysis.xlsx").is_file()

    # SQL views execute cleanly
    with sqlite3.connect(DB_PATH) as con:
        for view in (
            "v_leadership_by_category",
            "v_leadership_by_function",
            "v_offices_by_region",
            "v_shared_organisations",
            "v_top_prior_employers",
            "v_education_distribution",
            "v_profile_completeness",
            "v_financial_trend",
            "v_data_quality_summary",
        ):
            rows = con.execute(f"SELECT * FROM {view}").fetchall()
            assert len(rows) > 0, f"Empty SQL view: {view}"

    # FastAPI backend syntax & optional live TestClient verification
    backend_file = ROOT / "backend" / "main.py"
    py_compile.compile(str(backend_file), doraise=True)
    if importlib.util.find_spec("fastapi") and importlib.util.find_spec("httpx"):
        import sys
        sys.path.insert(0, str(ROOT))
        from fastapi.testclient import TestClient
        from backend.main import app

        client = TestClient(app)
        assert client.get("/").status_code == 200
        assert client.get("/api/people").json()["total"] == 21
        assert client.get("/api/people/dennis-woodside").status_code == 200
        assert client.get("/api/people/does-not-exist").status_code == 404
        assert client.get("/api/financials").json()["cagr_pct"] > 0
        assert len(client.get("/api/analytics/top-employers").json()) == 10

    print("pipeline & org_chart tests passed")


if __name__ == "__main__":
    main()
