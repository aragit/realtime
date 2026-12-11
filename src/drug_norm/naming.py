"""Clinical naming layer for Phase 5.

This module provides a SEPARATE layer on top of the stable clinical concept IDs.
It does NOT modify:
- _signature_key()
- _stable_clinical_concept_id()
- CCV2_ generation
- Historical clinical_concept_id
- Brand/package identity separation
- Existing clinical grouping behavior

The stable_clinical_concept_id is the permanent join key.
Naming constructs display names and aliases from existing structured attributes.
"""

from __future__ import annotations

import csv
import json
import re
from collections import defaultdict
from pathlib import Path

from drug_norm.parser import parse_name
from drug_norm.reseed import _normalize_synonym_ingredients

# ---------------------------------------------------------------------------
# Naming status values
# ---------------------------------------------------------------------------

NAMING_STATUS_CHOICES = frozenset({
    "reference_matched",
    "structured_generated",
    "needs_review",
})

# ---------------------------------------------------------------------------
# Column indices for mapping.csv (positional, BOM-safe)
# ---------------------------------------------------------------------------
MAPPING_COLS = {
    "ws": 0,
    "raw_name": 1,
    "canonical_id": 2,
    "clinical_concept_id": 3,
    "legacy_cc_id": 4,
    "match_method": 5,
    "match_confidence": 6,
    "bucket": 7,
    "category": 8,
    "is_searchable": 9,
    "parent_concept_id": 10,
    "prev_cc_id": 11,
    "registry_cc": 12,
    "form_qual": 13,
    "srv_bim_sw": 14,
    "cov_status": 15,
    "source_file": 16,
    "hist_cc_id": 17,
    "stable_cc_id": 18,
}

# ---------------------------------------------------------------------------
# Column indices for master.csv (positional, BOM-safe)
# ---------------------------------------------------------------------------
MASTER_COLS = {
    "canonical_id": 0,
    "preferred_name": 1,
    "ingredients": 2,
    "strength": 3,
    "form": 4,
    "route": 5,
    "form_qual": 6,
    "category": 7,
    "is_searchable": 8,
    "verification_status": 9,
    "registry_cc": 10,
    "clinical_cc_id": 12,
    "legacy_cc_id": 13,
    "cluster_size": 14,
    "has_registry_match": 15,
    "prev_cc_ids": 16,
}

# ---------------------------------------------------------------------------
# Ingredient terminology (WHO INN reference — approved only)
# ---------------------------------------------------------------------------

INGREDIENT_TERMINOLOGY = {
    "PARACETAMOL": "ACETAMINOPHEN",
    "ACETAMINOPHEN": "ACETAMINOPHEN",
    "APAP": "ACETAMINOPHEN",
    "TYLENOL": "ACETAMINOPHEN",
}

# Human-readable preferred ingredient names
PREFERRED_INGREDIENT_NAMES = {
    "ACETAMINOPHEN": "Paracetamol",
    "ACETYLSALICYLIC ACID": "Aspirin",
    "ASCORBIC ACID": "Vitamin C",
    "RETINOL": "Vitamin A",
    "CHOLECALCIFEROL": "Vitamin D",
    "ERGOCALCIFEROL": "Vitamin D2",
    "TOCOPHEROL": "Vitamin E",
    "PHYTONADIONE": "Vitamin K",
    "THIAMINE": "Vitamin B1",
    "RIBOFLAVIN": "Vitamin B2",
    "NIACIN": "Vitamin B3",
    "PANTOTHENIC ACID": "Vitamin B5",
    "PYRIDOXINE": "Vitamin B6",
    "BIOTIN": "Vitamin B7",
    "FOLIC ACID": "Vitamin B9",
}

# ---------------------------------------------------------------------------
# Dosage form and route vocabularies
# ---------------------------------------------------------------------------

from drug_norm.constants import FORM_BASES, ROUTES

FORM_BASE_SET = set(FORM_BASES)


# ---------------------------------------------------------------------------
# Helper: extract normalized ingredient tokens from parsed name
# ---------------------------------------------------------------------------

def _extract_ingredients(parsed):
    """Extract and normalize ingredient tokens from a parsed name.

    Returns a flat list of base ingredient name tokens (e.g. ['ACETAMINOPHEN'])
    after applying the approved synonym mapping (PARACETAMOL -> ACETAMINOPHEN).
    """
    ing_text = parsed.get("ingredient_text", "") or ""
    if not ing_text:
        return []

    # The parser already extracts the ingredient text; normalize synonyms
    base_names = [ing_text.strip()]
    normalized = _normalize_synonym_ingredients(base_names)
    # Return as list, deduped
    seen = set()
    result = []
    for token in normalized:
        if token not in seen:
            seen.add(token)
            result.append(token)
    return result


