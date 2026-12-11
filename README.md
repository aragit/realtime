# drug-norm

Deterministic EDA and L2 audit tooling for the Tamin insurer drug list and the IRC registry (`26.pdf`).

## Layout

- `src/drug_norm/` — importable package (loader, parser, scope, registry, audit, linking, EDA, group export).
- `src/drug_eval/` — deterministic v4 evaluation gates and metrics.
- `scripts/` — thin CLI entrypoints.
- `tests/` — pytest suite and a tiny fixture.
- `data/raw/` — note only; raw inputs stay in the repo root and are Git-ignored.
- `artifacts/` — ignored run outputs and preserved legacy audit/EDA artifacts.
- `legacy/` — archived monolithic scripts kept for reference.

## Registry cache

The IRC registry (`26.pdf`) is parsed once and cached at
`.cache/registry_26_rows.csv`. The cache is regenerable and is not committed;
`load_registry_index()` rebuilds it from `26.pdf` when it is missing or stale.

## v4 canonical re-seed

`out_v4/` contains the accepted Phase 2 dry-run rebuild: `mapping.csv`,
`master.csv`, `variant.csv`, `oos.csv`, and `report.md`. The re-seed uses the
`26.pdf` registry name or a unique parsed registry signature only; Tamin
`generic_code`/`gSrvCode` is never used as a registry lookup key.

Prerequisites: Python 3.10+, the dependencies in `requirements.txt` (or
`python -m pip install -e ".[test]"`), `tamin.csv.gz`, the read-only v3
`drug_mapping.csv` / `out_of_scope_register.csv`, and `26.pdf` in the repo root.

```bash
# Accepted defaults
python scripts/reseed_v4.py --out out_v4

# Explicit inputs
python scripts/reseed_v4.py --out /tmp/out_v4 \
  --tamin tamin.csv.gz --registry 26.pdf \
  --mapping out_v3_full/deliverable/drug_mapping.csv \
  --oos out_v3_full/deliverable/out_of_scope_register.csv
```

The CLI writes `mapping.csv`, `master.csv`, `variant.csv`, `oos.csv`, and
`report.md` under `--out`, prints conservation counts, and fails if conservation
is not `59368` or any canonical has mixed categories. It never modifies the
source CSVs. Tests: `pytest -q tests/test_pregraph_gates.py
tests/test_reseed_invariants.py`.

## v4 evaluation

`scripts/evaluate_v4.py` reads the accepted `out_v4/` deliverables without
modifying them and writes deterministic evaluation artifacts:

```bash
# Invariants, scope, and registry metrics only (default)
python scripts/evaluate_v4.py --out out_v4 --eval-dir out_v4/evals

# Optionally add the grouped pair review queue
python scripts/evaluate_v4.py --out out_v4 --eval-dir out_v4/evals --pairs
```

Outputs are `invariants.json`, `SUMMARY.md`, `scope_metrics.json`, and
`registry_metrics.json`. With `--pairs`, `pair_review_queue.csv` is also written
using grouped normalized-name and registry-code candidates only, capped at 500
review rows. Pair hard gates fail the command when one normalized name or one
registry code spans multiple canonical IDs.

## Sakhad

Sakhad runs through the same deterministic handoff stack with a different
source contract: the billing code column is `drug_code`, the canonical prefix is
`S4_` (`P4S_` for parent families), and the expected total is `30140`.
Generated outputs live under `out_v4_sakhad/` and are git-ignored.

```bash
# Reseed Sakhad (writes mapping/master/variant/oos/report)
python scripts/reseed_v4.py --source sakhad \
  --input Sakhad-drugs.xlsx --out out_v4_sakhad

# Evaluate (invariants, scope, registry, optional pair review queue)
python scripts/evaluate_v4.py --source sakhad \
  --out out_v4_sakhad --eval-dir out_v4_sakhad/evals --pairs
# Equivalent thin wrapper:
python scripts/evaluate_sakhad.py \
  --out out_v4_sakhad --eval-dir out_v4_sakhad/evals --pairs

# Deterministic pharmacist spot-check sample + README
python scripts/build_pharmacist_spotcheck_sakhad.py --out out_v4_sakhad

# Sakhad tests
pytest -q tests/test_sakhad_reseed.py tests/test_adapters_sakhad.py \
  tests/test_eval_sakhad.py
```

