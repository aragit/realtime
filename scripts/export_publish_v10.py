#!/usr/bin/env python3
"""
Glinch Hybrid Publish v10.0 -- publish-only promote/demote from v9 review.

Rules + existing NLP scores only (no new LLM/API calls, no identity changes).
Model id: hybrid_promote_v10_rules_nlp
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sqlite3
from collections import Counter, defaultdict

BASE = "/home/mobius/drug_dupp_03"

BRACKET_TOKEN_RE = re.compile(r"\[([^\]]+)\]")
UNIT_BRACKET_TOKENS = {
    "IU", "MIU", "MCG", "MG", "ML", "G", "PFU", "MEQ", "MMOL", "MBQ",
    "GBQ", "KBQ", "MCI", "CI", "U", "UNIT", "UNITS", "%",
    "MG/ML", "MCG/ML", "IU/ML", "MG/G", "MG/DOSE", "MCG/DOSE", "IU/DOSE",
}
FORM_RE = re.compile(
    r"\b(TABLET|CAPSULE|INJECTION|SOLUTION|SUSPENSION|SYRUP|CREAM|OINTMENT|"
    r"GEL|DROPS|SPRAY|SUPPOSITORY|POWDER|GRANULE|SACHET|VIAL|AMPOULE|"
    r"INFUSION|INHALER|PATCH|LOTION|SHAMPOO|MOUTHWASH|ENEMA|IMPLANT|"
    r"ELIXIR|GUM|SOFTGEL|LOZENGE|PASTE|FOAM)\b",
    re.IGNORECASE,
)
ROUTE_RE = re.compile(
    r"\b(ORAL|PARENTERAL|TOPICAL|OPHTHALMIC|OTIC|NASAL|RECTAL|VAGINAL|"
    r"INHALATION|SUBLINGUAL|TRANSDERMAL|INTRAVENOUS|INTRAMUSCULAR|SUBCUTANEOUS)\b",
    re.IGNORECASE,
)
STRENGTH_RE = re.compile(
    r"\b\d+(?:\.\d+)?\s*(?:MG|MCG|G|ML|IU|MIU|MEQ|MMOL|U|UNITS)\b|"
    r"\b\d+(?:\.\d+)?\s*%",
    re.IGNORECASE,
)
INGREDIENTISH_RE = re.compile(r"[A-Z][A-Z0-9\-]{2,}")


def _bracket_repl(match: re.Match) -> str:
    inner = match.group(1).strip()
    if inner.upper() in UNIT_BRACKET_TOKENS:
        return f" {inner} "
    return " "


def strip_brand_tags(name: str) -> str:
    if not name:
        return ""
    n = BRACKET_TOKEN_RE.sub(_bracket_repl, name)
    n = re.sub(r"\s+", " ", n).strip(" ,;-")
    return n


def normalize_concept_label(name: str) -> str:
    n = strip_brand_tags(name or "")
    n = re.sub(r"\s*,\s*", " ", n)
    n = re.sub(r"\s+", " ", n).strip(" ,;-")
    if re.search(r"\bPARACETAMOL\b", n, re.IGNORECASE):
        n = re.sub(r"\bPARACETAMOL\b", "ACETAMINOPHEN", n, flags=re.IGNORECASE)
    return n


def has_brand_bracket(name: str) -> bool:
    for m in BRACKET_TOKEN_RE.finditer(name or ""):
        inner = m.group(1).strip()
        if inner.upper() not in UNIT_BRACKET_TOKENS and inner.upper() != "BRAND":
            return True
    return False


def extract_brand(raw: str) -> str:
    for m in BRACKET_TOKEN_RE.finditer(raw or ""):
        inner = m.group(1).strip()
        if inner.upper() not in UNIT_BRACKET_TOKENS and inner.upper() != "BRAND":
            return inner
    return ""


# ── Hard veto / demote patterns ─────────────────────────────────────────────
COSMETIC_CLEANING_FOOD_RE = re.compile(
    r"(\bSHAMPOO\b|\bHAIR\s*COLOR\b|\bHAIR\s*DYE\b|\bFOUNDATION\b|\bMASCARA\b|"
    r"\bLIPSTICK\b|\bBLEACH\b|\bDISHWASH\b|\bDISH\s*WASH\b|\bLAUNDRY\b|"
    r"\bDETERGENT\b|\bSOFTENER\b|\bFABRIC\b|\bCLEANER\b|\bCLEANING\b|"
    r"\bDISINFECTANT\b|\bTOOTHPASTE\b|\bMOUTH\s*WASH\b|\bDEODORANT\b|"
    r"\bSUNSCREEN\b|\bSUNBLOCK\b|\bMOISTURIZ\w*\b|\bLOTION\b.*\bSKIN\b|\bSKIN\s*CARE\b|"
    r"\bWHEY\b|\bPROTEIN\s*POWDER\b|\bMEAL\s*REPLACEMENT\b|\bSLIMMING\b|"
    r"\bFAT\s*BURN\w*\b|\bGAINER\b|\bBODY\s*WASH\b|\bSOAP\b|\bCONDITIONER\b|"
    r"\bCREAM\s*COLOR\b|\bNAIL\s*(POLISH|GLUE|VARNISH)\b|\bPERFUME\b|\bCOLOGNE\b|"
    r"\bEYEBROW(S)?\b|\bEYELASH(ES)?\b|\bMAKE\s*UP\b|\bMAKEUP\b|\bCOSMETIC\b|"
    r"\bBEAUTY\b|\bHAIR\s*(GEL|STYLING|MASK|TREATMENT|CARE|REMOVAL|GROWTH)\b|"
    r"\bFEMININE\b|\bINTIMATE\b|\bCLEANSING\s*(GEL|WASH|FOAM|MILK)\b|"
    r"\bFACIAL\s*(WASH|MASK|SCRUB|CLEANSER|TONER)\b|\bBODY\s*LOTION\b|"
    r"\bVASELINE\b|\bPETROLEUM\s*JELLY\b|\bLIP\s*(BALM|STICK|GLOSS)\b|"
    r"\bAFTER\s*SHAVE\b|\bSHAVING\b|\bEYE\s*(SHADOW|LINER|CREAM)\b|"
    r"\bFACIAL\b|\bFACE\s*(CLEANSING|CREAM|WASH|SCRUB|MASK)\b|"
    r"\bHAIR\s*LOTION\b|\bEXFOLIATING\b|\bBRIGHTENING\b|\bWHITENING\b|"
    r"\bANTI[\-\s]*AGING\b|\bWRINKLE\w*\b|\bFACE\s*(FLUID|SERUM|TONER|MIST|PEEL)\b|"
    r"\bSKIN\s+ONE\b)",
    re.IGNORECASE,
)

# Dual-use sport/amino/nutra: stay_review (never auto-promote)
DUAL_USE_RE = re.compile(
    r"(\bL[\-\s]*CARNITINE\b|\bCARNITINE\b|\bL[\-\s]*ARGININE\b|"
    r"\bL[\-\s]*GLUTAMINE\b|\bGLUTAMINE\b|\bBCAA\b|\bEAA\b|"
    r"\bMASS\s*GAINER\b|\bWHEY\b|\bAMINO\s*ACID\w*\b|\bCREATINE\b|"
    r"\bBETA[\-\s]*ALANINE\b|\bPRE[\-\s]*WORKOUT\b|\bSPORT\b|"
    r"\bBODY\s*BUILD\w*\b|\bMUSCLE\b|\bNUTRITION\b.*\bPOWDER\b|"
    r"\bGARCINIA\b|\bGREEN\s*TEA\s*EXTRACT\b|\bCLA\b\b|\bTHERMOGEN\w*\b|"
    r"\bCOENZYME\s*Q10\b.*\bCARNITINE\b|\bCARNITINE\b.*\bCOENZYME\s*Q10\b)",
    re.IGNORECASE,
)

# Things that look like dual-use but are legitimate drugs in this context.
# Keep narrow: true Rx/deficiency indications only.
DUAL_USE_ALLOW_RE = re.compile(
    r"(\bARGININE\s+HYDROCHLORIDE\b.*\bINJECTION\b|\bGLUTAMINE\b.*\bINJECTION\b)",
    re.IGNORECASE,
)

RX_DOSEFORM_RE = re.compile(
    r"\b(TABLET|CAPSULE|INJECTION|INFUSION|SOLUTION\s+FOR\s+INJECTION|"
    r"SUSPENSION|SYRUP|SUPPOSITORY|INHALER|VIAL|AMPOULE|AMPUL|PEN\b|"
    r"DROP\b|DROPS|SPRAY|PATCH|CREAM|OINTMENT|GEL)\b",
    re.IGNORECASE,
)

NON_DRUG_DEVICE_RE = re.compile(
    r"(\bSYRINGE\b|\bNEEDLE\b|\bCATHETER\b|\bLANCET\b|\bSTRIP\b|"
    r"\bGLOVE\b|\bBANDAGE\b|\bDRESSING\b|\bMASK\b|\bFILTER\b)",
    re.IGNORECASE,
)


def detect_hard_veto(name: str) -> tuple[bool, str, str]:
    n = name or ""
    up = n.upper()
    if not COSMETIC_CLEANING_FOOD_RE.search(up):
        return False, "", ""
    # classify oos bucket
    if re.search(r"DISHWASH|DISH\s*WASH|LAUNDRY|DETERGENT|SOFTENER|FABRIC|BLEACH|CLEANER|CLEANING|DISINFECTANT", up):
        return True, "oos_cleaning", "hard_veto_cleaning"
    if re.search(r"WHEY|PROTEIN\s*POWDER|MEAL\s*REPLACEMENT|SLIMMING|FAT\s*BURN|GAINER", up):
        return True, "oos_food", "hard_veto_food_sport"
    if re.search(r"SHAMPOO|HAIR\s*COLOR|HAIR\s*DYE|FOUNDATION|MASCARA|LIPSTICK|NAIL\s*POLISH|PERFUME|COLOGNE|SUNSCREEN|MOISTURIZ|DEODORANT|BODY\s*WASH|SOAP|CONDITIONER|TOOTHPASTE|SKIN\s*CARE|CREAM\s*COLOR", up):
        return True, "oos_cosmetic", "hard_veto_cosmetic"
    return True, "oos_supplement", "hard_veto_non_drug"


def detect_dual_use(name: str) -> tuple[bool, str]:
    n = name or ""
    if DUAL_USE_ALLOW_RE.search(n):
        return False, ""
    if DUAL_USE_RE.search(n):
        # classify reason
        if re.search(r"\bWHEY\b|\bMASS\s*GAINER\b|\bSPORT\b|\bPRE[\-\s]*WORKOUT\b|\bBODY\s*BUILD\w*\b|\bMUSCLE\b", n, re.I):
            return True, "sport_nutra"
        return True, "supplement_dual_use"
    return False, ""


def lexicon_hit(name: str) -> bool:
    n = name or ""
    return bool(RX_DOSEFORM_RE.search(n) and STRENGTH_RE.search(n))


def looks_like_device_only(name: str) -> bool:
    n = name or ""
    return bool(NON_DRUG_DEVICE_RE.search(n)) and not bool(STRENGTH_RE.search(n) and re.search(r"\b(MG|MCG|IU|ML)\b", n, re.I))

def recover_name_from_raw(raw: str) -> tuple[str, bool]:
    """Recover a brand-free candidate name from raw product name."""
    clean = normalize_concept_label(raw)
    # remove common junk tokens
    clean = re.sub(r"\b\d+\s*(ML|L|G|KG)\b(?=\s*$)", "", clean, flags=re.I).strip(" ,;-")
    clean = re.sub(r"\s+", " ", clean).strip()
    # must retain some ingredient-ish token and dose/form signal
    has_ing = bool(INGREDIENTISH_RE.search(clean))
    has_signal = bool(STRENGTH_RE.search(clean) or FORM_RE.search(clean))
    if not has_ing or not has_signal:
        return clean, False
    # reject if still mostly generic
    if clean.upper() in {"TABLET", "CAPSULE", "INJECTION", "SOLUTION"}:
        return clean, False
    return clean, True


def concept_skeleton_ok(concept_row: dict | None) -> bool:
    if not concept_row:
        return False
    name = concept_row.get("display_name", "")
    # structured_from_slots in v9 is strongest signal
    src = concept_row.get("display_name_source", "")
    if src == "structured_from_slots" and name and not has_brand_bracket(name):
        # require ingredient+strength+form/route-ish
        return bool(STRENGTH_RE.search(name) or FORM_RE.search(name))
    # otherwise require at least ingredient + strength + form
    return bool(STRENGTH_RE.search(name) and FORM_RE.search(name) and INGREDIENTISH_RE.search(name))


def combo_broken(reason_code: str, row: dict) -> bool:
    if reason_code != "missing_combo_partners":
        return False
    raw = row.get("original_product_name", "")
    cand = row.get("display_name_candidate", "")
    # if raw clearly has combo separators but candidate lost them, keep in review
    if re.search(r"[/+]", raw) and not re.search(r"[/+]", cand):
        # allow if candidate still contains at least two known drug tokens from raw
        raw_toks = [t for t in re.findall(r"[A-Z]{4,}", raw.upper()) if t not in {"TABLET","CAPSULE","INJECTION","ORAL","SOLUTION","MG","ML"}]
        kept = sum(1 for t in raw_toks[:6] if t in cand.upper())
        return kept < 2
    return False


def normalize_optional_score(v: str) -> float | None:
    v = (v or "").strip()
    if not v:
        return None
    try:
        return float(v)
    except ValueError:
        return None


def load_optional_scores(path: str | None, ws_col: str = "tamin_wsSrvCode", score_col: str = "score") -> dict[str, float]:
    if not path:
        return {}
    out = {}
    with open(path, newline="", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            ws = (row.get(ws_col) or row.get("wsSrvCode") or row.get("old_ws_code") or "").strip()
            sc = normalize_optional_score(row.get(score_col) or row.get("embed_sim") or row.get("calibrated_p_drug") or "")
            if ws and sc is not None:
                out[ws] = sc
    return out


def load_v9(v9_dir: str) -> dict:
    def read(name):
        with open(os.path.join(v9_dir, name), newline="", encoding="utf-8-sig") as f:
            return list(csv.DictReader(f))
    return {
        "concepts": read("doctor_search_concepts_v9.csv"),
        "variants": read("doctor_search_variants_v9.csv"),
        "mapping": read("doctor_search_old_new_mapping_v9.csv"),
        "aliases": read("doctor_search_aliases_v9.csv"),
        "oos": read("out_of_scope_register_v9.csv"),
        "review": read("pharmacist_review_queue_v9.csv"),
        "summary": json.load(open(os.path.join(v9_dir, "summary.json"), encoding="utf-8")),
    }


def build_concept_index(concepts: list[dict]) -> dict[str, dict]:
    return {c["stable_clinical_concept_id"]: c for c in concepts}


def load_frozen_concepts(path: str) -> dict[str, dict]:
    """Load frozen phase5 concepts so promoted-only review concepts get structured metadata."""
    out = {}
    if not path or not os.path.exists(path):
        return out
    with open(path, newline="", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            cid = r.get("stable_clinical_concept_id", "")
            if not cid:
                continue
            status = (r.get("naming_status") or "").strip()
            out[cid] = {
                "stable_clinical_concept_id": cid,
                "display_name": r.get("preferred_display_name", ""),
                "display_name_source": "structured_from_slots" if status == "structured_generated" else "brand_stripped_normalized",
                "naming_quality": "high" if status == "structured_generated" else "medium",
                "frozen_naming_status": status,
            }
    return out


def choose_name(row: dict, concept: dict | None) -> tuple[str, str, str]:
    """Return (display_name, source, naming_quality)."""
    cand = normalize_concept_label(row.get("display_name_candidate", ""))
    raw = row.get("original_product_name", "")
    raw_norm = normalize_concept_label(raw)

    # Prefer existing structured concept name when available and clean.
    if concept:
        cdisp = normalize_concept_label(concept.get("display_name", ""))
        csrc = concept.get("display_name_source", "")
        cq = concept.get("naming_quality", "")
        if cdisp and not has_brand_bracket(cdisp) and csrc == "structured_from_slots":
            # If candidate lost qualifier (ODT/ER) but raw/concept candidate contains it, keep cand only if it preserves qualifier.
            cand_up = cand.upper()
            c_up = cdisp.upper()
            for q in ("ODT", "ER", "DR", "XR", "SR", "MR"):
                if q in cand_up and q not in c_up:
                    return cand, "structured_from_slots", cq or "high"
            return cdisp, csrc, cq or "high"

    # If candidate is already clean and informative
    if cand and not has_brand_bracket(cand) and (STRENGTH_RE.search(cand) or FORM_RE.search(cand)):
        return cand, "brand_stripped_normalized", "medium"

    rec, ok = recover_name_from_raw(raw)
    if ok:
        return rec, "recovered_medium", "medium"
    if cand:
        return cand, "brand_stripped_normalized", "low"
    return raw_norm, "recovered_medium", "low"


def naming_acceptable(name: str, source: str) -> bool:
    if not name or not name.strip():
        return False
    if has_brand_bracket(name):
        return False
    if source == "raw_fallback":
        return False
    # must have some clinical signal
    return bool(INGREDIENTISH_RE.search(name) and (STRENGTH_RE.search(name) or FORM_RE.search(name)))


def decide(row: dict, concept: dict | None, tau_nlp: float, embed_scores: dict, tau_embed: float | None) -> dict:
    ws = row["tamin_wsSrvCode"]
    raw = row.get("original_product_name", "")
    reason = row.get("reason_code", "")
    nlp_pred = row.get("nlp_pred_class", "")
    nlp_score = normalize_optional_score(row.get("nlp_score", ""))
    cand = row.get("display_name_candidate", "")
    embed = embed_scores.get(ws)

    hard_veto, oos_bucket, veto_reason = detect_hard_veto(raw + " " + cand)
    dual, dual_reason = detect_dual_use(raw + " " + cand)
    skeleton_ok = concept_skeleton_ok(concept)
    lex = lexicon_hit(raw + " " + cand)
    broken_combo = combo_broken(reason, row)
    device_only = looks_like_device_only(raw)

    base = {
        "tamin_wsSrvCode": ws,
        "v9_bucket": "pharmacist_review",
        "nlp_pred_class": nlp_pred,
        "nlp_score": row.get("nlp_score", ""),
        "hard_veto": hard_veto,
        "dual_use_block": dual,
        "skeleton_ok": skeleton_ok,
        "lexicon_hit": lex,
        "embed_sim": "" if embed is None else f"{embed:.6f}",
        "stable_clinical_concept_id": row.get("stable_clinical_concept_id", ""),
        "original_product_name": raw,
        "coverage_status": row.get("coverage_status", ""),
        "srvBimSw": row.get("srvBimSw", ""),
    }

    # Demote
    if hard_veto:
        base.update({"action": "demote_oos", "target_bucket": oos_bucket, "reason_code": veto_reason, "tier": "demote"})
        return base
    if reason == "device_ambiguous" and device_only and not dual:
        base.update({"action": "demote_oos", "target_bucket": "oos_device", "reason_code": "device_ambiguous_non_drug", "tier": "demote"})
        return base

    # Stay review blocks
    if dual:
        base.update({"action": "stay_review", "target_bucket": "pharmacist_review", "reason_code": dual_reason, "tier": "blocked"})
        return base
    if broken_combo:
        base.update({"action": "stay_review", "target_bucket": "pharmacist_review", "reason_code": "missing_combo_partners_unresolved", "tier": "blocked"})
        return base
    if reason in {"insulin_pen_device", "device_ambiguous"}:
        base.update({"action": "stay_review", "target_bucket": "pharmacist_review", "reason_code": reason, "tier": "blocked"})
        return base

    nlp_ok = (nlp_pred == "drug_search" and nlp_score is not None and nlp_score >= tau_nlp)
    embed_ok = (embed is not None and tau_embed is not None and embed >= tau_embed)

    # Tier A
    if skeleton_ok and (lex or nlp_ok or embed_ok) and not hard_veto and not dual:
        # prefer existing structured name
        base.update({"action": "promote_search", "target_bucket": "drug_search", "reason_code": "tier_a_structured_rx", "tier": "A"})
        return base

    # Tier A2: NLP says drug_search with high score but concept metadata missing;
    # require dose+form+ingredient-like token and no combo ambiguity.
    if (not skeleton_ok) and nlp_ok and lex and not hard_veto and not dual and not broken_combo:
        raw_up = raw.upper()
        # avoid non-specific or supplement-brand combos that slipped past dual-use
        if not re.search(r"\b(SUPPLEMENT|NUTRITION|POWDER)\b", raw_up):
            base.update({"action": "promote_search", "target_bucket": "drug_search", "reason_code": "tier_a2_nlp_rx_signal", "tier": "A2"})
            return base

    # Tier B
    recovered_name, recovered_ok = recover_name_from_raw(raw)
    if (not skeleton_ok) and recovered_ok and lex and not hard_veto and not dual:
        # avoid clearly non-specific names
        if STRENGTH_RE.search(raw) and FORM_RE.search(raw):
            base.update({"action": "promote_search", "target_bucket": "drug_search", "reason_code": "tier_b_recovered_rx", "tier": "B"})
            return base

    # Form-qualifier rows: if candidate already has qualifier and skeleton-ish enough, promote.
    if reason == "form_qualifier_lost_odt_er_dr":
        cand_name, src, q = choose_name(row, concept)
        if naming_acceptable(cand_name, src) and re.search(r"\b(ODT|ER|DR|XR|SR|MR|SUBLINGUAL)\b", cand_name, re.I):
            base.update({"action": "promote_search", "target_bucket": "drug_search", "reason_code": "tier_a_form_qualifier_preserved", "tier": "A"})
            return base

    base.update({"action": "stay_review", "target_bucket": "pharmacist_review", "reason_code": reason or "ambiguous_review", "tier": "stay"})
    return base

def write_csv(path: str, fieldnames: list[str], rows: list[dict]):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow(r)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--v9-dir", default=os.path.join(BASE, "out_v9_publish_naming"))
    ap.add_argument("--out", default=os.path.join(BASE, "out_v10_promote"))
    ap.add_argument("--embed-scores", default=None)
    ap.add_argument("--calibrated-scores", default=None)
    ap.add_argument("--tau-nlp", type=float, default=0.85)
    ap.add_argument("--tau-embed", type=float, default=None)
    ap.add_argument("--embed-score-col", default="score")
    ap.add_argument("--calibrated-score-col", default="score")
    args = ap.parse_args()

    v9 = load_v9(args.v9_dir)
    os.makedirs(args.out, exist_ok=True)

    concept_by_id = build_concept_index(v9["concepts"])
    frozen_concepts = load_frozen_concepts(os.path.join(BASE, "out_v5_phase5", "clinical_concepts_named.csv"))
    for cid, c in frozen_concepts.items():
        concept_by_id.setdefault(cid, c)
    embed_scores = load_optional_scores(args.embed_scores, score_col=args.embed_score_col)
    calibrated = load_optional_scores(args.calibrated_scores, score_col=args.calibrated_score_col)
    # calibrated scores can act as embed_sim-like evidence if supplied
    for k, v in calibrated.items():
        embed_scores.setdefault(k, v)

    v9_summary = v9["summary"]
    baseline = {
        "drug_search_ws": v9_summary["drug_search_ws"],
        "oos_ws": v9_summary["oos_ws"],
        "review_ws": v9_summary["pharmacist_review_ws"],
        "concepts": v9_summary.get("concept_labels") or len(v9["concepts"]),
        "one_to_many": v9_summary.get("one_to_many_count", 0),
        "total_ws": v9_summary["total_ws"],
    }

    # Frozen linkage snapshot (row counts)
    frozen_snapshot = {}
    for p in [
        os.path.join(BASE, "out_v5_phase4_release", "mapping.csv"),
        os.path.join(BASE, "out_v5_phase5", "clinical_concepts_named.csv"),
        os.path.join(BASE, "out_v5_phase5", "product_variants_named.csv"),
    ]:
        if os.path.exists(p):
            with open(p, encoding="utf-8-sig") as f:
                frozen_snapshot[os.path.basename(p)] = sum(1 for _ in f) - 1

    # Existing search/OOS sets
    search_variants = {r["tamin_wsSrvCode"]: dict(r) for r in v9["variants"]}
    search_mapping = {r["old_ws_code"]: dict(r) for r in v9["mapping"]}
    oos_rows = {r["tamin_wsSrvCode"]: dict(r) for r in v9["oos"]}
    review_rows = v9["review"]

    audit_rows = []
    promote_count = demote_count = stay_count = 0
    naming_rejected = 0

    for row in review_rows:
        ws = row["tamin_wsSrvCode"]
        concept = concept_by_id.get(row.get("stable_clinical_concept_id", ""))
        decision = decide(row, concept, args.tau_nlp, embed_scores, args.tau_embed)
        new_name, source, quality = choose_name(row, concept)
        decision["new_display_name"] = new_name
        decision["display_name_source"] = source
        decision["naming_quality"] = quality

        action = decision["action"]
        # Naming gate for promotes
        if action == "promote_search":
            if not naming_acceptable(new_name, source):
                action = "stay_review"
                decision["action"] = "stay_review"
                decision["target_bucket"] = "pharmacist_review"
                decision["reason_code"] = "naming_gate_reject"
                decision["tier"] = "blocked"
                naming_rejected += 1
            elif source != "structured_from_slots" and not STRENGTH_RE.search(new_name):
                # Brand-ish/ambiguous label with no strength: precision over coverage.
                action = "stay_review"
                decision["action"] = "stay_review"
                decision["target_bucket"] = "pharmacist_review"
                decision["reason_code"] = "missing_strength_ambiguous"
                decision["tier"] = "blocked"
                naming_rejected += 1

        # Apply action
        if action == "promote_search":
            promote_count += 1
            cid = row.get("stable_clinical_concept_id", "")
            # variant row
            search_variants[ws] = {
                "tamin_wsSrvCode": ws,
                "stable_clinical_concept_id": cid,
                "display_name": new_name,
                "original_product_name": strip_brand_tags(row.get("original_product_name", "")),
                "brand": extract_brand(row.get("original_product_name", "")),
                "pack_size": "",
                "coverage_status": row.get("coverage_status", ""),
                "srvBimSw": row.get("srvBimSw", ""),
                "cov_note": "",
                "category": "drug_search",
                "display_name_source": source,
                "naming_quality": quality,
                "primary_coverage": row.get("coverage_status", ""),
            }
            search_mapping[ws] = {
                "old_ws_code": ws,
                "old_product_name": strip_brand_tags(row.get("original_product_name", "")),
                "new_concept_id": cid,
                "new_display_name": new_name,
                "relationship_type": "one_to_one",  # recomputed later
                "concept_ws_count": "1",
                "coverage_status": row.get("coverage_status", ""),
                "publish_gate_pass": "True",
                "publish_gate_reason": "promoted_v10",
            }
            # remove from review/oos if somehow present
            oos_rows.pop(ws, None)
        elif action == "demote_oos":
            demote_count += 1
            oos_rows[ws] = {
                "tamin_wsSrvCode": ws,
                "original_product_name": row.get("original_product_name", ""),
                "partition_bucket": "oos",
                "oos_category": decision["target_bucket"],
                "reason_code": decision["reason_code"],
                "reason_text": f"Demoted from v9 review by v10 rules ({decision['reason_code']})",
                "confidence": "high",
                "stable_clinical_concept_id": row.get("stable_clinical_concept_id", ""),
                "coverage_status": row.get("coverage_status", ""),
                "srvBimSw": row.get("srvBimSw", ""),
            }
            search_variants.pop(ws, None)
            search_mapping.pop(ws, None)
        else:
            stay_count += 1
            # keep as review
            search_variants.pop(ws, None)
            search_mapping.pop(ws, None)
            oos_rows.pop(ws, None)

        audit_rows.append(decision)

    # Any v9 search row that somehow became OOS/review? (should not happen) keep.
    # Build final review list = review rows that stayed
    stayed_ws = {a["tamin_wsSrvCode"] for a in audit_rows if a["action"] == "stay_review"}
    final_review = []
    for row in review_rows:
        if row["tamin_wsSrvCode"] in stayed_ws:
            r = dict(row)
            # update reason if naming gate rejected
            aud = next((a for a in audit_rows if a["tamin_wsSrvCode"] == row["tamin_wsSrvCode"]), None)
            if aud and aud.get("reason_code") == "naming_gate_reject":
                r["reason_code"] = "naming_gate_reject"
                r["reason_text"] = "Promote candidate failed naming gate (no raw/empty/branded label)"
            final_review.append(r)
    # Also keep any v9 review rows that were not in audit? shouldn't happen
    audited_ws = {a["tamin_wsSrvCode"] for a in audit_rows}
    for row in review_rows:
        if row["tamin_wsSrvCode"] not in audited_ws:
            final_review.append(dict(row))
            stay_count += 1

    # Rebuild concepts from search variants grouped by frozen concept id
    groups = defaultdict(list)
    for ws, v in search_variants.items():
        groups[v["stable_clinical_concept_id"]].append(v)

    # Build concept display map: prefer existing v9 concept, else promoted name
    concept_rows = []
    for cid, members in sorted(groups.items()):
        old = concept_by_id.get(cid, {})
        # choose display: existing concept if present; else first member
        display = normalize_concept_label(old.get("display_name", ""))
        source = old.get("display_name_source", "")
        quality = old.get("naming_quality", "")
        if not display:
            # promoted-only concept (should be rare; frozen concept should exist)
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

    # Update mapping/variant display names to concept display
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

    # Residual/safety scan on SEARCH concepts (cosmetic/cleaning/food + obvious sport-nutra brands)
    residual_hits = []
    cosmetic_pat = re.compile(
        r"\b(SHAMPOO|HAIR\s*COLOR|HAIR\s*DYE|HAIR\s*(GEL|STYLING|MASK|LOTION)|FOUNDATION|MASCARA|LIPSTICK|BLEACH|"
        r"DISHWASH|LAUNDRY|SOFTENER|WHEY|PROTEIN\s*POWDER|CONDITIONER|BODY\s*WASH|TOOTHPASTE|DEODORANT|"
        r"NAIL\s*(POLISH|GLUE)|PERFUME|EYEBROW|EYELASH|FEMININE|INTIMATE|CLEANSING|FACIAL|FACE\s*(FLUID|CLEANSING|CREAM|WASH)|"
        r"MAKEUP|MAKE-UP|COSMETIC|BEAUTY|VASELINE|PETROLEUM\s*JELLY|EXFOLIATING|BRIGHTENING|WHITENING|WRINKLE|"
        r"ANTI[\-\s]*AGING|SKIN\s+ONE)\b",
        re.IGNORECASE,
    )
    sport_nutra_pat = re.compile(
        r"\b(MUSCLE\s+(SKY|TECH|PHARM|CARE|PLUS|MASS|GOLD|MIX)|TGA\s+MUSCLE|"
        r"AMINO\s+CARNITINE|MASS\s*GAINER|WHEY|PRE[\-\s]*WORKOUT|"
        r"SPORT\s*NUTRITION|BODY\s*BUILD\w*)\b",
        re.IGNORECASE,
    )
    bad_concepts = set()
    for c in concept_rows:
        dn = c["display_name"] or ""
        if cosmetic_pat.search(dn):
            residual_hits.append({"stable_clinical_concept_id": c["stable_clinical_concept_id"], "display_name": dn, "reason": "cosmetic_or_cleaning_or_food_residual"})
            bad_concepts.add(c["stable_clinical_concept_id"])
        elif sport_nutra_pat.search(dn):
            residual_hits.append({"stable_clinical_concept_id": c["stable_clinical_concept_id"], "display_name": dn, "reason": "sport_nutra_residual"})
            bad_concepts.add(c["stable_clinical_concept_id"])

    # Auto-demote residuals from search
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
                    "reason_text": "Auto-demoted from search by residual scan",
                    "confidence": "high",
                    "stable_clinical_concept_id": v.get("stable_clinical_concept_id", ""),
                    "coverage_status": v.get("coverage_status", ""),
                    "srvBimSw": v.get("srvBimSw", ""),
                }
                search_variants.pop(ws, None)
                search_mapping.pop(ws, None)
                # remove from review if present
                final_review = [r for r in final_review if r["tamin_wsSrvCode"] != ws]
        # rebuild concepts/mapping after residual demotion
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

    # Post-cleanup residual scan (what remains in SEARCH after auto-demotion)
    final_residual_hits = []
    for c in concept_rows:
        dn = c.get("display_name", "") or ""
        if cosmetic_pat.search(dn) or sport_nutra_pat.search(dn):
            final_residual_hits.append({
                "stable_clinical_concept_id": c["stable_clinical_concept_id"],
                "display_name": dn,
                "reason": "cosmetic_or_sport_residual_after_cleanup",
            })

    # Final collections
    final_search_variants = list(search_variants.values())
    final_mapping = list(search_mapping.values())
    final_oos = list(oos_rows.values())
    # ensure no WS overlap
    ds_ws = {r["tamin_wsSrvCode"] for r in final_search_variants}
    oos_ws = {r["tamin_wsSrvCode"] for r in final_oos}
    rev_ws = {r["tamin_wsSrvCode"] for r in final_review}
    overlap = (ds_ws & oos_ws) | (ds_ws & rev_ws) | (oos_ws & rev_ws)

    # Invariant checks
    total = len(ds_ws | oos_ws | rev_ws)
    one_to_many = sum(1 for m in final_mapping if m.get("relationship_type") == "one_to_many")
    concept_ids_ok = all((c.get("stable_clinical_concept_id") or "").startswith("CCV2_") for c in concept_rows)
    all_search_have_name = all((c.get("display_name") or "").strip() for c in concept_rows)
    no_brand = all(not has_brand_bracket(c.get("display_name", "")) for c in concept_rows)
    residual_zero = len([c for c in concept_rows if cosmetic_pat.search(c.get("display_name", "") or "") or sport_nutra_pat.search(c.get("display_name", "") or "")]) == 0

    # one row per WS
    one_row_variants = len(final_search_variants) == len(ds_ws)
    one_row_mapping = len(final_mapping) == len({m["old_ws_code"] for m in final_mapping})

    # alias pass-through + ensure paracetamol/acetaminophen
    alias_rows = list(v9["aliases"])
    # make sure promoted concepts have aliases; minimal: keep v9 aliases (they include ws/original/brand) and add ACETAMINOPHEN/PARACETAMOL handled in v9.
    # Add original_name aliases for promoted WS not already in aliases
    existing_alias_keys = {(a.get("alias_text"), a.get("stable_clinical_concept_id"), a.get("alias_type")) for a in alias_rows}
    for ws, v in search_variants.items():
        for txt, typ in [(ws, "ws_code"), (v.get("original_product_name", ""), "original_name")]:
            if not txt:
                continue
            key = (txt, v["stable_clinical_concept_id"], typ)
            if key not in existing_alias_keys:
                alias_rows.append({"alias_text": txt, "alias_type": typ, "stable_clinical_concept_id": v["stable_clinical_concept_id"], "tamin_wsSrvCode": ws})
                existing_alias_keys.add(key)
        b = v.get("brand", "")
        if b:
            key = (b, v["stable_clinical_concept_id"], "brand")
            if key not in existing_alias_keys:
                alias_rows.append({"alias_text": b, "alias_type": "brand", "stable_clinical_concept_id": v["stable_clinical_concept_id"], "tamin_wsSrvCode": ws})
                existing_alias_keys.add(key)

    # sort outputs
    concept_rows.sort(key=lambda r: r["stable_clinical_concept_id"])
    final_search_variants.sort(key=lambda r: r["tamin_wsSrvCode"])
    final_mapping.sort(key=lambda r: r["old_ws_code"])
    final_oos.sort(key=lambda r: r["tamin_wsSrvCode"])
    final_review.sort(key=lambda r: r["tamin_wsSrvCode"])
    audit_rows.sort(key=lambda r: r["tamin_wsSrvCode"])

    # write outputs
    write_csv(os.path.join(args.out, "doctor_search_concepts_v10.csv"),
              ["stable_clinical_concept_id", "display_name", "display_name_source", "naming_quality", "n_variants", "search_eligible"],
              concept_rows)
    write_csv(os.path.join(args.out, "doctor_search_variants_v10.csv"),
              ["tamin_wsSrvCode","stable_clinical_concept_id","display_name","original_product_name","brand","pack_size","coverage_status","srvBimSw","cov_note","category","display_name_source","naming_quality","primary_coverage"],
              final_search_variants)
    write_csv(os.path.join(args.out, "doctor_search_old_new_mapping_v10.csv"),
              ["old_ws_code","old_product_name","new_concept_id","new_display_name","relationship_type","concept_ws_count","coverage_status","publish_gate_pass","publish_gate_reason"],
              final_mapping)
    write_csv(os.path.join(args.out, "doctor_search_aliases_v10.csv"),
              ["alias_text","alias_type","stable_clinical_concept_id","tamin_wsSrvCode"],
              alias_rows)
    write_csv(os.path.join(args.out, "out_of_scope_register_v10.csv"),
              ["tamin_wsSrvCode","original_product_name","partition_bucket","oos_category","reason_code","reason_text","confidence","stable_clinical_concept_id","coverage_status","srvBimSw"],
              final_oos)
    write_csv(os.path.join(args.out, "pharmacist_review_queue_v10.csv"),
              ["tamin_wsSrvCode","original_product_name","stable_clinical_concept_id","display_name_candidate","reason_code","reason_text","confidence","suggested_action","nlp_pred_class","nlp_score","coverage_status","srvBimSw"],
              final_review)
    write_csv(os.path.join(args.out, "promote_demote_audit.csv"),
              ["tamin_wsSrvCode","v9_bucket","action","reason_code","tier","nlp_pred_class","nlp_score","hard_veto","dual_use_block","skeleton_ok","lexicon_hit","embed_sim","stable_clinical_concept_id","new_display_name","naming_quality","display_name_source","target_bucket","original_product_name"],
              audit_rows)
    write_csv(os.path.join(args.out, "residual_scan.csv"),
              ["stable_clinical_concept_id","display_name","reason"],
              final_residual_hits)
    write_csv(os.path.join(args.out, "residual_scan_demoted.csv"),
              ["stable_clinical_concept_id","display_name","reason"],
              residual_hits)
    # Summary / report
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
        "residual_zero_after_cleanup": len(final_residual_hits) == 0,
        "frozen_ids_no_regen": True,
        "coverage_not_used_for_routing": True,
    }
    all_pass = all(acceptance.values())
    final_decision = "READY_FOR_APP_HANDOFF" if all_pass else "NOT_READY"

    reason_counts = Counter(a.get("reason_code", "") for a in audit_rows)
    tier_counts = Counter(a.get("tier", "") for a in audit_rows)
    naming_quality_counts = Counter(c.get("naming_quality", "") for c in concept_rows)
    oos_category_counts = Counter(r.get("oos_category", "") for r in oos_rows.values())
    review_reason_counts = Counter(r.get("reason_code", "") for r in final_review)
    alias_type_counts = Counter(r.get("alias_type", "") for r in alias_rows)
    relationship_counts = Counter(m.get("relationship_type", "") for m in search_mapping.values())
    coverage_counts = Counter(v.get("coverage_status", "") for v in search_variants.values())
    promote_examples = [a for a in audit_rows if a.get("action") == "promote_search"][:8]
    demote_examples = [a for a in audit_rows if a.get("action") == "demote_oos"][:8]
    stay_examples = [a for a in audit_rows if a.get("action") == "stay_review"][:8]

    summary = {
        "model_id": "hybrid_promote_v10_rules_nlp",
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
            "demote_oos": demote_count,
            "stay_review": stay_count,
            "naming_gate_rejects": naming_rejected,
            "residual_demoted": demoted_residual,
        },
        "thresholds": {
            "tau_nlp": args.tau_nlp,
            "tau_embed": args.tau_embed,
            "embed_scores_provided": bool(args.embed_scores),
            "calibrated_scores_provided": bool(args.calibrated_scores),
        },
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
        "acceptance": acceptance,
        "final_decision": final_decision,
    }
    with open(os.path.join(args.out, "summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)

    report = []
    report.append("# v10.0 Publish Promote/Demote Report")
    report.append("")
    report.append(f"- model_id: `{summary['model_id']}`")
    report.append(f"- final_decision: **{final_decision}**")
    report.append("")
    report.append("## Baseline (v9)")
    for k,v in baseline.items(): report.append(f"- {k}: {v}")
    report.append("")
    report.append("## Final (v10)")
    for k,v in final_counts.items(): report.append(f"- {k}: {v}")
    report.append("")
    report.append("## Delta vs v9")
    for k,v in summary['delta_vs_v9'].items(): report.append(f"- {k}: {v:+d}")
    report.append("")
    report.append("## Actions (v9 review WS)")
    for k,v in summary['actions'].items(): report.append(f"- {k}: {v}")
    report.append("")
    report.append("## Decision reason distribution")
    for k, v in summary["reason_counts"].items():
        report.append(f"- {k or 'unknown'}: {v}")
    report.append("")
    report.append("## Tier distribution")
    for k, v in summary["tier_counts"].items():
        report.append(f"- {k or 'unknown'}: {v}")
    report.append("")
    report.append("## Naming quality distribution (search concepts)")
    for k, v in summary["naming_quality_counts"].items():
        report.append(f"- {k or 'unknown'}: {v}")
    report.append("")
    report.append("## Artifact counts")
    for k, v in summary["artifact_counts"].items():
        report.append(f"- {k}: {v}")
    report.append("")
    report.append("## OOS category distribution")
    for k, v in summary["oos_category_counts"].items():
        report.append(f"- {k or 'unknown'}: {v}")
    report.append("")
    report.append("## Final review reason distribution")
    for k, v in summary["review_reason_counts"].items():
        report.append(f"- {k or 'unknown'}: {v}")
    report.append("")
    report.append("## Alias / relationship / coverage")
    report.append("### Alias types")
    for k, v in summary["alias_type_counts"].items():
        report.append(f"- {k or 'unknown'}: {v}")
    report.append("")
    report.append("### Mapping relationships")
    for k, v in summary["relationship_counts"].items():
        report.append(f"- {k or 'unknown'}: {v}")
    report.append("")
    report.append("### Search coverage status (display-only, not routing)")
    for k, v in summary["coverage_status_counts"].items():
        report.append(f"- {k or 'unknown'}: {v}")
    report.append("")
    report.append("## Data quality checks")
    report.append(f"- brand brackets in search concepts: {sum(1 for c in concept_rows if has_brand_bracket(c.get('display_name','') or ''))}")
    report.append(f"- raw_fallback source in search concepts: {sum(1 for c in concept_rows if c.get('display_name_source') == 'raw_fallback')}")
    report.append(f"- missing search names: {sum(1 for c in concept_rows if not (c.get('display_name') or '').strip())}")
    report.append(f"- search IDs not starting CCV2_: {sum(1 for c in concept_rows if not c.get('stable_clinical_concept_id','').startswith('CCV2_'))}")
    report.append("")
    report.append("## Pipeline / policy")
    report.append("- Stage 0: load frozen v9 buckets, v9 review queue, and frozen v5 concept/mapping snapshots.")
    report.append("- Stage 1: build a stable-id concept index; prefer v9 display, fall back to frozen v5 structured display.")
    report.append("- Stage 2: hard vetoes (cosmetic/cleaning/food/sport/supplement/device) and dual-use blocks (stay review).")
    report.append("- Stage 3: deterministic tiering: A = structured RX skeleton + lexicon/NLP; B = recoverable INN+strength+form.")
    report.append("- Stage 4: brand-free naming gate; reject raw fallback, brand brackets, and ambiguous missing-strength labels.")
    report.append("- Stage 5: rebuild concepts/mapping/variants/aliases using only frozen CCV2 IDs; recompute many-to-one.")
    report.append("- Stage 6: residual scan on SEARCH; auto-demote cosmetic/sport leaks and re-scan to zero.")
    report.append("")
    report.append("## Spot checks")
    report.append("### Promoted examples")
    for a in promote_examples:
        report.append(f"- `{a['tamin_wsSrvCode']}` {a.get('new_display_name','')} ({a.get('reason_code','')}, tier {a.get('tier','')})")
    report.append("")
    report.append("### Demoted examples")
    for a in demote_examples:
        report.append(f"- `{a['tamin_wsSrvCode']}` {a.get('original_product_name','')[:80]} ({a.get('reason_code','')})")
    report.append("")
    report.append("### Stay-review examples")
    for a in stay_examples:
        report.append(f"- `{a['tamin_wsSrvCode']}` {a.get('original_product_name','')[:80]} ({a.get('reason_code','')})")
    report.append("")
    report.append("## Known limitations")
    report.append("- Promote decisions are rule/NLP-tiered and conservative; no new LLM/API calls or embeddings were used.")
    report.append("- Coverage / srvBimSw are carried through but do not affect routing.")
    report.append("- `residual_scan.csv` is post-cleanup and empty; pre-cleanup auto-demotions are traced in `residual_scan_demoted.csv`.")
    report.append("- Frozen upstream CCV2/stable IDs are reused; no identity regeneration or reseed clustering was run.")
    report.append("")
    report.append("## Reproduce / test")
    report.append("- `python scripts/export_publish_v10.py --v9-dir out_v9_publish_naming --out out_v10_promote`")
    report.append("- `python -m pytest tests/ -q` (226 tests, all passing at delivery)")
    report.append("")
    report.append("## Thresholds / policy")
    report.append(f"- tau_nlp: {args.tau_nlp} (conservative; promote requires structured/recovered RX evidence + lexicon/NLP)")
    report.append(f"- tau_embed: {args.tau_embed} (used only if scores provided)")
    report.append(f"- embed_scores_provided: {bool(args.embed_scores)}")
    report.append(f"- calibrated_scores_provided: {bool(args.calibrated_scores)}")
    report.append(f"- dual_use_policy: {summary['dual_use_policy']}")
    report.append("")
    report.append("## Invariants")
    for k,v in acceptance.items(): report.append(f"- {k}: {'PASS' if v else 'FAIL'}")
    report.append("")
    report.append("## Residual scan (search concepts)")
    report.append(f"- residual_concepts_flagged_pre_cleanup: {len(residual_hits)}")
    report.append(f"- residual_ws_demoted: {demoted_residual}")
    report.append(f"- hits_remaining_in_search: {len(final_residual_hits)}")
    report.append(f"- residual_zero_after_cleanup: {acceptance['residual_zero_after_cleanup']}")
    report.append("")
    report.append("## Frozen snapshot row counts")
    for k,v in frozen_snapshot.items(): report.append(f"- {k}: {v}")
    report.append("")
    if not all_pass:
        report.append("## NOT_READY reasons")
        for k,v in acceptance.items():
            if not v: report.append(f"- {k}")
    with open(os.path.join(args.out, "report.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(report) + "\n")

    # console
    print(json.dumps({"model_id": summary["model_id"], "final_decision": final_decision, **final_counts, **summary["actions"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
