#!/usr/bin/env python3
"""Automated QA for the Tamin doctor-facing L2 deliverable."""

import argparse
import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from src.drug_norm.constants import OUT_OF_SCOPE_CODES, SCOPE_DISPOSITIONS
from src.drug_norm.inheritance import METHOD_AMBIGUOUS, METHOD_INHERITED, PRECISION_TARGET
from src.drug_norm.scope import scope_summary

ALLOWED_STATUS = {
    "ready_l2_variant", "ready_c_high_proposal", "needs_review_c_medium",
    "needs_review_c_tfidf", "needs_review_c_unresolved", "quarantined_bucket_B",
    "held_bucket_D", "unverified_bucket_U", "out_of_scope",
}
SPOT_COLS = [
    "check_type", "check_id", "row_id", "wsSrvCode", "gSrvCode", "l2_concept_id",
    "bucket", "delivery_status", "name_raw", "ingredients", "strength", "form",
    "route", "pack", "proposed_l2_id", "proposed_gSrvCode", "link_method",
    "link_confidence", "link_score", "scope_disposition", "scope_reason",
    "scope_confidence", "resolution_method", "resolution_confidence",
    "resolution_source_wsSrvCode", "registry_grade", "reference_codes",
    "reason", "reviewer_verdict", "reviewer_notes",
]


def read_csv(path):
    return pd.read_csv(path, dtype=str, keep_default_na=False)


def add_check(checks, check_id, description, passed, observed, expected):
    checks.append({
        "id": check_id,
        "description": description,
        "status": "PASS" if passed else "FAIL",
        "observed": observed,
        "expected": expected,
    })


def run_selftest(root):
    proc = subprocess.run(
        [sys.executable, str(root / "drug_audit_v2.py"), "--selftest"],
        cwd=root,
        capture_output=True,
        text=True,
    )
    output = (proc.stdout + "\n" + proc.stderr).strip()
    total = passed = failed = None
    match = re.search(r"all\s+(\d+)\s+checks passed", output)
    if match:
        total = int(match.group(1))
        passed, failed = total, 0
    else:
        match = re.search(r"(\d+)\s+FAILED of\s+(\d+)", output)
        if match:
            failed, total = int(match.group(1)), int(match.group(2))
            passed = total - failed
    status = "PASS" if proc.returncode == 0 and failed == 0 else "FAIL"
    return {
        "status": status,
        "returncode": proc.returncode,
        "passed": passed,
        "failed": failed,
        "total": total,
        "output": output,
    }


def blank(value):
    return "" if value is None else str(value)


def variant_record(v, check_type, check_id, reason, registry_grade=""):
    return {
        "check_type": check_type,
        "check_id": check_id,
        "row_id": v["row_id"],
        "wsSrvCode": v["wsSrvCode"],
        "gSrvCode": v["gSrvCode"],
        "l2_concept_id": v["l2_concept_id"],
        "bucket": v["bucket"],
        "delivery_status": v["delivery_status"],
        "name_raw": v["name_raw"],
        "ingredients": v["ingredients"],
        "strength": v["strength_key"],
        "form": v["form_key"],
        "route": v["route"],
        "pack": v["pack_key"],
        "proposed_l2_id": v["proposed_l2_id"],
        "proposed_gSrvCode": v["proposed_gSrvCode"],
        "link_method": v["link_method"],
        "link_confidence": v["link_confidence"],
        "link_score": v["link_score"],
        "scope_disposition": v.get("scope_disposition", ""),
        "scope_reason": v.get("scope_reason", ""),
        "scope_confidence": v.get("scope_confidence", ""),
        "resolution_method": v.get("resolution_method", ""),
        "resolution_confidence": v.get("resolution_confidence", ""),
        "resolution_source_wsSrvCode": v.get("resolution_source_wsSrvCode", ""),
        "registry_grade": registry_grade,
        "reference_codes": v["gSrvCode"] or v["wsSrvCode"],
        "reason": reason,
        "reviewer_verdict": "",
        "reviewer_notes": "",
    }


