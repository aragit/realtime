"""Deterministic EDA/profiling for the Tamin drug table and IRC registry."""

import json
import re
from collections import Counter
from pathlib import Path

import pandas as pd

from .text_norm import is_placeholder, norm_name_for_sig, norm_text

try:
    import pdfplumber
except Exception:  # pragma: no cover
    pdfplumber = None

DEFAULT_SHEET = "داروهای تأمین"
EXCEL_ERRORS = ["#REF!", "#NAME?", "#VALUE!", "#N/A", "#NULL!", "#DIV/0!", "#NUM!"]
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
PACK_RE = re.compile(
    r"\b\d+(?:[\./,]\d+)?\s*(?:tablet|tablets|capsule|capsules|cap|caps|sachet|sachets|ampoule|ampoules|vial|vials|ml|mL|l|L|g|kg|pcs?)\b",
    re.I,
)
LEADING_CODE_DUP_RE = re.compile(r"^\s*(\d{2,})\s+\1\b")
NON_ASCII_RE = re.compile(r"[^\x00-\x7F]")
STRAY_PUNCT_RE = re.compile(r"(?:[_]{2,}|[?]{2,}|[!]{2,}|\.{3,}|[~`^]{2,}|[|]{2,})")
SHORT_RE = re.compile(r"^\W*\w{1,3}\W*$")

COSME_CUES = [
    "SHAMPOO", "CREAM", "LOTION", "SOAP", "CLEANSER", "MASK", "SUNSCREEN", "SERUM", "SCRUB", "DEODORANT",
    "TOOTHPASTE", "MOUTHWASH", "HAIR", "SKIN", "NAIL", "ANTI ACNE", "ANTI FRECKLE", "MOISTUR", "CONDITIONER",
    "WAX", "GEL ", "BODY", "FACE", "LIP", "COSMETIC", "PERFUME", "COLOGNE", "BABY", "DIAPER", "WET WIPE",
    "HYGIENE", "SANITIZER",
]
DRUG_CUES = [
    "TABLET", "CAPSULE", "INJECTION", "SYRUP", "SUSPENSION", "AMPOULE", "VIAL", "SUPPOSITORY", "ORAL",
    "PARENTERAL", "MG", "MCG", "IU", "%", "ANTIBIOT", "INSULIN", "VACCIN", "OMEPRAZ", "AMOX", "METFORM",
    "ACETAMIN", "IBUPROF", "PREDNIS", "CETIRIZ", "AZITH",
]
COSME_RE = re.compile(r"\b(" + "|".join([re.escape(c.strip()) for c in COSME_CUES]) + r")\b", re.I)
DRUG_RE = re.compile(r"\b(" + "|".join([re.escape(c.strip()) for c in DRUG_CUES]) + r")\b", re.I)


def detect_product_type(name):
    """Coarse product-type heuristic used for EDA scope split."""
    n = norm_text(name).upper()
    cos = bool(COSME_RE.search(n))
    drug = bool(DRUG_RE.search(n))
    if cos and not drug:
        return "cosmeceutical/personal-care/otc-like"
    if drug and not cos:
        return "clinical/pharmaceutical-like"
    if cos and drug:
        return "mixed/ambiguous"
    return "unknown"


def extract_tokens(name):
    """Return simple form/route/strength/pack token lists for EDA."""
    n = norm_text(name)
    forms = sorted(set(m.group(1).upper() for m in FORM_RE.finditer(n)))
    routes = sorted(set(m.group(1).upper() for m in ROUTE_RE.finditer(n)))
    strengths = [m.group(0) for m in STRENGTH_RE.finditer(n)]
    packs = [m.group(0) for m in PACK_RE.finditer(n)]
    return forms, routes, strengths, packs


