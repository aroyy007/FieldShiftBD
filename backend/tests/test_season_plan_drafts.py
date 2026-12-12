import json

from scripts import export_season_plan_drafts as drafts
from scripts.import_agricultural_knowledge import validate_dataset


def test_drafts_file_is_current_and_passes_the_importer_validation():
    assert drafts.OUTPUT.read_text(encoding="utf-8") == json.dumps(drafts.build_dataset(), ensure_ascii=False, indent=2) + "\n"
    assert len(validate_dataset(drafts.OUTPUT)) == 4


def test_drafts_can_never_be_read_as_approved_plan_knowledge():
    for record in drafts.build_dataset()["records"]:
        assert record["review_status"] == "in_review"
        assert record["category"] not in {"season_plan", "crop_calendar"}  # what create_season_plan reads
        assert record["content"]["growth_stages"] == []  # stages are not in the source
        assert record["content"]["stage_definition_required"] is True
