"""Tests for deterministic v4 mapping/master invariants."""

import hashlib
import json
import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
for path in (ROOT, ROOT / "src", ROOT / "scripts"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import evaluate_v4  # noqa: E402
from drug_eval.invariants import (  # noqa: E402
    REPORT_FLAG,
    evaluate_frames,
    evaluate_out_dir,
)

OUT = ROOT / "out_v4"
MAPPING_COLUMNS = ["tamin_wsSrvCode", "canonical_id", "category", "is_searchable"]
MASTER_COLUMNS = ["canonical_id", "cluster_size"]


def _mapping(rows):
    return pd.DataFrame(rows, columns=MAPPING_COLUMNS)


def _master(rows):
    return pd.DataFrame(rows, columns=MASTER_COLUMNS)


def _valid_frames():
    mapping = _mapping(
        [
            ["00270", "C1", "drug", "TRUE"],
            ["00003", "C1", "drug", "TRUE"],
        ]
    )
    master = _master([["C1", "2"]])
    return mapping, master


def _evaluate(mapping, master, report_text=REPORT_FLAG, expected_total=None):
    if expected_total is None:
        expected_total = len(mapping)
    return evaluate_frames(
        mapping, master, report_text=report_text, expected_total=expected_total
    )


def _write_out(path, mapping, master, report_text=REPORT_FLAG):
    path.mkdir(parents=True, exist_ok=True)
    mapping.to_csv(path / "mapping.csv", index=False)
    master.to_csv(path / "master.csv", index=False)
    (path / "report.md").write_text(report_text, encoding="utf-8")


def _sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def test_valid_mapping_and_master_pass():
    mapping, master = _valid_frames()
    result = _evaluate(mapping, master)
    assert result["passed"], result["failed"]
    assert result["metrics"]["unique_source_codes"] == 2
    assert result["metrics"]["cluster_size_mismatches"] == 0
    assert result["metrics"]["code_00270_present"] is True


def test_non_string_codes_fail():
    mapping, master = _valid_frames()
    mapping["tamin_wsSrvCode"] = [270, 3]
    result = _evaluate(mapping, master)
    assert not result["passed"]
    assert any("strings only" in failure for failure in result["failed"])


def test_duplicate_or_missing_codes_break_conservation():
    mapping, master = _valid_frames()
    mapping.loc[1, "tamin_wsSrvCode"] = "00270"
    master.loc[0, "cluster_size"] = "2"
    result = _evaluate(mapping, master)
    assert not result["passed"]
    assert any("unique tamin_wsSrvCode" in failure for failure in result["failed"])


def test_missing_master_canonical_fails():
    mapping = _mapping([["00270", "C1", "drug", "TRUE"], ["00003", "C2", "drug", "TRUE"]])
    master = _master([["C1", "2"]])
    result = _evaluate(mapping, master)
    assert not result["passed"]
    assert any("missing from master" in failure for failure in result["failed"])


def test_cluster_size_mismatch_fails():
    mapping = _mapping([["00270", "C1", "drug", "TRUE"], ["00003", "C1", "drug", "TRUE"]])
    master = _master([["C1", "1"], ["C2", "1"]])
    result = _evaluate(mapping, master)
    assert not result["passed"]
    assert any("cluster_size mismatches" in failure for failure in result["failed"])


def test_mixed_category_fails():
    mapping = _mapping(
        [
            ["00270", "C1", "drug", "TRUE"],
            ["00003", "C1", "supplement", "TRUE"],
        ]
    )
    master = _master([["C1", "2"]])
    result = _evaluate(mapping, master)
    assert not result["passed"]
    assert any("mixed-category" in failure for failure in result["failed"])


@pytest.mark.parametrize("category", ["cleaning_product", "food"])
def test_searchable_nonclinical_rows_fail(category):
    mapping = _mapping([["00270", "C1", category, "TRUE"]])
    master = _master([["C1", "1"]])
    result = _evaluate(mapping, master)
    assert not result["passed"]
    assert any("marked searchable" in failure for failure in result["failed"])


def test_missing_report_flag_fails():
    mapping, master = _valid_frames()
    result = _evaluate(mapping, master, report_text="no flag here")
    assert not result["passed"]
    assert any("report.md missing required line" in failure for failure in result["failed"])


def test_00270_must_keep_leading_zero_when_present():
    mapping = _mapping([["270", "C1", "drug", "TRUE"]])
    master = _master([["C1", "1"]])
    result = _evaluate(mapping, master)
    assert not result["passed"]
    assert any("leading zero" in failure for failure in result["failed"])


def test_evaluate_out_dir_reads_only_mapping_and_master(tmp_path):
    mapping, master = _valid_frames()
    _write_out(tmp_path, mapping, master)
    (tmp_path / "variant.csv").write_text("this,is,not,used\n", encoding="utf-8")
    (tmp_path / "oos.csv").write_text("this,is,not,used\n", encoding="utf-8")
    result = evaluate_out_dir(tmp_path, expected_total=2)
    assert result["passed"], result["failed"]


def test_cli_writes_outputs_and_exits_nonzero_on_failure(tmp_path):
    out_dir = tmp_path / "out"
    eval_dir = tmp_path / "eval"
    _write_out(
        out_dir,
        _mapping([["00270", "C1", "drug", "TRUE"], ["00003", "C1", "food", "TRUE"]]),
        _master([["C1", "2"]]),
    )
    code = evaluate_v4.main(
        ["--out", str(out_dir), "--eval-dir", str(eval_dir), "--expected-total", "2"]
    )
    assert code == 1
    payload = json.loads((eval_dir / "invariants.json").read_text(encoding="utf-8"))
    assert payload["passed"] is False
    assert (eval_dir / "SUMMARY.md").read_text(encoding="utf-8").startswith("# v4 invariants")


@pytest.mark.skipif(
    not all((OUT / name).exists() for name in ("mapping.csv", "master.csv", "report.md")),
    reason="out_v4 deliverables are not available",
)
def test_cli_passes_on_out_v4_without_modifying_it(tmp_path):
    files = ["mapping.csv", "master.csv", "report.md"]
    before = {name: _sha256(OUT / name) for name in files}
    code = evaluate_v4.main(
        ["--out", str(OUT), "--eval-dir", str(tmp_path)]
    )
    after = {name: _sha256(OUT / name) for name in files}
    assert code == 0
    assert before == after
    payload = json.loads((tmp_path / "invariants.json").read_text(encoding="utf-8"))
    assert payload["passed"], payload["failed"]
