# Review Request: Pharmaceutical Doctor-Search Catalogue (Phase 5.2-DOC-2)

## Project
Pharmaceutical Product Normalization and Clinical Identity Resolution.

## Total Source Population
59,368 WS product records.

## Reported Scope
- 36,811 drug product records.
- 22,557 non-drug OOS (out-of-scope) records.

## Latest Export — Actual Counts

| Status | WS records | CCV2 concepts |
|---|---:|---:|
| CLEAN_RESOLVED | 14,958 | 4,014 |
| PHARMACIST_REVIEW | 21,612 | 16,601 |
| NOT_RESOLVED | 241 | 86 |
| **TOTAL** | **36,811** | **20,701** |

## Discrepancy from Previous KPI Estimates

The CLEAN_RESOLVED and NOT_RESOLVED counts differ from earlier KPI figures due to the application of concept-level precedence rules (`CLEAN_RESOLVED > NOT_RESOLVED`) to 30 clinical concepts that had WS records in both categories. This reclassification moved 56 WS records from NOT_RESOLVED to CLEAN_RESOLVED.

**Previous KPI estimates:**
- CLEAN_RESOLVED: 14,902 WS / 3,984 concepts
- PHARMACIST_REVIEW: 21,612 WS / 16,601 concepts
- NOT_RESOLVED: 297 WS / 116 concepts

**Actual exported counts:**
- CLEAN_RESOLVED: 14,958 WS / 4,014 concepts (+56 WS, +30 concepts)
- PHARMACIST_REVIEW: 21,612 WS / 16,601 concepts (unchanged)
- NOT_RESOLVED: 241 WS / 86 concepts (-56 WS, -30 concepts)

This classification decision must be independently assessed, not automatically accepted.

## Critical Review Purpose

The purpose is to determine whether these files constitute a genuinely usable doctor-facing clinical search catalogue.

**Do not equate:**
- Successful CSV generation with successful normalization.
- Correct row counts with correct clinical data.
- `CLEAN_RESOLVED` status with a usable clinical name.
- Stable identifier reproducibility with semantic clinical identity correctness.
- A proposed name with a pharmacist-verified name.

## Known Concerns Requiring Verification

These allegations are raised from independent inspection against the actual files. Verify or refute each one:

1. `preferred_name` and `display_name` may be empty in CLEAN records.
2. Structured ingredient, strength, form and route fields may be empty.
3. `structured_generated` may not correspond to actual populated structured fields.
4. PHARMACIST_REVIEW reasons may be dominated by a generic `needs_review` flag.
5. NOT_RESOLVED records may have complete original product names but lack materialized normalized names.
6. Some WS product variants may inherit clean concept status without independently passing product-level validation.
7. Combination ingredient-strength associations have previously been affected by alphabetical sorting.

These are allegations to verify against the actual files, not assumptions.

## Review Request

Evaluate the complete files, not merely a handful of sample rows.

### A. CLEAN_RESOLVED

Calculate across all 14,958 WS rows:
- Empty preferred_name count.
- Empty display_name count.
- Empty normalized_ingredients count.
- Empty strength count.
- Empty pharmaceutical_form count.
- Empty route count.
- Rows with usable doctor-facing search labels.
- Rows with only raw original_product_name.
- Rows with malformed or incomplete clinical names.
- Rows with questionable component-strength associations.

Calculate the same metrics at the 4,014 concept level.

**How many of the 14,958 WS rows are genuinely ready for doctor-facing search?**

### B. PHARMACIST_REVIEW

Analyze:
- Distribution of actual review reasons.
- Frequency of generic `needs_review`.
- Missing supporting evidence.
- Whether individual review cases are actionable.
- Whether review cases can be separated into distinct categories.

Suggest a useful pharmacist worklist taxonomy.

### C. NOT_RESOLVED

Inspect:
- Original product names.
- Existing CCV2 identifiers.
- Missing normalized attributes.
- Actual failure reasons.
- Whether some products could be resolved using already available structured or historical information.

Do not invent normalized names.

### D. CONCEPT AND VARIANT INTEGRITY

Verify:
- All WS records map to the appropriate CCV2 concept.
- Product variants are preserved.
- Brand and package information remain separate from clinical identity.
- Concepts shared across different product statuses are examined.
- No unresolved variant is silently presented as a verified variant.

### E. PHARMACEUTICAL IDENTITY

Inspect combination products, particularly:
- Ingredient extraction.
- Ingredient-strength correspondence.
- Salt association.
- Strength basis.
- Pharmaceutical form.
- Route.

Distinguish source evidence from algorithmic assumptions.

### F. FINAL INDEPENDENT VERDICT

Provide:
1. Doctor-search-ready concept count.
2. Doctor-search-ready WS product variant count.
3. CLEAN records requiring rejection.
4. Review cases with actionable reasons.
5. Unresolved records with inadequate failure explanations.
6. Critical clinical identity defects.
7. Exact examples identified by WS code and CCV2 identifier.
8. Minimal corrective actions needed.

**Require explicit evidence and exact affected-record references.**

The reviewer must be free to conclude that the current catalogue is not suitable for doctor use.

## File Inventory

### Catalogue (generated export)
- `doctor_search_CLEAN_RESOLVED.csv` — 14,958 WS records, 3,998,591 bytes
- `doctor_search_PHARMACIST_REVIEW.csv` — 21,612 WS records, 7,474,889 bytes
- `doctor_search_NOT_RESOLVED.csv` — 241 WS records, 60,954 bytes

### Supporting Evidence (existing artifacts, unchanged)
- `drug_scope_reconciliation.csv` — drug classification reconciliation
- `drug_resolution_reconciliation.csv` — concept bucket assignments
- `multi_ingredient_drug_reconciliation.csv` — multi-ingredient impact analysis
- `kpi_reconciliation_report.md` — KPI reconciliation report
- `kpi_reconciliation_summary.json` — KPI reconciliation summary
- `drug_resolution_by_ws.csv` — WS-level resolution metrics
- `drug_resolution_by_concept.csv` — concept-level resolution metrics
- `drug_resolution_kpi_report.md` — KPI report
- `drug_resolution_kpi_summary.json` — KPI summary
- `clinical_concepts_named.csv` — Phase 5 named clinical concepts
- `product_variants_named.csv` — Phase 5 named product variants
- `name_review_queue.csv` — Phase 5 name review queue

### Packaging
- Files copied without alteration from original locations.
- SHA-256 checksums verified against source files.
- No source data transformations performed during packaging.
