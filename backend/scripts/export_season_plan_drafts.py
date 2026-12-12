"""Export BRRI calendar references as ``season_plan_draft`` records for agronomist review.

    python -m scripts.export_season_plan_drafts            # rewrite the draft file
    python -m scripts.export_season_plan_drafts --check    # fail if the file is stale

Nothing here is approved knowledge. Records use the category ``season_plan_draft``,
which the season-plan service never reads (it reads ``season_plan`` and
``crop_calendar``), and they stay ``in_review``. Growth-stage names and day
boundaries are NOT in the BRRI source, so ``growth_stages`` is left empty: a
reviewing agronomist must supply them, bind the crop/variety ids and re-categorise
the row to ``season_plan`` before the app can create a plan from it.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parents[1]
SOURCE = BACKEND_DIR / "app" / "data" / "m2_knowledge_sources" / "brri_crop_calendar_references.json"
OUTPUT = BACKEND_DIR / "app" / "data" / "season_plan_drafts_brri.json"

REVIEW_REQUIREMENTS = [
    "An agronomist defines growth stages (name, sequence, start_day, end_day); the BRRI source does not.",
    "Bind crop_id and crop_variety_id (generated when reference data is imported).",
    "Confirm the planting and harvest windows against the BRRI page; accessed dates are recorded below.",
    "Confirm no alternative weed-control option becomes a mandatory task (see each care_reference condition).",
    "Re-categorise from season_plan_draft to season_plan and record reviewed_by and reviewed_at.",
]


def build_records(catalog: dict[str, Any]) -> list[dict[str, Any]]:
    records = []
    for profile in catalog["profiles"]:
        source = profile["source"]
        events = {
            key: profile.get(key)
            for key in ("seedbed_window", "transplanting_window", "seedling_age_days",
                        "harvest_window", "reported_life_duration_days", "duration_reference_event")
        }
        title = f"{profile['variety_name']} ({profile['season_code'].title()}) season-plan draft"
        records.append({
            "key": f"brri-season-plan-draft-{profile['profile_id']}",
            "category": "season_plan_draft",
            "region_code": "BD",
            "crop_id": None,
            "crop_variety_id": None,
            "source_name": source["name"],
            "source_reference": source["url"],
            "effective_from": None,
            "effective_to": None,
            "review_status": "in_review",
            "content": {
                "knowledge_type": "season_plan_draft",
                "farmer_facing": False,
                "language": "en",
                "title": title,
                "crop_name": "Rice",
                "variety_name": profile["variety_name"],
                "season_code": profile["season_code"],
                "published_scope_en": profile["scope"]["published_scope_en"],
                "source_events": events,
                "care_references": profile.get("care_references", []),
                "excluded_ambiguities": profile.get("excluded_ambiguities", []),
                "growth_stages": [],
                "stage_definition_required": True,
                "review_requirements": REVIEW_REQUIREMENTS,
                "source_claims": [{
                    "claim": "Published windows, seedling age, duration and care timing for this variety.",
                    "evidence": [{"url": source["url"], "accessed_on": source["accessed_on"]}],
                }],
            },
        })
    return records


def build_dataset() -> dict[str, Any]:
    catalog = json.loads(SOURCE.read_text(encoding="utf-8"))
    return {
        "schema_version": 1,
        "description": (
            "Season-plan DRAFTS derived from BRRI Rice Profile references. Not approved, not read by "
            "the season-plan service, and missing growth stages by design. See "
            "scripts/export_season_plan_drafts.py for the review steps."
        ),
        "default_review_status": "in_review",
        "records": build_records(catalog),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="fail if the output file is out of date")
    args = parser.parse_args()
    text = json.dumps(build_dataset(), ensure_ascii=False, indent=2) + "\n"
    if args.check:
        if not OUTPUT.exists() or OUTPUT.read_text(encoding="utf-8") != text:
            print(f"{OUTPUT} is stale; run python -m scripts.export_season_plan_drafts", file=sys.stderr)
            return 1
        print("season-plan drafts are up to date")
        return 0
    OUTPUT.write_text(text, encoding="utf-8")
    print(f"wrote {len(build_dataset()['records'])} draft records to {OUTPUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
