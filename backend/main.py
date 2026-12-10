"""FastAPI REST API for the Freshworks Company Intelligence database.

Run locally:
    uvicorn backend.main:app --reload
Open Swagger UI:
    http://127.0.0.1:8000/docs
"""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "processed" / "freshworks_intel.db"
SNAPSHOT_PATH = DB_PATH.with_suffix(".json")

app = FastAPI(
    title="Freshworks Intelligence API",
    version="1.0.0",
    description="Read-only analytical REST API backed by freshworks_intel.db",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:8811",
        "http://127.0.0.1:8811",
        "https://harni-7.github.io",
    ],
    allow_methods=["GET"],
    allow_headers=["*"],
)


@contextmanager
def get_db() -> Iterator[sqlite3.Connection]:
    """Open a read-only SQLite connection anchored to the project database."""
    if not DB_PATH.is_file():
        raise HTTPException(status_code=503, detail="Database not built yet. Run run_pipeline.py --offline.")
    conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


def rows_to_dicts(rows: list[sqlite3.Row]) -> list[dict[str, Any]]:
    return [dict(r) for r in rows]


@app.get("/")
def home() -> dict[str, Any]:
    return {
        "message": "Freshworks Intelligence API",
        "docs": "/docs",
        "endpoints": [
            "/api/dashboard",
            "/api/company",
            "/api/people",
            "/api/people/{person_id}",
            "/api/financials",
            "/api/offices",
            "/api/organisations",
            "/api/relationships",
            "/api/analytics/top-employers",
            "/api/analytics/education",
            "/api/quality",
        ],
    }


@app.get("/api/dashboard", response_class=FileResponse)
def get_dashboard() -> FileResponse:
    """Serve the same complete public snapshot used by the static dashboard."""
    if not SNAPSHOT_PATH.is_file():
        raise HTTPException(status_code=503, detail="Build the dashboard snapshot first.")
    return FileResponse(SNAPSHOT_PATH, media_type="application/json")


@app.get("/api/company")
def get_company() -> dict[str, Any]:
    with get_db() as conn:
        row = conn.execute("SELECT * FROM company LIMIT 1").fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Company profile not found")
    return dict(row)


@app.get("/api/people")
def list_people(
    q: str | None = Query(default=None, description="Search by name, designation, or bio"),
    role_category: str | None = Query(default=None),
    function: str | None = Query(default=None),
    current_only: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    clauses: list[str] = []
    params: list[Any] = []
    if q:
        like = f"%{q.strip()}%"
        clauses.append("(name LIKE ? OR designation LIKE ? OR COALESCE(bio, '') LIKE ?)")
        params.extend([like, like, like])
    if role_category:
        clauses.append("role_category = ?")
        params.append(role_category)
    if function:
        clauses.append("function = ?")
        params.append(function)
    if current_only:
        clauses.append("status LIKE 'Current%'")

    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    with get_db() as conn:
        total = conn.execute(f"SELECT COUNT(*) FROM people {where}", params).fetchone()[0]
        rows = conn.execute(
            f"SELECT * FROM people {where} ORDER BY seniority_tier, name LIMIT ? OFFSET ?",
            [*params, limit, offset],
        ).fetchall()
    return {"total": total, "items": rows_to_dicts(rows)}


@app.get("/api/people/{person_id}")
def get_person(person_id: str) -> dict[str, Any]:
    with get_db() as conn:
        person = conn.execute("SELECT * FROM people WHERE person_id = ?", (person_id,)).fetchone()
        if not person:
            raise HTTPException(status_code=404, detail="Person not found")
        experience = conn.execute(
            "SELECT organisation, relation FROM person_experience WHERE person_id = ?", (person_id,)
        ).fetchall()
        education = conn.execute(
            "SELECT institution, degree FROM person_education WHERE person_id = ?", (person_id,)
        ).fetchall()
        relationships = conn.execute(
            "SELECT * FROM relationships WHERE source_id_node = ? OR target_id_node = ?",
            (person_id, person_id),
        ).fetchall()
    return {
        "person": dict(person),
        "experience": rows_to_dicts(experience),
        "education": rows_to_dicts(education),
        "relationships": rows_to_dicts(relationships),
    }


@app.get("/api/financials")
def get_financials() -> dict[str, Any]:
    with get_db() as conn:
        rows = conn.execute("SELECT * FROM financials ORDER BY fiscal_year").fetchall()
    items = rows_to_dicts(rows)
    cagr_pct = None
    if len(items) >= 2 and items[0]["revenue"] > 0:
        years = items[-1]["fiscal_year"] - items[0]["fiscal_year"]
        if years > 0:
            cagr_pct = round(((items[-1]["revenue"] / items[0]["revenue"]) ** (1 / years) - 1) * 100, 2)
    return {"cagr_pct": cagr_pct, "items": items}


@app.get("/api/offices")
def list_offices(
    region: str | None = Query(default=None),
    country: str | None = Query(default=None),
    hq_only: bool = Query(default=False),
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if region:
        clauses.append("region = ?")
        params.append(region)
    if country:
        clauses.append("country = ?")
        params.append(country)
    if hq_only:
        clauses.append("is_hq = 1")
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    with get_db() as conn:
        rows = conn.execute(f"SELECT * FROM offices {where} ORDER BY is_hq DESC, country, city", params).fetchall()
    return rows_to_dicts(rows)


@app.get("/api/organisations")
def list_organisations(org_type: str | None = Query(default=None)) -> list[dict[str, Any]]:
    with get_db() as conn:
        if org_type:
            rows = conn.execute(
                "SELECT * FROM organisations WHERE org_type = ? ORDER BY linked_people DESC, name", (org_type,)
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM organisations ORDER BY linked_people DESC, name").fetchall()
    return rows_to_dicts(rows)


@app.get("/api/relationships")
def list_relationships(relationship: str | None = Query(default=None)) -> list[dict[str, Any]]:
    with get_db() as conn:
        if relationship:
            rows = conn.execute("SELECT * FROM relationships WHERE relationship = ?", (relationship,)).fetchall()
        else:
            rows = conn.execute("SELECT * FROM relationships").fetchall()
    return rows_to_dicts(rows)


@app.get("/api/analytics/top-employers")
def top_employers() -> list[dict[str, Any]]:
    with get_db() as conn:
        rows = conn.execute("SELECT * FROM v_top_prior_employers").fetchall()
    return rows_to_dicts(rows)


@app.get("/api/analytics/education")
def education_distribution() -> list[dict[str, Any]]:
    with get_db() as conn:
        rows = conn.execute("SELECT * FROM v_education_distribution").fetchall()
    return rows_to_dicts(rows)


@app.get("/api/quality")
def data_quality() -> dict[str, Any]:
    with get_db() as conn:
        summary = conn.execute("SELECT * FROM v_data_quality_summary").fetchall()
        completeness = conn.execute("SELECT * FROM v_profile_completeness").fetchone()
        issues = conn.execute("SELECT * FROM data_quality").fetchall()
    return {
        "completeness": dict(completeness) if completeness else {},
        "summary": rows_to_dicts(summary),
        "issues": rows_to_dicts(issues),
    }
