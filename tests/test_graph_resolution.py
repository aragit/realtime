import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
for path in (ROOT, ROOT / "src", ROOT / "scripts"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from drug_norm.graph_resolution import (  # noqa: E402
    build_clusters,
    generate_edges,
    select_canonical_name,
)
from drug_norm.synonyms import normalize_ingredients  # noqa: E402
import export_deliverable_v3 as export  # noqa: E402


def _row(row_id, ws, name, ingredients, strength, form, route, gcode="", bucket="A", disposition="in_scope_drug", pack_key=""):
    return {
        "row_id": str(row_id),
        "wsSrvCode": str(ws),
        "gSrvCode": str(gcode),
        "name_raw": name,
        "ingredients": ingredients,
        "strength_key": strength,
        "form_key": form,
        "route": route,
        "pack_key": pack_key,
        "bucket": bucket,
        "scope_disposition": disposition,
        "l2_concept_id": "",
    }


def test_synonym_resolver():
    assert normalize_ingredients({"PARACETAMOL"}) == {"ACETAMINOPHEN"}
    assert normalize_ingredients({"VITAMIN C"}) == {"ASCORBIC ACID"}
    assert normalize_ingredients({"ASA"}) == {"ACETYLSALICYLIC ACID"}


def test_exact_l2_match():
    rows = pd.DataFrame([
        _row(1, "00001", "ACETAMINOPHEN 500mg TABLET ORAL", "ACETAMINOPHEN", "500mg", "TABLET", "ORAL"),
        _row(2, "00002", "ACETAMINOPHEN 500mg TABLET ORAL", "ACETAMINOPHEN", "500mg", "TABLET", "ORAL"),
    ])
    edges = generate_edges(rows)
    assert len(edges) == 1
    assert edges.iloc[0]["weight"] == pytest.approx(0.98)


def test_synonym_l2_match():
    rows = pd.DataFrame([
        _row(1, "00001", "ACETAMINOPHEN 500mg TABLET ORAL", "ACETAMINOPHEN", "500mg", "TABLET", "ORAL"),
        _row(2, "00002", "PARACETAMOL 500mg TABLET ORAL", "PARACETAMOL", "500mg", "TABLET", "ORAL"),
    ])
    edges = generate_edges(rows)
    assert len(edges) == 1
    assert edges.iloc[0]["weight"] == pytest.approx(0.95)


def test_threshold_prevents_transitive_overmerge():
    edges = pd.DataFrame([
        {"node_a_row_id": "A", "node_b_row_id": "B", "weight": 0.90},
        {"node_a_row_id": "B", "node_b_row_id": "C", "weight": 0.90},
        {"node_a_row_id": "A", "node_b_row_id": "C", "weight": 0.70},
    ])
    clusters = build_clusters(edges, threshold=0.85, nodes=["A", "B", "C"])
    assert clusters["A"] == clusters["B"]
    assert clusters["A"] != clusters["C"]


def test_canonical_selection():
    rows = pd.DataFrame(
        [
            {
                "row_id": str(index),
                "name": "MESSY ACETAMINOPHEN 500MG TABLET",
                "has_irc_match": False,
                "gSrvCode": "123",
                "strength_key": "500mg",
                "form_key": "TABLET",
                "route": "ORAL",
            }
            for index in range(10)
        ]
        + [
            {
                "row_id": "standard",
                "name": "ACETAMINOPHEN 500MG TABLET ORAL",
                "has_irc_match": True,
                "gSrvCode": "",
                "strength_key": "500mg",
                "form_key": "TABLET",
                "route": "ORAL",
            }
        ]
    )
    assert select_canonical_name(rows) == "ACETAMINOPHEN 500MG TABLET ORAL"


def test_zero_padding_preserved(tmp_path):
    master = pd.DataFrame([{
        "canonical_id": "DRUG_000001",
        "preferred_name": "ACETAMINOPHEN 500MG TABLET ORAL",
        "ingredients": "ACETAMINOPHEN",
        "strength": "500MG",
        "form": "TABLET",
        "route": "ORAL",
        "cluster_size": 1,
        "has_irc_match": True,
    }])
    mapping = pd.DataFrame([{
        "tamin_wsSrvCode": "00003",
        "raw_tamin_name": "ACETAMINOPHEN 500MG TABLET ORAL",
        "canonical_id": "DRUG_000001",
        "match_method": "canonical",
        "match_confidence": 1.0,
        "bucket": "A",
    }])
    _master_path, mapping_path = export.write_deliverables(master, mapping, tmp_path)
    written = pd.read_csv(mapping_path, dtype=str, keep_default_na=False)
    assert written.iloc[0]["tamin_wsSrvCode"] == "00003"


def test_full_partition():
    target = pd.DataFrame([
        _row(1, "00003", "ACETAMINOPHEN 500mg TABLET ORAL", "ACETAMINOPHEN", "500mg", "TABLET", "ORAL"),
        _row(2, "00004", "ACETAMINOPHEN 500mg TABLET ORAL", "ACETAMINOPHEN", "500mg", "TABLET", "ORAL"),
        _row(3, "00005", "UNIQUE UNPARSED PRODUCT", "", "", "CAPSULE", "", bucket="U", disposition="needs_review"),
    ])
    master, mapping, summary = export.build_graph_deliverables(target, None, threshold=0.85)
    assert len(mapping) == len(target)
    assert set(mapping["tamin_wsSrvCode"]) == set(target["wsSrvCode"])
    assert mapping["canonical_id"].isin(master["canonical_id"]).all()
    assert not master["canonical_id"].duplicated().any()
    assert summary["mapping_rows"] == len(target)

def test_w5_same_product_different_pack_size():
    rows = pd.DataFrame([
        _row(1, "00001", "ABAN BLEACHING LIQUID SOLUTION TOPICAL 1 L", "ABAN BLEACHING LIQUID", "", "SOLUTION", "TOPICAL", pack_key="1L"),
        _row(2, "00002", "ABAN BLEACHING LIQUID SOLUTION TOPICAL 4 L", "ABAN BLEACHING LIQUID", "", "SOLUTION", "TOPICAL", pack_key="4L"),
    ])
    edges = generate_edges(rows)
    assert len(edges) == 1
    assert edges.iloc[0]["weight"] == pytest.approx(0.90)


def test_w6_same_molecule_different_strength():
    rows = pd.DataFrame([
        _row(1, "00001", "5-HTP CAPSULE ORAL 10 mg", "5-HTP", "10mg", "CAPSULE", "ORAL"),
        _row(2, "00002", "5-HTP CAPSULE ORAL 100 mg", "5-HTP", "100mg", "CAPSULE", "ORAL"),
    ])
    edges = generate_edges(rows)
    assert len(edges) == 1
    assert edges.iloc[0]["weight"] == pytest.approx(0.80)


def test_w7_brand_prefix_match():
    rows = pd.DataFrame([
        _row(1, "00001", "ABORNS SUPPLEMENTS VITAMIN C CHEWABLE TABLET ORAL", "ABORNS SUPPLEMENTS VITAMIN C CHEWABLE", "", "TABLET", "ORAL"),
        _row(2, "00002", "ABORNS SUPPLEMENTS VITAMIN C TABLET ORAL 500 mg", "ABORNS SUPPLEMENTS VITAMIN C", "500mg", "TABLET", "ORAL"),
    ])
    edges = generate_edges(rows)
    assert len(edges) == 1
    assert edges.iloc[0]["weight"] == pytest.approx(0.75)

def test_mass_pack_unit_case_is_ignored():
    rows = pd.DataFrame([
        _row(1, "00001", "ACDIN GEL TOPICAL 15 G", "ACDIN", "", "GEL", "TOPICAL", pack_key="15g"),
        _row(2, "00002", "ACDIN GEL TOPICAL 15 g", "ACDIN", "", "GEL", "TOPICAL", pack_key="15g"),
    ])
    edges = generate_edges(rows)
    assert len(edges) == 1
    assert edges.iloc[0]["weight"] == pytest.approx(0.85)
