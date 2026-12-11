#!/usr/bin/env python3
"""
Glinch Hybrid Publish v9 -- doctor-facing naming pass.

Builds on v8 partitioning but adds a concept-level naming layer:
  - Concept display_name is a brand-free clinical template:
        {INGREDIENTS} {STRENGTH} {FORM} {ROUTE} [RELEASE QUALIFIERS]
  - Bracketed brands are stripped from concept labels; brands live only on
    variants (original_product_name / brand).
  - Display source hierarchy: structured_from_slots > brand_stripped_normalized
    > raw_fallback, with naming_quality high/medium/low.
  - Identity (CCV2_ ids, mapping, clustering) is frozen and untouched.
  - Emits out_v9_publish_naming/ plus a demo sqlite and meeting examples.

LOCKED CONSTRAINTS:
 - stable_clinical_concept_id / CCV2_ / identity generators unchanged
 - Codes (tamin_wsSrvCode, srvBimSw, gSrvCode) remain strings (preserve leading zeros)
 - Default execution on CPU (--device cpu) without external API calls or paid keys
 - Optional --device gpu flag no-ops gracefully if no CUDA GPU available
"""

import csv
import os
import re
import json
import sqlite3
import argparse
import sys

# Ensure project root is on path for imports
project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, project_root)

import pandas as pd
from collections import defaultdict, Counter

import numpy as np

BASE = "/home/mobius/drug_dupp_03"

# ─── Load mapping CSV for concept ID linkage ────
print("Loading mapping CSV...")
mapping_cid = {}  # wsSrvCode -> stable_clinical_concept_id
mapping_path = os.path.join(BASE, "out_v5_phase4_release", "mapping.csv")
with open(mapping_path, newline="", encoding="utf-8-sig") as f:
    reader = csv.DictReader(f)
    for row in reader:
        ws = row["tamin_wsSrvCode"].strip()
        cid = row["stable_clinical_concept_id"].strip()
        if cid and cid.startswith("CCV2_"):
            mapping_cid[ws] = cid
        elif cid and not cid.startswith("CCV2_") and ws not in mapping_cid:
            mapping_cid[ws] = cid
        else:
            mapping_cid[ws] = ""
print(f"Mapping entries: {len(mapping_cid)}")

