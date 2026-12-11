"""Sakhad evaluation invariants (drug_code column, 30140-row contract)."""

import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
for path in (ROOT, ROOT / "src", ROOT / "scripts"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import evaluate_v4  # noqa: E402
from drug_eval.invariants import (  # noqa: E402
    SAKHAD_REPORT_FLAG,
    SAKHAD_TOTAL_ROWS,
    SOURCE_CONFIG,
    evaluate_frames,
    evaluate_out_dir,
)

MAPPING_COLUMNS = [
    "source",
    "drug_code",
    "raw_name",
    "parent_code",
    "parent_name",
    "canonical_id",
    "category",
    "is_searchable",
    "match_method",
    "match_confidence",
    "form_qualifiers",
    "parent_concept_id",
    "coverage_code",
    "coverage_status",
]
MASTER_COLUMNS = ["canonical_id", "preferred_name", "category", "is_searchable",
                  "cluster_size", "parent_concept_id", "form_qualifiers", "strength"]


def _mapping(rows):
    return pd.DataFrame(rows, columns=MAPPING_COLUMNS)


def _master(rows):
    return pd.DataFrame(rows, columns=MASTER_COLUMNS)


def _row(code, canonical, category="drug", searchable="TRUE",
         name="PARACETAMOL 500 mg TABLET ORAL", parent=""):
    return {
        "source": "sakhad",
        "drug_code": code,
        "raw_name": name,
        "parent_code": parent,
        "parent_name": "",
        "canonical_id": canonical,
        "category": category,
        "is_searchable": searchable,
        "match_method": "name_form",
        "match_confidence": "0.90",
        "form_qualifiers": "",
        "parent_concept_id": "",
        "coverage_code": "1",
        "coverage_status": "covered",
    }


def _master_row(canonical, size, category="drug", searchable="TRUE"):
    return {
        "canonical_id": canonical,
        "preferred_name": "PARACETAMOL 500 mg TABLET ORAL",
        "category": category,
        "is_searchable": searchable,
        "cluster_size": size,
        "parent_concept_id": "",
        "form_qualifiers": "",
        "strength": "500mg",
    }


def _evaluate(mapping, master, expected_total=2, report_text=SAKHAD_REPORT_FLAG):
    return evaluate_frames(
        mapping,
        master,
        report_text=report_text,
        expected_total=expected_total,
        code_column="drug_code",
        report_flags=(SAKHAD_REPORT_FLAG,),
        padding_samples=("00072",),
    )


def test_sakhad_source_contract_is_30140_and_drug_code():
    config = SOURCE_CONFIG["sakhad"]
    assert SAKHAD_TOTAL_ROWS == 30140
    assert config["expected_total"] == 30140
    assert config["code_column"] == "drug_code"
    assert SAKHAD_REPORT_FLAG == "coverage_not_used_for_identity: true"


def test_clean_fixture_passes_and_keeps_leading_zero():
    mapping = _mapping([_row("00072", "S4_000001"), _row("12345", "S4_000001")])
    master = _master([_master_row("S4_000001", 2)])
    assert "tamin_wsSrvCode" not in mapping
    result = _evaluate(mapping, master)
    assert result["passed"], result["failed"]
    assert result["metrics"]["unique_source_codes"] == 2
    assert result["metrics"]["padding_samples_present"]["00072"] is True


def test_lost_leading_zero_fails():
    mapping = _mapping([_row("72", "S4_000001"), _row("12345", "S4_000001")])
    master = _master([_master_row("S4_000001", 2)])
    result = _evaluate(mapping, master)
    assert not result["passed"]
    assert any("lost its leading zero" in failure for failure in result["failed"])


def test_mixed_category_fails():
    mapping = _mapping(
        [
            _row("00072", "S4_000001", category="drug"),
            _row("12345", "S4_000001", category="supplement"),
        ]
    )
    master = _master([_master_row("S4_000001", 2)])
    result = _evaluate(mapping, master)
    assert not result["passed"]
    assert any("mixed-category" in failure for failure in result["failed"])


def test_searchable_cleaning_product_fails():
    mapping = _mapping(
        [_row("00072", "S4_000001", category="cleaning_product", searchable="TRUE")]
    )
    master = _master([_master_row("S4_000001", 1, "cleaning_product")])
    result = _evaluate(mapping, master, expected_total=1)
    assert not result["passed"]
    assert any("marked searchable" in failure for failure in result["failed"])


def test_missing_coverage_identity_flag_fails():
    mapping = _mapping([_row("00072", "S4_000001")])
    master = _master([_master_row("S4_000001", 1)])
    result = _evaluate(mapping, master, expected_total=1, report_text="no flag")
    assert not result["passed"]
    assert any("coverage_not_used_for_identity" in failure
               for failure in result["failed"])


def test_evaluate_out_dir_source_sakhad(tmp_path):
    mapping = _mapping([_row("00072", "S4_000001"), _row("12345", "S4_000001")])
    master = _master([_master_row("S4_000001", 2)])
    mapping.to_csv(tmp_path / "mapping.csv", index=False)
    master.to_csv(tmp_path / "master.csv", index=False)
    (tmp_path / "report.md").write_text(SAKHAD_REPORT_FLAG, encoding="utf-8")
    result = evaluate_out_dir(tmp_path, expected_total=2, source="sakhad")
    assert result["passed"], result["failed"]


def test_evaluate_v4_cli_source_sakhad_with_pairs(tmp_path):
    out_dir = tmp_path / "out_v4_sakhad"
    eval_dir = out_dir / "evals"
    out_dir.mkdir()
    mapping = _mapping(
        [
            _row("00072", "S4_000001", name="PARACETAMOL 500 mg TABLET ORAL"),
            _row("12345", "S4_000001", name="PARACETAMOL 500 mg TABLET ORAL [BRAND]"),
        ]
    )
    master = _master([_master_row("S4_000001", 2)])
    mapping.to_csv(out_dir / "mapping.csv", index=False)
    master.to_csv(out_dir / "master.csv", index=False)
    (out_dir / "report.md").write_text(SAKHAD_REPORT_FLAG, encoding="utf-8")

    code = evaluate_v4.main(
        [
            "--source", "sakhad",
            "--out", str(out_dir),
            "--eval-dir", str(eval_dir),
            "--expected-total", "2",
            "--pairs",
        ]
    )
    assert code == 0
    payload = json.loads((eval_dir / "invariants.json").read_text(encoding="utf-8"))
    assert payload["passed"], payload["failed"]
    assert payload["metrics"]["source_code_column"] == "drug_code"
    assert (eval_dir / "scope_metrics.json").exists()
    assert (eval_dir / "pair_audit.json").exists()
    registry = json.loads((eval_dir / "registry_metrics.json").read_text(encoding="utf-8"))
    assert registry["informational_only"] is True
