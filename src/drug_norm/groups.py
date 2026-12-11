"""Stratified export of gSrvCode groups for manual L2 review."""

import re
from pathlib import Path

import pandas as pd

from .text_norm import is_placeholder, norm_name_for_sig, norm_text

DOSAGE_FORMS = [
    "TABLET", "CAPSULE", "CAPLET", "SYRUP", "SUSPENSION", "SOLUTION", "INJECTION", "CREAM", "OINTMENT", "GEL",
    "LOTION", "SHAMPOO", "SOAP", "DROPS", "DROP", "SPRAY", "AEROSOL", "POWDER", "GRANULE", "SACHET",
    "SUPPOSITORY", "AMPOULE", "VIAL", "PATCH", "MOUTHWASH", "GARGLE", "SERUM", "MASK", "CLEANSER",
    "SUNSCREEN", "SCRUB", "FOAM", "EMULSION",
]
ROUTES = [
    "ORAL", "TOPICAL", "PARENTERAL", "IV", "IM", "SC", "SUBCUTANEOUS", "INTRAVENOUS", "INTRAMUSCULAR",
    "RECTAL", "OPHTHALMIC", "NASAL", "INHALATION", "SUBLINGUAL", "BUCCAL", "VAGINAL", "OTIC",
]
FORM_RE = re.compile(r"\b(" + "|".join(sorted(set(DOSAGE_FORMS), key=len, reverse=True)) + r")s?\b", re.I)
ROUTE_RE = re.compile(r"\b(" + "|".join(sorted(set(ROUTES), key=len, reverse=True)) + r")\b", re.I)
STRENGTH_RE = re.compile(
    r"\b\d+(?:[\./,]\d+)?\s*(?:mg/ml|mcg/ml|g/ml|iu/ml|mg|mcg|µg|g|kg|ml|mL|l|L|iu|IU|%|mmol|mEq)\b", re.I
)


def _extract_tokens(name):
    n = norm_text(name)
    forms = sorted(set(m.group(1).upper() for m in FORM_RE.finditer(n)))
    routes = sorted(set(m.group(1).upper() for m in ROUTE_RE.finditer(n)))
    strengths = sorted(set(m.group(0).upper() for m in STRENGTH_RE.finditer(n)))
    return forms, routes, strengths


def _signature(name):
    forms, routes, strengths = _extract_tokens(name)
    return norm_name_for_sig(name) + "||" + "|".join(forms) + "||" + "|".join(routes) + "||" + "|".join(strengths)


