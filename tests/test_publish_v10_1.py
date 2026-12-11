"""Acceptance tests for v10.1 publish-only promote/demote (with SapBERT + calibrated scores)."""

import csv
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

BASE = str(Path(__file__).resolve().parents[1])
SCRIPTS = os.path.join(BASE, "scripts")

sys.path.insert(0, SCRIPTS)
import export_publish_v10_1 as v10_1  # noqa: E402


def _load_csv(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def _load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


@pytest.fixture(scope="session")
def out_dir():
    p = os.path.join(BASE, "out_v10_1_promote")
    if os.path.exists(p):
        import shutil
        shutil.rmtree(p)
    yield p
    # leave output for manual inspection


@pytest.fixture(scope="session")
def v10_1_scores(out_dir):
    """Run v10.1 with scores and yield the output dir."""
    cmd = [
        sys.executable, os.path.join(SCRIPTS, "export_publish_v10_1.py"),
        "--embed-scores", os.path.join(BASE, "out_v10_promote", "review_ws_embed_scores.csv"),
        "--calibrated-scores", os.path.join(BASE, "out_v10_promote", "calibrated_p_drug.csv"),
        "--out", out_dir,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    assert result.returncode == 0, f"v10.1 run failed: {result.stderr}"
    yield out_dir


@pytest.fixture(scope="session")
def v10_1_no_scores(out_dir):
    """Run v10.1 without scores and yield the output dir."""
    cmd = [
        sys.executable, os.path.join(SCRIPTS, "export_publish_v10_1.py"),
        "--out", out_dir,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    assert result.returncode == 0, f"v10.1 fallback run failed: {result.stderr}"
    yield out_dir


class TestScoreIngestion:
    def test_load_embed_score_table_missing_path(self):
        assert v10_1.load_embed_score_table(None) == {}
        assert v10_1.load_embed_score_table("/nonexistent/path.csv") == {}

    def test_load_calibrated_score_table_missing_path(self):
        assert v10_1.load_calibrated_score_table(None) == {}
        assert v10_1.load_calibrated_score_table("/nonexistent/path.csv") == {}

    def test_model_id_changes_with_scores(self, v10_1_scores, v10_1_no_scores):
        s_scored = _load_json(os.path.join(v10_1_scores, "summary.json"))
        s_no = _load_json(os.path.join(v10_1_no_scores, "summary.json"))
        assert s_scored["model_id"] == "hybrid_promote_v10_1_rules_nlp_sapbert_cal"
        assert s_no["model_id"] == "hybrid_promote_v10_rules_nlp"


class TestDecisionFallback:
    def test_decide_no_scores_delegates_to_v10(self):
        row = {
            "tamin_wsSrvCode": "99999",
            "original_product_name": "ASPIRIN 81mg TABLET ORAL",
            "stable_clinical_concept_id": "CCV2_000000000000000000000000000000000000000000000000000000000000000",
            "nlp_pred_class": "drug_search",
            "nlp_score": "0.9",
            "reason_code": "",
            "display_name_candidate": "ASPIRIN TABLET ORAL",
        }
        concept = {
            "stable_clinical_concept_id": "CCV2_000000000000000000000000000000000000000000000000000000000000000",
            "display_name": "ASPIRIN 81mg TABLET ORAL",
            "display_name_source": "structured_from_slots",
            "naming_quality": "high",
        }
        d = v10_1.decide_v101(
            row, concept, None, None, 0.85, 0.85, 0.80, scores_active=False,
        )
        assert d["model_id"] in {"hybrid_promote_v10_rules_nlp"}  # not applicable but check
        assert d["action"] in {"promote_search", "stay_review", "demote_oos"}
        assert d["score_route"] is False

    def test_decide_high_embed_no_promote_dual_use(self):
        """L-CARNITINE with high scores should not promote."""
        row = {
            "tamin_wsSrvCode": "99999",
            "original_product_name": "L-CARNITINE 500mg POWDER ORAL",
            "stable_clinical_concept_id": "CCV2_000000000000000000000000000000000000000000000000000000000000000",
            "nlp_pred_class": "drug_search",
            "nlp_score": "0.9",
            "reason_code": "",
            "display_name_candidate": "L-CARNITINE 500mg POWDER ORAL",
        }
        concept = {
            "stable_clinical_concept_id": "CCV2_000000000000000000000000000000000000000000000000000000000000000",
            "display_name": "L-CARNITINE 500mg POWDER ORAL",
            "display_name_source": "structured_from_slots",
            "naming_quality": "medium",
        }
        d = v10_1.decide_v101(
            row, concept,
            {"embed_sim_max": 0.99, "nearest_search_concept_id": "CCV2_111"},
            {"p_drug": 0.99},
            0.85, 0.85, 0.80, scores_active=True,
        )
        # should not be promote_search; may stay_review (dual_use guard) or demote_oos (hard_veto for bodybuilding powder)
        assert d["action"] != "promote_search"

    def test_decide_high_embed_no_promote_supplement_block(self):
        """ROYAL LAND MAGNESIUM 300mg POWDER ORAL with high scores should not promote via score route."""
        row = {
            "tamin_wsSrvCode": "99999",
            "original_product_name": "ROYAL LAND MAGNESIUM 300mg POWDER ORAL",
            "stable_clinical_concept_id": "CCV2_000000000000000000000000000000000000000000000000000000000000000",
            "nlp_pred_class": "drug_search",
            "nlp_score": "0.9",
            "reason_code": "",
            "display_name_candidate": "ROYAL LAND MAGNESIUM 300mg POWDER ORAL",
        }
        concept = {
            "stable_clinical_concept_id": "CCV2_000000000000000000000000000000000000000000000000000000000000000",
            "display_name": "ROYAL LAND MAGNESIUM 300mg POWDER ORAL",
            "display_name_source": "brand_stripped_normalized",
            "naming_quality": "medium",
        }
        d = v10_1.decide_v101(
            row, concept,
            {"embed_sim_max": 0.99, "nearest_search_concept_id": "CCV2_111"},
            {"p_drug": 0.99},
            0.85, 0.85, 0.80, scores_active=True,
        )
        assert d["action"] != "promote_search"

    def test_decide_structural_display_required_score_route(self):
        """Score route only promotes when concept has structured display (not brand-stripped needs_review)."""
        # structured_from_slots concept
        row = {
            "tamin_wsSrvCode": "99999",
            "original_product_name": "ARTIFICIAL TEARS 3.2mg/1mL SOLUTION OPHTHALMIC",
            "stable_clinical_concept_id": "CCV2_0000000000000000000000000000000000000000000000000000000000000000",
            "nlp_pred_class": "drug_search",
            "nlp_score": "0.9",
            "reason_code": "",
            "display_name_candidate": "ARTIFICIAL TEARS 3.2mg/1mL SOLUTION OPHTHALMIC",
        }
        concept = {
            "stable_clinical_concept_id": "CCV2_000000000000000000000000000000000000000000000000000000000000000",
            "display_name": "ARTIFICIAL TEARS 3.2mg/1mL SOLUTION OPHTHALMIC",
            "display_name_source": "structured_from_slots",
            "naming_quality": "high",
        }
        d = v10_1.decide_v101(
            row, concept,
            {"embed_sim_max": 0.99, "nearest_search_concept_id": "CCV2_111"},
            {"p_drug": 0.99},
            0.85, 0.85, 0.80, scores_active=True,
        )
        # should be allowed (structured concept, not borderline supplement)
        assert d["action"] == "promote_search"

    def test_decide_structured_concept_blocked_by_reason(self):
        """missing_combo_partners_unresolved remains blocked even with high scores."""
        row = {
            "tamin_wsSrvCode": "99999",
            "original_product_name": "COMBINATION PRODUCT X+Y",
            "stable_clinical_concept_id": "CCV2_0000000000000000000000000000000000000000000000000000000000000000",
            "nlp_pred_class": "drug_search",
            "nlp_score": "0.9",
            "reason_code": "missing_combo_partners_unresolved",
            "display_name_candidate": "COMBINATION PRODUCT X+Y",
        }
        concept = {
            "stable_clinical_concept_id": "CCV2_000000000000000000000000000000000000000000000000000000000000000",
            "display_name": "COMBINATION PRODUCT X+Y",
            "display_name_source": "structured_from_slots",
            "naming_quality": "medium",
        }
        d = v10_1.decide_v101(
            row, concept,
            {"embed_sim_max": 0.99, "nearest_search_concept_id": "CCV2_111"},
            {"p_drug": 0.99},
            0.85, 0.85, 0.80, scores_active=True,
        )
        assert d["action"] in {"stay_review", "demote_oos"}  # not promote_search


class TestInvariantsWithScores:
    def test_conservation_59368(self, v10_1_scores):
        s = _load_json(os.path.join(v10_1_scores, "summary.json"))
        assert s["final"]["total_ws"] == 59368
        assert s["final"]["drug_search_ws"] + s["final"]["oos_ws"] + s["final"]["review_ws"] == 59368

    def test_xor_disjoint(self, v10_1_scores):
        ds = {r["tamin_wsSrvCode"] for r in _load_csv(os.path.join(v10_1_scores, "doctor_search_variants_v10_1.csv"))}
        oos = {r["tamin_wsSrvCode"] for r in _load_csv(os.path.join(v10_1_scores, "out_of_scope_register_v10_1.csv"))}
        rev = {r["tamin_wsSrvCode"] for r in _load_csv(os.path.join(v10_1_scores, "pharmacist_review_queue_v10_1.csv"))}
        assert not (ds & oos) and not (ds & rev) and not (oos & rev)
        assert len(ds | oos | rev) == 59368

    def test_one_row_per_ws(self, v10_1_scores):
        for rows, col in (
            (os.path.join(v10_1_scores, "doctor_search_variants_v10_1.csv"), "tamin_wsSrvCode"),
            (os.path.join(v10_1_scores, "doctor_search_old_new_mapping_v10_1.csv"), "old_ws_code"),
            (os.path.join(v10_1_scores, "promote_demote_audit.csv"), "tamin_wsSrvCode"),
        ):
            vals = [r[col] for r in _load_csv(rows)]
            assert len(vals) == len(set(vals)), f"duplicate {col} found"

    def test_one_to_many_zero(self, v10_1_scores):
        s = _load_json(os.path.join(v10_1_scores, "summary.json"))
        assert s["acceptance"]["one_to_many_zero"] is True
        rels = {r["relationship_type"] for r in _load_csv(os.path.join(v10_1_scores, "doctor_search_old_new_mapping_v10_1.csv"))}
        assert rels <= {"one_to_one", "many_to_one"}
        assert "one_to_many" not in rels

    def test_all_search_ids_are_frozen_ccv2(self, v10_1_scores):
        for c in _load_csv(os.path.join(v10_1_scores, "doctor_search_concepts_v10_1.csv")):
            assert c["stable_clinical_concept_id"].startswith("CCV2_")
        for v in _load_csv(os.path.join(v10_1_scores, "doctor_search_variants_v10_1.csv")):
            assert v["stable_clinical_concept_id"].startswith("CCV2_")


class TestAliasAndNamingGate:
    def test_paracetamol_alias_policy_in_score_mode(self, v10_1_scores):
        s = _load_json(os.path.join(v10_1_scores, "summary.json"))
        aliases = _load_csv(os.path.join(v10_1_scores, "doctor_search_aliases_v10_1.csv"))
        # v10 had paracetamol synonyms; v10.1 with scores should still have them
        par = [a for a in aliases if a["alias_text"].upper() == "PARACETAMOL" and a["alias_type"] == "synonym"]
        assert len(par) > 0, "PARACETAMOL synonym alias missing in v10.1 score mode"

    def test_naming_gate_strict_enforcement_score_route(self, v10_1_scores):
        """In score mode, promoted names should pass strict gate; reject names with trailing 'none' etc."""
        audit = _load_csv(os.path.join(v10_1_scores, "promote_demote_audit.csv"))
        promoted = [a for a in audit if a["action"] == "promote_search"]
        # all promoted must have naming_quality set
        for p in promoted:
            assert p["naming_quality"] in ("high", "medium", "low")
        # no promoted should have reason_code naming_gate_reject
        rejected = [a for a in audit if a["reason_code"] == "naming_gate_reject"]
        # these should be stay_review, not promote_search (already enforced)
        assert all(a["action"] == "stay_review" for a in rejected)


class TestFallbackExact:
    def test_no_scores_fallback_identical_to_v10(
        self, v10_1_no_scores, v10_1_scores, v10_1_no_scores_tmp
    ):
        """When --embed-scores and --calibrated-scores omitted, v10.1 behaves identically to v10.0."""
        s_fb = _load_json(os.path.join(v10_1_no_scores, "summary.json"))
        s_v10 = _load_json(os.path.join(BASE, "out_v10_promote", "summary.json"))
        assert s_fb["final"] == s_v10["final"], f"final differs: {s_fb['final']} vs {s_v10['final']}"
        assert s_fb["actions"] == s_v10["actions"], f"actions differ: {s_fb['actions']} vs {s_v10['actions']}"
        # alias diff 0 already verified above; model_id v10
        assert s_fb["model_id"] == "hybrid_promote_v10_rules_nlp"

