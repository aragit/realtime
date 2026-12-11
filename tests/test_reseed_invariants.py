"""Invariants for the v4 re-seed deliverables."""

import hashlib
import inspect
import re
import sys
from functools import lru_cache
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
for path in (ROOT, ROOT / "src"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from drug_norm import reseed  # noqa: E402

OUT = ROOT / "out_v4"
INPUT = ROOT / "out_v3_full" / "deliverable"
INPUT_AVAILABLE = all(
    (INPUT / name).exists()
    for name in (
        "drug_mapping.csv",
        "drug_master.csv",
        "out_of_scope_register.csv",
    )
)
needs_inputs = pytest.mark.skipif(
    not INPUT_AVAILABLE,
    reason="out_v3 read-only input deliverables are not committed",
)


@lru_cache(maxsize=1)
def _outputs():
    return {
        "mapping": pd.read_csv(OUT / "mapping.csv", dtype=str, keep_default_na=False),
        "master": pd.read_csv(OUT / "master.csv", dtype=str, keep_default_na=False),
        "variant": pd.read_csv(OUT / "variant.csv", dtype=str, keep_default_na=False),
        "oos": pd.read_csv(OUT / "oos.csv", dtype=str, keep_default_na=False),
    }


@lru_cache(maxsize=1)
def _inputs():
    return {
        "mapping": pd.read_csv(INPUT / "drug_mapping.csv", dtype=str, keep_default_na=False),
        "oos": pd.read_csv(INPUT / "out_of_scope_register.csv", dtype=str, keep_default_na=False),
    }


@lru_cache(maxsize=1)
def _report():
    return (OUT / "report.md").read_text(encoding="utf-8")


def _metric(label):
    match = re.search(rf"\| {re.escape(label)} \| ([^|]+) \|", _report())
    assert match, f"missing report metric: {label}"
    return match.group(1).strip()


def _sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


@needs_inputs
def test_conservation_preserves_every_string_source_code():
    mapping = _outputs()["mapping"]
    old_mapping = _inputs()["mapping"]
    old_oos = _inputs()["oos"]
    expected = set(old_mapping["tamin_wsSrvCode"]) | set(old_oos["wsSrvCode"])

    assert len(mapping) == 59368
    assert mapping["tamin_wsSrvCode"].nunique() == 59368
    assert set(mapping["tamin_wsSrvCode"]) == expected
    assert mapping["tamin_wsSrvCode"].dtype == object
    assert "00270" in set(mapping["tamin_wsSrvCode"])
    assert mapping.loc[mapping["tamin_wsSrvCode"].eq("00270"), "tamin_wsSrvCode"].item() == "00270"


def test_weekly_outputs_have_one_row_per_source_code():
    outputs = _outputs()
    mapping = outputs["mapping"]
    assert len(outputs["variant"]) == len(mapping)
    assert set(outputs["variant"]["tamin_wsSrvCode"]) == set(mapping["tamin_wsSrvCode"])
    assert mapping["canonical_id"].nunique() == len(outputs["master"])
    assert set(mapping["canonical_id"]) == set(outputs["master"]["canonical_id"])


def test_no_cross_registry_code_merges():
    mapping = _outputs()["mapping"]
    registry = mapping[mapping["registry_generic_code"] != ""]
    codes_per_canonical = registry.groupby("canonical_id")["registry_generic_code"].nunique()
    assert int((codes_per_canonical > 1).sum()) == 0


def test_no_mixed_category_canonicals():
    mapping = _outputs()["mapping"]
    assert int(mapping.groupby("canonical_id")["category"].nunique().gt(1).sum()) == 0
    assert _metric("new mixed-category canonicals after") == "0"


def test_no_tamin_generic_code_registry_fallback_path():
    params = list(inspect.signature(reseed._registry_code_for).parameters)
    assert params == ["name", "signature", "index", "signature_to_codes"]
    assert not hasattr(reseed, "_tamin_gcode_by_code")
    source = inspect.getsource(reseed)
    assert 'record.get("gcode"' not in source
    assert '_tamin_gcode_by_code' not in source
    assert "tamin_generic_code_registry_fallback: disabled" in _report()


def test_code_00270_is_zero_padded_clinical_drug_and_not_oos():
    mapping = _outputs()["mapping"]
    oos = _outputs()["oos"]
    row = mapping[mapping["tamin_wsSrvCode"] == "00270"]
    assert len(row) == 1
    assert row["raw_tamin_name"].item() == "CHLORHEXIDINE GLUCONATE 0.2% 250ML MOUTHWASH"
    assert row["category"].item() == "drug"
    assert row["is_searchable"].item() == "TRUE"
    assert "00270" not in set(oos["tamin_wsSrvCode"])


def test_registry_1779_permethrin_stays_one_searchable_drug_canonical():
    mapping = _outputs()["mapping"]
    rows = mapping[mapping["registry_generic_code"] == "1779"]
    assert len(rows) > 1
    assert rows["canonical_id"].nunique() == 1
    assert set(rows["category"]) == {"drug"}
    assert set(rows["is_searchable"]) == {"TRUE"}


def test_anital_fabric_softner_stays_hidden_cleaning_product():
    mapping = _outputs()["mapping"]
    rows = mapping[
        mapping["raw_tamin_name"].str.contains(
            "ANITAL FABRIC SOFTNER", case=False, na=False
        )
    ]
    assert len(rows) > 0
    assert set(rows["category"]) == {"cleaning_product"}
    assert set(rows["is_searchable"]) == {"FALSE"}


def test_oos_contains_only_hidden_cleaning_food_cosmetic_rows():
    oos = _outputs()["oos"]
    assert set(oos["category"]) <= {"cleaning_product", "food", "cosmetic"}
    assert set(oos["is_searchable"]) == {"FALSE"}
    assert (oos["registry_generic_code"] == "").all()
    assert "00270" not in set(oos["tamin_wsSrvCode"])


@needs_inputs
def test_report_has_required_defect_counts():
    assert _metric("old exact-name split groups collapsed") == "264"
    assert _metric("old ODT/plain mixed canonicals before") == "14"
    assert int(_metric("refused cross-registry-code merges")) > 0
    assert _metric("new mixed-category canonicals after") == "0"


@needs_inputs
def test_original_deliverable_csvs_are_byte_unchanged():
    expected = {
        "drug_mapping.csv": "062cd61f566682d361ba8fb8ba2ae71ce9ab19c0c78b58a62a26ea077e9b707f",
        "drug_master.csv": "d44e7a786f3d7a4d2431a3f02d7a670c0711bdefbf49ed88671245f80b00f6c5",
        "out_of_scope_register.csv": "98fa92117449ec11ab060c64ced538bab81d656d283f8b64c03eb7969a2209f2",
    }
    for name, digest in expected.items():
        assert _sha256(INPUT / name) == digest, f"{name} changed"


@needs_inputs
def test_old_odt_mixes_are_split_unless_same_registry_code_forces_merge():
    mapping = _outputs()["mapping"]
    old_mapping = _inputs()["mapping"]
    old_mixed = reseed._old_odt_mixed_canonicals(old_mapping)
    split = 0
    for old_canonical in old_mixed:
        new_ids = set(
            mapping.loc[
                mapping["previous_canonical_id"] == old_canonical, "canonical_id"
            ]
        )
        if len(new_ids) > 1:
            split += 1
        else:
            rows = mapping[mapping["canonical_id"].isin(new_ids)]
            assert rows["registry_generic_code"].nunique() == 1
            assert rows["registry_generic_code"].iloc[0] != ""
    assert split == 14
    assert _metric("old ODT/plain mixed canonicals now split") == str(split)
