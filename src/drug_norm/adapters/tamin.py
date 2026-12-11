"""Tamin adapter: read Tamin CSV and emit common schema records."""

from __future__ import annotations

import gzip
from pathlib import Path

from drug_norm.schema import coerce_record, REQUIRED_KEYS

DEFAULT_TAMIN = Path("tamin.csv.gz")


def _read_tamin(tamin_path: Path) -> list[dict]:
    """Read tamin.csv.gz and return a list of raw row dicts."""
    with gzip.open(tamin_path, "rt", encoding="utf-8") as f:
        frame = __import__("pandas").read_csv(f, dtype=str, keep_default_na=False)
    frame = frame.drop_duplicates("tamin_drug_code", keep="first")
    return frame.to_dict("records")


def load(tamin_path: str | Path | None = None) -> list[dict]:
    """Load Tamin rows and emit common schema records with ``source="tamin"``.

    Parameters
    ----------
    tamin_path : path-like or None
        Path to ``tamin.csv.gz``.  Defaults to ``tamin.csv.gz`` at project root.

    Returns
    -------
    list[dict]
        Records conforming to :mod:`drug_norm.schema.REQUIRED_KEYS`.
    """
    path = Path(tamin_path) if tamin_path else DEFAULT_TAMIN
    rows = _read_tamin(path)
    records: list[dict] = []
    for row in rows:
        raw_code = str(row.get("tamin_drug_code", "")).strip()
        raw_name = str(row.get("drug_name", "")).strip()
        coverage_code = str(row.get("tamin_coverage_code", "")).strip()
        coverage_status = str(row.get("tamin_coverage_status", "")).strip()
        # parent_code may be copied from generic_code as pure data copy;
        # it does NOT drive identity logic for Tamin.
        parent_code = str(row.get("generic_code", "")).strip()
        raw_record = {
            "source": "tamin",
            "raw_code": raw_code,
            "raw_name": raw_name,
            "parent_code": parent_code,
            "parent_name": "",
            "form_code": "",
            "coverage_code": coverage_code,
            "coverage_status": coverage_status,
            "extra": {},
        }
        records.append(coerce_record(raw_record))
    return records
