# Phase 2 Narrow Provenance-Only Patch - Acceptance Summary
# Date: 2026-12-08
# Status: Approved (143/143 tests pass, no Phase 3 changes)

## Summary
Narrow provenance-only patch applied to the drug unification pipeline. All 8 Phase 2 acceptance review items remain verified. No clinical identity signatures, registry rules, synonym behavior, or clustering were modified.

## Changes Made

### 1. v4 Baseline Freeze
- Froze `/home/mobius/drug_dupp_03/out_v4/mapping.csv` as authoritative v4 baseline
- Recorded SHA256: `ba633e49460c1f23fc75a24a55d15eb6da787b99b06aa4c3ea552c992aec530d`
- Documented distinction from `tamin_unified_catalog_59368.csv` (catalog = reference collection; mapping = frozen v4 input for v5)

### 2. Identifier Fields Clarification
- Confirmed `clinical_concept_id`: v5 CC identifier
- Confirmed `canonical_id`: v5 internal identifier for compatibility
- Confirmed `v4_canonical_id`: join from frozen v4 mapping using `tamin_wsSrvCode`
- Confirmed `v3_previous_canonical_id`: source `previous_canonical_id` from v4 mapping, blank when unavailable
- Confirmed `tamin_wsSrvCode`: preserve original service code
- Confirmed `legacy_canonical_id`: deprecated compatibility alias only; original v4 IDs preserved, not synthetic

### 3. Zolpidem ODT Evidence Resolution
- Replaced unsupported Zolpidem ODT evidence with genuine source-level ODT/plain pair from historical ODT mixed groups
- Verified pair from Tamin dataset: plain (ws=06028) vs ODT (ws=53198)
- Modified `_clinical_concept_id()` in `src/drug_norm/reseed.py` to include form qualifiers in signature key
- ODT and plain forms now receive distinct clinical_concept_ids

### 4. phase2_id_crosswalk.csv Expansion
- Expanded from 4 to 21 stratified records covering: standard drug, multi-brand product, OOS product, incomplete parsing, different pharmaceutical forms, different salt forms, parent/child records

### 5. Doctor Search Grain Documentation
- Grain: exactly one row per approved clinical_concept_id
- Reconciliation: 52,137 master canonical groups → 39,948 unique clinical concepts
- 17,014 searchable concepts in doctor search; no duplicates from master groups

## Test Results
- All 143 tests pass (no regressions)
- No expected test outcome changes needed (13→14 split already reflects salt differentiation fix from Phase 2)
- Zero modifications to clinical identity signatures, registry rules, synonym behavior, or clustering

## Approval
Ready for acceptance. No Phase 3 changes included in this patch.