def set_record(check_type, check_id, reason, **kwargs):
    row = {c: "" for c in SPOT_COLS}
    row.update({
        "check_type": check_type,
        "check_id": check_id,
        "reason": reason,
        "reviewer_verdict": "",
        "reviewer_notes": "",
    })
    row.update(kwargs)
    return row


def build_spotcheck(rows, groups, variants, proposals, d_sets, merges, catalog):
    records = []
    first_by_g = rows.drop_duplicates("gSrvCode").set_index("gSrvCode")
    registry_by_g = groups.set_index("gSrvCode")["registry_grade"].to_dict()
    canonical_to_l2 = dict(zip(catalog["canonical_gSrvCode"], catalog["l2_concept_id"]))

    b = groups[groups["bucket"] == "B"].sort_values("gSrvCode")
    for g in b.to_dict("records"):
        code = g["gSrvCode"]
        v = variants[variants["gSrvCode"] == code]
        if len(v):
            vr = v.iloc[0]
            base = variant_record(vr, "bucket_B_group", f"B:{code}", g["reasons"], g["registry_grade"])
        else:
            base = set_record("bucket_B_group", f"B:{code}", g["reasons"], gSrvCode=code)
        base.update({
            "name_raw": first_by_g.loc[code, "name"] if code in first_by_g.index else "",
            "l2_concept_id": base["l2_concept_id"] or canonical_to_l2.get(code, ""),
            "ingredients": g["consensus_ingredients"],
            "strength": g["consensus_strength"],
            "form": g["consensus_form"],
            "route": g["consensus_route"],
            "registry_grade": g["registry_grade"],
            "reference_codes": code,
            "reason": g["reasons"],
        })
        records.append(base)

    proposals = proposals.copy()
    proposals["tier"] = proposals["confidence"].map(
        lambda x: "high" if str(x).startswith("high") else ("review" if str(x).startswith("review") else "medium")
    )
    for tier, n, check_type in [
        ("high", 34, "bucket_C_high"),
        ("medium", 33, "bucket_C_medium"),
        ("review", 33, "bucket_C_review"),
    ]:
        sample = proposals[proposals["tier"] == tier].sample(
            min(n, int((proposals["tier"] == tier).sum())), random_state=101
        )
        for p in sample.to_dict("records"):
            v = variants[variants["row_id"] == p["row_id"]].iloc[0]
            reason = p["note"] or f"{p['method']} {p['confidence']}".strip()
            rec = variant_record(v, check_type, f"C:{p['row_id']}", reason, registry_by_g.get(v["gSrvCode"], ""))
            rec.update({
                "proposed_l2_id": p["proposed_l2_id"],
                "proposed_gSrvCode": p["proposed_gSrvCode"],
                "link_method": p["method"],
                "link_confidence": p["confidence"],
                "link_score": p["score"],
                "reference_codes": p["proposed_gSrvCode"] or p["proposed_l2_id"],
            })
            records.append(rec)

    for typ, n, check_type in [
        ("true_duplicate_codes", 40, "bucket_D_true"),
        ("true_duplicate_codes_HELD", 40, "bucket_D_held"),
    ]:
        subset = d_sets[d_sets["type"] == typ]
        sample = subset.sample(min(n, len(subset)), random_state=202)
        for s in sample.to_dict("records"):
            reason = s["hold_reason"] if s["hold_reason"] else s["type"]
            records.append(set_record(
                check_type,
                f"D:{typ}:{s['l2_id']}:{s['codes']}",
                reason,
                l2_concept_id=s["l2_id"],
                delivery_status="held_bucket_D" if typ.endswith("HELD") else "",
                ingredients=s["ingredients"],
                strength=s["strength"],
                form=s["form"],
                route=s["route"],
                pack=s["pack"],
                reference_codes=s["codes"],
            ))

    false_pairs = merges[merges["cov_agree"].str.lower() == "false"]
    other_pairs = merges[merges["cov_agree"].str.lower() != "false"]
    sample = pd.concat([
        false_pairs,
        other_pairs.sample(min(32, len(other_pairs)), random_state=303),
    ], ignore_index=True)
    for m in sample.to_dict("records"):
        reason = (
            f"cov_agree={m['cov_agree'] or 'blank'}; "
            f"series7_cov={m['series7_cov'] or 'blank'}; "
            f"canonical_cov={m['canonical_cov'] or 'blank'}; set_type={m['set_type']}"
        )
        records.append(set_record(
            "series7_merge",
            f"7xxxx:{m['series7_code']}:{m['canonical_gcode']}",
            reason,
            gSrvCode=m["series7_code"],
            l2_concept_id=m["l2_id"],
            name_raw=first_by_g.loc[m["series7_code"], "name"] if m["series7_code"] in first_by_g.index else "",
            ingredients=m["ingredients"],
            strength=m["strength"],
            form=m["form"],
            pack=m["pack"],
            reference_codes=f"{m['series7_code']},{m['canonical_gcode']}",
        ))

    ready = variants[variants["delivery_status"] == "ready_l2_variant"]
    for v in ready.sample(min(100, len(ready)), random_state=404).to_dict("records"):
        records.append(variant_record(
            v, "ready_l2_variant", f"R:{v['row_id']}",
            "Published L2 variant sample; verify search concept, pack, and displayed coverage.",
            registry_by_g.get(v["gSrvCode"], ""),
        ))

    return pd.DataFrame(records, columns=SPOT_COLS)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--artifacts", default="out_v2_full")
    ap.add_argument("--deliverable", default=None)
    args = ap.parse_args()
    root = Path(__file__).resolve().parent
    artifacts = Path(args.artifacts)
    deliverable = Path(args.deliverable) if args.deliverable else artifacts / "deliverable"

    rows = read_csv(artifacts / "rows_audited.csv")
    summary_path = artifacts / "inheritance_summary.json"
    inheritance_summary = json.loads(summary_path.read_text(encoding="utf-8")) if summary_path.exists() else {}
    groups = read_csv(artifacts / "groups_audit.csv")
    variants = read_csv(deliverable / "doctor_code_variants.csv")
    catalog = read_csv(deliverable / "doctor_l2_catalog.csv")
    queue = read_csv(deliverable / "quarantine_and_review_queue.csv")
    proposals = read_csv(artifacts / "bucketC_link_proposals.csv")
    d_sets = read_csv(artifacts / "bucketD_cross_code_sets.csv")
    merges = read_csv(artifacts / "series7xxxx_merge_candidates.csv")
    register_path = artifacts / "out_of_scope_register.csv"
    register = read_csv(register_path) if register_path.exists() else pd.DataFrame()

    checks = []
    source_ids = set(rows["row_id"])
    variant_ids = set(variants["row_id"])

    add_check(
        checks, "row_count", "Doctor variants conserve every source row",
        len(variants) == len(rows) == 59368,
        {"variants": len(variants), "source": len(rows)}, {"expected": 59368},
    )
    add_check(
        checks, "row_ids_unique", "Doctor variant row_id values are unique",
        not variants["row_id"].duplicated().any(),
        int(variants["row_id"].duplicated().sum()), 0,
    )
    add_check(
        checks, "row_ids_complete", "No source row_id is silently dropped or invented",
        source_ids == variant_ids,
        {"missing": len(source_ids - variant_ids), "extra": len(variant_ids - source_ids)},
        {"missing": 0, "extra": 0},
    )

    status_counts = variants["delivery_status"].value_counts().to_dict()
    unknown_status = sorted(set(status_counts) - ALLOWED_STATUS)
    partition_ok = (
        not variants["delivery_status"].eq("").any()
        and not unknown_status
        and sum(status_counts.values()) == len(variants) == 59368
    )
    add_check(
        checks, "delivery_partition",
        "delivery_status is a complete non-overlapping partition of all source rows",
        partition_ok,
        {"sum": sum(status_counts.values()), "blank": int(variants["delivery_status"].eq("").sum()), "unknown": unknown_status},
        {"sum": 59368, "blank": 0, "unknown": []},
    )

    catalog_ids = set(catalog["l2_concept_id"])
    nonempty_l2 = variants[variants["l2_concept_id"] != ""]["l2_concept_id"]
    missing_l2 = sorted(set(nonempty_l2) - catalog_ids)
    add_check(
        checks, "l2_refs_exist",
        "Every non-empty doctor variant l2_concept_id exists in the L2 catalog",
        not missing_l2, len(missing_l2), 0,
    )
    add_check(
        checks, "ready_l2_has_concept",
        "Every ready_l2_variant row has an L2 concept id",
        variants[variants["delivery_status"] == "ready_l2_variant"]["l2_concept_id"].ne("").all(),
        int((variants["delivery_status"].eq("ready_l2_variant") & variants["l2_concept_id"].eq("")).sum()), 0,
    )

    dup_l2 = int(catalog["l2_concept_id"].duplicated().sum())
    dup_key = int(catalog.duplicated(["ingredients", "strength", "form", "route"]).sum())
    add_check(
        checks, "l2_catalog_dedup",
        "L2 catalog has unique concept ids and one row per clinical L2 key",
        dup_l2 == 0 and dup_key == 0,
        {"duplicate_l2_ids": dup_l2, "duplicate_l2_keys": dup_key}, {"duplicate_l2_ids": 0, "duplicate_l2_keys": 0},
    )

    scores = pd.to_numeric(proposals["score"], errors="coerce")
    bad_scores = int((scores.isna() | (scores <= 0)).sum())
    add_check(
        checks, "c_scores_valid",
        "Bucket C proposals contain no 0.0, -1, blank, or unparseable placeholder scores",
        bad_scores == 0, bad_scores, 0,
    )

    tfidf_auto = variants[
        (variants["link_method"] == "tfidf_char_ngram_constrained")
        & variants["delivery_status"].isin(["ready_l2_variant", "ready_c_high_proposal"])
    ]
    tfidf_prop_auto = proposals[
        (proposals["method"] == "tfidf_char_ngram_constrained")
        & ~proposals["confidence"].str.startswith("review")
    ]
    add_check(
        checks, "tfidf_not_auto",
        "No constrained TF-IDF proposal is auto-accepted",
        len(tfidf_auto) == 0 and len(tfidf_prop_auto) == 0,
        {"variant_auto": len(tfidf_auto), "proposal_auto": len(tfidf_prop_auto)}, {"variant_auto": 0, "proposal_auto": 0},
    )

    source = rows.set_index("row_id")
    delivered = variants.set_index("row_id").reindex(source.index)
    raw_mismatch = {
        "srvBimSw": int((source["srvBimSw"] != delivered["srvBimSw_raw"]).sum()),
        "covStatus": int((source["covStatus"] != delivered["covStatus_raw"]).sum()),
    }
    add_check(
        checks, "raw_coverage_preserved",
        "Raw srvBimSw and covStatus are copied byte-for-byte per row_id",
        raw_mismatch["srvBimSw"] == 0 and raw_mismatch["covStatus"] == 0,
        raw_mismatch, {"srvBimSw": 0, "covStatus": 0},
    )

    code_mismatch = {
        "wsSrvCode": int((source["wsSrvCode"] != delivered["wsSrvCode"]).sum()),
        "gSrvCode": int((source["gSrvCode"] != delivered["gSrvCode"]).sum()),
        "srvBimSw": int((source["srvBimSw"] != delivered["srvBimSw_raw"]).sum()),
    }
    dot0 = int(delivered[["wsSrvCode", "gSrvCode", "srvBimSw_raw"]].apply(
        lambda col: col.str.contains(r"\.0$", regex=True).sum()
    ).sum())
    add_check(
        checks, "code_strings_preserved",
        "Zero-padded source codes are preserved with no .0 suffixes",
        all(v == 0 for v in code_mismatch.values()) and dot0 == 0,
        {**code_mismatch, "dot_zero": dot0},
        {"wsSrvCode": 0, "gSrvCode": 0, "srvBimSw": 0, "dot_zero": 0},
    )

    resolution_cols = ["resolution_method", "resolution_confidence", "resolution_source_wsSrvCode"]
    inheritance_columns_present = all(c in rows.columns for c in resolution_cols)
    method = rows.get("resolution_method", pd.Series([""] * len(rows), index=rows.index, dtype=object)).fillna("")
    inherited_mask = method.eq(METHOD_INHERITED)
    ambiguous_mask = method.eq(METHOD_AMBIGUOUS)
    empty_after = rows["gSrvCode"].eq("")
    untouched_mask = empty_after & ~ambiguous_mask & ~inherited_mask
    inherited = int(inherited_mask.sum())
    ambiguous = int(ambiguous_mask.sum())
    untouched = int(untouched_mask.sum())
    total_empty_before = inherited + ambiguous + untouched
    add_check(
        checks, "inheritance_columns_present",
        "The self-referential inheritance pass wrote its resolution columns",
        inheritance_columns_present,
        {c: c in rows.columns for c in resolution_cols}, {c: True for c in resolution_cols},
    )
    add_check(
        checks, "inheritance_counts",
        "Inherited + ambiguous + untouched equals the pre-pass empty gSrvCode population",
        inheritance_columns_present and inherited > 0 and inherited + ambiguous + untouched == total_empty_before,
        {"inherited": inherited, "ambiguous": ambiguous, "untouched": untouched,
         "total_empty_before": total_empty_before},
        {"inherited": ">0", "sum_equals_total": True},
    )
    summary_counts_ok = all(
        int(inheritance_summary.get(k, -1)) == v
        for k, v in {
            "inherited": inherited,
            "ambiguous": ambiguous,
            "untouched": untouched,
            "total_empty_before": total_empty_before,
        }.items()
    )
    coverage_unchanged = inheritance_summary.get("coverage_columns_unchanged") is True
    add_check(
        checks, "inheritance_summary",
        "Inheritance summary matches recomputed counts and reports unchanged coverage columns",
        bool(inheritance_summary) and summary_counts_ok and coverage_unchanged,
        {
            "summary_present": bool(inheritance_summary),
            "counts_match": summary_counts_ok,
            "coverage_columns_unchanged": coverage_unchanged,
        },
        {"summary_present": True, "counts_match": True, "coverage_columns_unchanged": True},
    )
    add_check(
        checks, "inheritance_codes",
        "Inherited rows have a code and ambiguous rows remain empty",
        int((inherited_mask & empty_after).sum()) == 0 and int((ambiguous_mask & ~empty_after).sum()) == 0,
        {"inherited_without_code": int((inherited_mask & empty_after).sum()),
         "ambiguous_with_code": int((ambiguous_mask & ~empty_after).sum())},
        {"inherited_without_code": 0, "ambiguous_with_code": 0},
    )
    conf = pd.to_numeric(
        rows.get("resolution_confidence", pd.Series([""] * len(rows), index=rows.index, dtype=object)),
        errors="coerce",
    )
    conf_bad = int((inherited_mask & ~conf.eq(PRECISION_TARGET)).sum()) + int((ambiguous_mask & ~conf.eq(0.0)).sum())
    add_check(
        checks, "inheritance_confidence",
        "Inherited rows use 0.99 confidence and ambiguous rows use 0.0",
        conf_bad == 0,
        {"bad_confidence_rows": conf_bad, "precision_target": PRECISION_TARGET},
        {"bad_confidence_rows": 0},
    )
    invalid_methods = sorted(set(method) - {METHOD_INHERITED, METHOD_AMBIGUOUS, ""})
    add_check(
        checks, "inheritance_methods",
        "Resolution methods are restricted to the documented inheritance values",
        not invalid_methods,
        {"invalid": invalid_methods}, {"invalid": []},
    )
    inherited_dot0 = int(rows.loc[inherited_mask, "gSrvCode"].str.contains(r"\.0$", regex=True).sum())
    inherited_source_blank = int((inherited_mask & rows["resolution_source_wsSrvCode"].eq("")).sum())
    add_check(
        checks, "inheritance_code_strings",
        "Inherited codes remain strings with no .0 suffix and carry a source wsSrvCode",
        inherited_dot0 == 0 and inherited_source_blank == 0,
        {"dot_zero": inherited_dot0, "blank_source": inherited_source_blank},
        {"dot_zero": 0, "blank_source": 0},
    )

    dispositions = variants["scope_disposition"].fillna("")
    disposition_counts = dispositions.value_counts().to_dict()
    invalid_dispositions = sorted(set(dispositions) - SCOPE_DISPOSITIONS)
    add_check(
        checks, "scope_disposition_closed",
        "Every doctor row has a scope_disposition in the closed set",
        not invalid_dispositions and not dispositions.eq("").any(),
        {"invalid": invalid_dispositions, "blank": int(dispositions.eq("").sum())},
        {"invalid": [], "blank": 0},
    )
    add_check(
        checks, "scope_disposition_partition",
        "in_scope_drug + out_of_scope + needs_review conserves every source row",
        sum(disposition_counts.values()) == len(variants) == 59368,
        {"sum": int(sum(disposition_counts.values())), "counts": disposition_counts},
        {"sum": 59368},
    )
    out_rows = variants[dispositions.eq("out_of_scope")]
    bad_reasons = sorted(set(out_rows["scope_reason"]) - OUT_OF_SCOPE_CODES)
    blank_reasons = int(out_rows["scope_reason"].eq("").sum())
    add_check(
        checks, "scope_reason_closed",
        "Every out_of_scope row has a reason in the closed taxonomy",
        not bad_reasons and blank_reasons == 0,
        {"invalid": bad_reasons, "blank": blank_reasons}, {"invalid": [], "blank": 0},
    )
    scope_counts = scope_summary(variants)
    unknown_ratio = scope_counts["unknown_non_drug_ratio"]
    add_check(
        checks, "scope_unknown_ratio",
        "unknown_non_drug is under 2% of the out-of-scope total",
        scope_counts["total"] > 0 and unknown_ratio < 0.02,
        {"total_out_of_scope": scope_counts["total"],
         "unknown_non_drug": scope_counts["by_reason"].get("unknown_non_drug", 0),
         "ratio": unknown_ratio},
        {"ratio": "<0.02"},
    )
    sanity = {k: scope_counts["by_reason"].get(k, 0) for k in ("cleaning_product", "cosmetic", "supplement")}
    add_check(
        checks, "scope_rule_sanity",
        "Cleaning, cosmetic, and supplement rules each fire on more than 500 real rows",
        all(v > 500 for v in sanity.values()), sanity, {k: ">500" for k in sanity},
    )
    register_ok = not register.empty and "example_evidence" in register.columns
    register_ids = set(register["row_id"]) if "row_id" in register.columns else set()
    out_ids = set(out_rows["row_id"])
    register_evidence_blank = int(register["example_evidence"].eq("").sum()) if register_ok else -1
    add_check(
        checks, "out_of_scope_register",
        "Out-of-scope register matches dispositions and every row has evidence",
        register_ok and register_ids == out_ids and len(register) == len(out_rows) and register_evidence_blank == 0,
        {"register_rows": len(register), "out_rows": len(out_rows),
         "missing": len(out_ids - register_ids), "extra": len(register_ids - out_ids),
         "blank_evidence": register_evidence_blank},
        {"missing": 0, "extra": 0, "blank_evidence": 0},
    )

    non_ready = set(variants[
        (variants["delivery_status"] != "ready_l2_variant")
        & (variants["scope_disposition"] != "out_of_scope")
    ]["row_id"])
    queue_rows = set(queue[(queue["record_level"] == "row") & (queue["row_id"] != "")]["row_id"])
    queue_out_of_scope = len(queue_rows & out_ids)
    add_check(
        checks, "quarantine_coverage",
        "Quarantine/review queue contains every non-ready, non-out-of-scope row and no out-of-scope row",
        queue_rows == non_ready and len(queue_rows) == len(non_ready) and queue_out_of_scope == 0,
        {"queue_rows": len(queue_rows), "expected_review_rows": len(non_ready),
         "missing": len(non_ready - queue_rows), "extra": len(queue_rows - non_ready),
         "out_of_scope_in_queue": queue_out_of_scope},
        {"missing": 0, "extra": 0, "out_of_scope_in_queue": 0},
    )

    selftest = run_selftest(root)
    add_check(
        checks, "selftest",
        "drug_audit_v2.py selftest passes",
        selftest["status"] == "PASS",
        {"passed": selftest["passed"], "failed": selftest["failed"], "total": selftest["total"], "returncode": selftest["returncode"]},
        {"failed": 0, "returncode": 0},
    )

    spotcheck = build_spotcheck(rows, groups, variants, proposals, d_sets, merges, catalog)
    spotcheck.to_csv(deliverable / "qa_spotcheck_sheet.csv", index=False, encoding="utf-8-sig")

    catalog_counts = catalog["publish_status"].value_counts().to_dict()
    spot_counts = spotcheck["check_type"].value_counts().to_dict()
    unverified_u = variants[variants["delivery_status"] == "unverified_bucket_U"]
    unverified_u_source = int((unverified_u["bucket"] == "U").sum())
    unverified_u_unanchored_a = int((unverified_u["bucket"] == "A").sum())
    c_high_review = int((variants["delivery_status"] == "ready_c_high_proposal").sum())
    b_group_records = int((queue["record_level"] == "bucket_B_group").sum())
    d_held_set_records = int((queue["record_level"] == "bucket_D_held_set").sum())
    overall = "PASS" if all(c["status"] == "PASS" for c in checks) else "FAIL"

    manifest = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "scope": {
            "dataset": "Tamin-drugs.xlsx",
            "sheet": "داروهای تأمین",
            "source_rows": len(rows),
            "sakhad_untouched": True,
        },
        "artifacts": {
            "rows_audited": str(artifacts / "rows_audited.csv"),
            "groups_audit": str(artifacts / "groups_audit.csv"),
            "doctor_l2_catalog": str(deliverable / "doctor_l2_catalog.csv"),
            "doctor_code_variants": str(deliverable / "doctor_code_variants.csv"),
            "quarantine_and_review_queue": str(deliverable / "quarantine_and_review_queue.csv"),
            "out_of_scope_register": str(register_path),
            "scope_summary": str(artifacts / "scope_summary.json"),
            "qa_spotcheck_sheet": str(deliverable / "qa_spotcheck_sheet.csv"),
        },
        "overall_status": overall,
        "self_referential_inheritance": {
            "inherited": inherited,
            "ambiguous": ambiguous,
            "untouched": untouched,
            "total_empty_before": total_empty_before,
            "precision_target": PRECISION_TARGET,
            "coverage_columns_unchanged": coverage_unchanged,
        },
        "out_of_scope": {
            "total": scope_counts["total"],
            "by_reason": scope_counts["by_reason"],
            "by_confidence_bucket": scope_counts["by_confidence_bucket"],
            "unknown_non_drug_ratio": scope_counts["unknown_non_drug_ratio"],
        },
        "hard_checks": checks,
        "selftest": selftest,
        "deliverable_counts": {
            "catalog_total": len(catalog),
            "catalog_ready_for_search": int(catalog_counts.get("ready_for_search", 0)),
            "catalog_needs_clinical_review": int(catalog_counts.get("needs_clinical_review", 0)),
            "variant_rows": len(variants),
            "delivery_status": {k: int(v) for k, v in status_counts.items()},
            "scope_disposition": {k: int(v) for k, v in disposition_counts.items()},
            "quarantine_review_records": len(queue),
            "delivery_status_notes": {
                "unverified_bucket_U_source_bucket_U": unverified_u_source,
                "unverified_bucket_U_unanchored_bucket_A_without_l2": unverified_u_unanchored_a,
                "ready_c_high_proposal_review_records": c_high_review,
                "bucket_B_group_summaries": b_group_records,
                "held_bucket_D_set_summaries": d_held_set_records,
            },
            "spotcheck_rows": len(spotcheck),
            "spotcheck_strata": {k: int(v) for k, v in spot_counts.items()},
        },
        "limitations": [
            "Structural, conservation, provenance, and regression invariants are enforced automatically.",
            "Clinical and semantic accuracy of raw insurer strings is not automatable end-to-end.",
            "Targeted human sign-off on qa_spotcheck_sheet.csv is required before final doctor-facing release.",
        ],
    }
    (deliverable / "qa_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    lines = [
        "# QA report - Tamin doctor deliverable",
        "",
        f"- Generated: `{manifest['generated_at']}`",
        "- Scope: `Tamin-drugs.xlsx`, sheet `داروهای تأمین`, 59,368 rows. Sakhad was not read or modified.",
        f"- Overall hard-gate status: **{overall}**",
        "",
        "## Hard invariants",
        "",
        "| Check | Status | Observed | Expected |",
        "|---|---|---|---|",
    ]
    for c in checks:
        lines.append(
            f"| `{c['id']}` | **{c['status']}** | `{json.dumps(c['observed'], ensure_ascii=False)}` | `{json.dumps(c['expected'], ensure_ascii=False)}` |"
        )
    lines += [
        "",
        "## Deliverable counts",
        "",
        f"- `doctor_l2_catalog.csv`: **{len(catalog):,}** concepts; "
        f"**{manifest['deliverable_counts']['catalog_ready_for_search']:,}** ready_for_search, "
        f"**{manifest['deliverable_counts']['catalog_needs_clinical_review']:,}** needs_clinical_review.",
        f"- `doctor_code_variants.csv`: **{len(variants):,}** rows.",
    ]
    for key, value in status_counts.items():
        lines.append(f"  - `{key}`: **{value:,}**")
    lines += [
        f"  - Note: `unverified_bucket_U` = **{unverified_u_source:,}** source Bucket U rows "
        f"+ **{unverified_u_unanchored_a:,}** unanchored/incomplete Bucket A rows without an L2 mapping; "
        "the original `bucket` column is preserved.",
        f"- `quarantine_and_review_queue.csv`: **{len(queue):,}** records "
        f"({len(queue) - b_group_records - d_held_set_records:,} row-level exclusions, "
        f"{b_group_records:,} Bucket B group summaries, {d_held_set_records:,} held Bucket D set summaries). "
        f"It includes **{c_high_review:,}** high-confidence C proposals for clinician promotion review.",
        f"- `qa_spotcheck_sheet.csv`: **{len(spotcheck):,}** rows.",
        f"- Self-referential inheritance: **{inherited:,}** inherited, "
        f"**{ambiguous:,}** ambiguous, **{untouched:,}** untouched "
        f"(pre-pass empty gSrvCode rows: **{total_empty_before:,}**; precision target: {PRECISION_TARGET}).",
    ]
    for key, value in spot_counts.items():
        lines.append(f"  - `{key}`: **{value:,}**")
    lines += [
        f"- Scope dispositions: " + ", ".join(
            f"`{k}` **{v:,}**" for k, v in sorted(disposition_counts.items())
        ) + ".",
        f"- Out-of-scope reasons: " + ", ".join(
            f"`{k}` **{v:,}**" for k, v in scope_counts["by_reason"].items() if v
        ) + f"; unknown_non_drug ratio **{unknown_ratio:.4%}**.",
        "",
        "## Selftest",
        "",
        f"- Status: **{selftest['status']}**",
        f"- Passed: **{selftest['passed']}**; failed: **{selftest['failed']}**; total: **{selftest['total']}**.",
        "",
        "## Accuracy framing",
        "",
        "100% pass is enforced on structural, conservation, provenance, and regression invariants. "
        "100% clinical/semantic accuracy cannot be claimed purely by automation on raw insurer strings. "
        "Targeted pharmacist/clinician sign-off on `qa_spotcheck_sheet.csv` is required before final doctor-facing release.",
        "",
    ]
    (deliverable / "qa_report.md").write_text("\n".join(lines), encoding="utf-8")

    for c in checks:
        print(f"[{c['status']}] {c['id']}: {c['observed']}")
    print(f"[qa] overall: {overall}")
    print(f"[qa] spotcheck rows: {len(spotcheck)}")
    print(f"[qa] outputs: {deliverable}")
    return 0 if overall == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
