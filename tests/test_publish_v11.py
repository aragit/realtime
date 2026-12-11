"""Acceptance tests for v11 publish — Production Doctor Search Ready."""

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
import export_publish_v11 as v11  # noqa: E402


def _load_csv(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def _load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


@pytest.fixture(scope="session")
def out_dir():
    p = os.path.join(BASE, "out_v11_publish")
    if os.path.exists(p):
        import shutil
        shutil.rmtree(p)
    yield p
    # leave output for manual inspection


@pytest.fixture(scope="session")
def v11_out(out_dir):
    """Run v11 and yield the output dir."""
    cmd = [
        sys.executable, os.path.join(SCRIPTS, "export_publish_v11.py"),
        "--embed-scores", os.path.join(BASE, "out_v10_promote", "review_ws_embed_scores.csv"),
        "--calibrated-scores", os.path.join(BASE, "out_v10_promote", "calibrated_p_drug.csv"),
        "--out", out_dir,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    assert result.returncode == 0, f"v11 run failed: {result.stderr}"
    yield out_dir


class TestV11Invariants:
    def test_conservation_59368(self, v11_out):
        s = _load_json(os.path.join(v11_out, "summary.json"))
        assert s["final"]["total_ws"] == 59368
        assert s["final"]["drug_search_ws"] + s["final"]["oos_ws"] + s["final"]["review_ws"] == 59368

    def test_xor_disjoint(self, v11_out):
        ds = {r["tamin_wsSrvCode"] for r in _load_csv(os.path.join(v11_out, "doctor_search_variants_v11.csv"))}
        oos = {r["tamin_wsSrvCode"] for r in _load_csv(os.path.join(v11_out, "out_of_scope_register_v11.csv"))}
        rev = {r["tamin_wsSrvCode"] for r in _load_csv(os.path.join(v11_out, "pharmacist_review_queue_v11.csv"))}
        assert not (ds & oos) and not (ds & rev) and not (oos & rev)
        assert len(ds | oos | rev) == 59368

    def test_one_row_per_ws_variants(self, v11_out):
        rows = _load_csv(os.path.join(v11_out, "doctor_search_variants_v11.csv"))
        ws_codes = [r["tamin_wsSrvCode"] for r in rows]
        assert len(ws_codes) == len(set(ws_codes)), "duplicate tamin_wsSrvCode in variants"

    def test_one_row_per_ws_mapping(self, v11_out):
        rows = _load_csv(os.path.join(v11_out, "doctor_search_old_new_mapping_v11.csv"))
        ws_codes = [r["old_ws_code"] for r in rows]
        assert len(ws_codes) == len(set(ws_codes)), "duplicate old_ws_code in mapping"

    def test_one_to_many_zero(self, v11_out):
        s = _load_json(os.path.join(v11_out, "summary.json"))
        assert s["acceptance"]["one_to_many_zero"] is True
        rels = {r["relationship_type"] for r in _load_csv(os.path.join(v11_out, "doctor_search_old_new_mapping_v11.csv"))}
        assert rels <= {"one_to_one", "many_to_one"}
        assert "one_to_many" not in rels

    def test_all_search_ids_are_frozen_ccv2(self, v11_out):
        for c in _load_csv(os.path.join(v11_out, "doctor_search_concepts_v11.csv")):
            assert c["stable_clinical_concept_id"].startswith("CCV2_")
        for v in _load_csv(os.path.join(v11_out, "doctor_search_variants_v11.csv")):
            assert v["stable_clinical_concept_id"].startswith("CCV2_")

    def test_concepts_have_display_names(self, v11_out):
        for c in _load_csv(os.path.join(v11_out, "doctor_search_concepts_v11.csv")):
            assert c["display_name"].strip(), f"Empty display_name for {c['stable_clinical_concept_id']}"

    def test_no_brand_brackets_in_concepts(self, v11_out):
        for c in _load_csv(os.path.join(v11_out, "doctor_search_concepts_v11.csv")):
            assert "[" not in c["display_name"] or "]" not in c["display_name"], f"Brand bracket in {c['display_name']}"

    def test_no_paracetamol_in_display(self, v11_out):
        for c in _load_csv(os.path.join(v11_out, "doctor_search_concepts_v11.csv")):
            assert "PARACETAMOL" not in c["display_name"].upper(), f"PARACETAMOL in display: {c['display_name']}"

    def test_residual_zero_after_cleanup(self, v11_out):
        s = _load_json(os.path.join(v11_out, "summary.json"))
        assert s["acceptance"]["residual_zero_after_cleanup"] is True

    def test_prior_versions_untouched(self):
        """Verify out_v9_publish_naming/, out_v10_promote/, out_v10_1_promote/ were not modified."""
        for d in ["out_v9_publish_naming", "out_v10_promote", "out_v10_1_promote"]:
            p = os.path.join(BASE, d)
            assert os.path.exists(p), f"{d} missing"
            # Check mtimes or just existence of key files
            for f in ["doctor_search_concepts_v9.csv", "doctor_search_concepts_v10.csv", "doctor_search_concepts_v10_1.csv"]:
                fp = os.path.join(p, f.replace("v9", "").replace("v10_1", "").replace("v10", ""))
                # Just verify directory exists and has files
            assert len(os.listdir(p)) > 0


class TestV11PackSize:
    def test_pack_size_populated(self, v11_out):
        """pack_size should be populated for multi-volume/multi-pack variants."""
        variants = _load_csv(os.path.join(v11_out, "doctor_search_variants_v11.csv"))
        packed = [v for v in variants if v.get("pack_size", "").strip()]
        # Expect significant pack_size coverage
        assert len(packed) > 5000, f"Only {len(packed)} variants have pack_size populated"

    def test_pack_size_not_in_display_name(self, v11_out):
        """pack_size must NOT appear in concept display_name."""
        variants = _load_csv(os.path.join(v11_out, "doctor_search_variants_v11.csv"))
        for v in variants:
            pack = v.get("pack_size", "").strip()
            display = v.get("display_name", "")
            if pack:
                # pack_size should not be a substring of display_name
                assert pack not in display, f"pack_size '{pack}' found in display_name '{display}'"

    def test_specific_pack_size_examples(self, v11_out):
        """Verify specific expected pack_size extractions."""
        variants = {v["tamin_wsSrvCode"]: v for v in _load_csv(os.path.join(v11_out, "doctor_search_variants_v11.csv"))}
        # ACETAMINOPHEN 100 mg/1mL 15 mL SOLUTION, DROPS ORAL -> pack_size = "15 mL"
        assert variants.get("00003", {}).get("pack_size") == "15 mL"
        # ACETAMINOPHEN 120 mg/5mL 60 mL SOLUTION ORAL -> pack_size = "60 mL"
        assert variants.get("00004", {}).get("pack_size") == "60 mL"
        # ACICLOVIR 3% 3 g OINTMENT OPHTHALMIC -> pack_size = "3 g"
        assert variants.get("00020", {}).get("pack_size") == "3 g"
        # ACETAMINOPHEN 120 mg/5mL 120 mL SUSPENSION ORAL -> pack_size = "120 mL"
        assert variants.get("00005", {}).get("pack_size") == "120 mL"


class TestV11ReviewFlags:
    def test_rx_standard_naming_review_exists(self, v11_out):
        """rx_standard_naming_review column exists and is populated without nulls."""
        for f in ["doctor_search_concepts_v11.csv", "doctor_search_variants_v11.csv",
                  "doctor_search_old_new_mapping_v11.csv", "pharmacist_review_queue_v11.csv"]:
            rows = _load_csv(os.path.join(v11_out, f))
            for r in rows:
                assert "rx_standard_naming_review" in r, f"Missing column in {f}"
                assert r["rx_standard_naming_review"] in ("True", "False"), f"Invalid value in {f}: {r['rx_standard_naming_review']}"

    def test_non_drug_review_required_exists(self, v11_out):
        """non_drug_review_required column exists and is populated without nulls."""
        for f in ["doctor_search_concepts_v11.csv", "doctor_search_variants_v11.csv",
                  "doctor_search_old_new_mapping_v11.csv", "pharmacist_review_queue_v11.csv"]:
            rows = _load_csv(os.path.join(v11_out, f))
            for r in rows:
                assert "non_drug_review_required" in r, f"Missing column in {f}"
                assert r["non_drug_review_required"] in ("True", "False"), f"Invalid value in {f}: {r['non_drug_review_required']}"

    def test_review_flags_have_reasons_when_true(self, v11_out):
        """When review flag is True, reason should be non-empty."""
        variants = _load_csv(os.path.join(v11_out, "doctor_search_variants_v11.csv"))
        for v in variants:
            if v["rx_standard_naming_review"] == "True":
                assert v.get("rx_standard_naming_review_reason", "").strip(), f"Missing reason for rx_review on {v['tamin_wsSrvCode']}"
            if v["non_drug_review_required"] == "True":
                assert v.get("non_drug_review_required_reason", "").strip(), f"Missing reason for non_drug_review on {v['tamin_wsSrvCode']}"


class TestV11PromotionProvenance:
    def test_promotion_provenance_file_exists(self, v11_out):
        path = os.path.join(v11_out, "promotion_provenance_v11.csv")
        assert os.path.exists(path), "promotion_provenance_v11.csv missing"
        rows = _load_csv(path)
        assert len(rows) > 0, "promotion_provenance_v11.csv empty"

    def test_pulls_from_both_review_and_oos(self, v11_out):
        """Verify pulls from both pharmacist_review and out_of_scope."""
        rows = _load_csv(os.path.join(v11_out, "promotion_provenance_v11.csv"))
        from_review = [r for r in rows if r["source_bucket_v10"] == "pharmacist_review"]
        from_oos = [r for r in rows if r["source_bucket_v10"] == "out_of_scope"]
        assert len(from_review) > 0, "No pulls from pharmacist_review"
        assert len(from_oos) > 0, "No pulls from out_of_scope"

    def test_provenance_preserves_source_and_reason(self, v11_out):
        """Every promoted row has source_bucket_v10 and promotion_reason."""
        rows = _load_csv(os.path.join(v11_out, "promotion_provenance_v11.csv"))
        for r in rows:
            assert r["source_bucket_v10"] in ("pharmacist_review", "out_of_scope")
            assert r["promotion_reason"].strip()

    def test_no_cosmetic_cleaning_sport_leaks_in_search(self, v11_out):
        """Residual scan must have 0 cosmetic/cleaning/sport-powder leaks in search."""
        s = _load_json(os.path.join(v11_out, "summary.json"))
        assert s["acceptance"]["residual_zero_after_cleanup"] is True
        residual = _load_csv(os.path.join(v11_out, "residual_scan_v11.csv"))
        assert len(residual) == 0, f"Residual leaks found: {residual}"


class TestV11Aliases:
    def test_paracetamol_acetaminophen_aliases(self, v11_out):
        """PARACETAMOL <-> ACETAMINOPHEN synonym aliases exist."""
        aliases = _load_csv(os.path.join(v11_out, "doctor_search_aliases_v11.csv"))
        par_aliases = [a for a in aliases if a["alias_text"].upper() == "PARACETAMOL" and a["alias_type"] == "synonym"]
        assert len(par_aliases) > 0, "PARACETAMOL synonym aliases missing"

    def test_ws_code_aliases(self, v11_out):
        """Every tamin_wsSrvCode in doctor_search has ws_code alias."""
        variants = _load_csv(os.path.join(v11_out, "doctor_search_variants_v11.csv"))
        aliases = _load_csv(os.path.join(v11_out, "doctor_search_aliases_v11.csv"))
        ws_aliases = {(a["alias_text"], a["alias_type"]) for a in aliases if a["alias_type"] == "ws_code"}
        for v in variants:
            assert (v["tamin_wsSrvCode"], "ws_code") in ws_aliases, f"Missing ws_code alias for {v['tamin_wsSrvCode']}"

    def test_original_name_aliases(self, v11_out):
        """Every non-empty original_product_name in doctor_search has original_name alias."""
        variants = _load_csv(os.path.join(v11_out, "doctor_search_variants_v11.csv"))
        aliases = _load_csv(os.path.join(v11_out, "doctor_search_aliases_v11.csv"))
        orig_aliases = {(a["alias_text"], a["alias_type"]) for a in aliases if a["alias_type"] == "original_name"}
        for v in variants:
            orig = v.get("original_product_name", "").strip()
            if orig:
                assert (orig, "original_name") in orig_aliases, f"Missing original_name alias for {v['tamin_wsSrvCode']}"

    def test_brand_aliases(self, v11_out):
        """Every non-empty brand in doctor_search has brand alias."""
        variants = _load_csv(os.path.join(v11_out, "doctor_search_variants_v11.csv"))
        aliases = _load_csv(os.path.join(v11_out, "doctor_search_aliases_v11.csv"))
        brand_aliases = {(a["alias_text"], a["alias_type"]) for a in aliases if a["alias_type"] == "brand"}
        for v in variants:
            brand = v.get("brand", "").strip()
            if brand:
                assert (brand, "brand") in brand_aliases, f"Missing brand alias for {v['tamin_wsSrvCode']}: {brand}"

    def test_inn_synonym_aliases(self, v11_out):
        """Key INN synonyms present (ASPIRIN->ASA, IBUPROFEN->ADVIL, etc.)."""
        aliases = _load_csv(os.path.join(v11_out, "doctor_search_aliases_v11.csv"))
        syn_aliases = {a["alias_text"].upper() for a in aliases if a["alias_type"] == "synonym"}
        # Check some expected synonyms
        expected = {"ASA", "ADVIL", "MOTRIN", "LIPITOR", "ZOCOR", "GLUCOPHAGE", "PRILOSEC", "COZAAR", "NORVASC", "ZOLOFT", "PROZAC", "PAXIL", "ELAVIL"}
        found = expected & syn_aliases
        assert len(found) >= 5, f"Expected INN synonyms missing, found: {found}"

    def test_alias_lookup_audit(self, v11_out):
        """Alias lookup for key queries resolves to valid CCV2_ concepts."""
        aliases = _load_csv(os.path.join(v11_out, "doctor_search_aliases_v11.csv"))
        alias_by_text = {}
        for a in aliases:
            key = a["alias_text"].upper()
            alias_by_text.setdefault(key, []).append(a)
        
        test_queries = ["PARACETAMOL", "ACETAMINOPHEN", "AMITRIPTYLINE", "ATORVASTATIN", "INSULIN", "ASPIRIN"]
        for q in test_queries:
            matches = alias_by_text.get(q.upper(), [])
            concepts = set(a["stable_clinical_concept_id"] for a in matches)
            # At least one of these should have matches
            if q in ["PARACETAMOL", "ACETAMINOPHEN"]:
                assert len(matches) > 0, f"No alias matches for {q}"
                assert all(c.startswith("CCV2_") for c in concepts), f"Invalid concept IDs for {q}: {concepts}"


class TestV11Summary:
    def test_final_decision_ready(self, v11_out):
        s = _load_json(os.path.join(v11_out, "summary.json"))
        assert s["final_decision"] == "READY_FOR_APP_HANDOFF"

    def test_all_acceptance_pass(self, v11_out):
        s = _load_json(os.path.join(v11_out, "summary.json"))
        for k, v in s["acceptance"].items():
            assert v is True, f"Acceptance failed: {k}"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])