"""Registry-code coverage metrics for a v4 deliverable directory."""

import json
from pathlib import Path

import pandas as pd


def _read(path):
    return pd.read_csv(path, dtype=str, keep_default_na=False)


def _nonempty(series):
    return series.fillna("").astype(str).str.strip() != ""


def _pct(part, total):
    return round(100.0 * part / total, 2) if total else 0.0


def build_registry_metrics(out_dir, eval_dir, registry_path=None, source="tamin"):
    out_dir = Path(out_dir)
    eval_dir = Path(eval_dir)
    eval_dir.mkdir(parents=True, exist_ok=True)
    informational = source == "sakhad"

    mapping = _read(out_dir / "mapping.csv")
    master = _read(out_dir / "master.csv")

    mapping_total = len(mapping)
    if "registry_generic_code" in mapping:
        mapping_codes = mapping["registry_generic_code"]
    else:
        mapping_codes = pd.Series("", index=mapping.index, dtype=str)
    mapping_matched = int(_nonempty(mapping_codes).sum())

    master_total = len(master)
    if "registry_generic_code" in master:
        master_codes = master["registry_generic_code"]
    else:
        master_codes = pd.Series("", index=master.index, dtype=str)
    master_matched = int(_nonempty(master_codes).sum())

    result = {
        "source": source,
        "informational_only": informational,
        "registry_metrics_applicable": not informational,
        "mapping_rows": mapping_total,
        "mapping_rows_with_registry_code": mapping_matched,
        "mapping_registry_match_pct": _pct(mapping_matched, mapping_total),
        "mapping_registry_code_nonempty_pct": _pct(mapping_matched, mapping_total),
        "master_concepts": master_total,
        "master_concepts_with_registry_match": master_matched,
        "master_registry_match_pct": _pct(master_matched, master_total),
        "master_registry_code_nonempty_pct": _pct(master_matched, master_total),
    }
    (eval_dir / "registry_metrics.json").write_text(
        json.dumps(result, indent=2), encoding="utf-8"
    )
    return result
