"""Validate a candidate dashboard snapshot and report changes from the published data."""
import argparse
import json
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("candidate", type=Path)
    args = parser.parse_args()
    baseline, candidate = (json.loads(path.read_text()) for path in (args.baseline, args.candidate))

    def group_rows(snapshot, table, fields):
        result = {}
        for row in snapshot[table]:
            key = " / ".join(str(row[field]) for field in fields)
            values = {field: value for field, value in row.items() if field != "scraped_at"}
            result.setdefault(key, set()).add(json.dumps(values, sort_keys=True))
        return result

    report = {"generated_at": candidate["generated_at"], "changes": {}}
    for table, fields in {
        "people": ("person_id",),
        "offices": ("office_id",),
        "financials": ("fiscal_year",),
        "products": ("product",),
        "organisations": ("org_id",),
        "relationships": ("source_id_node", "relationship", "target_id_node"),
    }.items():
        previous = group_rows(baseline, table, fields)
        current = group_rows(candidate, table, fields)
        report["changes"][table] = {
            "added": sorted(current.keys() - previous.keys()),
            "removed": sorted(previous.keys() - current.keys()),
            "updated": sorted(key for key in previous.keys() & current.keys() if previous[key] != current[key]),
        }

    checks = candidate["quality_monitoring"]["checks"]
    report["failed_checks"] = [check for check in checks if check["status"] == "Fail"]
    if candidate["ai_verification"]["pass_rate"] < 0.99:
        report["failed_checks"].append({"check": "AI fact verification below 99%"})
    print(json.dumps(report, indent=2))
    return bool(report["failed_checks"])


if __name__ == "__main__":
    raise SystemExit(main())
