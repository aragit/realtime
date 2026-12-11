# Tamin Before/After Demo UI

A self-contained Streamlit demo that compares the old raw Tamin search with the
new unified drug catalog. It uses the **full dataset** in SQLite, not a sample:

- 59,368 raw Tamin rows
- 43,391 Tamin-to-canonical mappings
- 26,231 unified concepts

The demo does not modify the pipeline, tests, or any source CSV.

## Run

```bash
cd demo_ui
python generate_demo_db.py
streamlit run app.py
```

Open the URL printed by Streamlit (usually `http://localhost:8501`).

If dependencies are missing, install them locally:

```bash
pip install -r requirements.txt
```

## Search behavior

- **Old System:** `st.selectbox` with all unique raw Tamin names. Selecting one
  shows the matching raw Tamin row(s).
- **New System:** `st.text_input` search bar that checks both `preferred_name`
  and the JSON `aliases` column. Results are grouped by parent concept, with a
  strength selector inside each card. A matched brand is shown in the card title.
- **Side-by-Side:** compare both search experiences at once. The New System
  defaults to `ZYTIGA` so the grouped ABIRATERONE card is visible immediately.

## Demo scenarios

| Type this | Old system | New system |
| --- | --- | --- |
| `Zytiga` | Select the raw row containing `[ZYTIGA]` | One card titled `ABIRATERONE ACETATE TABLET ORAL (Zytiga)` |
| `ACDIN` | Select `15 G` or `15 g` raw rows | Maps to `DRUG_000140` |
| `ABIRATERONE` | See raw brand variants with brackets | Clean title without a brand suffix |

Each grouped card includes a strength selector and an expander with the mapped
Tamin codes, available brands, and strengths for the selected strength.

## Database tables

`demo_ui/demo.db` contains three full-data tables:

- `old_tamin_raw`: every column from `doctor_code_variants.csv`, with
  `wsSrvCode` renamed to `tamin_wsSrvCode`, `name_raw` renamed to
  `raw_tamin_name`, plus a `category` column.
- `new_master`: every column from `drug_master.csv`, plus a JSON-encoded
  `aliases` column containing all raw Tamin names mapped to that canonical ID.
  The New System text search uses these aliases but displays only clean names.
- `new_mapping`: the full `drug_mapping.csv`.

The New System only offers searchable catalog entries; non-searchable items such
as cleaning products remain in the database but are excluded from its search
options.

## Inputs

The generator reads, but never writes:

- `out_v2_full/deliverable/doctor_code_variants.csv`
- `out_v3_full/deliverable/drug_master.csv`
- `out_v3_full/deliverable/drug_mapping.csv`

Run `python generate_demo_db.py` after the pipeline outputs change to rebuild
`demo_ui/demo.db`.