def conflict_flags(name):
    """Flag product-type vs dosage-form conflicts and odd topical/systemic pairings."""
    n = norm_text(name).upper()
    flags = []
    product_form_conflicts = [
        ("SHAMPOO", {"LOTION", "AEROSOL", "SOLUTION", "CREAM", "GEL", "SPRAY"}),
        ("SOAP", {"LOTION", "AEROSOL", "SOLUTION", "CREAM"}),
        ("MASK", {"LOTION", "AEROSOL", "SOLUTION"}),
        ("SERUM", {"LOTION", "AEROSOL"}),
        ("MOUTHWASH", {"TABLET", "CAPSULE"}),
    ]
    forms = set(m.group(1).upper() for m in FORM_RE.finditer(n))
    for prod, bad_forms in product_form_conflicts:
        if prod in n and (forms & bad_forms):
            flags.append(f"{prod}+{'/'.join(sorted(forms & bad_forms))}")
    if any(p in n for p in ["SHAMPOO", "SOAP", "CLEANSER", "SUNSCREEN", "LOTION", "CREAM", "SERUM", "MASK"]) and any(
        r in n for r in [" ORAL", " PARENTERAL", " INTRAVENOUS", " INTRAMUSCULAR"]
    ):
        flags.append("topical-product-with-systemic-route")
    return flags


def _read_table(path, sheet):
    path = str(path)
    if path.lower().endswith((".xlsx", ".xlsm", ".xls")):
        return pd.read_excel(path, sheet_name=sheet, dtype=str)
    return pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8-sig")


def _map_eda_columns(cols):
    colmap = {}
    for c in cols:
        cl = norm_text(c).lower()
        if "wssrvcode" in cl or ("srvcode" in cl and "g" not in cl.replace("ws", "")):
            colmap.setdefault("wsSrvCode", c)
        if "gsrvcode" in cl or "ژنریک" in c:
            colmap.setdefault("gSrvCode", c)
        if c == "نام دارو" or "name" in cl:
            colmap.setdefault("name", c)
        if "srvbimsw" in cl or "کد پوشش" in c:
            colmap.setdefault("srvBimSw", c)
        if "وضعیت پوشش" in c or "covstatus" in cl:
            colmap.setdefault("covStatus", c)
    for k, v in [
        ("wsSrvCode", "کد دارو در تأمین (wsSrvCode)"), ("gSrvCode", "کد ژنریک (gSrvCode)"),
        ("name", "نام دارو"), ("srvBimSw", "کد پوشش (srvBimSw)"), ("covStatus", "وضعیت پوشش"),
    ]:
        if v in cols:
            colmap[k] = v
    return colmap