Sakhad identity is `parent_then_name`: rows sharing a non-self parent code, form
qualifiers, and strength bucket share one canonical; self-parent/blank-parent
rows use normalized name + form qualifiers + strength bucket. Coverage fields
are display-only. Registry metrics are informational only for Sakhad. See
`docs/APP_HANDOFF_SAKHAD.md` for app integration.

## Identity assumptions

- Full conservation is `59368` unique string source codes; Tamin
  `generic_code` registry fallback remains disabled.
- Identity uses the registry generic code only when matched by registry
  name/signature; otherwise it uses `normalized_name` + `form_qualifiers`.
- `26.pdf` is a read-only format reference for registry codes. Coverage fields
  are copied for reporting only and are never used to derive identity.

## Install

```bash
python -m pip install -e ".[test,link]"
```

Or simply run from the repo root; `tests` adds `src` via `pyproject.toml`.

## Commands

```bash
# Self-tests preserved from the original audit script
python -m drug_norm.cli selftest

# Full L2 audit (writes to artifacts/audit_out by default)
python -m drug_norm.cli audit

# Full deterministic EDA (writes to artifacts/eda_output by default)
python -m drug_norm.cli eda

# Export 50 stratified gSrvCode groups
python -m drug_norm.cli groups

# Resolve empty gSrvCode rows from identical-name child rows
python -m drug_norm.cli inheritance --tamin Tamin-drugs.xlsx --out artifacts/inheritance

# Export the explicit out-of-scope register and reason summary
python -m drug_norm.cli scope-audit --tamin Tamin-drugs.xlsx --out artifacts/scope_audit

# Or use the wrappers
python scripts/audit_tamin.py
python scripts/run_full_eda.py
python scripts/export_gsrvcode_groups.py

# Run tests
pytest
```

## Self-referential gSrvCode inheritance

Before parsing and L2 matching, the pipeline runs a deterministic exact-name pass:

- Names are NFKC-normalized, whitespace-collapsed (including NBSP), and uppercased. Brackets, brand tags, strength, form, route, and pack text remain part of the key.
- A row with an empty `gSrvCode` inherits only when its normalized name has exactly one distinct non-empty child `gSrvCode`.
- In that case `resolution_method="self_referential_inheritance"`, `resolution_confidence=0.99`, and `resolution_source_wsSrvCode` is the lexicographically smallest matching child `wsSrvCode`.
- Multiple distinct child codes produce `resolution_method="self_referential_ambiguous"`, confidence `0.0`, and no code.
- Non-empty `gSrvCode` values are never overwritten. `srvBimSw` and `covStatus` are never modified. Codes remain strings, so zero padding is preserved.
- The pass is idempotent and emits `inheritance_resolved.csv`, `inheritance_ambiguous.csv`, and `inheritance_summary.json`.

## Out-of-scope disposition

Every audited row receives a terminal `scope_disposition` of `in_scope_drug`,
`out_of_scope`, or `needs_review`. The out-of-scope classifier runs after
`parse_name` and before L2 matching. Rules are ordered, first match wins:

| Order | Reason code | Confidence | Evidence |
|---|---|---|---|
| R1 | `radiopharmaceutical` | 0.98 | isotope-labeled ingredient or mCi/MBq |
| R2 | `vaccine_biologic` | 0.98 | vaccine/immunoglobulin/toxoid in injection/suspension, unless L2-resolved |
| R3 | `device` | 0.98 | syringe/catheter/dressing/test kit/ostomy/Persian device terms |
| R4 | `cleaning_product` | 0.98 | detergents, bleach, laundry, surface/carpet cleaners, general soap |
| R5 | `cosmetic` | 0.90 | creams, lotions, shampoos, oral care, sun care, personal care |
| R6 | `supplement` | 0.90 | vitamins, minerals, protein, collagen, amino acids, sports nutrition |
| R7 | `food` | 0.98 | honey, food oils, infant formula, tea, juice, dairy |
| R8 | `veterinary` | 0.98 | veterinary, animal feed, poultry, livestock |
| R9 | `unknown_non_drug` | 0.50 | quarantine fallback only when no earlier rule and no L2 signature |

