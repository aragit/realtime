#!/usr/bin/env python3
"""Build the full SQLite database used by the stakeholder demo UI."""

import json
import sqlite3
from pathlib import Path

import pandas as pd

DEMO_DIR = Path(__file__).resolve().parent
REPO_ROOT = DEMO_DIR.parent
MASTER_CSV = REPO_ROOT / "out_v3_full" / "deliverable" / "drug_master.csv"
MAPPING_CSV = REPO_ROOT / "out_v3_full" / "deliverable" / "drug_mapping.csv"
SOURCE_VARIANTS_CSV = REPO_ROOT / "out_v2_full" / "deliverable" / "doctor_code_variants.csv"
DB_PATH = DEMO_DIR / "demo.db"

EXPECTED_OLD_ROWS = 59_368
EXPECTED_MASTER_ROWS = 26_231
EXPECTED_MAPPING_ROWS = 43_391

RAW_NAME_COLUMN_CANDIDATES = (
    "raw_tamin_name",
    "name_raw",
    "name",
    "raw_name",
    "drug_name",
    "tamin_name",
    "product_name",
)
TAMIN_CODE_COLUMN_CANDIDATES = (
    "tamin_wsSrvCode",
    "wsSrvCode",
    "tamin_ws_srv_code",
    "ws_srv_code",
    "tamin_code",
)
GSRVCODE_COLUMN = "gSrvCode"
MISSING_GSRVCODE = "—"


def read_csv(path):
    if not path.exists():
        raise FileNotFoundError(f"Required input not found: {path}")
    return pd.read_csv(path, dtype=str, keep_default_na=False)


def print_columns(dataframe):
    print(f"{SOURCE_VARIANTS_CSV.name} columns ({len(dataframe.columns)}):")
    for index, column in enumerate(dataframe.columns, start=1):
        print(f"  {index:>2}. {column!r}")


def find_column(dataframe, candidates):
    exact_columns = {column: column for column in dataframe.columns}
    lower_columns = {column.lower(): column for column in dataframe.columns}

    for candidate in candidates:
        if candidate in exact_columns:
            return exact_columns[candidate]
        if candidate.lower() in lower_columns:
            return lower_columns[candidate.lower()]
    return None


def find_raw_name_column(dataframe):
    column = find_column(dataframe, RAW_NAME_COLUMN_CANDIDATES)
    if column is not None:
        return column

    name_like = [column for column in dataframe.columns if "name" in column.lower()]
    if len(name_like) == 1:
        return name_like[0]

    raw_like = [column for column in name_like if "raw" in column.lower()]
    if len(raw_like) == 1:
        return raw_like[0]

    raise ValueError(
        "Could not identify the raw drug name column. "
        f"Available columns: {list(dataframe.columns)}"
    )


def find_tamin_code_column(dataframe):
    column = find_column(dataframe, TAMIN_CODE_COLUMN_CANDIDATES)
    if column is not None:
        return column

    raise ValueError(
        "Could not identify the Tamin service-code column. "
        f"Available columns: {list(dataframe.columns)}"
    )


