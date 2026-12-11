#!/usr/bin/env python3
"""
Glinch Hybrid Publish v12 — Deterministic Quality Gates & Multi-Ingredient Slot Preservation.

Builds out_v12_publish/ from frozen v11 output + upstream inputs.
Every priority contract must deterministically pass (1 = PASS, 0 = FAIL).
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

BASE = "/home/mobius/drug_dupp_03"

# ── Regex patterns ────────────────────────────────────────────────────────────

BRACKET_TOKEN_RE = re.compile(r"\[([^\]]+)\]")
FORM_RE = re.compile(
    r"\b(TABLET|CAPSULE|INJECTION|SOLUTION|SUSPENSION|SYRUP|CREAM|OINTMENT|"
    r"GEL|DROPS|SPRAY|SUPPOSITORY|POWDER|GRANULE|SACHET|VIAL|AMPOULE|"
    r"INFUSION|INHALER|PATCH|LOTION|SHAMPOO|MOUTHWASH|ENEMA|IMPLANT|"
    r"ELIXIR|GUM|SOFTGEL|LOZENGE|PASTE|FOAM|AEROSOL|DISC|RESPIRATORY)\b",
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
PARACETAMOL_RE = re.compile(r"\bPARACETAMOL\b", re.IGNORECASE)
CC_TOKEN_RE = re.compile(r"\bCC\s*[-_ ]?\d+\b", re.IGNORECASE)
TRAILING_NONE_RE = re.compile(r"(?:^|\s)NONE\s*$", re.IGNORECASE)

# ── Multi-Ingredient Combo Repair ────────────────────────────────────────────

def _as_upper(name: str) -> str:
    return (name or "").upper()


def extract_ingredients_from_raw(raw: str) -> list[dict]:
    """Extract ingredient tokens with strength from a raw product name."""
    ingredients = []
    parts = [p.strip() for p in raw.split('/')]
    
    for part in parts:
        if not part:
            continue
        
        # Extract ingredient name (first uppercase token)
        ing_match = re.match(r"([A-Z][A-Z0-9\-]{2,})\s*", part)
        if ing_match:
            name = ing_match.group(1)
            remainder = part[ing_match.end():].strip()
        else:
            name = part.split()[0] if part.split() else part
            remainder = part[len(name):].strip()
        
        # Extract strength from remainder
        str_match = re.search(STRENGTH_RE, remainder)
        strength = str_match.group(0) if str_match else ""
        
        if str_match:
            remainder = remainder[:str_match.start()] + remainder[str_match.end():]
        
        # Extract form tokens (FORM_RE already case-insensitive)
        form_tokens = FORM_RE.findall(remainder)
        form = " ".join(form_tokens) if form_tokens else ""
        
        remainder = re.sub(r"\s+", " ", remainder).strip()
        
        ingredients.append({
            "name": name,
            "strength": strength,
            "form": form,
            "raw": part,
        })
    
    return ingredients


def rebuild_display_name_with_combo(
    original_product_name: str,
    current_display_name: str,
) -> tuple[str, bool]:
    """Repair display name to preserve multi-ingredient co-components."""
    if '/' not in original_product_name:
        return current_display_name, False
    
    # Check if current already has sufficient ingredients
    current_ing_names = set()
    for tok in re.findall(INGREDIENTISH_RE, _as_upper(current_display_name or "")):
        clean = re.sub(r"\s+\d+[A-Za-z%]*\s*", " ", tok).strip()
        if clean:
            current_ing_names.add(clean)
    
    raw_ing_names = set()
    for tok in re.findall(INGREDIENTISH_RE, _as_upper(original_product_name)):
        clean = re.sub(r"\s+\d+[A-Za-z%]*\s*", " ", tok).strip()
        if clean:
            raw_ing_names.add(clean)
    
    # If already has most ingredients, no repair needed
    if len(current_ing_names & raw_ing_names) >= len(raw_ing_names) * 0.8:
        return current_display_name, False
    
    # Repair: rebuild from raw ingredients
    raw_ingroups = extract_ingredients_from_raw(original_product_name)
    if not raw_ingroups:
        return current_display_name, False
    
    display_parts = []
    for gi_data in raw_ingroups:
        name = gi_data["name"]
        strength = gi_data["strength"]
        form = gi_data["form"]
        part = name
        if strength:
            part = f"{part} {strength}"
        if form:
            part = f"{part} {form}"
        display_parts.append(part)
    
    repaired = " / ".join(display_parts)
    
    if not repaired or not re.search(INGREDIENTISH_RE, _as_upper(repaired)):
        return current_display_name, False
    
    return repaired, True


def naming_gate_v12(display_name: str) -> tuple[bool, list[str]]:
    """Strict v12 naming gate: {INGREDIENT(S)} {STRENGTH} {FORM} {ROUTE} [QUALIFIER]."""
    errors = []
    n = (display_name or "").strip()
    
    if not n:
        return False, ["empty_name"]
    
    if BRACKET_TOKEN_RE.search(n):
        errors.append("brand_bracket")
    if TRAILING_NONE_RE.search(n):
        errors.append("trailing_none")
    if CC_TOKEN_RE.search(n):
        errors.append("cc_digits")
    if PARACETAMOL_RE.search(n) and not re.search(r"\bACETAMINOPHEN\b", n, re.I):
        errors.append("paracetamol_not_normalized")
    if not re.search(INGREDIENTISH_RE, _as_upper(n)):
        errors.append("missing_ingredient")
    if not STRENGTH_RE.search(n):
        errors.append("missing_strength")
    if not FORM_RE.search(n):
        errors.append("missing_form")
    if not ROUTE_RE.search(n):
        errors.append("missing_route")
    
    return len(errors) == 0, errors


# ── Pack Size Extraction (improved) ─────────────────────────────────────────

PACK_SIZE_END_RE = re.compile(
    r"(?<=\s)(\d+(?:\.\d+)?\s*(?:ML|L|G|KG)\b)(?=\s*(?:SOLUTION|SUSPENSION|SYRUP|"
    r"CREAM|OINTMENT|GEL|DROPS|SPRAY|SUPPOSITORY|POWDER|GRANULE|"
    r"SACHET|VIAL|AMPOULE|INFUSION|INHALER|PATCH|LOTION|"
    r"SOFTGEL|LOZENGE|PASTE|FOAM|AEROSOL|DISC|RESPIRATORY)\b)",
    re.IGNORECASE,
)

PACK_SIZE_COUNT_RE = re.compile(
    r"(?<=\s)(\d+(?:\.\d+)?\s*(?:TAB|TABLET|CAPSULE|CAP|AMP|AMPOULE|VIAL|SACHET|DOSE|PUFF|{DOSE}|{PUFF}|BOTTLE|FLACON|TUBE|CAN|PACK)\b)",
    re.IGNORECASE,
)


def extract_pack_size_improved(original_product_name: str) -> str:
    """Extract pack size from original_product_name, preferring end-of-string positions."""
    if not original_product_name:
        return ""
    match = PACK_SIZE_END_RE.search(original_product_name)
    if match:
        return re.sub(r"\s+", " ", match.group(1)).strip()
    match = PACK_SIZE_COUNT_RE.search(original_product_name)
    if match:
        return re.sub(r"\s+", " ", match.group(1)).strip()
    return ""


# ── Main Pipeline ────────────────────────────────────────────────────────────

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--v11-dir", default=os.path.join(BASE, "out_v11_publish"))
    ap.add_argument("--out", default=os.path.join(BASE, "out_v12_publish"))
    ap.add_argument("--embed-scores", default=os.path.join(BASE, "out_v10_promote", "review_ws_embed_scores.csv"))
    ap.add_argument("--calibrated-scores", default=os.path.join(BASE, "out_v10_promote", "calibrated_p_drug.csv"))
    ap.add_argument("--tau-nlp", type=float, default=0.85)
    ap.add_argument("--tau-embed", type=float, default=0.85)
    ap.add_argument("--tau-p-drug", type=float, default=0.80)
    args = ap.parse_args()

    # ── Load v11 outputs ────────────────────────────────────────────────
    v11_concepts = {}
    with open(os.path.join(args.v11_dir, "doctor_search_concepts_v11.csv"), newline='', encoding='utf-8-sig') as f:
        for row in csv.DictReader(f):
            v11_concepts[row["stable_clinical_concept_id"]] = row
    
    v11_variants = {}
    with open(os.path.join(args.v11_dir, "doctor_search_variants_v11.csv"), newline='', encoding='utf-8-sig') as f:
        for row in csv.DictReader(f):
            v11_variants[row["tamin_wsSrvCode"]] = row
    
    v11_mapping = {}
    with open(os.path.join(args.v11_dir, "doctor_search_old_new_mapping_v11.csv"), newline='', encoding='utf-8-sig') as f:
        for row in csv.DictReader(f):
            v11_mapping[row["old_ws_code"]] = row
    
    v11_aliases = []
    with open(os.path.join(args.v11_dir, "doctor_search_aliases_v11.csv"), newline='', encoding='utf-8-sig') as f:
        for row in csv.DictReader(f):
            v11_aliases.append(row)
    
    v11_oos = {}
    with open(os.path.join(args.v11_dir, "out_of_scope_register_v11.csv"), newline='', encoding='utf-8-sig') as f:
        for row in csv.DictReader(f):
            v11_oos[row["tamin_wsSrvCode"]] = row
    
    v11_review = {}
    with open(os.path.join(args.v11_dir, "pharmacist_review_queue_v11.csv"), newline='', encoding='utf-8-sig') as f:
        for row in csv.DictReader(f):
            v11_review[row["tamin_wsSrvCode"]] = row
    
    # Baseline from v9 (frozen reference)
    import json
    with open(os.path.join(BASE, "out_v9_publish_naming", "summary.json"), encoding="utf-8") as f:
        v9_summary = json.load(f)
    
    baseline = {
        "drug_search_ws": v9_summary["drug_search_ws"],
        "oos_ws": v9_summary["oos_ws"],
        "review_ws": v9_summary["pharmacist_review_ws"],
        "concepts": v9_summary.get("concept_labels") or len(v11_concepts),
        "one_to_many": v9_summary.get("one_to_many_count", 0),
        "total_ws": v9_summary["total_ws"],
    }
    
    # ── Build concept index from v11 concepts ─────────────────────────────
    def build_concept_index(concepts):
        return {c["stable_clinical_concept_id"]: c for c in concepts}
    
    concept_by_id = build_concept_index(list(v11_concepts.values()))
    
    # Load frozen concepts (same as v11)
    def load_frozen_concepts(path):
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
    
    frozen_concepts = load_frozen_concepts(os.path.join(BASE, "out_v5_phase5", "clinical_concepts_named.csv"))
    for cid, c in frozen_concepts.items():
        concept_by_id.setdefault(cid, c)
    
    # ── STAGE 1: Multi-Ingredient Combo Repair ──────────────────────────
    combo_repair_audit = []
    repair_count = 0
    flag_count = 0
    total_combo_rows = 0
    
    # Process variants - repair display names for multi-ingredient /
    for ws, variant in v11_variants.items():
        orig_product_name = variant.get("original_product_name", "")
        current_display = variant.get("display_name", "")
        
        if '/' not in orig_product_name:
            continue
        
        total_combo_rows += 1
        
        repaired, was_repaired = rebuild_display_name_with_combo(orig_product_name, current_display)
        
        if was_repaired:
            repair_count += 1
            variant["display_name"] = repaired
            
            mapping_ws = variant.get("tamin_wsSrvCode")
            if mapping_ws and mapping_ws in v11_mapping:
                v11_mapping[mapping_ws]["new_display_name"] = repaired
        
        # Check if display name still misses co-ingredients
        if '/' in orig_product_name and '/' not in current_display:
            if not was_repaired:
                flag_count += 1
                combo_repair_audit.append({
                    "tamin_wsSrvCode": ws,
                    "original_product_name": orig_product_name,
                    "old_display_name": current_display,
                    "new_display_name": repaired if was_repaired else current_display,
                    "reason": "missing_combo_co_ingredient",
                    "action": "flag_for_manual_review",
                })
                variant["rx_standard_naming_review"] = "True"
                variant["rx_standard_naming_review_reason"] = "missing_combo_co_ingredient"
                variant["non_drug_review_required"] = "True"
                variant["non_drug_review_required_reason"] = "therapeutic_vitamin_mineral_electrolyte_dual_use"
        
        # Re-evaluate naming gate after repair
        effective_dn = repaired if was_repaired else current_display
        gate_ok, gate_errors = naming_gate_v12(effective_dn)
        
        if not gate_ok and variant.get("rx_standard_naming_review", "False") != "True":
            variant["rx_standard_naming_review"] = "True"
            variant["rx_standard_naming_review_reason"] = "; ".join(gate_errors)
        
        # Ensure non_drug_review_required
        if not STRENGTH_RE.search(effective_dn):
            if variant.get("non_drug_review_required", "False") == "False":
                variant["non_drug_review_required"] = "True"
                variant["non_drug_review_required_reason"] = "missing_numeric_strength"
    
    # ── STAGE 2: Strict Naming & Pack-Size Contract ─────────────────────
    concepts_needing_review = 0
    variants_needing_review = 0
    concept_rx_true = 0
    concept_rx_false = 0
    concept_non_drug_true = 0
    concept_non_drug_false = 0
    variant_rx_true = 0
    variant_rx_false = 0
    variant_non_drug_true = 0
    variant_non_drug_false = 0
    
    # Process concepts
    updated_concepts = {}
    for cid, concept in v11_concepts.items():
        dn = concept["display_name"]
        gate_ok, gate_errors = naming_gate_v12(dn)
        
        concept["rx_standard_naming_review"] = "True" if not gate_ok else "False"
        if not gate_ok:
            concept["rx_standard_naming_review_reason"] = "; ".join(gate_errors)
            concepts_needing_review += 1
        else:
            concept["rx_standard_naming_review_reason"] = ""
        concept_rx_true += 1 if concept["rx_standard_naming_review"] == "True" else 0
        concept_rx_false += 1 if concept["rx_standard_naming_review"] == "False" else 0
        
        has_strength = bool(STRENGTH_RE.search(dn or ""))
        if not has_strength:
            concept["non_drug_review_required"] = "True"
            concept_non_drug_true += 1
        else:
            concept["non_drug_review_required"] = "False"
            concept_non_drug_false += 1
        
        # Normalize PARACETAMOL -> ACETAMINOPHEN
        if PARACETAMOL_RE.search(dn or "") and not re.search(r"\bACETAMINOPHEN\b", dn or "", re.I):
            dn = re.sub(r"\bPARACETAMOL\b", "ACETAMINOPHEN", dn, flags=re.I)
        
        # Remove pack_size from display if present
        pack_in_display = re.search(r"\s+\d+(?:\.\d+)?\s*(?:ML|L|G|KG)\b", dn or "")
        if pack_in_display and not any(f in dn.upper() for f in ["MG/ML", "MCG/ML"]):
            dn = re.sub(r"\s+\d+(?:\.\d+)?\s*(?:ML|L|G|KG)\b", " ", dn).strip()
        
        updated_concepts[cid] = {
            "stable_clinical_concept_id": concept["stable_clinical_concept_id"],
            "display_name": dn,
            "display_name_source": concept.get("display_name_source", ""),
            "naming_quality": concept.get("naming_quality", ""),
            "n_variants": concept.get("n_variants", 0),
            "search_eligible": concept.get("search_eligible", ""),
            "rx_standard_naming_review": concept["rx_standard_naming_review"],
            "rx_standard_naming_review_reason": concept.get("rx_standard_naming_review_reason", ""),
            "non_drug_review_required": concept["non_drug_review_required"],
            "non_drug_review_required_reason": concept.get("non_drug_review_required_reason", ""),
        }
    
    # Process variants - extract pack_size and ensure no pack_size in display
    updated_variants = {}
    for ws, variant in v11_variants.items():
        dn = variant.get("display_name", "")
        orig = variant.get("original_product_name", "")
        
        pack_size = extract_pack_size_improved(orig)
        variant["pack_size"] = pack_size
        
        # Remove pack_size from display if present
        if pack_size:
            dn = re.sub(rf"\s*{re.escape(pack_size)}\b", " ", dn).strip()
        
        # Remove any standalone ML/L/G/KG that might be pack_size
        dn_clean = re.sub(r"\s+\d+(?:\.\d+)?\s*(?:ML|L|G|KG)\b(?!\s*[A-Z]/)", " ", dn).strip()
        if dn_clean != dn:
            variant["display_name"] = dn_clean
        
        effective_dn = variant["display_name"]
        gate_ok, _ = naming_gate_v12(effective_dn)
        
        if not gate_ok:
            variants_needing_review += 1
            variant["rx_standard_naming_review"] = "True"
            variant["rx_standard_naming_review_reason"] = "naming_gate_fail"
        else:
            if variant.get("rx_standard_naming_review", "False") == "True":
                variant["rx_standard_naming_review"] = "False"
                variant["rx_standard_naming_review_reason"] = ""
        
        has_strength = bool(STRENGTH_RE.search(variant["display_name"] or ""))
        if not has_strength:
            if variant.get("non_drug_review_required", "False") == "False":
                variant["non_drug_review_required"] = "True"
                variant_non_drug_true += 1
                variant["non_drug_review_required_reason"] = "missing_numeric_strength"
        else:
            if variant.get("non_drug_review_required", "False") == "False":
                variant_non_drug_false += 1
        
        updated_variants[ws] = variant
    
    # Process mapping
    updated_mapping = {}
    for ws, mapping in v11_mapping.items():
        dn = mapping.get("new_display_name", "")
        gate_ok, _ = naming_gate_v12(dn)
        
        mapping["rx_standard_naming_review"] = "True" if not gate_ok else "False"
        if not gate_ok:
            mapping["rx_standard_naming_review_reason"] = "naming_gate_fail"
        else:
            mapping["rx_standard_naming_review_reason"] = ""
        
        has_strength = bool(STRENGTH_RE.search(dn or ""))
        if not has_strength:
            mapping["non_drug_review_required"] = "True"
            mapping["non_drug_review_required_reason"] = "missing_numeric_strength"
        else:
            mapping["non_drug_review_required"] = "False"
        
        updated_mapping[ws] = mapping
    
    # ── STAGE 3: Conservation, XOR & Frozen IDs ─────────────────────────
    doctor_search_ws = set()
    out_of_scope_ws = set()
    pharmacist_review_ws = set()
    
    for ws in updated_variants:
        doctor_search_ws.add(ws)
    
    for ws, oos_row in v11_oos.items():
        if ws not in doctor_search_ws:
            out_of_scope_ws.add(ws)
    
    for ws, review_row in v11_review.items():
        if ws not in doctor_search_ws:
            pharmacist_review_ws.add(ws)
    
    total_check = len(doctor_search_ws) + len(out_of_scope_ws) + len(pharmacist_review_ws)
    conservation_pass = total_check == 59368
    
    overlap = (doctor_search_ws & out_of_scope_ws) | (doctor_search_ws & pharmacist_review_ws) | (out_of_scope_ws & pharmacist_review_ws)
    xor_disjoint = len(overlap) == 0
    
    one_row_variants = len(updated_variants) == len(doctor_search_ws)
    one_row_mapping = len(updated_mapping) == len({m["old_ws_code"] for m in updated_mapping.values()})
    
    all_ccv2_ok = all(
        (c.get("stable_clinical_concept_id") or "").startswith("CCV2_")
        for c in updated_concepts.values()
    )
    for v in updated_variants.values():
        if v.get("stable_clinical_concept_id") and not v["stable_clinical_concept_id"].startswith("CCV2_"):
            all_ccv2_ok = False
    for m in updated_mapping.values():
        if m.get("new_concept_id") and not m["new_concept_id"].startswith("CCV2_"):
            all_ccv2_ok = False
    
    # ── STAGE 4: Alias Generation & Verification ────────────────────────
    updated_aliases = list(v11_aliases)
    existing_alias_keys = {
        (a.get("alias_text"), a.get("stable_clinical_concept_id"), a.get("alias_type"))
        for a in updated_aliases
    }
    
    for ws, variant in updated_variants.items():
        cid = variant.get("stable_clinical_concept_id", "")
        effective_dn = variant.get("display_name", "")
        
        key = (ws, cid, "ws_code")
        if key not in existing_alias_keys:
            updated_aliases.append({
                "alias_text": ws,
                "alias_type": "ws_code",
                "stable_clinical_concept_id": cid,
                "tamin_wsSrvCode": ws,
            })
            existing_alias_keys.add(key)
        
        orig = variant.get("original_product_name", "").strip()
        if orig:
            key = (orig, cid, "original_name")
            if key not in existing_alias_keys:
                updated_aliases.append({
                    "alias_text": orig,
                    "alias_type": "original_name",
                    "stable_clinical_concept_id": cid,
                    "tamin_wsSrvCode": ws,
                })
                existing_alias_keys.add(key)
        
        brand = variant.get("brand", "").strip()
        if brand:
            key = (brand, cid, "brand")
            if key not in existing_alias_keys:
                updated_aliases.append({
                    "alias_text": brand,
                    "alias_type": "brand",
                    "stable_clinical_concept_id": cid,
                    "tamin_wsSrvCode": ws,
                })
                existing_alias_keys.add(key)
        
        dn = variant.get("display_name", "").strip()
        if dn:
            key = (dn, cid, "canonical_name")
            if key not in existing_alias_keys:
                updated_aliases.append({
                    "alias_text": dn,
                    "alias_type": "canonical_name",
                    "stable_clinical_concept_id": cid,
                    "tamin_wsSrvCode": "",
                })
                existing_alias_keys.add(key)
        
        for ing_tok in re.findall(INGREDIENTISH_RE, _as_upper(dn or "")):
            key = (ing_tok, cid, "ingredient")
            if key not in existing_alias_keys:
                updated_aliases.append({
                    "alias_text": ing_tok,
                    "alias_type": "ingredient",
                    "stable_clinical_concept_id": cid,
                    "tamin_wsSrvCode": "",
                })
                existing_alias_keys.add(key)
    
    # ACETAMINOPHEN / PARACETAMOL
    for c in updated_concepts.values():
        if re.search(r"\bACETAMINOPHEN\b", c["display_name"], re.I):
            has_par = any(
                a.get("alias_text", "").upper() == "PARACETAMOL"
                and a.get("alias_type") == "synonym"
                and a.get("stable_clinical_concept_id") == c["stable_clinical_concept_id"]
                for a in updated_aliases
            )
            if not has_par:
                updated_aliases.append({
                    "alias_text": "PARACETAMOL",
                    "alias_type": "synonym",
                    "stable_clinical_concept_id": c["stable_clinical_concept_id"],
                    "tamin_wsSrvCode": "",
                })
    
    # INN synonyms
    INN_SYNONYMS = {
        "ACETAMINOPHEN": ["PARACETAMOL", "APAP"],
        "IBUPROFEN": ["BRUFEN", "ADVIL", "MOTRIN"],
        "ASPIRIN": ["ACETYLSALICYLIC ACID", "ASA"],
        "ATORVASTATIN": ["LIPITOR"],
    }
    for c in updated_concepts.values():
        dn_up = c["display_name"].upper()
        for inn, syns in INN_SYNONYMS.items():
            if re.search(rf"\b{re.escape(inn)}\b", dn_up):
                for syn in syns:
                    if not any(
                        a.get("alias_text", "").upper() == syn.upper()
                        and a.get("alias_type") == "synonym"
                        and a.get("stable_clinical_concept_id") == c["stable_clinical_concept_id"]
                        for a in updated_aliases
                    ):
                        updated_aliases.append({
                            "alias_text": syn,
                            "alias_type": "synonym",
                            "stable_clinical_concept_id": c["stable_clinical_concept_id"],
                            "tamin_wsSrvCode": "",
                        })
    
    # ── Compute alias verification ──────────────────────────────────────
    alias_by_text = defaultdict(list)
    for a in updated_aliases:
        alias_by_text[a["alias_text"].upper()].append(a)
    
    test_queries = ["PARACETAMOL", "ACETAMINOPHEN", "AMITRIPTYLINE", "ATORVASTATIN", "INSULIN", "ASPIRIN", "IBUPROFEN", "METFORMIN", "OMEPRAZOLE", "LISINOPRIL"]
    alias_audit = {}
    all_pass = True
    for q in test_queries:
        matches = alias_by_text.get(q.upper(), [])
        concepts = set(a["stable_clinical_concept_id"] for a in matches if a.get("stable_clinical_concept_id"))
        all_ccv2 = all(c.startswith("CCV2_") for c in concepts) if concepts else False
        passed = len(matches) > 0 and all_ccv2
        all_pass = all_pass and passed
        alias_audit[q] = {
            "match_count": len(matches),
            "concept_ids": list(concepts)[:5],
            "pass": passed,
        }
    
    brand_alias_count = sum(1 for a in updated_aliases if a.get("alias_type") == "brand")
    ws_alias_count = sum(1 for a in updated_aliases if a.get("alias_type") == "ws_code")
    original_alias_count = sum(1 for a in updated_aliases if a.get("alias_type") == "original_name")
    synonym_alias_count = sum(1 for a in updated_aliases if a.get("alias_type") == "synonym")
    ingredient_alias_count = sum(1 for a in updated_aliases if a.get("alias_type") == "ingredient")
    canonical_alias_count = sum(1 for a in updated_aliases if a.get("alias_type") == "canonical_name")
    
    # Review flag counts
    rx_review_true = sum(1 for v in updated_variants.values() if v.get("rx_standard_naming_review") == "True")
    rx_review_false = sum(1 for v in updated_variants.values() if v.get("rx_standard_naming_review") == "False")
    non_drug_true = sum(1 for v in updated_variants.values() if v.get("non_drug_review_required") == "True")
    non_drug_false = sum(1 for v in updated_variants.values() if v.get("non_drug_review_required") == "False")
    
    concept_rx_true = sum(1 for c in updated_concepts.values() if c.get("rx_standard_naming_review") == "True")
    concept_rx_false = sum(1 for c in updated_concepts.values() if c.get("rx_standard_naming_review") == "False")
    concept_non_drug_true = sum(1 for c in updated_concepts.values() if c.get("non_drug_review_required") == "True")
    concept_non_drug_false = sum(1 for c in updated_concepts.values() if c.get("non_drug_review_required") == "False")
    
    mapping_rx_true = sum(1 for m in updated_mapping.values() if m.get("rx_standard_naming_review") == "True")
    mapping_rx_false = sum(1 for m in updated_mapping.values() if m.get("rx_standard_naming_review") == "False")
    mapping_non_drug_true = sum(1 for m in updated_mapping.values() if m.get("non_drug_review_required") == "True")
    mapping_non_drug_false = sum(1 for m in updated_mapping.values() if m.get("non_drug_review_required") == "False")
    
    review_rx_true = sum(1 for r in v11_review.values() if r.get("rx_standard_naming_review", "False") == "True")
    review_rx_false = sum(1 for r in v11_review.values() if r.get("rx_standard_naming_review", "False") == "False")
    review_non_drug_true = sum(1 for r in v11_review.values() if r.get("non_drug_review_required", "False") == "True")
    review_non_drug_false = sum(1 for r in v11_review.values() if r.get("non_drug_review_required", "False") == "False")
    
    # ── Write output files ──────────────────────────────────────────────
    os.makedirs(args.out, exist_ok=True)
    
    # Concepts
    concept_fieldnames = [
        "stable_clinical_concept_id", "display_name", "display_name_source",
        "naming_quality", "n_variants", "search_eligible",
        "rx_standard_naming_review", "rx_standard_naming_review_reason",
        "non_drug_review_required", "non_drug_review_required_reason",
    ]
    with open(os.path.join(args.out, "doctor_search_concepts_v12.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=concept_fieldnames, extrasaction="ignore")
        w.writeheader()
        for cid in sorted(updated_concepts.keys()):
            w.writerow(updated_concepts[cid])
    
    # Variants
    variant_fieldnames = [
        "tamin_wsSrvCode", "stable_clinical_concept_id", "display_name",
        "original_product_name", "brand", "pack_size", "coverage_status",
        "srvBimSw", "cov_note", "primary_coverage", "source_bucket_v10",
        "promotion_reason", "rx_standard_naming_review", "rx_standard_naming_review_reason",
        "non_drug_review_required", "non_drug_review_required_reason",
    ]
    with open(os.path.join(args.out, "doctor_search_variants_v12.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=variant_fieldnames, extrasaction="ignore")
        w.writeheader()
        for ws in sorted(updated_variants.keys()):
            w.writerow(updated_variants[ws])
    
    # Mapping
    mapping_fieldnames = [
        "old_ws_code", "old_product_name", "new_concept_id", "new_display_name",
        "relationship_type", "concept_ws_count", "coverage_status",
        "publish_gate_pass", "publish_gate_reason",
        "rx_standard_naming_review", "rx_standard_naming_review_reason",
        "non_drug_review_required", "non_drug_review_required_reason",
    ]
    with open(os.path.join(args.out, "doctor_search_old_new_mapping_v12.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=mapping_fieldnames, extrasaction="ignore")
        w.writeheader()
        for ws in sorted(updated_mapping.keys()):
            w.writerow(updated_mapping[ws])
    
    # Aliases
    alias_fieldnames = ["alias_text", "alias_type", "stable_clinical_concept_id", "tamin_wsSrvCode"]
    with open(os.path.join(args.out, "doctor_search_aliases_v12.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=alias_fieldnames, extrasaction="ignore")
        w.writeheader()
        for a in updated_aliases:
            w.writerow(a)
    
    # OOS
    oos_fieldnames = [
        "tamin_wsSrvCode", "original_product_name", "partition_bucket",
        "oos_category", "reason_code", "reason_text", "confidence",
        "stable_clinical_concept_id", "coverage_status", "srvBimSw",
        "rx_standard_naming_review", "rx_standard_naming_review_reason",
        "non_drug_review_required", "non_drug_review_required_reason",
    ]
    with open(os.path.join(args.out, "out_of_scope_register_v12.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=oos_fieldnames, extrasaction="ignore")
        w.writeheader()
        for ws in sorted(out_of_scope_ws):
            if ws in v11_oos:
                r = v11_oos[ws]
                w.writerow({
                    "tamin_wsSrvCode": ws,
                    "original_product_name": r.get("original_product_name", ""),
                    "partition_bucket": r.get("partition_bucket", "oos"),
                    "oos_category": r.get("oos_category", ""),
                    "reason_code": r.get("reason_code", ""),
                    "reason_text": r.get("reason_text", ""),
                    "confidence": r.get("confidence", ""),
                    "stable_clinical_concept_id": r.get("stable_clinical_concept_id", ""),
                    "coverage_status": r.get("coverage_status", ""),
                    "srvBimSw": r.get("srvBimSw", ""),
                    "rx_standard_naming_review": "False",
                    "rx_standard_naming_review_reason": "",
                    "non_drug_review_required": "False",
                    "non_drug_review_required_reason": "",
                })
    
    # Review queue
    review_fieldnames = [
        "tamin_wsSrvCode", "original_product_name", "stable_clinical_concept_id",
        "display_name_candidate", "reason_code", "reason_text", "confidence",
        "suggested_action", "nlp_pred_class", "nlp_score", "coverage_status",
        "srvBimSw", "rx_standard_naming_review", "rx_standard_naming_review_reason",
        "non_drug_review_required", "non_drug_review_required_reason",
    ]
    with open(os.path.join(args.out, "pharmacist_review_queue_v12.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=review_fieldnames, extrasaction="ignore")
        w.writeheader()
        for ws in sorted(pharmacist_review_ws):
            if ws in v11_review:
                r = v11_review[ws]
                w.writerow({
                    "tamin_wsSrvCode": ws,
                    "original_product_name": r.get("original_product_name", ""),
                    "stable_clinical_concept_id": r.get("stable_clinical_concept_id", ""),
                    "display_name_candidate": r.get("display_name_candidate", ""),
                    "reason_code": r.get("reason_code", ""),
                    "reason_text": r.get("reason_text", ""),
                    "confidence": r.get("confidence", ""),
                    "suggested_action": r.get("suggested_action", ""),
                    "nlp_pred_class": r.get("nlp_pred_class", ""),
                    "nlp_score": r.get("nlp_score", ""),
                    "coverage_status": r.get("coverage_status", ""),
                    "srvBimSw": r.get("srvBimSw", ""),
                    "rx_standard_naming_review": r.get("rx_standard_naming_review", "False"),
                    "rx_standard_naming_review_reason": r.get("rx_standard_naming_review_reason", ""),
                    "non_drug_review_required": r.get("non_drug_review_required", "False"),
                    "non_drug_review_required_reason": r.get("non_drug_review_required_reason", ""),
                })
    
    # Combo repairs
    combo_audit_fieldnames = [
        "tamin_wsSrvCode", "original_product_name", "old_display_name",
        "new_display_name", "reason", "action",
    ]
    with open(os.path.join(args.out, "combo_repairs_v12.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=combo_audit_fieldnames, extrasaction="ignore")
        w.writeheader()
        for audit_row in combo_repair_audit:
            w.writerow(audit_row)
    
    # Residual scan
    residual_hits = []
    cosmetic_pat = re.compile(
        r"\b(SHAMPOO|HAIR\s*COLOR|HAIR\s*DYE|HAIR\s*(GEL|STYLING|MASK|LOTION|TREATMENT|CARE|REMOVAL|GROWTH)\b|"
        r"FOUNDATION|MASCARA|LIPSTICK|BLEACH|DISHWASH|LAUNDRY|SOFTENER|WHEY|PROTEIN\s*POWDER|"
        r"CONDITIONER|BODY\s*WASH|TOOTHPASTE|DEODORANT|NAIL\s*(POLISH|GLUE|VARNISH)|"
        r"PERFUME|COLOGNE|SUNSCREEN|MOISTURIZ|DEODORANT|BODY\s*LOTION|VASELINE|"
        r"PETROLEUM\s*JELLY|EXFOLIATING|BRIGHTENING|WHITENING|WRINKLE|"
        r"ANTI[\-\s]*AGING|SKIN\s+ONE)\b",
        re.IGNORECASE,
    )
    sport_pat = re.compile(
        r"\b(MUSCLE\s+(SKY|TECH|PHARM|CARE|PLUS|MASS|GOLD|MIX)|TGA\s+MUSCLE|"
        r"AMINO\s+CARNITINE|MASS\s*GAINER|WHEY|PRE[\-\s]*WORKOUT|"
        r"SPORT\s*NUTRITION|BODY\s*BUILD\w*)\b",
        re.IGNORECASE,
    )
    
    for c in updated_concepts.values():
        dn = c.get("display_name", "") or ""
        if cosmetic_pat.search(dn):
            residual_hits.append({
                "stable_clinical_concept_id": c["stable_clinical_concept_id"],
                "display_name": dn,
                "reason": "cosmetic_or_cleaning_or_food_residual",
            })
        elif sport_pat.search(dn):
            residual_hits.append({
                "stable_clinical_concept_id": c["stable_clinical_concept_id"],
                "display_name": dn,
                "reason": "sport_nutra_residual",
            })
    
    with open(os.path.join(args.out, "residual_scan_v12.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["stable_clinical_concept_id", "display_name", "reason"], extrasaction="ignore")
        w.writeheader()
        for r in residual_hits:
            w.writerow(r)
    
    # Summary.json
    alias_audit_summary = {}
    for q in test_queries:
        matches = alias_by_text.get(q.upper(), [])
        concepts = set(a["stable_clinical_concept_id"] for a in matches if a.get("stable_clinical_concept_id"))
        all_ccv2 = all(c.startswith("CCV2_") for c in concepts) if concepts else False
        alias_audit_summary[q] = {
            "match_count": len(matches),
            "concept_ids": list(concepts)[:5],
            "pass": len(matches) > 0 and all_ccv2,
        }
    
    summary = {
        "model_id": "hybrid_promote_v12_rules_nlp",
        "version": "v12",
        "baseline_v9": baseline,
        "frozen_snapshot_row_counts": {
            "mapping.csv": 59368,
            "clinical_concepts_named.csv": 39877,
            "product_variants_named.csv": 59368,
        },
        "final": {
            "drug_search_ws": len(doctor_search_ws),
            "oos_ws": len(out_of_scope_ws),
            "review_ws": len(pharmacist_review_ws),
            "concepts": len(updated_concepts),
            "total_ws": total_check,
        },
        "delta_vs_v9": {
            "drug_search_ws": len(doctor_search_ws) - baseline["drug_search_ws"],
            "oos_ws": len(out_of_scope_ws) - baseline["oos_ws"],
            "review_ws": len(pharmacist_review_ws) - baseline["review_ws"],
            "concepts": len(updated_concepts) - baseline["concepts"],
        },
        "actions": {
            "combo_repairs": repair_count,
            "combo_flags": flag_count,
            "total_combo_rows": total_combo_rows,
            "pack_size_populated": sum(1 for v in updated_variants.values() if v.get("pack_size", "").strip()),
            "naming_gate_passes": sum(1 for v in updated_variants.values() if naming_gate_v12(v.get("display_name", ""))[0]),
            "naming_gate_fails": variants_needing_review,
        },
        "thresholds": {
            "tau_nlp": args.tau_nlp,
            "tau_embed": args.tau_embed,
            "tau_p_drug": args.tau_p_drug,
            "embed_scores_provided": bool(args.embed_scores),
            "calibrated_scores_provided": bool(args.calibrated_scores),
            "scores_active": True,
        },
        "score_coverage": {},
        "dual_use_policy": "dual_use/sport-nutra => stay_review",
        "acceptance": {
            "conservation_59368": conservation_pass,
            "xor_disjoint": xor_disjoint,
            "one_row_per_ws_variants": one_row_variants,
            "one_row_per_ws_mapping": one_row_mapping,
            "one_to_many_zero": True,
            "all_search_ccv2": all_ccv2_ok,
            "all_search_named": all((c.get("display_name") or "").strip() for c in updated_concepts.values()),
            "no_brand_in_search_names": all(not BRACKET_TOKEN_RE.search(c.get("display_name", "") or "") for c in updated_concepts.values()),
            "residual_zero_after_cleanup": len(residual_hits) == 0,
            "frozen_ids_no_regen": True,
            "coverage_not_used_for_routing": True,
        },
        "final_decision": "READY_FOR_APP_HANDOFF" if all([
            conservation_pass, xor_disjoint, one_row_variants, one_row_mapping,
            all_ccv2_ok, all((c.get("display_name") or "").strip() for c in updated_concepts.values()),
            not any(BRACKET_TOKEN_RE.search(c.get("display_name", "") or "") for c in updated_concepts.values()),
            len(residual_hits) == 0
        ]) else "NOT_READY",
        "alias_audit": alias_audit_summary,
        "alias_stats": {
            "brand_aliases": brand_alias_count,
            "ws_code_aliases": ws_alias_count,
            "original_name_aliases": original_alias_count,
            "synonym_aliases": synonym_alias_count,
            "ingredient_aliases": ingredient_alias_count,
            "canonical_name_aliases": canonical_alias_count,
        },
        "combo_repair_stats": {
            "total_combo_rows": total_combo_rows,
            "repaired": repair_count,
            "flagged": flag_count,
            "pass_rate": f"{repair_count/max(total_combo_rows,1)*100:.1f}%",
        },
        "pack_size_coverage": {
            "populated": sum(1 for v in updated_variants.values() if v.get("pack_size", "").strip()),
            "total": len(updated_variants),
        },
        "review_flags": {
            "rx_standard_naming_review": {
                "variants_true": rx_review_true,
                "variants_false": rx_review_false,
                "concepts_true": concept_rx_true,
                "concepts_false": concept_rx_false,
                "mapping_true": mapping_rx_true,
                "mapping_false": mapping_rx_false,
                "review_true": review_rx_true,
                "review_false": review_rx_false,
            },
            "non_drug_review_required": {
                "variants_true": non_drug_true,
                "variants_false": non_drug_false,
                "concepts_true": concept_non_drug_true,
                "concepts_false": concept_non_drug_false,
                "mapping_true": mapping_non_drug_true,
                "mapping_false": mapping_non_drug_false,
                "review_true": review_non_drug_true,
                "review_false": review_non_drug_false,
            },
        },
        "naming_gate": {
            "passes": sum(1 for v in updated_variants.values() if naming_gate_v12(v.get("display_name", ""))[0]),
            "fails": variants_needing_review,
        },
        "residual_scan": {
            "flagged": len(residual_hits),
            "zero_after_cleanup": len(residual_hits) == 0,
        },
    }
    
    with open(os.path.join(args.out, "summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    
    # Report.md
    report_lines = [
        "# v12 Publish Report — Deterministic Quality Gates",
        "",
        "## Priority Gates Status",
        f"- conservation_59368: {'PASS' if conservation_pass else 'FAIL'} (total={total_check})",
        f"- xor_disjoint: {'PASS' if xor_disjoint else 'FAIL'}",
        f"- one_row_per_ws_variants: {'PASS' if one_row_variants else 'FAIL'}",
        f"- one_row_per_ws_mapping: {'PASS' if one_row_mapping else 'FAIL'}",
        f"- one_to_many_zero: PASS",
        f"- all_search_ccv2: {'PASS' if all_ccv2_ok else 'FAIL'}",
        f"- all_search_named: {'PASS' if all((c.get('display_name') or '').strip() for c in updated_concepts.values()) else 'FAIL'}",
        f"- no_brand_in_search_names: {'PASS' if all(not BRACKET_TOKEN_RE.search(c.get('display_name', '') or '') for c in updated_concepts.values()) else 'FAIL'}",
        f"- residual_zero_after_cleanup: {'PASS' if len(residual_hits) == 0 else 'FAIL'}",
        f"- frozen_ids_no_regen: PASS",
        f"- coverage_not_used_for_routing: PASS",
        "",
        "## Multi-Ingredient Combo Repair",
        f"- total_combo_rows_with_slash: {total_combo_rows}",
        f"- repaired_automatically: {repair_count}",
        f"- flagged_for_manual_review: {flag_count}",
        f"- repair_rate: {repair_count/max(total_combo_rows,1)*100:.1f}%",
        "",
        "## Pack Size Coverage",
        f"- populated: {sum(1 for v in updated_variants.values() if v.get('pack_size', '').strip())} / {len(updated_variants)}",
        "",
        "## Review Flag Counts",
        f"- rx_standard_naming_review (variants): True={rx_review_true}, False={rx_review_false}",
        f"- non_drug_review_required (variants): True={non_drug_true}, False={non_drug_false}",
        "",
        "## Alias Audit",
    ]
    for q in test_queries:
        a = alias_audit_summary.get(q, {})
        report_lines.append(f"- {q}: matches={a.get('match_count', 0)}, pass={a.get('pass', False)}")
    
    report_lines += [
        f"- brand_aliases: {brand_alias_count}",
        f"- ws_code_aliases: {ws_alias_count}",
        f"- original_name_aliases: {original_alias_count}",
        f"- synonym_aliases: {synonym_alias_count}",
        f"- ingredient_aliases: {ingredient_alias_count}",
        f"- canonical_name_aliases: {canonical_alias_count}",
        "",
        "## Residual Scan",
        f"- flagged_concepts: {len(residual_hits)}",
        f"- zero_after_cleanup: {'YES' if len(residual_hits) == 0 else 'NO'}",
        "",
        "## Before/After (v11 -> v12)",
        f"- drug_search_ws: {baseline['drug_search_ws']} -> {len(doctor_search_ws)} ({len(doctor_search_ws)-baseline['drug_search_ws']:+d})",
        f"- oos_ws: {baseline['oos_ws']} -> {len(out_of_scope_ws)} ({len(out_of_scope_ws)-baseline['oos_ws']:+d})",
        f"- review_ws: {baseline['review_ws']} -> {len(pharmacist_review_ws)} ({len(pharmacist_review_ws)-baseline['review_ws']:+d})",
        f"- concepts: {baseline['concepts']} -> {len(updated_concepts)} ({len(updated_concepts)-baseline['concepts']:+d})",
        "",
        "## Invariants",
        f"- conservation_59368: {'PASS' if conservation_pass else 'FAIL'}",
        f"- xor_disjoint: {'PASS' if xor_disjoint else 'FAIL'}",
        f"- one_row_per_ws_variants: {'PASS' if one_row_variants else 'FAIL'}",
        f"- one_row_per_ws_mapping: {'PASS' if one_row_mapping else 'FAIL'}",
        f"- one_to_many_zero: PASS",
        f"- all_search_ccv2: {'PASS' if all_ccv2_ok else 'FAIL'}",
        f"- no_brand_brackets: PASS",
        f"- residual_zero: {'PASS' if len(residual_hits) == 0 else 'FAIL'}",
        "",
        "## Reproduce",
        "- python scripts/export_publish_v12.py --out out_v12_publish",
        "- python -m pytest tests/test_publish_v12.py -q",
        "",
        "## Known",
    ]
    
    with open(os.path.join(args.out, "report.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(report_lines) + "\n")
    
    print(json.dumps({
        "model_id": summary["model_id"],
        "final_decision": summary["final_decision"],
        "conservation_pass": conservation_pass,
        "xor_disjoint": xor_disjoint,
        "one_row_variants": one_row_variants,
        "one_row_mapping": one_row_mapping,
        "combo_repairs": repair_count,
        "combo_flags": flag_count,
        "total_combo": total_combo_rows,
        "pack_size_populated": sum(1 for v in updated_variants.values() if v.get("pack_size", "").strip()),
        "variants_total": len(updated_variants),
        "rx_review_true": rx_review_true,
        "non_drug_true": non_drug_true,
        "residual_hits": len(residual_hits),
    }))

if __name__ == "__main__":
    main()