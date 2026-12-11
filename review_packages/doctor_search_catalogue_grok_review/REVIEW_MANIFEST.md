# Review Manifest - Doctor Search Catalogue for Grok Review

## Catalogue Files

| Filename | Source Path | Size (bytes) | SHA-256 Checksum | Row Count | Unique WS | Unique CCV2 |
|---|---|---|---|---|---|---|
| doctor_search_CLEAN_RESOLVED.csv | catalogue/doctor_search_CLEAN_RESOLVED.csv | 3998591 | e5db40663ac7197fddca964d01b51ffb3ec17f0333b04b83488366760f958fb9 | 14958 | 14958 | 4014 |
| doctor_search_PHARMACIST_REVIEW.csv | catalogue/doctor_search_PHARMACIST_REVIEW.csv | 7474889 | 59283e8f47e9c2ad494b2f2d6bdddff8b3f16153ff0727aa306a1bad7187fd16 | 21612 | 21612 | 16601 |
| doctor_search_NOT_RESOLVED.csv | catalogue/doctor_search_NOT_RESOLVED.csv | 60954 | e70a7f53d971957b03c9a623fc372aa71d9474085376c49facf9b4cea786c5cc | 241 | 241 | 86 |

## Supporting Data Files
| Filename | Size (bytes) | SHA-256 Checksum |
|---|---|---|| drug_scope_reconciliation.csv | 12679963 | 2d9cb20b9ca3fa462a84e80c8bcc861c7667a387918faf773ef2643ff29981a3 |
| drug_resolution_reconciliation.csv | 11345411 | fac423ce6907db0df04ee1c1d647f884b32aa8d81b4245273c0a7721c5f32f46 |
| multi_ingredient_drug_reconciliation.csv | 496460 | 56e248f788b0c5d02e706965ad9ae40cb02765d93185bbf0be20477f29dc364e |
| kpi_reconciliation_report.md | 8044 | e350cbf99038c0175914de34e85200fe566d48a329d9983c7bf3974af92e0b27 |
| kpi_reconciliation_summary.json | 4579 | 6d8cfd522a4af1e09fbb5af6a2ba7515f82d1b5c9aa7a21ae5d5f58d98562ed5 |
| drug_resolution_by_ws.csv | 11056348 | 61dcee45efbb870d16e13f755e65be697f405db22cb25bc71fac9abd86f9ab7a |
| drug_resolution_by_concept.csv | 6273816 | f9c62a45654834e54bf603f3fc3092b41f9577ce92eb537eff2b3edf24e40af5 |
| drug_resolution_kpi_report.md | 8650 | 5dea3c2e99a57bf3cf27e95d07dbc55c6e65af81773dd3e72b71d59f65a63aa7 |
| drug_resolution_kpi_summary.json | 4631 | f0f0c6e938cbf5311126b1900375132d673ffbcc78b0fef581985599b159ea44 |
| clinical_concepts_named.csv | 12724307 | 02d02c737729d11bb6b1730dcb10e590babcacc8bc94569375831ac8c6d5e49a |
| product_variants_named.csv | 11617561 | 1df6583395de790c74a2b48f4066c8f117e7cff0432ad07b7357751c5189edb0 |
| name_review_queue.csv | 10339638 | baa7220561f5524d0a0e9406d2df170bac840ce92925c63c40c2345ca7fa1cc8 |
| component_strength_impact.csv | 11016796 | 5aacc92b50a87c27c535fba779881a4cd9af4b0df7b0c8cbec56faf0e55f3862 |
| signature_version_impact.csv | 9501637 | ee9d1c3fcc4a5fa75192a21571306dd7538aebe2b9c73b8227421e7fe6874dd5 |

## Verification
- All catalogue CSV files copied without alteration from `out_v5_doctor_search_status/`.
- SHA-256 checksums verified against original source files.
- No source data transformations performed during packaging.
- Original output files at `out_v5_doctor_search_status/` remain unchanged.
