# Drug audit report
- input: `/home/mobius/drug_dupp/claude/Tamin-drugs.xlsx`  rows: **59,368**

## 1. Name length
- **max_len**: 190
- **rows_at_max**: 1
- **share_at_max**: 1.684409109284463e-05
- **mean_len**: 54.30102075192023
- **percentiles**: {'p50': 51.0, 'p90': 83.0, 'p95': 93.0, 'p99': 119.0, 'p99.9': 156.0}
- **counts_at_or_above**: {'>=60': 20770, '>=80': 7032, '>=100': 1987, '>=120': 565, '>=150': 100, '>=200': 0, '>=255': 0}
- **counts_near_max**: {185: 0, 186: 1, 187: 1, 188: 0, 189: 0, 190: 1}
- **interpretation**: No pile-up at the maximum -> no evidence of a hard cap in the source column.

## 2. Coverage inheritance test
- **children_in_parented_groups**: 1104
- **pairs_both_informative**: 427
- **agreement_rate**: 0.927400468384075
- **confusion**: {'child=1|parent=1': 46, 'child=1|parent=2': 15, 'child=2|parent=1': 16, 'child=2|parent=2': 350}
- **children_empty_with_informative_parent_(fillable)**: 668
- **fill_value_distribution**: {'2': 523, '1': 145}
- **sibling_unanimity_rate_(groups>=2_informative_children)**: 0.9224806201550387
- **groups_total**: 45752
- **groups_with_parent_row**: 42359
- **decision**: not_supported
- **decision_reason**: agreement 0.927 < 0.98 over 427 pairs
- **semantic_warning**: Empty srvBimSw/covStatus means 'Tamin did not declare', which is NOT the same as 'covered'. Even when the data test passes, treat inherited values as inferred and confirm the rule with the insurer.

### by role
- **child_in_group_with_parent**: {'rows': 1104, 'informative_share': 0.3867753623188406, 'srvBimSw_counts': {'<EMPTY>': 677, '2': 366, '1': 61}}
- **child_in_group_without_parent**: {'rows': 12730, 'informative_share': 0.13762765121759624, 'srvBimSw_counts': {'<EMPTY>': 10953, '1': 932, '2': 820, '0': 25}}
- **null_gSrvCode**: {'rows': 3175, 'informative_share': 0.6834645669291338, 'srvBimSw_counts': {'1': 2165, '<EMPTY>': 1005, '2': 5}}
- **parent_row(ws==g)**: {'rows': 42359, 'informative_share': 0.7169668783493472, 'srvBimSw_counts': {'2': 30264, '<EMPTY>': 11989, '1': 106}}

## 3. Scope
- **radiopharmaceutical**: 157
- **device**: 97
- **supplement_food**: 2430
- **drug**: 30232
- **unknown**: 11781
- **cosmetic_personal_care**: 13619
- **vaccine_biologic**: 1052

## 4. Parser patterns
- **canonical**: 16675
- **no_strength**: 38889
- **no_strength_ingredient_first**: 1351
- **brand_first**: 2294
- **tail_ingredient_first**: 159

## 5. Buckets
- rows by bucket: {'A': 39141, 'OUT_OF_SCOPE': 16146, 'C': 3156, 'B': 925}
- groups by bucket: {'A': 29457, 'OUT_OF_SCOPE': 16068, 'B': 227}
- bucket C rows: 3156; with >=1 high-confidence candidate: 2025
- bucket D cross-code duplicate sets: 710 ({'true_duplicate_codes(same L2 + same pack)': 284, 'pack_level_split(same L2, different pack - may be IDL design)': 426})
- registry status over groups: {'not_in_registry': 27839, 'confirmed': 1504, 'partial': 145, 'mismatch': 158, 'ingredient_only': 15, 'in_registry_no_anchor': 23}; agreement among groups found in registry (confirmed / (confirmed+partial+mismatch+ingredient_only)): 1504/1822 = 82.5%