#!/usr/bin/env python3
import json
import re
from collections import Counter, OrderedDict
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).resolve().parent
ART = ROOT / "out_v2_full"
DEL = ART / "deliverable"

import sys
sys.path.insert(0, str(ROOT))
from src.drug_norm.scope import (
    OUT_OF_SCOPE_CODES,
    SUPPLEMENT_OUT_RE,
    classify_out_of_scope_detail,
    confidence_bucket,
    load_drug_exclusions,
)

R1_NAMES = [
    "(18F) FLUDEOXYGLUCOSE 10 mCi INJECTION, SOLUTION PARENTERAL",
    "18F-FBP 5 mCi INJECTION, SOLUTION PARENTERAL",
    "153 Sm-EDTMP 150 mg INJECTION, POWDER, LYOPHILIZED, FOR SOLUTION PARENTERAL",
    "AC-225-DOTATATE 0.2 mCi INJECTION, SOLUTION PARENTERAL",
]

ABHAYRAB = "ABHAYRAB VACCINE INJECTION, POWDER, FOR SUSPENSION PARENTERAL 2.5 [iU] 0.5 mL"

R6_ROWS = [
    "IMMUNSUPPORT PLUS CAPSULE ORAL",
    "NUTRITRACE BALANCIFY TABLET ORAL",
    "EURHO VITAL L-CARNITIN EFFERVESCENT TABLET ORAL 1 g",
    "NUTRASEN PREGNICE TABLET ORAL",
    "VITAMEDIQ TMG CAPSULE ORAL",
    "ZARAVASH OMEGA MEN SOFTGEL ORAL",
    "MILK CYCLINEX-2 POWDER ORAL 400 g",
    "ALFA SPORTS L GLUTAMINE POWDER ORAL 5 g 100 g",
    "OLIMP ISO PLUS POWDER ORAL 700 g",
    "BEBELAC MINI 2 POWDER ORAL 400 g",
]

R6_EXPLANATIONS = {
    "IMMUNSUPPORT PLUS CAPSULE ORAL": "No R6 keyword is present. R6 has no IMMUN* or SUPPORT term; IMMUNSUPPORT and PLUS are both outside the alternation. This is not a word-boundary or spelling near-miss.",
    "NUTRITRACE BALANCIFY TABLET ORAL": "No R6 keyword is present. R6 has NUTRITION.*, but NUTRITRACE does not start with NUTRITION, and NUTRA/NUTRIT/NUTRACEUTICAL are absent. BALANCIFY is absent.",
    "EURHO VITAL L-CARNITIN EFFERVESCENT TABLET ORAL 1 g": "R6 has the exact token L-CARNITINE. The name spells L-CARNITIN without the final E, so \bL-CARNITINE\b does not match. VITAL is not VITAMIN; EFFERVESCENT is a form qualifier, not an R6 term.",
    "NUTRASEN PREGNICE TABLET ORAL": "No R6 keyword is present. R6 has PRENATAL / PRE-NATAL and PREGNANT is not in R6; PREGNICE is neither. NUTRASEN does not match NUTRITION.*.",
    "VITAMEDIQ TMG CAPSULE ORAL": "No R6 keyword is present. R6 has VITAMIN, but VITAMEDIQ contains VITA rather than VITAMIN; TMG is absent.",
    "ZARAVASH OMEGA MEN SOFTGEL ORAL": "R6 DOES match. Both OMEGA and SOFTGEL are in the R6 alternation; the explicit R6 detail returns supplement / R6_supplement / evidence OMEGA. It still does not fire in the final output because the row is in bucket U (unknown), and apply_scope_disposition only applies R1-R9 to bucket OUT_OF_SCOPE; bucket U is forced to needs_review and the detail is discarded.",
    "MILK CYCLINEX-2 POWDER ORAL 400 g": "No R6 keyword is present. R6 has no MILK or CYCLINEX term (MILK also is not in FOOD_RE); therefore neither MILK nor CYCLINEX can match.",
    "ALFA SPORTS L GLUTAMINE POWDER ORAL 5 g 100 g": "R6 DOES match GLUTAMINE; the explicit R6 detail returns supplement / R6_supplement / evidence GLUTAMINE. It does not fire in the final output because the row is in bucket U, so apply_scope_disposition forces needs_review without using the R6 detail. SPORTS itself is not an R6 term.",
    "OLIMP ISO PLUS POWDER ORAL 700 g": "No R6 keyword is present. R6 has no ISO and no PLUS term. This is a missing-keyword case, not a word-boundary failure.",
    "BEBELAC MINI 2 POWDER ORAL 400 g": "No R6 keyword is present. R6 has no BEBELAC, MILK, or MINI term. Infant-formula language lives in FOOD_RE, and the name does not literally contain INFANT FORMULA.",
}

