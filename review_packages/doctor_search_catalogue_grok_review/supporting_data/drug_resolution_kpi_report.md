# Drug Scope & Doctor-List Resolution KPIs

READ-ONLY report. No source/tests/identity/pipeline modified. No Phase 5.2-B2/5.3 started.

- Generated: 2026-12-09T18:49:58.938142
- Workspace: `/home/mobius/drug_dupp_03`

## A. Inputs (used) + SHA256

- `82d29c61f8d04785ff53eb970975e4a0d839fb34dac93e9c4935a117794fe781  out_v5_phase4_release/mapping.csv  27250640 bytes`
- `02d02c737729d11bb6b1730dcb10e590babcacc8bc94569375831ac8c6d5e49a  out_v5_phase5/clinical_concepts_named.csv  12724307 bytes`
- `baa7220561f5524d0a0e9406d2df170bac840ce92925c63c40c2345ca7fa1cc8  out_v5_phase5/name_review_queue.csv  10339638 bytes`
- `1df6583395de790c74a2b48f4066c8f117e7cff0432ad07b7357751c5189edb0  out_v5_phase5/product_variants_named.csv  11617561 bytes`
- `3dbb47cff6ee5ba7430edf9ebe84a9fd50f3f10bb4d1fea8f8e8de1adf123e9d  out_v5_phase5_2/combination_review_queue.csv  2598197 bytes`
- `5aacc92b50a87c27c535fba779881a4cd9af4b0df7b0c8cbec56faf0e55f3862  out_v5_phase5_2b_reconciliation/component_strength_impact.csv  11016796 bytes`
- `2b3f883f3e61502bd445525f7ffe16182389887539a70c09e0ea2a456b8d57c9  out_v5_phase5_2b_reconciliation/reconciliation_summary.json  1329 bytes`

## B. Definitions (precedence: REVIEW > CLEAN > NOT_RESOLVED)

- **DRUG_IN_SCOPE**: `category == "drug"` (case-normalized). All other categories excluded from drug KPI denominators.
- **PHARMACIST_REVIEW** (drug): `naming_status == needs_review` OR stable_id in `name_review_queue` OR impact `primary_class` in {PAIRING_CORRUPTED, AMBIGUOUS, STRENGTH_COUNT_MISMATCH, MISSING_STRENGTH, UNRESOLVED, SORT_CORRUPTS_PAIRING, MULTI_ING_NO_POSITIONAL_STRENGTH} OR in combination_review_queue (WS/flag).
- **CLEAN_RESOLVED** (drug): not REVIEW, `is_searchable==true`, and `naming_status in {structured_generated, reference_matched}`.
- **NOT_RESOLVED** (drug): drug, not REVIEW, not CLEAN (e.g., not searchable or naming not clean).
- Concept bucket precedence across drug WS rows: REVIEW > (all CLEAN => CLEAN) > mixed/NOT_RESOLVED => NOT_RESOLVED.
- Doctor-facing name target (policy): `{INGREDIENT(S)} {STRENGTH} {FORM} {ROUTE} [QUALIFIERS]`; brand/pack are variants only (not re-implemented here).
- **Data quality note**: `mapping.csv` contains unquoted commas in `raw_tamin_name` which misaligns pandas default parser; this report parsed it with `csv.DictReader(utf-8-sig)`.

## C1. Category inventory (all categories)

### WS rows (mapping.csv)
| category | ws_rows | ws_unique | concepts (stable_id) |
|---|---:|---:|---:|
| cleaning_product | 1500 | 1500 | 976 |
| cosmetic | 14011 | 14011 | 12632 |
| device | 82 | 82 | 80 |
| drug | 36811 | 36811 | 20701 |
| food | 135 | 135 | 114 |
| radiopharmaceutical | 12 | 12 | 10 |
| supplement | 5794 | 5794 | 5136 |
| vaccine_biologic | 1023 | 1023 | 319 |

### Concepts by mapping (unique stable_id, by category)
| category | concepts |
|---|---:|
| cleaning_product | 968 |
| cosmetic | 12616 |
| device | 80 |
| drug | 20660 |
| food | 113 |
| radiopharmaceutical | 10 |
| supplement | 5128 |
| vaccine_biologic | 302 |

## C2. Drug-only resolution (PRIMARY)

| grain | CLEAN_RESOLVED | PHARMACIST_REVIEW | NOT_RESOLVED | TOTAL_DRUG |
|---|---:|---:|---:|---:|
| concepts (CCV2_ stable_clinical_concept_id) | 3984 | 16601 | 116 | 20701 |
| WS codes (unique tamin_wsSrvCode) | 14902 | 21612 | 297 | 36811 |

## C3. Rates (drug only)

| grain | CLEAN % | PHARMACIST_REVIEW % | NOT_RESOLVED % |
|---|---:|---:|---:|
| concepts | 19.2454% | 80.1942% | 0.5604% |
| WS codes | 40.4825% | 58.7107% | 0.8068% |

## C4. Top review reasons (DRUG only)

### WS-level review reasons (classification)
| reason | count (WS rows) |
|---|---:|
| naming_status=needs_review | 19820 |
| in_name_review_queue | 19820 |
| in_combination_review_queue_ws | 3004 |
| primary_class=SORT_CORRUPTS_PAIRING | 1804 |

### Name review queue reasons (drug concepts in queue)
| reason_for_review | count |
|---|---:|
| missing strength | 15261 |
| missing strength; missing dosage form; missing route | 389 |
| missing strength; missing route | 366 |
| missing route | 116 |
| missing dosage form; missing route | 68 |
| category not drug; missing strength | 25 |
| category not drug; missing strength; missing route | 12 |
| category not drug | 4 |
| missing ingredient | 1 |
| missing ingredient; missing strength | 1 |

