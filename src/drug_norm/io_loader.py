"""Strict-string loaders and column mapping for insurer drug tables."""

import os
import re

import numpy as np
import pandas as pd

from .text_norm import is_placeholder, norm_fa

COLUMN_PATTERNS = {
    "wsSrvCode": [r"wssrvcode", r"کد دارو در تامین", r"کد دارو در تأمین"],
    "gSrvCode": [r"gsrvcode", r"کد ژنریک"],
    "name": [r"^name$", r"نام دارو", r"drug_?name"],
    "srvBimSw": [r"srvbimsw", r"کد پوشش"],
    "covStatus": [r"covstatus", r"وضعیت پوشش"],
}


def map_columns(cols):
    """Map Persian/English source headers to canonical audit column names."""
    mapping = {}
    for key, pats in COLUMN_PATTERNS.items():
        for c in cols:
            cn = norm_fa(c).lower().strip()
            if any(re.search(p, cn) for p in pats):
                mapping[key] = c
                break
    missing = [k for k in ("wsSrvCode", "gSrvCode", "name") if k not in mapping]
    if missing:
        raise SystemExit(f"Could not map required columns {missing}. Found columns: {list(cols)}")
    return mapping


def load_tamin(path, sheet=None):
    """Load an Excel/CSV drug table as strings without destroying leading zeros."""
    ext = os.path.splitext(str(path))[1].lower()
    if ext in (".xlsx", ".xlsm", ".xls"):
        df = pd.read_excel(path, sheet_name=sheet if sheet is not None else 0, dtype=str, keep_default_na=False)
    else:
        df = pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8-sig")
    mapping = map_columns(df.columns)
    out = pd.DataFrame({k: df[v] for k, v in mapping.items()})
    for c in ("wsSrvCode", "gSrvCode", "name", "srvBimSw", "covStatus"):
        if c not in out:
            out[c] = ""
        out[c] = out[c].astype(str).str.strip()
    for c in ("wsSrvCode", "gSrvCode", "srvBimSw"):
        out[c] = out[c].map(lambda v: "" if is_placeholder(v) else v)
        out[c] = out[c].str.replace(r"\.0$", "", regex=True)
    out["row_id"] = np.arange(len(out))
    return out, mapping
