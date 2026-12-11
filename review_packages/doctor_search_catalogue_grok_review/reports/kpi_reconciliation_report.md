# KPI Reconciliation Report

READ-ONLY audit. No source/tests/identity/pipeline modified. No Phase 5.2-B2/5.3 started.

- Generated: 2026-12-09T19:30:00.000000
- Workspace: `/home/mobius/drug_dupp_03`

## 1. File Integrity (SHA256)

- `697bdab6cd5a66cf1edded89244aac2f7a3c4943e47b2430a585aaf8c2e30eea  tamin.csv.gz`
- `82d29c61f8d04785ff53eb970975e4a0d839fb34dac93e9c4935a117794fe781  mapping.csv`
- `02d02c737729d11bb6b1730dcb10e590babcacc8bc94569375831ac8c6d5e49a  clinical_concepts_named.csv`
- `baa7220561f5524d0a0e9406d2df170bac840ce92925c63c40c2345ca7fa1cc8  name_review_queue.csv`
- `1df6583395de790c74a2b48f4066c8f117e7cff0432ad07b7357751c5189edb0  product_variants_named.csv`
- `3dbb47cff6ee5ba7430edf9ebe84a9fd50f3f10bb4d1fea8f8e8de1adf123e9d  combination_review_queue.csv`
- `5aacc92b50a87c27c535fba779881a4cd9af4b0df7b0c8cbec56faf0e55f3862  component_strength_impact.csv`
- `2b3f883f3e61502bd445525f7ffe16182389887539a70c09e0ea2a456b8d57c9  reconciliation_summary.json`

## 2. Master Population Reconciliation

- **Total WS records (authoritative)**: 59368
- **Unique WS records**: 59368
- **Drug WS records**: 36811
- **Non-drug WS records**: 22557
- **Sum check (DRUG_WS + NON_DRUG_WS = 59,368)**: True

### Previous Report vs Reconciled

| Metric | Previous | Reconciled | Match |
|---|---:|---:|---:|
| Non-drug WS | 29979 | 22557 | ✗ |
| Drug WS | 36811 | 36811 | ✓ |
| CLEAN_RESOLVED WS | 14902 | 14902 | ✓ |
| PHARMACIST_REVIEW WS | 21612 | 21612 | ✓ |
| NOT_RESOLVED WS | 297 | 297 | ✓ |
| Drug concepts | 20701 | 20701 | ✓ |
| CLEAN_RESOLVED concepts | 3984 | 3984 | ✓ |
| PHARMACIST_REVIEW concepts | 16601 | 16601 | ✓ |
| NOT_RESOLVED concepts | 116 | 116 | ✓ |
| Multi-ingredient drug concepts | 0 | 366 | ✗ |

### Discrepancy Analysis

- **Non-drug WS discrepancy**: Previous report claimed 29979, actual is 22557. Difference: 7422.
- **Multi-ingredient drug concepts**: Previous report claimed 0, actual is 366. The previous report incorrectly reported 0 due to not checking impact data.

## 3. Category Inventory

### WS Records (mapping.csv)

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

### Concepts by Mapping (unique stable_id)

| category | concepts |
|---|---:|
| cleaning_product | 976 |
| cosmetic | 12632 |
| device | 80 |
| drug | 20701 |
| food | 114 |
| radiopharmaceutical | 10 |
| supplement | 5136 |
| vaccine_biologic | 319 |

### Shared Concepts Across Categories

- Concepts spanning multiple categories: 88
  - CCV2_21399473846744127557723097164744144515031334530223399430349742037233409196486: {'drug', 'vaccine_biologic'}
  - CCV2_107782683572409122091988200663211306337110062271437985072754815725374043290417: {'drug', 'vaccine_biologic'}
  - CCV2_69898747915191800922254666395576338445833541237416540450053376114387375061648: {'drug', 'supplement'}
  - CCV2_42977890651338005887440785250266718593877765112725354397475162469266218073059: {'drug', 'supplement'}
  - CCV2_5272973889138123580846741029969283600554972131413357557094492981443005188050: {'drug', 'vaccine_biologic'}
  - CCV2_108104185034692041008848692840335134023731157662581076745677680309317210995996: {'drug', 'vaccine_biologic'}
  - CCV2_32676552237916528979157438337399698199387097790772675490077660530830764522305: {'drug', 'supplement'}
  - CCV2_93813422726189218860811779478417863703187123929560463606454999240891258113302: {'drug', 'vaccine_biologic'}
  - CCV2_57974796468391480196347274668431400750318281267060382268066227477830864983585: {'drug', 'vaccine_biologic'}
  - CCV2_22232982543764972133401584965675930803448258597703023150323309725608857364597: {'drug', 'vaccine_biologic'}
  - CCV2_2450576022099264421268646956308598499257387179500005903445296337578418242125: {'drug', 'vaccine_biologic'}
  - CCV2_93628695868762337908529839586127439318127258383948681859802492996863452967330: {'drug', 'vaccine_biologic'}
  - CCV2_106946293387478130525583313455885731333071591798214407498799504564980562964892: {'drug', 'vaccine_biologic'}
  - CCV2_66559230903294089771937763690683653232625831492119229052318530211032834562771: {'drug', 'vaccine_biologic'}
  - CCV2_96807388123006636854899215881503465562520762150102492103478974200289469260520: {'drug', 'vaccine_biologic'}
  - CCV2_65802417922545696895549408891376523701788961701296988336737366674105786641502: {'drug', 'vaccine_biologic'}
  - CCV2_49648791481219023324946852898592999236630503915980803021636102804323816710023: {'cosmetic', 'drug'}
  - CCV2_70258454726568530701715040388884053888666006245646344293017227366711967032567: {'cosmetic', 'drug'}
  - CCV2_57780344739558093184854889615422344682309787839987675746329006912866270294667: {'cosmetic', 'drug'}
  - CCV2_14601904252219559233701013004461079488803868290495473308588713298663489364683: {'cosmetic', 'drug'}