## C5. Multi-ingredient DRUG subset

- Multi-ingredient drug concepts (any WS flagged multi-ingredient in impact): **0**

| primary_class (impact) | bucket | concepts |
|---|---|---:|

## C6. Doctor search bar estimate (drug concepts, CCV2_ grain)

- CLEAN drug concepts only (show in search bar): **3984**
- CLEAN + PHARMACIST_REVIEW (shown with badge): **20585**
- NON_DRUG excluded from these estimates: **True**
- Note: Search bar uses stable_clinical_concept_id (CCV2_) as primary grain; WS rows are billing variants.

## C7. Examples (3 each)

### CLEAN_RESOLVED
| tamin_wsSrvCode | raw name | preferred_display_name | stable_clinical_concept_id | naming_status | is_searchable | primary_class | bucket | reasons |
|---|---|---|---|---|---|---|---|---|
| 00003 | ACETAMINOPHEN 100 mg/1mL 15 mL SOLUTION, DROPS ORAL | Paracetamol 100mg/1mL SOLUTION, ORAL | CCV2_49749881810684739173637875722093103028868665224005312625009083885041170201470 | structured_generated | true | SINGLE_INGREDIENT_UNAFFECTED | CLEAN_RESOLVED |  |
| 00004 | ACETAMINOPHEN 120 mg/5mL 60 mL SOLUTION ORAL | Paracetamol 120mg/5mL SOLUTION, ORAL | CCV2_111029652274815951831011228724053309746450623047253562713053471148696464589467 | structured_generated | true | SINGLE_INGREDIENT_UNAFFECTED | CLEAN_RESOLVED |  |
| 00005 | ACETAMINOPHEN 120 mg/5mL 120 mL SUSPENSION ORAL | Paracetamol 120mg/5mL SUSPENSION, ORAL | CCV2_19700730025807148604006812268575366277340227104200467389761797981386505699532 | structured_generated | true | SINGLE_INGREDIENT_UNAFFECTED | CLEAN_RESOLVED |  |

### PHARMACIST_REVIEW
| tamin_wsSrvCode | raw name | preferred_display_name | stable_clinical_concept_id | naming_status | is_searchable | primary_class | bucket | reasons |
|---|---|---|---|---|---|---|---|---|
| 00001 | ACETAMINOPHEN / CAFFEINE / ASA 162.5 mg/32.5 mg/325 mg TABLET ORAL | Paracetamol 162.5mg/32.5mg/325mg TABLET, ORAL | CCV2_107541317927910079278830829024943617656073453073945628000846001276343213280178 | structured_generated | true | SORT_CORRUPTS_PAIRING | PHARMACIST_REVIEW | primary_class=SORT_CORRUPTS_PAIRING|in_combination_review_queue_ws |
| 00019 | ACTIVATED PROTHROMBIN COMPLEX (CONCENTRATED) 500 [iU] INJECTION, POWDER, LYOPHILIZED, FOR SOLUTION PARENTERAL | ACTIVATED PROTHROMBIN COMPLEX (CONCENTRATED) 500 INJECTION, PARENTERAL | CCV2_75273234373859135358975738820600692768221753060215627639353695429800274311388 | needs_review | true | SINGLE_INGREDIENT_UNAFFECTED | PHARMACIST_REVIEW | naming_status=needs_review|in_name_review_queue |
| 00047 | ALUMINIUM HYDROXIDE / MAGNESIUM HYDROXIDE 225 mg/200 mg/5 mL 240 mL SUSPENSION ORAL | ALUMINIUM HYDROXIDE / MAGNESIUM HYDROXIDE 225mg/200mg/5mL SUSPENSION, ORAL | CCV2_114740301536581417820091386278669312052440998807299849296985885855100473114355 | structured_generated | true | SORT_CORRUPTS_PAIRING | PHARMACIST_REVIEW | primary_class=SORT_CORRUPTS_PAIRING|in_combination_review_queue_ws |

### NOT_RESOLVED
| tamin_wsSrvCode | raw name | preferred_display_name | stable_clinical_concept_id | naming_status | is_searchable | primary_class | bucket | reasons |
|---|---|---|---|---|---|---|---|---|
| 00015 | ACETYLCHOLINE CHLORIDE 1% 5 mL INJECTION OPHTHALMIC | ACETYLCHOLINE CHLORIDE 1% INJECTION, OPHTHALMIC | CCV2_56069456553640573062271047236071257073545608337838213314700101095470027500997 | structured_generated | false | SINGLE_INGREDIENT_UNAFFECTED | NOT_RESOLVED | is_searchable=false |
| 00229 | CEFOTAXIME 500 mg INJECTION, POWDER, FOR SOLUTION PARENTERAL | CEFOTAXIME 500mg INJECTION, PARENTERAL | CCV2_35915549973856543018650882322126654569240239617298667767785817251412621001408 | structured_generated | false | SINGLE_INGREDIENT_UNAFFECTED | NOT_RESOLVED | is_searchable=false |
| 00296 | CIPROFLOXACIN 500 mg TABLET ORAL | CIPROFLOXACIN 500mg TABLET, ORAL | CCV2_72135786789797698153280608407968664819632373824377626561534433808043273023931 | structured_generated | false | SINGLE_INGREDIENT_UNAFFECTED | NOT_RESOLVED | is_searchable=false |

## E. Validation / Assertions

- concept_buckets_sum_to_total_drug: **True**
- ws_buckets_sum_to_total_drug: **True**
- no_unclassified_drug_concepts: **True**
- no_unclassified_drug_ws: **True**
- concept_sum: **20701**
- ws_sum: **36811**
- total_drug_concepts: **20701**
- total_drug_ws: **36811**

**FINAL DECISION: KPI_REPORT_COMPLETE**
