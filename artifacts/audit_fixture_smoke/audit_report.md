# Drug audit report
- input: `tests/fixtures/sample_rows.csv`  rows: **6**

## 1. Name length
- **max_len**: 59
- **rows_at_max**: 1
- **share_at_max**: 0.16666666666666666
- **mean_len**: 46.0
- **percentiles**: {'p50': 49.5, 'p90': 57.5, 'p95': 58.25, 'p99': 58.85, 'p99.9': 58.985}
- **counts_at_or_above**: {'>=60': 0, '>=80': 0, '>=100': 0, '>=120': 0, '>=150': 0, '>=200': 0, '>=255': 0}
- **counts_near_max**: {54: 0, 55: 0, 56: 2, 57: 0, 58: 0, 59: 1}
- **interpretation**: No pile-up at the maximum -> no evidence of a hard cap in the source column.

## 2. Coverage inheritance test
- **children_in_parented_groups**: 0
- **pairs_both_informative**: 0
- **agreement_rate**: None
- **confusion**: {}
- **children_empty_with_informative_parent_(fillable)**: 0
- **fill_value_distribution**: {}
- **sibling_unanimity_rate_(groups>=2_informative_children)**: None
- **groups_total**: 6
- **groups_with_parent_row**: 6
- **decision**: insufficient_evidence
- **decision_reason**: only 0 child/parent pairs have BOTH values informative (need >= 200); the association H1 can be described but H2 (agreement) cannot be validated.
- **semantic_warning**: Empty srvBimSw/covStatus means 'Tamin did not declare', which is NOT the same as 'covered'. Even when the data test passes, treat inherited values as inferred and confirm the rule with the insurer.

### by role
- **parent_row(ws==g)**: {'rows': 6, 'informative_share': 0.8333333333333334, 'srvBimSw_counts': {'2': 3, '1': 2, '<EMPTY>': 1}}

## 3. Scope
- **drug**: 2
- **cosmetic_personal_care**: 2
- **radiopharmaceutical**: 1
- **vaccine_biologic**: 1

## 4. Parser patterns
- **canonical**: 4
- **no_strength**: 2

## 5. Buckets
- rows by bucket: {'A': 4, 'OUT_OF_SCOPE': 2}
- groups by bucket: {'A': 4, 'OUT_OF_SCOPE': 2}
- bucket C rows: 0; with >=1 high-confidence candidate: 0
- bucket D cross-code duplicate sets: 0 ({})
- registry: not provided