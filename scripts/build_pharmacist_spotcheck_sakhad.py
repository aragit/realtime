#!/usr/bin/env python3
"""Build a deterministic stratified pharmacist spot-check for Sakhad."""

from __future__ import annotations

import argparse
import hashlib
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

DEFAULT_OUT_DIR = ROOT / "out_v4_sakhad"
DEFAULT_SEED = 20240607

#: Ordered strata with target row counts.  First claim wins; rows are unique.
STRATA = (
    ("blank_parent", 5),
    ("parent_then_name_merge", 40),
    ("name_form_self_parent", 30),
    ("supplement", 30),
    ("device_supplies", 25),
    ("cosmetic", 20),
    ("large_cluster", 20),
    ("oos_non_searchable", 25),
)

OUTPUT_COLUMNS = [
    "drug_code",
    "raw_name",
    "parent_code",
    "parent_name",
    "canonical_id",
    "preferred_name",
    "category",
    "is_searchable",
    "match_method",
    "cluster_size",
    "stratum",
    "reviewer_ok",
    "reviewer_notes",
]


def _read(path):
    return pd.read_csv(path, dtype=str, keep_default_na=False)


def _stable_pick(rows, quota, seed):
    ordered = sorted(
        rows,
        key=lambda row: hashlib.sha256(
            f"{seed}:{row['drug_code']}".encode("utf-8")
        ).hexdigest(),
    )
    return ordered[:quota]


def _one_per_canonical(rows):
    picked = {}
    for row in sorted(rows, key=lambda item: (item["canonical_id"], item["drug_code"])):
        picked.setdefault(row["canonical_id"], row)
    return list(picked.values())


def load_frames(out_dir):
    out_dir = Path(out_dir)
    mapping = _read(out_dir / "mapping.csv")
    master = _read(out_dir / "master.csv")
    keep = ["canonical_id", "preferred_name", "cluster_size"]
    merged = mapping.merge(master[keep], on="canonical_id", how="left")
    merged["cluster_size"] = pd.to_numeric(
        merged["cluster_size"], errors="coerce"
    ).fillna(0).astype(int)
    return mapping, master, merged


def build_spotcheck(out_dir, seed=DEFAULT_SEED):
    _mapping, master, merged = load_frames(out_dir)
    rows = merged.to_dict("records")
    selected_codes = set()
    selected = []

    top_canonicals = list(
        master.assign(
            _size=pd.to_numeric(master["cluster_size"], errors="coerce").fillna(0)
        )
        .sort_values(
            ["_size", "preferred_name", "canonical_id"],
            ascending=[False, True, True],
        )
        .head(50)["canonical_id"]
    )

    def candidates(stratum):
        available = [row for row in rows if row["drug_code"] not in selected_codes]
        if stratum == "parent_then_name_merge":
            return [
                row for row in available
                if row["match_method"] == "parent_then_name" and row["cluster_size"] >= 2
            ]
        if stratum == "name_form_self_parent":
            return [row for row in available if row["match_method"] == "name_form"]
        if stratum == "supplement":
            return [row for row in available if row["category"] == "supplement"]
        if stratum == "device_supplies":
            return [
                row for row in available
                if row["category"] == "device" or "ملزومات" in row["raw_name"]
            ]
        if stratum == "cosmetic":
            return [row for row in available if row["category"] == "cosmetic"]
        if stratum == "large_cluster":
            return _one_per_canonical(
                [row for row in available if row["canonical_id"] in top_canonicals]
            )
        if stratum == "oos_non_searchable":
            return [row for row in available if row["is_searchable"] == "FALSE"]
        if stratum == "blank_parent":
            return [row for row in available if row["parent_code"] == ""]
        return []

    for stratum, quota in STRATA:
        for row in _stable_pick(candidates(stratum), quota, seed):
            if row["drug_code"] in selected_codes:
                continue
            selected_codes.add(row["drug_code"])
            selected.append({**row, "stratum": stratum})

    order = {name: position for position, (name, _quota) in enumerate(STRATA)}
    selected.sort(
        key=lambda row: (
            order.get(row["stratum"], len(order)),
            row["drug_code"],
        )
    )
    frame = pd.DataFrame(selected, columns=OUTPUT_COLUMNS)
    frame["reviewer_ok"] = ""
    frame["reviewer_notes"] = ""
    return frame, dict(frame["stratum"].value_counts())


def _write_readme(path, out_dir, strata_counts):
    rows = [
        "# Pharmacist spot-check: Sakhad",
        "",
        f"This workbook is a deterministic stratified clinical sign-off sample from "
        f"`{Path(out_dir).name}`. It does not change `mapping.csv` or `master.csv`.",
        "Use the `stratum` column to filter.",
        "",
        "## Files",
        "",
        "- `pharmacist_spotcheck.csv` — UTF-8 CSV; codes are strings and keep leading zeros.",
        "- `pharmacist_spotcheck.xlsx` — same rows for Excel review.",
        "",
        "## How to review",
        "",
        "1. Review each row against the Sakhad raw name and its canonical/category.",
        "2. Set `reviewer_ok` to **Y** if the row is acceptable as-is.",
        "3. Set `reviewer_ok` to **N** if it needs correction, and explain in",
        "   `reviewer_notes`. State whether it is a wrong merge or a wrong category.",
        "4. Leave `reviewer_ok` blank if the row has not been reviewed yet.",
        "5. Do not edit the source columns; add notes only in the reviewer fields.",
        "",
        "## Identity modes",
        "",
        "- `parent_then_name` — rows sharing a non-self parent code, form qualifiers,",
        "  and strength bucket share one `S4_*` canonical.",
        "- `name_form` — self-parent or blank-parent rows use normalized name + form",
        "  qualifiers + strength bucket.",
        "",
        "Coverage fields are display-only and are never used for identity or category.",
        "Do not change or reformat `drug_code`; leading zeros are intentional.",
        "",
        "## Sample strata",
        "",
        "| Stratum | Rows |",
        "| --- | ---: |",
    ]
    for name, _quota in STRATA:
        rows.append(f"| {name} | {int(strata_counts.get(name, 0))} |")
    rows += [
        f"| **Total** | **{sum(int(v) for v in strata_counts.values())}** |",
        "",
    ]
    Path(path).write_text("\n".join(rows), encoding="utf-8")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default=str(DEFAULT_OUT_DIR),
                        help="Sakhad deliverable directory")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    args = parser.parse_args(argv)

    out_dir = Path(args.out)
    frame, strata_counts = build_spotcheck(out_dir, seed=args.seed)

    frame.to_csv(
        out_dir / "pharmacist_spotcheck.csv", index=False, encoding="utf-8-sig"
    )
    with pd.ExcelWriter(out_dir / "pharmacist_spotcheck.xlsx", engine="openpyxl") as writer:
        frame.to_excel(writer, sheet_name="spotcheck", index=False)
    _write_readme(out_dir / "PHARMACIST_README.md", out_dir, strata_counts)

    print(f"spotcheck rows: {len(frame)}")
    for name, _quota in STRATA:
        print(f"{name}: {int(strata_counts.get(name, 0))}")
    print(f"wrote: {out_dir / 'pharmacist_spotcheck.csv'}")
    print(f"wrote: {out_dir / 'pharmacist_spotcheck.xlsx'}")
    print(f"wrote: {out_dir / 'PHARMACIST_README.md'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