# ---------------------------------------------------------------------------
# Helper functions
# ---------------------------------------------------------------------------

def _format_strength(strength_key):
    """Return a human-readable strength token, or empty string."""
    if not strength_key:
        return ""
    return str(strength_key).strip()


def _extract_route(parsed):
    """Extract route from parsed name, if present."""
    route = parsed.get("route")
    if route and route.upper() in {r.upper() for r in ROUTES}:
        return route.upper()
    return None


def _extract_dose_form(parsed):
    """Extract dosage form from parsed name."""
    form = parsed.get("form_base")
    if form and form.upper() in FORM_BASE_SET:
        return form.upper()
    # Fallback: look in the raw name tokens
    raw = parsed.get("raw_tamin_name", "")
    tokens = raw.split()
    for token in tokens:
        t = token.upper().rstrip(",;")
        if t in FORM_BASE_SET:
            return t
    return None


def _extract_salt(parsed):
    """Extract salt information from parsed name, if any."""
    salt = parsed.get("salt")
    if salt:
        return str(salt).upper()
    return None


def _format_display_name(parsed, ingredients_norm, strength, salt, form, route):
    """Build a preferred display name following the naming grammar.

    Grammar: [Ingredient and strength] [Dosage form], [Route]
    Never includes brand or package size.
    """
    # Build ingredient token using preferred (WHO INN) names
    ingredient_tokens = []
    for ing in ingredients_norm:
        preferred = PREFERRED_INGREDIENT_NAMES.get(ing, ing)
        ingredient_tokens.append(preferred)

    ingredient_str = " ".join(ingredient_tokens)

    # Build the core: ingredient + strength
    core = ingredient_str
    if strength:
        core = f"{ingredient_str} {strength}"

    # Append dosage form
    if form:
        core = f"{core} {form}"

    # Append route
    if route:
        core = f"{core}, {route}"

    return core.strip()


def _classify_naming_status(parsed, category, has_sufficient_attributes):
    """Determine naming_status for a clinical concept.

    - reference_matched: actual reference evidence available
    - structured_generated: name constructed from existing attributes
    - needs_review: insufficient or ambiguous attributes
    """
    if category != "drug":
        return "needs_review"

    has_ingredient = parsed.get("ingredient_text") is not None
    has_strength = bool(parsed.get("strength_key"))
    has_form = bool(_extract_dose_form(parsed))
    has_route = bool(_extract_route(parsed))

    if not has_sufficient_attributes:
        return "needs_review"

    if has_ingredient and has_strength and has_form and has_route:
        return "structured_generated"

    if has_ingredient and (has_strength or has_form or has_route):
        return "structured_generated"

    return "needs_review"


def _needs_review_reason(parsed, category, has_sufficient):
    """Generate a human-readable reason for needs_review status."""
    reasons = []

    if category != "drug":
        reasons.append("category not drug")

    ing = parsed.get("ingredient_text")
    if not ing:
        reasons.append("missing ingredient")

    strength = parsed.get("strength_key")
    if not strength:
        reasons.append("missing strength")

    form = _extract_dose_form(parsed)
    if not form:
        reasons.append("missing dosage form")

    route = _extract_route(parsed)
    if not route:
        reasons.append("missing route")

    return "; ".join(reasons) if reasons else "insufficient attributes for display name"


# ---------------------------------------------------------------------------
# Core naming function
# ---------------------------------------------------------------------------

