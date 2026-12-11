# PR: feat/sakhad-adapter

## Summary

Adds a Sakhad tenant path alongside the existing Tamin pipeline without
changing Tamin identity, defaults, or `out_v4/` deliverables.

- **Phase 1** — multi-tenant adapter seam: common schema, Tamin adapter, Sakhad
  adapter reading `Sakhad-drugs.xlsx` into string-safe common records.
- **Phase 2** — Sakhad identity + emit:
  - `parent_then_name` identity key;
  - deterministic `S4_*` canonical IDs and `P4S_*` parent families;
  - scope classifier reuse plus Sakhad `SUPPLEMENT` / `مكمل` / herbal /
    `ملزومات` tags;
  - writes `out_v4_sakhad/{mapping,master,variant,oos,report}`.
- **Phase 2b** — handoff parity:
  - source-aware evaluation (`evaluate_v4.py --source sakhad`, plus
    `evaluate_sakhad.py`);
  - Sakhad invariants with `drug_code` and expected total `30140`;
  - deterministic stratified `pharmacist_spotcheck.csv/.xlsx` + README;
  - app handoff docs and PR notes.

## Identity rules

For every Sakhad common record:

- normalize `raw_name` with `normalized_name`; derive `form_qualifiers`;
- parse a best-effort strength bucket;
- if `parent_code` is present and different from `raw_code`:
  `("parent", parent_code, form_qualifiers, strength_bucket)`;
- otherwise (self-parent or blank parent):
  `("name", normalized_name, form_qualifiers, strength_bucket)`.

Different strengths and different form qualifiers never merge. Coverage fields
never enter identity or category decisions. Tamin `gSrvCode`/registry fallback
logic is not reused for Sakhad.

## Conservation

Full `Sakhad-drugs.xlsx` run:

- input rows: `30140`
- unique `drug_code`: `30140`
- mapping rows: `30140`
- conservation delta: `0`
- mixed-category canonicals: `0`
- searchable cleaning/food rows: `0`

## Tamin safety

- Tamin default CLI still runs the existing `build_reseed` path.
- Tamin identity, weights, and `out_v4/` contract are unchanged.
- A Tamin reseed to a temp directory was byte-identical to `out_v4/`.
- A Sakhad run does not write under `out_v4/`.

## Commands

```bash
# Sakhad reseed
python scripts/reseed_v4.py --source sakhad \
  --input Sakhad-drugs.xlsx --out out_v4_sakhad

# Sakhad evaluation (invariants, scope, optional pair queue)
python scripts/evaluate_v4.py --source sakhad \
  --out out_v4_sakhad --eval-dir out_v4_sakhad/evals --pairs

# Pharmacist sample
python scripts/build_pharmacist_spotcheck_sakhad.py --out out_v4_sakhad

# Tests
pytest -o addopts='' -q \
  tests/test_pregraph_gates.py tests/test_reseed_invariants.py \
  tests/test_eval_invariants.py tests/test_adapters_sakhad.py \
  tests/test_sakhad_reseed.py tests/test_eval_sakhad.py
```

## Notes / follow-ups

- Sakhad registry metrics are informational only; low registry coverage is not
  a hard failure.
- Searchable supplement/device counts are product-policy decisions, visible in
  `scope_metrics.json`.
- Generated `out_v4_sakhad/` artifacts are not committed (git-ignored).
- Do not merge to `main` until review; this branch continues `feat/sakhad-adapter`.
