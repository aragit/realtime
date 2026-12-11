# Round 3 verification report

This round reports on the current classifier output only. No classifier or
normalization logic was changed. Nothing was committed.

Reproduce everything in this directory with:

```bash
python3 artifacts/task_b_verification/round3/build_round3.py
```

Inputs used:

- `out_v2_full/rows_audited.csv` for final row-level scope answers.
- `out_v2_full/deliverable/doctor_code_variants.csv` for delivery status and L2 concepts.
- `out_v2_full/out_of_scope_register.csv` for the actual out-of-scope register.
- `out_v2_full/deliverable/.ipynb_checkpoints/doctor_code_variants-checkpoint.csv` for the prior run.

Current totals: 59,368 rows; `in_scope_drug` 32,290; `out_of_scope` 15,977;
`needs_review` 11,101.

---

## Blocker 1: manifest consistency for radiopharmaceuticals

`round2/r1_radiopharmaceutical.txt` was not present on disk. The four names below
are the names recovered from the prior session; the rows and final answers were
then read from `out_v2_full/rows_audited.csv`, not from `scope_summary.json`.

| Name | row_id | wsSrvCode | gSrvCode | final scope_disposition | final scope_reason | matched rule |
|---|---:|---:|---:|---|---|---|
| (18F) FLUDEOXYGLUCOSE 10 mCi INJECTION, SOLUTION PARENTERAL | 0 | 50181 | 50181 | in_scope_drug | empty | empty |
| (18F) FLUDEOXYGLUCOSE 10 mCi INJECTION, SOLUTION PARENTERAL | 1 | 66715 | 50181 | in_scope_drug | empty | empty |
| 18F-FBP 5 mCi INJECTION, SOLUTION PARENTERAL | 9 | 74162 | 53548 | in_scope_drug | empty | empty |
| 153 Sm-EDTMP 150 mg INJECTION, POWDER, LYOPHILIZED, FOR SOLUTION PARENTERAL | 8 | 74148 | 53544 | in_scope_drug | empty | empty |
| AC-225-DOTATATE 0.2 mCi INJECTION, SOLUTION PARENTERAL | 251 | 74144 | 53553 | in_scope_drug | empty | empty |

All five physical rows have `scope=radiopharmaceutical` and `bucket=A`. The true
final answer is therefore **in_scope_drug**, not `out_of_scope` with reason
`radiopharmaceutical`.

`ABHAYRAB` is row_id 174, wsSrvCode 65743, gSrvCode 14051. Its final answer is
`scope=vaccine_biologic`, `bucket=A`, `scope_disposition=in_scope_drug`, with
empty `scope_reason` and empty matched rule name.

Why the manifest looked inconsistent:

- `apply_scope_disposition` only runs `classify_out_of_scope_detail` for bucket
  `OUT_OF_SCOPE`.
- These radiopharmaceutical rows are bucket `A`, so the R1 detail result is never
  used for their final disposition.
- The R1 detail classifier would label 148 rows as `radiopharmaceutical`, but
  those rows are 143 `in_scope_drug` + 5 `needs_review`; zero are `out_of_scope`.
- Consequently the out-of-scope register correctly has 0 radiopharmaceutical rows.

The canonical `out_v2_full/scope_summary.json` now records both the out-of-scope
count and the in-scope split, so the 0 is no longer ambiguous.

Regenerated scope summary:

```json
{
  "total": 15977,
  "by_reason": {
    "cleaning_product": 518,
    "cosmetic": 13111,
    "device": 45,
    "food": 3,
    "radiopharmaceutical": 0,
    "supplement": 2300,
    "unknown_non_drug": 0,
    "vaccine_biologic": 0,
    "veterinary": 0
  },
  "by_confidence_bucket": {
    "0.9-1.0": 15977,
    "0.5-0.9": 0,
    "<0.5": 0,
    "unknown": 0
  },
  "unknown_non_drug_ratio": 0.0,
  "source": "out_v2_full/out_of_scope_register.csv",
  "total_rows": 59368,
  "in_scope_drug_with_L2_concept": 17270,
  "in_scope_drug_without_L2_concept": 15020,
  "scope_disposition": {
    "in_scope_drug_with_L2_concept": 17270,
    "in_scope_drug_without_L2_concept": 15020,
    "out_of_scope": 15977,
    "needs_review": 11101
  },
  "scope_radiopharmaceutical_rows": 157,
  "r1_detail_matches_total": 148,
  "r1_detail_matches_by_disposition": {
    "in_scope_drug": 143,
    "needs_review": 5
  },
  "r1_out_of_scope_rows": 0
}
```

