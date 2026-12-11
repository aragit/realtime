"""Tests for the Sakhad adapter that emits common schema records."""

import sys
from pathlib import Path

# Emit common schema records; adapter lives under src/drug_norm/adapters/
TEST_FILE = Path(__file__).resolve()
PROJECT_ROOT = TEST_FILE.parents[1]          # .../drug_dupp_02
SRC = PROJECT_ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from drug_norm.adapters.sakhad import load  # noqa: E402
from drug_norm.schema import coerce_record  # noqa: E402

# Fixture: tiny Excel file with 3 Sakhad-like rows under tests/fixtures/
FIXTURE = PROJECT_ROOT / "tests" / "fixtures" / "sakhad_fixture.xlsx"


def _load_from_fixture():
    return load(FIXTURE)


def test_raw_code_is_string():
    """raw_code must be a string, leading zeros preserved."""
    records = _load_from_fixture()
    for rec in records:
        assert isinstance(rec["raw_code"], str), f"raw_code is {type(rec.get('raw_code'))}"
        assert rec["raw_code"] != "", "raw_code must not be empty"


def test_source_is_sakhad():
    """Every record must have source=='sakhad'."""
    records = _load_from_fixture()
    for rec in records:
        assert rec["source"] == "sakhad", f"expected source='sakhad', got {rec['source']}"


def test_parent_code_is_string():
    """parent_code must be a string (empty string if none)."""
    records = _load_from_fixture()
    for rec in records:
        assert isinstance(rec["parent_code"], str), f"parent_code is {type(rec['parent_code'])}"


def test_leading_zero_preserved():
    """Codes with leading zeros must keep the zero."""
    records = _load_from_fixture()
    codes = [rec["raw_code"] for rec in records]
    assert "02510" in codes, "leading-zero code 02510 should be preserved"
    has_00270 = any(rec["parent_code"] == "00270" for rec in records)
    assert "00270" in codes or has_00270, "leading-zero parent code 00270 should be preserved"


def test_column_map_works():
    """The Persian header → internal key mapping must produce all required keys."""
    records = _load_from_fixture()
    for rec in records:
        for key in ["raw_code", "raw_name", "source"]:
            assert key in rec, f"missing key {key} in record"
        # optional keys should be present (may be empty string "")
        for key in ["parent_code", "parent_name", "form_code", "coverage_code",
                     "coverage_status"]:
            assert key in rec, f"missing key {key} in record"


def test_extra_is_dict():
    """extra must be a dict."""
    records = _load_from_fixture()
    for rec in records:
        assert isinstance(rec["extra"], dict), f"extra is {type(rec['extra'])}, value={rec['extra']}"
