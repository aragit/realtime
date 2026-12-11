"""Sakhad identity and emit invariants (parent_then_name mode)."""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
for path in (ROOT, ROOT / "src"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from drug_norm.sakhad_reseed import (  # noqa: E402
    build_sakhad_frames,
    build_sakhad_reseed,
    sakhad_identity_key,
)

FIXTURE = ROOT / "tests" / "fixtures" / "sakhad_fixture.xlsx"


def _record(code, name, parent="", parent_name="", coverage="1", coverage_status="covered"):
    return {
        "source": "sakhad",
        "raw_code": code,
        "raw_name": name,
        "parent_code": parent,
        "parent_name": parent_name,
        "form_code": "",
        "coverage_code": coverage,
        "coverage_status": coverage_status,
        "extra": {},
    }


def _canonical_for(result, code):
    mapping = result["mapping"]
    rows = mapping[mapping["drug_code"] == code]
    assert len(rows) == 1
    return rows["canonical_id"].item()


def test_parent_children_share_canonical_same_parent_form_strength():
    records = [
        _record("10001", "AMOXICILLIN 250 mg TABLET BRAND A", parent="00270"),
        _record("10002", "AMOXICILLIN 250 mg TABLET BRAND B", parent="00270"),
    ]
    result = build_sakhad_frames(records)
    assert _canonical_for(result, "10001") == _canonical_for(result, "10002")
    assert result["mapping"]["match_method"].eq("parent_then_name").all()
    assert result["master"]["cluster_size"].item() == 2


def test_self_parent_uses_name_form_key():
    records = [
        _record("10003", "IBUPROFEN 400 mg CAPSULE", parent="10003"),
        _record("10004", "IBUPROFEN 400 mg CAPSULE", parent=""),
        _record("10005", "IBUPROFEN 400 mg CAPSULE", parent="99999"),
    ]
    result = build_sakhad_frames(records)
    assert _canonical_for(result, "10003") == _canonical_for(result, "10004")
    assert _canonical_for(result, "10005") != _canonical_for(result, "10003")
    row = result["mapping"].set_index("drug_code")
    assert row.loc["10003", "match_method"] == "name_form"
    assert row.loc["10005", "match_method"] == "parent_then_name"


def test_leading_zero_code_remains_string():
    records = [_record("00270", "CHLORHEXIDINE 0.2% MOUTHWASH", parent="")]
    result = build_sakhad_frames(records)
    mapping = result["mapping"]
    assert mapping["drug_code"].dtype == object
    assert mapping["drug_code"].item() == "00270"
    assert sakhad_identity_key(records[0])[1].startswith("chlorhexidine")


def test_coverage_does_not_change_identity():
    records = [
        _record("10010", "PARACETAMOL 500 mg TABLET ORAL", coverage="1"),
        _record("10011", "PARACETAMOL 500 mg TABLET ORAL", coverage="2"),
    ]
    result = build_sakhad_frames(records)
    assert _canonical_for(result, "10010") == _canonical_for(result, "10011")


def test_different_strength_or_odt_does_not_merge():
    records = [
        _record("10020", "PARACETAMOL 500 mg TABLET ORAL"),
        _record("10021", "PARACETAMOL 250 mg TABLET ORAL"),
        _record("10022", "PARACETAMOL 500 mg ORALLY DISINTEGRATING TABLET ORAL"),
    ]
    result = build_sakhad_frames(records)
    ids = {_canonical_for(result, code) for code in ("10020", "10021", "10022")}
    assert len(ids) == 3


def test_cleaning_and_food_are_not_searchable():
    records = [
        _record("10030", "ANITAL FABRIC SOFTNER SOLUTION TOPICAL 1.5 L"),
        _record("10031", "HONEY 250 G"),
    ]
    result = build_sakhad_frames(records)
    mapping = result["mapping"]
    assert mapping["is_searchable"].eq("FALSE").all()
    assert set(mapping["category"]) == {"cleaning_product", "food"}
    assert set(result["oos"]["drug_code"]) == {"10030", "10031"}


def test_fixture_conservation_is_zero(tmp_path):
    result = build_sakhad_reseed(FIXTURE, out_dir=tmp_path)
    assert result["metrics"]["input_rows"] == 3
    assert result["metrics"]["mapping_rows"] == 3
    assert result["metrics"]["unique_codes"] == 3
    assert result["metrics"]["conservation_delta"] == 0
    assert result["metrics"]["unique_code_delta"] == 0
    assert result["metrics"]["mixed_category_canonicals"] == 0
    for name in ("mapping.csv", "master.csv", "variant.csv", "oos.csv", "report.md"):
        assert (tmp_path / name).exists()
    report = (tmp_path / "report.md").read_text(encoding="utf-8")
    assert "identity_mode: parent_then_name" in report
    assert "coverage_not_used_for_identity: true" in report
    assert "tamin out_v4 was not modified" in report


def test_duplicate_codes_fail_closed():
    records = [
        _record("10040", "PARACETAMOL 500 mg TABLET ORAL"),
        _record("10040", "PARACETAMOL 250 mg TABLET ORAL"),
    ]
    with pytest.raises(ValueError):
        build_sakhad_frames(records)
