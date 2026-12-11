#!/usr/bin/env python3
"""
Glinch Demo Export — Dirty Tamin product names vs standardized doctor-search concept names.

Reads v12.1 outputs and produces a flat, sorted CSV for stakeholder hand-off,
plus meeting example tables and an eligible-only filter CSV.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
from collections import Counter, defaultdict

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

BASE = "/home/mobius/drug_dupp_03"


# ── Helpers ────────────────────────────────────────────────────────────────────

def _as_str(v):
    return "" if v is None else str(v)


def _load_csv(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


# ── CLI ────────────────────────────────────────────────────────────────────────

def parse_args():
    ap = argparse.ArgumentParser(description="Glinch v12.1 demo: dirty vs new concept names")
    ap.add_argument("--mapping", default=None,
                    help="Path to doctor_search_old_new_mapping_v12_1.csv")
    ap.add_argument("--variants", default=None,
                    help="Path to doctor_search_variants_v12_1.csv")
    ap.add_argument("--concepts", default=None,
                    help="Path to doctor_search_concepts_v12_1.csv")
    ap.add_argument("--out-dir", default=None,
                    help="Path to out_v12_1_publish/demo/")
    return ap.parse_args()


# ── Load data ────────────────────────────────────────────────────────────────

def load_mappings(mapping_path):
    return _load_csv(mapping_path)


def load_variants(variants_path):
    return _load_csv(variants_path)


def load_concepts(concepts_path):
    return _load_csv(concepts_path)


# ── Build lookup tables ─────────────────────────────────────────────────────

def build_concept_lookup(concepts):
    """Index concepts by stable_clinical_concept_id."""
    return {c["stable_clinical_concept_id"]: c for c in concepts}


def build_variant_lookup(variants):
    """Index variants by tamin_wsSrvCode."""
    return {v["tamin_wsSrvCode"]: v for v in variants}


# ── Main export ──────────────────────────────────────────────────────────────

def main(args=None):
    # Parse CLI arguments if called from __main__
    # If called with args list, join into sys.argv style; otherwise parse from sys.argv
    if args is not None and isinstance(args, list):
        import sys as _sys
        _sys.argv = [__file__] + args
    parsed = parse_args()
    
    # Resolve paths
    mapping_path = parsed.mapping or os.path.join(BASE, "out_v12_1_publish",
                                                 "doctor_search_old_new_mapping_v12_1.csv")
    variants_path = parsed.variants or os.path.join(BASE, "out_v12_1_publish",
                                                   "doctor_search_variants_v12_1.csv")
    concepts_path = parsed.concepts or os.path.join(BASE, "out_v12_1_publish",
                                                   "doctor_search_concepts_v12_1.csv")
    out_dir = parsed.out_dir or os.path.join(BASE, "out_v12_1_publish", "demo")

    os.makedirs(out_dir, exist_ok=True)

    mappings = load_mappings(mapping_path)
    variants = load_variants(variants_path)
    concepts = load_concepts(concepts_path)

    concept_lookup = build_concept_lookup(concepts)
    variant_lookup = build_variant_lookup(variants)

    # Required columns in exact order
    required_cols = [
        "original_dirty_product_name",
        "new_concept_display_name",
        "tamin_wsSrvCode",
        "stable_clinical_concept_id",
        "relationship_type",
        "concept_ws_count",
        "brand",
        "pack_size",
        "coverage_status",
        "srvBimSw",
        "search_eligible",
        "naming_quality",
        "display_name_source",
        "rx_standard_naming_review",
        "rx_standard_naming_review_reason",
        "non_drug_review_required",
        "non_drug_review_required_reason",
    ]

    # Build output rows, keyed by mapping's old_ws_code
    rows = []
    for m in mappings:
        ows = m["old_ws_code"]

        # --- original_dirty_product_name ---
        original_dirty = m.get("old_product_name") or variant_lookup.get(ows, {}).get("original_product_name", "")

        # --- new_concept_display_name ---
        new_display = m.get("new_display_name")
        if not new_display:
            # fallback to variants display_name
            v = variant_lookup.get(ows)
            new_display = v.get("display_name") if v else ""
        if not new_display:
            # fallback to concepts display_name via new_concept_id
            cid = m.get("new_concept_id")
            if cid and cid in concept_lookup:
                new_display = concept_lookup[cid].get("display_name", "")

        # --- tamin_wsSrvCode ---
        tws = m["old_ws_code"]  # preserve leading zeros as string

        # --- stable_clinical_concept_id ---
        cid = m.get("new_concept_id", "")

        # --- relationship_type ---
        rel = m.get("relationship_type", "")

        # --- concept_ws_count ---
        cwc = m.get("concept_ws_count", "")

        # --- brand ---
        brand = m.get("brand", "")
        if not brand:
            brand = variant_lookup.get(ows, {}).get("brand", "")

        # --- pack_size ---
        ps = m.get("pack_size", "")
        if not ps:
            ps = variant_lookup.get(ows, {}).get("pack_size", "")

        # --- coverage_status ---
        cov_st = m.get("coverage_status", "")
        if not cov_st:
            cov_st = variant_lookup.get(ows, {}).get("coverage_status", "")

        # --- srvBimSw ---
        srv = m.get("srvBimSw", "")
        if not srv:
            srv = variant_lookup.get(ows, {}).get("srvBimSw", "")

        # --- search_eligible ---
        # Prefer concepts.search_eligible; fall back to mapping/variants
        se = concept_lookup.get(cid, {}).get("search_eligible", "") if cid else ""
        if not se:
            se = m.get("search_eligible", "")
        if not se:
            se = variant_lookup.get(ows, {}).get("search_eligible", "")

        # --- naming_quality ---
        nq = concept_lookup.get(cid, {}).get("naming_quality", "") if cid else ""
        if not nq:
            nq = m.get("naming_quality", "")

        # --- display_name_source ---
        dns = concept_lookup.get(cid, {}).get("display_name_source", "") if cid else ""
        if not dns:
            dns = m.get("display_name_source", "")

        # --- rx_standard_naming_review ---
        rsnr = concept_lookup.get(cid, {}).get("rx_standard_naming_review", "") if cid else ""
        if not rsnr:
            rsnr = m.get("rx_standard_naming_review", "")
        if not rsnr:
            rsnr = variant_lookup.get(ows, {}).get("rx_standard_naming_review", "")

        # --- rx_standard_naming_review_reason ---
        rsnr_reason = concept_lookup.get(cid, {}).get("rx_standard_naming_review_reason", "") if cid else ""
        if not rsnr_reason:
            rsnr_reason = m.get("rx_standard_naming_review_reason", "")
        if not rsnr_reason:
            rsnr_reason = variant_lookup.get(ows, {}).get("rx_standard_naming_review_reason", "")

        # --- non_drug_review_required ---
        ndr = concept_lookup.get(cid, {}).get("non_drug_review_required", "") if cid else ""
        if not ndr:
            ndr = m.get("non_drug_review_required", "")
        if not ndr:
            ndr = variant_lookup.get(ows, {}).get("non_drug_review_required", "")

        # --- non_drug_review_required_reason ---
        ndr_reason = concept_lookup.get(cid, {}).get("non_drug_review_required_reason", "") if cid else ""
        if not ndr_reason:
            ndr_reason = m.get("non_drug_review_required_reason", "")
        if not ndr_reason:
            ndr_reason = variant_lookup.get(ows, {}).get("non_drug_review_required_reason", "")

        row = {
            "original_dirty_product_name": original_dirty,
            "new_concept_display_name": new_display,
            "tamin_wsSrvCode": tws,
            "stable_clinical_concept_id": cid,
            "relationship_type": rel,
            "concept_ws_count": cwc,
            "brand": brand,
            "pack_size": ps,
            "coverage_status": cov_st,
            "srvBimSw": srv,
            "search_eligible": se,
            "naming_quality": nq,
            "display_name_source": dns,
            "rx_standard_naming_review": rsnr,
            "rx_standard_naming_review_reason": rsnr_reason,
            "non_drug_review_required": ndr,
            "non_drug_review_required_reason": ndr_reason,
        }
        rows.append(row)

    # Sort by: new_concept_display_name, original_dirty_product_name, tamin_wsSrvCode
    rows.sort(key=lambda r: (
        r["new_concept_display_name"] or "",
        r["original_dirty_product_name"] or "",
        r["tamin_wsSrvCode"],
    ))

    # Write the CSV
    out_csv_path = os.path.join(out_dir, "doctor_search_old_vs_new_v12_1.csv")
    with open(out_csv_path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=required_cols, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow(r)

    # ── Meeting Examples MD ─────────────────────────────────────────────────
    # Gather some concrete examples for the markdown report
    # 1. Zolpidem 5 mg plain (multi-brand → one concept)
    zolpidem_rows = [r for r in rows if "ZOLPIDEM" in r["original_dirty_product_name"].upper()]
    # 2. Zolpidem ODT vs plain (separate concepts)
    # 3. Amitriptyline 10/25/50/75/100 mg (separate concepts; multi-WS per strength)
    amitriptyline_rows = [r for r in rows if "AMITRIPTYLINE" in r["original_dirty_product_name"].upper()]
    # 4. One acetaminophen combination example
    acetaminophen_rows = [r for r in rows if "ACETAMINOPHEN" in r["original_dirty_product_name"].upper() or "PARACETAMOL" in r["original_dirty_product_name"].upper()]

    # Counts
    total_rows = len(rows)
    unique_originals = len(set(r["original_dirty_product_name"] for r in rows if r["original_dirty_product_name"]))
    unique_concepts = len(set(r["stable_clinical_concept_id"] for r in rows if r["stable_clinical_concept_id"]))
    many_to_one = sum(1 for r in rows if r["relationship_type"] == "many_to_one")
    one_to_one = sum(1 for r in rows if r["relationship_type"] == "one_to_one")
    se_true = sum(1 for r in rows if r["search_eligible"] in ("True", "true", "1"))
    se_false = sum(1 for r in rows if r["search_eligible"] in ("False", "false", "0"))

    md_path = os.path.join(out_dir, "MEETING_EXAMPLES_old_vs_new.md")
    with open(md_path, "w", encoding="utf-8") as f:
        f.write("# v12.1 Demo: Dirty Product Names vs Standardized Concept Names\n\n")
        f.write(f"- **Total rows**: {total_rows}\n")
        f.write(f"- **Unique original product names**: {unique_originals}\n")
        f.write(f"- **Unique concepts**: {unique_concepts}\n")
        f.write(f"- **many_to_one vs one_to_one**: {many_to_one} / {one_to_one}\n")
        f.write(f"- **search_eligible True**: {se_true}\n")
        f.write(f"- **search_eligible False**: {se_false}\n\n")

        f.write("## Zolpidem 5 mg plain (multi-brand → one concept)\n\n")
        for r in zolpidem_rows[:5]:
            f.write(f"- `{r['original_dirty_product_name']}` → `{r['new_concept_display_name']}`\n")

        f.write("\n## Amitriptyline 10 / 25 / 50 / 75 / 100 mg (separate concepts; multi-WS per strength)\n\n")
        for r in amitriptyline_rows[:10]:
            f.write(f"- `{r['original_dirty_product_name']}` → `{r['new_concept_display_name']}` (WS: {r['tamin_wsSrvCode']}, brand: {r['brand']}, pack: {r['pack_size']})\n")

        f.write("\n## One acetaminophen combination example (co-ingredients visible on concept line)\n\n")
        for r in acetaminophen_rows[:3]:
            f.write(f"- `{r['original_dirty_product_name']}` → `{r['new_concept_display_name']}`\n")

        f.write("\n## Key\n- `original_dirty_product_name`: raw product name from mapping/variants\n- `new_concept_display_name`: standardized concept name\n- `tamin_wsSrvCode`: leading-zero preserved WS code\n- `relationship_type`: many_to_one / one_to_one\n- `pack_size` / `brand`: from variants when present\n- `search_eligible`: True/False flag for doctor-search eligibility\n")

    # ── Optional: Eligible-only CSV ─────────────────────────────────────────
    eligible_path = os.path.join(out_dir, "doctor_search_old_vs_new_ELIGIBLE_ONLY_v12_1.csv")
    eligible_rows = [r for r in rows if r["search_eligible"] in ("True", "true", "1")]
    with open(eligible_path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=required_cols, extrasaction="ignore")
        w.writeheader()
        for r in eligible_rows:
            w.writerow(r)

    # ── Summary ─────────────────────────────────────────────────────────────
    print(f"Written:")
    print(f"  CSV:   {out_csv_path}")
    print(f"  MD:    {md_path}")
    print(f"  Eligible: {eligible_path}")
    print(f"  total_rows: {total_rows}")
    print(f"  unique_originals: {unique_originals}")
    print(f"  unique_concepts: {unique_concepts}")
    print(f"  many_to_one: {many_to_one}")
    print(f"  one_to_one: {one_to_one}")
    print(f"  search_eligible True: {se_true}")
    print(f"  search_eligible False: {se_false}")


if __name__ == "__main__":
    import sys
    main(sys.argv[1:])