Regenerated out-of-scope manifest:

```json
{
  "source_file": "out_v2_full/out_of_scope_register.csv",
  "regenerated_from": "actual classifier output",
  "total": 15977,
  "by_reason": {
    "cleaning_product": 518,
    "cosmetic": 13111,
    "device": 45,
    "food": 3,
    "radiopharmaceutical": 0,
    "supplement": 2300,
    "unknown_non_drug": 0,
    "vaccine_biologic": 0,
    "veterinary": 0
  },
  "by_confidence_bucket": {
    "0.9-1.0": 15977,
    "0.5-0.9": 0,
    "<0.5": 0,
    "unknown": 0
  },
  "unknown_non_drug_ratio": 0.0,
  "r1_radiopharmaceutical_out_of_scope": 0,
  "r1_detail_matches_total": 148,
  "r1_detail_matches_by_disposition": {
    "in_scope_drug": 143,
    "needs_review": 5
  },
  "note": "The R1 detail classifier would label 148 rows radiopharmaceutical, but all 148 are in_scope_drug (143) or needs_review (5); none are out_of_scope. The 0 radiopharmaceutical count in the out-of-scope register is therefore correct for that register."
}
```

Files: `r1_radiopharmaceutical.txt`, `blocker1_r1_rows.csv`,
`blocker1_summary.json`, `blocker1_abhayrab.json`, `scope_summary.json`,
`qa_manifest_out_of_scope.json`.

---

## Blocker 2: needs_review "other" decomposition

The 11,101 `needs_review` rows decompose under the prior rule as:

| Prior category | Rows |
|---|---:|
| other | 8,973 |
| parse_failure | 1,933 |
| empty_gSrvCode | 195 |

Prior-rule details: empty `gSrvCode` first; then `scope_confidence < 0.9`;
then `parse_flags` containing `no_form_route_pair`, `no_route`, `unitless`, or
`denominator`; everything else is `other`.

The 8,973 `other` rows decompose as follows. These are heuristic buckets, not
ground truth.

| Subcategory | Rows |
|---|---:|
| supplement_brand_keyword_missed | 3,252 |
| persian_or_transliteration | 391 |
| parse_failure_not_counted | 2,421 |
| genuine_unknown | 2,909 |
| **sum** | **8,973** |

Within `supplement_brand_keyword_missed`, 1,147 rows already match the explicit
R6 `SUPPLEMENT_OUT_RE`; 2,105 rows match only the extended supplement/brand
regex. No `other` row contains Persian script; the Persian bucket is a curated
Latin-transliteration match. `parse_failure_not_counted` means empty strength,
empty ingredients, any digit in the name, and a unit/dose token anywhere in the
name.

Precedence: supplement, then transliteration, then parse-failure proxy, then
genuine unknown. The exact regexes and method are in
`blocker2_other_decomposition.json`.

The four samples are seeded with `random_state=42`, 50 rows each:

- `sample_other_supplement_brand_keyword_missed_50.csv`
- `sample_other_persian_or_transliteration_50.csv`
- `sample_other_parse_failure_not_counted_50.csv`
- `sample_other_genuine_unknown_50.csv`

### R6 spot checks on the 10 named rows

All 10 rows are bucket `U` and final `needs_review`. Because
`apply_scope_disposition` only applies R1-R9 to bucket `OUT_OF_SCOPE`, even a
successful R6 detail match does not fire in the final output for these rows.