def run_export_groups(tamin, out, sheet="داروهای تأمین"):
    """Export 50 stratified gSrvCode groups with all member rows to CSV and JSON."""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    df = pd.read_excel(tamin, sheet_name=sheet, dtype=str).fillna("")
    df.columns = [norm_text(c) for c in df.columns]
    colmap = {
        "wsSrvCode": "کد دارو در تأمین (wsSrvCode)",
        "gSrvCode": "کد ژنریک (gSrvCode)",
        "name": "نام دارو",
        "srvBimSw": "کد پوشش (srvBimSw)",
        "covStatus": "وضعیت پوشش",
    }
    for k, v in colmap.items():
        if v not in df.columns:
            matches = [c for c in df.columns if k.lower() in c.lower() or v.split("(")[0].strip() in c]
            if matches:
                colmap[k] = matches[0]
            else:
                raise SystemExit(f"Missing column for {k}")
    for c in colmap.values():
        df[c] = df[c].map(norm_text)

    df["_sig"] = df[colmap["name"]].map(_signature)
    gcol = colmap["gSrvCode"]
    valid = ~df[gcol].map(is_placeholder)
    gdf = df.loc[valid].copy()
    grp = gdf.groupby(gcol, dropna=False)
    stats = grp.agg(
        row_count=(colmap["name"], "size"),
        distinct_signature_count=("_sig", "nunique"),
    ).reset_index()
    stats["gSrvCode"] = stats[gcol].astype(str)

    def stratum_for(row):
        n = int(row["row_count"])
        s = int(row["distinct_signature_count"])
        if n == 1 or s == 1:
            return "single_row_or_single_signature"
        if 2 <= s <= 5:
            return "low_medium_fanout_2_5"
        if 6 <= s <= 20:
            return "medium_high_fanout_6_20"
        if s >= 21:
            return "highest_fanout_20_plus"
        return "other"

    stats["stratum"] = stats.apply(stratum_for, axis=1)
    s1 = stats[stats["stratum"] == "single_row_or_single_signature"].sort_values(
        ["row_count", "distinct_signature_count", "gSrvCode"], ascending=[False, True, True]
    ).head(10)
    s2 = stats[stats["stratum"] == "low_medium_fanout_2_5"].sort_values(
        ["distinct_signature_count", "row_count", "gSrvCode"], ascending=[False, False, True]
    ).head(15)
    s3 = stats[stats["stratum"] == "medium_high_fanout_6_20"].sort_values(
        ["distinct_signature_count", "row_count", "gSrvCode"], ascending=[False, False, True]
    ).head(15)
    s4 = stats[stats["stratum"] == "highest_fanout_20_plus"].sort_values(
        ["distinct_signature_count", "row_count", "gSrvCode"], ascending=[False, False, True]
    ).head(10)
    selected = pd.concat([s1, s2, s3, s4], ignore_index=True)
    selected_codes = set(selected["gSrvCode"].astype(str))

    members = gdf[gdf[gcol].astype(str).isin(selected_codes)].copy()
    meta = selected.set_index("gSrvCode")[["row_count", "distinct_signature_count", "stratum"]].to_dict("index")
    members["group_row_count"] = members[gcol].astype(str).map(lambda x: int(meta[x]["row_count"]))
    members["group_distinct_signature_count"] = members[gcol].astype(str).map(lambda x: int(meta[x]["distinct_signature_count"]))
    members["stratum_label"] = members[gcol].astype(str).map(lambda x: meta[x]["stratum"])

    out_cols = [
        colmap["wsSrvCode"], gcol, colmap["name"], colmap["srvBimSw"], colmap["covStatus"],
        "group_row_count", "group_distinct_signature_count", "stratum_label",
    ]
    export = members[out_cols].rename(columns={
        colmap["wsSrvCode"]: "wsSrvCode", gcol: "gSrvCode", colmap["name"]: "name",
        colmap["srvBimSw"]: "srvBimSw", colmap["covStatus"]: "covStatus",
    })
    stratum_order = {
        "single_row_or_single_signature": 0, "low_medium_fanout_2_5": 1,
        "medium_high_fanout_6_20": 2, "highest_fanout_20_plus": 3,
    }
    export["_so"] = export["stratum_label"].map(stratum_order).fillna(9)
    export = export.sort_values(
        ["_so", "group_distinct_signature_count", "group_row_count", "gSrvCode", "wsSrvCode"],
        ascending=[True, False, False, True, True],
    ).drop(columns=["_so"])

    csv_path = out / "gsrvcode_50_groups.csv"
    json_path = out / "gsrvcode_50_groups.json"
    export.to_csv(csv_path, index=False)
    export.to_json(json_path, orient="records", force_ascii=False, indent=2)

    summary = {
        "selected_groups": int(selected["gSrvCode"].nunique()),
        "total_exported_rows": int(len(export)),
        "stratum_group_counts": selected.groupby("stratum")["gSrvCode"].nunique().to_dict(),
        "stratum_row_counts": export.groupby("stratum_label").size().to_dict(),
        "outputs": {"csv": str(csv_path), "json": str(json_path)},
    }
    print("Stratum group counts:", summary["stratum_group_counts"])
    print("Stratum row counts:", summary["stratum_row_counts"])
    print("Total selected groups:", summary["selected_groups"])
    print("Total exported rows:", summary["total_exported_rows"])
    print("CSV:", csv_path)
    print("JSON:", json_path)
    return export, summary