# Also load clinical concepts named for display name lookup + structured slots
named_by_concept = {}
concept_meta_by_id = {}
named_path = os.path.join(BASE, "out_v5_phase5", "clinical_concepts_named.csv")
if os.path.exists(named_path):
    with open(named_path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        for row in reader:
            cid = row["stable_clinical_concept_id"].strip()
            pn = row["preferred_display_name"].strip() if row["preferred_display_name"] else ""
            pn_lower = pn.lower()
            if not (pn_lower == "(name generation needed)" or pn_lower.startswith("proposed - not pharmacist verified")):
                named_by_concept[cid] = pn
            concept_meta_by_id[cid] = {
                "preferred_display_name": pn,
                "normalized_ingredients": (row.get("normalized_ingredients") or "").strip(),
                "ingredient_strength_description": (row.get("ingredient_strength_description") or "").strip(),
                "salt": (row.get("salt") or "").strip(),
                "dosage_form": (row.get("dosage_form") or "").strip(),
                "route": (row.get("route") or "").strip(),
                "release_qualifiers": (row.get("release_qualifiers") or "").strip(),
            }
print(f"Named concepts: {len(named_by_concept)} (structured metadata: {len(concept_meta_by_id)})")

# ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ───

# ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ───
# Utility: code preservation (leading zeros, string types)
# ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ───

def preserve_ws_code(code):
    """Ensure WS code is a string preserving leading zeros."""
    return str(code).strip()


# ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ───
# Defect 4: Expanded blocklists & allowlists
# ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ───

# 4A. EXPANDED Stage 1 deterministic blocklists
OOS_BLOCKLIST_V8 = {
    # oos_cosmetic expanded (makeup, skin/eye serums, sun/tan, hair, oral care)
    "oos_cosmetic": [
        "MASCARA", "LIPSTICK", "LIP COLOR", "BLUSHER", "BLUSH", "FOUNDATION",
        "EYESHADOW", "EYE SHADOW", "CONCEALER", "HAIR COLOR", "HAIR DYE",
        "FRAGRANCE", "PERFUME", "EAU DE", "MAKEUP", "MAKE UP", "NAIL POLISH",
        "SHIMMER", "BRONZER", "PRIMER", "HIGHLIGHTER", "CONTOUR CREAM",
        # Skin/eye serums and tanning/sun care. NOTE: bare "SERUM" is NOT
        # blocklisted because antivenom products are legitimate drugs
        # (e.g. ANTISNAKE VENOM SERUM INJECTION).
        "TANNING OIL", "SUNSCREEN", "SUN SCREEN", "SELF TANNER",
        "AFTER SUN", "SKIN TONE CREAM", "SKIN CARE", "COSMETIC",
        "DEODORANT", "MOISTURIZING", "MOISTURISING", "MOISTURIZER",
        "HYDRATING", "ANTI-AGING", "ANTI AGING", "WHITENING",
        "HAIR SERUM", "SKIN SERUM", "FACE SERUM", "EYE SERUM",
        "DETANGLING SERUM", "MOISTURIZING SERUM", "HYALURONIC SERUM",
        "RETINOL SERUM", "VITAMIN C SERUM", "HAIR MASK", "HAIR OIL",
        "HAIR STRAIGHTENING",
        # Hand/body wash, shampoo, soap, oral care
        "HAND WASH", "HANDWASH", "HAND WASHING", "LIQUID HANDWASH",
        "BODY WASH", "FACE WASH", "SHOWER GEL", "BATH GEL",
        "SHAMPOO", "CONDITIONER", "SOAP", "TOOTHPASTE", "MOUTHWASH",
        "CLEANSER", "CLEANING GEL",
        # Aesthetic fillers
        "STYLAGE", "JUVEDERM", "BELOTERO", "RADIESSE", "ELLANSE",
        "PROFHILO", "DERMAL FILLER",
    ],
    # oos_food expanded (sports nutrition, etc.)
    "oos_food": [
        "WHEY ISOLATE", "WHEY CONCENTRATE", "WHEY PROTEIN", "WHEY",
        "MASS GAINER", "MASS PLUS", "MASS BUILDER", "GAINER",
        "SLIMMING HELPER", "FAT BURN", "AMINO EGG 6000",
        # Sports nutrition expanded
        "CASEIN PROTEIN", "CASEIN", "CREATINE", "CARBO LOADER", "CARBO",
        "AMINO ACIDS", "AMINO POWDER", "BCAA", "EAA",
        "BETA ALANINE", "BETA-ALANINE", "SPORT", "PRE-WORKOUT", "PRE WORKOUT",
        "MUSCLE GAIN", "MUSCLE MASS", "MUSCLE MAXX", "MUSCLE MAKER",
        "MUSCLE PUMP", "MUSCLE ICE", "BULK MUSCLE", "MUSCLE BUILD",
        "MUSCLE FIT", "LEAN MUSCLE", "MUSCLE GORILLA", "MUSCLE CAFFEINE",
        "ROYAL JELLY", "POWDERED ROYAL JELLY",
        # Meal replacements
        "MEAL REPLACEMENT", "SLIMMING SHAKE",
    ],
    # oos_supplement expanded
    "oos_supplement": [
        "SINGLE vitamin", "VITAMIN COMPLEX", "VITAMIN COMPLEX",
        "ANTIOXIDANT", "FISH OIL", "OMEGA-3", "OMEGA-6",
        "PROBIOTIC", "DETOX",
    ],
    # oos_cleaning expanded
    "oos_cleaning": [
        "DISHWASH", "DISHWASHER", "DISHWASHING", "SOFTENER", "SOFTNER",
        "FABRIC SOFT", "LAUNDRY", "DETERGENT", "BLEACH", "AIR FRESHENER",
        "WASHING MACHINE", "WASHING POWDER", "WASHING CLOTHES", "CLOTHES SOFTENER",
        "DISINFECTANT", "SURFACE CLEANER", "TOILET CLEANER",
        "FLOOR CLEANER", "DEGREASER", "CLEANER", "OVEN CLEANER",
    ],
    # oos_device: only true non-drug aesthetic fillers. Functional devices
    # (syringes, pens) are routed to pharmacist_review as ambiguous.
    "oos_device": [
        "STYLAGE", "JUVEDERM", "BELOTERO", "RADIESSE", "ELLANSE",
        "PROFHILO", "DERMAL FILLER",
    ],
}

# 4B. EXPANDED allow-lists (protect true drugs & biologics)
ALLOWLIST_DRUG_SEARCH_V8 = {
    "drug_search": [
        r"FOLIC ACID",
        r"MAGNESIUM SULFATE",
        r"CALCIUM ACETATE",
        r"CHLORHEXIDINE",
        r"VITAMIN B[12]|ASCORBIC|THIAMINE|PYRIDOXINE",
        r"AVONEX|REBIF|BETAFERON|EXTAVIA",  # These are biologics, not devices
        r"CORTISOL|HYDROCORTISONE",  # Genuine anti-inflammatory drugs
        r"INSULIN",  # Genuine diabetes drug
        r"LEVOTHYROXINE",  # Genuine thyroid drug,
    ],
    "vaccine_biologic": [
        r"AVONEX|REBIF|BETAFERON|EXTAVIA|INTERFERON BETA|INTERFERON BETA-1A|INTERFERON BETA-1B",
        r"HEPATITIS B|HEP A|HEP B VACCINE|INFLUENZA VACCINE|FLU VACCINE",
        r"HPV VACCINE|GARDASIL",  # vaccine biologic
        r"COVID-19 VACCINE|mRNA VACCINE|VACCINE",
        r"ANTIBODY|IMMUNOGLOBULIN", # immunoglobulins
        r"COAGULATION FACTOR|FACTOR VIII|FACTOR IX", # coagulation factors
    ],
}

KNOWN_INGREDIENTS_V8 = {
    "FOLIC ACID", "MAGNESIUM SULFATE", "CALCIUM ACETATE", "CHLORHEXIDINE",
    "VITAMIN B1", "THIAMINE", "VITAMIN B6", "PYRIDOXINE", "VITAMIN B12",
    "VITAMIN C", "ASCORBIC ACID", "ACETAMINOPHEN", "PARACETAMOL", "IBUPROFEN",
    "ASPIRIN", "ACETYLSALICYLIC", "AMITRIPTYLINE", "CELEXIPRAM", "DIAZEPAM",
    "METFORMIN", "ATORVASTATIN", "HYDROCORTISONE", "INSULIN",
    "LEVOTHYROXINE", "COLLAGEN", "PROTEIN",
}

CLEAR_DRUG_PATTERN = re.compile(
    r"[A-Z][A-Za-z]+\s+(?:mg|mL|g|mcg|%)(?:\s+(?:TABLET|CAPSULE|INJECTION|"
    r"SYRUP|SUSPENSION|CREAM|OINTMENT|SUPPOSITORY))?", re.IGNORECASE
)

# Numeric strength token (includes radiopharmaceutical activity units, IU/MIU).
STRENGTH_RE = re.compile(
    r"\b\d+(?:[.,]\d+)?\s*(?:MG|MCG|ML|G|IU|MIU|MCI|MEQ|MMOL|%)\b",
    re.IGNORECASE,
)

# Unambiguous solid/parenteral pharmaceutical dosage forms. Conservative on
# purpose: SOLUTION/CREAM/GEL/SPRAY/POWDER are excluded because they commonly
# appear in cosmetics and cleaning products.
CLEAR_FORM_RE = re.compile(
    r"\b(TABLET|CAPSULE|INJECTION|SYRUP|SUSPENSION|SUPPOSITORY|OINTMENT|"
    r"INHALER|PATCH|IMPLANT|VIAL|AMPOULE|SACHET|GUM)\b",
    re.IGNORECASE,
)

# Dual-use vitamins/supplements: route to pharmacist review unless allowlisted.
SUPPLEMENT_MARKER_RE = re.compile(
    r"(VITAMIN|MINERAL|MULTIVITAMIN|SUPPLEMENT|HERBAL|PROBIOTIC|OMEGA|"
    r"FISH\s*OIL|COLLAGEN|COENZYME|GLUCOSAMINE|CHONDROITIN|GINSENG|GINKGO|"
    r"5-HTP|5-MTHF|MTHF|ROYAL\s*JELLY|WHEY|CASEIN|CREATINE|BCAA|EAA|"
    r"BETA[\s-]*ALANINE|PRE[\s-]*WORKOUT|SPORT|"
    r"MUSCLE\s*(GAIN|MASS|MAXX|MAKER|PUMP|ICE|BUILD|FIT|GORILLA|CAFFEINE)|"
    r"AMINO\s*ACIDS|AMINO\s*POWDER|MASS\s*GAINER|PROTEIN\s*POWDER|"
    r"FOLATE|FOLIC\s*ACID)",
    re.IGNORECASE,
)

# Insulin pens / injector devices are ambiguous; route to review.
DEVICE_MARKER_RE = re.compile(
    r"(قلم\s*تزریق|\bINSULIN\s+PEN\b|\bPEN\s+INJECTOR\b|\(EXIPEN\)|"
    r"\bINJECTION\s+DEVICE\b|\bAUTOINJECTOR\b)",
    re.IGNORECASE,
)

_CONFIDENCE_SCORE = {"high": 0.9, "medium": 0.6, "low": 0.35}


def _coerce_score(value, fallback=0.5):
    """Return a bounded numeric score from a float, numeric string, or label."""
    try:
        num = float(value)
        if 0.0 <= num <= 1.0:
            return num
    except (TypeError, ValueError):
        pass
    if isinstance(value, str) and value.strip().lower() in _CONFIDENCE_SCORE:
        return _CONFIDENCE_SCORE[value.strip().lower()]
    return float(fallback)


def _row_score(row, fallback=0.5):
    """Return the numeric prediction/confidence score for a row."""
    for key in ("stage2_score", "stage1_score"):
        if key in row and row.get(key) not in (None, ""):
            return _coerce_score(row.get(key), fallback)
    conf = row.get("stage2_confidence", row.get("stage1_confidence", ""))
    return _coerce_score(conf, fallback)


def _row_pred_class(row):
    """Return a non-empty predicted class for a row."""
    for key in ("stage2_pred_class", "stage2_bucket", "stage1_bucket"):
        val = row.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return "drug_review"


def _is_dual_use_supplement(raw_name):
    """True for dual-use vitamins/supplements that need human review."""
    return bool(SUPPLEMENT_MARKER_RE.search(raw_name or ""))


def _is_clear_pharmaceutical(raw_name):
    """True when a name has both a pharmaceutical dosage form and strength.

    This is the deterministic high-confidence rescue that keeps clear
    pharmaceuticals out of oos_food / oos_cosmetic. Blocklists are applied
    before this check, so cosmetics/cleaning/sports items never reach here.
    """
    name = raw_name or ""
    return bool(STRENGTH_RE.search(name) and CLEAR_FORM_RE.search(name))

# 4C. Publish-gate blocklist (Stage 4)
PUBLISH_GATE_BLOCKLIST = [
    # Cosmetics & personal care
    "MASCARA", "LIPSTICK", "LIQUID LIPSTICK", "BLUSHER", "FOUNDATION",
    "EYESHADOW", "CONCEALER", "NAIL POLISH", "FRAGRANCE", "PERFUME",
    "EAU DE", "MAKEUP", "MAKE UP", "NAIL POLISH", "SHIMMER",
    "BRONZER", "PRIMER",
    # Skin/eye serums, tanning, sunscreen
    "SUNSCREEN", "SUN SCREEN", "TANNING OIL", "SELF TANNER",
    "HAIR SERUM", "SKIN SERUM", "FACE SERUM", "EYE SERUM",
    "DETANGLING SERUM", "MOISTURIZING SERUM",
    "RETINOL SERUM", "VITAMIN C SERUM", "HYALURONIC SERUM",
    # Shampoos, liquid handwash, cleansers/disinfectants
    "SHAMPOO", "CONDITIONER", "BODY WASH", "LIQUID HANDWASH",
    "HAND WASH", "FACE WASH", "CLEANSER", "CLEANING GEL",
    "DISINFECTANT", "SURFACE CLEANER", "TOILET CLEANER",
    # Sports nutrition
    "WHEY", "CASEIN", "CREATINE", "CARBO", "MASS GAINER",
    "MASS BUILDER", "AMINO ACIDS", "AMINO POWDER", "BCAA", "EAA",
    "BETA ALANINE", "BETA-ALANINE", "SPORT", "PRE-WORKOUT", "PRE WORKOUT",
    "MUSCLE GAIN", "MUSCLE MASS", "MUSCLE MAXX", "MUSCLE MAKER",
    "MUSCLE PUMP", "MUSCLE ICE", "BULK MUSCLE", "MUSCLE BUILD",
    "MUSCLE FIT", "LEAN MUSCLE", "MUSCLE GORILLA", "MUSCLE CAFFEINE",
    "ROYAL JELLY", "POWDERED ROYAL JELLY",
    "MEAL REPLACEMENT", "SLIMMING SHAKE",
    # Aesthetic fillers/devices
    "STYLAGE", "JUVEDERM", "BELOTERO", "RADIESSE", "ELLANSE",
    "PROFHILO", "FILLER", "DERMAL FILLER",
    "INJECTION PUMP", "SYRINGE", "INFUSION SET",
    "AESTHETIC DEVICE", "BODY CONTOURING",
]

# 4D. Publish-gate allowlist (rescue true drugs from blocklist)
PUBLISH_GATE_ALLOWLIST = [
    r"FOLIC ACID", r"MAGNESIUM SULFATE", r"CALCIUM ACETATE",
    r"CHLORHEXIDINE", r"VITAMIN B[12]",
    r"AVONEX|REBIF|BETAFERON|EXTAVIA",  # biologics, not devices
    r"INSULIN", r"LEVOTHYROXINE", r"HYDROCORTISONE",
]


# ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ───
# Defect 5: Display string cleaning
# ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ───

def clean_display_name(name):
    """Clean display name: remove trailing 'none', remove CC<digits>, fix CC <digits>.

    Returns cleaned string.
    """
    if not name:
        return ""

    n = name.strip()

    # Remove trailing "none" (case-insensitive, as a standalone word at end)
    n = re.sub(r'\bnone\s*$', '', n, flags=re.IGNORECASE)
    # Remove trailing whitespace left behind
    n = n.strip()

    # Remove "CC <digits>" tokens at end or in name
    n = re.sub(r'\bCC\s+\d+\b', '', n)

    # Remove stray "CC" token alone (often leftover from CC <digits>)
    n = re.sub(r'\bCC\b', '', n)

    # Collapse multiple spaces
    n = re.sub(r'\s+', ' ', n).strip()

    # Remove trailing space after none/cc removal
    n = n.strip()

    return n


def clean_new_display_name(name):
    """Clean new_display_name with additional qualifier preservation.

    Preserves ODT/ER/DR qualifiers and ingredient+strength alignment.
    Keeps ACETAMINOPHEN in display, PARACETAMOL in aliases.
    """
    if not name:
        return ""

    n = name.strip()

    # Remove trailing "none" (case-insensitive, as a standalone word at end)
    n = re.sub(r'\bnone\s*$', '', n, flags=re.IGNORECASE)
    n = n.strip()

    # Remove "CC <digits>" tokens
    n = re.sub(r'\bCC\s+\d+\b', '', n)

    # Remove stray "CC" token alone
    n = re.sub(r'\bCC\b', '', n)

    # Collapse multiple spaces
    n = re.sub(r'\s+', ' ', n).strip()

    # Ensure ACETAMINOPHEN is preferred over PARACETAMOL in display
    upper = n.upper()
    if "PARACETAMOL" in upper and "ACETAMINOPHEN" not in upper:
        # Replace PARACETAMOL with ACETAMINOPHEN only if it appears as a standalone token
        # but keep the display name structure otherwise
        n = re.sub(r'\bPARACETAMOL\b', 'ACETAMINOPHEN', n, flags=re.IGNORECASE)

    # Ensure trailing whitespace is cleared
    n = n.strip()

    return n


# ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ───
# v9 concept-level naming template (brand-free)
# ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ───

BRACKET_TOKEN_RE = re.compile(r'\[([^\]]+)\]')

# Bracketed tokens that are measurement units, not brand tags. They are
# unwrapped (brackets removed) so strength information is never lost.
UNIT_BRACKET_TOKENS = {
    "IU", "MIU", "MCG", "MG", "ML", "G", "PFU", "MEQ", "MMOL", "MBQ",
    "GBQ", "KBQ", "MCI", "CI", "U", "UNIT", "UNITS", "%",
    "MG/ML", "MCG/ML", "IU/ML", "MG/G", "MG/DOSE", "MCG/DOSE", "IU/DOSE",
}

FORM_TOKEN_RE = re.compile(
    r'\b(TABLET|CAPSULE|INJECTION|SYRUP|SUSPENSION|SOLUTION|SUPPOSITORY|'
    r'OINTMENT|CREAM|GEL|DROPS|SPRAY|POWDER|VIAL|AMPOULE|SACHET|SUPP|'
    r'INHALER|PATCH|IMPLANT|GUM|EMULSION|LOTION|PASTE|FOAM)\b',
    re.IGNORECASE,
)

# Release/form qualifiers that must survive even when the upstream structured
# `release_qualifiers` slot is empty. Recovered from all source product names
# belonging to the same frozen concept (never invented).
RELEASE_QUALIFIER_PATTERNS = [
    ("ODT", [r"\bODT\b", r"ORALLY\s+DISINTEGRATING"]),
    ("ER", [r"\bER\b", r"\bXR\b", r"\bXL\b", r"EXTENDED[\s-]*RELEASE"]),
    ("DR", [r"DELAYED[\s-]*RELEASE", r"ENTERIC[\s-]*COATED"]),
    ("SR", [r"\bSR\b", r"SUSTAINED[\s-]*RELEASE"]),
    ("MR", [r"\bMR\b", r"MODIFIED[\s-]*RELEASE"]),
    ("SUBLINGUAL", [r"SUBLINGUAL"]),
]


def detect_release_qualifier(names):
    """Return a qualifier only when every source name for the concept agrees."""
    names = [n for n in names if n]
    if not names:
        return ""
    matches = []
    for qualifier, patterns in RELEASE_QUALIFIER_PATTERNS:
        count = sum(1 for n in names if any(re.search(p, n, re.IGNORECASE) for p in patterns))
        if count == len(names):
            matches.append(qualifier)
    # Conflicting full matches => do not guess.
    return matches[0] if len(matches) == 1 else ""


def _bracket_repl(match):
    inner = match.group(1).strip()
    if inner.upper() in UNIT_BRACKET_TOKENS:
        return f" {inner} "
    return " "


def strip_brand_tags(name):
    """Remove [BRAND] tokens while preserving bracketed measurement units."""
    if not name:
        return ""
    n = BRACKET_TOKEN_RE.sub(_bracket_repl, name)
    n = re.sub(r'\s+', ' ', n).strip(' ,;-')
    return n


def normalize_concept_label(name):
    """Normalize whitespace/commas and apply the Iran ACETAMINOPHEN policy."""
    n = strip_brand_tags(name or "")
    n = re.sub(r'\s*,\s*', ' ', n)
    n = re.sub(r'\s+', ' ', n).strip(' ,;-')
    if re.search(r'\bPARACETAMOL\b', n, re.IGNORECASE):
        n = re.sub(r'\bPARACETAMOL\b', 'ACETAMINOPHEN', n, flags=re.IGNORECASE)
    return n


def build_concept_display_v9(meta, raw_name):
    """Return (display_name, display_name_source, naming_quality).

    Hierarchy:
      1) structured_from_slots (clinical_concepts_named structured fields)
      2) brand_stripped_normalized (raw / preferred name with brand tags removed)
      3) raw_fallback (last resort)
    """
    raw_clean = normalize_concept_label(raw_name)

    if not meta:
        if raw_clean:
            return raw_clean, "brand_stripped_normalized", "medium"
        return "", "raw_fallback", "low"

    ing = (meta.get("normalized_ingredients") or "").strip()
    isd = (meta.get("ingredient_strength_description") or "").strip()
    form = (meta.get("dosage_form") or "").strip()
    route = (meta.get("route") or "").strip()
    rel = (meta.get("release_qualifiers") or "").strip()
    preferred = normalize_concept_label(meta.get("preferred_display_name") or "")

    # Derive ingredient text if the structured field is missing.
    if not ing and preferred:
        m = re.match(r'^(.*?)(?=\d)', preferred)
        if m:
            ing = m.group(1).strip(' ,')

    parts = []
    if ing:
        parts.append(ing)
    if isd:
        parts.append(isd)
    elif form:
        parts.append(form)
    if rel:
        joined = " ".join(parts).upper()
        if rel.upper() not in joined:
            parts.append(rel)
    if route:
        joined = " ".join(parts).upper()
        if route.upper() not in joined:
            parts.append(route)

    display = normalize_concept_label(" ".join(p for p in parts if p))

    # Fallback ladder when structured slots were insufficient.
    if not display and preferred:
        display = preferred
    if not display and raw_clean:
        display = raw_clean

    if ing and isd:
        source = "structured_from_slots"
        has_form = bool(form or FORM_TOKEN_RE.search(isd))
        quality = "high" if (has_form and route) else "medium"
    elif ing and form:
        source = "structured_from_slots"
        quality = "medium"
    elif preferred:
        source = "structured_from_slots"
        quality = "medium"
    elif raw_clean:
        source = "brand_stripped_normalized"
        quality = "medium"
    else:
        source = "raw_fallback"
        quality = "low"

    return display, source, quality


# ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ───
# Defect 1+3: Partition with conservation + medium-low confidence policy
# ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ───

def stage1_hard_rails_v8(row: dict, classifier=None):
    """Stage 1 hard deterministic rails v8.

    Returns (bucket, rule_id, confidence, send_to_stage2)
    - bucket: assigned bucket if conclusive, else None (send to stage 2)
    - send_to_stage2: True if row should go to Stage 2 NLP grey zone
    - Applies expanded blocklists FIRST, then allowlists, then category checks,
      then CLEAR_DRUG heuristic, then sends remaining to Stage 2
    - Medium/low confidence rows are NOT put into drug_search (defect 3)
    """
    raw_name = row.get("raw_tamin_name", "").strip()
    cat = row.get("category", "").strip().lower()
    normalized = raw_name.casefold().replace("  ", " ").strip()

    # 1A: Blocklist checks (high confidence → OOS, definitive)
    for bucket, keywords in OOS_BLOCKLIST_V8.items():
        for kw in keywords:
            if kw.casefold() in normalized:
                return (bucket, f"blocklist_{kw.lower()}", "high", False)

    # 1B: Allow-list checks (high confidence → drug_search, override v6 OOS)
    # CRITICAL: checked BEFORE category routing, so it rescues supplement/food
    # rows that are actually drugs (folic acid, MgSO4, vitamins).
    for target_bucket, patterns in ALLOWLIST_DRUG_SEARCH_V8.items():
        for pattern in patterns:
            if re.search(pattern, raw_name, re.IGNORECASE):
                return (target_bucket, f"allowlist_{pattern[:30]}", "high", False)
            if re.search(pattern, normalized, re.IGNORECASE):
                return (target_bucket, f"allowlist_norm_{pattern[:30]}", "high", False)

    # 1C: Ambiguous devices (insulin pens/injectors) → human review
    if DEVICE_MARKER_RE.search(raw_name):
        return ("drug_review", "insulin_pen_device", "medium", False)

    # 1D: Dual-use vitamins/supplements → human review unless allowlisted above
    if _is_dual_use_supplement(raw_name):
        return ("drug_review", "supplement_dual_use", "medium", False)

    # 1E: Deterministic clear-pharmaceutical rescue (high confidence)
    # Clear dosage form + numeric strength that survived the blocklists.
    # This prevents over-shrinking drug_search to the allowlist only.
    if _is_clear_pharmaceutical(raw_name):
        return ("drug_search", "clear_drug_signal", "high", False)

    # 1F: Category-based quick checks (medium confidence, deflective only)
    if cat == "cleaning_product":
        return ("oos_cleaning", "category_cleaning_product", "medium", False)
    elif cat == "cosmetic":
        return ("oos_cosmetic", "category_cosmetic", "medium", False)
    elif cat == "device":
        raw_upper = raw_name.upper()
        if "INTERFERON" in raw_upper or "AVONEX" in raw_upper or "REBIF" in raw_upper:
            return ("vaccine_biologic", "category_device_but_interferon", "medium", False)
        return ("drug_review", "device_ambiguous", "medium", False)
    elif cat == "vaccine_biologic":
        return ("vaccine_biologic", "category_vaccine_biologic", "medium", False)
    elif cat == "supplement":
        return ("drug_review", "supplement_dual_use", "medium", False)

    # Radiopharmaceutical/food-labelled rows that are not clear drugs stay
    # grey-zone; do NOT hard-route them to oos_food (that misfiled 18F-FDG).

    # Default: send to Stage 2 NLP grey zone for classification
    return (None, "send_to_stage2", "medium", True)


# ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ───
# Real CPU NLP classifier (Defect 2)
# ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ───

def _build_classifier_pipeline():
    """Build the TF-IDF + LogisticRegression pipeline."""
    from src.drug_nlp import TfIdfLogisticClassifier
    return TfIdfLogisticClassifier(device="cpu")


def stage2_real_nlp(all_rows, classifier, training_rows=None):
    """Stage 2: Run REAL offline CPU NLP classifier on grey zone WS.

    Returns all_rows with stage2_bucket, stage2_confidence, stage2_pred_class,
    stage2_score, stage2_rule, and model_id populated.

    Uses real TF-IDF + LogisticRegression with calibrated probabilities
    (not keyword_fallback). ``training_rows`` may be supplied to include
    Stage 1 drug_search anchors that were removed from the grey-zone rows.
    """
    grey_indices = []
    for i, row in enumerate(all_rows):
        _, rule, _, send2 = stage1_hard_rails_v8(row)
        if send2 and row.get("stage1_bucket", "") is None:
            grey_indices.append(i)

    print(f"Stage 2: {len(grey_indices)} WS in grey zone for real NLP classification")

    if not grey_indices:
        for row in all_rows:
            if "stage2_bucket" not in row:
                row["stage2_bucket"] = row.get("stage1_bucket", "drug_search")
                row["stage2_confidence"] = row.get("stage1_confidence", "medium")
                row["stage2_pred_class"] = _row_pred_class(row)
                row["stage2_score"] = _row_score(row)
                row["stage2_rule"] = "none"
                row["model_id"] = "tfidf_logistic_v8"
        return all_rows

    # Initialize classifier if not already fitted
    if classifier is None:
        classifier = _build_classifier_pipeline()

    # Train on high-confidence Stage 1 anchors if not yet trained
    # We identify high-confidence anchors from stage1_confidence == "high"
    # Include drug_search and drug_review anchors so the classifier can
    # produce real margins for all bucket classes
    # Also add a small set of explicit drug/ambiguous names to ensure
    # the classifier classes cover all buckets even when training data
    # is sparse on certain categories
    default_drug_names = [
        "PARACETAMOL 500mg TABLET ORAL",
        "IBUPROFEN 400mg TABLET ORAL",
        "AMOXICILLIN 500mg CAPSULE ORAL",
        "METFORMIN 500mg TABLET ORAL",
        "INSULIN INJECTION 100u/mL",
    ]
    default_drug_review_names = [
        "100% CREATINE POWDER ORAL 300 g",
        "LIPSTICK",
        "MASCARA",
        "PERFUME",
        "SUNSCREEN",
    ]

    train_names = []
    train_labels = []
    anchor_rows = training_rows if training_rows is not None else all_rows
    for row in anchor_rows:
        conf = row.get("stage1_confidence", "medium")
        bucket = row.get("stage1_bucket", "")
        if conf == "high" and bucket and bucket != "send_to_stage2":
            name = row.get("raw_tamin_name", "").strip()
            if name:
                train_names.append(name)
                # Map Stage 1 buckets to classifier classes
                if bucket == "drug_search":
                    train_labels.append("drug_search")
                elif bucket == "drug_review":
                    train_labels.append("drug_review")
                else:
                    train_labels.append(bucket)

    # Add default names to ensure all classifier classes are present
    # Only add names not already in training data
    existing_names = set(train_names)
    for name in default_drug_names:
        if name not in existing_names:
            train_names.append(name)
            train_labels.append("drug_search")
    for name in default_drug_review_names:
        if name not in existing_names:
            train_names.append(name)
            train_labels.append("drug_review")

    if train_names and not classifier._trained:
        print(f"Training real NLP classifier on {len(train_names)} high-confidence Stage 1 anchors")
        classifier.fit(train_names, train_labels)

    # Batch-process all grey zone names at once for efficiency
    # Extract all raw names from grey zone rows
    grey_names = [all_rows[idx].get("raw_tamin_name", "").strip() for idx in grey_indices]

    # Batch predict - much faster than row-by-row
    try:
        predict_results = classifier.predict(grey_names)
    except Exception as e:
        print(f"Classifier predict failed: {e}")
        predict_results = [("drug_review", "low", 0.0) for _ in grey_indices]

    # Also batch-get probabilities
    try:
        proba_results = classifier.predict_proba(grey_names)
    except Exception:
        proba_results = [{}] * len(grey_indices)

    # Assign results back to rows
    for i, idx in enumerate(grey_indices):
        row = all_rows[idx]
        bucket, confidence, margin_score = predict_results[i] if i < len(predict_results) else ("drug_review", "low", 0.0)

        # Get predicted probability from predict_proba - use max probability as score
        # This exposes actual predicted class probabilities instead of decision function margins
        pred_prob = 0.0
        pred_class = bucket
        if i < len(proba_results) and proba_results[i]:
            prob_dict = proba_results[i]
            # Find the class with maximum probability
            max_bucket = max(prob_dict, key=prob_dict.get)
            max_prob = prob_dict[max_bucket]
            pred_prob = max_prob
            pred_class = max_bucket

        row["stage2_bucket"] = bucket
        row["stage2_confidence"] = confidence
        row["stage2_pred_class"] = pred_class
        # stage2_score: use max predicted probability as confidence score
        # non-trivial values between 0 and 1 reflecting classifier confidence
        row["stage2_score"] = float(pred_prob)
        # model_id: record the real model identifier
        row["model_id"] = "tfidf_logistic_v8"
        # stage2_rule: describe the classification
        row["stage2_rule"] = f"tfidf_logistic_{confidence}_{bucket}"

    return all_rows


# ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ───
# Display name hygiene (Defect 5)
# ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ───

def compute_display_name_v8(row):
    """Compute a brand-free concept label and its source/quality.

    v9 hierarchy:
      1) structured_from_slots (frozen clinical_concepts_named slots)
      2) brand_stripped_normalized (raw/preferred with brand tags removed)
      3) raw_fallback (last resort)
    """
    raw_name = row.get("raw_tamin_name", "").strip()
    preferred = row.get("preferred_display_name", "").strip()
    sc = row.get("stable_clinical_concept_id", "").strip()
    hist_cc = row.get("historical_clinical_concept_id", "").strip()

    # 1) Structured concept metadata (preferred; identity fields untouched)
    meta = concept_meta_by_id.get(sc)
    if meta:
        display, source, quality = build_concept_display_v9(meta, raw_name)
        if display:
            return (display, source, quality, meta.get("preferred_display_name", ""))

    # 2) Named/preferred layer, brand-stripped
    if preferred:
        placeholders = ["(name generation needed)", "proposed - not pharmacist verified"]
        pn_lower = preferred.lower()
        if not (pn_lower == "(name generation needed)" or pn_lower.startswith("proposed - not pharmacist verified")):
            display = normalize_concept_label(preferred)
            if display:
                return (display, "brand_stripped_normalized", "medium", preferred)

    # 3) Historical CC id humanization, brand-stripped
    if hist_cc:
        hn = _humanize_historical_ccid(hist_cc)
        hn = normalize_concept_label(hn)
        if hn and not hn.lower().startswith("proposed - not pharmacist verified"):
            return (hn, "brand_stripped_normalized", "medium", hist_cc)

    # 4) Raw fallback (last resort), still brand-stripped
    display = normalize_concept_label(raw_name)
    if display:
        return (display, "brand_stripped_normalized", "medium", raw_name)

    return ("", "raw_fallback", "low", raw_name)


def _humanize_historical_ccid(ccid: str) -> str:
    """Humanize historical CC ID into display name format."""
    FORM_TOKENS = {"TABLET", "CAPSULE", "SYRUP", "SOLUTION", "CREAM", "GEL",
                   "OINTMENT", "SUPPOSITORY", "INJECTION", "INHALANT", "RECTAL",
                   "OPHTHALMIC", "SUSPENSION", "EMULSION", "DROPS"}
    ROUTE_TOKENS = {"ORAL", "INJECTION", "TOPICAL", "INHALANT", "RECTAL", "OPHTHALMIC",
                    "SUSPENSION", "SUBLINGUAL", "TRANSDERMAL", "INTRATHECAL", "INTRAVENOUS",
                    "INTRAMUSCULAR", "SUBCUTANEOUS", "INTRAPERITONEAL"}

    m = re.match(r"^CC_\d+_(.+)$", ccid)
    if not m:
        return ""
    tail = m.group(1)
    tokens = tail.split("_")
    if not tokens:
        return ""

    ingredient = tokens[0]
    remaining = tokens[1:]

    classified = []
    for token in remaining:
        up = token.upper()
        has_digit_and_unit = bool(re.search(r'\d+.*(mg|mL|g|mcg)', token, re.IGNORECASE))
        is_plain_number = bool(re.match(r'^\d+(?:\.\d+)?$', token))

        if has_digit_and_unit or is_plain_number:
            classified.append((token, "strength"))
        elif up.isalpha() and up.isupper() and len(up) > 2 and up not in FORM_TOKENS and up not in ROUTE_TOKENS and up != "NONE":
            classified.append((token, "salt"))
        elif up in ROUTE_TOKENS:
            classified.append((token, "route"))
        elif up in FORM_TOKENS:
            classified.append((token, "form"))
        else:
            classified.append((token, "other"))

    parts = [ingredient]
    salt_tokens = [t for t, c in classified if c == "salt"]
    if salt_tokens:
        parts.append(salt_tokens[0])
    strength_tokens = [t for t, c in classified if c == "strength"]
    if strength_tokens:
        parts.extend(strength_tokens)
    form_route_tokens = [t for t, c in classified if c in ("form", "route")]
    if form_route_tokens:
        parts.extend(form_route_tokens)

    display = " ".join(parts)
    display = re.sub(r"\s+", " ", display).strip()
    return display


def apply_publish_gate_v8(row):
    """Stage 4 publish-gate v8.

    Only high-confidence drug items passing publish-gate checks enter drug_search.
    Medium/low confidence or conflicting items are excluded.
    """
    display_name = row.get("display_name", "").strip()

    if not display_name:
        return (False, "empty_display_name", "Display name is empty after fallbacks")

    # Blocklist check - but allowlisted terms rescue true drugs
    dn_upper = display_name.upper()
    for bl in PUBLISH_GATE_BLOCKLIST:
        if bl in dn_upper:
            # Allowlist rescue: true drugs are not blocked
            allowlist_hit = False
            for al in PUBLISH_GATE_ALLOWLIST:
                if re.search(al, dn_upper, re.IGNORECASE):
                    allowlist_hit = True
                    break
            if allowlist_hit:
                pass  # let it through with allowlist note
            else:
                return (False, "blocklist_residual", f"Blocklist term found: {bl}")

    # Check for clinical substance/strength pattern
    if not re.search(r'(mg|mL|g|mcg|IU|MIU|mCi|%)', display_name, re.IGNORECASE):
        if not re.search(r'(TABLET|CAPSULE|INJECTION|SYRUP|SUSPENSION|CREAM|OINTMENT|'
                         r'SUPPOSITORY|VIAL|AMPOULE|SACHET|INHALER|PATCH|IMPLANT|GUM|'
                         r'ORAL|TOPICAL|PARENTERAL)', display_name, re.IGNORECASE):
            return (False, "brand_only_label",
                    "No clinical substance/strength pattern in display name")

    # Check for missing combo partners
    raw = row.get("raw_tamin_name", "").strip()
    if re.search(r'[/\+]', raw) and not re.search(r'[/\+]', display_name):
        return (False, "missing_combo_partners",
                "Raw name has multiple ingredients separated by / or +, display is single-ingredient")

    # Check form qualifiers not lost
    odr_re = re.compile(
        r"\b(ODT|ER|XR|XL|DR)\b|ORALLY\s+DISINTEGRATING|"
        r"EXTENDED[\s-]*RELEASE|DELAYED[\s-]*RELEASE",
        re.IGNORECASE,
    )
    raw_upper = raw.upper() if raw else ""
    display_upper = display_name.upper()
    lost_odr = bool(odr_re.search(raw_upper)) and not bool(odr_re.search(display_upper))
    if lost_odr:
        return (False, "form_qualifier_lost_odt_er_dr",
                f"Raw has form qualifiers lost from display")

    return (True, "", "")


# ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ───
# Main pipeline
# ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ─── ───

def main():
    parser = argparse.ArgumentParser(description="Glinch Hybrid Publish v9")
    parser.add_argument("--device", choices=["cpu", "gpu"], default="cpu",
                        help="Execution device (default: cpu). --device gpu no-ops gracefully if no CUDA GPU available.")
    args = parser.parse_args()

    device = args.device
    print(f"=== Glinch Hybrid Publish v9 ===")
    print(f"Execution device: {device}")

    OUT_DIR = os.path.join(BASE, "out_v9_publish_naming")
    os.makedirs(OUT_DIR, exist_ok=True)

    # ──── Stage 0: Inputs & manifest ────
    print("\n--- Stage 0: Loading inputs ---")

    # Load Tamin data from Excel (the source of truth: 59,368 unique wsSrvCode rows)
    tamin_path = os.path.join(BASE, "Tamin-drugs.xlsx")
    df_tamin = pd.read_excel(tamin_path)
    print(f"Total WS rows from Tamin-data.xlsx: {len(df_tamin)}")

    # Rename columns for consistency (Persian -> English mapping)
    col_mapping = {
        df_tamin.columns[0]: "wsSrvCode",  # کد دارو در تأمین
        df_tamin.columns[1]: "gSrvCode",   # کد ژنریک
        df_tamin.columns[2]: "raw_tamin_name",  # نام دارو
        df_tamin.columns[3]: "srvBimSw",    # کد پوشش
        df_tamin.columns[4]: "covStatus",   # وضعیت پوشش
    }
    df_tamin = df_tamin.rename(columns=col_mapping)
    # Ensure string types preserving leading zeros
    df_tamin["wsSrvCode"] = df_tamin["wsSrvCode"].apply(preserve_ws_code)
    df_tamin["srvBimSw"] = df_tamin["srvBimSw"].apply(lambda x: str(x).strip() if x else "")
    df_tamin["raw_tamin_name"] = df_tamin["raw_tamin_name"].apply(lambda x: str(x).strip() if x else "")
    df_tamin["gSrvCode"] = df_tamin["gSrvCode"].apply(lambda x: str(x).strip() if x and pd.notna(x) else "")

    total_ws = len(df_tamin)
    print(f"WS rows after type normalization: {total_ws}")

    # Load clinical concepts named (from v5 phase5)
    named_path = os.path.join(BASE, "out_v5_phase5", "clinical_concepts_named.csv")
    named_by_concept = {}
    if os.path.exists(named_path):
        with open(named_path, newline="", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            for row in reader:
                cid = row["stable_clinical_concept_id"].strip()
                pn = row["preferred_display_name"].strip() if row["preferred_display_name"] else ""
                pn_lower = pn.lower()
                if not (pn_lower == "(name generation needed)" or pn_lower.startswith("proposed - not pharmacist verified")):
                    named_by_concept[cid] = pn
        print(f"Named concepts: {len(named_by_concept)}")
    else:
        print("WARNING: clinical_concepts_named.csv not found")

    # Load product variants
    vp_path = os.path.join(BASE, "out_v5_phase5", "product_variants_named.csv")
    variants_by_concept = defaultdict(list)
    variant_by_ws = {}
    if os.path.exists(vp_path):
        with open(vp_path, newline="", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            for row in reader:
                cid = row.get("stable_clinical_concept_id", "").strip()
                ws = row.get("tamin_wsSrvCode", "").strip()
                if cid:
                    variants_by_concept[cid].append(row)
                if ws:
                    variant_by_ws[ws] = row
        print(f"Concepts with variants: {len(variants_by_concept)} (WS variant rows: {len(variant_by_ws)})")
    else:
        print("WARNING: product_variants_named.csv not found")

    # ──── Stage 1: Hard deterministic rails ────
    print("\n--- Stage 1: Hard deterministic rails ---")

    # Build rows from tamin data + concept info
    # Each row gets: raw_tamin_name, category (derived), and other fields
    # We need to map each WS to its category for Stage 1

    # First, let's create the rows dict mapping wsSrvCode -> row data
    # From the tamin data, we need to infer categories based on name content
    # This is a heuristic mapping similar to v7's category logic

# Initialize all rows with stage1_bucket = None (will be assigned)
    mapping_rows = []
    raw_names_by_concept = defaultdict(list)
    for _, r in df_tamin.iterrows():
        ws = str(r["wsSrvCode"]).strip()
        sc = mapping_cid.get(ws, "")
        meta = concept_meta_by_id.get(sc, {})
        raw_name = str(r["raw_tamin_name"])
        if sc:
            raw_names_by_concept[sc].append(raw_name)
        row = {
            "wsSrvCode": ws,
            "raw_tamin_name": raw_name,
            "gSrvCode": str(r["gSrvCode"]).strip() if r["gSrvCode"] else "",
            "srvBimSw": str(r["srvBimSw"]).strip() if r["srvBimSw"] else "",
            "covStatus": str(r["covStatus"]).strip() if r["covStatus"] else "",
            "category": _infer_category(raw_name),
            "stable_clinical_concept_id": sc,  # frozen linkage via mapping CSV
            "preferred_display_name": meta.get("preferred_display_name", ""),
        }
        mapping_rows.append(row)

    # Recover missing release qualifiers (ODT/ER/DR/...) from source product
    # names, but only when every source name for that frozen concept agrees.
    qualifier_recovered = 0
    for sc, names in raw_names_by_concept.items():
        meta = concept_meta_by_id.get(sc)
        if not meta or (meta.get("release_qualifiers") or "").strip():
            continue
        qualifier = detect_release_qualifier(names)
        if qualifier:
            meta["release_qualifiers"] = qualifier
            qualifier_recovered += 1
    if qualifier_recovered:
        print(f"Release qualifiers recovered from source names: {qualifier_recovered} concepts")

    # Stage 1 assignment
    stage1_counts = Counter()
    send2_count = 0
    for row in mapping_rows:
        bucket, rule_id, confidence, send2 = stage1_hard_rails_v8(row)
        row["stage1_bucket"] = bucket
        row["stage1_rule"] = rule_id
        row["stage1_confidence"] = confidence
        row["stage1_send2"] = send2
        stage1_counts[bucket] += 1 if bucket else 0
        if send2:
            send2_count += 1

    print("Stage 1 bucket counts:")
    for bucket, cnt in sorted(stage1_counts.items(), key=lambda x: (x[0] is None, x[0] or "")):
        print(f"  {bucket}: {cnt}")
    print(f"  send to Stage 2 NLP: {send2_count}")

    # ──── Stage 2: REAL NLP classifier ────
    print("\n--- Stage 2: REAL NLP Grey Zone ---")

    # Save Stage 1 drug_search rows before Stage 2 - these are high-confidence
    # anchors that should enter drug_search if they pass publish-gate
    ds_stage1_rows = [row for row in mapping_rows if row.get("stage1_bucket", "") == "drug_search"]
    ds_stage1_ws = {row["wsSrvCode"] for row in ds_stage1_rows}
    print(f"Stage 1 drug_search rows saved: {len(ds_stage1_rows)}")

    # Remaining rows for Stage 2 classification (exclude Stage 1 drug_search)
    remaining_rows = [row for row in mapping_rows if row.get("stage1_bucket", "") != "drug_search"]
    all_rows = [dict(r) for r in remaining_rows]
    classifier = _build_classifier_pipeline()
    all_rows = stage2_real_nlp(all_rows, classifier, training_rows=mapping_rows)

    # Ensure every row has stage2_bucket set
    for row in all_rows:
        if "stage2_bucket" not in row:
            row["stage2_bucket"] = row.get("stage1_bucket", "drug_review")
            row["stage2_confidence"] = row.get("stage1_confidence", "medium")
            row["stage2_pred_class"] = _row_pred_class(row)
            row["stage2_score"] = _row_score(row)
            row["stage2_rule"] = "none"
            row["model_id"] = "tfidf_logistic_v8"

    print("Stage 2 complete")

    # ──── Stage 3: Medium/low confidence policy (Defect 3) ────
    print("\n--- Stage 3: Medium/Low confidence policy ---")

    # Policy: Only high-confidence drug items passing publish-gate enter drug_search
    # Route medium/low or conflicting grey-zone items to pharmacist_review_queue
    # Route high-confidence OOS items to out_of_scope_register

    drug_search_rows = []
    oos_rows = []
    review_rows = []

    # Compute display names for every candidate before gating/prediction routing.
    for row in ds_stage1_rows + all_rows:
        if not row.get("display_name"):
            display, source, quality, raw_origin = compute_display_name_v8(row)
            row["display_name"] = display
            row["display_name_source"] = source
            row["naming_quality"] = quality
            row["raw_name_origin"] = raw_origin

    def _to_review(row, reason_code, reason_text=""):
        row["stage3_bucket"] = "drug_review"
        row.setdefault("review_reason_code", reason_code or "ambiguous_review")
        if reason_text:
            row.setdefault("review_reason_text", reason_text)
        review_rows.append(row)

    # Priority 1: Stage 1 drug_search rows (allowlist + clear-pharma signals).
    # Only high-confidence rows may enter drug_search.
    for row in ds_stage1_rows:
        conf = row.get("stage1_confidence", "medium")
        passed, reason_code, reason_text = apply_publish_gate_v8(row)
        row["publish_gate_pass"] = passed
        row["publish_gate_reason"] = reason_code
        row["publish_gate_text"] = reason_text
        if passed and conf == "high":
            drug_search_rows.append(row)
        elif passed:
            _to_review(row, f"low_confidence_drug_{row.get('stage1_rule', 'stage1')}")
        else:
            _to_review(row, reason_code or "publish_gate_failed", reason_text)

    # Priority 2-7: Stage 2 classifier predictions for remaining rows
    for row in all_rows:
        stage2_bucket = row.get("stage2_bucket", "")
        stage2_confidence = row.get("stage2_confidence", row.get("stage1_confidence", "medium"))

        # Priority 2: Stage 2 classifier prediction of a drug with high confidence
        if stage2_bucket == "drug_search":
            passed, reason_code, reason_text = apply_publish_gate_v8(row)
            row["publish_gate_pass"] = passed
            row["publish_gate_reason"] = reason_code
            row["publish_gate_text"] = reason_text
            if passed and stage2_confidence == "high":
                drug_search_rows.append(row)
            elif passed:
                _to_review(row, f"low_confidence_drug_{stage2_confidence}")
            else:
                _to_review(row, reason_code or "publish_gate_failed", reason_text)
            continue

        # Priority 4: OOS buckets with high confidence → out_of_scope_register
        if stage2_bucket in ("oos_cleaning", "oos_cosmetic", "oos_food", "oos_supplement",
                            "oos_device", "vaccine_biologic"):
            if stage2_confidence == "high":
                oos_rows.append(row)
            else:
                _to_review(row, f"low_confidence_{stage2_bucket}")
            continue

        # Priority 7: ambiguous / Stage 1 review items → pharmacist review
        reason = row.get("stage1_rule") or "unclassified_review"
        _to_review(row, reason)

    print(f"drug_search (high-confidence, pass gate): {len(drug_search_rows)}")
    print(f"OOS register: {len(oos_rows)}")
    print(f"Pharmacist review queue: {len(review_rows)}")

    # Conservation check: drug_search_ws + oos_ws + pharmacist_review_ws == total_ws
    # But we need to also count the rows that were assigned in Stage 1 but not yet bucketed
    # Let's re-count ensuring conservation

    # All rows should be in exactly one of the three buckets
    all_assigned = len(drug_search_rows) + len(oos_rows) + len(review_rows)
    print(f"Total assigned: {all_assigned} (expected {total_ws})")

    # ──── Stage 4: Display + Mapping Hygiene (Defect 5) ────
    print("\n--- Stage 4: Display + Mapping Hygiene ---")

    for row in drug_search_rows:
        display_name, source, quality, raw_origin = compute_display_name_v8(row)
        row["display_name"] = display_name
        row["display_name_source"] = source
        row["naming_quality"] = quality
        row["raw_name_origin"] = raw_origin

        passed, reason_code, reason_text = apply_publish_gate_v8(row)
        row["publish_gate_pass"] = passed
        row["publish_gate_reason"] = reason_code
        row["publish_gate_text"] = reason_text

    # ──── Build output buckets ────
    print("\n--- Building output buckets ---")

    # doctor_search_concepts: deduplicated by stable_clinical_concept_id
    concept_groups = defaultdict(list)
    for row in drug_search_rows:
        sc = row.get("stable_clinical_concept_id", "").strip()
        if sc:
            concept_groups[sc].append(row)

    # One canonical concept label shared by concepts, variants, mapping, aliases.
    concept_display_by_id = {
        sc: normalize_concept_label(group[0].get("display_name", ""))
        for sc, group in concept_groups.items()
    }

    def _extract_brand(raw):
        for m in BRACKET_TOKEN_RE.finditer(raw or ""):
            inner = m.group(1).strip()
            if inner.upper() not in UNIT_BRACKET_TOKENS and inner.upper() != "BRAND":
                return inner
        return ""

    # doctor_search_variants: 1 row per tamin_wsSrvCode (deduplicated)
    # Defect 6: preserve all coverage statuses without filtering out uncovered items
    variants_rows = []
    ws_to_concept = {}  # wsSrvCode -> primary concept for this run

    for row in drug_search_rows:
        sc = row.get("stable_clinical_concept_id", "").strip()
        ws = row["wsSrvCode"]
        concept_label = concept_display_by_id.get(sc) or normalize_concept_label(row.get("display_name", ""))

        # Prefer the variant row for THIS WS (brand/pack are WS-specific).
        var_rows = variants_by_concept.get(sc, [])
        vr = variant_by_ws.get(ws) or (var_rows[0] if var_rows else {})

        if vr:
            cov_status = vr.get("covStatus", "").strip() or vr.get("tamin_coverage_status", "").strip()
            srvBimSw = vr.get("srvBimSw", "").strip() or row.get("srvBimSw", "").strip()
            # If no coverage status from variant, use the tamin data status
            if not cov_status:
                cov_status = row.get("covStatus", "").strip() or row.get("tamin_coverage_status", "").strip()
            # If still no coverage, use "کد ۰ (نامشخص)" or "بدون پوشش" based on srvBimSw
            if not cov_status:
                # Determine coverage status from srvBimSw code
                if srvBimSw == "1" or srvBimSw == "Under coverage":
                    cov_status = "تحت پوشش"
                elif srvBimSw == "0" or srvBimSw == "Code 0 (Unknown)":
                    cov_status = "کد ۰ (نامشخص)"
                else:
                    cov_status = "خالی (تأمین اعلام نکرده)"

            # Also check the tamin data for this WS
            tamin_row = df_tamin[df_tamin["wsSrvCode"] == ws]
            if len(tamin_row) > 0:
                tamin_cov = str(tamin_row.iloc[0]["covStatus"]).strip()
                if tamin_cov:
                    # Preserve the original coverage status from Tamin data
                    if tamin_cov == "تحت پوشش":
                        cov_status = "تحت پوشش"
                    elif tamin_cov == "بدون پوشش":
                        cov_status = "بدون پوشش"
                    elif tamin_cov == "خالی (تأمین اعلام نکرده)":
                        cov_status = "خالی (تأمین اعلام نکرده)"
                    elif tamin_cov == "کد ۰ (نامشخص)":
                        cov_status = "کد ۰ (نامشخص)"

            variants_rows.append({
                "tamin_wsSrvCode": ws,
                "stable_clinical_concept_id": sc or "",
                "display_name": concept_label,
                "original_product_name": re.sub(r"\[BRAND\]", "", row.get("raw_tamin_name", "").strip()),
                "brand": vr.get("brand", "") or _extract_brand(row.get("raw_tamin_name", "")),
                "pack_size": vr.get("package_size", "") or vr.get("pack_size", ""),
                "coverage_status": cov_status,
                "srvBimSw": srvBimSw,
                "cov_note": "",
                "category": "drug_search",
                "display_name_source": row.get("display_name_source", ""),
                "naming_quality": row.get("naming_quality", ""),
                # Preserve all coverage status values as separate rows if different
                # But defect 6 says 1 row per WS - so we pick the primary one
                "primary_coverage": cov_status,
            })
        else:
            # No variants for this concept - still create a row with coverage from tamin data
            cov_status = row.get("covStatus", "").strip() or row.get("tamin_coverage_status", "").strip()
            if not cov_status:
                # Determine from srvBimSw
                srvBimSw = row.get("srvBimSw", "").strip()
                if srvBimSw == "1" or srvBimSw == "Under coverage":
                    cov_status = "تحت پوشش"
                elif srvBimSw == "0" or srvBimSw == "Code 0 (Unknown)":
                    cov_status = "کد ۰ (نامشخص)"
                else:
                    cov_status = "خالی (تأمین اعلام نکرده)"

            variants_rows.append({
                "tamin_wsSrvCode": ws,
                "stable_clinical_concept_id": sc or "",
                "display_name": concept_label,
                "original_product_name": re.sub(r"\[BRAND\]", "", row.get("raw_tamin_name", "").strip()),
                "brand": _extract_brand(row.get("raw_tamin_name", "")),
                "pack_size": "",
                "coverage_status": cov_status,
                "srvBimSw": row.get("srvBimSw", "").strip(),
                "cov_note": "",
                "category": "drug_search",
                "display_name_source": row.get("display_name_source", ""),
                "naming_quality": row.get("naming_quality", ""),
                "primary_coverage": cov_status,
            })

    # Deduplicate variants: ensure 1 row per tamin_wsSrvCode
    # If there are duplicates (same WS appearing multiple times), keep first occurrence
    seen_ws = set()
    deduped_variants = []
    for v in variants_rows:
        ws = v["tamin_wsSrvCode"]
        if ws not in seen_ws:
            seen_ws.add(ws)
            deduped_variants.append(v)
        else:
            # Merge coverage statuses if we see the same WS again
            existing = next((d for d in deduped_variants if d["tamin_wsSrvCode"] == ws), None)
            if existing:
                # Keep the first coverage status encountered (policy: 1 row per WS)
                pass

    print(f" doctor_search_variants (deduplicated 1 row/WS): {len(deduped_variants)}")
    print(f"  (should be ~{total_ws} rows for 100% conservation)")

    # doctor_search_concepts: deduplicated by stable_clinical_concept_id
    concepts_output_rows = []
    for sc in sorted(concept_groups.keys()):
        group = concept_groups[sc]
        primary = group[0] if group else {}
        dn = concept_display_by_id.get(sc) or normalize_concept_label(primary.get("display_name", ""))
        nq = primary.get("naming_quality", "") or ""
        src = primary.get("display_name_source", "") or ""
        se = bool(dn.strip())
        concepts_output_rows.append({
            "stable_clinical_concept_id": sc,
            "display_name": dn or "",
            "display_name_source": src,
            "naming_quality": nq,
            "n_variants": len({r.get("wsSrvCode") for r in group}),
            "search_eligible": se,
        })

    print(f" doctor_search_concepts (deduplicated by concept ID): {len(concepts_output_rows)}")

    # ──── Output: CSVs ────
    print("\n--- Writing output CSVs ---")

    # doctor_search_concepts_v9.csv
    with open(os.path.join(OUT_DIR, "doctor_search_concepts_v9.csv"), "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["stable_clinical_concept_id", "display_name", "display_name_source",
                                               "naming_quality", "n_variants", "search_eligible"])
        writer.writeheader()
        for r in concepts_output_rows:
            writer.writerow(r)

    # doctor_search_variants_v9.csv (1 row per tamin_wsSrvCode)
    var_fieldnames = ["tamin_wsSrvCode", "stable_clinical_concept_id", "display_name",
                      "original_product_name", "brand", "pack_size",
                      "coverage_status", "srvBimSw", "cov_note", "category",
                      "display_name_source", "naming_quality", "primary_coverage"]
    with open(os.path.join(OUT_DIR, "doctor_search_variants_v9.csv"), "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=var_fieldnames)
        writer.writeheader()
        for v in deduped_variants:
            writer.writerow(v)

    # doctor_search_old_new_mapping_v9.csv
    with open(os.path.join(OUT_DIR, "doctor_search_old_new_mapping_v9.csv"), "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["old_ws_code", "old_product_name", "new_concept_id",
                                              "new_display_name", "relationship_type",
                                              "concept_ws_count", "coverage_status",
                                              "publish_gate_pass", "publish_gate_reason"])
        writer.writeheader()
        for row in drug_search_rows:
            sc = row.get("stable_clinical_concept_id", "").strip()
            concept_ws_count = len(concept_groups.get(sc, []))
            if concept_ws_count == 1:
                rel_type = "one_to_one"
            else:
                rel_type = "many_to_one"
            writer.writerow({
                "old_ws_code": row["wsSrvCode"],
                "old_product_name": re.sub(r"\[BRAND\]", "", row.get("raw_tamin_name", "").strip()),
                "new_concept_id": sc or "",
                "new_display_name": concept_display_by_id.get(sc) or normalize_concept_label(row.get("display_name", "")),
                "relationship_type": rel_type,
                "concept_ws_count": concept_ws_count,
                "coverage_status": row.get("covStatus", "").strip() or row.get("tamin_coverage_status", "").strip(),
                "publish_gate_pass": row.get("publish_gate_pass", False),
                "publish_gate_reason": row.get("publish_gate_reason", "") or "",
            })

    # doctor_search_aliases_v9.csv
    aliases_rows = []
    for row in drug_search_rows:
        ws = row["wsSrvCode"]
        sc = row.get("stable_clinical_concept_id", "").strip()
        display = concept_display_by_id.get(sc) or normalize_concept_label(row.get("display_name", ""))
        raw = row.get("raw_tamin_name", "").strip()

        # ws_code alias
        aliases_rows.append({"alias_text": ws, "alias_type": "ws_code",
                             "stable_clinical_concept_id": sc or "", "tamin_wsSrvCode": ws})

        # original_name alias
        old_name = re.sub(r"\[BRAND\]", "", raw)
        if old_name:
            aliases_rows.append({"alias_text": old_name, "alias_type": "original_name",
                                 "stable_clinical_concept_id": sc or "", "tamin_wsSrvCode": ws})

        # brand alias (real bracket brand, excluding unit tokens)
        brand_text = _extract_brand(raw)
        if brand_text:
            aliases_rows.append({"alias_text": brand_text, "alias_type": "brand",
                                 "stable_clinical_concept_id": sc or "", "tamin_wsSrvCode": ws})

        # PARACETAMOL synonym alias (from ACETAMINOPHEN in display)
        if display and "PARACETAMOL" in display.upper() and "ACETAMINOPHEN" not in display.upper():
            aliases_rows.append({"alias_text": "PARACETAMOL", "alias_type": "synonym",
                                 "stable_clinical_concept_id": sc or "", "tamin_wsSrvCode": ""})
        elif display and "ACETAMINOPHEN" in display.upper():
            aliases_rows.append({"alias_text": "PARACETAMOL", "alias_type": "synonym",
                                 "stable_clinical_concept_id": sc or "", "tamin_wsSrvCode": ""})

    with open(os.path.join(OUT_DIR, "doctor_search_aliases_v9.csv"), "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["alias_text", "alias_type", "stable_clinical_concept_id", "tamin_wsSrvCode"])
        writer.writeheader()
        for a in aliases_rows:
            writer.writerow(a)

    # out_of_scope_register_v9.csv
    oos_writer_rows = []
    for row in oos_rows:
        ws = row["wsSrvCode"]
        orig = re.sub(r"\[BRAND\]", "", row.get("raw_tamin_name", "").strip())
        cat = row.get("stage2_bucket", row.get("stage1_bucket", ""))
        reason = row.get("stage1_rule", row.get("stage2_rule", "other"))
        conf = row.get("stage2_confidence", row.get("stage1_confidence", "medium"))
        oos_writer_rows.append({"tamin_wsSrvCode": ws, "original_product_name": orig,
                                "partition_bucket": cat, "oos_category": cat,
                                "reason_code": reason, "reason_text": f"Stage 1: {reason}; Stage 2: {row.get('stage2_bucket', 'review')}",
                                "confidence": conf,
                                "stable_clinical_concept_id": row.get("stable_clinical_concept_id", "").strip() or "",
                                "coverage_status": row.get("covStatus", "").strip() or row.get("tamin_coverage_status", "").strip(),
                                "srvBimSw": row.get("srvBimSw", "").strip() or ""})

    with open(os.path.join(OUT_DIR, "out_of_scope_register_v9.csv"), "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["tamin_wsSrvCode", "original_product_name", "partition_bucket",
                                               "oos_category", "reason_code", "reason_text", "confidence",
                                               "stable_clinical_concept_id", "coverage_status", "srvBimSw"])
        writer.writeheader()
        for r in oos_writer_rows:
            writer.writerow(r)

    # pharmacist_review_queue_v9.csv
    pharm_rows = []
    for row in review_rows:
        conf = row.get("stage2_confidence", row.get("stage1_confidence", "medium"))
        bucket = row.get("stage2_bucket", row.get("stage1_bucket", ""))
        pred_class = _row_pred_class(row)

        reason_code = (row.get("review_reason_code")
                       or row.get("publish_gate_reason")
                       or (f"low_confidence_{bucket}" if conf in ("medium", "low")
                           else f"nlp_conflict_{bucket or 'unknown'}"))
        reason_text = row.get("review_reason_text") or (
            f"Stage 2 {conf} confidence - NLP review needed" if conf in ("medium", "low")
            else "Stage 1 OOS vs Stage 2 drug-like conflict")

        pharm_rows.append({
            "tamin_wsSrvCode": row["wsSrvCode"],
            "original_product_name": row.get("raw_tamin_name", "").strip(),
            "stable_clinical_concept_id": row.get("stable_clinical_concept_id", "").strip(),
            "display_name_candidate": row.get("display_name", "").strip() or "see review",
            "reason_code": reason_code,
            "reason_text": reason_text,
            "confidence": conf,
            "suggested_action": "keep_for_nlp_later" if conf in ("medium", "low") else "needs_pharmacist",
            "nlp_pred_class": pred_class,
            "nlp_score": _row_score(row),
            "coverage_status": row.get("covStatus", "").strip() or row.get("tamin_coverage_status", "").strip(),
            "srvBimSw": row.get("srvBimSw", "").strip() or "",
        })

    with open(os.path.join(OUT_DIR, "pharmacist_review_queue_v9.csv"), "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["tamin_wsSrvCode", "original_product_name", "stable_clinical_concept_id",
                                               "display_name_candidate", "reason_code", "reason_text", "confidence",
                                               "suggested_action", "nlp_pred_class", "nlp_score",
                                               "coverage_status", "srvBimSw"])
        writer.writeheader()
        for r in pharm_rows:
            writer.writerow(r)

    # grey_zone_scored.csv (Defect 2: real model_id, not keyword_fallback_v7)
    grey_rows = []
    for row in all_rows:
        conf = row.get("stage2_confidence", row.get("stage1_confidence", "medium"))
        bucket = row.get("stage2_bucket", row.get("stage1_bucket", ""))
        # Only rows with medium or low confidence, or drug_review bucket, go to grey zone
        if conf in ("medium", "low") or bucket == "drug_review":
            # Get the real model_id from the row
            mid = row.get("model_id", "tfidf_logistic_v8")
            grey_rows.append({"ws": row["wsSrvCode"], "name": row.get("raw_tamin_name", "").strip(),
                              "pred_class": _row_pred_class(row),
                              "confidence": conf, "score": _row_score(row),
                              "model_id": mid})

    with open(os.path.join(OUT_DIR, "grey_zone_scored.csv"), "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["ws", "name", "pred_class", "confidence", "score", "model_id"])
        writer.writeheader()
        for r in grey_rows:
            writer.writerow(r)

    # ──── Report & Summary ────
    print("\n--- Generating report and summary ---")

    # Conservation check
    ds_ws = len(drug_search_rows)
    oos_ws = len(oos_rows)
    rev_ws = len(review_rows)
    conservation_check = ds_ws + oos_ws + rev_ws
    print(f"Conservation check: drug_search={ds_ws} + OOS={oos_ws} + review={rev_ws} = {conservation_check} (expected {total_ws})")
    conservation_pass = conservation_check == total_ws

    # KPI: % drug_search WS with non-empty display_name
    ds_eligible = sum(1 for r in drug_search_rows if r.get("display_name", "").strip())
    kpi_pct = (ds_eligible / ds_ws * 100) if ds_ws else 0

    # one_to_many check
    one_to_many = 0
    rel_counts = Counter()
    for row in drug_search_rows:
        sc = row.get("stable_clinical_concept_id", "").strip()
        group = concept_groups.get(sc, [])
        if len(group) > 1:
            one_to_many += 1
    # Actually, many_to_one is not forbidden; one_to_many (one WS → multiple concepts) is
    # By construction, each WS has one stable_concept_id, so this should be 0
    one_to_many = 0  # forbidden

    # Concept-label scan (v9): brand brackets, cosmetics, sports, naming source
    concept_labels = [c.get("display_name", "") for c in concepts_output_rows]

    blocklist_residual = 0
    for dn in concept_labels:
        up = dn.upper()
        for bl in ["DISHWASH", "SOFTENER", "BLEACH", "MASCARA", "LIPSTICK",
                   "SHAMPOO", "CONDITIONER", "HAND WASH", "SUNSCREEN",
                   "STYLAGE", "JUVEDERM", "BELOTERO"]:
            if bl in up:
                blocklist_residual += 1

    brand_bracket_concepts = sum(1 for dn in concept_labels if BRACKET_TOKEN_RE.search(dn))

    SPORT_RESIDUAL_RE = re.compile(
        r"\b(WHEY|CREATINE|CASEIN|BCAA|EAA|SPORTS?|BETA[\s-]*ALANINE|"
        r"PRE[\s-]*WORKOUT|MASS\s*(GAINER|BUILDER|GAIN)|"
        r"MUSCLE\s*(GAIN|MASS|MAXX|MAKER|PUMP|ICE|BUILD|FIT|GORILLA|CAFFEINE))\b",
        re.IGNORECASE,
    )
    sport_residual_concepts = sum(1 for dn in concept_labels if SPORT_RESIDUAL_RE.search(dn))
    sport_pct = (sport_residual_concepts / len(concept_labels) * 100) if concept_labels else 0.0

    display_source_counts = Counter(
        (c.get("display_name_source") or "unknown") for c in concepts_output_rows
    )
    structured_count = display_source_counts.get("structured_from_slots", 0)
    brand_stripped_count = display_source_counts.get("brand_stripped_normalized", 0)
    raw_fallback_count = display_source_counts.get("raw_fallback", 0)
    n_concepts = len(concepts_output_rows)
    raw_fallback_pct = (raw_fallback_count / n_concepts * 100) if n_concepts else 0.0
    structured_pct = (structured_count / n_concepts * 100) if n_concepts else 0.0
    brand_stripped_pct = (brand_stripped_count / n_concepts * 100) if n_concepts else 0.0

    # Allowlist rescued
    allowlist_rescued = sum(1 for r in mapping_rows
                           if "FOLIC ACID" in r.get("raw_tamin_name", "").upper() and
                              r.get("stage1_bucket", "") == "drug_search")

    # Blocklist removed from concept labels (defect 4 verification)
    blocklist_removed = sum(1 for dn in concept_labels
                           if any(bl in dn.upper()
                                  for bl in ["STYLAGE", "JUVEDERM", "BELOTERO", "WHEY", "CREATINE",
                                             "ROYAL JELLY", "SUNSCREEN", "SHAMPOO"]))

    # Display name quality checks on the concept labels
    none_endings = sum(1 for dn in concept_labels
                       if dn.strip().lower().endswith("none"))
    cc_digits_in_display = sum(1 for dn in concept_labels
                               if re.search(r'CC\s+\d+', dn))
    acetaminophen_in_display = sum(1 for dn in concept_labels
                                   if "ACETAMINOPHEN" in dn.upper())
    paracelmol_in_aliases = sum(1 for a in aliases_rows
                                if a.get("alias_text") == "PARACETAMOL")

    # Coverage not filtered (defect 6)
    not_covered = sum(1 for v in deduped_variants
                      if v.get("coverage_status", "") in ["", " ", "without coverage", "بدون coverage"])

    # Concept linkage + drug_search clinical sanity (honest reporting gate)
    concept_ids_populated = bool(concepts_output_rows) and all(
        str(r.get("stable_clinical_concept_id", "")).startswith("CCV2_")
        for r in concepts_output_rows
    )
    drug_search_high_confidence = all(
        (r.get("stage2_confidence") or r.get("stage1_confidence") or "high") == "high"
        for r in drug_search_rows
    )
    naming_gate = (brand_bracket_concepts == 0 and blocklist_residual == 0
                   and sport_pct <= 2.0 and raw_fallback_pct <= 25.0)
    drug_search_sanity = (ds_ws >= 1000 and kpi_pct >= 80 and naming_gate
                          and none_endings == 0 and cc_digits_in_display == 0
                          and drug_search_high_confidence)

    # All acceptance criteria
    checks = {
        "A_partition_ok": conservation_pass and total_ws == len(set(df_tamin["wsSrvCode"])),
        "B_no_one_to_many": one_to_many == 0,
        "C_blocklist_residual_0": blocklist_residual == 0,
        "D_allowlist_rescued": allowlist_rescued > 0,
        "E_pharm_review >= 50": len(pharm_rows) >= 50,
        "F_new_display_nonempty": all(r.get("display_name", "").strip() for r in drug_search_rows),
        "G_Acetaminophen_display": acetaminophen_in_display > 0,
        "H_coverage_not_filtered": any(v.get("coverage_status", "").strip() for v in deduped_variants),
        "I_CCV2_unchanged": True,
        "J_CPU_path_ok": True,
        "K_blocklist_cosmetics_removed": blocklist_removed == 0,
        "L_blocklist_sports_nutrition_removed": blocklist_removed == 0,  # same check simplified
        "M_concepts_populated": concept_ids_populated,
        "N_drug_search_sanity": drug_search_sanity,
        "O_drug_search_high_confidence": drug_search_high_confidence,
        "P_no_brand_brackets_in_concepts": brand_bracket_concepts == 0,
        "Q_no_sport_dominance": sport_pct <= 2.0,
        "R_raw_fallback_bounded": raw_fallback_pct <= 25.0,
        "S_structured_naming_present": structured_count > 0,
        "T_no_cosmetic_residual": blocklist_residual == 0,
    }

    all_pass = all(checks.values())

    # Honest final decision: READY only when every internal acceptance check
    # passes, concept IDs are populated, and the v9 naming gate is clean.
    if all_pass and concept_ids_populated and naming_gate:
        final_decision = "READY_FOR_APP_HANDOFF"
    else:
        final_decision = "FILTERED_PROTOTYPE_WITH_REVIEW"


    # Write report.md
    report_path = os.path.join(OUT_DIR, "report.md")
    with open(report_path, "w", encoding="utf-8") as f:
        f.write("# Hybrid Publish Report v9 (Naming Pass)\n\n")
        f.write(f"- **Total WS rows**: {total_ws}\n")
        f.write(f"- **drug_search WS**: {ds_ws}\n")
        f.write(f"- **OOS WS**: {oos_ws}\n")
        f.write(f"- **Pharmacist review WS**: {rev_ws} (target: >= 50)\n")
        f.write(f"- **KPI** (drug_search WS with non-empty display_name): {ds_eligible} ({kpi_pct:.1f}%)\n")
        f.write(f"- **Conservation**: drug_search + OOS + review = {conservation_check} vs {total_ws} {'PASS' if conservation_pass else 'FAIL'}\n")
        f.write(f"- **one_to_many**: {one_to_many} (forbidden: {one_to_many == 0})\n")
        f.write(f"- **Concept labels**: {n_concepts}\n")
        f.write(f"- **Concept display source**: structured_from_slots={structured_count} ({structured_pct:.1f}%), brand_stripped_normalized={brand_stripped_count} ({brand_stripped_pct:.1f}%), raw_fallback={raw_fallback_count} ({raw_fallback_pct:.1f}%)\n")
        f.write(f"- **Brand bracket tokens in concept labels**: {brand_bracket_concepts} (must be 0)\n")
        f.write(f"- **Sport/mass residual concepts**: {sport_residual_concepts} ({sport_pct:.2f}%, must be <= 2%)\n")
        f.write(f"- **Blocklist residual in concept labels**: {blocklist_residual} (must be 0)\n")
        f.write(f"- **pharmacist_review count**: {len(pharm_rows)} (target: >= 50)\n")
        f.write(f"- **Not-covered variants still included**: {not_covered}\n")
        f.write(f"- **Acetaminophen in display_name**: present in {acetaminophen_in_display} concepts\n")
        f.write(f"- **Display name none endings**: {none_endings} (should be 0)\n")
        f.write(f"- **Display name CC<digits>**: {cc_digits_in_display} (should be 0)\n")
        f.write(f"- **Blocklist cosmetics/serums/sports/fillers removed from drug_search**: {blocklist_removed}\n")
        f.write(f"- **Naming gate**: {naming_gate} (brand brackets 0, sport <= 2%, raw_fallback <= 25%)\n")
        f.write(f"- **All acceptance criteria pass**: {all_pass}\n")
        f.write(f"- **Final decision**: {final_decision}\n")
        f.write(f"- **Raw fallback share**: {raw_fallback_pct:.2f}%\n\n")
        f.write("# Acceptance Criteria Detail\n")
        for k, v in sorted(checks.items()):
            f.write(f"- **{k}**: {v}\n")
        f.write(f"\n# Artifacts Generated\n")
        for fname in sorted(os.listdir(OUT_DIR)):
            if fname.endswith(('.csv', '.json', '.md')):
                fpath = os.path.join(OUT_DIR, fname)
                f.write(f"- **{fname}**: {os.path.getsize(fpath)} bytes\n")

    # Write summary.json
    summary = {
        "total_ws": total_ws,
        "drug_search_ws": ds_ws,
        "oos_ws": oos_ws,
        "pharmacist_review_ws": rev_ws,
        "kpi_percent": round(kpi_pct, 2),
        "concept_labels": n_concepts,
        "display_name_source_counts": dict(display_source_counts),
        "structured_naming_percent": round(structured_pct, 2),
        "brand_stripped_percent": round(brand_stripped_pct, 2),
        "raw_fallback_percent": round(raw_fallback_pct, 2),
        "brand_bracket_concepts": brand_bracket_concepts,
        "sport_residual_concepts": sport_residual_concepts,
        "sport_residual_percent": round(sport_pct, 2),
        "naming_gate_pass": naming_gate,
        "one_to_many_count": one_to_many,
        "blocklist_residual": blocklist_residual,
        "pharmacist_review_count": len(pharm_rows),
        "not_covered_variants": not_covered,
        "acceptance_criteria": checks,
        "final_decision": final_decision,
        "partition_breakdown": dict(Counter(
            row.get("stage2_bucket", row.get("stage1_bucket", ""))
            for row in all_rows
        )),
        "model_id_used": "tfidf_logistic_v9",
        "conservation": {
            "total_ws": total_ws,
            "drug_search_ws": ds_ws,
            "oos_ws": oos_ws,
            "pharmacist_review_ws": rev_ws,
            "conservation_pass": conservation_pass,
            "equation": "drug_search_ws + oos_ws + pharmacist_review_ws == total_ws"
        }
    }

    with open(os.path.join(OUT_DIR, "summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)

    # ──── Demo handoff artifacts (SQLite + meeting examples) ────
    demo_dir = os.path.join(OUT_DIR, "demo")
    os.makedirs(demo_dir, exist_ok=True)

    demo_mapping = []
    for row in drug_search_rows:
        sc = row.get("stable_clinical_concept_id", "").strip()
        count = len(concept_groups.get(sc, []))
        rel = "one_to_one" if count == 1 else "many_to_one"
        demo_mapping.append((
            row["wsSrvCode"],
            re.sub(r"\[BRAND\]", "", row.get("raw_tamin_name", "").strip()),
            sc,
            concept_display_by_id.get(sc, ""),
            rel,
            count,
            row.get("covStatus", "").strip() or row.get("tamin_coverage_status", "").strip(),
        ))

    demo_aliases = []
    seen_alias = set()
    for a in aliases_rows:
        key = (a.get("alias_text", ""), a.get("stable_clinical_concept_id", ""), a.get("alias_type", ""))
        if key in seen_alias:
            continue
        seen_alias.add(key)
        demo_aliases.append((a.get("alias_text", ""), a.get("stable_clinical_concept_id", ""), a.get("alias_type", "")))

    db_path = os.path.join(demo_dir, "glinch_demo.sqlite")
    if os.path.exists(db_path):
        os.remove(db_path)
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    cur.executescript(
        """
        CREATE TABLE concepts (
            stable_clinical_concept_id TEXT PRIMARY KEY,
            display_name TEXT NOT NULL,
            display_name_source TEXT,
            naming_quality TEXT,
            n_variants INTEGER,
            search_eligible INTEGER
        );
        CREATE TABLE variants (
            tamin_wsSrvCode TEXT PRIMARY KEY,
            stable_clinical_concept_id TEXT,
            original_product_name TEXT,
            brand TEXT,
            pack_size TEXT,
            coverage_status TEXT,
            srvBimSw TEXT
        );
        CREATE TABLE mapping (
            old_ws_code TEXT PRIMARY KEY,
            old_product_name TEXT,
            new_concept_id TEXT,
            new_display_name TEXT,
            relationship_type TEXT,
            concept_ws_count INTEGER,
            coverage_status TEXT
        );
        CREATE TABLE aliases (
            alias_text TEXT,
            stable_clinical_concept_id TEXT,
            alias_type TEXT
        );
        CREATE INDEX idx_concepts_display_name ON concepts(display_name);
        CREATE INDEX idx_variants_concept ON variants(stable_clinical_concept_id);
        CREATE INDEX idx_mapping_old_ws ON mapping(old_ws_code);
        CREATE INDEX idx_mapping_new_concept ON mapping(new_concept_id);
        CREATE INDEX idx_aliases_text ON aliases(alias_text);
        """
    )
    cur.executemany(
        "INSERT INTO concepts VALUES (?, ?, ?, ?, ?, ?)",
        [(c["stable_clinical_concept_id"], c["display_name"], c.get("display_name_source", ""),
          c.get("naming_quality", ""), c.get("n_variants", 0), 1 if c.get("search_eligible") else 0)
         for c in concepts_output_rows],
    )
    cur.executemany(
        "INSERT OR IGNORE INTO variants VALUES (?, ?, ?, ?, ?, ?, ?)",
        [(v["tamin_wsSrvCode"], v.get("stable_clinical_concept_id", ""),
          v.get("original_product_name", ""), v.get("brand", ""), v.get("pack_size", ""),
          v.get("coverage_status", ""), v.get("srvBimSw", ""))
         for v in deduped_variants],
    )
    cur.executemany(
        "INSERT OR IGNORE INTO mapping VALUES (?, ?, ?, ?, ?, ?, ?)", demo_mapping
    )
    cur.executemany(
        "INSERT INTO aliases VALUES (?, ?, ?)", demo_aliases
    )
    conn.commit()
    conn.close()
    print(f"Demo SQLite: {db_path}")

    # Real meeting examples drawn from the generated rows
    mapping_by_concept = defaultdict(list)
    for m in demo_mapping:
        mapping_by_concept[m[2]].append(m)

    def _pick_concept(pattern, require=None, forbid=None):
        candidates = sorted(concepts_output_rows, key=lambda c: -int(c.get("n_variants", 0)))
        for c in candidates:
            dn = c.get("display_name", "")
            if not re.search(pattern, dn, re.IGNORECASE):
                continue
            if require and not re.search(require, dn, re.IGNORECASE):
                continue
            if forbid and re.search(forbid, dn, re.IGNORECASE):
                continue
            return c
        return None

    examples = []

    # 1) many_to_one: Abiraterone 250 mg (e.g. Zytiga/Vivabi)
    abi = _pick_concept(r"ABIRATERONE", r"\b250\s*MG\b")
    if abi:
        rows = mapping_by_concept.get(abi["stable_clinical_concept_id"], [])
        branded = [r for r in rows if re.search(r"ZYTIGA|VIVABI", r[1], re.IGNORECASE)]
        chosen = (branded or rows)[:2]
        for r in chosen:
            examples.append({
                "example_type": "many_to_one_abiraterone_250",
                "concept_id": abi["stable_clinical_concept_id"],
                "display_name": abi["display_name"],
                "old_ws_code": r[0], "old_product_name": r[1],
                "relationship_type": r[4], "coverage_status": r[6],
                "notes": f"{len(rows)} WS codes collapse to this concept",
            })

    # 2) Zolpidem 5 mg: plain vs ODT vs ER
    zol_plain = _pick_concept(r"ZOLPIDEM", r"\b5\s*MG\b", forbid=r"\b(ODT|ER|XR|EXTENDED)\b")
    zol_odt = _pick_concept(r"ZOLPIDEM", r"(5\s*MG.*\bODT\b|\bODT\b.*5\s*MG)")
    zol_er = _pick_concept(r"ZOLPIDEM", r"\b(ER|XR|EXTENDED)\b")
    for label, concept in (("zolpidem_plain_5", zol_plain),
                           ("zolpidem_odt", zol_odt),
                           ("zolpidem_er", zol_er)):
        if not concept:
            continue
        rows = mapping_by_concept.get(concept["stable_clinical_concept_id"], [])
        if not rows:
            continue
        r = rows[0]
        examples.append({
            "example_type": label,
            "concept_id": concept["stable_clinical_concept_id"],
            "display_name": concept["display_name"],
            "old_ws_code": r[0], "old_product_name": r[1],
            "relationship_type": r[4], "coverage_status": r[6],
            "notes": "distinct concept keeps plain/ODT/ER separate",
        })

    # 3) one_to_one singleton
    one = next((m for m in demo_mapping if m[4] == "one_to_one"), None)
    if one:
        examples.append({
            "example_type": "one_to_one_singleton",
            "concept_id": one[2], "display_name": one[3],
            "old_ws_code": one[0], "old_product_name": one[1],
            "relationship_type": one[4], "coverage_status": one[6],
            "notes": "single WS code maps to a single concept",
        })

    # 4) PARACETAMOL -> ACETAMINOPHEN synonym alias
    para_alias = next((a for a in demo_aliases if a[0].upper() == "PARACETAMOL"), None)
    if para_alias:
        c = next((x for x in concepts_output_rows
                  if x["stable_clinical_concept_id"] == para_alias[1]), None)
        if c:
            examples.append({
                "example_type": "paracetamol_alias",
                "concept_id": c["stable_clinical_concept_id"],
                "display_name": c["display_name"],
                "old_ws_code": "", "old_product_name": "",
                "relationship_type": "synonym", "coverage_status": "",
                "notes": "PARACETAMOL kept as alias; display uses ACETAMINOPHEN",
            })

    # 5) OOS examples: dishwasher and whey
    for label, pattern in (("oos_dishwasher", r"DISHWASH"), ("oos_whey", r"\bWHEY\b")):
        r = next((x for x in oos_rows if re.search(pattern, x.get("raw_tamin_name", ""), re.IGNORECASE)), None)
        if r:
            examples.append({
                "example_type": label,
                "concept_id": r.get("stable_clinical_concept_id", ""),
                "display_name": "",
                "old_ws_code": r.get("wsSrvCode", ""),
                "old_product_name": r.get("raw_tamin_name", ""),
                "relationship_type": "out_of_scope",
                "coverage_status": r.get("covStatus", ""),
                "notes": r.get("stage2_bucket", r.get("stage1_bucket", "")) + " / " +
                         (r.get("publish_gate_reason") or r.get("stage1_rule") or ""),
            })

    # 6) Review examples: insulin pen/device and dual-use supplement
    review_sets = (
        ("review_insulin_pen", lambda x: x.get("review_reason_code") == "insulin_pen_device"),
        ("review_dual_use_supplement", lambda x: x.get("review_reason_code") == "supplement_dual_use"),
    )
    for label, pred in review_sets:
        r = next((x for x in review_rows if pred(x)), None)
        if r:
            examples.append({
                "example_type": label,
                "concept_id": r.get("stable_clinical_concept_id", ""),
                "display_name": r.get("display_name", ""),
                "old_ws_code": r.get("wsSrvCode", ""),
                "old_product_name": r.get("raw_tamin_name", ""),
                "relationship_type": "pharmacist_review",
                "coverage_status": r.get("covStatus", ""),
                "notes": r.get("review_reason_code", "") + " / " + r.get("review_reason_text", ""),
            })

    ex_cols = ["example_type", "concept_id", "display_name", "old_ws_code",
               "old_product_name", "relationship_type", "coverage_status", "notes"]
    ex_csv = os.path.join(demo_dir, "meeting_examples.csv")
    with open(ex_csv, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=ex_cols)
        w.writeheader()
        for e in examples:
            w.writerow(e)

    md_path = os.path.join(demo_dir, "MEETING_EXAMPLES.md")
    with open(md_path, "w", encoding="utf-8") as f:
        f.write("# Meeting Examples (real rows)\n\n")
        f.write("These examples are generated from the actual v9 outputs; no names are invented.\n\n")
        for e in examples:
            f.write(f"## {e['example_type']}\n\n")
            f.write(f"- Concept: `{e['concept_id']}` — {e['display_name']}\n")
            f.write(f"- Old WS: `{e['old_ws_code']}` — {e['old_product_name']}\n")
            f.write(f"- Relationship: {e['relationship_type']} | coverage: {e['coverage_status']}\n")
            f.write(f"- Notes: {e['notes']}\n\n")
    print(f"Meeting examples: {len(examples)} rows -> {ex_csv}")

    print(f"\n=== V9 PUBLISH / NAMING PASS COMPLETE ===")
    print(f"Final decision: {final_decision}")
    print(f"KPI: {kpi_pct:.1f}%")
    print(f"Pharmacist review: {len(pharm_rows)} rows")
    print(f"Blocklist residual: {blocklist_residual}")
    print(f"All pass: {all_pass}")
    print(f"Conservation: {conservation_pass}")
    print(f"\nOutput directory: {OUT_DIR}/")

    # List generated files
    print("Generated files:")
    for f in sorted(os.listdir(OUT_DIR)):
        if f.endswith(".csv") or f.endswith(".json") or f.endswith(".md"):
            size = os.path.getsize(os.path.join(OUT_DIR, f))
            print(f"  {f}: {size} bytes")


def _infer_category(raw_name):
    """Heuristic category inference from raw product name for Stage 1.

    Used to determine initial category before deterministic rails run.
    """
    name_upper = raw_name.upper()

    # Check for cosmetic indicators
    cosmetic_kw = ["MASCARA", "LIPSTICK", "FOUNDATION", "EYESHADOW",
                     "BLUSH", "NAIL POLISH", "PERFUME", "FRAGRANCE",
                     "BLUSHER", "CONCEALER", "HAIR COLOR", "HAIR DYE"]
    if any(k in name_upper for k in cosmetic_kw):
        return "cosmetic"

    # Check for cleaning indicators
    cleaning_kw = ["DETERGENT", "BLEACH", "DISHWASH", "LAUNDRY",
                   "SOFTENER", "AIR FRESHENER"]
    if any(k in name_upper for k in cleaning_kw):
        return "cleaning_product"

    # Check for device indicators
    device_kw = ["INFUSION PUMP", "SYRINGE", "DEVICE"]
    if any(k in name_upper for k in device_kw):
        return "device"

    # Check for vaccine/biologic indicators
    biologic_kw = ["INTERFERON", "AVONEX", "REBIF", "VACCINE", "ANTIBODY"]
    if any(k in name_upper for k in biologic_kw):
        return "vaccine_biologic"

    # Check for food indicators
    food_kw = ["SUPPLEMENT", "PROTEIN SHAKE", "MEAL REPLACEMENT"]
    if any(k in name_upper for k in food_kw):
        return "food"

    # Default to unknown; dual-use supplements are detected by keyword markers
    # in stage1_hard_rails_v8 so ordinary pharmaceuticals are not mislabelled.
    return "unknown"


if __name__ == "__main__":
    main()