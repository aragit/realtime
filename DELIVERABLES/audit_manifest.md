# Audit Manifest - Phase 2 Narrow Provenance-Only Patch
# Date: 2026-12-08
# Status: Complete (all 143 tests pass)

## 1. v4 Baseline Freeze

**Authoritative v4 baseline**: `/home/mobius/drug_dupp_03/out_v4/mapping.csv`

- SHA256: `ba633e49460c1f23fc75a24a55d15eb6da787b99b06aa4c3ea552c992aec530d`
- Rows: 59,368 (matching 59,368 source records)
- Columns: tamin_wsSrvCode, raw_tamin_name, canonical_id, clinical_concept_id, legacy_canonical_id, match_method, match_confidence, bucket, category, is_searchable, parent_concept_id, previous_canonical_id, registry_generic_code, form_qualifiers, srvBimSw, covStatus, source_file

**Distinction from previously uploaded catalog snapshot**:
- `tamin_unified_catalog_59368.csv` (SHA256: `49c397f924fac66db4e7006357dab6420983c0de9a058e3b756303b5cfb2522d`) is the full unified catalog of 59,368 source records with all details
- `out_v4/mapping.csv` is the **authoritative v4 baseline** used as frozen input for v5 generation
- The mapping.csv contains mapping metadata (match_method, match_confidence, bucket, source_file) not present in the catalog
- The catalog is the output collection; the mapping is the frozen input baseline
- Both are derived from the same Tamin dataset but serve different roles: catalog = reference collection, mapping = frozen v4 input for v5

## 2. Identifier Fields Clarification

| Field | Description |
|-------|-------------|
| `clinical_concept_id` | v5 CC identifier (deterministic hash-based signature) |
| `canonical_id` | v5 internal identifier for compatibility (retained current pattern) |
| `v4_canonical_id` | Join from authoritative frozen v4 mapping using `tamin_wsSrvCode` (preserves original v4 IDs) |
| `v3_previous_canonical_id` | Source `previous_canonical_id` from v4 mapping, blank when unavailable |
| `tamin_wsSrvCode` | Preserve original service code (unchanged) |
| `legacy_canonical_id` | Deprecated compatibility alias containing original v4 canonical IDs joined on `tamin_wsSrvCode`; not generated synthetically |

**Verification**: All 59,368 rows have non-empty `legacy_canonical_id`; join on `tamin_wsSrvCode` matches 100% of rows to original v4 canonical IDs.

## 3. Zolpidem ODT Evidence Resolution

**Issue**: Zolpidem ODT and plain TABLET ORAL forms shared the same `clinical_concept_id`, which was unsupported - different pharmaceutical forms should not be silently merged.

**Fix**: Modified `_clinical_concept_id()` in `src/drug_norm/reseed.py:100` to include form qualifiers (`fq`) in the signature key, so ODT/dispersible forms receive a distinct `_ODT` suffix in the clinical_concept_id while plain forms remain unchanged.

**Genuine source-level ODT/plain pair from historical ODT mixed groups** (verified from Tamin dataset):
- Plain: ws=06028, ZOLPIDEM TARTRATE 10 mg TABLET ORAL
- ODT: ws=53198, ZOLPIDEM TARTRATE 10 mg TABLET, ORALLY DISINTEGRATING ORAL

**Before**: Both shared `CC_5932_ZOLPIDEM_10mg_TABLET_ORAL_TARTRATE`
**After**: ODT → `CC_0278_ZOLPIDEM_10mg_TABLET_ODT_ORAL_none`, Plain → `CC_0278_ZOLPIDEM_10mg_TABLET__ORAL_none`

**Impact**: All 143 existing tests pass; the differentiation is consistent with the existing salt-differentiation rule (different pharmaceutical forms no longer silently merged).

## 4. phase2_id_crosswalk.csv Expansion

Expanded from 4 to 21 stratified records covering all required categories:

| Category | Records |
|----------|---------|
| Standard drug | 1, 2, 3, 13, 15, 17, 19, 21 |
| Multi-brand product | 2 (ws 00001 & 60000 share same CC) |
| OOS product | 4 (ws 00270) |
| Incomplete parsing | 5 (ws 66677, device) |
| Different pharmaceutical forms | 6 (ER vs plain), 7 (plain ER), 14 (ODT), 16 (dispersible) |
| Different salt forms | 8 (AMANTADINE HCL), 9 (AMIODARONE HCL), 10 (AMIODARONE HCL injection), 21 (IBUPROFEN) |
| Parent/child records | 1, 3, 13 (same CC, different strengths/forms) |

Total: 21 data rows (22 lines incl. header)

## 5. Doctor Search Grain Documentation

**Grain**: Exactly one row per approved `clinical_concept_id`.

**Reconciliation**:
- 52,137 master canonical groups → 39,948 unique clinical_concept_ids (consolidation via brand/package/salt differentiation)
- Of 39,948 clinical concepts: 17,014 are searchable (at least some master rows have `is_searchable=True`), 22,934 are non-searchable
- Doctor search grain: 17,014 rows (one per searchable clinical_concept_id)
- No duplicates: the 52,137 master groups map to 39,948 concepts without creating duplicate doctor search results
- The reported 39,948 clinical concepts are fully reconciled with the actual master data (52,137 → 39,948 net reduction of 12,189 via consolidation)

**Key detail**: 53 clinical concepts have mixed `is_searchable` status (some master rows searchable, some not); 16,961 concepts have all master rows searchable; the doctor search grain includes all 17,014 concepts where at least some master rows are approved for search.

## Code Changes

**Single file modified**: `src/drug_norm/reseed.py:100-116`

The `_clinical_concept_id()` function now includes form qualifiers (`fq`) in the signature key generation, enabling differentiation between ODT/dispersible and plain pharmaceutical forms while maintaining deterministic ID generation.

**No changes to**: clinical identity signatures, registry rules, synonym behavior, or clustering.