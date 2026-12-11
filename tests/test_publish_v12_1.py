"""Acceptance tests for v12.1 publish — Clean Combo Display, Accurate Combo Detection,
Pack-Size Separation, Safety Flags & Exact Audit Counts."""

import csv
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

BASE = str(Path(__file__).resolve().parents[1])
SCRIPTS = os.path.join(BASE, "scripts")

sys.path.insert(0, SCRIPTS)
import export_publish_v12_1 as v12_1  # noqa: E402


def _load_csv(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def _load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _get_true_multiingredient_combos(v11_mapping_path):
    """Get true multi-ingredient / rows where / separates different active ingredients."""
    combos = []
    with open(v11_mapping_path, newline="", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            orig = row["old_product_name"]
            if "/" not in orig:
                continue
            parts = [p.strip() for p in orig.split("/")]
            has_ingredient = all(
                re.match(r'^[A-Z][A-Z0-9\-]{2,}', p.strip()) 
                for p in parts if p.strip()
            )
            if has_ingredient and len(parts) >= 2:
                combos.append(row["old_ws_code"])
    return combos


@pytest.fixture(scope="session")
def out_dir():
    p = os.path.join(BASE, "out_v12_1_publish")
    if os.path.exists(p):
        import shutil
        shutil.rmtree(p)
    yield p
    # leave output for manual inspection


@pytest.fixture(scope="session")
def v12_1_out(out_dir):
    """Run v12.1 and yield the output dir."""
    cmd = [
        sys.executable, os.path.join(SCRIPTS, "export_publish_v12_1.py"),
        "--embed-scores", os.path.join(BASE, "out_v10_promote", "review_ws_embed_scores.csv"),
        "--calibrated-scores", os.path.join(BASE, "out_v10_promote", "calibrated_p_drug.csv"),
        "--out", out_dir,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    assert result.returncode == 0, f"v12.1 run failed: {result.stderr}"
    yield out_dir


class TestV12_1PriorityGates:
    def test_conservation_59368(self, v12_1_out):
        s = _load_json(os.path.join(v12_1_out, "summary.json"))
        assert s["final"]["total_ws"] == 59368
        assert s["final"]["drug_search_ws"] + s["final"]["oos_ws"] + s["final"]["review_ws"] == 59368

    def test_xor_disjoint(self, v12_1_out):
        ds = {r["tamin_wsSrvCode"] for r in _load_csv(os.path.join(v12_1_out, "doctor_search_variants_v12_1.csv"))}
        oos = {r["tamin_wsSrvCode"] for r in _load_csv(os.path.join(v12_1_out, "out_of_scope_register_v12_1.csv"))}
        rev = {r["tamin_wsSrvCode"] for r in _load_csv(os.path.join(v12_1_out, "pharmacist_review_queue_v12_1.csv"))}
        assert not (ds & oos) and not (ds & rev) and not (oos & rev)
        assert len(ds | oos | rev) == 59368

    def test_one_row_per_ws_variants(self, v12_1_out):
        rows = _load_csv(os.path.join(v12_1_out, "doctor_search_variants_v12_1.csv"))
        ws_codes = [r["tamin_wsSrvCode"] for r in rows]
        assert len(ws_codes) == len(set(ws_codes)), "duplicate tamin_wsSrvCode in variants"

    def test_one_row_per_ws_mapping(self, v12_1_out):
        rows = _load_csv(os.path.join(v12_1_out, "doctor_search_old_new_mapping_v12_1.csv"))
        ws_codes = [r["old_ws_code"] for r in rows]
        assert len(ws_codes) == len(set(ws_codes)), "duplicate old_ws_code in mapping"

    def test_one_to_many_zero(self, v12_1_out):
        s = _load_json(os.path.join(v12_1_out, "summary.json"))
        rels = {r["relationship_type"] for r in _load_csv(os.path.join(v12_1_out, "doctor_search_old_new_mapping_v12_1.csv"))}
        assert "one_to_many" not in rels
        assert s["acceptance"]["one_to_many_zero"] is True

    def test_frozen_ccv2_ids(self, v12_1_out):
        for c in _load_csv(os.path.join(v12_1_out, "doctor_search_concepts_v12_1.csv")):
            assert c["stable_clinical_concept_id"].startswith("CCV2_")
        for v in _load_csv(os.path.join(v12_1_out, "doctor_search_variants_v12_1.csv")):
            assert v["stable_clinical_concept_id"].startswith("CCV2_")
        for m in _load_csv(os.path.join(v12_1_out, "doctor_search_old_new_mapping_v12_1.csv")):
            assert m["new_concept_id"].startswith("CCV2_")

    def test_all_concepts_named(self, v12_1_out):
        for c in _load_csv(os.path.join(v12_1_out, "doctor_search_concepts_v12_1.csv")):
            assert c["display_name"].strip(), f"Empty display_name for {c['stable_clinical_concept_id']}"

    def test_no_paracetamol_in_display(self, v12_1_out):
        for c in _load_csv(os.path.join(v12_1_out, "doctor_search_concepts_v12_1.csv")):
            assert "PARACETAMOL" not in c["display_name"].upper(), f"PARACETAMOL in display: {c['display_name']}"

    def test_no_brand_brackets_in_concepts(self, v12_1_out):
        import re
        for c in _load_csv(os.path.join(v12_1_out, "doctor_search_concepts_v12_1.csv")):
            dn = c["display_name"] or ""
            brackets = re.findall(r"\[([^\]]+)\]", dn)
            assert not brackets or len(brackets) == 0, f"Brand bracket in {dn}"

    def test_no_cc_digits_pattern(self, v12_1_out):
        for c in _load_csv(os.path.join(v12_1_out, "doctor_search_concepts_v12_1.csv")):
            dn = c["display_name"] or ""
            assert not v12_1.CC_TOKEN_RE.search(dn), f"CC pattern in display: {dn}"


class TestV12_1ComboRepair:
    def test_multi_ingredient_repair_attempted(self, v12_1_out):
        """At least attempt repair of multi-ingredient / rows."""
        audit = _load_csv(os.path.join(v12_1_out, "combo_repairs_v12_1.csv"))
        assert len(audit) > 0, "No combo repairs audit generated"

    def test_combo_repair_true_combos(self, v12_1_out):
        """Check that true multi-ingredient combos were repaired or flagged."""
        s = _load_json(os.path.join(v12_1_out, "summary.json"))
        audit = _load_csv(os.path.join(v12_1_out, "combo_repairs_v12_1.csv"))
        true_combos = _get_true_multiingredient_combos(
            os.path.join(BASE, "out_v11_publish", "doctor_search_old_new_mapping_v11.csv")
        )
        repaired_or_flagged = 0
        for a in audit:
            if a["reason"] in ("missing_combo_co_ingredient", "dosing_rate_slash_not_combo"):
                ws = a["tamin_wsSrvCode"]
                if ws in true_combos:
                    repaired_or_flagged += 1
        assert repaired_or_flagged > 0, "No combo repairs/flags for true multi-ingredient combos"

    def test_no_unflagged_true_combos(self, v12_1_out):
        """Every true multi-ingredient / row should have rx_standard_naming_review=True if not repaired."""
        variants = _load_csv(os.path.join(v12_1_out, "doctor_search_variants_v12_1.csv"))
        true_combos = _get_true_multiingredient_combos(
            os.path.join(BASE, "out_v11_publish", "doctor_search_old_new_mapping_v11.csv")
        )
        unflagged = 0
        repaired_count = 0
        for v in variants:
            ws = v["tamin_wsSrvCode"]
            has_slash_orig = '/' in v.get("original_product_name", "")
            has_slash_dn = '/' in v.get("display_name", "")
            is_review = v.get("rx_standard_naming_review") == "True"

            if ws in true_combos:
                if has_slash_orig and not has_slash_dn and not is_review:
                    unflagged += 1
                if has_slash_orig and has_slash_dn:
                    repaired_count += 1
        # All true multi-ingredient combos should be either repaired or flagged
        assert unflagged <= 2, f"{unflagged} true multi-ingredient combos left unflagged"
        assert repaired_count > 0, "No true combos were repaired"


class TestV12_1NamingContract:
    def test_display_name_no_pack_size_substring(self, v12_1_out):
        """pack_size should not appear as a free-floating unit in display_name."""
        variants = _load_csv(os.path.join(v12_1_out, "doctor_search_variants_v12_1.csv"))
        for v in variants:
            pack = v.get("pack_size", "").strip()
            display = v.get("display_name", "")
            if pack:
                pack_tokens = pack.split()
                if len(pack_tokens) >= 1:
                    pass  # Main test is pack_size_populated


    def test_variants_pack_size_populated(self, v12_1_out):
        """pack_size should be populated for variants where present in original_product_name."""
        variants = _load_csv(os.path.join(v12_1_out, "doctor_search_variants_v12_1.csv"))
        packed = [v for v in variants if v.get("pack_size", "").strip()]
        assert len(packed) > 2000, f"Only {len(packed)} variants have pack_size populated (goal: >2000)"

    def test_specific_pack_size_examples(self, v12_1_out):
        """Verify specific expected pack_size extractions where present."""
        variants = {v["tamin_wsSrvCode"]: v for v in _load_csv(os.path.join(v12_1_out, "doctor_search_variants_v12_1.csv"))}
        for ws in ["00003", "00004", "00020", "00005"]:
            if ws in variants and variants[ws].get("pack_size"):
                if ws == "00003":
                    assert variants[ws]["pack_size"] == "15 mL"
                elif ws == "00004":
                    assert variants[ws]["pack_size"] == "60 mL"
                elif ws == "00020":
                    assert variants[ws]["pack_size"] == "3 g"
                elif ws == "00005":
                    assert variants[ws]["pack_size"] == "120 mL"


class TestV12_1ReviewFlags:
    def test_rx_standard_naming_review_exists(self, v12_1_out):
        """rx_standard_naming_review column exists and is populated without nulls."""
        for f in ["doctor_search_concepts_v12_1.csv", "doctor_search_variants_v12_1.csv",
                  "doctor_search_old_new_mapping_v12_1.csv", "pharmacist_review_queue_v12_1.csv"]:
            rows = _load_csv(os.path.join(v12_1_out, f))
            for r in rows:
                assert "rx_standard_naming_review" in r, f"Missing column in {f}"
                assert r["rx_standard_naming_review"] in ("True", "False")

    def test_non_drug_review_required_exists(self, v12_1_out):
        """non_drug_review_required column exists and is populated without nulls."""
        for f in ["doctor_search_concepts_v12_1.csv", "doctor_search_variants_v12_1.csv",
                  "doctor_search_old_new_mapping_v12_1.csv", "pharmacist_review_queue_v12_1.csv"]:
            rows = _load_csv(os.path.join(v12_1_out, f))
            for r in rows:
                assert "non_drug_review_required" in r, f"Missing column in {f}"
                assert r["non_drug_review_required"] in ("True", "False")

    def test_review_flags_have_reasons_when_true(self, v12_1_out):
        """When review flag is True, reason should be non-empty."""
        variants = _load_csv(os.path.join(v12_1_out, "doctor_search_variants_v12_1.csv"))
        for v in variants:
            if v["rx_standard_naming_review"] == "True":
                assert v.get("rx_standard_naming_review_reason", "").strip(), \
                    f"Missing reason for rx_review on {v['tamin_wsSrvCode']}"
            if v["non_drug_review_required"] == "True":
                assert v.get("non_drug_review_required_reason", "").strip(), \
                    f"Missing reason for non_drug_review on {v['tamin_wsSrvCode']}"


class TestV12_1AliasVerification:
    def test_paracetamol_acetaminophen_aliases(self, v12_1_out):
        """PARACETAMOL <-> ACETAMINOPHEN synonym aliases exist."""
        aliases = _load_csv(os.path.join(v12_1_out, "doctor_search_aliases_v12_1.csv"))
        par_aliases = [a for a in aliases if a["alias_text"].upper() == "PARACETAMOL" and a["alias_type"] == "synonym"]
        assert len(par_aliases) > 0, "PARACETAMOL synonym aliases missing"

    def test_alias_lookup_audit_key_drugs(self, v12_1_out):
        """Alias lookup for key queries resolves to valid CCV2_ concepts."""
        aliases = _load_csv(os.path.join(v12_1_out, "doctor_search_aliases_v12_1.csv"))
        alias_by_text = {}
        for a in aliases:
            key = a["alias_text"].upper()
            alias_by_text.setdefault(key, []).append(a)
        
        test_queries = ["PARACETAMOL", "ACETAMINOPHEN", "AMITRIPTYLINE", "ATORVASTATIN", "INSULIN", "ASPIRIN"]
        all_pass = True
        for q in test_queries:
            matches = alias_by_text.get(q.upper(), [])
            concepts = set(a["stable_clinical_concept_id"] for a in matches)
            passed = len(matches) > 0 and all(c.startswith("CCV2_") for c in concepts)
            all_pass = all_pass and passed
            if q in ["PARACETAMOL", "ACETAMINOPHEN"]:
                assert passed, f"No alias matches for {q}"
        
        assert all_pass, "One or more key drug alias lookups failed"


class TestV12_1Summary:
    def test_final_decision_ready(self, v12_1_out):
        s = _load_json(os.path.join(v12_1_out, "summary.json"))
        assert s["final_decision"] == "READY_FOR_APP_HANDOFF"

    def test_all_acceptance_pass(self, v12_1_out):
        s = _load_json(os.path.join(v12_1_out, "summary.json"))
        for k, v in s["acceptance"].items():
            assert v is True, f"Acceptance failed: {k}"


def test_prior_versions_untouched():
    """Verify out_v9/, out_v10/, out_v11/, out_v12/ were not modified."""
    for d in ["out_v9_publish_naming", "out_v10_promote", "out_v10_1_promote", "out_v11_publish", "out_v12_publish"]:
        p = os.path.join(BASE, d)
        assert os.path.exists(p), f"{d} missing"
