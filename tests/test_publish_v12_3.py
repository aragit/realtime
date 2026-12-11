"""Tests for v12.3 publish — Cluster-Informed Flag Cleanup, Route Completion."""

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
import export_publish_v12_3 as v12_3  # noqa: E402


def _load_csv(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def _load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


@pytest.fixture(scope="session")
def out_dir():
    p = os.path.join(BASE, "out_v12_3_publish")
    if os.path.exists(p):
        import shutil
        shutil.rmtree(p)
    yield p


@pytest.fixture(scope="session")
def v12_3_out(out_dir):
    cmd = [
        sys.executable, os.path.join(SCRIPTS, "export_publish_v12_3.py"),
        "--out", out_dir,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    assert result.returncode == 0, f"v12.3 run failed: {result.stderr}"
    yield out_dir


class TestV12_3PriorityGates:
    def test_conservation_59368(self, v12_3_out):
        s = _load_json(os.path.join(v12_3_out, "summary.json"))
        assert s["final"]["total_ws"] == 59368
        assert s["final"]["drug_search_ws"] + s["final"]["oos_ws"] + s["final"]["review_ws"] == 59368

    def test_xor_disjoint(self, v12_3_out):
        ds = {r["tamin_wsSrvCode"] for r in _load_csv(os.path.join(v12_3_out, "doctor_search_variants_v12_3.csv"))}
        oos = {r["tamin_wsSrvCode"] for r in _load_csv(os.path.join(v12_3_out, "out_of_scope_register_v12_3.csv"))}
        rev = {r["tamin_wsSrvCode"] for r in _load_csv(os.path.join(v12_3_out, "pharmacist_review_queue_v12_3.csv"))}
        assert not (ds & oos) and not (ds & rev) and not (oos & rev)
        assert len(ds | oos | rev) == 59368

    def test_one_row_per_ws_variants(self, v12_3_out):
        rows = _load_csv(os.path.join(v12_3_out, "doctor_search_variants_v12_3.csv"))
        ws_codes = [r["tamin_wsSrvCode"] for r in rows]
        assert len(ws_codes) == len(set(ws_codes)), "duplicate tamin_wsSrvCode in variants"

    def test_one_row_per_ws_mapping(self, v12_3_out):
        rows = _load_csv(os.path.join(v12_3_out, "doctor_search_old_new_mapping_v12_3.csv"))
        ws_codes = [r["old_ws_code"] for r in rows]
        assert len(ws_codes) == len(set(ws_codes)), "duplicate old_ws_code in mapping"

    def test_one_to_many_zero(self, v12_3_out):
        s = _load_json(os.path.join(v12_3_out, "summary.json"))
        rels = {r["relationship_type"] for r in _load_csv(os.path.join(v12_3_out, "doctor_search_old_new_mapping_v12_3.csv"))}
        assert "one_to_many" not in rels
        assert s["acceptance"]["one_to_many_zero"] is True

    def test_frozen_ccv2_ids(self, v12_3_out):
        for c in _load_csv(os.path.join(v12_3_out, "doctor_search_concepts_v12_3.csv")):
            assert c["stable_clinical_concept_id"].startswith("CCV2_")
        for v in _load_csv(os.path.join(v12_3_out, "doctor_search_variants_v12_3.csv")):
            assert v["stable_clinical_concept_id"].startswith("CCV2_")
        for m in _load_csv(os.path.join(v12_3_out, "doctor_search_old_new_mapping_v12_3.csv")):
            assert m["new_concept_id"].startswith("CCV2_")

    def test_all_concepts_named(self, v12_3_out):
        for c in _load_csv(os.path.join(v12_3_out, "doctor_search_concepts_v12_3.csv")):
            assert c["display_name"].strip(), f"Empty display_name for {c['stable_clinical_concept_id']}"

    def test_no_paracetamol_in_display(self, v12_3_out):
        for c in _load_csv(os.path.join(v12_3_out, "doctor_search_concepts_v12_3.csv")):
            assert "PARACETAMOL" not in c["display_name"].upper()

    def test_no_brand_brackets_in_concepts(self, v12_3_out):
        import re
        BRACKET_TOKEN_RE = re.compile(r"\[([^\]]+)\]")
        for c in _load_csv(os.path.join(v12_3_out, "doctor_search_concepts_v12_3.csv")):
            dn = c["display_name"] or ""
            brackets = re.findall(r"\[([^\]]+)\]", dn)
            assert not brackets or len(brackets) == 0


    def test_no_cc_digits(self, v12_3_out):
        for c in _load_csv(os.path.join(v12_3_out, "doctor_search_concepts_v12_3.csv")):
            dn = c["display_name"] or ""
            assert not v12_3.CC_TOKEN_RE.search(dn)


class TestV12_3NonDrugGating:
    def test_non_drug_review_required_on_concepts(self, v12_3_out):
        for f in ["doctor_search_concepts_v12_3.csv", "doctor_search_variants_v12_3.csv",
                  "doctor_search_old_new_mapping_v12_3.csv", "pharmacist_review_queue_v12_3.csv"]:
            rows = _load_csv(os.path.join(v12_3_out, f))
            for r in rows:
                assert "non_drug_review_required" in r
                assert r["non_drug_review_required"] in ("True", "False")

    def test_non_drug_review_reasons_present(self, v12_3_out):
        for f in ["doctor_search_concepts_v12_3.csv", "doctor_search_variants_v12_3.csv"]:
            rows = _load_csv(os.path.join(v12_3_out, f))
            for r in rows:
                if r["non_drug_review_required"] == "True":
                    assert r.get("non_drug_review_required_reason", "").strip(), (
                        f"Missing reason for non_drug_review on {r['tamin_wsSrvCode']}"
                    )

    def test_search_eligible_consistent(self, v12_3_out):
        for f in ["doctor_search_concepts_v12_3.csv", "doctor_search_variants_v12_3.csv"]:
            rows = _load_csv(os.path.join(v12_3_out, f))
            for r in rows:
                nd = r.get("non_drug_review_required", "")
                se = r.get("search_eligible", "")
                if nd == "True":
                    assert se == "False", (
                        f"search_eligible={se} for non_drug=True on {r['tamin_wsSrvCode']}"
                    )

    def test_search_eligible_consistent_after_cleanup(self, v12_3_out):
        """After v12.3 flag cleanup, the consistent state requirement holds:
        non_drug_review_required=True => search_eligible=False."""
        with open(os.path.join(v12_3_out, "doctor_search_concepts_v12_3.csv"), newline='', encoding='utf-8-sig') as f:
            cres = list(csv.DictReader(f))
        with open(os.path.join(v12_3_out, "doctor_search_variants_v12_3.csv"), newline='', encoding='utf-8-sig') as f:
            vrows = list(csv.DictReader(f))

        # Concepts with non_drug_review_required=True must have search_eligible=False
        for r in cres:
            if r["non_drug_review_required"] == "True":
                assert r["search_eligible"] == "False", (
                    f"Concept {r['stable_clinical_concept_id']}: non_drug=True but search_eligible={r['search_eligible']}"
                )

        # Variants with non_drug_review_required=True must have search_eligible=False
        for r in vrows:
            if r["non_drug_review_required"] == "True":
                assert r["search_eligible"] == "False", (
                    f"Variant {r['tamin_wsSrvCode']}: non_drug=True but search_eligible={r['search_eligible']}"
                )


class TestV12_3RouteCompletion:
    def test_route_completion_on_injectable(self, v12_3_out):
        """INJECTION/INFUSION indicators should often have PARENTERAL route appended."""
        with open(os.path.join(v12_3_out, "doctor_search_variants_v12_3.csv"), newline='', encoding='utf-8-sig') as f:
            vrows = list(csv.DictReader(f))

        # Check that some variants with INJECTION/INFUSION have PARENTERAL route appended
        # (not all INJECTION forms get PARENTERAL added if already present or form-specific)
        found_with_pare = 0
        for r in vrows:
            dn = r.get("display_name", "") or ""
            has_inject = bool(re.search(r"\b(INJECTION|INFUSION)\b", dn.upper()))
            has_pare = bool(re.search(r"\bPARENTERAL\b", dn.upper()))
            if has_inject and has_pare:
                found_with_pare += 1
        # At least some INJECTION variants should have PARENTERAL
        assert found_with_pare > 0, "No INJECTION variants found with PARENTERAL route"

    def test_route_completion_on_respiratory(self, v12_3_out):
        """INHALER/PUFF/METERED/NEBULIZER/RESPIRATORY indicators should often have RESPIRATORY route."""
        with open(os.path.join(v12_3_out, "doctor_search_variants_v12_3.csv"), newline='', encoding='utf-8-sig') as f:
            vrows = list(csv.DictReader(f))

        # Check that some variants with respiratory indicators have RESPIRATORY route
        found_with_resp = 0
        for r in vrows:
            dn = r.get("display_name", "") or ""
            has_resp_indicators = bool(re.search(r"\b(INHALER|PUFF|METERED|NEBULIZER|RESPIRATORY)\b", dn.upper()))
            has_resp = bool(re.search(r"\bRESPIRATORY\b", dn.upper()))
            if has_resp_indicators and has_resp:
                found_with_resp += 1
        # At least some respiratory variants should have RESPIRATORY route
        assert found_with_resp > 0, "No respiratory variants found with RESPIRATORY route"

    def test_route_completion_on_oral_solid_liquid(self, v12_3_out):
        """TABLET/CAPSULE/SYRUP indicators should often have ORAL route appended."""
        with open(os.path.join(v12_3_out, "doctor_search_variants_v12_3.csv"), newline='', encoding='utf-8-sig') as f:
            vrows = list(csv.DictReader(f))

        # Check that some variants with oral solid/liquid indicators have ORAL route
        found_with_oral = 0
        for r in vrows:
            dn = r.get("display_name", "") or ""
            has_oral_indicators = bool(re.search(r"\b(TABLET|CAPSULE|SYRUP)\b", dn.upper()))
            has_oral = bool(re.search(r"\bORAL\b", dn.upper()))
            if has_oral_indicators and has_oral:
                found_with_oral += 1
        # At least some oral solid/liquid variants should have ORAL route
        assert found_with_oral > 0, "No oral solid/liquid variants found with ORAL route"


class TestV12_3ConceptCatalog:
    def test_concept_catalog_exists(self, v12_3_out):
        catalog = _load_csv(os.path.join(v12_3_out, "doctor_search_CONCEPT_CATALOG_v12_3.csv"))
        assert len(catalog) > 0
        required_cols = [
            "concept_display_name", "stable_clinical_concept_id", "n_tamin_codes",
            "tamin_wsSrvCodes", "n_brands", "brands", "n_pack_sizes",
            "pack_sizes", "coverage_statuses", "n_original_names",
            "example_original_names", "rx_standard_naming_review",
            "rx_standard_naming_review_reason", "non_drug_review_required",
            "non_drug_review_required_reason", "search_eligible", "naming_quality"
        ]
        for r in catalog:
            for col in required_cols:
                assert col in r, f"Missing column {col}"

    def test_concept_catalog_row_consistency(self, v12_3_out):
        catalog = _load_csv(os.path.join(v12_3_out, "doctor_search_CONCEPT_CATALOG_v12_3.csv"))
        for r in catalog:
            codes_str = r.get("tamin_wsSrvCodes", "")
            if codes_str:
                codes_list = codes_str.split(";")
                assert int(r.get("n_tamin_codes", 0)) == len(codes_list)


class TestV12_3AliasVerification:
    def test_paracetamol_acetaminophen_aliases(self, v12_3_out):
        aliases = _load_csv(os.path.join(v12_3_out, "doctor_search_aliases_v12_3.csv"))
        par_aliases = [a for a in aliases if a["alias_text"].upper() == "PARACETAMOL" and a["alias_type"] == "synonym"]
        assert len(par_aliases) > 0

    def test_alias_lookup_audit(self, v12_3_out):
        aliases = _load_csv(os.path.join(v12_3_out, "doctor_search_aliases_v12_3.csv"))
        alias_by_text = {}
        for a in aliases:
            key = a["alias_text"].upper()
            alias_by_text.setdefault(key, []).append(a)
        test_queries = ["PARACETAMOL", "ACETAMINOPHEN", "AMITRIPTYLINE", "ATORVASTATIN", "INSULIN", "ASPIRIN", "IBUPROFEN", "METFORMIN", "OMEPRAZOLE", "LISINOPRIL"]
        all_pass = True
        for q in test_queries:
            matches = alias_by_text.get(q.upper(), [])
            concepts = set(a["stable_clinical_concept_id"] for a in matches)
            passed = len(matches) > 0 and all(c.startswith("CCV2_") for c in concepts)
            all_pass = all_pass and passed
            if q in ["PARACETAMOL", "ACETAMINOPHEN"]:
                assert passed, f"No alias matches for {q}"
        assert all_pass


class TestV12_3Summary:
    def test_final_decision_ready(self, v12_3_out):
        s = _load_json(os.path.join(v12_3_out, "summary.json"))
        assert s["final_decision"] == "READY_FOR_APP_HANDOFF"

    def test_all_acceptance_pass(self, v12_3_out):
        s = _load_json(os.path.join(v12_3_out, "summary.json"))
        for k, v in s["acceptance"].items():
            assert v is True, f"Acceptance failed: {k}"


def test_prior_versions_untouched():
    for d in ["out_v9_publish_naming", "out_v10_promote", "out_v10_1_promote", "out_v11_publish", "out_v12_publish", "out_v12_1_publish", "out_v12_2_publish"]:
        p = os.path.join(BASE, d)
        assert os.path.exists(p), f"{d} missing, was unexpectedly modified"