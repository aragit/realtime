#!/usr/bin/env python3
"""Export the doctor-facing Tamin L2 deliverable from existing v2.1 artifacts."""

import argparse
import re
import sys
from collections import defaultdict
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from drug_audit_v2 import clean_name

VARIANTS = [
    "row_id", "wsSrvCode", "gSrvCode", "l2_concept_id", "pack_key", "scope",
    "bucket", "verification", "scope_disposition", "scope_reason", "scope_confidence",
    "resolution_method", "resolution_confidence", "resolution_source_wsSrvCode",
    "name_raw", "name_clean", "brand_tag", "pattern",
    "ingredients", "strength_key", "form_key", "route", "srvBimSw_raw",
    "covStatus_raw", "proposed_l2_id", "proposed_gSrvCode", "link_method",
    "link_confidence", "link_score", "delivery_status",
]
CATALOG = [
    "l2_concept_id", "ingredients", "strength", "strength_canon", "form", "route",
    "n_pack_variants", "n_source_codes", "n_source_rows", "canonical_gSrvCode",
    "has_7xxxx_shadow", "registry_confirmed", "publish_status", "review_reason",
]
QUEUE = [
    "record_level", "record_key", "row_id", "wsSrvCode", "gSrvCode", "l2_concept_id",
    "bucket", "delivery_status", "scope", "verification", "name_raw", "reason",
    "recommended_handling", "group_rows", "group_hard_conflicts",
    "group_registry_grade", "hold_reason", "codes",
]

HANDLING = {
    "quarantined_bucket_B": "Resolve the internal group conflict before publishing; do not auto-link.",
    "held_bucket_D": "Resolve the held duplicate reason; keep coverage/tariff on each source code.",
    "ready_c_high_proposal": "Clinician verify the proposed L2 and pack before promoting to an L2 variant.",
    "needs_review_c_medium": "Review the proposed L2 and pack/route; do not auto-accept.",
    "needs_review_c_tfidf": "Manual review only; never auto-accept a constrained TF-IDF proposal.",
    "needs_review_c_unresolved": "Manual coding/classification required; no automatic L2 link.",
    "unverified_bucket_U": "Clinical/coding review required; do not publish as an L2 search concept.",
    "out_of_scope": "Exclude from drug search while retaining source provenance.",
}


def read_csv(path):
    return pd.read_csv(path, dtype=str, keep_default_na=False)


def is_true(value):
    return str(value).strip().lower() in {"true", "1", "yes", "y"}


def split_codes(value):
    return [x.strip() for x in str(value).split(",") if x.strip() and x.strip() != "..."]


def hard_soft(reason):
    hard, soft = [], []
    for kind, segment in re.findall(r"(hard|soft):([^;]*)", str(reason)):
        for item in segment.split(","):
            item = re.sub(r"x\d+$", "", item.strip())
            if item:
                (hard if kind == "hard" else soft).append(item)
    return "+".join(sorted(set(hard))), "+".join(sorted(set(soft)))


def join_reason(base, extra):
    extra = str(extra).strip()
    return f"{base}: {extra}" if extra else base


def build_catalog(l2, variants, b_gcodes, held_gcodes):
    b_l2 = set(variants[variants["gSrvCode"].isin(b_gcodes)]["l2_id"])
    held_l2 = set(variants[variants["gSrvCode"].isin(held_gcodes)]["l2_id"])
    partial_l2 = set(variants[variants["verification"] == "V2_anchored_partial"]["l2_id"])
    seven_l2 = set(variants[variants["gSrvCode"].str.startswith("7")]["l2_id"])
    rows = []
    for r in l2.to_dict("records"):
        l2_id = r["l2_id"]
        reasons = []
        if l2_id in b_l2:
            reasons.append("bucket_B_internal_conflict")
        if l2_id in held_l2:
            reasons.append("held_bucket_D")
        if l2_id in partial_l2:
            reasons.append("unanchored_or_partial_parse")
        rows.append({
            "l2_concept_id": l2_id,
            "ingredients": r["ingredients"],
            "strength": r["strength"],
            "strength_canon": r["strength_canon"],
            "form": r["form"],
            "route": r["route"],
            "n_pack_variants": int(r["n_pack_variants"] or 0),
            "n_source_codes": int(r["n_gcodes"] or 0),
            "n_source_rows": int(r["n_rows"] or 0),
            "canonical_gSrvCode": r["canonical_gcode"],
            "has_7xxxx_shadow": "true" if (is_true(r["has_7xxxx"]) or l2_id in seven_l2) else "false",
            "registry_confirmed": "true" if is_true(r["registry_confirmed"]) else "false",
            "publish_status": "needs_clinical_review" if reasons else "ready_for_search",
            "review_reason": ";".join(reasons),
        })
    return pd.DataFrame(rows, columns=CATALOG)