| row_id | Name | R6 match | R6 detail | Result |
|---:|---|---|---|---|
| 26530 | IMMUNSUPPORT PLUS CAPSULE ORAL | none | none | no keyword; bucket U |
| 39424 | NUTRITRACE BALANCIFY TABLET ORAL | none | none | NUTRITRACE is not NUTRITION/ NUTRA; bucket U |
| 19173 | EURHO VITAL L-CARNITIN EFFERVESCENT TABLET ORAL 1 g | none | none | L-CARNITIN lacks final E; exact L-CARNITINE fails |
| 39070 | NUTRASEN PREGNICE TABLET ORAL | none | none | PREGNICE not PRENATAL/PREGNANT; NUTRASEN not NUTRITION |
| 56944 | VITAMEDIQ TMG CAPSULE ORAL | none | none | VITAMEDIQ has VITA, not VITAMIN; TMG absent |
| 58847 | ZARAVASH OMEGA MEN SOFTGEL ORAL | OMEGA | supplement / R6_supplement | matches R6, but bucket U forces needs_review |
| 35142 | MILK CYCLINEX-2 POWDER ORAL 400 g | none | none | MILK/CYCLINEX absent from R6; bucket U |
| 1953 | ALFA SPORTS L GLUTAMINE POWDER ORAL 5 g 100 g | GLUTAMINE | supplement / R6_supplement | matches R6, but bucket U forces needs_review |
| 40125 | OLIMP ISO PLUS POWDER ORAL 700 g | none | none | ISO/PLUS absent from R6; bucket U |
| 6423 | BEBELAC MINI 2 POWDER ORAL 400 g | none | none | BEBELAC/MILK/MINI absent from R6; bucket U |

Full row-level explanations: `blocker2_r6_explanations.csv`.

Files: `blocker2_other_decomposition.json`,
`blocker2_other_decomposition_rows.csv`, `blocker2_r6_explanations.csv`, the four
sample files.

---

## Blocker 3: why ready_c_high_proposal dropped from 1,202 to 15

The old checkpoint has 1,202 `ready_c_high_proposal` rows, all bucket `C`
(scope: drug 1,112, vaccine_biologic 89, radiopharmaceutical 1). The current
delivery has 15. The delta is 1,187, and it is fully accounted for:

| New status for the old 1,202 rows | Rows |
|---|---:|
| became ready_l2_variant | 1,179 |
| became needs_review (quarantined_bucket_B) | 8 |
| became in_scope_drug_no_concept | 0 |
| became out_of_scope | 0 |
| dropped or other | 0 |
| **delta sum** | **1,187** |
| unchanged ready_c_high_proposal | 15 |
| **prior total** | **1,202** |

So the change is explained by 1,179 rows becoming `ready_l2_variant` and 8
rows becoming `quarantined_bucket_B`; the remaining 15 old rows are still
`ready_c_high_proposal`. There are no new `ready_c_high_proposal` rows.

Files: `blocker3_ready_c_delta.json`, `blocker3_ready_c_transition_rows.csv`
(one row per old `ready_c_high_proposal` row, with old and new statuses).

---

## Blocker 4: in_scope_drug with vs. without an L2 concept

| Group | Rows | Delivery-status breakdown |
|---|---:|---|
| in_scope_drug_with_L2_concept | 17,270 | ready_l2_variant 17,084; held_bucket_D 186 |
| in_scope_drug_without_L2_concept | 15,020 | unverified_bucket_U 15,020 |
| **sum** | **32,290** | |

The canonical `out_v2_full/scope_summary.json` and
`out_v2_full/deliverable/qa_manifest.json` now use the two split keys instead of
a single `in_scope_drug` count. The partition check still sums to 59,368:

17,270 + 15,020 + 15,977 + 11,101 = 59,368.

File: `blocker4_in_scope_drug_split.json`, plus the updated canonical
`scope_summary.json` and `qa_manifest.json`.

---

## R5 evidence note (no logic change)

For row_id 16, `2004 VISIT CEDAR EXTRACT SHAMPOO SOLUTION TOPICAL 400 mL`, the
final output is `out_of_scope` / `cosmetic` / `R5_cosmetic` with evidence
`EXTRACT`. `SHAMPOO` already appears before `EXTRACT` inside
`COSMETIC_OUT_RE`, so reordering the alternation would not fix this. The regex
engine scans the string left to right, and `EXTRACT` occurs before `SHAMPOO` in
this name. Producing `SHAMPOO` as the preferred evidence would require scanning
all matches and applying a specificity priority. This round only documents the
issue; no classifier logic was changed.

File: `blocker_r5_evidence_note.json`.

---

## Limitations

- The round2 R1 file was absent; its four names were reconstructed from the prior
  session. The final answers were verified against the current row-level output.
- The "other" subcategories and the extended/transliteration regexes are
  heuristics. The samples are provided so they can be audited.
- `scope_radiopharmaceutical_rows` is 157, but only 148 also receive the R1
  radiopharmaceutical detail; the additional 9 are `MDP`-named rows that the scope
  step treats as radiopharmaceutical while the R1 detail does not.
