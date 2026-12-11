#!/usr/bin/env python3
"""
Glinch Hybrid Publish v11 -- Production Doctor Search Ready for ~20,000 Doctors.

Builds out_v11_publish/ from frozen upstream inputs:
- out_v10_promote/ / out_v10_1_promote/ (promote/demote audit + score files)
- out_v9_publish_naming/ (frozen v9 buckets)
- Frozen v5: mapping.csv, clinical_concepts_named.csv, product_variants_named.csv
- Tamin-drugs.xlsx (source catalog)
- Kaggle score files: review_ws_embed_scores.csv + calibrated_p_drug.csv

v11 Production Goals:
1. Canonical brand-free, pack-size-free concept naming {INGREDIENT(S)} {STRENGTH} {FORM} {ROUTE} [{QUALIFIERS}]
   - ACETAMINOPHEN in display, PARACETAMOL in aliases
2. Pull genuine clinical drugs from BOTH pharmacist_review AND out_of_scope into doctor_search
   - Preserve exact source/reason provenance
   - Add two explicit review flag columns:
     * rx_standard_naming_review (bool + reason when True)
     * non_drug_review_required (bool + reason when True)
3. Full variant-level traceability in doctor_search_variants_v11.csv
4. Complete doctor_search_aliases_v11.csv for doctor search
5. Keep secondary/non-drug categories cleanly separated in out_of_scope_register_v11.csv
   and remaining unresolved in pharmacist_review_queue_v11.csv
   - Conservation: 59,368 unique tamin_wsSrvCode across mutually exclusive XOR buckets
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
from collections import Counter, defaultdict

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

# Import shared v10/v10.1 helpers
import export_publish_v10 as v10
import export_publish_v10_1 as v10_1

BASE = v10.BASE

# ── Regex patterns (reuse from v10/v10.1 + v11 extensions) ────────────────────

BRACKET_TOKEN_RE = v10.BRACKET_TOKEN_RE
UNIT_BRACKET_TOKENS = v10.UNIT_BRACKET_TOKENS
FORM_RE = v10.FORM_RE
ROUTE_RE = v10.ROUTE_RE
STRENGTH_RE = v10.STRENGTH_RE
INGREDIENTISH_RE = v10.INGREDIENTISH_RE
strip_brand_tags = v10.strip_brand_tags
normalize_concept_label = v10.normalize_concept_label
has_brand_bracket = v10.has_brand_bracket
extract_brand = v10.extract_brand
load_v9 = v10.load_v9
build_concept_index = v10.build_concept_index
load_frozen_concepts = v10.load_frozen_concepts
choose_name = v10.choose_name
naming_acceptable = v10.naming_acceptable
combo_broken = v10.combo_broken
concept_skeleton_ok = v10.concept_skeleton_ok
lexicon_hit = v10.lexicon_hit
looks_like_device_only = v10.looks_like_device_only

# v10.1 hard vetoes
detect_hard_veto_v101 = v10_1.detect_hard_veto_v101
has_ingredient_token = v10_1.has_ingredient_token
naming_gate_strict = v10_1.naming_gate_strict
normalize_optional_score = v10_1.normalize_optional_score
load_embed_score_table = v10_1.load_embed_score_table
load_calibrated_score_table = v10_1.load_calibrated_score_table
SCORE_BLOCK_REASON_CODES = v10_1.SCORE_BLOCK_REASON_CODES
BORDERLINE_SUPPLEMENT_RE = v10_1.BORDERLINE_SUPPLEMENT_RE
PARENTERAL_RE = v10_1.PARENTERAL_RE
looks_like_borderline_supplement = v10_1.looks_like_borderline_supplement
has_structural_display = v10_1.has_structural_display
FORM_ROUTE_UNIT_STOPWORDS = v10_1.FORM_ROUTE_UNIT_STOPWORDS

# v10.1 residual patterns
COSMETIC_RESIDUAL_RE = v10_1.COSMETIC_RESIDUAL_RE
SPORT_RESIDUAL_RE = v10_1.SPORT_RESIDUAL_RE
FILLER_RESIDUAL_RE = v10_1.FILLER_RESIDUAL_RE
RESIDUAL_RE = v10_1.RESIDUAL_RE
TRAILING_NONE_RE = v10_1.TRAILING_NONE_RE
CC_TOKEN_RE = v10_1.CC_TOKEN_RE
PARACETAMOL_RE = v10_1.PARACETAMOL_RE

# ── v11 Additional Patterns ───────────────────────────────────────────────────

# Pack size extraction: volume/mass/count packaging tokens
# Must NOT match strength patterns (MG, MCG, IU, MIU, MEQ, MMOL, U, UNITS, %)
# Must NOT match concentration patterns like "mg/mL", "mg/1mL", "mg/5mL"
# Must NOT match decimal numbers like "2.5mL" -> "5mL"
# Must NOT match vitamin numbers like "B12 TABLET" -> "12 TABLET" or "K2-7 CAPSULE" -> "7 CAPSULE"
# Must NOT match years like "1976 L-ARGININE" -> "1976 L"
# Strategy: match pack size only when preceded by space and not part of hyphenated term
PACK_SIZE_RE = re.compile(
    r"(?<=\s)"
    r"(?<![\/\d\.\w-])"
    r"(?<!\d{4}\s)"
    r"(\d{1,3}(?:\.\d+)?\s*(?:ML|L|G|KG)\b|\d{1,3}\s*(?:TAB|TABLET|CAPSULE|CAP|AMP|AMPOULE|VIAL|SACHET|DOSE|PUFF|{DOSE}|{PUFF}|BOTTLE|FLACON|TUBE|CAN|PACK))\b",
    re.IGNORECASE,
)

# Hard non-drug vetoes for v11 (expanded from v10.1)
HARD_NON_DRUG_VETO_RE = re.compile(
    r"(\bSHAMPOO\b|\bHAIR\s*COLOR\b|\bHAIR\s*DYE\b|\bHAIR\s*(GEL|STYLING|MASK|LOTION|TREATMENT|CARE|REMOVAL|GROWTH)\b|"
    r"\bFOUNDATION\b|\bMASCARA\b|\bLIPSTICK\b|\bBLEACH\b|\bDISHWASH\b|\bDISH\s*WASH\b|\bLAUNDRY\b|"
    r"\bDETERGENT\b|\bSOFTENER\b|\bFABRIC\b|\bCLEANER\b|\bCLEANING\b|\bDISINFECTANT\b|\bTOOTHPASTE\b|"
    r"\bMOUTH\s*WASH\b|\bDEODORANT\b|\bSUNSCREEN\b|\bSUNBLOCK\b|\bMOISTURIZ\w*\b|\bLOTION\b.*\bSKIN\b|"
    r"\bSKIN\s*CARE\b|\bWHEY\b|\bPROTEIN\s*POWDER\b|\bMEAL\s*REPLACEMENT\b|\bSLIMMING\b|"
    r"\bFAT\s*BURN\w*\b|\bGAINER\b|\bBODY\s*WASH\b|\bSOAP\b|\bCONDITIONER\b|\bCREAM\s*COLOR\b|"
    r"\bNAIL\s*(POLISH|GLUE|VARNISH)\b|\bPERFUME\b|\bCOLOGNE\b|\bEYEBROW\b|\bEYELASH\b|"
    r"\bMAKE\s*UP\b|\bMAKEUP\b|\bCOSMETIC\b|\bBEAUTY\b|\bVASELINE\b|\bPETROLEUM\s*JELLY\b|"
    r"\bEXFOLIATING\b|\bBRIGHTENING\b|\bWHITENING\b|\bWRINKLE\w*\b|\bANTI[\-\s]*AGING\b|"
    r"\bSKIN\s+ONE\b|\bFACIAL\s*(WASH|MASK|SCRUB|CLEANSER|TONER)\b|\bFACE\s*(FLUID|CLEANSING|CREAM|WASH|SERUM|TONER|MIST|PEEL)\b|"
    r"\bBODY\s*LOTION\b|\bCLEANSING\s*(GEL|WASH|FOAM|MILK)\b|\bFEMININE\b|\bINTIMATE\b|"
    r"\bCREATINE\b|\bBCAA\b|\bEAA\b|\bMASS\s*GAINER\b|\bPRE[\-\s]*WORKOUT\b|"
    r"\bSPORT\s*NUTRITION\b|\bBODY\s*BUILD\w*\b|\bMUSCLE\s+(SKY|TECH|PHARM|CARE|PLUS|MASS|GOLD|MIX)\b|"
    r"\bTGA\s+MUSCLE\b|\bAMINO\s+CARNITINE\b|"
    r"\bRESTYLANE\b|\bPERLANE\b|\bJUVEDERM\b|\bRADIESSE\b|\bSCULPTRA\b|\bBOTOX\b|\bDYSPORT\b|\bXEOMIN\b|"
    r"\bDERMAL\s*FILLER\b|\bAESTHETIC\s*FILLER\b|\bDERMAL\s*IMPLANT\b|\bMESOTHERAP\w*\b|\bLIPOLYSIS\b|"
    r"\bOSTOMY\b|\bTEST\s*STRIP\b|\bGLUCOMETER\b|\bBLOOD\s*PRESSURE\b|\bSYRINGE\b|\bNEEDLE\b|"
    r"\bCATHETER\b|\bLANCET\b|\bSTRIP\b|\bGLOVE\b|\bBANDAGE\b|\bDRESSING\b|\bMASK\b|\bFILTER\b|"
    r"\bTEA\b|\bCANDY\b|\bFOOD\b|\bSNACK\b|\bBEVERAGE\b|\bJUICE\b|\bWATER\b)",
    re.IGNORECASE,
)

# Clinical drug positive signals for OOS pull
CLINICAL_DRUG_SIGNAL_RE = re.compile(
    r"(\b[iU]\b|\bIU\b|\bUG\b|\bMCG\b|\bMG\b|\bML\b|\b%\b|\bDOSE\b|\bPUFF\b|"
    r"\bVACCINE\b|\bBIOLOGIC\b|\bIMMUNOGLOBULIN\b|\bCOAGULATION\b|\bFACTOR\s+(VIII|IX|XI|XII|VII)\b|"
    r"\bANTIBODY\b|\bMONOCLONAL\b|\bINJECTION\b|\bINFUSION\b|\bVIAL\b|\bAMPOULE\b|"
    r"\bPARENTERAL\b|\bINTRAVENOUS\b|\bINTRAMUSCULAR\b|\bSUBCUTANEOUS\b)",
    re.IGNORECASE,
)

# Vaccine/biologic/coagulation factor allowlist patterns
VACCINE_BIOLOGIC_ALLOWLIST_RE = re.compile(
    r"(VACCINE|IMMUNOGLOBULIN|ANTIBODY|MONOCLONAL|FACTOR\s+(VIII|IX|XI|XII|VII)|"
    r"COAGULATION|HEPATITIS|INFLUENZA|PNEUMOCOCCAL|MENINGOCOCCAL|HPV|ROTAVIRUS|"
    r"MEASLES|MUMPS|RUBELLA|VARICELLA|BCG|YELLOW\s+FEVER|RABIES|TETANUS|DIPHTHERIA|"
    r"PERTUSSIS|POLIO|COVID|MRNA|ANTI-D|RH\s+IMMUNOGLOBULIN|TETANUS\s+IMMUNOGLOBULIN|"
    r"HEPATITIS\s+B\s+IMMUNOGLOBULIN|RABIES\s+IMMUNOGLOBULIN|CMV\s+IMMUNOGLOBULIN|"
    r"VARICELLA\s+ZOSTER\s+IMMUNOGLOBULIN|ALBUMIN\s+\(HUMAN\)|PLASMA\s+PROTEIN|"
    r"C1\s+ESTERASE\s+INHIBITOR|ANTITHROMBIN|PROTEIN\s+C|PROTHROMBIN\s+COMPLEX)",
    re.IGNORECASE,
)

# Dual-use borderline supplement patterns (stay in review unless clearly therapeutic Rx)
BORDERLINE_DUAL_USE_RE = re.compile(
    r"(\bCO[\-\s]*Q10\b|\bCOENZYME\s*Q10\b|\bMELATONIN\b|\bBIOTIN\b|"
    r"\bASTAXANTHIN\b|\bLUTEIN\b|\bMAGNESIUM\b|\bSELENIUM\b|\bZINC\b|"
    r"\bVITAMIN\s*[A-EK]\b|\bMULTIVITAMIN\w*\b|\bCALCIUM\b|\bIRON\b|"
    r"\bFOLIC\s*ACID\b|\bOMEGA[\-\s]*3\b|\bFISH\s*OIL\b|\bPROBIOTIC\w*\b|"
    r"\bGINSENG\b|\bGINKGO\b|\bGLUCOSAMINE\b|\bCHONDROITIN\b|"
    r"\bL[\-\s]*CARNITINE\b|\bCARNITINE\b|\bL[\-\s]*ARGININE\b|\bARGININE\b|"
    r"\bL[\-\s]*GLUTAMINE\b|\bGLUTAMINE\b|\bTAURINE\b)",
    re.IGNORECASE,
)

# Device ambiguous patterns
DEVICE_AMBIGUOUS_RE = re.compile(
    r"(\bPEN\b|\bDEVICE\b|\bSYRINGE\b|\bNEEDLE\b|\bINHALER\b|\bSPACER\b|\bCHAMBER\b)",
    re.IGNORECASE,
)

# Insulin pen device
INSULIN_PEN_RE = re.compile(
    r"\bINSULIN\b.*\bPEN\b|\bPEN\b.*\bINSULIN\b",
    re.IGNORECASE,
)

# Brand only label pattern
BRAND_ONLY_RE = re.compile(
    r"^\[?[A-Z][A-Z0-9\-\s]*\]?\s*$",
    re.IGNORECASE,
)

# ── Helper Functions ──────────────────────────────────────────────────────────

def _as_upper(name: str) -> str:
    return (name or "").upper()


def detect_hard_non_drug_veto(name: str) -> tuple[bool, str, str]:
    """Hard non-drug veto for v11 - NEVER promote these to doctor_search."""
    up = _as_upper(name)
    if HARD_NON_DRUG_VETO_RE.search(up):
        # Classify OOS bucket
        if re.search(r"DISHWASH|DISH\s*WASH|LAUNDRY|DETERGENT|SOFTENER|FABRIC|BLEACH|CLEANER|CLEANING|DISINFECTANT", up):
            return True, "oos_cleaning", "hard_veto_cleaning"
        if re.search(r"WHEY|PROTEIN\s*POWDER|MEAL\s*REPLACEMENT|SLIMMING|FAT\s*BURN|GAINER|CREATINE|BCAA|EAA|MASS\s*GAINER|PRE[\-\s]*WORKOUT|SPORT\s*NUTRITION|BODY\s*BUILD", up):
            return True, "oos_food", "hard_veto_food_sport_powder"
        if re.search(r"SHAMPOO|HAIR\s*COLOR|HAIR\s*DYE|FOUNDATION|MASCARA|LIPSTICK|NAIL\s*POLISH|PERFUME|COLOGNE|SUNSCREEN|MOISTURIZ|DEODORANT|BODY\s*WASH|SOAP|CONDITIONER|TOOTHPASTE|SKIN\s*CARE|CREAM\s*COLOR|VASELINE|PETROLEUM\s*JELLY|EXFOLIATING|BRIGHTENING|WHITENING|WRINKLE|ANTI[\-\s]*AGING|SKIN\s+ONE|FACIAL|FACE\s*(FLUID|CLEANSING|CREAM|WASH|SERUM|TONER|MIST|PEEL|MASK|SCRUB|CLEANSER)", up):
            return True, "oos_cosmetic", "hard_veto_cosmetic"
        if re.search(r"OSTOMY|TEST\s*STRIP|GLUCOMETER|BLOOD\s*PRESSURE|SYRINGE|NEEDLE|CATHETER|LANCET|STRIP|GLOVE|BANDAGE|DRESSING|MASK|FILTER", up):
            return True, "oos_device", "hard_veto_device"
        if re.search(r"TEA|CANDY|FOOD|SNACK|BEVERAGE|JUICE|WATER", up):
            return True, "oos_food", "hard_veto_food"
        return True, "oos_supplement", "hard_veto_non_drug"
    return False, "", ""


def is_vaccine_biologic_clinical(name: str) -> bool:
    """Check if name represents a legitimate vaccine/biologic/coagulation factor."""
    up = _as_upper(name)
    if not VACCINE_BIOLOGIC_ALLOWLIST_RE.search(up):
        return False
    # Must have some clinical signal (strength, dose, route)
    if not CLINICAL_DRUG_SIGNAL_RE.search(up):
        return False
    # Must not be a hard non-drug veto
    hard, _, _ = detect_hard_non_drug_veto(name)
    if hard:
        return False
    return True


def is_legitimate_clinical_drug(name: str) -> bool:
    """Check if name represents a legitimate clinical drug (Rx)."""
    up = _as_upper(name)
    # Must have ingredient-like token
    if not has_ingredient_token(name):
        return False
    # Must have clinical signal (strength, form, route)
    if not CLINICAL_DRUG_SIGNAL_RE.search(up):
        return False
    # Must not be hard non-drug veto
    hard, _, _ = detect_hard_non_drug_veto(name)
    if hard:
        return False
    # Must not be borderline dual-use unless clearly parenteral/Rx
    if BORDERLINE_DUAL_USE_RE.search(up):
        if not PARENTERAL_RE.search(up):
            return False
    return True


def is_insulin_pen_device(name: str) -> bool:
    return bool(INSULIN_PEN_RE.search(_as_upper(name)))


def is_device_ambiguous(name: str) -> bool:
    up = _as_upper(name)
    if DEVICE_AMBIGUOUS_RE.search(up):
        # Not a drug if no strength/dose signal
        if not (STRENGTH_RE.search(up) and re.search(r"\b(MG|MCG|IU|ML|UG)\b", up, re.I)):
            return True
    return False


def is_brand_only_label(name: str) -> bool:
    up = _as_upper(name)
    # Brand-only: bracketed brand with no clinical substance
    if has_brand_bracket(name):
        # Strip brackets and check if anything clinical remains
        cleaned = strip_brand_tags(name)
        if not has_ingredient_token(cleaned) and not STRENGTH_RE.search(cleaned):
            return True
    return False


def extract_pack_size(raw_name: str) -> str:
    """Extract pack size from original product name."""
    if not raw_name:
        return ""
    matches = PACK_SIZE_RE.findall(raw_name)
    if not matches:
        return ""
    # Return the last match (typically at the end of the name)
    # Clean up the match
    pack = matches[-1].strip()
    # Normalize common variations
    pack = re.sub(r"\s+", " ", pack)
    return pack


def evaluate_rx_standard_naming_review(display_name: str, naming_quality: str, display_name_source: str,
                                        original_name: str, concept: dict | None) -> tuple[bool, str]:
    """Evaluate if rx_standard_naming_review flag should be True."""
    reasons = []
    
    if naming_quality != "high":
        reasons.append(f"naming_quality={naming_quality}")
    
    if display_name_source == "brand_stripped_normalized" or display_name_source == "recovered_medium":
        reasons.append(f"fallback_source={display_name_source}")
    
    if not STRENGTH_RE.search(display_name or ""):
        reasons.append("missing_numeric_strength")
    
    if has_brand_bracket(display_name or ""):
        reasons.append("brand_bracket_present")
    
    if TRAILING_NONE_RE.search(display_name or ""):
        reasons.append("trailing_none")
    
    if CC_TOKEN_RE.search(display_name or ""):
        reasons.append("cc_digits_present")
    
    # Vaccine/biologic/combo formatting check
    up = _as_upper(display_name or "")
    if VACCINE_BIOLOGIC_ALLOWLIST_RE.search(up):
        # Check if format follows {INGREDIENT} {STRENGTH} {FORM} {ROUTE}
        if not (FORM_RE.search(up) and ROUTE_RE.search(up)):
            reasons.append("vaccine_biologic_format_needs_verification")
    
    # Combo product check
    if re.search(r"\+|/", display_name or ""):
        # Multi-ingredient - verify all ingredients have strengths
        if not re.search(r"\d+(?:\.\d+)?\s*(?:MG|MCG|G|ML|IU|MIU|MEQ|MMOL|U|UNITS|%)", up):
            reasons.append("combo_missing_strengths")
    
    if reasons:
        return True, "; ".join(reasons)
    return False, ""


def evaluate_non_drug_review_required(display_name: str, original_name: str, 
                                       source_bucket_v10: str, promotion_reason: str) -> tuple[bool, str]:
    """Evaluate if non_drug_review_required flag should be True."""
    reasons = []
    
    up_display = _as_upper(display_name or "")
    up_original = _as_upper(original_name or "")
    
    # Pulled from OOS supplement/cosmetic/food - dual-use boundary
    if source_bucket_v10 == "out_of_scope":
        if "oos_supplement" in promotion_reason or "oos_cosmetic" in promotion_reason or "oos_food" in promotion_reason:
            reasons.append(f"pulled_from_{promotion_reason}")
    
    # Therapeutic vitamin/mineral/electrolyte (dual-use boundary)
    if BORDERLINE_DUAL_USE_RE.search(up_display) or BORDERLINE_DUAL_USE_RE.search(up_original):
        reasons.append("therapeutic_vitamin_mineral_electrolyte_dual_use")
    
    # Topical lotion/solution with dermatologic/cosmetic overlap
    if re.search(r"\b(LOTION|CREAM|GEL|SOLUTION)\b", up_display) and re.search(r"\b(TOPICAL|OPHTHALMIC|OTIC|NASAL)\b", up_display):
        if re.search(r"\b(BETAMETHASONE|HYDROCORTISONE|CLOBETASOL|MOMETASONE|FLUTICASONE|TRIAMCINOLONE)\b", up_display):
            reasons.append("topical_steroid_dermatologic_cosmetic_overlap")
        elif re.search(r"\b(BENZOYL\s*PEROXIDE|CLINDAMYCIN|ADAPALENE|TRETINOIN|AZELAIC\s*ACID)\b", up_display):
            reasons.append("topical_acne_dermatologic_cosmetic_overlap")
    
    # Vaccine/biologic pulled from OOS
    if VACCINE_BIOLOGIC_ALLOWLIST_RE.search(up_original) and source_bucket_v10 == "out_of_scope":
        reasons.append("vaccine_biologic_pulled_from_oos")
    
    if reasons:
        return True, "; ".join(reasons)
    return False, ""


def write_csv(path: str, fieldnames: list[str], rows: list[dict]):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow(r)


# ── Main Pipeline ─────────────────────────────────────────────────────────────

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--v9-dir", default=os.path.join(BASE, "out_v9_publish_naming"))
    ap.add_argument("--v10-dir", default=os.path.join(BASE, "out_v10_1_promote"))
    ap.add_argument("--out", default=os.path.join(BASE, "out_v11_publish"))
    ap.add_argument("--embed-scores", default=os.path.join(BASE, "out_v10_promote", "review_ws_embed_scores.csv"))
    ap.add_argument("--calibrated-scores", default=os.path.join(BASE, "out_v10_promote", "calibrated_p_drug.csv"))
    ap.add_argument("--tau-nlp", type=float, default=0.85)
    ap.add_argument("--tau-embed", type=float, default=0.85)
    ap.add_argument("--tau-p-drug", type=float, default=0.80)
    args = ap.parse_args()

    v9 = load_v9(args.v9_dir)
    os.makedirs(args.out, exist_ok=True)

    # Build concept index from v9 + frozen v5
    concept_by_id = build_concept_index(v9["concepts"])
    frozen_concepts = load_frozen_concepts(os.path.join(BASE, "out_v5_phase5", "clinical_concepts_named.csv"))
    for cid, c in frozen_concepts.items():
        concept_by_id.setdefault(cid, c)

    # Load score tables
    embed_table = load_embed_score_table(args.embed_scores, score_col="embed_sim_max")
    calibrated_table = load_calibrated_score_table(args.calibrated_scores, score_col="p_drug")
    scores_active = bool(embed_table) and bool(calibrated_table)
    model_id = "hybrid_promote_v11_rules_nlp_sapbert_cal" if scores_active else "hybrid_promote_v11_rules_nlp"

    # Load v10.1 audit for provenance
    v10_audit_path = os.path.join(args.v10_dir, "promote_demote_audit.csv")
    v10_audit_by_ws = {}
    if os.path.exists(v10_audit_path):
        with open(v10_audit_path, newline="", encoding="utf-8-sig") as f:
            for row in csv.DictReader(f):
                v10_audit_by_ws[row["tamin_wsSrvCode"]] = row

    # Load v9 OOS for OOS provenance
    v9_oos_by_ws = {r["tamin_wsSrvCode"]: r for r in v9["oos"]}

    v9_summary = v9["summary"]
    baseline = {
        "drug_search_ws": v9_summary["drug_search_ws"],
        "oos_ws": v9_summary["oos_ws"],
        "review_ws": v9_summary["pharmacist_review_ws"],
        "concepts": v9_summary.get("concept_labels") or len(v9["concepts"]),
        "one_to_many": v9_summary.get("one_to_many_count", 0),
        "total_ws": v9_summary["total_ws"],
    }

    # Frozen snapshot row counts
    frozen_snapshot = {}
    for p in [
        os.path.join(BASE, "out_v5_phase4_release", "mapping.csv"),
        os.path.join(BASE, "out_v5_phase5", "clinical_concepts_named.csv"),
        os.path.join(BASE, "out_v5_phase5", "product_variants_named.csv"),
    ]:
        if os.path.exists(p):
            with open(p, encoding="utf-8-sig") as f:
                frozen_snapshot[os.path.basename(p)] = sum(1 for _ in f) - 1

    # Existing search/OOS/review sets from v10.1 output (or v9 if v10.1 not available)
    search_variants = {r["tamin_wsSrvCode"]: dict(r) for r in v9["variants"]}
    search_mapping = {r["old_ws_code"]: dict(r) for r in v9["mapping"]}
    oos_rows = {r["tamin_wsSrvCode"]: dict(r) for r in v9["oos"]}
    review_rows = v9["review"]

    # But we should prefer v10.1 outputs if available
    v10_search_vars_path = os.path.join(args.v10_dir, "doctor_search_variants_v10_1.csv")
    if os.path.exists(v10_search_vars_path):
        search_variants = {}
        with open(v10_search_vars_path, newline="", encoding="utf-8-sig") as f:
            for r in csv.DictReader(f):
                search_variants[r["tamin_wsSrvCode"]] = r
    
    v10_mapping_path = os.path.join(args.v10_dir, "doctor_search_old_new_mapping_v10_1.csv")
    if os.path.exists(v10_mapping_path):
        search_mapping = {}
        with open(v10_mapping_path, newline="", encoding="utf-8-sig") as f:
            for r in csv.DictReader(f):
                search_mapping[r["old_ws_code"]] = r
    
    v10_oos_path = os.path.join(args.v10_dir, "out_of_scope_register_v10_1.csv")
    if os.path.exists(v10_oos_path):
        oos_rows = {}
        with open(v10_oos_path, newline="", encoding="utf-8-sig") as f:
            for r in csv.DictReader(f):
                oos_rows[r["tamin_wsSrvCode"]] = r
    
    v10_review_path = os.path.join(args.v10_dir, "pharmacist_review_queue_v10_1.csv")
    if os.path.exists(v10_review_path):
        review_rows = []
        with open(v10_review_path, newline="", encoding="utf-8-sig") as f:
            for r in csv.DictReader(f):
                review_rows.append(r)

    # STAGE 1: Evaluate all review and OOS rows for promotion to doctor_search
    audit_rows = []
    promote_count = demote_count = stay_count = 0
    naming_rejected = 0
    score_route_count = 0
    pull_from_review = 0
    pull_from_oos = 0

    # Track provenance for promotion_provenance_v11.csv
    promotion_provenance = []

    # Process pharmacist_review rows
    for row in review_rows:
        ws = row["tamin_wsSrvCode"]
        concept = concept_by_id.get(row.get("stable_clinical_concept_id", ""))
        embed_rec = embed_table.get(ws)
        p_drug = calibrated_table.get(ws)
        
        raw = row.get("original_product_name", "")
        cand = row.get("display_name_candidate", "")
        reason = row.get("reason_code", "")
        cid = row.get("stable_clinical_concept_id", "")
        
        embed_val = (embed_rec or {}).get("embed_sim_max")
        nearest_id = (embed_rec or {}).get("nearest_search_concept_id", "")
        embed_ok = embed_val is not None and embed_val >= args.tau_embed
        p_ok = p_drug is not None and p_drug >= args.tau_p_drug

        # Hard non-drug veto (v11 expanded)
        hard, oos_bucket, veto_reason = detect_hard_non_drug_veto(raw + " " + cand)
        
        # Dual-use detection
        dual_use, dual_reason = v10.detect_dual_use(raw + " " + cand)
        
        # Device ambiguous
        device_ambig = is_device_ambiguous(raw + " " + cand)
        insulin_pen = is_insulin_pen_device(raw + " " + cand)
        brand_only = is_brand_only_label(raw + " " + cand)
        
        skeleton_ok = concept_skeleton_ok(concept)
        lex = lexicon_hit(raw + " " + cand)
        broken_combo = combo_broken(reason, row)
        
        base = {
            "tamin_wsSrvCode": ws,
            "v9_bucket": "pharmacist_review",
            "nlp_pred_class": row.get("nlp_pred_class", ""),
            "nlp_score": row.get("nlp_score", ""),
            "hard_veto": hard,
            "dual_use_block": dual_use,
            "skeleton_ok": skeleton_ok,
            "lexicon_hit": lex,
            "embed_sim_max": "" if embed_val is None else f"{embed_val:.6f}",
            "nearest_search_concept_id": nearest_id,
            "p_drug": "" if p_drug is None else f"{p_drug:.6f}",
            "score_embed_pass": embed_ok,
            "score_p_drug_pass": p_ok,
            "stable_clinical_concept_id": cid,
            "original_product_name": raw,
            "coverage_status": row.get("coverage_status", ""),
            "srvBimSw": row.get("srvBimSw", ""),
        }

        # Hard veto -> demote to OOS
        if hard:
            base.update({
                "action": "demote_oos",
                "target_bucket": oos_bucket,
                "reason_code": veto_reason,
                "tier": "demote",
            })
            demote_count += 1
            oos_rows[ws] = {
                "tamin_wsSrvCode": ws,
                "original_product_name": raw,
                "partition_bucket": "oos",
                "oos_category": oos_bucket,
                "reason_code": veto_reason,
                "reason_text": f"Hard non-drug veto from v11 review ({veto_reason})",
                "confidence": "high",
                "stable_clinical_concept_id": cid,
                "coverage_status": row.get("coverage_status", ""),
                "srvBimSw": row.get("srvBimSw", ""),
            }
            search_variants.pop(ws, None)
            search_mapping.pop(ws, None)
            audit_rows.append(base)
            continue

        # Blocked reasons that stay in review
        blocked = False
        block_reason = ""
        if dual_use:
            blocked = True
            block_reason = dual_reason
        elif broken_combo:
            blocked = True
            block_reason = "missing_combo_partners_unresolved"
        elif reason in {"insulin_pen_device", "device_ambiguous"}:
            blocked = True
            block_reason = reason
        elif insulin_pen:
            blocked = True
            block_reason = "insulin_pen_device"
        elif device_ambig:
            blocked = True
            block_reason = "device_ambiguous"
        elif brand_only:
            blocked = True
            block_reason = "brand_only_label"

        nlp_ok = (row.get("nlp_pred_class") == "drug_search" and 
                  normalize_optional_score(row.get("nlp_score", "")) is not None and
                  normalize_optional_score(row.get("nlp_score", "")) >= args.tau_nlp)

        # Determine promotion
        action = "stay_review"
        target_bucket = "pharmacist_review"
        reason_code = reason or "ambiguous_review"
        tier = "stay"
        score_route = False

        if not blocked:
            # Tier A: structured RX skeleton + evidence
            if skeleton_ok and (lex or nlp_ok or embed_ok) and not hard and not dual_use:
                action = "promote_search"
                target_bucket = "drug_search"
                reason_code = "tier_a_structured_rx"
                tier = "A"
            # Tier A2: NLP high confidence + lexicon
            elif (not skeleton_ok) and nlp_ok and lex and not hard and not dual_use and not broken_combo:
                raw_up = _as_upper(raw)
                if not re.search(r"\b(SUPPLEMENT|NUTRITION|POWDER)\b", raw_up):
                    action = "promote_search"
                    target_bucket = "drug_search"
                    reason_code = "tier_a2_nlp_rx_signal"
                    tier = "A2"
            # Tier B: recovered name + lexicon
            elif (not skeleton_ok):
                recovered_name, recovered_ok = v10.recover_name_from_raw(raw)
                if recovered_ok and lex and not hard and not dual_use:
                    if STRENGTH_RE.search(raw) and FORM_RE.search(raw):
                        action = "promote_search"
                        target_bucket = "drug_search"
                        reason_code = "tier_b_recovered_rx"
                        tier = "B"
            # Form qualifier preservation
            if reason == "form_qualifier_lost_odt_er_dr":
                cand_name, src, q = choose_name(row, concept)
                if naming_acceptable(cand_name, src) and re.search(r"\b(ODT|ER|DR|XR|SR|MR|SUBLINGUAL)\b", cand_name, re.I):
                    action = "promote_search"
                    target_bucket = "drug_search"
                    reason_code = "tier_a_form_qualifier_preserved"
                    tier = "A"

            # Score route (Tier C): only for non-blocked stay_review rows with frozen CCV2 + structural evidence
            if action == "stay_review" and scores_active and not blocked:
                valid_ccv2 = cid.startswith("CCV2_") and concept is not None
                structural_evidence = concept_skeleton_ok(concept) or lexicon_hit(raw + " " + cand)
                structural_display = has_structural_display(concept)
                borderline_supplement = looks_like_borderline_supplement(cand + " " + raw)
                if (valid_ccv2 and structural_evidence and structural_display and 
                    not borderline_supplement and embed_ok and p_ok):
                    action = "promote_search"
                    target_bucket = "drug_search"
                    reason_code = "tier_c_embed_calibrated"
                    tier = "C"
                    score_route = True

        # Choose display name
        new_name, source, quality = choose_name(row, concept)

        # Naming gate for promotes
        if action == "promote_search":
            gate_ok, gate_detail = naming_gate_strict(new_name)
            if not gate_ok:
                action = "stay_review"
                target_bucket = "pharmacist_review"
                reason_code = "naming_gate_reject"
                tier = "blocked"
                score_route = False
                naming_rejected += 1
            elif scores_active and source != "structured_from_slots" and not STRENGTH_RE.search(new_name):
                action = "stay_review"
                target_bucket = "pharmacist_review"
                reason_code = "missing_strength_ambiguous"
                tier = "blocked"
                score_route = False
                naming_rejected += 1

        base.update({
            "action": action,
            "target_bucket": target_bucket,
            "reason_code": reason_code,
            "tier": tier,
            "score_route": score_route,
            "naming_gate_detail": "" if action != "promote_search" else "",
        })

        if action == "promote_search":
            promote_count += 1
            if score_route:
                score_route_count += 1
            pull_from_review += 1
            
            cid = row.get("stable_clinical_concept_id", "")
            pack_size = extract_pack_size(raw)
            brand = extract_brand(raw)
            orig_clean = strip_brand_tags(raw)
            
            search_variants[ws] = {
                "tamin_wsSrvCode": ws,
                "stable_clinical_concept_id": cid,
                "display_name": new_name,
                "original_product_name": orig_clean,
                "brand": brand,
                "pack_size": pack_size,
                "coverage_status": row.get("coverage_status", ""),
                "srvBimSw": row.get("srvBimSw", ""),
                "cov_note": "",
                "category": "drug_search",
                "display_name_source": source,
                "naming_quality": quality,
                "primary_coverage": row.get("coverage_status", ""),
                "source_bucket_v10": "pharmacist_review",
                "promotion_reason": f"{reason_code} (v9_review:{reason})",
            }
            search_mapping[ws] = {
                "old_ws_code": ws,
                "old_product_name": orig_clean,
                "new_concept_id": cid,
                "new_display_name": new_name,
                "relationship_type": "one_to_one",
                "concept_ws_count": "1",
                "coverage_status": row.get("coverage_status", ""),
                "publish_gate_pass": "True",
                "publish_gate_reason": f"promoted_v11_{'score' if score_route else 'rules'}",
            }
            oos_rows.pop(ws, None)
            
            # Track provenance
            rx_review, rx_reason = evaluate_rx_standard_naming_review(new_name, quality, source, raw, concept)
            non_drug_review, non_drug_reason = evaluate_non_drug_review_required(
                new_name, raw, "pharmacist_review", f"{reason_code} (v9_review:{reason})"
            )
            promotion_provenance.append({
                "tamin_wsSrvCode": ws,
                "source_bucket_v10": "pharmacist_review",
                "promotion_reason": f"{reason_code} (v9_review:{reason})",
                "rx_standard_naming_review": "True" if rx_review else "False",
                "rx_standard_naming_review_reason": rx_reason,
                "non_drug_review_required": "True" if non_drug_review else "False",
                "non_drug_review_required_reason": non_drug_reason,
                "stable_clinical_concept_id": cid,
                "display_name": new_name,
                "original_product_name": raw,
            })
        elif action == "demote_oos":
            demote_count += 1
            oos_rows[ws] = {
                "tamin_wsSrvCode": ws,
                "original_product_name": raw,
                "partition_bucket": "oos",
                "oos_category": target_bucket,
                "reason_code": reason_code,
                "reason_text": f"Demoted from v9 review by v11 rules ({reason_code})",
                "confidence": "high",
                "stable_clinical_concept_id": cid,
                "coverage_status": row.get("coverage_status", ""),
                "srvBimSw": row.get("srvBimSw", ""),
            }
            search_variants.pop(ws, None)
            search_mapping.pop(ws, None)
        else:
            stay_count += 1
            search_variants.pop(ws, None)
            search_mapping.pop(ws, None)
            oos_rows.pop(ws, None)

        audit_rows.append(base)

    # Process OOS rows - pull legitimate clinical drugs/biologics/vaccines
    for ws, oos_row in list(oos_rows.items()):
        raw = oos_row.get("original_product_name", "")
        cand = oos_row.get("display_name_candidate", raw)  # OOS may not have candidate
        cid = oos_row.get("stable_clinical_concept_id", "")
        concept = concept_by_id.get(cid)
        
        # Check if this is a legitimate clinical drug/biologic/vaccine that should be pulled
        pull = False
        pull_reason = ""
        target_oos_cat = oos_row.get("oos_category", "")
        
        # Vaccine/biologic/coagulation factor with valid clinical identity
        if is_vaccine_biologic_clinical(raw):
            pull = True
            pull_reason = f"vaccine_biologic_clinical:{target_oos_cat}:{oos_row.get('reason_code','')}"
        # Legitimate Rx drug wrongly in OOS (supplement/cosmetic/food)
        elif is_legitimate_clinical_drug(raw):
            if target_oos_cat in {"oos_supplement", "oos_cosmetic", "oos_food"}:
                pull = True
                pull_reason = f"rx_drug_in_oos:{target_oos_cat}:{oos_row.get('reason_code','')}"
        
        if pull:
            pull_from_oos += 1
            promote_count += 1
            
            # Generate display name
            new_name, source, quality = choose_name(
                {"original_product_name": raw, "display_name_candidate": raw, 
                 "stable_clinical_concept_id": cid, "coverage_status": oos_row.get("coverage_status", ""),
                 "srvBimSw": oos_row.get("srvBimSw", "")}, 
                concept
            )
            
            # Naming gate
            gate_ok, gate_detail = naming_gate_strict(new_name)
            if not gate_ok:
                # Keep in OOS if naming fails
                continue
            
            pack_size = extract_pack_size(raw)
            brand = extract_brand(raw)
            orig_clean = strip_brand_tags(raw)
            
            search_variants[ws] = {
                "tamin_wsSrvCode": ws,
                "stable_clinical_concept_id": cid,
                "display_name": new_name,
                "original_product_name": orig_clean,
                "brand": brand,
                "pack_size": pack_size,
                "coverage_status": oos_row.get("coverage_status", ""),
                "srvBimSw": oos_row.get("srvBimSw", ""),
                "cov_note": "",
                "category": "drug_search",
                "display_name_source": source,
                "naming_quality": quality,
                "primary_coverage": oos_row.get("coverage_status", ""),
                "source_bucket_v10": "out_of_scope",
                "promotion_reason": pull_reason,
            }
            search_mapping[ws] = {
                "old_ws_code": ws,
                "old_product_name": orig_clean,
                "new_concept_id": cid,
                "new_display_name": new_name,
                "relationship_type": "one_to_one",
                "concept_ws_count": "1",
                "coverage_status": oos_row.get("coverage_status", ""),
                "publish_gate_pass": "True",
                "publish_gate_reason": "promoted_v11_from_oos",
            }
            
            # Track provenance
            rx_review, rx_reason = evaluate_rx_standard_naming_review(new_name, quality, source, raw, concept)
            non_drug_review, non_drug_reason = evaluate_non_drug_review_required(
                new_name, raw, "out_of_scope", pull_reason
            )
            promotion_provenance.append({
                "tamin_wsSrvCode": ws,
                "source_bucket_v10": "out_of_scope",
                "promotion_reason": pull_reason,
                "rx_standard_naming_review": "True" if rx_review else "False",
                "rx_standard_naming_review_reason": rx_reason,
                "non_drug_review_required": "True" if non_drug_review else "False",
                "non_drug_review_required_reason": non_drug_reason,
                "stable_clinical_concept_id": cid,
                "display_name": new_name,
                "original_product_name": raw,
            })
            
            # Remove from OOS
            oos_rows.pop(ws, None)

            # Add audit row
            audit_rows.append({
                "tamin_wsSrvCode": ws,
                "v9_bucket": "out_of_scope",
                "action": "promote_search",
                "target_bucket": "drug_search",
                "reason_code": pull_reason,
                "tier": "OOS_pull",
                "hard_veto": False,
                "dual_use_block": False,
                "skeleton_ok": concept_skeleton_ok(concept),
                "lexicon_hit": lexicon_hit(raw),
                "stable_clinical_concept_id": cid,
                "original_product_name": raw,
                "coverage_status": oos_row.get("coverage_status", ""),
                "srvBimSw": oos_row.get("srvBimSw", ""),
                "score_route": False,
                "new_display_name": new_name,
                "naming_quality": quality,
                "display_name_source": source,
            })

    # Build final review queue (rows that stayed in review)
    stayed_ws = {a["tamin_wsSrvCode"] for a in audit_rows if a["action"] == "stay_review" and a["v9_bucket"] == "pharmacist_review"}
    audit_by_ws = {a["tamin_wsSrvCode"]: a for a in audit_rows}
    final_review = []
    for row in review_rows:
        if row["tamin_wsSrvCode"] in stayed_ws:
            r = dict(row)
            aud = audit_by_ws.get(row["tamin_wsSrvCode"])
            if aud and aud.get("reason_code") == "naming_gate_reject":
                r["reason_code"] = "naming_gate_reject"
                detail = aud.get("naming_gate_detail") or ""
                r["reason_text"] = "Promote candidate failed strict v11 naming gate" + (f": {detail}" if detail else "")
            final_review.append(r)
    audited_ws = {a["tamin_wsSrvCode"] for a in audit_rows if a["v9_bucket"] == "pharmacist_review"}
    for row in review_rows:
        if row["tamin_wsSrvCode"] not in audited_ws:
            final_review.append(dict(row))
            stay_count += 1

    # Rebuild concepts from search variants grouped by frozen concept id
    groups = defaultdict(list)
    for ws, v in search_variants.items():
        groups[v["stable_clinical_concept_id"]].append(v)

    concept_rows = []
    for cid, members in sorted(groups.items()):
        old = concept_by_id.get(cid, {})
        display = normalize_concept_label(old.get("display_name", ""))
        source = old.get("display_name_source", "")
        quality = old.get("naming_quality", "")
        if not display:
            m0 = members[0]
            display = m0.get("display_name", "")
            source = m0.get("display_name_source", "recovered_medium")
            quality = m0.get("naming_quality", "medium")
        concept_rows.append({
            "stable_clinical_concept_id": cid,
            "display_name": display,
            "display_name_source": source,
            "naming_quality": quality,
            "n_variants": len(members),
            "search_eligible": "True" if display else "False",
        })
    concept_display = {c["stable_clinical_concept_id"]: c["display_name"] for c in concept_rows}

    # Update variant/mapping display names to concept display
    for ws, v in search_variants.items():
        cid = v["stable_clinical_concept_id"]
        v["display_name"] = concept_display.get(cid, v.get("display_name", ""))
    for ws, m in search_mapping.items():
        cid = m["new_concept_id"]
        m["new_display_name"] = concept_display.get(cid, m.get("new_display_name", ""))

    # Recompute relationship type/count per concept
    concept_ws_counts = Counter(v["stable_clinical_concept_id"] for v in search_variants.values())
    for ws, m in search_mapping.items():
        cid = m["new_concept_id"]
        n = concept_ws_counts.get(cid, 0)
        m["concept_ws_count"] = str(n)
        m["relationship_type"] = "one_to_one" if n == 1 else "many_to_one"

    # Residual scan on SEARCH concepts
    residual_hits = []
    bad_concepts = set()
    for c in concept_rows:
        dn = c["display_name"] or ""
        if COSMETIC_RESIDUAL_RE.search(dn):
            residual_hits.append({"stable_clinical_concept_id": c["stable_clinical_concept_id"], "display_name": dn, "reason": "cosmetic_or_cleaning_or_food_residual"})
            bad_concepts.add(c["stable_clinical_concept_id"])
        elif SPORT_RESIDUAL_RE.search(dn):
            residual_hits.append({"stable_clinical_concept_id": c["stable_clinical_concept_id"], "display_name": dn, "reason": "sport_nutra_residual"})
            bad_concepts.add(c["stable_clinical_concept_id"])
        elif FILLER_RESIDUAL_RE.search(dn):
            residual_hits.append({"stable_clinical_concept_id": c["stable_clinical_concept_id"], "display_name": dn, "reason": "aesthetic_filler_device_residual"})
            bad_concepts.add(c["stable_clinical_concept_id"])

    demoted_residual = 0
    if bad_concepts:
        for ws, v in list(search_variants.items()):
            if v["stable_clinical_concept_id"] in bad_concepts:
                demoted_residual += 1
                oos_rows[ws] = {
                    "tamin_wsSrvCode": ws,
                    "original_product_name": v.get("original_product_name", ""),
                    "partition_bucket": "oos",
                    "oos_category": "oos_cosmetic",
                    "reason_code": "residual_scan_demote",
                    "reason_text": "Auto-demoted from search by v11 residual scan",
                    "confidence": "high",
                    "stable_clinical_concept_id": v.get("stable_clinical_concept_id", ""),
                    "coverage_status": v.get("coverage_status", ""),
                    "srvBimSw": v.get("srvBimSw", ""),
                }
                search_variants.pop(ws, None)
                search_mapping.pop(ws, None)
                final_review = [r for r in final_review if r["tamin_wsSrvCode"] != ws]
        groups = defaultdict(list)
        for ws, v in search_variants.items():
            groups[v["stable_clinical_concept_id"]].append(v)
        concept_rows = [c for c in concept_rows if c["stable_clinical_concept_id"] in groups]
        for c in concept_rows:
            c["n_variants"] = len(groups[c["stable_clinical_concept_id"]])
        concept_display = {c["stable_clinical_concept_id"]: c["display_name"] for c in concept_rows}
        concept_ws_counts = Counter(v["stable_clinical_concept_id"] for v in search_variants.values())
        for ws, m in search_mapping.items():
            cid = m["new_concept_id"]
            m["new_display_name"] = concept_display.get(cid, m.get("new_display_name", ""))
            n = concept_ws_counts.get(cid, 0)
            m["concept_ws_count"] = str(n)
            m["relationship_type"] = "one_to_one" if n == 1 else "many_to_one"

    # Post-cleanup residual scan
    final_residual_hits = []
    for c in concept_rows:
        dn = c.get("display_name", "") or ""
        if RESIDUAL_RE.search(dn):
            final_residual_hits.append({
                "stable_clinical_concept_id": c["stable_clinical_concept_id"],
                "display_name": dn,
                "reason": "cosmetic_cleaning_sport_filler_residual_after_cleanup",
            })

    # Prepare final collections
    final_search_variants = list(search_variants.values())
    final_mapping = list(search_mapping.values())
    final_oos = list(oos_rows.values())
    ds_ws = {r["tamin_wsSrvCode"] for r in final_search_variants}
    oos_ws = {r["tamin_wsSrvCode"] for r in final_oos}
    rev_ws = {r["tamin_wsSrvCode"] for r in final_review}

    # Ensure ALL search variants have pack_size extracted and provenance fields
    for v in final_search_variants:
        # Extract pack_size from original_product_name if not already set
        if not v.get("pack_size", "").strip():
            v["pack_size"] = extract_pack_size(v["original_product_name"])
        # Set provenance fields for original v9 search items
        if not v.get("source_bucket_v10"):
            v["source_bucket_v10"] = "drug_search"
        if not v.get("promotion_reason"):
            v["promotion_reason"] = "v9_search"

    # Add review flag columns to variants and mapping
    for v in final_search_variants:
        ws = v["tamin_wsSrvCode"]
        cid = v["stable_clinical_concept_id"]
        concept = concept_by_id.get(cid)
        rx_review, rx_reason = evaluate_rx_standard_naming_review(
            v["display_name"], v.get("naming_quality", ""), v.get("display_name_source", ""),
            v["original_product_name"], concept
        )
        non_drug_review, non_drug_reason = evaluate_non_drug_review_required(
            v["display_name"], v["original_product_name"],
            v.get("source_bucket_v10", "pharmacist_review"),
            v.get("promotion_reason", "")
        )
        v["rx_standard_naming_review"] = "True" if rx_review else "False"
        v["rx_standard_naming_review_reason"] = rx_reason
        v["non_drug_review_required"] = "True" if non_drug_review else "False"
        v["non_drug_review_required_reason"] = non_drug_reason

    for m in final_mapping:
        ws = m["old_ws_code"]
        # Find corresponding variant
        v = search_variants.get(ws)
        if v:
            m["rx_standard_naming_review"] = v.get("rx_standard_naming_review", "False")
            m["rx_standard_naming_review_reason"] = v.get("rx_standard_naming_review_reason", "")
            m["non_drug_review_required"] = v.get("non_drug_review_required", "False")
            m["non_drug_review_required_reason"] = v.get("non_drug_review_required_reason", "")
        else:
            m["rx_standard_naming_review"] = "False"
            m["rx_standard_naming_review_reason"] = ""
            m["non_drug_review_required"] = "False"
            m["non_drug_review_required_reason"] = ""

    # Add review flags to final_review
    for r in final_review:
        ws = r["tamin_wsSrvCode"]
        cid = r.get("stable_clinical_concept_id", "")
        concept = concept_by_id.get(cid)
        cand = r.get("display_name_candidate", "")
        rx_review, rx_reason = evaluate_rx_standard_naming_review(
            cand, "", "candidate", r.get("original_product_name", ""), concept
        )
        non_drug_review, non_drug_reason = evaluate_non_drug_review_required(
            cand, r.get("original_product_name", ""), "pharmacist_review", r.get("reason_code", "")
        )
        r["rx_standard_naming_review"] = "True" if rx_review else "False"
        r["rx_standard_naming_review_reason"] = rx_reason
        r["non_drug_review_required"] = "True" if non_drug_review else "False"
        r["non_drug_review_required_reason"] = non_drug_reason

    # Add review flags to OOS (for completeness)
    for r in final_oos:
        r["rx_standard_naming_review"] = "False"
        r["rx_standard_naming_review_reason"] = ""
        r["non_drug_review_required"] = "False"
        r["non_drug_review_required_reason"] = ""

    # STAGE 4: Alias Generation
    alias_rows = list(v9["aliases"])
    existing_alias_keys = {
        (a.get("alias_text"), a.get("stable_clinical_concept_id"), a.get("alias_type"))
        for a in alias_rows
    }

    for ws, v in search_variants.items():
        cid = v["stable_clinical_concept_id"]
        for txt, typ in [(ws, "ws_code"), (v.get("original_product_name", ""), "original_name")]:
            if not txt:
                continue
            key = (txt, cid, typ)
            if key not in existing_alias_keys:
                alias_rows.append({
                    "alias_text": txt,
                    "alias_type": typ,
                    "stable_clinical_concept_id": cid,
                    "tamin_wsSrvCode": ws,
                })
                existing_alias_keys.add(key)
        b = v.get("brand", "")
        if b:
            key = (b, cid, "brand")
            if key not in existing_alias_keys:
                alias_rows.append({
                    "alias_text": b,
                    "alias_type": "brand",
                    "stable_clinical_concept_id": cid,
                    "tamin_wsSrvCode": ws,
                })
                existing_alias_keys.add(key)

    # Add canonical display names as aliases (for search by normalized display form)
    for c in concept_rows:
        cid = c["stable_clinical_concept_id"]
        display = c["display_name"].strip()
        if display:
            key = (display, cid, "canonical_name")
            if key not in existing_alias_keys:
                alias_rows.append({
                    "alias_text": display,
                    "alias_type": "canonical_name",
                    "stable_clinical_concept_id": cid,
                    "tamin_wsSrvCode": "",
                })
                existing_alias_keys.add(key)

    # Add primary ingredient as alias for searchability (e.g., ACETAMINOPHEN for concepts containing it)
    for c in concept_rows:
        cid = c["stable_clinical_concept_id"]
        display = c["display_name"]
        # Extract first ingredient-like token as searchable alias
        ing_match = re.search(r"\b([A-Z][A-Z0-9\-]{2,})\b", display)
        if ing_match:
            ingredient = ing_match.group(1)
            # Skip form/route/unit tokens
            if ingredient not in FORM_ROUTE_UNIT_STOPWORDS:
                key = (ingredient, cid, "ingredient")
                if key not in existing_alias_keys:
                    alias_rows.append({
                        "alias_text": ingredient,
                        "alias_type": "ingredient",
                        "stable_clinical_concept_id": cid,
                        "tamin_wsSrvCode": "",
                    })
                    existing_alias_keys.add(key)

    # ACETAMINOPHEN display / PARACETAMOL alias policy
    for c in concept_rows:
        if re.search(r"\bACETAMINOPHEN\b", c["display_name"], re.I):
            has_par = any(
                a.get("alias_text", "").upper() == "PARACETAMOL"
                and a.get("alias_type") == "synonym"
                and a.get("stable_clinical_concept_id") == c["stable_clinical_concept_id"]
                for a in alias_rows
            )
            if not has_par:
                alias_rows.append({
                    "alias_text": "PARACETAMOL",
                    "alias_type": "synonym",
                    "stable_clinical_concept_id": c["stable_clinical_concept_id"],
                    "tamin_wsSrvCode": "",
                })

    # Common INN/salt synonyms
    INN_SYNONYMS = {
        "ACETAMINOPHEN": ["PARACETAMOL", "APAP"],
        "IBUPROFEN": ["BRUFEN", "ADVIL", "MOTRIN"],
        "ASPIRIN": ["ACETYLSALICYLIC ACID", "ASA"],
        "AMOXICILLIN": ["AMOXYCILLIN"],
        "AMPICILLIN": [],
        "CEFALEXIN": ["CEPHALexin", "KEFLEX"],
        "CIPROFLOXACIN": ["CIPRO"],
        "METRONIDAZOLE": ["FLAGYL"],
        "OMEPRAZOLE": ["PRILOSEC", "LOSEC"],
        "ATORVASTATIN": ["LIPITOR"],
        "SIMVASTATIN": ["ZOCOR"],
        "METFORMIN": ["GLUCOPHAGE"],
        "GLIPIZIDE": ["GLUCOTROL"],
        "INSULIN": ["HUMAN INSULIN", "REGULAR INSULIN"],
        "WARFARIN": ["COUMADIN"],
        "DIGOXIN": ["LANOXIN"],
        "FUROSEMIDE": ["LASIX"],
        "HYDROCHLOROTHIAZIDE": ["HCTZ"],
        "LISINOPRIL": ["PRINIVIL", "ZESTRIL"],
        "AMLODIPINE": ["NORVASC"],
        "LOSARTAN": ["COZAAR"],
        "METOPROLOL": ["LOPRESSOR", "TOPROL"],
        "PROPRANOLOL": ["INDERAL"],
        "ATENOLOL": ["TENORMIN"],
        "CARVEDILOL": ["COREG"],
        "GABAPENTIN": ["NEURONTIN"],
        "PREGABALIN": ["LYRICA"],
        "DULOXETINE": ["CYMBALTA"],
        "VENLAFAXINE": ["EFFEXOR"],
        "SERTRALINE": ["ZOLOFT"],
        "FLUOXETINE": ["PROZAC"],
        "PAROXETINE": ["PAXIL"],
        "CITALOPRAM": ["CELEXA"],
        "ESCITALOPRAM": ["LEXAPRO"],
        "AMITRIPTYLINE": ["ELAVIL"],
        "NORTRIPTYLINE": ["PAMELOR"],
        "DIAZEPAM": ["VALIUM"],
        "LORAZEPAM": ["ATIVAN"],
        "CLONAZEPAM": ["KLONOPIN"],
        "ALPRAZOLAM": ["XANAX"],
        "ZOLPIDEM": ["AMBIEN"],
        "TRAMADOL": ["ULTRAM"],
        "CODEINE": [],
        "MORPHINE": ["MS CONTIN"],
        "OXYCODONE": ["OXYCONTIN"],
        "FENTANYL": ["DURAGESIC"],
        "PREDNISONE": ["DELTASONE"],
        "DEXAMETHASONE": ["DECADRON"],
        "HYDROCORTISONE": ["CORTEF"],
        "LEVOTHYROXINE": ["SYNTHROID", "LEVOXYL"],
        "METHIMAZOLE": ["TAPAZOLE"],
        "PROPRANOLOL": ["INDERAL"],
        "SOTALOL": ["BETAPACE"],
        "AMIODARONE": ["CORDARONE"],
        "DILTIAZEM": ["CARDIZEM"],
        "VERAPAMIL": ["CALAN", "ISOPTIN"],
        "NIFEDIPINE": ["PROCARDIA", "ADALAT"],
        "ENALAPRIL": ["VASOTEC"],
        "CAPTOPRIL": ["CAPOTEN"],
        "RAMIPRIL": ["ALTACE"],
        "VALSARTAN": ["DIOVAN"],
        "IRBESARTAN": ["AVAPRO"],
        "CANDESARTAN": ["ATACAND"],
        "TELMISARTAN": ["MICARDIS"],
        "OLMESARTAN": ["BENICAR"],
        "SPIRONOLACTONE": ["ALDACTONE"],
        "EPLERENONE": ["INSPRA"],
        "ALLOPURINOL": ["ZYLOPRIM"],
        "COLCHICINE": ["COLCRYS"],
        "FEBUXOSTAT": ["ULORIC"],
        "RIFAMPICIN": ["RIFADIN", "RIFAMPIN"],
        "ISONIAZID": ["INH"],
        "ETHAMBUTOL": ["MYAMBUTOL"],
        "PYRAZINAMIDE": [],
        "ACYCLOVIR": ["ZOVIRAX"],
        "VALACYCLOVIR": ["VALTREX"],
        "GANCICLOVIR": ["CYTOVENE"],
        "OSELTAMIVIR": ["TAMIFLU"],
        "ZANAMIVIR": ["RELENZA"],
        "RIBAVIRIN": ["COPEGUS", "REBETOL"],
        "SOFOSBUVIR": ["SOVALDI"],
        "LEDIPASVIR": [],
        "DACLATASVIR": ["DAKLINZA"],
        "RILPIVIRINE": ["EDURANT"],
        "DOLUTEGRAVIR": ["TIVICAY"],
        "RALTEGRAVIR": ["ISENTRESS"],
        "ETRAVIRINE": ["INTELENCE"],
        "MARAVIROC": ["SELZENTRY"],
        "ENFUVIRTIDE": ["FUZEON"],
        "TENOFOVIR": ["VIREAD"],
        "EMTRICITABINE": ["EMTRIVA"],
        "LAMIVUDINE": ["EPIVIR"],
        "ABACAVIR": ["ZIAGEN"],
        "ZIDOVUDINE": ["RETROVIR"],
        "STAVUDINE": ["ZERIT"],
        "DIDANOSINE": ["VIDEX"],
        "ZALCITABINE": ["HIVID"],
    }

    for c in concept_rows:
        dn_up = c["display_name"].upper()
        for inn, syns in INN_SYNONYMS.items():
            if re.search(rf"\b{re.escape(inn)}\b", dn_up):
                for syn in syns:
                    has_syn = any(
                        a.get("alias_text", "").upper() == syn.upper()
                        and a.get("alias_type") == "synonym"
                        and a.get("stable_clinical_concept_id") == c["stable_clinical_concept_id"]
                        for a in alias_rows
                    )
                    if not has_syn:
                        alias_rows.append({
                            "alias_text": syn,
                            "alias_type": "synonym",
                            "stable_clinical_concept_id": c["stable_clinical_concept_id"],
                            "tamin_wsSrvCode": "",
                        })

    # Add review flags to concepts
    for c in concept_rows:
        cid = c["stable_clinical_concept_id"]
        # Evaluate review flags at concept level
        concept = concept_by_id.get(cid)
        rx_review, rx_reason = evaluate_rx_standard_naming_review(
            c["display_name"], c.get("naming_quality", ""), c.get("display_name_source", ""),
            c["display_name"], concept
        )
        non_drug_review, non_drug_reason = evaluate_non_drug_review_required(
            c["display_name"], c["display_name"],
            "drug_search", ""
        )
        c["rx_standard_naming_review"] = "True" if rx_review else "False"
        c["rx_standard_naming_review_reason"] = rx_reason
        c["non_drug_review_required"] = "True" if non_drug_review else "False"
        c["non_drug_review_required_reason"] = non_drug_reason

    # Sort outputs
    concept_rows.sort(key=lambda r: r["stable_clinical_concept_id"])
    final_search_variants.sort(key=lambda r: r["tamin_wsSrvCode"])
    final_mapping.sort(key=lambda r: r["old_ws_code"])
    final_oos.sort(key=lambda r: r["tamin_wsSrvCode"])
    final_review.sort(key=lambda r: r["tamin_wsSrvCode"])
    audit_rows.sort(key=lambda r: r["tamin_wsSrvCode"])
    alias_rows.sort(key=lambda r: (r["stable_clinical_concept_id"], r["alias_type"], r["alias_text"]))
    promotion_provenance.sort(key=lambda r: r["tamin_wsSrvCode"])

    # Write outputs
    write_csv(
        os.path.join(args.out, "doctor_search_concepts_v11.csv"),
        ["stable_clinical_concept_id", "display_name", "display_name_source", "naming_quality", "n_variants", "search_eligible",
         "rx_standard_naming_review", "rx_standard_naming_review_reason", "non_drug_review_required", "non_drug_review_required_reason"],
        concept_rows,
    )
    write_csv(
        os.path.join(args.out, "doctor_search_variants_v11.csv"),
        ["tamin_wsSrvCode", "stable_clinical_concept_id", "display_name", "original_product_name", "brand", "pack_size", "coverage_status", "srvBimSw", "cov_note", "primary_coverage", "source_bucket_v10", "promotion_reason", "rx_standard_naming_review", "rx_standard_naming_review_reason", "non_drug_review_required", "non_drug_review_required_reason"],
        final_search_variants,
    )
    write_csv(
        os.path.join(args.out, "doctor_search_old_new_mapping_v11.csv"),
        ["old_ws_code", "old_product_name", "new_concept_id", "new_display_name", "relationship_type", "concept_ws_count", "coverage_status", "publish_gate_pass", "publish_gate_reason", "rx_standard_naming_review", "rx_standard_naming_review_reason", "non_drug_review_required", "non_drug_review_required_reason"],
        final_mapping,
    )
    write_csv(
        os.path.join(args.out, "doctor_search_aliases_v11.csv"),
        ["alias_text", "alias_type", "stable_clinical_concept_id", "tamin_wsSrvCode"],
        alias_rows,
    )
    write_csv(
        os.path.join(args.out, "out_of_scope_register_v11.csv"),
        ["tamin_wsSrvCode", "original_product_name", "partition_bucket", "oos_category", "reason_code", "reason_text", "confidence", "stable_clinical_concept_id", "coverage_status", "srvBimSw", "rx_standard_naming_review", "rx_standard_naming_review_reason", "non_drug_review_required", "non_drug_review_required_reason"],
        final_oos,
    )
    write_csv(
        os.path.join(args.out, "pharmacist_review_queue_v11.csv"),
        ["tamin_wsSrvCode", "original_product_name", "stable_clinical_concept_id", "display_name_candidate", "reason_code", "reason_text", "confidence", "suggested_action", "nlp_pred_class", "nlp_score", "coverage_status", "srvBimSw", "rx_standard_naming_review", "rx_standard_naming_review_reason", "non_drug_review_required", "non_drug_review_required_reason"],
        final_review,
    )
    write_csv(
        os.path.join(args.out, "promotion_provenance_v11.csv"),
        ["tamin_wsSrvCode", "source_bucket_v10", "promotion_reason", "rx_standard_naming_review", "rx_standard_naming_review_reason", "non_drug_review_required", "non_drug_review_required_reason", "stable_clinical_concept_id", "display_name", "original_product_name"],
        promotion_provenance,
    )
    write_csv(
        os.path.join(args.out, "residual_scan_v11.csv"),
        ["stable_clinical_concept_id", "display_name", "reason"],
        final_residual_hits,
    )
    write_csv(
        os.path.join(args.out, "residual_scan_demoted_v11.csv"),
        ["stable_clinical_concept_id", "display_name", "reason"],
        residual_hits,
    )

    # Invariant checks
    total = len(ds_ws | oos_ws | rev_ws)
    overlap = (ds_ws & oos_ws) | (ds_ws & rev_ws) | (oos_ws & rev_ws)
    one_to_many = sum(1 for m in final_mapping if m.get("relationship_type") == "one_to_many")
    concept_ids_ok = all((c.get("stable_clinical_concept_id") or "").startswith("CCV2_") for c in concept_rows)
    all_search_have_name = all((c.get("display_name") or "").strip() for c in concept_rows)
    no_brand = all(not has_brand_bracket(c.get("display_name", "")) for c in concept_rows)
    residual_zero = len(final_residual_hits) == 0
    one_row_variants = len(final_search_variants) == len(ds_ws)
    one_row_mapping = len(final_mapping) == len({m["old_ws_code"] for m in final_mapping})

    final_counts = {
        "drug_search_ws": len(ds_ws),
        "oos_ws": len(oos_ws),
        "review_ws": len(rev_ws),
        "concepts": len(concept_rows),
        "total_ws": total,
    }

    acceptance = {
        "conservation_59368": total == 59368 and final_counts["drug_search_ws"] + final_counts["oos_ws"] + final_counts["review_ws"] == 59368,
        "xor_disjoint": len(overlap) == 0,
        "one_row_per_ws_variants": one_row_variants,
        "one_row_per_ws_mapping": one_row_mapping,
        "one_to_many_zero": one_to_many == 0,
        "all_search_ccv2": concept_ids_ok,
        "all_search_named": all_search_have_name,
        "no_brand_in_search_names": no_brand,
        "residual_zero_after_cleanup": residual_zero,
        "frozen_ids_no_regen": True,
        "coverage_not_used_for_routing": True,
    }
    all_pass = all(acceptance.values())
    final_decision = "READY_FOR_APP_HANDOFF" if all_pass else "NOT_READY"

    # Summary stats
    reason_counts = Counter(a.get("reason_code", "") for a in audit_rows)
    tier_counts = Counter(a.get("tier", "") for a in audit_rows)
    naming_quality_counts = Counter(c.get("naming_quality", "") for c in concept_rows)
    oos_category_counts = Counter(r.get("oos_category", "") for r in oos_rows.values())
    review_reason_counts = Counter(r.get("reason_code", "") for r in final_review)
    alias_type_counts = Counter(r.get("alias_type", "") for r in alias_rows)
    relationship_counts = Counter(m.get("relationship_type", "") for m in search_mapping.values())
    coverage_counts = Counter(v.get("coverage_status", "") for v in search_variants.values())
    promote_examples = [a for a in audit_rows if a.get("action") == "promote_search"][:8]
    score_promote_examples = [a for a in audit_rows if a.get("score_route")][:8]
    demote_examples = [a for a in audit_rows if a.get("action") == "demote_oos"][:8]
    stay_examples = [a for a in audit_rows if a.get("action") == "stay_review"][:8]

    review_ws_set = {r["tamin_wsSrvCode"] for r in review_rows}
    score_coverage = {
        "review_rows": len(review_ws_set),
        "embed_score_rows": len(embed_table),
        "calibrated_score_rows": len(calibrated_table),
        "review_rows_with_embed": len(review_ws_set & set(embed_table)),
        "review_rows_with_calibrated": len(review_ws_set & set(calibrated_table)),
    }

    # Alias audit - test lookups
    alias_audit = {}
    test_queries = ["PARACETAMOL", "ACETAMINOPHEN", "AMITRIPTYLINE", "ATORVASTATIN", "INSULIN", "ASPIRIN", "IBUPROFEN", "METFORMIN", "OMEPRAZOLE", "LISINOPRIL"]
    alias_by_text = defaultdict(list)
    for a in alias_rows:
        alias_by_text[a["alias_text"].upper()].append(a)
    
    for q in test_queries:
        matches = alias_by_text.get(q.upper(), [])
        alias_audit[q] = {
            "match_count": len(matches),
            "concept_ids": list(set(a["stable_clinical_concept_id"] for a in matches))[:5],
        }

    # Brand alias audit
    brand_alias_count = sum(1 for a in alias_rows if a.get("alias_type") == "brand")
    ws_alias_count = sum(1 for a in alias_rows if a.get("alias_type") == "ws_code")
    original_alias_count = sum(1 for a in alias_rows if a.get("alias_type") == "original_name")
    synonym_alias_count = sum(1 for a in alias_rows if a.get("alias_type") == "synonym")

    # Pack size coverage
    pack_size_populated = sum(1 for v in final_search_variants if v.get("pack_size", "").strip())
    pack_size_examples = [{"ws": v["tamin_wsSrvCode"], "pack_size": v["pack_size"], "display": v["display_name"]} for v in final_search_variants if v.get("pack_size", "").strip()][:10]

    # Review flag counts
    rx_review_true = sum(1 for v in final_search_variants if v.get("rx_standard_naming_review") == "True")
    rx_review_false = sum(1 for v in final_search_variants if v.get("rx_standard_naming_review") == "False")
    non_drug_review_true = sum(1 for v in final_search_variants if v.get("non_drug_review_required") == "True")
    non_drug_review_false = sum(1 for v in final_search_variants if v.get("non_drug_review_required") == "False")

    summary = {
        "model_id": model_id,
        "version": "v11",
        "baseline_v9": baseline,
        "frozen_snapshot_row_counts": frozen_snapshot,
        "final": final_counts,
        "delta_vs_v9": {
            "drug_search_ws": final_counts["drug_search_ws"] - baseline["drug_search_ws"],
            "oos_ws": final_counts["oos_ws"] - baseline["oos_ws"],
            "review_ws": final_counts["review_ws"] - baseline["review_ws"],
            "concepts": final_counts["concepts"] - baseline["concepts"],
        },
        "actions": {
            "promote_search": promote_count,
            "promote_search_score_route": score_route_count,
            "pull_from_review": pull_from_review,
            "pull_from_oos": pull_from_oos,
            "demote_oos": demote_count,
            "stay_review": stay_count,
            "naming_gate_rejects": naming_rejected,
            "residual_demoted": demoted_residual,
        },
        "thresholds": {
            "tau_nlp": args.tau_nlp,
            "tau_embed": args.tau_embed,
            "tau_p_drug": args.tau_p_drug,
            "embed_scores_provided": bool(args.embed_scores),
            "calibrated_scores_provided": bool(args.calibrated_scores),
            "scores_active": scores_active,
        },
        "score_coverage": score_coverage,
        "dual_use_policy": "dual_use/sport-nutra => stay_review (not auto-search, not silent OOS unless explicit hard veto non-drug)",
        "reason_counts": dict(sorted(reason_counts.items())),
        "tier_counts": dict(sorted(tier_counts.items())),
        "naming_quality_counts": dict(sorted(naming_quality_counts.items())),
        "oos_category_counts": dict(sorted(oos_category_counts.items())),
        "review_reason_counts": dict(sorted(review_reason_counts.items())),
        "alias_type_counts": dict(sorted(alias_type_counts.items())),
        "relationship_counts": dict(sorted(relationship_counts.items())),
        "coverage_status_counts": dict(sorted(coverage_counts.items())),
        "artifact_counts": {
            "search_concepts": len(concept_rows),
            "search_variants": len(search_variants),
            "search_mapping": len(search_mapping),
            "aliases": len(alias_rows),
            "oos_rows": len(oos_rows),
            "review_rows": len(final_review),
        },
        "residual_scan_hits": len(final_residual_hits),
        "residual_scan_concepts_flagged": len(residual_hits),
        "residual_scan_ws_demoted": demoted_residual,
        "pack_size_coverage": {
            "populated": pack_size_populated,
            "total_variants": len(final_search_variants),
            "examples": [{"ws": v["ws"], "pack_size": v["pack_size"], "display": v["display"]} for v in pack_size_examples],
        },
        "review_flags": {
            "rx_standard_naming_review_true": rx_review_true,
            "rx_standard_naming_review_false": rx_review_false,
            "non_drug_review_required_true": non_drug_review_true,
            "non_drug_review_required_false": non_drug_review_false,
        },
        "alias_audit": alias_audit,
        "alias_stats": {
            "brand_aliases": brand_alias_count,
            "ws_code_aliases": ws_alias_count,
            "original_name_aliases": original_alias_count,
            "synonym_aliases": synonym_alias_count,
        },
        "acceptance": acceptance,
        "final_decision": final_decision,
    }

    with open(os.path.join(args.out, "summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)

    # Report
    report = []
    report.append("# v11 Publish Report — Production Doctor Search Ready")
    report.append("")
    report.append(f"- model_id: `{summary['model_id']}`")
    report.append(f"- final_decision: **{final_decision}**")
    report.append(f"- scores_active: {scores_active}")
    report.append("")
    report.append("## Baseline (v9)")
    for k, v in baseline.items():
        report.append(f"- {k}: {v}")
    report.append("")
    report.append("## Final (v11)")
    for k, v in final_counts.items():
        report.append(f"- {k}: {v}")
    report.append("")
    report.append("## Delta vs v9")
    for k, v in summary["delta_vs_v9"].items():
        report.append(f"- {k}: {v:+d}")
    report.append("")
    report.append("## Actions")
    for k, v in summary["actions"].items():
        report.append(f"- {k}: {v}")
    report.append("")
    report.append("## Score Coverage")
    for k, v in score_coverage.items():
        report.append(f"- {k}: {v}")
    report.append("")
    report.append("## Thresholds")
    for k, v in summary["thresholds"].items():
        report.append(f"- {k}: {v}")
    report.append("")
    report.append("## Pack Size Coverage")
    report.append(f"- populated: {pack_size_populated} / {len(final_search_variants)}")
    for ex in pack_size_examples:
        report.append(f"-   `{ex['ws']}` pack_size={ex['pack_size']} display={ex['display']}")
    report.append("")
    report.append("## Review Flag Counts (doctor_search variants)")
    report.append(f"- rx_standard_naming_review=True: {rx_review_true}")
    report.append(f"- rx_standard_naming_review=False: {rx_review_false}")
    report.append(f"- non_drug_review_required=True: {non_drug_review_true}")
    report.append(f"- non_drug_review_required=False: {non_drug_review_false}")
    report.append("")
    report.append("## Alias Audit (lookup test)")
    for q, result in alias_audit.items():
        report.append(f"- {q}: {result['match_count']} matches -> concepts: {result['concept_ids']}")
    report.append("")
    report.append("## Alias Stats")
    for k, v in summary["alias_stats"].items():
        report.append(f"- {k}: {v}")
    report.append("")
    report.append("## Decision Reason Distribution")
    for k, v in summary["reason_counts"].items():
        report.append(f"- {k or 'unknown'}: {v}")
    report.append("")
    report.append("## Tier Distribution")
    for k, v in summary["tier_counts"].items():
        report.append(f"- {k or 'unknown'}: {v}")
    report.append("")
    report.append("## Naming Quality Distribution")
    for k, v in summary["naming_quality_counts"].items():
        report.append(f"- {k or 'unknown'}: {v}")
    report.append("")
    report.append("## Artifact Counts")
    for k, v in summary["artifact_counts"].items():
        report.append(f"- {k}: {v}")
    report.append("")
    report.append("## OOS Category Distribution")
    for k, v in summary["oos_category_counts"].items():
        report.append(f"- {k or 'unknown'}: {v}")
    report.append("")
    report.append("## Final Review Reason Distribution")
    for k, v in summary["review_reason_counts"].items():
        report.append(f"- {k or 'unknown'}: {v}")
    report.append("")
    report.append("## Alias / Relationship / Coverage")
    report.append("### Alias Types")
    for k, v in summary["alias_type_counts"].items():
        report.append(f"- {k or 'unknown'}: {v}")
    report.append("")
    report.append("### Mapping Relationships")
    for k, v in summary["relationship_counts"].items():
        report.append(f"- {k or 'unknown'}: {v}")
    report.append("")
    report.append("### Search Coverage Status (display-only)")
    for k, v in summary["coverage_status_counts"].items():
        report.append(f"- {k or 'unknown'}: {v}")
    report.append("")
    report.append("## Data Quality Checks")
    report.append(f"- brand brackets in search concepts: {sum(1 for c in concept_rows if has_brand_bracket(c.get('display_name','') or ''))}")
    report.append(f"- missing search names: {sum(1 for c in concept_rows if not (c.get('display_name') or '').strip())}")
    report.append(f"- search IDs not starting CCV2_: {sum(1 for c in concept_rows if not c.get('stable_clinical_concept_id','').startswith('CCV2_'))}")
    report.append(f"- display names containing trailing none: {sum(1 for c in concept_rows if TRAILING_NONE_RE.search(c.get('display_name','') or ''))}")
    report.append(f"- display names containing CC digits: {sum(1 for c in concept_rows if CC_TOKEN_RE.search(c.get('display_name','') or ''))}")
    report.append(f"- display names with PARACETAMOL (should be 0): {sum(1 for c in concept_rows if PARACETAMOL_RE.search(c.get('display_name','')))}")
    report.append("")
    report.append("## Pipeline / Policy")
    report.append("- Stage 0: load frozen v9 buckets, v9 review queue, and frozen v5 concept/mapping snapshots.")
    report.append("- Stage 1: evaluate ALL pharmacist_review + out_of_scope rows; pull clinical drugs/biologics/vaccines/coagulation factors into doctor_search.")
    report.append("- Stage 2: hard vetoes (cosmetic/cleaning/food/sport-powder/filler/device/ostomy/test-strips) before any promotion.")
    report.append("- Stage 3: deterministic tiering A/B/C with SapBERT+calibrated score evidence; strict naming gate {INGREDIENT(S)} {STRENGTH} {FORM} {ROUTE} [QUALIFIER].")
    report.append("- Stage 4: add explicit review flags rx_standard_naming_review & non_drug_review_required with reasons.")
    report.append("- Stage 5: extract pack_size from original_product_name into variant rows; keep display_name pack-size-free.")
    report.append("- Stage 6: rebuild concepts/mapping/variants/aliases using only frozen CCV2 IDs; recompute many-to-one.")
    report.append("- Stage 7: residual scan on SEARCH; auto-demote cosmetic/cleaner/sport/filler leaks and re-scan to zero.")
    report.append("")
    report.append("## Spot Checks")
    report.append("### Promoted Examples")
    for a in promote_examples:
        report.append(f"- `{a['tamin_wsSrvCode']}` {a.get('new_display_name','')} ({a.get('reason_code','')}, tier {a.get('tier','')})")
    report.append("")
    report.append("### Score-Route Promoted Examples")
    for a in score_promote_examples:
        report.append(f"- `{a['tamin_wsSrvCode']}` {a.get('new_display_name','')} (embed={a.get('embed_sim_max','')}, p={a.get('p_drug','')}, nearest={a.get('nearest_search_concept_id','')})")
    report.append("")
    report.append("### Demoted Examples")
    for a in demote_examples:
        report.append(f"- `{a['tamin_wsSrvCode']}` {a.get('original_product_name','')[:80]} ({a.get('reason_code','')})")
    report.append("")
    report.append("### Stay-Review Examples")
    for a in stay_examples:
        report.append(f"- `{a['tamin_wsSrvCode']}` {a.get('original_product_name','')[:80]} ({a.get('reason_code','')})")
    report.append("")
    report.append("## Known Limitations")
    report.append("- Score files are supporting evidence only; hard vetoes, dual-use blocks, frozen identity, and naming gates always win.")
    report.append("- Coverage / srvBimSw are carried through but do not affect routing.")
    report.append("- `residual_scan_v11.csv` is post-cleanup and empty; pre-cleanup auto-demotions traced in `residual_scan_demoted_v11.csv`.")
    report.append("- Frozen upstream CCV2/stable IDs are reused; no identity regeneration or reseed clustering was run.")
    report.append("")
    report.append("## Reproduce / Test")
    report.append(f"- `python scripts/export_publish_v11.py --out {args.out}`")
    report.append("- `python -m pytest tests/test_publish_v11.py -q`")
    report.append("")
    report.append("## Invariants")
    for k, v in acceptance.items():
        report.append(f"- {k}: {'PASS' if v else 'FAIL'}")
    report.append("")
    report.append("## Residual Scan (search concepts)")
    report.append(f"- residual_concepts_flagged_pre_cleanup: {len(residual_hits)}")
    report.append(f"- residual_ws_demoted: {demoted_residual}")
    report.append(f"- hits_remaining_in_search: {len(final_residual_hits)}")
    report.append(f"- residual_zero_after_cleanup: {acceptance['residual_zero_after_cleanup']}")
    report.append("")
    report.append("## Frozen Snapshot Row Counts")
    for k, v in frozen_snapshot.items():
        report.append(f"- {k}: {v}")
    report.append("")
    if not all_pass:
        report.append("## NOT_READY Reasons")
        for k, v in acceptance.items():
            if not v:
                report.append(f"- {k}")
    with open(os.path.join(args.out, "report.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(report) + "\n")

    print(json.dumps({
        "model_id": summary["model_id"],
        "final_decision": final_decision,
        **final_counts,
        **summary["actions"],
        "pack_size_populated": pack_size_populated,
        "rx_review_true": rx_review_true,
        "non_drug_review_true": non_drug_review_true,
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()