SUPPLEMENT_EXT_RE = re.compile(
    r"NUTRA|NUTRIT|NUTRACEUT|IMMUN|IMMU|VITA|MULTIVIT|MULTI.?VIT|MEGA.?VIT|MEGA.?MASS|"
    r"MASS.?GAIN|GAINER|WHEY|CASEIN|CREATIN|GLUTAM|ARGININ|CITRULL|BCAA|AMINO|COLLAG|"
    r"FISH.?OIL|EVENING.?PRIMROSE|CARNI|COENZYM|COQ|Q10|ZINC|MAGNES|CALCIUM|FOLIC|BIOTIN|"
    r"SELENIUM|LUTEIN|BILBERRY|GLUCOSAM|CHONDROIT|\bMSM\b|\bHMB\b|\bCLA\b|PROBIOT|"
    r"SPIRULIN|BEE.?ROYAL|ROYAL.?JELLY|PROPOLIS|ECHINACEA|GINSENG|GINKGO|HERBAL|SUPPLEMENT|"
    r"SPORTS?\b|PRE.?WORKOUT|RECOVERY|BONE.?HEALTH|JOINT|LIVER|DETOX|SLIM|\bFIT\b|ENERGY|"
    r"IMMUNE|MINERAL|OSTEO|FERRO|\bHEME\b|FOLATE|PREGN|PRENAT|POSTNAT|MENOPAUSE|PERFORMANCE|"
    r"ALANINE|LYCOPEN|LIPOCURMIN|LACTO|BEE.?POLLEN|COLOSTRUM|CYSTEIN|METHION|TYROSIN|"
    r"TRYPTOPHAN|ORTHOSIPHON|VALERIAN|MILK.?THISTLE|ARTICHOKE|GARLIC|ALOE|CHLORELLA|"
    r"CHLOROPHYLL|SILYMARIN|\bISO\b|PROTEIN|CARBO|CARBOHYDRATE|GAIN|B COMPLEX|\bB\d+\b|"
    r"MULTI|ANTIOXID|OMEGA|SPIRULINA",
    re.I,
)

PERSIAN_TRANSLIT_RE = re.compile(
    r"HAKIM|TEJARAT|SAHAND|TABRIZI|SHARBAT|SEKANJABIN|ZIZIPHUS|BANAFSHEH|YARAKABED|MOMEN|"
    r"\bSINA\b|\bTEB\b|DANEH|\bBEH\b|\bBARIS\b|ANBAR|TARKIBI|JAHAN|\bSABZ\b|"
    r"\bMEHR\b|MORAKAB|JABAL|SORANJAN|NAKHL|SHIRIN|TALGH|GIYAH|GIAH|DAROO|\bDARU\b|"
    r"ZAMIN|ZAVFERTIL|KHBATH|BADRANJ|BOUYEH|ALHAVI|FELFELI|\bNANA\b|DOOBIS|GHABIRA|"
    r"JADVAR|MOHAZEL|KEYDARU|PAJOH|\bALOO\b|LAXAPRUNE|SHAHIN|PARSA|PARSIAN|KAVEH|"
    r"\bKIAN\b|RAZAVI|KHORASAN|MAZANDARAN|ALBORZ|ZAGROS|PERSIA|\bIRAN\b|ARIA|ARYA|"
    r"HAKIMI|TEHRAN|SHIRAZ|ISFAHAN|MASHHAD|\bZARAVASH\b|TASNIM|NUTRASEN|SETAR|"
    r"GOLESTAN|GOLHA|GOLBAR|GOLNAR|NASRIN|NILOOFAR|SHABNAM|SANAZ|SEPIDEH|SIMA|TAJ|HAFEZ|"
    r"KHALIL|AHMAD|MOHAMMAD|MOUSA|ESMAIL|JAFAR|ALI|REZA|HOSSEIN|ZAHRA|FATEMEH",
    re.I,
)

