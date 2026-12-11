# Sakhad app handoff

This document describes how a web/app layer consumes the Sakhad deliverables.
The same rules apply to Tamin with `tamin_wsSrvCode` / `C4_*` names; do not mix
the two ID spaces without a crosswalk.

## 1. Files

Generated under `out_v4_sakhad/`:

| File | Grain | Purpose |
| --- | --- | --- |
| `mapping.csv` | one row per Sakhad `drug_code` | raw insurer row → canonical/category/coverage |
| `master.csv` | one row per `canonical_id` | searchable canonical concept + preferred label |
| `variant.csv` | one row per `drug_code` | canonical membership / pack-brand view |
| `oos.csv` | one row per non-searchable row | explicit out-of-scope register with reason |
| `report.md` | run summary | conservation, identity mode, category histogram |

`mapping.csv` is the join table for billing. `master.csv` is the search index.
`variant.csv` and `oos.csv` are support/audit views.

## 2. Search

Search canonical concepts, not raw insurer rows:

```sql
SELECT canonical_id, preferred_name, category, parent_concept_id, cluster_size
FROM master
WHERE is_searchable = TRUE
  AND preferred_name ILIKE '%' || :q || '%'
ORDER BY preferred_name
LIMIT 50;
```

`is_searchable` is stored as the text `TRUE`/`FALSE` in the CSV, matching the
Tamin contract. Load it as a boolean (or normalize case) in the app database.

To show all Sakhad billing codes behind a chosen concept:

```sql
SELECT m.drug_code, m.raw_name, m.coverage_code, m.coverage_status
FROM mapping m
WHERE m.canonical_id = :canonical_id
ORDER BY m.drug_code;
```

## 3. Billing

When the user selects a presentation, submit the Sakhad billing code:

```text
claim.drug_code = mapping.drug_code
```

Find it from the chosen canonical/presentation:

```sql
SELECT drug_code
FROM mapping
WHERE canonical_id = :canonical_id
  AND drug_code = :selected_drug_code;
```

Never submit `canonical_id` as a billing code. `S4_*`/`P4S_*` are internal
grouping identifiers only.

## 4. IDs

- Sakhad canonical IDs use the `S4_` prefix; parent families use `P4S_`.
- Tamin canonical IDs use `C4_` and parent families `P4_`.
- Do **not** merge or compare `S4_*` and `C4_*` directly. Use a deliberate
  insurer crosswalk table if a combined experience is required.
- Keep a `source` column (or separate tables/schemas/indexes) per insurer.

## 5. Coverage

`coverage_code` and `coverage_status` are copied from Sakhad for display only.
They never enter Sakhad identity or category decisions.

```sql
SELECT drug_code, canonical_id, coverage_code, coverage_status
FROM mapping
WHERE canonical_id = :canonical_id;
```

Use them for UI badges/filters, not for grouping or searchability.

## 6. Multi-tenant layout

Recommended: one table pair per insurer, or one shared pair with a `source`
partition key and source-specific indexes.

```sql
-- Shared example
CREATE INDEX mapping_source_code_idx ON mapping (source, drug_code);
CREATE INDEX mapping_source_canonical_idx ON mapping (source, canonical_id);
CREATE INDEX master_source_search_idx ON master (source, is_searchable, preferred_name);

-- Query always scopes by source
SELECT * FROM master
WHERE source = 'sakhad'
  AND is_searchable = TRUE
  AND preferred_name ILIKE '%' || :q || '%';
```

Keep Sakhad and Tamin loaders separate even when tables are shared. Rebuild one
source without truncating the other.

## 7. Type safety

Never cast `drug_code` to an integer. Sakhad codes are strings and may contain
leading zeros (for example `00072`). Store/compare/display them as text.

```sql
-- Correct
WHERE drug_code = '00072'

-- Wrong: can become 72 and change the claim
WHERE CAST(drug_code AS INTEGER) = 72
```

## Example row shapes (synthetic)

`mapping.csv`:

| source | drug_code | raw_name | parent_code | canonical_id | category | is_searchable | coverage_code | coverage_status |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| sakhad | 00072 | PARACETAMOL 500 mg TABLET ORAL | | S4_000001 | drug | TRUE | 1 | covered |
| sakhad | 12345 | PARACETAMOL 500 mg TABLET ORAL [BRAND] | 00270 | S4_000002 | drug | TRUE | 2 | not_covered |

`master.csv`:

| canonical_id | preferred_name | category | is_searchable | cluster_size | parent_concept_id |
| --- | --- | --- | --- | --- | --- |
| S4_000001 | PARACETAMOL 500 mg TABLET ORAL | drug | TRUE | 2 | |
| S4_000002 | PARENT PARACETAMOL | drug | TRUE | 1 | P4S_000001 |

`oos.csv`:

| drug_code | raw_name | category | is_searchable | reason |
| --- | --- | --- | --- | --- |
| 90001 | ANITAL FABRIC SOFTNER SOLUTION TOPICAL 1.5 L | cleaning_product | FALSE | cleaning_product |
