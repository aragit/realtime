#!/usr/bin/env python3
"""Export full Tamin unified catalog for app/QA handoff.

One row per tamin_wsSrvCode (59368). Joins mapping + master.
Does not modify inputs.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

EXPECTED_ROWS = 59368


def _truthy(series: pd.Series) -> pd.Series:
    return (
        series.fillna("")
        .astype(str)
        .str.strip()
        .str.casefold()
        .isin({"1", "true", "yes", "y", "t"})
    )


def load_csv(path: Path) -> pd.DataFrame:
    return pd.read_csv(path, dtype=str, keep_default_na=False)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--mapping",
        default="out_v4/mapping.csv",
        help="path to mapping.csv",
    )
    parser.add_argument(
        "--master",
        default="out_v4/master.csv",
        help="path to master.csv",
    )
    parser.add_argument(
        "--out-dir",
        default="deliverables",
        help="output directory",
    )
    args = parser.parse_args()

    mapping_path = Path(args.mapping)
    master_path = Path(args.master)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    if not mapping_path.exists():
        raise SystemExit(f"missing mapping: {mapping_path}")
    if not master_path.exists():
        raise SystemExit(f"missing master: {master_path}")

    mapping = load_csv(mapping_path)
    master = load_csv(master_path)

    # master: one row per canonical_id
    master_u = master.drop_duplicates("canonical_id", keep="first")

    master_cols = [
        c
        for c in [
            "canonical_id",
            "preferred_name",
            "ingredients",
            "strength",
            "form",
            "route",
            "form_qualifiers",
            "category",
            "is_searchable",
            "verification_status",
            "registry_generic_code",
            "parent_concept_id",
            "cluster_size",
            "has_registry_match",
            "previous_canonical_ids",
        ]
        if c in master_u.columns
    ]
    master_u = master_u[master_cols]

    # Prefer mapping fields for category/searchable/registry/form_qualifiers when both exist
    m = mapping.merge(
        master_u,
        on="canonical_id",
        how="left",
        suffixes=("_map", "_mst"),
    )

    def coalesce(map_col: str, mst_col: str) -> pd.Series:
        if map_col in m.columns and mst_col in m.columns:
            a = m[map_col].fillna("").astype(str)
            b = m[mst_col].fillna("").astype(str)
            return a.where(a.str.strip() != "", b)
        if map_col in m.columns:
            return m[map_col]
        if mst_col in m.columns:
            return m[mst_col]
        return pd.Series([""] * len(m))

    out = pd.DataFrame(
        {
            "tamin_wsSrvCode": m.get("tamin_wsSrvCode", ""),
            "raw_tamin_name": m.get("raw_tamin_name", ""),
            "canonical_id": m.get("canonical_id", ""),
            "preferred_name": m.get("preferred_name", ""),
            "category": coalesce("category_map", "category_mst")
            if "category_map" in m.columns or "category_mst" in m.columns
            else m.get("category", ""),
            "is_searchable": coalesce("is_searchable_map", "is_searchable_mst")
            if "is_searchable_map" in m.columns or "is_searchable_mst" in m.columns
            else m.get("is_searchable", ""),
            "parent_concept_id": coalesce("parent_concept_id_map", "parent_concept_id_mst")
            if "parent_concept_id_map" in m.columns or "parent_concept_id_mst" in m.columns
            else m.get("parent_concept_id", ""),
            "registry_generic_code": coalesce(
                "registry_generic_code_map", "registry_generic_code_mst"
            )
            if "registry_generic_code_map" in m.columns
            or "registry_generic_code_mst" in m.columns
            else m.get("registry_generic_code", ""),
            "form_qualifiers": coalesce("form_qualifiers_map", "form_qualifiers_mst")
            if "form_qualifiers_map" in m.columns or "form_qualifiers_mst" in m.columns
            else m.get("form_qualifiers", ""),
            "ingredients": m.get("ingredients", ""),
            "strength": m.get("strength", ""),
            "form": m.get("form", ""),
            "route": m.get("route", ""),
            "cluster_size": m.get("cluster_size", ""),
            "match_method": m.get("match_method", ""),
            "match_confidence": m.get("match_confidence", ""),
            "bucket": m.get("bucket", ""),
            "verification_status": m.get("verification_status", ""),
            "srvBimSw": m.get("srvBimSw", ""),
            "covStatus": m.get("covStatus", ""),
            "previous_canonical_id": m.get("previous_canonical_id", ""),
        }
    )

    # --- validations ---
    n = len(out)
    n_codes = out["tamin_wsSrvCode"].nunique()
    missing_master = out["preferred_name"].fillna("").astype(str).str.strip().eq("").sum()
    # if preferred_name empty, still count canonicals missing from master join
    missing_join = (~out["canonical_id"].isin(master_u["canonical_id"])).sum()

    print(f"rows: {n}")
    print(f"unique tamin_wsSrvCode: {n_codes}")
    print(f"canonical_ids missing from master join: {missing_join}")

    if n != EXPECTED_ROWS:
        raise SystemExit(f"FAIL conservation: rows {n} != {EXPECTED_ROWS}")
    if n_codes != EXPECTED_ROWS:
        raise SystemExit(f"FAIL unique codes: {n_codes} != {EXPECTED_ROWS}")
    if missing_join:
        raise SystemExit(f"FAIL {missing_join} canonical_ids not in master")

    # ensure codes stayed strings (leading zeros)
    sample = out.loc[out["tamin_wsSrvCode"].astype(str).str.fullmatch(r"0\d+"), "tamin_wsSrvCode"]
    if len(sample) and sample.astype(str).str.startswith("0").all():
        print("leading-zero codes: preserved (sample OK)")

    cat = out["category"].fillna("").str.strip().str.casefold()
    searchable = _truthy(out["is_searchable"])
    tmp = out.assign(_cat=cat, _s=searchable)
    print("\n--- codes by category × is_searchable ---")
       
    cross_codes = (
        tmp.groupby(["_cat", "_s"], dropna=False)
        .size()
        .unstack(fill_value=0)
        .rename(columns={False: "not_searchable", True: "searchable"})
    )
    print(cross_codes)

    print("\n--- concepts by category × is_searchable ---")
    cross_concepts = (
        tmp.groupby(["_cat", "_s", "canonical_id"], dropna=False)
        .size()
        .reset_index(name="n")
        .groupby(["_cat", "_s"], dropna=False)
        .size()
        .unstack(fill_value=0)
        .rename(columns={False: "not_searchable", True: "searchable"})
    )
    print(cross_concepts)

    drug = cat == "drug"
    drug_searchable_concepts = out.loc[drug & searchable, "canonical_id"].nunique()
    drug_non_searchable_concepts = out.loc[drug & ~searchable, "canonical_id"].nunique()
    print(
        f"\ndrug concepts searchable={drug_searchable_concepts} "
        f"non_searchable={drug_non_searchable_concepts} "
        f"total={out.loc[drug, 'canonical_id'].nunique()}"
    )

    out_path = out_dir / "tamin_unified_catalog_59368.csv"
    out.to_csv(out_path, index=False, encoding="utf-8-sig")
    print(f"\nwrote {out_path}")

    # concept-level file (search bar lines)
    concept = (
        out.sort_values(["canonical_id", "tamin_wsSrvCode"])
        .groupby("canonical_id", as_index=False)
        .agg(
            preferred_name=("preferred_name", "first"),
            category=("category", "first"),
            is_searchable=("is_searchable", "first"),
            parent_concept_id=("parent_concept_id", "first"),
            registry_generic_code=("registry_generic_code", "first"),
            ingredients=("ingredients", "first"),
            strength=("strength", "first"),
            form=("form", "first"),
            route=("route", "first"),
            form_qualifiers=("form_qualifiers", "first"),
            cluster_size=("cluster_size", "first"),
            verification_status=("verification_status", "first"),
            example_tamin_wsSrvCode=("tamin_wsSrvCode", "first"),
            example_covStatus=("covStatus", "first"),
            n_codes=("tamin_wsSrvCode", "count"),
        )
    )
    concept_path = out_dir / "tamin_concepts_49719.csv"
    concept.to_csv(concept_path, index=False, encoding="utf-8-sig")
    print(f"wrote {concept_path} rows={len(concept)}")

    summary_path = out_dir / "tamin_unified_catalog_SUMMARY.md"
    summary_path.write_text(
        "\n".join(
            [
                "# Tamin unified catalog export",
                "",
                f"- mapping rows: {n}",
                f"- unique codes: {n_codes}",
                f"- concepts: {len(concept)}",
                f"- drug concepts searchable: {drug_searchable_concepts}",
                f"- drug concepts non-searchable: {drug_non_searchable_concepts}",
                f"- drug concepts total: {out.loc[drug, 'canonical_id'].nunique()}",
                "",
                "preferred_name = doctor-facing standardized label.",
                "tamin_wsSrvCode = billing code (string, keep leading zeros).",
                "is_searchable = pipeline UI gate (app may override by category).",
                "",
                f"Files: `{out_path.name}`, `{concept_path.name}`",
                "",
            ]
        ),
        encoding="utf-8",
    )
    print(f"wrote {summary_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())