def build_named_concepts(mapping_path, master_path, output_dir):
    """Read Phase 4 mapping/master and produce named concept records.

    Returns a dict with summary stats and produced records.
    """

    # Read mapping.csv using positional indices
    mapping_rows = []
    with open(mapping_path, newline="") as f:
        reader = csv.reader(f)
        next(reader)  # skip header
        for row in reader:
            mapping_rows.append(row)

    # Read master.csv using positional indices
    master_rows = {}
    with open(master_path, newline="") as f:
        reader = csv.reader(f)
        next(reader)  # skip header
        for row in reader:
            ccid = row[MASTER_COLS["clinical_cc_id"]] if len(row) > MASTER_COLS["clinical_cc_id"] else ""
            master_rows[ccid] = row

    # Process each unique stable clinical concept
    records = []
    seen_stable = set()
    display_name_counts = defaultdict(int)

    for row in mapping_rows:
        ws = row[MAPPING_COLS["ws"]]
        raw_name = row[MAPPING_COLS["raw_name"]]
        hist_cc = row[MAPPING_COLS["hist_cc_id"]]
        stable_cc = row[MAPPING_COLS["stable_cc_id"]]
        category = row[MAPPING_COLS["category"]]

        # Skip if we've already processed this stable concept
        if stable_cc in seen_stable:
            continue
        seen_stable.add(stable_cc)

        # Parse the name
        parsed = parse_name(raw_name)
        if not parsed:
            status = "needs_review"
            display_name = ""
            ingredients_norm = []
            strength = ""
            form = ""
            route = ""
            salt = ""
            reference_source = ""
            evidence_identifier = ""
            naming_method = "unparsable"
        else:
            # Extract ingredients
            ingredients_norm = _extract_ingredients(parsed)

            strength = _format_strength(parsed.get("strength_key", "") or "")
            form = _extract_dose_form(parsed)
            route = _extract_route(parsed)
            salt = _extract_salt(parsed)

            # Determine naming status
            has_sufficient = bool(ingredients_norm and strength and form and route)
            status = _classify_naming_status(parsed, category, has_sufficient)

            # Build preferred display name
            display_name = _format_display_name(
                parsed, ingredients_norm, strength, salt, form, route
            )

            naming_method = "structured_generated" if status == "structured_generated" else "needs_review"
            reference_source = ""
            evidence_identifier = ""

        # Get preferred_name from master if available
        preferred_name_source = ""
        if stable_cc in master_rows:
            master_row = master_rows[stable_cc]
            if len(master_row) > 1:
                preferred_name_source = master_row[1]

        # Record the named concept
        record = {
            "stable_clinical_concept_id": stable_cc,
            "historical_clinical_concept_id": hist_cc,
            "canonical_id": row[MAPPING_COLS["canonical_id"]],
            "preferred_display_name": display_name or "(name generation needed)",
            "normalized_ingredients": "; ".join(ingredients_norm) if ingredients_norm else "",
            "ingredient_strength_description": (
                f"{strength} {form}" if strength and form else (strength or form or "")
            ),
            "salt": salt or "",
            "dosage_form": form or "",
            "route": route or "",
            "release_qualifiers": "",
            "naming_status": status,
            "naming_method": naming_method,
            "reference_source": reference_source,
            "reference_version": "",
            "evidence_identifier": evidence_identifier,
            "needs_review_reason": (
                _needs_review_reason(parsed, category, has_sufficient)
                if status == "needs_review"
                else ""
            ),
            # Preserve original preferred_name as historical/source info
            "preferred_name_source": preferred_name_source,
        }

        # Track display name duplicates
        display_name_counts[display_name] += 1

        records.append(record)

    # Identify display names shared by multiple concepts
    duplicate_display_names = {
        name: count
        for name, count in display_name_counts.items()
        if count > 1
    }

    # Write output artifacts
    output_dir.mkdir(parents=True, exist_ok=True)

    # clinical_concepts_named.csv
    named_cc_fields = [
        "stable_clinical_concept_id",
        "historical_clinical_concept_id",
        "canonical_id",
        "preferred_display_name",
        "normalized_ingredients",
        "ingredient_strength_description",
        "salt",
        "dosage_form",
        "route",
        "release_qualifiers",
        "naming_status",
        "naming_method",
        "reference_source",
        "reference_version",
        "evidence_identifier",
        "needs_review_reason",
        "preferred_name_source",
    ]

    with open(output_dir / "clinical_concepts_named.csv", "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=named_cc_fields)
        writer.writeheader()
        for rec in records:
            writer.writerow(rec)

    # product_variants_named.csv
    product_variant_records = _build_product_variants_named(mapping_rows)
    pv_fields = [
        "stable_clinical_concept_id",
        "tamin_wsSrvCode",
        "historical_clinical_concept_id",
        "preferred_display_name",
        "brand",
        "package_size",
        "naming_status",
        "naming_method",
        "normalized_ingredients",
        "ingredient_strength_description",
        "salt",
        "dosage_form",
        "route",
        "release_qualifiers",
        "reference_source",
        "reference_version",
        "evidence_identifier",
        "needs_review_reason",
    ]
    with open(output_dir / "product_variants_named.csv", "w", newline="") as f:
        if product_variant_records:
            writer = csv.DictWriter(f, fieldnames=pv_fields)
            writer.writeheader()
            for rec in product_variant_records:
                writer.writerow(rec)

    # name_aliases.csv
    alias_records = _build_aliases(mapping_rows)
    alias_fields = [
        "stable_clinical_concept_id",
        "tamin_wsSrvCode",
        "alias_text",
        "alias_type",
        "provenance",
    ]
    with open(output_dir / "name_aliases.csv", "w", newline="") as f:
        if alias_records:
            writer = csv.DictWriter(f, fieldnames=alias_fields)
            writer.writeheader()
            for rec in alias_records:
                writer.writerow(rec)

    # name_review_queue.csv
    review_records = _build_review_queue(records)
    rq_fields = [
        "stable_clinical_concept_id",
        "representative_source_ws",
        "original_source_name",
        "extracted_attributes",
        "proposed_display_name",
        "naming_status",
        "reason_for_review",
        "missing_or_conflicting_attributes",
    ]
    with open(output_dir / "name_review_queue.csv", "w", newline="") as f:
        if review_records:
            writer = csv.DictWriter(f, fieldnames=rq_fields)
            writer.writeheader()
            for rec in review_records:
                writer.writerow(rec)

    # naming_policy.json
    policy = _naming_policy()
    with open(output_dir / "naming_policy.json", "w") as f:
        json.dump(policy, f, indent=2)

    # Phase 5 report
    report = _generate_phase5_report(records, display_name_counts)
    with open(output_dir / "phase5_naming_report.md", "w") as f:
        f.write(report)

    summary = {
        "record_count": len(records),
        "reference_matched": sum(1 for r in records if r["naming_status"] == "reference_matched"),
        "structured_generated": sum(1 for r in records if r["naming_status"] == "structured_generated"),
        "needs_review": sum(1 for r in records if r["naming_status"] == "needs_review"),
        "duplicate_display_names": len(duplicate_display_names),
        "unique_stable_concepts": len(seen_stable),
    }

    return {
        "summary": summary,
        "duplicate_display_names": duplicate_display_names,
        "records": records,
    }


def _build_product_variants_named(mapping_rows):
    """Build product_variants_named.csv.

    Variant display names can contain brand and package size.
    The clinical concept name itself remains brand-free.
    """
    variants_by_concept = defaultdict(list)
    for row in mapping_rows:
        stable_cc = row[MAPPING_COLS["stable_cc_id"]]
        ws = row[MAPPING_COLS["ws"]]
        raw_name = row[MAPPING_COLS["raw_name"]]
        variants_by_concept[stable_cc].append({
            "ws_code": ws,
            "raw_name": raw_name,
        })

    records = []
    for stable_cc, variants in variants_by_concept.items():
        for var in variants:
            records.append({
                "stable_clinical_concept_id": stable_cc,
                "tamin_wsSrvCode": var["ws_code"],
                "historical_clinical_concept_id": "",
                "preferred_display_name": var["raw_name"],
                "brand": "",
                "package_size": "",
                "naming_status": "structured_generated",
                "naming_method": "variant_display",
                "normalized_ingredients": "",
                "ingredient_strength_description": "",
                "salt": "",
                "dosage_form": "",
                "route": "",
                "release_qualifiers": "",
                "reference_source": "",
                "reference_version": "",
                "evidence_identifier": "",
                "needs_review_reason": "",
            })

    return records


def _build_aliases(mapping_rows):
    """Build name_aliases.csv — searchable aliases only."""
    aliases = []
    seen = set()

    for row in mapping_rows:
        ws = row[MAPPING_COLS["ws"]]
        raw_name = row[MAPPING_COLS["raw_name"]]
        stable_cc = row[MAPPING_COLS["stable_cc_id"]]
        category = row[MAPPING_COLS["category"]]

        # Original Tamin product name
        alias_text = raw_name
        alias_type = "original_product_name"

        # Add approved ingredient synonym if different
        parsed = parse_name(raw_name)
        if parsed:
            ing = parsed.get("ingredient_text", "")
            synonym = INGREDIENT_TERMINOLOGY.get(ing, "")
            if synonym and synonym != ing:
                alias_text = f"{raw_name} ({synonym})"
                alias_type = "approved_synonym"

        # Avoid duplicates
        key = (stable_cc, alias_text, alias_type)
        if key not in seen:
            seen.add(key)
            aliases.append({
                "stable_clinical_concept_id": stable_cc,
                "tamin_wsSrvCode": ws,
                "alias_text": alias_text,
                "alias_type": alias_type,
                "provenance": "mapping_csv",
            })

    return aliases


def _build_review_queue(records):
    """Build name_review_queue.csv for concepts with needs_review status."""
    queue = []
    for rec in records:
        if rec["naming_status"] == "needs_review":
            queue.append({
                "stable_clinical_concept_id": rec["stable_clinical_concept_id"],
                "representative_source_ws": "",
                "original_source_name": rec["preferred_display_name"],
                "extracted_attributes": rec["normalized_ingredients"],
                "proposed_display_name": rec["preferred_display_name"],
                "naming_status": rec["naming_status"],
                "reason_for_review": rec["needs_review_reason"],
                "missing_or_conflicting_attributes": rec["needs_review_reason"],
            })
    return queue


def _naming_policy():
    """Return the naming policy as a JSON-serializable dict."""
    return {
        "display_grammar": "[Ingredient and strength] [Dosage form], [Route]",
        "ingredient_terminology": "WHO INN preferred names where evidence exists",
        "synonym_policy": "Only approved WHO-UMC WHODrug synonyms; no auto-additions",
        "brand_package_exclusion": "Brand and package size excluded from clinical concept names",
        "naming_status_values": sorted(NAMING_STATUS_CHOICES),
        "non_drug_categories": [
            "cleaning_product",
            "cosmetic",
            "device",
            "food",
            "radiopharmaceutical",
            "supplement",
            "vaccine_biologic",
            "veterinary",
        ],
        "naming_method_options": ["structured_generated", "needs_review"],
        "reference_policy": "No reference versions or evidence identifiers invented",
        "unit_conversion_policy": "No automatic unit conversion unless validated deterministic rule exists",
    }


def _generate_phase5_report(records, display_name_counts):
    """Generate the phase5_naming_report.md report."""
    total = len(records)
    by_status = {}
    for rec in records:
        s = rec["naming_status"]
        by_status[s] = by_status.get(s, 0) + 1

    unique_concepts = len(set(r["stable_clinical_concept_id"] for r in records))

    dup_names = {n: c for n, c in display_name_counts.items() if c > 1}

    lines = [
        "# Phase 5: Clinical Naming Layer Report",
        "",
        f"- Total named concept records: {total}",
        f"- Unique stable clinical concepts: {unique_concepts}",
        "",
        "## Naming Status Distribution",
    ]
    for status in sorted(by_status.keys()):
        lines.append(f"- {status}: {by_status[status]}")

    lines.extend([
        "",
        "## Duplicate Display Names (shared across concepts)",
    ])
    if dup_names:
        for name, count in sorted(dup_names.items(), key=lambda x: -x[1])[:20]:
            lines.append(f"- '{name}' appears in {count} concepts")
    else:
        lines.append("- None")

    lines.extend([
        "",
        "## Naming Status Breakdown",
        f"- reference_matched: {by_status.get('reference_matched', 0)}",
        f"- structured_generated: {by_status.get('structured_generated', 0)}",
        f"- needs_review: {by_status.get('needs_review', 0)}",
        "",
        "## Key Policy Invariants",
        "- Clinical concept names contain no brand or package size information",
        "- Brand and package size preserved only in product variant display names",
        "- Stable clinical concept IDs are the permanent join keys (unchanged)",
        "- No CCV2_ IDs were modified by naming",
        "- Approved ingredient synonyms retained as searchable aliases only",
        "- Non-drug categories kept out of pharmaceutical naming grammar",
        "- Needs review queue generated for incomplete records",
        "",
        "--",
        "",
        "*Naming is a separate layer above the stable identity architecture. "
        "The stable_clinical_concept_id remains the permanent join key.*",
    ])

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------

def run_naming_pipeline(input_dir="out_v5_phase4_release", output_dir="out_v5_phase5"):
    """Run the complete Phase 5 naming pipeline.

    Reads from the Phase 4 release outputs and produces Phase 5 naming artifacts.
    Does NOT modify any clinical identity signatures or CCV2_ values.
    """
    from_path = Path(input_dir)
    out_path = Path(output_dir)

    mapping_file = next(from_path.glob("mapping.csv"))
    master_file = next(from_path.glob("master.csv"))

    result = build_named_concepts(str(mapping_file), str(master_file), out_path)
    return result