PERSIAN_SCRIPT_RE = re.compile(r"[\u0600-\u06FF\u0750-\u077F\uFB50-\uFDFF\uFE70-\uFEFF]")
DIGIT_RE = re.compile(r"\d")
UNIT_TOKEN_RE = re.compile(
    r"(?:MCG|UG|MG|KG|\bG\b|ML|\bL\b|\bIU\b|\bI\.U\b|%|DOSE|PUFF|UNIT|\bU\b)",
    re.I,
)


def read_csv(path):
    return pd.read_csv(path, dtype=str, keep_default_na=False)


def write_json(path, obj):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2, ensure_ascii=False)
        f.write("\n")


def reason_counts(register):
    return {code: int((register["scope_reason"] == code).sum()) for code in sorted(OUT_OF_SCOPE_CODES)}


def conf_counts(register):
    out = {"0.9-1.0": 0, "0.5-0.9": 0, "<0.5": 0, "unknown": 0}
    for value in register["scope_confidence"]:
        out[confidence_bucket(value)] += 1
    return out


def main():
    rows = read_csv(ART / "rows_audited.csv")
    variants = read_csv(DEL / "doctor_code_variants.csv")
    register = read_csv(ART / "out_of_scope_register.csv")

    in_scope = variants[variants["scope_disposition"] == "in_scope_drug"]
    with_l2 = int(in_scope["l2_concept_id"].ne("").sum())
    without_l2 = int(in_scope["l2_concept_id"].eq("").sum())
    split = {
        "in_scope_drug_with_L2_concept": with_l2,
        "in_scope_drug_without_L2_concept": without_l2,
        "sum": with_l2 + without_l2,
        "with_L2_by_delivery_status": {k: int(v) for k, v in in_scope[in_scope["l2_concept_id"].ne("")]["delivery_status"].value_counts().items()},
        "without_L2_by_delivery_status": {k: int(v) for k, v in in_scope[in_scope["l2_concept_id"].eq("")]["delivery_status"].value_counts().items()},
        "source_file": "out_v2_full/deliverable/doctor_code_variants.csv",
        "rule": "l2_concept_id non-empty vs empty for scope_disposition == in_scope_drug",
    }
    write_json(OUT / "blocker4_in_scope_drug_split.json", split)

    detail_reasons = []
    for r in rows.to_dict("records"):
        d = classify_out_of_scope_detail(r)
        detail_reasons.append(d["scope_reason"] if d else None)
    rows = rows.copy()
    rows["detail_reason"] = detail_reasons

    r1_rows = rows[rows["name"].isin(R1_NAMES)].copy()
    r1_rows["r1_detail_reason"] = r1_rows["detail_reason"]
    r1_rows["r1_detail_rule"] = r1_rows["detail_reason"].map(lambda x: "R1_radiopharmaceutical" if x == "radiopharmaceutical" else "")
    r1_cols = [
        "row_id", "wsSrvCode", "gSrvCode", "name", "scope", "bucket",
        "scope_disposition", "scope_reason", "scope_matched_rule_name",
        "r1_detail_reason", "r1_detail_rule",
    ]
    r1_out = r1_rows[r1_cols].copy()
    r1_out["answer_source_file"] = "out_v2_full/rows_audited.csv"
    r1_out.to_csv(OUT / "blocker1_r1_rows.csv", index=False, encoding="utf-8-sig")

    lines = []
    lines.append("Reconstructed round2/r1_radiopharmaceutical.txt (file was absent on disk).")
    lines.append("The four names below are exactly the four names used in the round2 R1 query.")
    lines.append("Final answers are read from out_v2_full/rows_audited.csv, not from scope_summary.json.")
    lines.append("")
    for name in R1_NAMES:
        sub = r1_out[r1_out["name"] == name]
        lines.append(f"NAME: {name}")
        for _, r in sub.iterrows():
            lines.append(
                "  row_id={} wsSrvCode={} gSrvCode={} scope={} bucket={} "
                "scope_disposition={} scope_reason={} matched_rule_name={} "
                "r1_detail_reason={} source={}".format(
                    r["row_id"], r["wsSrvCode"], r["gSrvCode"], r["scope"], r["bucket"],
                    r["scope_disposition"], r["scope_reason"] or "<empty>",
                    r["scope_matched_rule_name"] or "<empty>",
                    r["r1_detail_reason"] or "<none>", r["answer_source_file"],
                )
            )
        lines.append("")
    (OUT / "r1_radiopharmaceutical.txt").write_text("\n".join(lines), encoding="utf-8")

    abhay = rows[rows["name"] == ABHAYRAB].iloc[0]
    abhayrab_answer = {
        "name": ABHAYRAB,
        "row_id": abhay["row_id"],
        "wsSrvCode": abhay["wsSrvCode"],
        "gSrvCode": abhay["gSrvCode"],
        "scope": abhay["scope"],
        "bucket": abhay["bucket"],
        "scope_disposition": abhay["scope_disposition"],
        "scope_reason": abhay["scope_reason"] or None,
        "matched_rule_name": abhay["scope_matched_rule_name"] or None,
        "source_file": "out_v2_full/rows_audited.csv",
    }
    write_json(OUT / "blocker1_abhayrab.json", abhayrab_answer)

    out = rows[rows["scope_disposition"] == "out_of_scope"]
    summary = {
        "source_file": "out_v2_full/out_of_scope_register.csv and out_v2_full/rows_audited.csv",
        "total_rows": int(len(rows)),
        "total": int(len(register)),
        "out_of_scope_total": int(len(out)),
        "by_reason": reason_counts(register),
        "by_confidence_bucket": conf_counts(register),
        "unknown_non_drug_ratio": (int((register["scope_reason"] == "unknown_non_drug").sum()) / len(register)) if len(register) else 0.0,
        "scope_radiopharmaceutical_rows": int((rows["scope"] == "radiopharmaceutical").sum()),
        "in_scope_drug_with_L2_concept": with_l2,
        "in_scope_drug_without_L2_concept": without_l2,
        "scope_disposition": {
            "in_scope_drug_with_L2_concept": with_l2,
            "in_scope_drug_without_L2_concept": without_l2,
            "out_of_scope": int((rows["scope_disposition"] == "out_of_scope").sum()),
            "needs_review": int((rows["scope_disposition"] == "needs_review").sum()),
        },
        "r1_detail_matches_total": int((rows["detail_reason"] == "radiopharmaceutical").sum()),
        "r1_detail_matches_by_disposition": dict(Counter(rows.loc[rows["detail_reason"] == "radiopharmaceutical", "scope_disposition"])),
        "r1_out_of_scope_rows": int(((rows["detail_reason"] == "radiopharmaceutical") & (rows["scope_disposition"] == "out_of_scope")).sum()),
    }
    write_json(OUT / "scope_summary.json", summary)
    write_json(OUT / "qa_manifest_out_of_scope.json", {
        "source_file": "out_v2_full/out_of_scope_register.csv",
        "regenerated_from": "actual classifier output",
        "total": int(len(register)),
        "by_reason": reason_counts(register),
        "by_confidence_bucket": conf_counts(register),
        "unknown_non_drug_ratio": summary["unknown_non_drug_ratio"],
        "r1_radiopharmaceutical_out_of_scope": int((register["scope_reason"] == "radiopharmaceutical").sum()),
        "r1_detail_matches_total": summary["r1_detail_matches_total"],
        "r1_detail_matches_by_disposition": summary["r1_detail_matches_by_disposition"],
        "note": "The R1 detail classifier would label 148 rows radiopharmaceutical, but all 148 are in_scope_drug (143) or needs_review (5); none are out_of_scope. The 0 radiopharmaceutical count in the out-of-scope register is therefore correct for that register.",
    })

    needs = variants[variants["scope_disposition"] == "needs_review"].copy()
    needs = needs.merge(
        rows[["row_id", "name", "bucket", "gSrvCode", "scope", "verification", "parse_flags", "bucket_reason"]],
        on="row_id", how="left", suffixes=("", "_ra"),
    )

    def prior_reason(row):
        if str(row["gSrvCode_ra"]) == "":
            return "empty_gSrvCode"
        conf = row.get("scope_confidence", "")
        try:
            if float(conf) < 0.9:
                return "low_confidence"
        except Exception:
            pass
        pf = row.get("parse_flags", "")
        if pf and str(pf).strip() != "" and any(x in str(pf) for x in ["no_form_route_pair", "no_route", "unitless", "denominator"]):
            return "parse_failure"
        return "other"

    needs["prior_reason"] = needs.apply(prior_reason, axis=1)
    other = needs[needs["prior_reason"] == "other"].copy()

    name = other["name"].fillna("").str.upper()
    r6_match = name.str.contains(SUPPLEMENT_OUT_RE, regex=True)
    ext_match = name.str.contains(SUPPLEMENT_EXT_RE, regex=True)
    persian_match = name.str.contains(PERSIAN_SCRIPT_RE, regex=True) | name.str.contains(PERSIAN_TRANSLIT_RE, regex=True)
    parse_proxy = (
        other["strength_key"].eq("")
        & other["ingredients"].eq("")
        & name.str.contains(DIGIT_RE, regex=True)
        & name.str.contains(UNIT_TOKEN_RE, regex=True)
    )

    subcat = pd.Series("genuine_unknown", index=other.index)
    subcat[parse_proxy & ~(r6_match | ext_match) & ~persian_match] = "parse_failure_not_counted"
    subcat[persian_match & ~(r6_match | ext_match)] = "persian_or_transliteration"
    subcat[r6_match | ext_match] = "supplement_brand_keyword_missed"

    other["other_subcategory"] = subcat
    other["r6_keyword_match"] = r6_match
    other["extended_supplement_match"] = ext_match
    other["persian_transliteration_match"] = persian_match

    counts = OrderedDict((k, int((subcat == k).sum())) for k in [
        "supplement_brand_keyword_missed",
        "persian_or_transliteration",
        "parse_failure_not_counted",
        "genuine_unknown",
    ])
    decomp = {
        "needs_review_total": int(len(needs)),
        "prior_taxonomy": {k: int(v) for k, v in needs["prior_reason"].value_counts().items()},
        "other_total": int(len(other)),
        "subcategories": counts,
        "sum": int(sum(counts.values())),
        "supplement_internal": {
            "r6_keyword_present_but_bucket_not_out_of_scope": int(((subcat == "supplement_brand_keyword_missed") & r6_match).sum()),
            "extended_brand_keyword_only": int(((subcat == "supplement_brand_keyword_missed") & ~r6_match).sum()),
        },
        "method": {
            "r6": "src/drug_norm/scope.py SUPPLEMENT_OUT_RE",
            "supplement_extended_regex": SUPPLEMENT_EXT_RE.pattern,
            "persian_transliteration_regex": PERSIAN_TRANSLIT_RE.pattern,
            "persian_script_regex": PERSIAN_SCRIPT_RE.pattern,
            "parse_failure_not_counted_proxy": "strength_key empty AND ingredients empty AND name contains any digit AND name contains a unit/dose token",
            "precedence": [
                "supplement_brand_keyword_missed",
                "persian_or_transliteration",
                "parse_failure_not_counted",
                "genuine_unknown",
            ],
        },
    }
    write_json(OUT / "blocker2_other_decomposition.json", decomp)

    keep = [
        "row_id", "wsSrvCode", "name", "scope", "bucket_ra", "scope_disposition",
        "scope_reason", "prior_reason", "other_subcategory",
        "r6_keyword_match", "extended_supplement_match", "persian_transliteration_match",
    ]
    other_out = other[keep].rename(columns={"bucket_ra": "bucket"})
    other_out.to_csv(OUT / "blocker2_other_decomposition_rows.csv", index=False, encoding="utf-8-sig")

    sample_names = {
        "supplement_brand_keyword_missed": "sample_other_supplement_brand_keyword_missed_50.csv",
        "persian_or_transliteration": "sample_other_persian_or_transliteration_50.csv",
        "parse_failure_not_counted": "sample_other_parse_failure_not_counted_50.csv",
        "genuine_unknown": "sample_other_genuine_unknown_50.csv",
    }
    for cat, fname in sample_names.items():
        sub = other_out[other_out["other_subcategory"] == cat]
        n = min(50, len(sub))
        sub.sample(n=n, random_state=42).to_csv(OUT / fname, index=False, encoding="utf-8-sig")

    r6_records = []
    for target in R6_ROWS:
        sub = rows[rows["name"] == target]
        if sub.empty:
            r6_records.append({"name": target, "found": False})
            continue
        r = sub.iloc[0]
        detail = classify_out_of_scope_detail(r.to_dict())
        match = SUPPLEMENT_OUT_RE.search((r["name"] + " " + r["ingredients"]).upper())
        r6_records.append({
            "row_id": r["row_id"],
            "wsSrvCode": r["wsSrvCode"],
            "name": target,
            "bucket": r["bucket"],
            "scope": r["scope"],
            "scope_disposition": r["scope_disposition"],
            "scope_reason_final": r["scope_reason"],
            "parse_flags": r["parse_flags"],
            "r6_regex_match": match.group(0) if match else "",
            "r6_detail_reason": detail["scope_reason"] if detail else "",
            "r6_detail_rule": detail["matched_rule_name"] if detail else "",
            "r6_detail_evidence": detail["example_evidence"] if detail else "",
            "why_not_fired": R6_EXPLANATIONS[target],
        })
    pd.DataFrame(r6_records).to_csv(OUT / "blocker2_r6_explanations.csv", index=False, encoding="utf-8-sig")

    old = read_csv(DEL / ".ipynb_checkpoints" / "doctor_code_variants-checkpoint.csv")
    new = variants
    old_map = old[["row_id", "delivery_status", "bucket", "gSrvCode", "scope"]].rename(columns={
        "delivery_status": "old_status", "bucket": "old_bucket", "gSrvCode": "old_gSrvCode", "scope": "old_scope"
    })
    new_map = new[["row_id", "delivery_status", "bucket", "gSrvCode", "scope", "scope_disposition", "l2_concept_id", "proposed_l2_id"]].rename(columns={
        "delivery_status": "new_status", "bucket": "new_bucket", "gSrvCode": "new_gSrvCode", "scope": "new_scope",
        "scope_disposition": "new_disposition", "l2_concept_id": "new_l2_concept_id", "proposed_l2_id": "new_proposed_l2_id",
    })
    trans = old_map.merge(new_map, on="row_id", how="outer", indicator=True)
    old_high = trans[trans["old_status"] == "ready_c_high_proposal"].copy()
    old_high["requested_delta_bucket"] = old_high["new_status"].map(lambda x: {
        "ready_l2_variant": "became_ready_l2_variant",
        "quarantined_bucket_B": "became_needs_review",
    }.get(x, "dropped_or_other"))
    high_counts = old_high["new_status"].value_counts().to_dict()
    delta = {
        "prior_ready_c_high_proposal": int(len(old_high)),
        "current_ready_c_high_proposal": int((new["delivery_status"] == "ready_c_high_proposal").sum()),
        "delta_total": int(len(old_high) - (new["delivery_status"] == "ready_c_high_proposal").sum()),
        "transitions": {
            "became_ready_l2_variant": int(high_counts.get("ready_l2_variant", 0)),
            "became_in_scope_drug_no_concept": 0,
            "became_needs_review": int(high_counts.get("quarantined_bucket_B", 0)),
            "became_out_of_scope": int(high_counts.get("out_of_scope", 0)),
            "dropped_or_other": int(len(old_high) - sum(high_counts.values())),
        },
        "needs_review_breakdown": {"quarantined_bucket_B": int(high_counts.get("quarantined_bucket_B", 0))},
        "unchanged_ready_c_high_proposal": int(high_counts.get("ready_c_high_proposal", 0)),
        "prior_accounted_total": int(len(old_high)),
        "old_status_counts": {k: int(v) for k, v in old["delivery_status"].value_counts().items()},
        "current_status_counts": {k: int(v) for k, v in new["delivery_status"].value_counts().items()},
    }
    delta["transitions"]["sum"] = int(sum(delta["transitions"][k] for k in [
        "became_ready_l2_variant", "became_in_scope_drug_no_concept", "became_needs_review",
        "became_out_of_scope", "dropped_or_other",
    ]))
    write_json(OUT / "blocker3_ready_c_delta.json", delta)
    old_high.to_csv(OUT / "blocker3_ready_c_transition_rows.csv", index=False, encoding="utf-8-sig")

    canonical_summary_path = ART / "scope_summary.json"
    canonical_summary = json.loads(canonical_summary_path.read_text(encoding="utf-8"))
    canonical_summary.update({
        "source": "out_v2_full/out_of_scope_register.csv",
        "total_rows": int(len(rows)),
        "scope_radiopharmaceutical_rows": summary["scope_radiopharmaceutical_rows"],
        "in_scope_drug_with_L2_concept": with_l2,
        "in_scope_drug_without_L2_concept": without_l2,
        "scope_disposition": summary["scope_disposition"],
        "r1_detail_matches_total": summary["r1_detail_matches_total"],
        "r1_detail_matches_by_disposition": summary["r1_detail_matches_by_disposition"],
        "r1_out_of_scope_rows": summary["r1_out_of_scope_rows"],
    })
    write_json(canonical_summary_path, canonical_summary)

    manifest_path = DEL / "qa_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["in_scope_drug_with_L2_concept"] = with_l2
    manifest["in_scope_drug_without_L2_concept"] = without_l2
    manifest["deliverable_counts"]["scope_disposition"] = summary["scope_disposition"]
    manifest["deliverable_counts"]["in_scope_drug_with_L2_concept"] = with_l2
    manifest["deliverable_counts"]["in_scope_drug_without_L2_concept"] = without_l2
    for check in manifest.get("hard_checks", []):
        if check.get("id") == "scope_disposition_partition":
            check["observed"]["counts"] = summary["scope_disposition"]
            check["description"] = "in_scope_drug_with_L2_concept + in_scope_drug_without_L2_concept + out_of_scope + needs_review conserves every source row"
            check["expected"]["keys"] = [
                "in_scope_drug_with_L2_concept", "in_scope_drug_without_L2_concept",
                "out_of_scope", "needs_review",
            ]
    write_json(manifest_path, manifest)
    write_json(OUT / "qa_manifest.json", manifest)

    r5_pattern = None
    from src.drug_norm.scope import COSMETIC_OUT_RE
    r5_pattern = COSMETIC_OUT_RE.pattern
    r5_note = {
        "current_pattern": r5_pattern,
        "example_row_id": 16,
        "example": "2004 VISIT CEDAR EXTRACT SHAMPOO SOLUTION TOPICAL 400 mL",
        "current_evidence": "EXTRACT",
        "current_final": {"scope": "cosmetic_personal_care", "bucket": "OUT_OF_SCOPE", "scope_reason": "cosmetic", "matched_rule_name": "R5_cosmetic"},
        "other_cedar_extract_rows": "The other CEDAR EXTRACT shampoo rows have evidence SHAMPOO because SHAMPOO occurs before EXTRACT in those names.",
        "why": "SHAMPOO already precedes EXTRACT inside COSMETIC_OUT_RE, so alternation order is not the issue. regex search scans left to right in the string; in row 16 EXTRACT occurs before SHAMPOO, so the first match is EXTRACT. To report SHAMPOO as the preferred evidence, the code would need to scan all matches and apply a specificity priority, not merely reorder the alternation.",
        "change_made": "none; classifier logic was not modified in round3",
    }
    write_json(OUT / "blocker_r5_evidence_note.json", r5_note)

    write_json(OUT / "blocker1_summary.json", {
        "round2_file": "artifacts/task_b_verification/round2/r1_radiopharmaceutical.txt",
        "round2_file_present_on_disk": False,
        "reconstruction_note": "The round2 R1 file was absent from disk. The four names and their rows were recovered from the prior session and are listed in r1_radiopharmaceutical.txt and blocker1_r1_rows.csv.",
        "r1_names": R1_NAMES,
        "r1_physical_rows": int(len(r1_out)),
        "r1_final_scope_disposition_counts": {k: int(v) for k, v in r1_out["scope_disposition"].value_counts().items()},
        "r1_final_scope_reason_counts": {str(k): int(v) for k, v in r1_out["scope_reason"].value_counts().items()},
        "r1_final_matched_rule_name_counts": {str(k): int(v) for k, v in r1_out["scope_matched_rule_name"].value_counts().items()},
        "r1_detail_matches_total": summary["r1_detail_matches_total"],
        "r1_detail_matches_by_disposition": summary["r1_detail_matches_by_disposition"],
        "r1_out_of_scope_rows": summary["r1_out_of_scope_rows"],
        "out_of_scope_register_radiopharmaceutical": int((register["scope_reason"] == "radiopharmaceutical").sum()),
        "answer": "The true final answer for the four round2 R1 names is in_scope_drug (bucket A, scope radiopharmaceutical), with empty scope_reason and empty matched rule name. They are not out_of_scope with reason radiopharmaceutical.",
        "why": "apply_scope_disposition only runs classify_out_of_scope_detail for bucket OUT_OF_SCOPE. These rows are bucket A. Separately, classify_out_of_scope_detail would label 148 rows as radiopharmaceutical, but 143 are in_scope_drug and 5 are needs_review, so 0 enter the out-of-scope register.",
        "abhayrab": abhayrab_answer,
    })

    print(json.dumps({
        "r1_rows": int(len(r1_out)),
        "r1_out_of_scope": summary["r1_out_of_scope_rows"],
        "r1_detail_matches": summary["r1_detail_matches_total"],
        "abhayrab": abhayrab_answer,
        "other": decomp,
        "ready_c_delta": delta,
        "in_scope_split": split,
    }, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