def build_old_table():
    old = read_csv(SOURCE_VARIANTS_CSV)
    print_columns(old)

    code_column = find_tamin_code_column(old)
    name_column = find_raw_name_column(old)
    gsrvcode_column = find_column(old, (GSRVCODE_COLUMN,))

    rename_map = {}
    if code_column != "tamin_wsSrvCode":
        rename_map[code_column] = "tamin_wsSrvCode"
    if name_column != "raw_tamin_name":
        rename_map[name_column] = "raw_tamin_name"
    if gsrvcode_column is not None and gsrvcode_column != GSRVCODE_COLUMN:
        rename_map[gsrvcode_column] = GSRVCODE_COLUMN

    if rename_map:
        old = old.rename(columns=rename_map)

    old["tamin_wsSrvCode"] = old["tamin_wsSrvCode"].astype(str)
    if GSRVCODE_COLUMN in old.columns:
        old[GSRVCODE_COLUMN] = old[GSRVCODE_COLUMN].astype(str)
        gsrvcode_status = f"found in {gsrvcode_column!r}"
    else:
        old[GSRVCODE_COLUMN] = MISSING_GSRVCODE
        gsrvcode_status = f"missing; filled with {MISSING_GSRVCODE!r}"

    print(f"  raw name column: {name_column!r}")
    print(f"  Tamin code column: {code_column!r}")
    print(f"  gSrvCode: {gsrvcode_status}")

    mapping = read_csv(MAPPING_CSV)
    category_by_code = (
        mapping.drop_duplicates("tamin_wsSrvCode")
        .set_index("tamin_wsSrvCode")["category"]
    )
    old["category"] = (
        old["tamin_wsSrvCode"].map(category_by_code).fillna("out_of_scope")
    )
    return old


def build_aliases(mapping):
    aliases = (
        mapping.groupby("canonical_id")["raw_tamin_name"]
        .apply(lambda values: json.dumps(sorted(set(values)), ensure_ascii=False))
        .rename("aliases")
    )
    return aliases


def main():
    old_tamin_raw = build_old_table()
    master = read_csv(MASTER_CSV)
    mapping = read_csv(MAPPING_CSV)

    new_master = master.merge(
        build_aliases(mapping),
        left_on="canonical_id",
        right_index=True,
        how="left",
    )
    new_master["aliases"] = new_master["aliases"].fillna("[]")
    new_mapping = mapping.copy()

    if len(old_tamin_raw) != EXPECTED_OLD_ROWS:
        raise ValueError(
            f"Expected {EXPECTED_OLD_ROWS} old rows, got {len(old_tamin_raw)}"
        )
    if len(new_master) != EXPECTED_MASTER_ROWS:
        raise ValueError(
            f"Expected {EXPECTED_MASTER_ROWS} master rows, got {len(new_master)}"
        )
    if len(new_mapping) != EXPECTED_MAPPING_ROWS:
        raise ValueError(
            f"Expected {EXPECTED_MAPPING_ROWS} mapping rows, got {len(new_mapping)}"
        )

    if DB_PATH.exists():
        DB_PATH.unlink()

    with sqlite3.connect(DB_PATH) as connection:
        old_tamin_raw.to_sql("old_tamin_raw", connection, if_exists="replace", index=False)
        new_master.to_sql("new_master", connection, if_exists="replace", index=False)
        new_mapping.to_sql("new_mapping", connection, if_exists="replace", index=False)
        connection.execute(
            "CREATE INDEX idx_old_tamin_code ON old_tamin_raw(tamin_wsSrvCode)"
        )
        connection.execute(
            "CREATE INDEX idx_old_tamin_name ON old_tamin_raw(raw_tamin_name)"
        )
        connection.execute(
            "CREATE INDEX idx_new_master_id ON new_master(canonical_id)"
        )
        connection.execute(
            "CREATE INDEX idx_new_mapping_code ON new_mapping(tamin_wsSrvCode)"
        )
        connection.execute(
            "CREATE INDEX idx_new_mapping_canonical ON new_mapping(canonical_id)"
        )

    zytiga_aliases = json.loads(
        new_master.loc[new_master["canonical_id"] == "DRUG_000095", "aliases"].iloc[0]
    )
    if not any("ZYTIGA" in alias.upper() for alias in zytiga_aliases):
        raise ValueError("Expected a ZYTIGA alias for DRUG_000095")

    print(f"Created {DB_PATH}")
    print(f"  old_tamin_raw: {len(old_tamin_raw):,} rows")
    print(f"  new_master:    {len(new_master):,} rows")
    print(f"  new_mapping:   {len(new_mapping):,} rows")
    print(f"  DRUG_000095 aliases kept for matching: {len(zytiga_aliases)}")


if __name__ == "__main__":
    main()
