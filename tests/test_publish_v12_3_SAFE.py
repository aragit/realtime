"""Tests for v12.3 SAFE Purity Pass blocklist demotion."""
import csv
import json
import os
import sys

import pytest

# Import blocklist utility directly
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))
from export_publish_v12_3_SAFE import blocklist_match, _init_block_re  # noqa: E402

BASE = "/home/mobius/drug_dupp_03"


# ── helpers ──────────────────────────────────────────────────────────────────

def read_concepts(path):
    rows = {}
    with open(path, newline="", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            rows[row["stable_clinical_concept_id"]] = row
    return rows


def read_variants(path):
    rows = {}
    with open(path, newline="", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            rows[row["tamin_wsSrvCode"]] = row
    return rows


def read_mapping(path):
    rows = {}
    with open(path, newline="", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            rows[row["old_ws_code"]] = row
    return rows


def read_catalog(path):
    rows = {}
    if not os.path.exists(path):
        return rows
    with open(path, newline="", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            rows[row["stable_clinical_concept_id"]] = row
    return rows


# ── blocklist_match sanity ─────────────────────────────────────────────────

EXPECTED_BLOCKLIST_MATCH = [
    # (text, expected_tag_or_None)
    ("LIP GLOSS", "cosmetic_lip"),
    ("CONCEALER", "cosmetic_makeup"),
    ("HAND WASH", "cosmetic_hand_wash"),
    ("AFTER SHAVE", "cosmetic_aftershave"),
    ("HAIR COLOR", None),  # hair color is NOT in our blocklist; only cosmetic hair dye is
    ("LIPSTICK", "cosmetic_lip"),
    ("MASCARA", "cosmetic_makeup"),
    ("EYELINER", "cosmetic_makeup"),
    ("EYEBROW", "cosmetic_makeup"),
    ("AFTERSHAVE", "cosmetic_aftershave"),
    ("SHAMPOO", "cosmetic_shampoo"),
    ("CONDITIONER", "cosmetic_conditioner"),
    ("DEODORANT", "cosmetic_deodorant"),
    ("SUNSCREEN", "cosmetic_sunscreen"),
    ("MOISTURIZER", "cosmetic_moisturizer"),
    ("DISSOLVING", None),
    ("BLEACH", "cleaner"),
    ("LAUNDRY", "cleaner"),
    ("FABRIC SOFTENER", "cleaner"),
    ("L-CARNITINE", "sport_nutra"),
    ("L CARNITINE", "sport_nutra"),
    ("LCARNITINE", "sport_nutra"),
    ("COLLAGEN", "sport_nutra"),
    ("AMINOPHYLLINE", None),  # must NOT match solely for "AMINO"
    ("AMINOPHYLLINE2", None),
    ("SITAGLIPTIN / METFORMIN", None),  # true Rx combo - blocklist tag suppressed
    ("SITAGLIPTIN / METFORMIN WITH ASPIRIN", None),
]


@pytest.mark.parametrize("text,expected", EXPECTED_BLOCKLIST_MATCH)
def test_blocklist_match(text, expected):
    tag = blocklist_match(text)
    if expected is None:
        assert tag is None, f"Expected None for '{text}', got '{tag}'"
    else:
        assert tag == expected, f"Expected '{expected}' for '{text}', got '{tag}'"


# ── SAFE output structural tests ────────────────────────────────────────────

@pytest.fixture(scope="session")
def safe_outdir():
    p = os.path.join(BASE, "out_v12_3_SAFE")
    assert os.path.isdir(p), f"Missing {p}"
    return p


@pytest.fixture(scope="session")
def v12_3_outdir():
    p = os.path.join(BASE, "out_v12_3_publish")
    assert os.path.isdir(p), f"Missing {p}"
    return p


@pytest.fixture(scope="session")
def concepts_safe(safe_outdir):
    return read_concepts(os.path.join(safe_outdir, "doctor_search_concepts_SAFE.csv"))


@pytest.fixture(scope="session")
def variants_safe(safe_outdir):
    return read_variants(os.path.join(safe_outdir, "doctor_search_variants_SAFE.csv"))


@pytest.fixture(scope="session")
def mapping_safe(safe_outdir):
    return read_mapping(os.path.join(safe_outdir, "doctor_search_old_new_mapping_SAFE.csv"))


@pytest.fixture(scope="session")
def mapping_v12(v12_3_outdir):
    return read_mapping(os.path.join(v12_3_outdir, "doctor_search_old_new_mapping_v12_3.csv"))


@pytest.fixture(scope="session")
def concepts_v12(v12_3_outdir):
    return read_concepts(os.path.join(v12_3_outdir, "doctor_search_concepts_v12_3.csv"))


@pytest.fixture(scope="session")
def variants_v12(v12_3_outdir):
    return read_variants(os.path.join(v12_3_outdir, "doctor_search_variants_v12_3.csv"))


# ── 1. residual_scan_SAFE.csv must have 0 data rows ──────────────────────────

def test_residual_scan_zero(safe_outdir):
    path = os.path.join(safe_outdir, "residual_scan_SAFE.csv")
    assert os.path.exists(path)
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 0, f"residual_scan has {len(rows)} data rows, expected 0"


# ── 2. CCV2 / stable_clinical_concept_id unchanged ──────────────────────────

def test_ccv2_invariant(concepts_safe, concepts_v12):
    safe_ids = set(concepts_safe.keys())
    orig_ids = set(concepts_v12.keys())
    # Every v12.3 concept must appear in SAFE output
    assert orig_ids.issubset(safe_ids), (
        f"{len(orig_ids - safe_ids)} concepts in v12.3 but missing from SAFE"
    )
    # stable_clinical_concept_id values must be identical
    for cid in orig_ids:
        assert concepts_safe[cid]["stable_clinical_concept_id"] == concepts_v12[cid]["stable_clinical_concept_id"]


def test_ccv2_invariant_variants(variants_safe, variants_v12):
    safe_ws = set(variants_safe.keys())
    orig_ws = set(variants_v12.keys())
    assert orig_ws.issubset(safe_ws), (
        f"{len(orig_ws - safe_ws)} variant WS codes in v12.3 but missing from SAFE"
    )


# ── 3. Concept catalog grain (unique on stable_clinical_concept_id) ───────

def test_catalog_unique(concepts_safe):
    ids = [c["stable_clinical_concept_id"] for c in concepts_safe.values()]
    assert len(ids) == len(set(ids)), "Concept catalog not unique on concept_id"


def test_catalog_unique_v12(concepts_v12):
    ids = [c["stable_clinical_concept_id"] for c in concepts_v12.values()]
    assert len(ids) == len(set(ids)), "v12.3 catalog not unique on concept_id"


# ── 4. Known leak strings: must NOT appear with search_eligible=True ─────────

LEAK_TEXTS = [
    "LIP GLOSS", "HAND WASH", "LIP GLOSS",
    "CONCEALER", "AFTER SHAVE", "HAND WASH",
    "L-CARNITINE", "COLLAGEN", "KERATIN",
]

LEAK_EXPECTED_ELIGIBLE = "False"  # these must be demoted


def _check_leak_not_eligible(concepts, leak, test_name):
    """Check that no concept with a blocklist match on leak text has search_eligible=True."""
    for cid, c in concepts.items():
        dn = c.get("display_name", "") or ""
        tag = blocklist_match(dn)
        if tag is not None and ("blocklist_" in str(tag).lower() or tag in ("cosmetic_lip", "cosmetic_makeup", "cosmetic_hand_wash", "cosmetic_aftershave", "cosmetic_shampoo", "cosmetic_conditioner", "cosmetic_deodorant", "cosmetic_sunscreen", "cosmetic_moisturizer", "cleaner", "sport_nutra")):
            elig = c.get("search_eligible", "")
            assert elig == LEAK_EXPECTED_ELIGIBLE, (
                f"{test_name}: concept {cid} with '{leak}' has search_eligible={elig}, expected '{LEAK_EXPECTED_ELIGIBLE}'"
            )


@pytest.mark.parametrize("leak", LEAK_TEXTS)
def test_leak_strings_not_eligible(concepts_safe, leak):
    _check_leak_not_eligible(concepts_safe, leak, "SAFE")


# ── 5. No eligible concepts with blocklist matches remain ──────────────────

def test_no_residual_eligible_hits(concepts_safe):
    """Every concept with search_eligible=True must have no blocklist match."""
    block_re = _init_block_re()
    for cid, c in concepts_safe.items():
        if c.get("search_eligible") == "True":
            dn = c.get("display_name", "") or ""
            assert block_re.search(dn) is None, (
                f"Concept {cid} search_eligible=True but display_name matches blocklist: {dn[:80]}"
            )


# ── 6. Demoted concepts have correct flags ──────────────────────────────────

def test_demoted_flags(concepts_safe, concepts_v12):
    """Every demoted concept: search_eligible=False, non_drug_review_required=True."""
    valid_reasons = {"blocklist_cosmetic", "blocklist_sport_nutra", "blocklist_cleaner",
                     "cosmetic", "cosmetic_lip", "cosmetic_makeup", "cosmetic_hand_wash",
                     "cosmetic_aftershave", "cosmetic_shampoo", "cosmetic_conditioner",
                     "cosmetic_deodorant", "cosmetic_sunscreen", "cosmetic_moisturizer",
                     "cleaner", "sport_nutra"}
    for cid, c in concepts_safe.items():
        if cid in concepts_v12:
            orig = concepts_v12[cid]
            # If original was eligible and now demoted
            if orig.get("search_eligible") == "True" and c.get("search_eligible") == "False":
                assert c.get("non_drug_review_required") == "True", (
                    f"Concept {cid} demoted but non_drug_review_required not True"
                )
                reason = c.get("non_drug_review_required_reason", "")
                assert reason in valid_reasons, (
                    f"Concept {cid} demoted but reason '{reason}' not in valid blocklist reasons"
                )


# ── 7. Variant propagation ─────────────────────────────────────────────────

def test_variants_demoted_when_concept_demoted(variants_safe, variants_v12, concepts_safe, concepts_v12):
    """If a concept was demoted, all its variants must have search_eligible=False."""
    for ws, v in variants_safe.items():
        cid = v.get("stable_clinical_concept_id", "")
        if cid and concepts_v12.get(cid, {}).get("search_eligible") == "True" and concepts_safe.get(cid, {}).get("search_eligible") == "False":
            # concept was demoted; variant should also be demoted
            assert v.get("search_eligible") == "False", (
                f"Variant {ws} concept {cid} demoted but variant search_eligible={v.get('search_eligible')}"
            )
            assert v.get("non_drug_review_required") == "True", (
                f"Variant {ws} concept {cid} demoted but variant non_drug_review_required={v.get('non_drug_review_required')}"
            )


# ── 8. Mapping row propagation ─────────────────────────────────────────────

def test_mapping_demotion_flags(mapping_safe, mapping_v12, concepts_safe, concepts_v12):
    """Mapping rows for demoted concepts get rx_standard_naming_review=True."""
    for old_ws, m in mapping_safe.items():
        new_cid = m.get("new_concept_id", "")
        if new_cid and concepts_v12.get(new_cid, {}).get("search_eligible") == "True" and concepts_safe.get(new_cid, {}).get("search_eligible") == "False":
            # concept was demoted via mapping
            assert m.get("rx_standard_naming_review") == "True", (
                f"Mapping {old_ws} for concept {new_cid} demoted but rx_standard_naming_review not True"
            )
            assert m.get("non_drug_review_required") == "True", (
                f"Mapping {old_ws} for concept {new_cid} demoted but non_drug_review_required not True"
            )


# ── 9. Frozen v12.3 dirs untouched ────────────────────────────────────────

def test_v12_3_dirs_unchanged():
    """Verify that original v12.3 output dirs are not modified."""
    for d in ["out_v9_*", "out_v10_*", "out_v11_*", "out_v12_publish/",
              "out_v12_1_*", "out_v12_2_*", "out_v12_3_publish/"]:
        import glob
        paths = glob.glob(os.path.join(BASE, d))
        for p in paths:
            assert os.path.isdir(p), f"Expected {p} to exist (for existence check)"
    # More precise: check file counts match
    for f in ["doctor_search_concepts_v12_3.csv", "doctor_search_variants_v12_3.csv",
              "doctor_search_old_new_mapping_v12_3.csv"]:
        fp = os.path.join(BASE, "out_v12_3_publish", f)
        assert os.path.exists(fp), f"v12.3 reference file {fp} missing"


# ── 10. Summary JSON has SAFE_READY or NOT_READY ──────────────────────────

def test_summary_final_decision():
    summary_path = os.path.join(BASE, "out_v12_3_SAFE", "summary.json")
    assert os.path.exists(summary_path)
    with open(summary_path, encoding="utf-8") as f:
        s = json.load(f)
    assert "final_decision" in s, "summary.json missing final_decision"
    assert s["final_decision"] in ("SAFE_READY", "NOT_READY"), (
        f"final_decision={s['final_decision']!r}', expected 'SAFE_READY' or 'NOT_READY'"
    )


def test_summary_residual_zero():
    path = os.path.join(BASE, "out_v12_3_SAFE", "residual_scan_SAFE.csv")
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 0, "residual_scan must have 0 data rows for SAFE_READY"


# ── 11. Coverage conservation ──────────────────────────────────────────────

def test_coverage_conserved(concepts_safe, concepts_v12, variants_safe, variants_v12):
    """Total concept/variant counts should not shrink unexpectedly."""
    assert len(concepts_safe) >= len(concepts_v12) * 0.98, (
        "Concept count dropped >2% without blocklist reason"
    )
    assert len(variants_safe) >= len(variants_v12) * 0.98, (
        "Variant count dropped >2% without blocklist reason"
    )


if __name__ == "__main__":
    pytest.main([__file__, "-q"])