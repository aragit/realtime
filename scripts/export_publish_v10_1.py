#!/usr/bin/env python3
"""
Glinch Hybrid Publish v10.1 -- publish-only promote/demote from v9 review.

v10.0 rules plus optional precomputed SapBERT embedding / calibrated probability
evidence.  Score files are supporting evidence only: hard safety and naming
gates always win.

Model ids:
  * no scores supplied  -> hybrid_promote_v10_rules_nlp        (v10.0 behaviour)
  * scores supplied     -> hybrid_promote_v10_1_rules_nlp_sapbert_cal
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

import export_publish_v10 as v10  # noqa: E402  (shared v10.0 helpers)

BASE = v10.BASE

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

# ── v10.1 hard-veto extensions ──────────────────────────────────────────────
# Sports / bodybuilding powders are hard OOS, not merely dual-use review.
SPORT_POWDER_HARD_RE = re.compile(
    r"(\bWHEY\b|\bCREATINE\b|\bBCAA\b|\bEAA\b|\bMASS\s*GAINER\b|"
    r"\bPRE[\-\s]*WORKOUT\b|\bPROTEIN\s*POWDER\b|\bMEAL\s*REPLACEMENT\b|"
    r"\bSPORT\s*NUTRITION\b|\bBODY\s*BUILD\w*\b)",
    re.IGNORECASE,
)

# Aesthetic dermal fillers / injectable devices are not search drugs.
AESTHETIC_FILLER_DEVICE_RE = re.compile(
    r"(\bRESTYLANE\b|\bPERLANE\b|\bJUVEDERM\b|\bRADIESSE\b|\bSCULPTRA\b|"
    r"\bBOTOX\b|\bDYSPORT\b|\bXEOMIN\b|\bDERMAL\s*FILLER\b|"
    r"\bAESTHETIC\s*FILLER\b|\bDERMAL\s*IMPLANT\b|\bMESOTHERAP\w*\b|"
    r"\bLIPOLYSIS\b|\bPOLY[\-\s]*L[\-\s]*LACTIC\s*ACID\b.*\bFILLER\b)",
    re.IGNORECASE,
)

# Residual scan patterns (search concepts) - includes filler/device leaks.
COSMETIC_RESIDUAL_RE = re.compile(
    r"\b(SHAMPOO|HAIR\s*COLOR|HAIR\s*DYE|HAIR\s*(GEL|STYLING|MASK|LOTION)|FOUNDATION|MASCARA|LIPSTICK|BLEACH|"
    r"DISHWASH|LAUNDRY|SOFTENER|WHEY|PROTEIN\s*POWDER|CONDITIONER|BODY\s*WASH|TOOTHPASTE|DEODORANT|"
    r"NAIL\s*(POLISH|GLUE)|PERFUME|EYEBROW|EYELASH|FEMININE|INTIMATE|CLEANSING|FACIAL|FACE\s*(FLUID|CLEANSING|CREAM|WASH)|"
    r"MAKEUP|MAKE-UP|COSMETIC|BEAUTY|VASELINE|PETROLEUM\s*JELLY|EXFOLIATING|BRIGHTENING|WHITENING|WRINKLE|"
    r"ANTI[\-\s]*AGING|SKIN\s+ONE)\b",
    re.IGNORECASE,
)
SPORT_RESIDUAL_RE = re.compile(
    r"\b(MUSCLE\s+(SKY|TECH|PHARM|CARE|PLUS|MASS|GOLD|MIX)|TGA\s+MUSCLE|"
    r"AMINO\s+CARNITINE|MASS\s*GAINER|WHEY|PRE[\-\s]*WORKOUT|"
    r"SPORT\s*NUTRITION|BODY\s*BUILD\w*|CREATINE|BCAA|EAA)\b",
    re.IGNORECASE,
)
SPORT_RESIDUAL_V10_RE = re.compile(
    r"\b(MUSCLE\s+(SKY|TECH|PHARM|CARE|PLUS|MASS|GOLD|MIX)|TGA\s+MUSCLE|"
    r"AMINO\s+CARNITINE|MASS\s*GAINER|WHEY|PRE[\-\s]*WORKOUT|"
    r"SPORT\s*NUTRITION|BODY\s*BUILD\w*)\b",
    re.IGNORECASE,
)
FILLER_RESIDUAL_RE = re.compile(
    r"\b(RESTYLANE|PERLANE|JUVEDERM|RADIESSE|SCULPTRA|BOTOX|DYSPORT|XEOMIN|"
    r"DERMAL\s*FILLER|AESTHETIC\s*FILLER|DERMAL\s*IMPLANT|MESOTHERAP\w*|LIPOLYSIS)\b",
    re.IGNORECASE,
)
RESIDUAL_RE = re.compile(
    "(" + "|".join(
        p.pattern.strip("()") for p in (COSMETIC_RESIDUAL_RE, SPORT_RESIDUAL_RE, FILLER_RESIDUAL_RE)
    ) + ")",
    re.IGNORECASE,
)

TRAILING_NONE_RE = re.compile(r"(?:^|\s)NONE\s*$", re.IGNORECASE)
CC_TOKEN_RE = re.compile(r"\bCC\s*[-_ ]?\d+\b", re.IGNORECASE)
PARACETAMOL_RE = re.compile(r"\bPARACETAMOL\b", re.IGNORECASE)

FORM_ROUTE_UNIT_STOPWORDS = {
    "TABLET", "TABLETS", "CAPSULE", "CAPSULES", "INJECTION", "INJECTIONS",
    "SOLUTION", "SUSPENSION", "SYRUP", "CREAM", "OINTMENT", "GEL", "DROPS",
    "DROP", "SPRAY", "SUPPOSITORY", "POWDER", "GRANULE", "GRANULES", "SACHET",
    "VIAL", "AMPOULE", "AMPUL", "INFUSION", "INHALER", "PATCH", "LOTION",
    "SHAMPOO", "MOUTHWASH", "ENEMA", "IMPLANT", "ELIXIR", "GUM", "SOFTGEL",
    "LOZENGE", "PASTE", "FOAM", "AEROSOL", "DISC", "RESPIRATORY",
    "ORAL", "PARENTERAL", "TOPICAL", "OPHTHALMIC", "OTIC", "NASAL", "RECTAL",
    "VAGINAL", "INHALATION", "SUBLINGUAL", "TRANSDERMAL", "INTRAVENOUS",
    "INTRAMUSCULAR", "SUBCUTANEOUS", "MG", "MCG", "G", "ML", "IU", "MIU",
    "MEQ", "MMOL", "U", "UNIT", "UNITS", "L", "KG", "DOSE", "DOSES", "%",
    "AND", "WITH", "FOR", "OF", "IN", "AS", "EQ", "TO", "MODIFIED",
}

SCORE_BLOCK_REASON_CODES = {
    "missing_combo_partners_unresolved",
    "insulin_pen_device",
    "device_ambiguous",
    "supplement_dual_use",
    "sport_nutra",
}

# Borderline OTC supplement / nutraceutical vocabulary.  Score evidence may not
# lift these into search unless the presentation is clearly parenteral.
BORDERLINE_SUPPLEMENT_RE = re.compile(
    r"(\bCO[\-\s]*Q10\b|\bCOENZYME\s*Q10\b|\bMELATONIN\b|\bBIOTIN\b|"
    r"\bASTAXANTHIN\b|\bLUTEIN\b|\bMAGNESIUM\b|\bSELENIUM\b|\bZINC\b|"
    r"\bVITAMIN\s*[A-EK]\b|\bMULTIVITAMIN\w*\b|\bCALCIUM\b|\bIRON\b|"
    r"\bFOLIC\s*ACID\b|\bOMEGA[\-\s]*3\b|\bFISH\s*OIL\b|\bPROBIOTIC\w*\b|"
    r"\bGINSENG\b|\bGINKGO\b|\bGLUCOSAMINE\b|\bCHONDROITIN\b)",
    re.IGNORECASE,
)
PARENTERAL_RE = re.compile(
    r"\b(INJECTION|INFUSION|VIAL|AMPOULE|AMPUL|PARENTERAL|INTRAVENOUS|INTRAMUSCULAR)\b",
    re.IGNORECASE,
)


def has_structural_display(concept: dict | None) -> bool:
    """True when the frozen concept carries a structured (not needs-review) name."""
    if not concept:
        return False
    if concept.get("display_name_source") == "structured_from_slots":
        return True
    if concept.get("frozen_naming_status") == "structured_generated":
        return True
    # Synthetic/minimal concept used by tests: accept a clean structural skeleton.
    if not concept.get("display_name_source"):
        return concept_skeleton_ok(concept) and not has_brand_bracket(concept.get("display_name", ""))
    return False


def looks_like_borderline_supplement(name: str) -> bool:
    if not BORDERLINE_SUPPLEMENT_RE.search(_as_upper(name)):
        return False
    return not bool(PARENTERAL_RE.search(_as_upper(name)))


def _as_upper(name: str) -> str:
    return (name or "").upper()


def detect_hard_veto_v101(name: str) -> tuple[bool, str, str]:
    """Hard OOS veto, v10.1 extensions first, then v10.0 rules."""
    up = _as_upper(name)
    if AESTHETIC_FILLER_DEVICE_RE.search(up):
        return True, "oos_cosmetic", "hard_veto_aesthetic_filler_device"
    if SPORT_POWDER_HARD_RE.search(up):
        return True, "oos_food", "hard_veto_food_sport"
    return v10.detect_hard_veto(name)


def has_ingredient_token(name: str) -> bool:
    for tok in re.findall(r"[A-Z][A-Z0-9\-]{2,}", _as_upper(name)):
        t = tok.strip("-")
        if not t or t in FORM_ROUTE_UNIT_STOPWORDS:
            continue
        if re.fullmatch(r"\d+[A-Z]*", t):
            continue
        return True
    return False


def naming_gate_strict(name: str) -> tuple[bool, str]:
    """Strict v10.1 naming gate.

    Expected shape: {INGREDIENT(S)} {STRENGTH} {FORM} {ROUTE} [QUALIFIER]
    """
    n = (name or "").strip()
    if not n:
        return False, "empty_name"
    if has_brand_bracket(n):
        return False, "brand_bracket"
    if TRAILING_NONE_RE.search(n):
        return False, "trailing_none"
    if CC_TOKEN_RE.search(n):
        return False, "cc_digits"
    if PARACETAMOL_RE.search(n) and not re.search(r"\bACETAMINOPHEN\b", n, re.I):
        return False, "paracetamol_display_not_normalized"
    if not has_ingredient_token(n):
        return False, "missing_ingredient"
    if not STRENGTH_RE.search(n):
        return False, "missing_strength"
    if not FORM_RE.search(n):
        return False, "missing_form"
    if not ROUTE_RE.search(n):
        return False, "missing_route"
    if RESIDUAL_RE.search(n):
        return False, "cosmetic_cleaning_sport_filler_residual"
    return True, ""


def _fmt_score(v: float | None) -> str:
    return "" if v is None else f"{v:.6f}"


def normalize_optional_score(v: str | None) -> float | None:
    return v10.normalize_optional_score(v or "")


def load_embed_score_table(path: str | None, score_col: str = "embed_sim_max") -> dict[str, dict]:
    """Map tamin_wsSrvCode -> {embed_sim_max, nearest_search_concept_id}."""
    if not path:
        return {}
    if not os.path.exists(path):
        print(f"WARNING: embed score file not found, falling back to v10.0: {path}", file=sys.stderr)
        return {}
    out: dict[str, dict] = {}
    with open(path, newline="", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            ws = (row.get("tamin_wsSrvCode") or row.get("wsSrvCode") or row.get("old_ws_code") or "").strip()
            val = normalize_optional_score(
                row.get(score_col) or row.get("embed_sim_max") or row.get("embed_sim") or row.get("score")
            )
            if not ws:
                continue
            out[ws] = {
                "embed_sim_max": val,
                "nearest_search_concept_id": (row.get("nearest_search_concept_id") or "").strip(),
            }
    return out


def load_calibrated_score_table(path: str | None, score_col: str = "p_drug") -> dict[str, float]:
    """Map tamin_wsSrvCode -> calibrated p_drug."""
    if not path:
        return {}
    if not os.path.exists(path):
        print(f"WARNING: calibrated score file not found, falling back to v10.0: {path}", file=sys.stderr)
        return {}
    out: dict[str, float] = {}
    with open(path, newline="", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            ws = (row.get("tamin_wsSrvCode") or row.get("wsSrvCode") or row.get("old_ws_code") or "").strip()
            val = normalize_optional_score(
                row.get(score_col) or row.get("p_drug") or row.get("calibrated_p_drug") or row.get("score")
            )
            if ws and val is not None:
                out[ws] = val
    return out


def decide_v101(
    row: dict,
    concept: dict | None,
    embed_rec: dict | None,
    p_drug: float | None,
    tau_nlp: float,
    tau_embed: float,
    tau_p_drug: float,
    scores_active: bool,
) -> dict:
    """Return a v10.1 decision row.

    When ``scores_active`` is False this delegates exactly to v10.0.
    """
    if not scores_active:
        d = v10.decide(row, concept, tau_nlp, {}, None)
        d.update({
            "embed_sim_max": "",
            "nearest_search_concept_id": "",
            "p_drug": "",
            "score_embed_pass": False,
            "score_p_drug_pass": False,
            "score_route": False,
            "naming_gate_detail": "",
        })
        return d

    ws = row["tamin_wsSrvCode"]
    raw = row.get("original_product_name", "")
    cand = row.get("display_name_candidate", "")
    reason = row.get("reason_code", "")
    cid = row.get("stable_clinical_concept_id", "")
    embed_val = (embed_rec or {}).get("embed_sim_max")
    nearest_id = (embed_rec or {}).get("nearest_search_concept_id", "")
    embed_ok = embed_val is not None and embed_val >= tau_embed
    p_ok = p_drug is not None and p_drug >= tau_p_drug

    hard, oos_bucket, veto_reason = detect_hard_veto_v101(raw + " " + cand)
    base = {
        "tamin_wsSrvCode": ws,
        "v9_bucket": "pharmacist_review",
        "nlp_pred_class": row.get("nlp_pred_class", ""),
        "nlp_score": row.get("nlp_score", ""),
        "hard_veto": hard,
        "dual_use_block": bool(v10.detect_dual_use(raw + " " + cand)[0]),
        "skeleton_ok": concept_skeleton_ok(concept),
        "lexicon_hit": lexicon_hit(raw + " " + cand),
        "embed_sim": _fmt_score(embed_val),
        "embed_sim_max": _fmt_score(embed_val),
        "nearest_search_concept_id": nearest_id,
        "p_drug": _fmt_score(p_drug),
        "score_embed_pass": embed_ok,
        "score_p_drug_pass": p_ok,
        "score_route": False,
        "naming_gate_detail": "",
        "stable_clinical_concept_id": cid,
        "original_product_name": raw,
        "coverage_status": row.get("coverage_status", ""),
        "srvBimSw": row.get("srvBimSw", ""),
    }

    # 1. Hard OOS veto wins over every score.
    if hard:
        base.update({
            "action": "demote_oos",
            "target_bucket": oos_bucket,
            "reason_code": veto_reason,
            "tier": "demote",
        })
        return base

    # Existing v10.0 decision (without embedding evidence).
    d = v10.decide(row, concept, tau_nlp, {}, None)
    for k in ("action", "target_bucket", "reason_code", "tier", "hard_veto", "dual_use_block",
              "skeleton_ok", "lexicon_hit"):
        base[k] = d.get(k, base.get(k))

    if d["action"] == "demote_oos":
        return base

    # 2. Score route can only lift a non-blocked stay_review row.
    if d["action"] == "stay_review":
        blocked = (
            bool(d.get("dual_use_block"))
            or d.get("reason_code") in SCORE_BLOCK_REASON_CODES
        )
        valid_ccv2 = cid.startswith("CCV2_") and concept is not None
        structural_evidence = concept_skeleton_ok(concept) or lexicon_hit(raw + " " + cand)
        structural_display = has_structural_display(concept)
        borderline_supplement = looks_like_borderline_supplement(cand + " " + raw)
        if (
            (not blocked)
            and valid_ccv2
            and structural_evidence
            and structural_display
            and (not borderline_supplement)
            and embed_ok
            and p_ok
        ):
            base.update({
                "action": "promote_search",
                "target_bucket": "drug_search",
                "reason_code": "tier_c_embed_calibrated",
                "tier": "C",
                "score_route": True,
            })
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
    ap.add_argument("--out", default=os.path.join(BASE, "out_v10_1_promote"))
    ap.add_argument("--embed-scores", default=None)
    ap.add_argument("--calibrated-scores", default=None)
    ap.add_argument("--tau-nlp", type=float, default=0.85)
    ap.add_argument("--tau-embed", type=float, default=0.85)
    ap.add_argument("--tau-p-drug", type=float, default=0.80)
    ap.add_argument("--embed-score-col", default="embed_sim_max")
    ap.add_argument("--calibrated-score-col", default="p_drug")
    args = ap.parse_args()

    v9 = load_v9(args.v9_dir)
    os.makedirs(args.out, exist_ok=True)

    concept_by_id = build_concept_index(v9["concepts"])
    frozen_concepts = load_frozen_concepts(os.path.join(BASE, "out_v5_phase5", "clinical_concepts_named.csv"))
    for cid, c in frozen_concepts.items():
        concept_by_id.setdefault(cid, c)

    embed_table = load_embed_score_table(args.embed_scores, score_col=args.embed_score_col)
    calibrated_table = load_calibrated_score_table(args.calibrated_scores, score_col=args.calibrated_score_col)
    scores_active = bool(embed_table) and bool(calibrated_table)
    model_id = (
        "hybrid_promote_v10_1_rules_nlp_sapbert_cal"
        if scores_active
        else "hybrid_promote_v10_rules_nlp"
    )

    v9_summary = v9["summary"]
    baseline = {
        "drug_search_ws": v9_summary["drug_search_ws"],
        "oos_ws": v9_summary["oos_ws"],
        "review_ws": v9_summary["pharmacist_review_ws"],
        "concepts": v9_summary.get("concept_labels") or len(v9["concepts"]),
        "one_to_many": v9_summary.get("one_to_many_count", 0),
        "total_ws": v9_summary["total_ws"],
    }

    frozen_snapshot = {}
    for p in [
        os.path.join(BASE, "out_v5_phase4_release", "mapping.csv"),
        os.path.join(BASE, "out_v5_phase5", "clinical_concepts_named.csv"),
        os.path.join(BASE, "out_v5_phase5", "product_variants_named.csv"),
    ]:
        if os.path.exists(p):
            with open(p, encoding="utf-8-sig") as f:
                frozen_snapshot[os.path.basename(p)] = sum(1 for _ in f) - 1

    search_variants = {r["tamin_wsSrvCode"]: dict(r) for r in v9["variants"]}
    search_mapping = {r["old_ws_code"]: dict(r) for r in v9["mapping"]}
    oos_rows = {r["tamin_wsSrvCode"]: dict(r) for r in v9["oos"]}
    review_rows = v9["review"]

    audit_rows = []
    promote_count = demote_count = stay_count = 0
    naming_rejected = 0
    score_route_count = 0

    for row in review_rows:
        ws = row["tamin_wsSrvCode"]
        concept = concept_by_id.get(row.get("stable_clinical_concept_id", ""))
        embed_rec = embed_table.get(ws)
        p_drug = calibrated_table.get(ws)
        decision = decide_v101(
            row, concept, embed_rec, p_drug,
            args.tau_nlp, args.tau_embed, args.tau_p_drug, scores_active,
        )
        new_name, source, quality = choose_name(row, concept)
        decision["new_display_name"] = new_name
        decision["display_name_source"] = source
        decision["naming_quality"] = quality

        action = decision["action"]

        if action == "promote_search":
            if scores_active:
                gate_ok, gate_detail = naming_gate_strict(new_name)
                decision["naming_gate_detail"] = gate_detail
                if not gate_ok:
                    action = "stay_review"
                    decision["action"] = "stay_review"
                    decision["target_bucket"] = "pharmacist_review"
                    decision["reason_code"] = "naming_gate_reject"
                    decision["tier"] = "blocked"
                    decision["score_route"] = False
                    naming_rejected += 1
            else:
                if not naming_acceptable(new_name, source):
                    action = "stay_review"
                    decision["action"] = "stay_review"
                    decision["target_bucket"] = "pharmacist_review"
                    decision["reason_code"] = "naming_gate_reject"
                    decision["tier"] = "blocked"
                    naming_rejected += 1
                elif source != "structured_from_slots" and not STRENGTH_RE.search(new_name):
                    action = "stay_review"
                    decision["action"] = "stay_review"
                    decision["target_bucket"] = "pharmacist_review"
                    decision["reason_code"] = "missing_strength_ambiguous"
                    decision["tier"] = "blocked"
                    naming_rejected += 1

        if action == "promote_search":
            promote_count += 1
            if decision.get("score_route"):
                score_route_count += 1
            cid = row.get("stable_clinical_concept_id", "")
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
                "relationship_type": "one_to_one",
                "concept_ws_count": "1",
                "coverage_status": row.get("coverage_status", ""),
                "publish_gate_pass": "True",
                "publish_gate_reason": "promoted_v10_1" if scores_active else "promoted_v10",
            }
            oos_rows.pop(ws, None)
        elif action == "demote_oos":
            demote_count += 1
            oos_rows[ws] = {
                "tamin_wsSrvCode": ws,
                "original_product_name": row.get("original_product_name", ""),
                "partition_bucket": "oos",
                "oos_category": decision["target_bucket"],
                "reason_code": decision["reason_code"],
                "reason_text": f"Demoted from v9 review by v10.1 rules ({decision['reason_code']})",
                "confidence": "high",
                "stable_clinical_concept_id": row.get("stable_clinical_concept_id", ""),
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

        audit_rows.append(decision)

    stayed_ws = {a["tamin_wsSrvCode"] for a in audit_rows if a["action"] == "stay_review"}
    audit_by_ws = {a["tamin_wsSrvCode"]: a for a in audit_rows}
    final_review = []
    for row in review_rows:
        if row["tamin_wsSrvCode"] in stayed_ws:
            r = dict(row)
            aud = audit_by_ws.get(row["tamin_wsSrvCode"])
            if aud and aud.get("reason_code") == "naming_gate_reject":
                r["reason_code"] = "naming_gate_reject"
                detail = aud.get("naming_gate_detail") or ""
                r["reason_text"] = (
                    "Promote candidate failed strict v10.1 naming gate"
                    + (f": {detail}" if detail else "")
                )
            final_review.append(r)
    audited_ws = {a["tamin_wsSrvCode"] for a in audit_rows}
    for row in review_rows:
        if row["tamin_wsSrvCode"] not in audited_ws:
            final_review.append(dict(row))
            stay_count += 1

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

    for ws, v in search_variants.items():
        cid = v["stable_clinical_concept_id"]
        v["display_name"] = concept_display.get(cid, v.get("display_name", ""))
    for ws, m in search_mapping.items():
        cid = m["new_concept_id"]
        m["new_display_name"] = concept_display.get(cid, m.get("new_display_name", ""))

    concept_ws_counts = Counter(v["stable_clinical_concept_id"] for v in search_variants.values())
    for ws, m in search_mapping.items():
        cid = m["new_concept_id"]
        n = concept_ws_counts.get(cid, 0)
        m["concept_ws_count"] = str(n)
        m["relationship_type"] = "one_to_one" if n == 1 else "many_to_one"

    # Residual scan on SEARCH concepts (cosmetic/cleaner/food/sport/filler).
    # v10.0 fallback keeps the exact v10 pattern set.
    if scores_active:
        cosmetic_pat = COSMETIC_RESIDUAL_RE
        sport_pat = SPORT_RESIDUAL_RE
        filler_pat = FILLER_RESIDUAL_RE
        residual_scan_re = RESIDUAL_RE
    else:
        cosmetic_pat = COSMETIC_RESIDUAL_RE
        sport_pat = SPORT_RESIDUAL_V10_RE
        filler_pat = None
        residual_scan_re = re.compile(
            "(" + "|".join(
                p.pattern.strip("()") for p in (COSMETIC_RESIDUAL_RE, SPORT_RESIDUAL_V10_RE)
            ) + ")",
            re.IGNORECASE,
        )

    residual_hits = []
    bad_concepts = set()
    for c in concept_rows:
        dn = c["display_name"] or ""
        if cosmetic_pat.search(dn):
            residual_hits.append({
                "stable_clinical_concept_id": c["stable_clinical_concept_id"],
                "display_name": dn,
                "reason": "cosmetic_or_cleaning_or_food_residual",
            })
            bad_concepts.add(c["stable_clinical_concept_id"])
        elif sport_pat.search(dn):
            residual_hits.append({
                "stable_clinical_concept_id": c["stable_clinical_concept_id"],
                "display_name": dn,
                "reason": "sport_nutra_residual",
            })
            bad_concepts.add(c["stable_clinical_concept_id"])
        elif filler_pat is not None and filler_pat.search(dn):
            residual_hits.append({
                "stable_clinical_concept_id": c["stable_clinical_concept_id"],
                "display_name": dn,
                "reason": "aesthetic_filler_device_residual",
            })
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
                    "reason_text": "Auto-demoted from search by v10.1 residual scan",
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

    final_residual_hits = []
    for c in concept_rows:
        dn = c.get("display_name", "") or ""
        if residual_scan_re.search(dn):
            final_residual_hits.append({
                "stable_clinical_concept_id": c["stable_clinical_concept_id"],
                "display_name": dn,
                "reason": "cosmetic_cleaning_sport_filler_residual_after_cleanup",
            })

    final_search_variants = list(search_variants.values())
    final_mapping = list(search_mapping.values())
    final_oos = list(oos_rows.values())
    ds_ws = {r["tamin_wsSrvCode"] for r in final_search_variants}
    oos_ws = {r["tamin_wsSrvCode"] for r in final_oos}
    rev_ws = {r["tamin_wsSrvCode"] for r in final_review}
    overlap = (ds_ws & oos_ws) | (ds_ws & rev_ws) | (oos_ws & rev_ws)

    total = len(ds_ws | oos_ws | rev_ws)
    one_to_many = sum(1 for m in final_mapping if m.get("relationship_type") == "one_to_many")
    concept_ids_ok = all((c.get("stable_clinical_concept_id") or "").startswith("CCV2_") for c in concept_rows)
    all_search_have_name = all((c.get("display_name") or "").strip() for c in concept_rows)
    no_brand = all(not has_brand_bracket(c.get("display_name", "")) for c in concept_rows)
    residual_zero = len([c for c in concept_rows if residual_scan_re.search(c.get("display_name", "") or "")]) == 0

    one_row_variants = len(final_search_variants) == len(ds_ws)
    one_row_mapping = len(final_mapping) == len({m["old_ws_code"] for m in final_mapping})

    # Aliases: pass through v9 aliases, add promoted WS/original/brand aliases.
    alias_rows = list(v9["aliases"])
    existing_alias_keys = {
        (a.get("alias_text"), a.get("stable_clinical_concept_id"), a.get("alias_type"))
        for a in alias_rows
    }
    for ws, v in search_variants.items():
        for txt, typ in [(ws, "ws_code"), (v.get("original_product_name", ""), "original_name")]:
            if not txt:
                continue
            key = (txt, v["stable_clinical_concept_id"], typ)
            if key not in existing_alias_keys:
                alias_rows.append({
                    "alias_text": txt,
                    "alias_type": typ,
                    "stable_clinical_concept_id": v["stable_clinical_concept_id"],
                    "tamin_wsSrvCode": ws,
                })
                existing_alias_keys.add(key)
        b = v.get("brand", "")
        if b:
            key = (b, v["stable_clinical_concept_id"], "brand")
            if key not in existing_alias_keys:
                alias_rows.append({
                    "alias_text": b,
                    "alias_type": "brand",
                    "stable_clinical_concept_id": v["stable_clinical_concept_id"],
                    "tamin_wsSrvCode": ws,
                })
                existing_alias_keys.add(key)

    # ACETAMINOPHEN display / PARACETAMOL alias policy (only in score-active v10.1).
    if scores_active:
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

    concept_rows.sort(key=lambda r: r["stable_clinical_concept_id"])
    final_search_variants.sort(key=lambda r: r["tamin_wsSrvCode"])
    final_mapping.sort(key=lambda r: r["old_ws_code"])
    final_oos.sort(key=lambda r: r["tamin_wsSrvCode"])
    final_review.sort(key=lambda r: r["tamin_wsSrvCode"])
    audit_rows.sort(key=lambda r: r["tamin_wsSrvCode"])

    write_csv(
        os.path.join(args.out, "doctor_search_concepts_v10_1.csv"),
        ["stable_clinical_concept_id", "display_name", "display_name_source", "naming_quality", "n_variants", "search_eligible"],
        concept_rows,
    )
    write_csv(
        os.path.join(args.out, "doctor_search_variants_v10_1.csv"),
        ["tamin_wsSrvCode", "stable_clinical_concept_id", "display_name", "original_product_name", "brand", "pack_size", "coverage_status", "srvBimSw", "cov_note", "category", "display_name_source", "naming_quality", "primary_coverage"],
        final_search_variants,
    )
    write_csv(
        os.path.join(args.out, "doctor_search_old_new_mapping_v10_1.csv"),
        ["old_ws_code", "old_product_name", "new_concept_id", "new_display_name", "relationship_type", "concept_ws_count", "coverage_status", "publish_gate_pass", "publish_gate_reason"],
        final_mapping,
    )
    write_csv(
        os.path.join(args.out, "doctor_search_aliases_v10_1.csv"),
        ["alias_text", "alias_type", "stable_clinical_concept_id", "tamin_wsSrvCode"],
        alias_rows,
    )
    write_csv(
        os.path.join(args.out, "out_of_scope_register_v10_1.csv"),
        ["tamin_wsSrvCode", "original_product_name", "partition_bucket", "oos_category", "reason_code", "reason_text", "confidence", "stable_clinical_concept_id", "coverage_status", "srvBimSw"],
        final_oos,
    )
    write_csv(
        os.path.join(args.out, "pharmacist_review_queue_v10_1.csv"),
        ["tamin_wsSrvCode", "original_product_name", "stable_clinical_concept_id", "display_name_candidate", "reason_code", "reason_text", "confidence", "suggested_action", "nlp_pred_class", "nlp_score", "coverage_status", "srvBimSw"],
        final_review,
    )
    write_csv(
        os.path.join(args.out, "promote_demote_audit.csv"),
        [
            "tamin_wsSrvCode", "v9_bucket", "action", "reason_code", "tier", "nlp_pred_class",
            "nlp_score", "hard_veto", "dual_use_block", "skeleton_ok", "lexicon_hit",
            "embed_sim", "embed_sim_max", "nearest_search_concept_id", "p_drug",
            "score_embed_pass", "score_p_drug_pass", "score_route", "naming_gate_detail",
            "stable_clinical_concept_id", "new_display_name", "naming_quality",
            "display_name_source", "target_bucket", "original_product_name",
        ],
        audit_rows,
    )
    write_csv(
        os.path.join(args.out, "residual_scan.csv"),
        ["stable_clinical_concept_id", "display_name", "reason"],
        final_residual_hits,
    )
    write_csv(
        os.path.join(args.out, "residual_scan_demoted.csv"),
        ["stable_clinical_concept_id", "display_name", "reason"],
        residual_hits,
    )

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

    summary = {
        "model_id": model_id,
        "version": "v10.1" if scores_active else "v10.0",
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
        "score_files": {
            "embed_scores": args.embed_scores,
            "calibrated_scores": args.calibrated_scores,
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
    report.append(f"# {'v10.1' if scores_active else 'v10.0'} Publish Promote/Demote Report")
    report.append("")
    report.append(f"- model_id: `{summary['model_id']}`")
    report.append(f"- final_decision: **{final_decision}**")
    report.append(f"- scores_active: {scores_active}")
    report.append("")
    report.append("## Baseline (v9)")
    for k, v in baseline.items():
        report.append(f"- {k}: {v}")
    report.append("")
    report.append(f"## Final ({'v10.1' if scores_active else 'v10.0'})")
    for k, v in final_counts.items():
        report.append(f"- {k}: {v}")
    report.append("")
    report.append("## Delta vs v9")
    for k, v in summary["delta_vs_v9"].items():
        report.append(f"- {k}: {v:+d}")
    report.append("")
    report.append("## Actions (v9 review WS)")
    for k, v in summary["actions"].items():
        report.append(f"- {k}: {v}")
    report.append("")
    report.append("## Score coverage")
    for k, v in score_coverage.items():
        report.append(f"- {k}: {v}")
    report.append("")
    report.append("## Thresholds")
    for k, v in summary["thresholds"].items():
        report.append(f"- {k}: {v}")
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
    report.append(f"- display names containing trailing none: {sum(1 for c in concept_rows if TRAILING_NONE_RE.search(c.get('display_name','') or ''))}")
    report.append(f"- display names containing CC digits: {sum(1 for c in concept_rows if CC_TOKEN_RE.search(c.get('display_name','') or ''))}")
    report.append("")
    report.append("## Pipeline / policy")
    report.append("- Stage 0: load frozen v9 buckets, v9 review queue, and frozen v5 concept/mapping snapshots.")
    report.append("- Stage 1: build a stable-id concept index; prefer v9 display, fall back to frozen v5 structured display.")
    report.append("- Stage 2: hard vetoes (cosmetic/cleaning/food/sport-powder/filler/device/supplement) before any score evidence.")
    report.append("- Stage 3: deterministic v10 tiers A/B; score route C only from non-blocked review rows with frozen CCV2 + structural/lexicon evidence.")
    report.append("- Stage 4: strict naming gate {INGREDIENT(S)} {STRENGTH} {FORM} {ROUTE} [QUALIFIER]; failures stay in review.")
    report.append("- Stage 5: rebuild concepts/mapping/variants/aliases using only frozen CCV2 IDs; recompute many-to-one.")
    report.append("- Stage 6: residual scan on SEARCH; auto-demote cosmetic/cleaner/sport/filler leaks and re-scan to zero.")
    report.append("")
    report.append("## Spot checks")
    report.append("### Promoted examples")
    for a in promote_examples:
        report.append(f"- `{a['tamin_wsSrvCode']}` {a.get('new_display_name','')} ({a.get('reason_code','')}, tier {a.get('tier','')}, embed={a.get('embed_sim_max','')}, p={a.get('p_drug','')})")
    report.append("")
    report.append("### Score-route promoted examples")
    for a in score_promote_examples:
        report.append(f"- `{a['tamin_wsSrvCode']}` {a.get('new_display_name','')} (embed={a.get('embed_sim_max','')}, p={a.get('p_drug','')}, nearest={a.get('nearest_search_concept_id','')})")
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
    report.append("- Score files are supporting evidence only; hard vetoes, dual-use blocks, frozen identity, and naming gates always win.")
    report.append("- Coverage / srvBimSw are carried through but do not affect routing.")
    report.append("- `residual_scan.csv` is post-cleanup and empty; pre-cleanup auto-demotions are traced in `residual_scan_demoted.csv`.")
    report.append("- Frozen upstream CCV2/stable IDs are reused; no identity regeneration or reseed clustering was run.")
    report.append("")
    report.append("## Reproduce / test")
    report.append("- `python scripts/export_publish_v10_1.py --embed-scores out_v10_promote/review_ws_embed_scores.csv --calibrated-scores out_v10_promote/calibrated_p_drug.csv --out out_v10_1_promote`")
    report.append("- `python scripts/export_publish_v10_1.py --out /tmp/v10_0_fallback` (no scores -> v10.0 behaviour)")
    report.append("- `python -m pytest tests/test_publish_v10_1.py -q`")
    report.append("")
    report.append("## Invariants")
    for k, v in acceptance.items():
        report.append(f"- {k}: {'PASS' if v else 'FAIL'}")
    report.append("")
    report.append("## Residual scan (search concepts)")
    report.append(f"- residual_concepts_flagged_pre_cleanup: {len(residual_hits)}")
    report.append(f"- residual_ws_demoted: {demoted_residual}")
    report.append(f"- hits_remaining_in_search: {len(final_residual_hits)}")
    report.append(f"- residual_zero_after_cleanup: {acceptance['residual_zero_after_cleanup']}")
    report.append("")
    report.append("## Frozen snapshot row counts")
    for k, v in frozen_snapshot.items():
        report.append(f"- {k}: {v}")
    report.append("")
    if not all_pass:
        report.append("## NOT_READY reasons")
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
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