The closed taxonomy lives in `constants.py` as `SCOPE_REASON_CODES` and
`OUT_OF_SCOPE_CODES`. `data/known_drug_ingredients.txt` is the exclusion
allowlist that prevents R5/R6 from swallowing genuine topical/systemic drugs
such as clotrimazole, hydrocortisone, and salicylic-acid topical products.
`data/known_rx_combinations.txt` holds supplement-looking prescription-name
exceptions. The pipeline emits `out_of_scope_register.csv` and
`scope_summary.json`; QA fails if `unknown_non_drug` is 2% or more of the
out-of-scope total.

Raw inputs are auto-discovered in the repo root, `data/raw/`, or `claude/`. Override with `--tamin`, `--pdf`, `--sheet`, `--out`.

## Deterministic graph resolution

`src/drug_norm/synonyms.py` holds a curated `INGREDIENT_SYNONYMS` dictionary and
`normalize_ingredients()`. It canonicalizes common Tamin alternatives and brand
names (for example `PARACETAMOL` -> `ACETAMINOPHEN`, `VITAMIN C` -> `ASCORBIC
ACID`, `ASA` -> `ACETYLSALICYLIC ACID`). Salt suffixes are stripped only when a
canonical entry is known, so salt names such as `SODIUM CHLORIDE` remain intact.

`src/drug_norm/graph_resolution.py` builds a deterministic edge list. Rows are
blocked by the first two letters of the sorted synonym-normalized ingredient
list; exact `gSrvCode` groups are also compared so code identity is never lost
when the parsed ingredients differ. No embeddings, LLMs, or probabilistic
models are used.

| Rule | Match | Weight |
|---|---|---:|
| W1 | Exact `gSrvCode` | 1.00 |
| W2 | Exact L2 signature: ingredients + strength + form + route | 0.98 |
| W3 | Synonym-normalized L2 signature | 0.95 |
| W4 | Synonym-normalized ingredients + form, strength within ±5% | 0.85 |
| W5 | Same product, different pack size; pack size removed from identity | 0.90 |
| W6 | Same molecule + form + route, different strengths | 0.80 |
| W7 | Brand-prefix match, molecule + form, strength within ±20% | 0.75 |

`build_clusters(edges, threshold=0.85)` filters edges below the threshold and
creates clusters. Isolated nodes become singleton clusters. Because pure
connected components can still bridge two nodes through a third node, the
implementation applies a deterministic threshold-complete guard inside each
connected component: a node joins a subgroup only when it has threshold edges to
every existing member. This is what the `test_threshold_prevents_transitive_overmerge`
acceptance test requires.

`select_canonical_name()` ranks a cluster by: (1) 26.pdf/IRC match, (2) populated
`gSrvCode`, (3) frequency of the exact normalized name, (4) structured
completeness (strength + form + route), and (5) alphabetical name.

Run the exporter with:

```bash
python scripts/export_deliverable_v3.py --artifacts out_v2_full --out out_v3_full/deliverable
```

It writes `drug_master.csv`, `drug_mapping.csv`,
`graph_resolution_summary.json`, and `task_c_verification.json`. The mapping
covers all 32,290 in-scope rows and 11,101 review rows after excluding 15,977
out-of-scope rows. W5 merges pack sizes into one canonical row and records
`pack_size_variants`. W6 keeps strengths as separate canonical rows but assigns
them a shared `parent_concept_id` and records `strength_variants`. The output
also carries `category`, `is_searchable`, and `brand_variants`. Missing categories
are filled with `drug` so every deliverable row has a UI-safe category string.
Mass-only pack units such as `15 G` and `15 g` are normalized to the same
strength token during comparison. Tamin codes are read and written as strings,
preserving zero padding.