def build_deliverables(artifact_dir):
    rows = read_csv(artifact_dir / "rows_audited.csv")
    groups = read_csv(artifact_dir / "groups_audit.csv")
    l2 = read_csv(artifact_dir / "l2_concepts.csv")
    variants = read_csv(artifact_dir / "l2_variants.csv")
    proposals = read_csv(artifact_dir / "bucketC_link_proposals.csv")
    d_sets = read_csv(artifact_dir / "bucketD_cross_code_sets.csv")

    if rows["row_id"].duplicated().any():
        raise ValueError("rows_audited.csv contains duplicate row_id values")
    expected = len(rows)

    b_groups = groups[groups["bucket"] == "B"].copy()
    b_reason = dict(zip(b_groups["gSrvCode"], b_groups["reasons"]))
    b_gcodes = set(b_groups["gSrvCode"])

    vmap = variants.drop_duplicates("gSrvCode")[["gSrvCode", "l2_id"]]
    g2l2 = dict(zip(vmap["gSrvCode"], vmap["l2_id"]))

    held_by_code = defaultdict(list)
    held_sets = d_sets[d_sets["type"] == "true_duplicate_codes_HELD"].copy()
    for r in held_sets.to_dict("records"):
        for code in split_codes(r["codes"]):
            label = r["hold_reason"] or "held_bucket_D"
            held_by_code[code].append(label)
    held_gcodes = set(held_by_code)
    held_summary = {code: ";".join(sorted(set(v))) for code, v in held_by_code.items()}

    props = proposals.sort_values(["row_id", "rank"]).drop_duplicates("row_id")
    prop_by_row = {r["row_id"]: r for r in props.to_dict("records")}
    c_count = len(props)

    catalog = build_catalog(l2, variants, b_gcodes, held_gcodes)

    variant_rows, queue_rows = [], []
    names_clean = rows["name"].map(clean_name)
    for r, name_clean in zip(rows.to_dict("records"), names_clean):
        row_id = r["row_id"]
        gcode = r["gSrvCode"]
        bucket = r["bucket"]
        prop = prop_by_row.get(row_id)
        held_reason = held_summary.get(gcode, "")
        l2_id = g2l2.get(gcode, "")

        if bucket == "B":
            status = "quarantined_bucket_B"
            reason = join_reason("bucket_B_internal_conflict", b_reason.get(gcode, ""))
            if held_reason:
                reason += f"; held_bucket_D: {held_reason}"
        elif gcode in held_gcodes:
            status = "held_bucket_D"
            reason = join_reason("held_bucket_D", held_reason)
        elif bucket == "C":
            if prop is None:
                status = "needs_review_c_unresolved"
                reason = join_reason("bucket_C_no_L2_proposal", r["bucket_reason"])
            else:
                l2_id = prop["proposed_l2_id"]
                method = prop["method"]
                confidence = prop["confidence"]
                note = prop["note"]
                if str(confidence).startswith("high"):
                    status = "ready_c_high_proposal"
                    reason = join_reason("high_confidence_C_proposal", note)
                elif method == "tfidf_char_ngram_constrained":
                    status = "needs_review_c_tfidf"
                    reason = join_reason("tfidf_review_only", note)
                else:
                    status = "needs_review_c_medium"
                    reason = join_reason("medium_C_concept_only_proposal", note)
        elif bucket == "U":
            status = "unverified_bucket_U"
            reason = join_reason("bucket_U_unverifiable", r["bucket_reason"])
            l2_id = ""
        elif bucket == "OUT_OF_SCOPE":
            status = "out_of_scope"
            reason = join_reason("out_of_scope", r["bucket_reason"])
            l2_id = ""
        elif bucket == "A":
            if l2_id:
                status = "ready_l2_variant"
                reason = ""
            else:
                status = "unverified_bucket_U"
                reason = join_reason("unanchored_or_incomplete_A_without_L2", r["bucket_reason"])
        else:
            status = "unverified_bucket_U"
            reason = join_reason("unrecognised_bucket", bucket)
            l2_id = ""

        if bucket == "C" and prop is not None:
            proposed_l2 = prop["proposed_l2_id"]
            proposed_g = prop["proposed_gSrvCode"]
            link_method = prop["method"]
            link_conf = prop["confidence"]
            link_score = prop["score"]
        else:
            proposed_l2 = ""
            proposed_g = ""
            link_method = "l2_variant" if l2_id else ""
            link_conf = ""
            link_score = ""

        out = {
            "row_id": row_id,
            "wsSrvCode": r["wsSrvCode"],
            "gSrvCode": gcode,
            "l2_concept_id": l2_id,
            "pack_key": r["pack_key"],
            "scope": r["scope"],
            "bucket": bucket,
            "verification": r["verification"],
            "scope_disposition": r.get("scope_disposition", ""),
            "scope_reason": r.get("scope_reason", ""),
            "scope_confidence": r.get("scope_confidence", ""),
            "resolution_method": r.get("resolution_method", ""),
            "resolution_confidence": r.get("resolution_confidence", ""),
            "resolution_source_wsSrvCode": r.get("resolution_source_wsSrvCode", ""),
            "name_raw": r["name"],
            "name_clean": name_clean,
            "brand_tag": r["brand_tag"],
            "pattern": r["pattern"],
            "ingredients": r["ingredients"],
            "strength_key": r["strength_key"],
            "form_key": r["form_key"],
            "route": r["route"],
            "srvBimSw_raw": r["srvBimSw"],
            "covStatus_raw": r["covStatus"],
            "proposed_l2_id": proposed_l2,
            "proposed_gSrvCode": proposed_g,
            "link_method": link_method,
            "link_confidence": link_conf,
            "link_score": link_score,
            "delivery_status": status,
        }
        variant_rows.append(out)

        if status != "ready_l2_variant" and status != "out_of_scope":
            bg = b_groups[b_groups["gSrvCode"] == gcode]
            bg_row = bg.iloc[0] if len(bg) else None
            hard, _ = hard_soft(bg_row["reasons"]) if bg_row is not None else ("", "")
            queue_rows.append({
                "record_level": "row",
                "record_key": f"row:{row_id}",
                "row_id": row_id,
                "wsSrvCode": r["wsSrvCode"],
                "gSrvCode": gcode,
                "l2_concept_id": l2_id,
                "bucket": bucket,
                "delivery_status": status,
                "scope": r["scope"],
                "verification": r["verification"],
                "name_raw": r["name"],
                "reason": reason,
                "recommended_handling": HANDLING[status],
                "group_rows": bg_row["rows"] if bg_row is not None else "",
                "group_hard_conflicts": hard,
                "group_registry_grade": bg_row["registry_grade"] if bg_row is not None else "",
                "hold_reason": held_reason,
                "codes": gcode,
            })

    for r in b_groups.to_dict("records"):
        hard, _ = hard_soft(r["reasons"])
        queue_rows.append({
            "record_level": "bucket_B_group",
            "record_key": f"B:{r['gSrvCode']}",
            "row_id": "",
            "wsSrvCode": "",
            "gSrvCode": r["gSrvCode"],
            "l2_concept_id": g2l2.get(r["gSrvCode"], ""),
            "bucket": "B",
            "delivery_status": "quarantined_bucket_B",
            "scope": r["scope"],
            "verification": r["verification"],
            "name_raw": "",
            "reason": r["reasons"],
            "recommended_handling": HANDLING["quarantined_bucket_B"],
            "group_rows": r["rows"],
            "group_hard_conflicts": hard,
            "group_registry_grade": r["registry_grade"],
            "hold_reason": "",
            "codes": r["gSrvCode"],
        })

    for r in held_sets.to_dict("records"):
        queue_rows.append({
            "record_level": "bucket_D_held_set",
            "record_key": f"D:{r['l2_id']}:{r['codes']}",
            "row_id": "",
            "wsSrvCode": "",
            "gSrvCode": "",
            "l2_concept_id": r["l2_id"],
            "bucket": "",
            "delivery_status": "held_bucket_D",
            "scope": "",
            "verification": "",
            "name_raw": "",
            "reason": r["hold_reason"] or "held_bucket_D",
            "recommended_handling": HANDLING["held_bucket_D"],
            "group_rows": r["total_rows"],
            "group_hard_conflicts": "",
            "group_registry_grade": "",
            "hold_reason": r["hold_reason"],
            "codes": r["codes"],
        })

    variants_df = pd.DataFrame(variant_rows, columns=VARIANTS)
    queue_df = pd.DataFrame(queue_rows, columns=QUEUE)
    if len(variants_df) != expected:
        raise ValueError(f"variant export lost rows: {len(variants_df)} != {expected}")

    return catalog, variants_df, queue_df, rows, c_count


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--artifacts", default="out_v2_full", help="Existing Tamin v2.1 artifact directory")
    ap.add_argument("--deliverable", default=None, help="Output directory (default: <artifacts>/deliverable)")
    args = ap.parse_args()
    artifact_dir = Path(args.artifacts)
    out_dir = Path(args.deliverable) if args.deliverable else artifact_dir / "deliverable"
    out_dir.mkdir(parents=True, exist_ok=True)

    catalog, variants_df, queue_df, rows, c_count = build_deliverables(artifact_dir)
    catalog.to_csv(out_dir / "doctor_l2_catalog.csv", index=False, encoding="utf-8-sig")
    variants_df.to_csv(out_dir / "doctor_code_variants.csv", index=False, encoding="utf-8-sig")
    queue_df.to_csv(out_dir / "quarantine_and_review_queue.csv", index=False, encoding="utf-8-sig")

    status_counts = variants_df["delivery_status"].value_counts().to_dict()
    ready = int((catalog["publish_status"] == "ready_for_search").sum())
    review = int((catalog["publish_status"] == "needs_clinical_review").sum())
    print(f"[doctor] source rows: {len(rows):,}")
    print(f"[doctor] catalog concepts: {len(catalog):,} (ready={ready:,}, review={review:,})")
    print(f"[doctor] C proposals consumed: {c_count:,}")
    print(f"[doctor] delivery_status: {status_counts}")
    print(f"[doctor] quarantine/review records: {len(queue_df):,}")
    print(f"[doctor] outputs: {out_dir}")


if __name__ == "__main__":
    main()
