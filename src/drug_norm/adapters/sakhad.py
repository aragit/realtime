"""Sakhad adapter: read Sakhad-drugs.xlsx and emit common schema records."""

from __future__ import annotations

import pandas as pd
from pathlib import Path

from drug_norm.schema import coerce_record, REQUIRED_KEYS

DEFAULT_SAKHAD = Path("Sakhad-drugs.xlsx")

#: Internal key → accepted Persian headers (production file and test fixture).
#: The first matching header wins; aliases keep the adapter additive.
_SAKHAD_COL_MAP = {
    "raw_code": ("کد ملی دارو (IRC/nationalNumber)",),
    "raw_name": ("نام کامل",),
    "parent_code": ("کد ملی والد (ژنریک)",),
    "parent_name": ("نام والد",),
    "form_code": ("کد شکل دارویی", "کد شکل Daruei"),
    "coverage_code": ("کد پوشش (isCovered)", "کدCoverage (isCovered)"),
    "coverage_status": ("وضعیت پوشش", "وضعیتCoverage"),
}


def _cell(row, key):
    for header in _SAKHAD_COL_MAP[key]:
        if header in row.index:
            return str(row[header]).strip()
    return ""


def _load_xlsx(sakhad_path: Path) -> pd.DataFrame:
    """Read Sakhad Excel file, forcing all code-like columns to str dtype."""
    df = pd.read_excel(sakhad_path, dtype=str, keep_default_na=False)
    # Coerce every column to str so leading zeros are preserved
    for col in df.columns:
        df[col] = df[col].astype(str)
    return df


def load(sakhad_path: str | Path | None = None) -> list[dict]:
    """Load Sakhad rows and emit common schema records with ``source="sakhad"``.

    Parameters
    ----------
    sakhad_path : path-like or None
        Path to ``Sakhad-drugs.xlsx``.  Defaults to ``Sakhad-drugs.xlsx`` at project root.

    Returns
    -------
    list[dict]
        Records conforming to :mod:`drug_norm.schema.REQUIRED_KEYS`.
    """
    path = Path(sakhad_path) if sakhad_path else DEFAULT_SAKHAD
    df = _load_xlsx(path)
    records: list[dict] = []
    for _, row in df.iterrows():
        raw_code = _cell(row, "raw_code")
        raw_name = _cell(row, "raw_name")
        parent_code = _cell(row, "parent_code")
        parent_name = _cell(row, "parent_name")
        form_code = _cell(row, "form_code")
        coverage_code = _cell(row, "coverage_code")
        coverage_status = _cell(row, "coverage_status")
        raw_record = {
            "source": "sakhad",
            "raw_code": raw_code,
            "raw_name": raw_name,
            "parent_code": parent_code,
            "parent_name": parent_name,
            "form_code": form_code,
            "coverage_code": coverage_code,
            "coverage_status": coverage_status,
            "extra": {},
        }
        records.append(coerce_record(raw_record))
    return records