def run_eda(tamin, pdf, out, sheet=DEFAULT_SHEET):
    """Run the full EDA and write JSON/Markdown/sample-slice artifacts."""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    tamin, pdf = Path(tamin), Path(pdf)
    df = _read_table(tamin, sheet)
    df.columns = [norm_text(c) for c in df.columns]
    raw_rows = len(df)
    colmap = _map_eda_columns(df.columns)
    summary = {
        "dataset": {"path": str(tamin), "sheet": sheet, "rows": raw_rows, "columns": df.columns.tolist(), "column_map": colmap},
    }

    schema = []
    for c in df.columns:
        s = df[c]
        nulls = int(s.isna().sum())
        empties = int(s.fillna("").astype(str).map(is_placeholder).sum())
        nonempty = s.fillna("").astype(str).map(lambda x: not is_placeholder(x))
        inferred = str(s[nonempty].astype(str).map(
            lambda x: "int" if re.fullmatch(r"-?\d+", x.strip()) else "float" if re.fullmatch(r"-?\d+\.\d+", x.strip()) else "str"
        ).mode().iloc[0]) if nonempty.any() else "empty"
        schema.append({
            "column": c, "dtype": str(s.dtype), "inferred": inferred,
            "null_count": nulls, "null_pct": round(nulls / raw_rows * 100, 4),
            "placeholder_count": empties, "placeholder_pct": round(empties / raw_rows * 100, 4),
            "nonempty_count": int(nonempty.sum()),
            "unique_nonempty": int(s[nonempty].astype(str).str.strip().nunique()),
        })
    summary["schema"] = schema

    df_str = df.fillna("").astype(str).apply(lambda col: col.str.strip())
    exact_dups = int(df_str.duplicated().sum())
    ci_dups = int(df_str.apply(lambda col: col.str.lower()).duplicated().sum())
    summary["duplicates"] = {
        "exact_duplicate_rows": exact_dups, "case_insensitive_duplicate_rows": ci_dups,
        "exact_duplicate_pct": round(exact_dups / raw_rows * 100, 4),
        "case_insensitive_duplicate_pct": round(ci_dups / raw_rows * 100, 4),
    }

    id_cols = [c for c in dict.fromkeys([colmap.get("wsSrvCode"), colmap.get("gSrvCode")]) if c]
    id_report = {}
    for c in id_cols:
        s = df[c].fillna("").astype(str).str.strip()
        nonempty = s[~s.map(is_placeholder)]
        dup_vals = nonempty[nonempty.duplicated(keep=False)]
        id_report[c] = {
            "nonempty": int(len(nonempty)), "unique_nonempty": int(nonempty.nunique()),
            "duplicate_rows": int(dup_vals.shape[0]), "duplicate_values": int(dup_vals.nunique()),
            "top_duplicates": dup_vals.value_counts().head(15).to_dict(),
        }
    summary["id_uniqueness"] = id_report

    name_col = colmap.get("name")
    noise = {}
    for c in [c for c in df.columns if df[c].dtype == object]:
        s = df[c].fillna("").astype(str)
        sn = s[~s.map(is_placeholder)]
        noise[c] = {
            "excel_formula_errors": {e: int(sn.str.contains(re.escape(e), case=False, na=False).sum()) for e in EXCEL_ERRORS},
            "non_ascii_rows": int(sn.map(lambda x: bool(NON_ASCII_RE.search(norm_text(x)))).sum()),
            "stray_punct_rows": int(sn.map(lambda x: bool(STRAY_PUNCT_RE.search(norm_text(x)))).sum()),
            "very_short_rows": int(sn.map(lambda x: bool(SHORT_RE.match(norm_text(x)))).sum()),
            "mixed_script_rows": int(sn.map(lambda x: bool(re.search(r"[A-Za-z]", x)) and bool(re.search(r"[\u0600-\u06FF]", x))).sum()),
        }
        if c == name_col:
            dup_mask = sn.map(lambda x: bool(LEADING_CODE_DUP_RE.match(norm_text(x))))
            noise[c]["duplicated_leading_code_rows"] = int(dup_mask.sum())
            noise[c]["duplicated_leading_code_examples"] = sn[dup_mask].head(10).tolist()
    summary["string_noise"] = noise

    token_summary = {}
    if name_col:
        names = df[name_col].fillna("").astype(str).map(norm_text)
        forms, routes, strengths, packs = [], [], [], []
        form_counter, route_counter = Counter(), Counter()
        unit_counter, pack_counter = Counter(), Counter()
        conflict_rows = []
        for idx, n in names.items():
            f, r, st, pk = extract_tokens(n)
            forms.append(f)
            routes.append(r)
            strengths.append(st)
            packs.append(pk)
            form_counter.update(f)
            route_counter.update(r)
            for s in st:
                m = re.search(r"(mg/ml|mcg/ml|g/ml|iu/ml|mg|mcg|µg|g|kg|ml|mL|l|L|iu|IU|%|mmol|mEq)", s, re.I)
                if m:
                    unit_counter[m.group(1).lower()] += 1
            for p in pk:
                m = re.search(r"(tablet|tablets|capsule|capsules|cap|caps|sachet|sachets|ampoule|ampoules|vial|vials|ml|mL|l|L|g|kg|pcs?)", p, re.I)
                if m:
                    pack_counter[m.group(1).lower()] += 1
            cf = conflict_flags(n)
            if cf:
                conflict_rows.append({"row_index": int(idx), "name": n, "conflicts": cf})
        token_summary = {
            "rows_with_any_form_token": int(sum(1 for f in forms if f)),
            "rows_with_any_route_token": int(sum(1 for r in routes if r)),
            "rows_with_any_strength_token": int(sum(1 for s in strengths if s)),
            "rows_with_any_pack_token": int(sum(1 for p in packs if p)),
            "top_forms": form_counter.most_common(25), "top_routes": route_counter.most_common(25),
            "top_strength_units": unit_counter.most_common(25), "top_pack_units": pack_counter.most_common(25),
            "product_type_dosage_form_conflicts": {"count": len(conflict_rows), "examples": conflict_rows[:30]},
        }
    summary["name_token_parsing"] = token_summary

    cov = {}
    srv_col, cov_col = colmap.get("srvBimSw"), colmap.get("covStatus")
    if srv_col and cov_col:
        ct = pd.crosstab(
            df[srv_col].fillna("").astype(str).str.strip().replace({"": "<EMPTY>"}),
            df[cov_col].fillna("").astype(str).str.strip().replace({"": "<EMPTY>"}), dropna=False,
        )
        ct_records = []
        for i, row in ct.iterrows():
            for j, val in row.items():
                ct_records.append({"srvBimSw": i, "covStatus": j, "count": int(val), "pct": round(val / raw_rows * 100, 4)})
        cov["crosstab"] = ct_records
        cov["srvBimSw_counts"] = df[srv_col].fillna("").astype(str).str.strip().replace({"": "<EMPTY>"}).value_counts().to_dict()
        cov["covStatus_counts"] = df[cov_col].fillna("").astype(str).str.strip().replace({"": "<EMPTY>"}).value_counts().to_dict()
    if name_col:
        ptype = df[name_col].fillna("").astype(str).map(detect_product_type)
        df["_ptype"] = ptype
        cov["product_type_counts"] = ptype.value_counts().to_dict()
        if cov_col:
            cov["product_type_by_covStatus"] = df.groupby([
                df[cov_col].fillna("").astype(str).str.strip().replace({"": "<EMPTY>"}), "_ptype"
            ]).size().reset_index(name="count").to_dict(orient="records")
        if srv_col:
            cov["product_type_by_srvBimSw"] = df.groupby([
                df[srv_col].fillna("").astype(str).str.strip().replace({"": "<EMPTY>"}), "_ptype"
            ]).size().reset_index(name="count").to_dict(orient="records")
    summary["coverage_domain"] = cov

    fanout = {}
    gcol = colmap.get("gSrvCode")
    if gcol and name_col:
        tmp = df.copy()
        tmp["_name_norm"] = tmp[name_col].fillna("").astype(str).map(norm_name_for_sig)
        toks = tmp[name_col].fillna("").astype(str).map(extract_tokens)
        tmp["_forms"] = toks.map(lambda x: "|".join(x[0]))
        tmp["_routes"] = toks.map(lambda x: "|".join(x[1]))
        tmp["_strengths"] = toks.map(lambda x: "|".join(sorted(set(x[2]))))
        tmp["_sig"] = tmp["_name_norm"] + "||" + tmp["_forms"] + "||" + tmp["_routes"] + "||" + tmp["_strengths"]
        g = tmp[gcol].fillna("").astype(str).str.strip()
        valid = ~g.map(is_placeholder)
        grp = tmp.loc[valid].groupby(g[valid])
        multi = []
        for gcode, sub in grp:
            sigs = sub["_sig"].nunique()
            names_n = sub["_name_norm"].nunique()
            if sigs > 1 or names_n > 1:
                examples = sub[[colmap.get("wsSrvCode", sub.columns[0]), name_col, "_forms", "_routes", "_strengths"]].head(8)
                ex = []
                for _, r in examples.iterrows():
                    ex.append({
                        "wsSrvCode": norm_text(r.get(colmap.get("wsSrvCode", ""), "")),
                        "name": norm_text(r.get(name_col, "")), "forms": norm_text(r.get("_forms", "")),
                        "routes": norm_text(r.get("_routes", "")), "strengths": norm_text(r.get("_strengths", "")),
                    })
                multi.append({
                    "gSrvCode": gcode, "row_count": int(len(sub)), "distinct_signatures": int(sigs),
                    "distinct_norm_names": int(names_n), "examples": ex,
                })
        multi.sort(key=lambda x: (x["distinct_signatures"], x["row_count"]), reverse=True)
        fanout["gSrvCode_fanout"] = {
            "groups_total": int(grp.ngroups), "groups_multi_signature": len(multi),
            "groups_multi_norm_name": int(sum(1 for m in multi if m["distinct_norm_names"] > 1)),
            "top_examples": multi[:25],
        }
    summary["grouping_fanout"] = fanout

    pdf_report = {"path": str(pdf), "parsed": False}
    if pdf.exists() and pdfplumber is not None:
        try:
            rows = []
            with pdfplumber.open(str(pdf)) as pdf_obj:
                for pi, page in enumerate(pdf_obj.pages):
                    for t in page.extract_tables() or []:
                        for r in t:
                            if not r:
                                continue
                            cells = [norm_text(c) for c in r]
                            if any(cells):
                                rows.append({"page": pi + 1, "cells": cells})
            data_rows, header = [], None
            for r in rows:
                cells = r["cells"]
                joined = " ".join(cells)
                if "IRC" in joined and ("کیرنژ" in joined or "مان" in joined):
                    header = cells
                    continue
                if "IRC" in cells or "کیرنژ دک" in joined:
                    continue
                data_rows.append(r)
            parsed = []
            for r in data_rows:
                c = r["cells"] + [""] * (6 - len(r["cells"]))
                irc, gcode = c[-1], c[3] if len(c) > 4 else ""
                gname = c[2] if len(c) > 3 else ""
                trade = c[1] if len(c) > 2 else ""
                maker = c[0] if len(c) > 1 else ""
                irc_clean, gcode_clean = re.sub(r"\D", "", irc), re.sub(r"\D", "", gcode)
                if not gcode_clean and not irc_clean and not gname:
                    continue
                parsed.append({
                    "page": r["page"], "maker": maker, "trade_name": trade, "generic_name": gname,
                    "generic_code": gcode_clean or gcode, "irc": irc_clean or irc,
                })
            pdf_df = pd.DataFrame(parsed)
            pdf_report.update({"parsed": True, "rows": int(len(pdf_df)), "header_detected": header,
                               "columns_detected": ["maker", "trade_name", "generic_name", "generic_code", "irc"]})
            if not pdf_df.empty:
                err_mask = pdf_df.apply(
                    lambda col: col.astype(str).str.contains("|".join([re.escape(e) for e in EXCEL_ERRORS]), case=False, na=False)
                ).any(axis=1)
                pdf_report["excel_error_rows"] = int(err_mask.sum())
                pdf_report["excel_error_examples"] = pdf_df[err_mask].head(20).to_dict(orient="records")
                pdf_report["null_or_empty_generic_code"] = int(pdf_df["generic_code"].fillna("").astype(str).map(is_placeholder).sum())
                pdf_report["null_or_empty_generic_name"] = int(pdf_df["generic_name"].fillna("").astype(str).map(is_placeholder).sum())
                pdf_df["_forms"] = pdf_df["generic_name"].map(lambda x: "|".join(extract_tokens(x)[0]))
                pdf_df["_routes"] = pdf_df["generic_name"].map(lambda x: "|".join(extract_tokens(x)[1]))
                pdf_df["_strengths"] = pdf_df["generic_name"].map(lambda x: "|".join(sorted(set(extract_tokens(x)[2]))))
                pdf_df["_packs"] = pdf_df["generic_name"].map(lambda x: "|".join(sorted(set(extract_tokens(x)[3]))))
                multi = []
                for gcode, sub in pdf_df[pdf_df["generic_code"].fillna("").astype(str).str.strip() != ""].groupby("generic_code"):
                    sig = sub["_forms"] + "||" + sub["_routes"] + "||" + sub["_strengths"] + "||" + sub["_packs"]
                    if sig.nunique() > 1:
                        multi.append({
                            "generic_code": gcode, "row_count": int(len(sub)), "distinct_signature_count": int(sig.nunique()),
                            "forms": sorted(set("|".join(sub["_forms"]).split("|")) - {""}),
                            "routes": sorted(set("|".join(sub["_routes"]).split("|")) - {""}),
                            "strengths": sorted(set("|".join(sub["_strengths"]).split("|")) - {""})[:15],
                            "packs": sorted(set("|".join(sub["_packs"]).split("|")) - {""})[:15],
                            "examples": sub[["trade_name", "generic_name", "irc", "page"]].head(6).to_dict(orient="records"),
                        })
                multi.sort(key=lambda x: (x["distinct_signature_count"], x["row_count"]), reverse=True)
                pdf_report["generic_code_multi_signature"] = {
                    "groups_total": int(pdf_df["generic_code"].nunique()), "groups_multi_signature": len(multi),
                    "top_examples": multi[:25],
                }
        except Exception as e:  # pragma: no cover
            pdf_report["error"] = str(e)
    summary["pdf_registry"] = pdf_report

    sample_rows, seen_idx = [], set()

    def add_rows(mask, reason, n):
        idxs = df.index[mask].tolist() if isinstance(mask, pd.Series) else list(mask)
        count = 0
        for i in idxs:
            if i in seen_idx:
                continue
            seen_idx.add(i)
            rec = {"sample_reason": reason}
            for k in ["wsSrvCode", "gSrvCode", "name", "srvBimSw", "covStatus"]:
                rec[k] = norm_text(df.at[i, colmap[k]]) if colmap.get(k) else ""
            rec["product_type"] = detect_product_type(rec["name"])
            forms, routes, strengths, _packs = extract_tokens(rec["name"])
            rec["forms"], rec["routes"] = "|".join(forms), "|".join(routes)
            rec["strengths"], rec["conflicts"] = "|".join(strengths[:4]), "|".join(conflict_flags(rec["name"]))
            rec["dup_leading_code"] = bool(LEADING_CODE_DUP_RE.match(rec["name"]))
            sample_rows.append(rec)
            count += 1
            if count >= n:
                break

    if name_col:
        ptype = df[name_col].fillna("").astype(str).map(detect_product_type)
        drug_like = ptype.isin(["clinical/pharmaceutical-like", "mixed/ambiguous"])
        covstatus = df[colmap["covStatus"]].fillna("").astype(str) if colmap.get("covStatus") else pd.Series([""] * len(df))
        srv = df[colmap["srvBimSw"]].fillna("").astype(str) if colmap.get("srvBimSw") else pd.Series([""] * len(df))
        covered = covstatus.str.contains("تحت پوشش|پوشش", na=False) & ~covstatus.str.contains("بدون پوشش", na=False) | srv.str.strip().eq("1")
        uncovered = covstatus.str.contains("بدون پوشش", na=False) | srv.str.strip().eq("2")
        add_rows(drug_like & covered, "covered_drug_like", 8)
        add_rows(drug_like & uncovered, "uncovered_drug_like", 8)
        cosme = ptype.eq("cosmeceutical/personal-care/otc-like") | df[name_col].fillna("").astype(str).str.contains("ZIXAR", case=False, na=False)
        add_rows(cosme, "cosmeceutical_personal_care", 8)
        conflict_mask = df[name_col].fillna("").astype(str).map(lambda x: len(conflict_flags(x)) > 0)
        dup_mask = df[name_col].fillna("").astype(str).map(lambda x: bool(LEADING_CODE_DUP_RE.match(norm_text(x))))
        err_mask = df.apply(lambda col: col.fillna("").astype(str).str.contains("|".join([re.escape(e) for e in EXCEL_ERRORS]), case=False, na=False)).any(axis=1)
        add_rows(conflict_mask | dup_mask | err_mask, "conflict_dup_or_noise", 8)
        if gcol:
            tmp = df[[gcol, name_col]].copy()
            tmp["_sig"] = tmp[name_col].fillna("").astype(str).map(
                lambda n: norm_name_for_sig(n) + "||" + "|".join(extract_tokens(n)[0]) + "||" + "|".join(extract_tokens(n)[1]) + "||" + "|".join(sorted(set(extract_tokens(n)[2])))
            )
            g = tmp[gcol].fillna("").astype(str).str.strip()
            valid = ~g.map(is_placeholder)
            counts = tmp.loc[valid].groupby(g[valid])["_sig"].nunique()
            multi_codes = set(counts[counts > 1].index.astype(str).tolist())
            add_rows(df[gcol].fillna("").astype(str).str.strip().isin(multi_codes), "multi_signature_gSrvCode", 8)

    sample_df = pd.DataFrame(sample_rows).head(40)
    sample_path = out / "sample_slice.csv"
    sample_df.to_csv(sample_path, index=False)

    json_path = out / "eda_summary.json"
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)

    md_path = out / "eda_summary.md"
    md = [
        "# Tamin-drugs EDA Summary\n", "## Dataset & Schema\n",
        f"- Rows: **{summary['dataset']['rows']}**",
        f"- Columns: {', '.join(summary['dataset']['columns'])}",
        f"- Column map: `{json.dumps(summary['dataset']['column_map'], ensure_ascii=False)}`",
        f"- Exact duplicate rows: **{summary['duplicates']['exact_duplicate_rows']}** ({summary['duplicates']['exact_duplicate_pct']}%)",
        f"- Case-insensitive duplicate rows: **{summary['duplicates']['case_insensitive_duplicate_rows']}** ({summary['duplicates']['case_insensitive_duplicate_pct']}%)\n",
        "| Column | dtype | inferred | null % | placeholder % | unique nonempty |",
        "|---|---|---:|---:|---:|---:|",
    ]
    for s in summary["schema"]:
        md.append(f"| {s['column']} | {s['dtype']} | {s['inferred']} | {s['null_pct']} | {s['placeholder_pct']} | {s['unique_nonempty']} |")
    md.append("\n## ID Uniqueness\n")
    for c, r in summary["id_uniqueness"].items():
        md.append(f"- **{c}**: nonempty={r['nonempty']}, unique={r['unique_nonempty']}, duplicate_rows={r['duplicate_rows']}, duplicate_values={r['duplicate_values']}")
        if r["top_duplicates"]:
            md.append(f"  - top duplicates: {list(r['top_duplicates'].items())[:5]}")
    md.append("\n## String Noise / Extraction\n")
    for c, r in summary["string_noise"].items():
        err_total = sum(r["excel_formula_errors"].values())
        md.append(f"- **{c}**: excel_errors={err_total}, non_ascii={r['non_ascii_rows']}, stray_punct={r['stray_punct_rows']}, very_short={r['very_short_rows']}, mixed_script={r['mixed_script_rows']}" + (f", dup_leading_code={r.get('duplicated_leading_code_rows', 0)}" if c == name_col else ""))
    if summary.get("name_token_parsing"):
        tp = summary["name_token_parsing"]
        md += [
            "\n## Name Token Parsing\n",
            f"- rows with form: {tp['rows_with_any_form_token']}, route: {tp['rows_with_any_route_token']}, strength: {tp['rows_with_any_strength_token']}, pack: {tp['rows_with_any_pack_token']}",
            f"- top forms: {tp['top_forms'][:10]}", f"- top routes: {tp['top_routes'][:10]}",
            f"- top strength units: {tp['top_strength_units'][:10]}",
            f"- conflicts: {tp['product_type_dosage_form_conflicts']['count']}",
        ]
        for ex in tp["product_type_dosage_form_conflicts"]["examples"][:10]:
            md.append(f"  - row {ex['row_index']}: {ex['conflicts']} | {ex['name'][:140]}")
    md.append("\n## Coverage & Domain\n")
    cov = summary.get("coverage_domain", {})
    if cov.get("srvBimSw_counts"):
        md.append(f"- srvBimSw counts: {cov['srvBimSw_counts']}")
    if cov.get("covStatus_counts"):
        md.append(f"- covStatus counts: {cov['covStatus_counts']}")
    if cov.get("product_type_counts"):
        md.append(f"- product type heuristic: {cov['product_type_counts']}")
    md.append("\n## Grouping / Fan-out\n")
    gf = summary.get("grouping_fanout", {}).get("gSrvCode_fanout")
    if gf:
        md.append(f"- gSrvCode groups: {gf['groups_total']}, multi-signature: {gf['groups_multi_signature']}, multi-norm-name: {gf['groups_multi_norm_name']}")
        for ex in gf["top_examples"][:10]:
            md.append(f"  - gSrvCode {ex['gSrvCode']}: rows={ex['row_count']}, sigs={ex['distinct_signatures']}, names={ex['distinct_norm_names']}")
            for e in ex["examples"][:2]:
                md.append(f"    - {e['wsSrvCode']} | {e['name'][:120]} | {e['forms']} | {e['routes']} | {e['strengths']}")
    md.append("\n## PDF Registry (26.pdf)\n")
    pr = summary.get("pdf_registry", {})
    md.append(f"- parsed: {pr.get('parsed')} rows={pr.get('rows')} excel_errors={pr.get('excel_error_rows')} empty_gcode={pr.get('null_or_empty_generic_code')} empty_gname={pr.get('null_or_empty_generic_name')}")
    if pr.get("generic_code_multi_signature"):
        ms = pr["generic_code_multi_signature"]
        md.append(f"- generic code groups: {ms['groups_total']}, multi-signature: {ms['groups_multi_signature']}")
        for ex in ms["top_examples"][:10]:
            md.append(f"  - gcode {ex['generic_code']}: rows={ex['row_count']}, sigs={ex['distinct_signature_count']}, forms={ex['forms'][:5]}, routes={ex['routes'][:5]}")
    md += ["\n## Outputs\n", f"- `{json_path}`\n- `{md_path}`\n- `{sample_path}`"]
    with open(md_path, "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")

    print("EDA complete")
    print(f"rows={summary['dataset']['rows']} cols={len(summary['dataset']['columns'])}")
    print(f"exact_dups={summary['duplicates']['exact_duplicate_rows']} ci_dups={summary['duplicates']['case_insensitive_duplicate_rows']}")
    if name_col:
        tp = summary["name_token_parsing"]
        print(f"name_noise: dup_leading_code={summary['string_noise'][name_col].get('duplicated_leading_code_rows', 0)} excel_errors={sum(summary['string_noise'][name_col]['excel_formula_errors'].values())} conflicts={tp['product_type_dosage_form_conflicts']['count']}")
    if gf:
        print(f"gSrvCode fanout: groups={gf['groups_total']} multi_signature={gf['groups_multi_signature']}")
    if pr.get("parsed"):
        ms = pr.get("generic_code_multi_signature", {})
        print(f"pdf: rows={pr.get('rows')} multi_sig_gcode={ms.get('groups_multi_signature', 0)} excel_errors={pr.get('excel_error_rows', 0)}")
    print(f"outputs: {json_path}, {md_path}, {sample_path}")
    return summary
