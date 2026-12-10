"""Run the full data pipeline end to end.

    python run_pipeline.py              scrape + APIs + clean + AI (cached) + verify + build
    python run_pipeline.py --offline    skip network collection; rebuild from data/raw
    python run_pipeline.py --live-ai    call the Claude API for any uncached AI item

Each stage prints what it collected; a run log is written to data/processed/pipeline_run.json.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path[:0] = [str(ROOT / "scraper"), str(ROOT / "processing")]

import ai_enrich, build_dataset, clean_people, verify_ai  # noqa: E402
import fetch_apis, scrape_company, scrape_leadership  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--offline", action="store_true", help="reuse data/raw instead of fetching")
    ap.add_argument("--live-ai", action="store_true", help="call the Claude API for uncached AI items")
    args = ap.parse_args()

    stages = []
    if not args.offline:
        stages += [("Scrape leadership page", scrape_leadership.run),
                   ("Scrape about + contact pages", scrape_company.run),
                   ("Public APIs (Wikipedia, Wikidata, SEC, Nominatim)", fetch_apis.run)]
    stages += [("Clean + de-duplicate people", clean_people.run),
               ("AI extraction (Claude)", lambda: ai_enrich.run("live" if args.live_ai else "cache")),
               ("Verify AI output against sources", verify_ai.run),
               ("Build database + exports", build_dataset.run)]

    log = {"started_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "offline": args.offline, "stages": []}
    for name, fn in stages:
        print(f"\n=== {name} ===")
        t0 = time.time()
        fn()
        log["stages"].append({"stage": name, "seconds": round(time.time() - t0, 2)})
    log["finished_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    (ROOT / "data" / "processed" / "pipeline_run.json").write_text(json.dumps(log, indent=2))
    print(f"\nDone in {sum(s['seconds'] for s in log['stages']):.1f}s. Outputs in data/processed/ and website/data/.")


if __name__ == "__main__":
    main()