### Missing/Invalid Concept IDs

- WS with missing stable_clinical_concept_id: 0
- WS with non-CCV2_ stable_clinical_concept_id: 0

## 4. Drug-Only Resolution Buckets (Recomputed)

### WS Grain

| grain | CLEAN_RESOLVED | PHARMACIST_REVIEW | NOT_RESOLVED | TOTAL_DRUG |
|---|---:|---:|---:|---:|
| WS codes | 14902 | 21612 | 297 | 36811 |

### Concept Grain (CCV2_ stable_clinical_concept_id)

| grain | CLEAN_RESOLVED | PHARMACIST_REVIEW | NOT_RESOLVED | TOTAL_DRUG |
|---|---:|---:|---:|---:|
| concepts | 3984 | 16601 | 116 | 20701 |

### Assertions

- `clean_ws + review_ws + not_resolved_ws == total_drug_ws`: True
- `clean_concepts + review_concepts + not_resolved_concepts == total_drug_concepts`: True
- No unclassified drug WS: True
- No unclassified drug concepts: True

## 5. Multi-Ingredient Drug Reconciliation

- **Multi-ingredient drug WS records**: 1804
- **Multi-ingredient drug concepts**: 366
- **Multi-ingredient non-drug WS records**: 37
- **Multi-ingredient concepts by resolution bucket**: {'PHARMACIST_REVIEW': 366}
- **Pairing-corrupted drug concepts**: 366
- **Pairing-preserved drug concepts**: 0
- **Multi-ingredient drug WS requiring pharmacist review**: 1804
- **Multi-ingredient drug concepts requiring pharmacist review**: 366

### Multi-ingredient WS by primary_class

| primary_class | count |
|---|---:|
| SORT_CORRUPTS_PAIRING | 1804 |

### Aggregation Note

Multiple WS variants (different packaging, brand, strength presentations) aggregate into a single clinical concept (CCV2_). A concept is multi-ingredient if ANY of its WS records is flagged as multi-ingredient in the impact data. The concept-level resolution bucket follows precedence: REVIEW > (all CLEAN => CLEAN) > mixed/NOT_RESOLVED => NOT_RESOLVED.

## 6. Doctor Search Bar Metrics

| metric | concepts | WS records |
|---|---:|---:|
| CLEAN-only drug concepts (show in search) | 3984 | 14902 |
| CLEAN + PHARMACIST_REVIEW (shown with badge) | 20585 | 36514 |
| NOT_RESOLVED (excluded from search) | 116 | 297 |

**Important**: Search visibility ≠ clinical approval. REVIEW-badged drugs are NOT clinically verified; they require pharmacist review before clinical use.

## 7. Automated Validation

- total_ws_records_eq_59368: **True**
- unique_ws_records_eq_59368: **True**
- drug_ws_plus_non_drug_ws_eq_total: **True**
- ws_buckets_sum_to_total_drug: **True**
- concept_buckets_sum_to_total_drug: **True**
- no_duplicated_ws_in_output: **True**
- no_duplicated_concepts_in_output: **True**
- no_unclassified_drug_ws: **True**
- no_unclassified_drug_concepts: **True**
- reconciled_multi_ingredient_counts: **True**
- existing_output_checksums_unchanged: **True**

## 8. Final Decision

**DATA_INCONSISTENCY**

**Data inconsistency detected between previous KPI report and reconciled counts.**

### Remaining Discrepancies:

- Non-drug WS: previous=29979, reconciled=22557
- Multi-ingredient drug concepts: previous=0, reconciled=366

---
STOP FOR HUMAN REVIEW.
