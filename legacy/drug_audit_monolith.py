#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
drug_audit.py - L2 unification audit for an insurer drug list (Tamin).

What it does (in order):
  0. Loads the file STRICTLY as strings (leading zeros in wsSrvCode/gSrvCode are preserved).
  1. Name-length statistics over all rows (max, count/share at max, distribution, cap test).
  2. Coverage-inheritance test (wsSrvCode == gSrvCode rows vs their group's other rows).
  3. Scope classifier (drug / vaccine_biologic / radiopharmaceutical / cosmetic_personal_care /
     supplement_food / device / unknown) with reasons.
  4. Dual-pattern name parser (canonical vs brand-first vs tail-strength, [BRAND] tag,
     concentration vs pack-size split, unit normalisation).
  5. Four-bucket audit of gSrvCode groups:
        A  coherent group            B  conflicting group (hard conflict)
        C  null gSrvCode rows -> link candidates       D  cross-code duplicate candidates
     (non-drug scopes are tagged OUT_OF_SCOPE and are not audited at L2.)
  6. Optional check against the IRC registry PDF (generic code -> generic name).

Usage examples
  python drug_audit.py --tamin Tamin-drugs.xlsx --pdf 26.pdf --out out_full
  python drug_audit.py --tamin gsrvcode_50_groups.csv --pdf 26.pdf --out out_sample
  python drug_audit.py --selftest

Nothing here deletes or overwrites source data. Coverage fills are written to separate
`*_candidate` columns and only become `*_filled` if the empirical test supports it AND
--fill-coverage is passed.
"""
import argparse
import json
import math
import os
import re
import subprocess
import sys
import unicodedata
from collections import Counter, defaultdict

import numpy as np
import pandas as pd

# --------------------------------------------------------------------------------------
# 0. Constants / vocabularies
# --------------------------------------------------------------------------------------
PLACEHOLDERS = {"", "null", "none", "nan", "n/a", "na", "-", "--", "#n/a", "#value!", "#ref!", "<empty>"}

ROUTES = [  # longest first
    "INTRA-ARTICULAR", "INTRAVENOUS", "INTRAMUSCULAR", "SUBCUTANEOUS", "INTRADERMAL", "INTRATHECAL",
    "INTRAVITREAL", "INTRAVESICAL", "INTRASPINAL", "INTRAOCULAR", "INTRALESIONAL", "ENDOTRACHEAL",
    "HEMODIALYSIS", "IRRIGATION", "TRANSDERMAL", "PERIODONTAL", "PARENTERAL", "OPHTHALMIC",
    "RESPIRATORY", "SUBLINGUAL", "CUTANEOUS", "EPIDURAL", "URETHRAL", "VAGINAL", "TOPICAL",
    "RECTAL", "BUCCAL", "DENTAL", "NASAL", "OTIC", "ORAL",
]
ROUTE_RE = r"(?P<route>" + "|".join(ROUTES) + r")(?:\s*\((?:INHALATION|[A-Z ]+)\))?"
PARENTERAL_UMBRELLA = {"PARENTERAL", "INTRAVENOUS", "INTRAMUSCULAR", "SUBCUTANEOUS", "INTRADERMAL"}

FORM_BASES = [
    "TABLET", "CAPSULE", "INJECTION", "SOLUTION", "SUSPENSION", "CREAM", "OINTMENT", "GEL", "SYRUP",
    "POWDER", "SPRAY", "SUPPOSITORY", "EMULSION", "PATCH", "LOTION", "DROPS", "DROP", "AEROSOL", "FILM",
    "GRANULE", "GRANULES", "PASTE", "LIQUID", "KIT", "IMPLANT", "INHALANT", "LOZENGE", "PELLET", "SHAMPOO",
    "ELIXIR", "FOAM", "INSERT", "TROCHE", "GUM", "WAFER", "CONCENTRATE", "DISC", "RING", "JELLY",
    "TINCTURE", "SPONGE", "DRESSING", "SWAB", "ENEMA", "IRRIGANT", "CLEANSER", "SOAP", "STICK", "MOUTHWASH",
    "FIBER", "DOUCHE", "OIL", "MASK",
]
FORM_ABBREV = {"TAB": "TABLET", "TABS": "TABLET", "CAP": "CAPSULE", "CAPS": "CAPSULE", "INJ": "INJECTION",
               "SYR": "SYRUP", "SUPP": "SUPPOSITORY", "SUSP": "SUSPENSION", "SOL": "SOLUTION",
               "OINT": "OINTMENT", "AMP": "INJECTION", "AMPOULE": "INJECTION"}

# Qualifiers: coating words do NOT split L2; release/disintegration/reconstitution DO.
FORM_QUALIFIER_MAP = [
    (r"EXTENDED[- ]RELEASE|SUSTAINED[- ]RELEASE|CONTROLLED[- ]RELEASE|PROLONGED", "ER"),
    (r"DELAYED[- ]RELEASE|ENTERIC", "DR"),
    (r"CHEWABLE", "CHEW"),
    (r"ORALLY DISINTEGRATING|DISPERSIBLE", "ODT"),
    (r"EFFERVESCENT", "EFFERV"),
    (r"FOR SUSPENSION", "RECON_SUSP"),
    (r"FOR SOLUTION", "RECON_SOLN"),
    (r"LYOPHILIZED", "LYO"),
    (r"CONCENTRATE", "CONC"),
    (r"EMULSION", "EMUL"),
    (r"LIPOSOM", "LIPO"),
    (r"METERED", "METERED"),
]
IGNORED_QUALIFIERS = r"FILM[- ]COATED|SUGAR[- ]COATED|GELATIN[- ]COATED|COATED|LIQUID FILLED|PELLETS"

SALT_WORDS = {
    "HYDROCHLORIDE", "HCL", "SODIUM", "POTASSIUM", "CALCIUM", "SULFATE", "SULPHATE", "MALEATE", "FUMARATE",
    "TARTRATE", "MESYLATE", "BESYLATE", "ACETATE", "PHOSPHATE", "CITRATE", "SUCCINATE", "BROMIDE",
    "CHLORIDE", "NITRATE", "HYDROBROMIDE", "DIHYDRATE", "MONOHYDRATE", "TRIHYDRATE", "ANHYDROUS",
    "HEMIHYDRATE", "TROMETHAMINE", "MAGNESIUM", "DISODIUM", "LACTATE", "GLUCONATE", "OXALATE", "PAMOATE",
    "DIPROPIONATE", "VALERATE", "PROPIONATE", "BITARTRATE", "BESILATE", "MESILATE", "DIHYDROCHLORIDE",
}
ELEMENT_ONLY = {"SODIUM", "POTASSIUM", "CALCIUM", "MAGNESIUM", "ZINC", "IRON", "LITHIUM", "AMMONIUM",
                "SILVER", "COPPER", "SELENIUM", "WATER"}

# --- scope keyword sets (configurable) -------------------------------------------------
RADIO_RE = re.compile(r"\b(MCI|MBQ|GBQ|KBQ|FLUDEOXYGLUCOSE|TECHNETIUM|THALLIUM|LUTETIUM|GALLIUM|SM-EDTMP|"
                      r"IODINE[- ]?131|I-131|SAMARIUM|RADIO\w*|99M?TC|MIBI|MDP|DTPA|SESTAMIBI)\b|\(\s*\d+\s*F\s*\)", re.I)
BIOLOGIC_RE = re.compile(r"\b(VACCINE|TOXOID|IMMUNE GLOBULIN|IMMUNOGLOBULIN|GLOBULIN|ANTIVENOM|ANTITOXIN|"
                         r"ANTISERUM|ALBUMIN|FACTOR (?:VII|VIII|IX|X|XIII)|\w+MAB|\w+CEPT|INTERFERON|"
                         r"ERYTHROPOIETIN|ERYTHROPOETIN|\w*GRASTIM|FIBRINOGEN|THROMBIN|BOTULINUM|HYALURONIDASE|"
                         r"STREPTOKINASE|ALTEPLASE|TENECTEPLASE|\w+KINASE)\b", re.I)
COSMETIC_RE = re.compile(r"\b(SHAMPOO|CONDITIONER|BODY WASH|HAIR MASK|MASK|MOISTURI[ZS]\w*|SUNSCREEN|SUN CARE|"
                         r"MOUTHWASH|TOOTHPASTE|DEODORANT|LIP BALM|SOAP|WIPES?|CLEANSER|TONER|MICELLAR|"
                         r"HAIR (?:OIL|SERUM|COLOR|DYE|SPRAY|GEL)|FACE WASH|SCRUB|PERFUME|COLOGNE|NAIL|"
                         r"SHAVING|AFTER ?SHAVE|BODY (?:LOTION|CREAM|MIST|BUTTER)|HAND CREAM|FOOT CREAM|"
                         r"ANTI[- ]?(?:ACNE|WRINKLE|AGING)|HYDRATING|EXTRACT|ARGAN)\b", re.I)
SUPPLEMENT_RE = re.compile(r"\b(WHEY|CREATINE|PROTEIN|BCAA|AMINO ACIDS?|MASS GAINER|PRE[- ]WORKOUT|ICE CREAM|"
                           r"FORMULA|COMPOSITE|NUTRITION\w*|DIETARY|21ST CENTURY|OMEGA[- ]?3|COLLAGEN|PROBIOTIC|"
                           r"HAIR, SKIN)\b", re.I)
DEVICE_RE = re.compile(r"\b(DEVICE|NEEDLE|SYRINGE|CATHETER|GLUCOMETER|LANCET|TEST STRIP|STRIPS?|PEN|"
                       r"BANDAGE|GAUZE|DRESSING|MASKS?|GLOVES?|THERMOMETER|SPACER|NEBULI[ZS]ER)\b", re.I)
DEVICE_FA_RE = re.compile(r"(قلم|سرنگ|سوزن|نوار|دستگاه|گلوکومتر)")
CLINICAL_FORM_ROUTE = {"INTRAVENOUS", "INTRAMUSCULAR", "SUBCUTANEOUS", "PARENTERAL", "OPHTHALMIC", "NASAL",
                       "VAGINAL", "RECTAL", "SUBLINGUAL", "ORAL", "RESPIRATORY", "OTIC", "TRANSDERMAL"}

# --- numbers / units ----------------------------------------------------------------------
UNIT_MAP = {  # raw -> (canonical, family, factor_to_base)  families: mass(mg) vol(mL) act iu pct dose count
    "MG": ("mg", "mass", 1.0), "MCG": ("mcg", "mass", 0.001), "UG": ("mcg", "mass", 0.001), "G": ("g", "mass", 1000.0),
    "GM": ("g", "mass", 1000.0), "KG": ("kg", "mass", 1e6), "NG": ("ng", "mass", 1e-6),
    "ML": ("mL", "vol", 1.0), "L": ("L", "vol", 1000.0), "DL": ("dL", "vol", 100.0),
    "IU": ("IU", "iu", 1.0), "[IU]": ("IU", "iu", 1.0), "U": ("unit", "iu", 1.0), "UNIT": ("unit", "iu", 1.0),
    "UNITS": ("unit", "iu", 1.0), "[USP'U]": ("unit", "iu", 1.0), "MEQ": ("mEq", "meq", 1.0),
    "MMOL": ("mmol", "meq", 1.0), "MOL": ("mol", "meq", 1000.0), "%": ("%", "pct", 1.0),
    "MCI": ("mCi", "act", 1.0), "UCI": ("uCi", "act", 0.001), "CI": ("Ci", "act", 1000.0),
    "MBQ": ("MBq", "act", 1 / 37.0), "GBQ": ("GBq", "act", 1000 / 37.0),
    "{DOSE}": ("dose", "dose", 1.0), "DOSE": ("dose", "dose", 1.0), "DOSES": ("dose", "dose", 1.0),
    "[IU]/ML": None,
}
UNIT_RE = r"(?:\{DOSE\}|\[IU\]|\[USP'U\]|MG|MCG|UG|NG|KG|GM|G|ML|DL|L|IU|UNITS?|U|MEQ|MMOL|MOL|MCI|UCI|CI|MBQ|GBQ|DOSES?|%)"
NUM_RE = r"(?:\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?|\.\d+)"
QTY_RE = rf"(?:{NUM_RE})\s*(?:{UNIT_RE})?(?![A-Za-z])"
# a chain: first component MUST carry a unit; later components may be unit-less ("/1")
CHAIN_RE = re.compile(
    rf"(?<![\w.])(?P<chain>{NUM_RE}\s*(?:{UNIT_RE})(?![A-Za-z])(?:\s*/\s*{QTY_RE})*)", re.I)
UNITLESS_RATIO_RE = re.compile(rf"(?<![\w.])(?P<chain>{NUM_RE}\s*/\s*{NUM_RE})(?![\w%])")
COMP_RE = re.compile(rf"(?P<num>{NUM_RE})\s*(?P<unit>{UNIT_RE})?(?![A-Za-z])", re.I)

BRACKET_RE = re.compile(r"\[([^\]]*)\]")
PERSIAN_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


# --------------------------------------------------------------------------------------
# Generic helpers
# --------------------------------------------------------------------------------------
def is_placeholder(x):
    return x is None or (isinstance(x, float) and math.isnan(x)) or str(x).strip().lower() in PLACEHOLDERS


def norm_fa(s):
    """Unify Arabic/Persian letters and digits; NFKC; strip zero-width chars."""
    if s is None:
        return ""
    s = str(s).translate(PERSIAN_DIGITS)
    s = s.replace("ي", "ی").replace("ك", "ک").replace("\u200c", " ").replace("\u200f", "").replace("\u200e", "")
    s = unicodedata.normalize("NFKC", s)
    return s


def clean_name(raw):
    s = norm_fa(raw)
    s = s.replace('"', " ").replace("\u201c", " ").replace("\u201d", " ")
    s = re.sub(r"\s+", " ", s).strip()
    return s


def fnum(x):
    x = x.replace(",", "")
    v = float(x)
    return int(v) if v == int(v) else round(v, 6)


# --------------------------------------------------------------------------------------
# 1. Loader (strict strings)
# --------------------------------------------------------------------------------------
COLUMN_PATTERNS = {
    "wsSrvCode": [r"wssrvcode", r"کد دارو در تامین", r"کد دارو در تأمین"],
    "gSrvCode": [r"gsrvcode", r"کد ژنریک"],
    "name": [r"^name$", r"نام دارو", r"drug_?name"],
    "srvBimSw": [r"srvbimsw", r"کد پوشش"],
    "covStatus": [r"covstatus", r"وضعیت پوشش"],
}


def map_columns(cols):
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
    ext = os.path.splitext(path)[1].lower()
    if ext in (".xlsx", ".xlsm", ".xls"):
        # sheet=None -> first sheet. dtype=str keeps '00394' intact.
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
    # Excel sometimes stores 12.0 for numbers read as text; drop the trailing .0 but keep zero padding.
    for c in ("wsSrvCode", "gSrvCode", "srvBimSw"):
        out[c] = out[c].str.replace(r"\.0$", "", regex=True)
    out["row_id"] = np.arange(len(out))
    return out, mapping


# --------------------------------------------------------------------------------------
# 2. Name-length statistics (full file)
# --------------------------------------------------------------------------------------
def name_length_stats(df):
    raw_len = df["name"].str.len()
    mx = int(raw_len.max())
    vc = raw_len.value_counts().sort_index()
    at_max = int((raw_len == mx).sum())
    near = {int(k): int(vc.get(k, 0)) for k in range(max(mx - 5, 0), mx + 1)}
    pct = {f"p{p}": float(np.percentile(raw_len, p)) for p in (50, 90, 95, 99, 99.9)}
    thresholds = {f">={t}": int((raw_len >= t).sum()) for t in (60, 80, 100, 120, 150, 200, 255)}
    hist = raw_len.groupby((raw_len // 10) * 10).size()
    # cap heuristic: pile-up at the max (>=0.2% of rows or >=5x the previous length) AND count>= 20
    prev = near.get(mx - 1, 0)
    pileup = at_max >= 20 and (at_max / len(df) >= 0.002 or at_max >= 5 * max(prev, 1))
    return {
        "rows": int(len(df)), "max_len": mx, "rows_at_max": at_max, "share_at_max": at_max / len(df),
        "mean_len": float(raw_len.mean()), "percentiles": pct, "counts_at_or_above": thresholds,
        "counts_near_max": near,
        "histogram_bin10": {f"{int(k)}-{int(k) + 9}": int(v) for k, v in hist.items()},
        "suspected_source_cap": bool(pileup),
        "interpretation": ("PILE-UP at the max length -> the source column may be capped; ask the insurer for untruncated names."
                           if pileup else
                           "No pile-up at the maximum -> no evidence of a hard cap in the source column."),
    }


# --------------------------------------------------------------------------------------
# 3. Coverage-inheritance test (full file)
# --------------------------------------------------------------------------------------
def cov_informative(df):
    return df["srvBimSw"].isin(["1", "2"])


def coverage_inheritance_test(df, min_pairs=200, agree_threshold=0.98):
    d = df.copy()
    d["has_g"] = d["gSrvCode"] != ""
    d["is_self"] = d["has_g"] & (d["wsSrvCode"] == d["gSrvCode"])
    d["inf"] = cov_informative(d)
    gsize = d[d.has_g].groupby("gSrvCode").size()
    parents = d[d.is_self].set_index("gSrvCode")
    d["group_has_parent"] = d["gSrvCode"].isin(parents.index)
    d["group_size"] = d["gSrvCode"].map(gsize).fillna(0).astype(int)

    def role(r):
        if not r.has_g:
            return "null_gSrvCode"
        if r.is_self:
            return "parent_row(ws==g)"
        return "child_in_group_with_parent" if r.group_has_parent else "child_in_group_without_parent"

    d["role"] = d.apply(role, axis=1)
    by_role = {}
    for rl, x in d.groupby("role"):
        by_role[rl] = {"rows": int(len(x)),
                       "informative_share": float(x.inf.mean()),
                       "srvBimSw_counts": {k or "<EMPTY>": int(v) for k, v in x.srvBimSw.value_counts().items()}}

    # child rows (non-parent) in groups with a parent
    ch = d[(d.role == "child_in_group_with_parent")].copy()
    ch["parent_sw"] = ch["gSrvCode"].map(parents["srvBimSw"])
    ch["parent_inf"] = ch["parent_sw"].isin(["1", "2"])
    both = ch[ch.inf & ch.parent_inf]
    agree = float((both.srvBimSw == both.parent_sw).mean()) if len(both) else float("nan")
    confusion = {f"child={a}|parent={b}": int(v) for (a, b), v in both.groupby(["srvBimSw", "parent_sw"]).size().items()}
    fillable = ch[(~ch.inf) & ch.parent_inf]
    # sibling consistency among informative children (does coverage vary by brand inside a group?)
    infc = ch[ch.inf]
    sib = infc.groupby("gSrvCode").srvBimSw.nunique()
    multi = sib[infc.groupby("gSrvCode").size() >= 2]
    sib_unanimous = float((multi == 1).mean()) if len(multi) else float("nan")

    if len(both) < min_pairs:
        decision = "insufficient_evidence"
        why = (f"only {len(both)} child/parent pairs have BOTH values informative (need >= {min_pairs}); "
               "the association H1 can be described but H2 (agreement) cannot be validated.")
    elif agree >= agree_threshold:
        decision = "supported"
        why = f"agreement {agree:.3f} >= {agree_threshold} over {len(both)} pairs"
    else:
        decision = "not_supported"
        why = f"agreement {agree:.3f} < {agree_threshold} over {len(both)} pairs"

    # candidates (never overwrites)
    cand = {}
    for rid, sw, st in zip(fillable.row_id, fillable.parent_sw, fillable.gSrvCode.map(parents["covStatus"])):
        cand[int(rid)] = (sw, st)
    return {
        "by_role": by_role,
        "children_in_parented_groups": int(len(ch)),
        "pairs_both_informative": int(len(both)),
        "agreement_rate": None if math.isnan(agree) else agree,
        "confusion": confusion,
        "children_empty_with_informative_parent_(fillable)": int(len(fillable)),
        "fill_value_distribution": {k: int(v) for k, v in fillable.parent_sw.value_counts().items()},
        "sibling_unanimity_rate_(groups>=2_informative_children)": None if math.isnan(sib_unanimous) else sib_unanimous,
        "groups_total": int(d[d.has_g].gSrvCode.nunique()),
        "groups_with_parent_row": int(d[d.is_self].gSrvCode.nunique()),
        "decision": decision, "decision_reason": why,
        "semantic_warning": ("Empty srvBimSw/covStatus means 'Tamin did not declare', which is NOT the same as 'covered'. "
                             "Even when the data test passes, treat inherited values as inferred and confirm the rule with the insurer."),
    }, cand


# --------------------------------------------------------------------------------------
# 4. Parser
# --------------------------------------------------------------------------------------
FORM_PHRASE = (r"(?P<form>(?:" + "|".join(FORM_BASES) + r")(?:\s*/\s*[A-Z]+)?"
               r"(?:\s*,\s*[A-Z][A-Z\- ]*?)*)")
FORM_ROUTE_RE = re.compile(rf"(?<![A-Z0-9\-]){FORM_PHRASE}\s+{ROUTE_RE}(?![A-Z])")
FORM_ONLY_RE = re.compile(r"(?<![A-Z0-9\-])(?P<form>" + "|".join(list(FORM_BASES) + list(FORM_ABBREV)) + r")(?![A-Z])")


def normalise_form(form_raw):
    """Return (form_key, form_base, release_flags, display). Coating qualifiers are ignored."""
    f = form_raw.upper()
    f = re.sub(IGNORED_QUALIFIERS, " ", f)
    flags = []
    for pat, tag in FORM_QUALIFIER_MAP:
        if re.search(pat, f):
            flags.append(tag)
    base = re.match(r"[A-Z]+", f.strip())
    base = base.group(0) if base else ""
    base = FORM_ABBREV.get(base, base)
    if base == "DROP":
        base = "DROPS"
    if "/" in f:  # 'SOLUTION/ DROPS'
        parts = [p.strip() for p in f.split(",")[0].split("/")]
        base = FORM_ABBREV.get(parts[0], parts[0])
        if len(parts) > 1 and parts[1].startswith("DROP"):
            flags.append("DROPS")
    # SOLUTION/SUSPENSION inside an injection are qualifiers too
    if base == "INJECTION":
        if "SUSPENSION" in f:
            flags.append("SUSP")
        if re.search(r"\bPOWDER\b", f):
            flags.append("POWDER")
        if re.search(r"\bSOLUTION\b", f) and "POWDER" not in flags:
            flags.append("SOLN")
        if re.search(r"EMULSION", f):
            flags.append("EMUL")
    if base == "POWDER" and "RECON_SUSP" not in flags and "SUSPENSION" in f:
        flags.append("RECON_SUSP")
    flags = sorted(set(flags))
    # plain INJECTION and INJECTION, SOLUTION are the same L2 form class (soft equivalence recorded)
    if base == "INJECTION" and flags == ["SOLN"]:
        flags = []
    return "|".join([base] + flags), base, flags


def _unit_info(u):
    if not u:
        return None
    return UNIT_MAP.get(u.upper().replace("UNITS", "UNIT") if u.upper() not in UNIT_MAP else u.upper())


def parse_chain(chain):
    """Parse '325 mg/40 mg/200 mg' | '100 mg/1mL' | '5 %/5 %' | '40 mg/1' into structured strength."""
    comps = []
    for part in chain.split("/"):
        m = COMP_RE.fullmatch(part.strip().replace("{dose}", "{DOSE}"))
        if not m:
            return None
        comps.append((fnum(m.group("num")), (m.group("unit") or "").upper()))
    return comps


def classify_chain(comps):
    """-> dict(kind, strengths[(v,u)], per=(v,u)|None, conc_mg_per_ml|None, flags)"""
    flags = []
    fam = [(_unit_info(u)[1] if _unit_info(u) else ("none" if u == "" else "unk")) for _, u in comps]
    per = None
    strengths = list(comps)
    last_v, last_u = comps[-1]
    if len(comps) >= 2:
        last_fam = fam[-1]
        prev_fam = fam[-2]
        is_den = ((last_fam in ("vol", "dose")) or (last_fam == "none" and last_v == 1) or
                  (last_fam == "mass" and last_v == 1 and prev_fam == "mass" and comps[-2][1] in ("MG", "MCG", "UG")
                   and last_u in ("G", "GM")))
        # both mass and different values => combination strengths, not a denominator
        if is_den and prev_fam not in ("vol", "dose"):
            per = (last_v, last_u)
            strengths = comps[:-1]
        elif last_fam == "none" and last_v != 1:
            flags.append("unitless_component")
    canon = []
    for v, u in strengths:
        info = _unit_info(u)
        canon.append((v, info[0] if info else (u.lower() if u else "")))
    per_c = None
    if per:
        info = _unit_info(per[1])
        per_c = (per[0], info[0] if info else (per[1].lower() if per[1] else ""))
        if per_c[1] == "" and per_c[0] == 1:   # '40 mg/1' == '40 mg' (per one unit); not a concentration
            per_c = None
            flags.append("unitless_denominator_1")
    # concentration in mg/mL for liquid-style strengths (only if every strength is mass or % and denominator is volume)
    conc = None
    if canon and all(_unit_info(u) and _unit_info(u)[1] in ("mass", "pct") for _, u in [(v, c) for v, c in
                     [(s[0], strengths[i][1]) for i, s in enumerate(canon)]]):
        pass
    conc_list = []
    ok = True
    for (v, u_c), (_, u_raw) in zip(canon, strengths):
        info = _unit_info(u_raw)
        if not info:
            ok = False
            break
        if info[1] == "pct":
            conc_list.append(v * 10.0)  # 1 % w/v == 10 mg/mL
        elif info[1] == "mass" and per_c and per_c[1] == "mL":
            conc_list.append(v * info[2] / per_c[0])
        elif info[1] == "mass" and per_c and per_c[1] == "L":
            conc_list.append(v * info[2] / (per_c[0] * 1000.0))
        else:
            ok = False
            break
    if ok and conc_list:
        conc = tuple(round(c, 6) for c in conc_list)
    kind = "ratio" if per_c else ("single" if len(canon) == 1 else "combo")
    return {"strengths": canon, "per": per_c, "conc_mg_per_ml": conc, "kind": kind, "flags": flags}


def split_strength_and_pack(text):
    """Find quantity chains in text. First chain with active unit (mass/pct/iu/meq/act) = strength;
    later vol/mass/dose-only chains = pack size. Returns dict."""
    chains = []
    for m in CHAIN_RE.finditer(text):
        comps = parse_chain(m.group("chain"))
        if comps:
            chains.append((m.start(), m.end(), m.group("chain"), comps))
    res = {"strength": None, "pack": None, "strength_span": None, "first_qty_pos": None, "flags": [],
           "strength_raw": None, "pack_raw": None}
    # unitless ratio like '0.2/1' (albumin): only when no chain carries an active strength
    has_active = False
    for _s, _e, _raw, _c in chains:
        _f = [(_unit_info(u)[1] if _unit_info(u) else "unk") for _, u in _c]
        if not all(f in ("vol", "dose") for f in _f) and not (len(_c) == 1 and _f[0] == "mass" and _c[0][1] in ("G", "KG", "GM")):
            has_active = True
    if not has_active:
        m = UNITLESS_RATIO_RE.search(text)
        if m:
            a, b = [fnum(x) for x in m.group("chain").split("/")]
            if b == 1 and 0 < a < 1:
                res["strength"] = {"strengths": [(fnum(str(round(a * 100, 6))), "%")], "per": None, "kind": "single",
                                   "conc_mg_per_ml": (round(a * 1000, 6),), "flags": ["unitless_ratio_assumed_w_v"]}
                res["strength_raw"] = m.group("chain")
                res["strength_span"] = (m.start(), m.end())
                res["flags"].append("unitless_ratio_assumed_w_v")
                res["first_qty_pos"] = min([m.start()] + [c[0] for c in chains])
                # remaining chains (pack) still handled below
                if not chains:
                    return res
    if not chains:
        return res
    if res["first_qty_pos"] is None:
        res["first_qty_pos"] = chains[0][0]
    pack_candidates = []
    for s, e, raw, comps in chains:
        info = classify_chain(comps)
        fams = [(_unit_info(u)[1] if _unit_info(u) else "unk") for _, u in comps]
        only_product_size = all(f in ("vol", "dose") for f in fams) or (len(comps) == 1 and fams[0] == "mass" and
                                                                         comps[0][1] in ("G", "KG", "GM"))
        if res["strength"] is None and not only_product_size:
            res["strength"] = info
            res["strength_raw"] = raw
            res["strength_span"] = (s, e)
        else:
            pack_candidates.append((s, raw, comps))
    # a single 'g/mL/kg' chain with no active strength is a pack (e.g. WATER 2 mL, SHAMPOO 400 mL)
    if pack_candidates:
        s, raw, comps = pack_candidates[-1]
        if len(comps) == 1:
            v, u = comps[0]
            info = _unit_info(u)
            res["pack"] = (v, info[0] if info else u.lower())
            res["pack_raw"] = raw
    # strength given as dose-only (e.g. '1 {DOSE}' for vaccines): keep as pack/dose, not strength
    return res


def strip_salt(ingr):
    """'METFORMIN HYDROCHLORIDE' -> ('METFORMIN','HYDROCHLORIDE'); '(AS X)' captured as salt."""
    s = ingr.strip()
    salt = []
    m = re.findall(r"\(\s*AS\s+([^)]+)\)", s, flags=re.I)
    for x in m:
        salt.append(x.strip().upper())
    s = re.sub(r"\(\s*AS\s+[^)]+\)", " ", s, flags=re.I)
    toks = s.upper().split()
    removed = 0
    while len(toks) > 1 and toks[-1] in SALT_WORDS and removed < 2:
        base_candidate = toks[:-1]
        if len(base_candidate) == 1 and base_candidate[0] in ELEMENT_ONLY:
            break
        salt.append(toks[-1])
        toks = toks[:-1]
        removed += 1
    return " ".join(toks).strip(" -,"), "+".join(salt)


def antigen_keys(text):
    t = text.upper()
    keys = set()
    pats = [("HIB", r"HEMOPHILUS|HAEMOPHILUS|\bHIB\b"), ("HEPATITIS_B", r"HEPATITIS B|\bHBV\b"),
            ("HEPATITIS_A", r"HEPATITIS A"), ("TETANUS", r"TETANUS|\bTT\b"), ("DIPHTHERIA", r"DIPHTHERIA"),
            ("PERTUSSIS", r"PERTUSSIS"), ("MENINGOCOCCAL", r"MENINGOCOC"), ("PNEUMOCOCCAL", r"PNEUMOCOC"),
            ("ROTAVIRUS", r"ROTAVIRUS"), ("HPV", r"PAPILLOMA|\bHPV\b"), ("RABIES", r"RABIES"),
            ("MEASLES", r"MEASLES|\bMMR\b"), ("POLIO", r"POLIO"), ("BCG", r"\bBCG\b"), ("VARICELLA", r"VARICELLA|ZOSTER"),
            ("TYPHOID", r"TYPHOID"), ("COVID", r"COVID|SARS")]
    for k, p in pats:
        if re.search(p, t):
            keys.add(k)
    if "HIB" not in keys and re.search(r"INFLUENZA|\bFLU\b|\bFLU[A-Z]*\b", t) and "VACCINE" in t:
        # brands like FLUAD/GRIPPOL are not detectable; only explicit words
        if re.search(r"INFLUENZA|\bFLU\b", t):
            keys.add("INFLUENZA")
    return keys


def parse_name(raw):
    """Core parser. Returns a flat dict."""
    name = clean_name(raw)
    out = {"name_clean": name, "brand_tag": "", "pattern": "unparsed", "ingredient_text": "", "ingredients": (),
           "ingredient_full": (), "salts": (), "form_raw": "", "form_key": "", "form_base": "", "route": "",
           "strength_kind": "", "strength_key": "", "strengths": (), "per": None, "conc_mg_per_ml": None,
           "pack": None, "pack_key": "", "head_text": "", "flags": [], "has_ingredient": False,
           "antigens": ()}
    if not name:
        out["flags"].append("empty_name")
        return out
    tag = BRACKET_RE.findall(name)
    out["brand_tag"] = " | ".join(t.strip() for t in tag)
    body = BRACKET_RE.sub(" ", name)
    body = re.sub(r"\s+", " ", body).strip()
    U = body.upper()

    # --- locate form + route
    m = FORM_ROUTE_RE.search(U)
    head, tail = "", ""
    if m:
        out["form_raw"] = m.group("form").strip()
        out["route"] = m.group("route")
        head, tail = U[:m.start()].strip(), U[m.end():].strip()
    else:
        out["flags"].append("no_form_route_pair")
        mf = None
        for mf_ in FORM_ONLY_RE.finditer(U):
            mf = mf_
            break
        if mf:
            out["form_raw"] = FORM_ABBREV.get(mf.group("form"), mf.group("form"))
            head, tail = U[:mf.start()].strip(), U[mf.end():].strip()
            mr = re.search(rf"(?<![A-Z]){ROUTE_RE}(?![A-Z])", tail)
            if mr:
                out["route"] = mr.group("route")
                tail = (tail[:mr.start()] + " " + tail[mr.end():]).strip()
            else:
                out["flags"].append("no_route")
        else:
            out["flags"].append("no_form")
            head, tail = U, ""
    if out["form_raw"]:
        out["form_key"], out["form_base"], _ = normalise_form(out["form_raw"])

    # --- strength / pack: look in head first (canonical), then tail (tail-strength / brand-first)
    sp_head = split_strength_and_pack(head)
    sp_tail = split_strength_and_pack(tail)
    strength_in = None
    if sp_head["strength"] is not None:
        strength_in, sp = "head", sp_head
    elif sp_tail["strength"] is not None:
        strength_in, sp = "tail", sp_tail
    else:
        sp = {"strength": None, "pack": None, "strength_raw": None, "pack_raw": None, "first_qty_pos": None, "flags": []}
    pack = sp_head["pack"] or sp_tail["pack"]
    # inhalant-style 'FORM ROUTE 0.3 mL 0.3 mL' -> same quantity twice = pack only
    out["flags"] += sp_head.get("flags", []) + sp_tail.get("flags", [])
    if sp["strength"]:
        st = sp["strength"]
        out["strength_kind"], out["strengths"], out["per"] = st["kind"], tuple(st["strengths"]), st["per"]
        out["conc_mg_per_ml"] = st["conc_mg_per_ml"]
        out["flags"] += st["flags"]
        out["strength_key"] = "/".join(f"{v}{u}" for v, u in st["strengths"]) + (f"/{st['per'][0]}{st['per'][1]}" if st["per"] else "")
    if pack:
        out["pack"] = pack
        out["pack_key"] = f"{pack[0]}{pack[1]}"
    # --- ingredient text
    if strength_in == "head":
        ing_txt = head[:sp_head["first_qty_pos"]].strip(" -,/")
        out["pattern"] = "canonical"
    elif strength_in == "tail":
        ing_txt = head.strip(" -,/")
        out["pattern"] = "tail_strength"   # sub-typed later (ingredient-first vs brand-first) using vocabulary
    else:
        cut = sp_head["first_qty_pos"]
        ing_txt = (head[:cut] if cut is not None else head).strip(" -,/")
        out["pattern"] = "no_strength"
    out["head_text"] = ing_txt
    out["ingredient_text"] = ing_txt
    return out


def split_ingredients(ing_txt):
    parts = [p.strip() for p in re.split(r"\s*/\s*|\s+\+\s+|\s+AND\s+", ing_txt) if p.strip()]
    base, full, salts = [], [], []
    for p in parts:
        b, s = strip_salt(p)
        base.append(b)
        full.append(re.sub(r"\s+", " ", re.sub(r"\(\s*AS\s+[^)]+\)", " ", p, flags=re.I)).strip().upper())
        salts.append(s)
    order = sorted(range(len(base)), key=lambda i: base[i])
    return tuple(base[i] for i in order), tuple(full[i] for i in order), tuple(salts[i] for i in order)


# --------------------------------------------------------------------------------------
# 5. Registry (IRC PDF) -> table of generic codes
# --------------------------------------------------------------------------------------
def build_registry_from_pdf(pdf_path, cache_csv=None):
    """Extract rows by PDF *stream order* (not x-sorted) and split cells at x-resets/gaps.
    generic_name = second-to-last cell (code is last) when clean; rows where the cell split is ambiguous are marked."""
    if cache_csv and os.path.exists(cache_csv):
        return pd.read_csv(cache_csv, dtype=str, keep_default_na=False)
    import pdfplumber

    def to_cells(ws):
        out, cell, prev = [], [], None
        for w in ws:
            if prev is not None and (w["x0"] < prev["x1"] - 1 or w["x0"] - prev["x1"] > 8 or abs(w["top"] - prev["top"]) > 4):
                out.append(cell)
                cell = []
            cell.append(w)
            prev = w
        if cell:
            out.append(cell)
        return [" ".join(w["text"] for w in c) for c in out]

    rows, cur = [], []
    with pdfplumber.open(pdf_path) as pdf:
        for pi, p in enumerate(pdf.pages):
            for w in p.extract_words(use_text_flow=True):
                if w["text"] == "IRC":
                    cur = []
                    continue
                if re.fullmatch(r"\d{16}", w["text"]):
                    rows.append((pi + 1, to_cells(cur), w["text"]))
                    cur = []
                else:
                    cur.append(w)
    recs = []
    for page, cs, irc in rows:
        generic, code, brand, quality = "", "", "", "ambiguous"
        if len(cs) >= 3 and re.fullmatch(r"\d{1,6}", cs[-1]):
            code, generic = cs[-1], cs[-2]
            brand = cs[-3] if len(cs) >= 4 or not re.search(r"[\u0600-\u06FF]", cs[-3]) else ""
            quality = "clean" if FORM_ROUTE_RE.search(generic.upper()) else "ambiguous"
        elif cs:
            m = re.search(r"(?<!\d)(\d{1,6})$", cs[-1])
            if m:
                code = m.group(1)
                generic = cs[-1][:m.start()].strip()
        if not code:
            m = re.search(r"(?<!\d)(\d{1,6})\s*$", " ".join(cs))
            code = m.group(1) if m else ""
        recs.append({"page": page, "generic_code": code, "irc": irc, "brand_cell": brand,
                     "generic_cell": generic, "quality": quality})
    reg = pd.DataFrame(recs)
    if cache_csv:
        reg.to_csv(cache_csv, index=False, encoding="utf-8-sig")
    return reg


def registry_code_table(reg):
    """One generic string per code (mode over clean rows) + parsed L2 signature."""
    rows = []
    for code, g in reg.groupby("generic_code"):
        clean = g[g.quality == "clean"]
        if len(clean):
            vc = clean.generic_cell.value_counts()
            gen, q = vc.index[0], "clean"
            alt = int(len(vc) - 1)
        else:
            gen, q, alt = "", "no_clean_row", 0
        p = parse_name(gen) if gen else None
        sig = None
        if p and p["strength_key"] is not None:
            ing = split_ingredients(p["ingredient_text"]) if p["ingredient_text"] else ((), (), ())
            sig = (ing[0], p["strength_key"], p["form_key"], route_class(p["route"]))
        rows.append({"generic_code": code, "n_irc_rows": len(g), "n_clean_rows": len(clean), "generic_name": gen,
                     "n_alt_generic_strings": alt, "quality": q,
                     "ingredients": " / ".join(ing[0]) if p and p["ingredient_text"] else "",
                     "strength_key": p["strength_key"] if p else "", "form_key": p["form_key"] if p else "",
                     "route": p["route"] if p else "", "pack_key": p["pack_key"] if p else "",
                     "conc_mg_per_ml": p["conc_mg_per_ml"] if p else None})
    return pd.DataFrame(rows)


def build_ingredient_vocab(reg_codes):
    vocab = Counter()
    for ing in reg_codes["ingredients"]:
        for part in str(ing).split(" / "):
            for tok in re.findall(r"[A-Z]{4,}", part.upper()):
                if tok not in SALT_WORDS and tok not in FORM_BASES:
                    vocab[tok] += 1
    return set(vocab)


# --------------------------------------------------------------------------------------
# 6. Scope classifier
# --------------------------------------------------------------------------------------
def classify_scope(raw_name, parsed, vocab):
    n = clean_name(raw_name)
    U = n.upper()
    reasons = []
    ing_hit = [t for t in re.findall(r"[A-Z]{5,}", U) if t in vocab] if vocab else []

    def res(cat, conf, why):
        return cat, conf, "; ".join(reasons + [why])

    if RADIO_RE.search(U):
        return res("radiopharmaceutical", "high", "radiopharm keyword/unit")
    if DEVICE_FA_RE.search(n):
        return res("device", "medium", "persian device word")
    bio = BIOLOGIC_RE.search(U)
    cos = COSMETIC_RE.search(U)
    sup = SUPPLEMENT_RE.search(U)
    dev = DEVICE_RE.search(U)
    if bio and not (cos and not ing_hit):
        return res("vaccine_biologic", "high" if re.search("VACCINE|TOXOID|GLOBULIN|ALBUMIN", U) else "medium",
                   f"biologic keyword {bio.group(0)}")
    if cos:
        if ing_hit and parsed.get("strength_key"):
            return res("drug", "low", f"cosmetic keyword {cos.group(0)} but registry ingredient {ing_hit[0]} + strength -> medicated, review")
        return res("cosmetic_personal_care", "high" if not ing_hit else "medium", f"cosmetic keyword {cos.group(0)}")
    if sup:
        if ing_hit and parsed.get("strength_key") and parsed.get("route") in CLINICAL_FORM_ROUTE:
            return res("drug", "low", f"supplement keyword {sup.group(0)} but ingredient hit; review")
        return res("supplement_food", "medium", f"supplement keyword {sup.group(0)}")
    if dev:
        return res("device", "medium", f"device keyword {dev.group(0)}")
    if parsed.get("form_base") and parsed.get("route") in CLINICAL_FORM_ROUTE:
        return res("drug", "high" if (ing_hit or parsed.get("strength_key")) else "medium", "clinical form+route")
    if parsed.get("form_base") and (ing_hit or parsed.get("strength_key")):
        return res("drug", "medium", "form + ingredient/strength")
    return res("unknown", "low", "no decisive signal")


# --------------------------------------------------------------------------------------
# 7. Signatures & comparison guards
# --------------------------------------------------------------------------------------
def route_class(route):
    return "PARENTERAL*" if route in PARENTERAL_UMBRELLA else (route or "")


def conc_equal(a, b, tol=1e-6):
    if a is None or b is None or len(a) != len(b):
        return False
    return all(abs(x - y) <= tol * max(1.0, abs(x), abs(y)) for x, y in zip(a, b))


def strength_equal(p, q, mode="liquid"):
    """Equality of strength between two parsed rows with unit normalisation (% <-> mg/mL for liquids)."""
    if not p["strength_key"] or not q["strength_key"]:
        return None  # unknown
    if p["strength_key"] == q["strength_key"]:
        return True
    liquid = {"SOLUTION", "INJECTION", "SUSPENSION", "SYRUP", "EMULSION", "DROPS", "ELIXIR", "LIQUID", "POWDER"}
    if p["form_base"] in liquid and q["form_base"] in liquid and conc_equal(p["conc_mg_per_ml"], q["conc_mg_per_ml"]):
        return True
    return False


def ingredient_key(p):
    return p["ingredients"] if p["has_ingredient"] else None


def finalise_ingredients(p, vocab):
    """Decide whether the head text is an ingredient (canonical / tail ingredient-first) or a brand."""
    p = dict(p)
    txt = p["ingredient_text"]
    if p["pattern"] == "canonical":
        p["has_ingredient"] = bool(txt)
    elif p["pattern"] == "tail_strength":
        toks = re.findall(r"[A-Z]{4,}", txt)
        hit = [t for t in toks if t in vocab] if vocab else []
        # ingredient-first only if EVERY alphabetic token of the head is a known ingredient/salt/stopword
        stop = {"AND", "WITH", "PLUS"}
        non = [t for t in toks if t not in vocab and t not in SALT_WORDS and t not in stop]
        if toks and hit and not non:
            p["pattern"] = "tail_ingredient_first"
            p["has_ingredient"] = True
        else:
            p["pattern"] = "brand_first"
            p["has_ingredient"] = False
    elif p["pattern"] == "no_strength":
        toks = re.findall(r"[A-Z]{4,}", txt)
        non = [t for t in toks if t not in vocab and t not in SALT_WORDS]
        if toks and vocab and any(t in vocab for t in toks) and not non and p["form_base"]:
            p["pattern"] = "no_strength_ingredient_first"
            p["has_ingredient"] = True
        else:
            p["has_ingredient"] = False
    if p["has_ingredient"] and txt:
        b, f, s = split_ingredients(txt)
        p["ingredients"], p["ingredient_full"], p["salts"] = b, f, s
    p["antigens"] = tuple(sorted(antigen_keys(p["name_clean"])))
    return p


def sig_tuple(p, group_ingredients=None, include_pack=False):
    ing = p["ingredients"] if p["has_ingredient"] else (group_ingredients or ())
    key = (ing, p["strength_key"], p["form_key"], route_class(p["route"]))
    return key + ((p["pack_key"],) if include_pack else ())


def ingredients_match(ing_tuple, reg_ing_str, thr=0.88):
    """exact, or each ingredient fuzzy-matches (spelling variants like SAPROPTERIN/SAPROPTERINE)."""
    from difflib import SequenceMatcher
    if not reg_ing_str:
        return False, ""
    reg = sorted(x.strip() for x in str(reg_ing_str).split(" / "))
    mine = sorted(ing_tuple)
    if mine == reg:
        return True, "exact"
    if len(mine) != len(reg):
        return False, ""
    if all(SequenceMatcher(None, a, b).ratio() >= thr for a, b in zip(mine, reg)):
        return True, "fuzzy"
    return False, ""


# --------------------------------------------------------------------------------------
# 8. Group audit
# --------------------------------------------------------------------------------------
def compare_rows(a, b):
    """Return list of HARD conflicts and SOFT differences between two parsed rows (ingredients may be missing)."""
    hard, soft = [], []
    if a["has_ingredient"] and b["has_ingredient"] and a["ingredients"] != b["ingredients"]:
        hard.append("ingredient")
    se = strength_equal(a, b)
    if se is False:
        hard.append("strength")
    if a["form_base"] and b["form_base"]:
        if a["form_key"] != b["form_key"]:
            (hard if a["form_base"] != b["form_base"] or set(a["form_key"].split("|")[1:]) != set(b["form_key"].split("|")[1:]) else soft).append("form")
    if a["route"] and b["route"] and a["route"] != b["route"]:
        if a["route"] in PARENTERAL_UMBRELLA and b["route"] in PARENTERAL_UMBRELLA and "PARENTERAL" in (a["route"], b["route"]):
            soft.append("route_umbrella")
        else:
            hard.append("route")
    if a["pack_key"] and b["pack_key"] and a["pack_key"] != b["pack_key"]:
        soft.append("pack")
    if a["has_ingredient"] and b["has_ingredient"] and a["ingredients"] == b["ingredients"] and a["salts"] != b["salts"]:
        soft.append("salt")
    return hard, soft


def audit_groups(rows, reg_codes, vocab):
    """rows: DataFrame with parsed columns (list in 'P'). Returns (group_df, row_df_updates)."""
    group_records = []
    row_bucket, row_reason, row_cons = {}, {}, {}
    drug_like = {"drug", "vaccine_biologic", "radiopharmaceutical", "unknown"}
    reg_idx = reg_codes.set_index("generic_code") if reg_codes is not None and len(reg_codes) else None
    reg_found, reg_status_counter = 0, Counter()

    for g, grp in rows[rows.gSrvCode != ""].groupby("gSrvCode", sort=False):
        P = list(grp["P"])
        scopes = list(grp["scope"])
        rids = list(grp["row_id"])
        scope_set = set(scopes)
        in_scope = [i for i, s in enumerate(scopes) if s in drug_like]
        if not in_scope:
            for r in rids:
                row_bucket[r] = "OUT_OF_SCOPE"
                row_reason[r] = "scope=" + "/".join(sorted(scope_set))
            group_records.append({"gSrvCode": g, "rows": len(rids), "bucket": "OUT_OF_SCOPE", "scope": "/".join(sorted(scope_set)),
                                  "reasons": "non-drug scope", "anchor": "", "consensus_ingredients": "",
                                  "consensus_strength": "", "consensus_form": "", "consensus_route": "",
                                  "consensus_pack": "", "registry_status": ""})
            continue
        reasons = []
        hard_types = Counter()
        # scope: vote among drug-like rows; hard conflict only for radiopharm mix or non-drug mixed with drug-like
        votes = Counter(scopes[i] for i in in_scope if scopes[i] != "unknown")
        group_scope = votes.most_common(1)[0][0] if votes else "unknown"
        ds = {group_scope}
        if len(votes) > 1:
            if "radiopharmaceutical" in votes:
                hard_types["scope_mix"] += 1
                reasons.append("scope_mix:" + "/".join(sorted(votes)))
            else:
                reasons.append("soft:scope_vote_" + "/".join(f"{k}x{v}" for k, v in votes.most_common()))
        if (scope_set - drug_like) and in_scope:
            hard_types["scope_mix"] += 1
            reasons.append("scope_mix_with_nondrug:" + "/".join(sorted(scope_set)))
        anchors = [i for i in in_scope if P[i]["has_ingredient"]]
        # consensus from rows with ingredient: majority full signature (ingredients, strength, form, route class)
        cons_i = None
        if anchors:
            sigc = Counter(sig_tuple(P[i]) for i in anchors)
            top_sig = sigc.most_common(1)[0][0]
            cons_i = next(i for i in anchors if sig_tuple(P[i]) == top_sig)
        # pairwise vs consensus
        deviants = []
        soft_types = Counter()
        if cons_i is not None:
            for i in in_scope:
                if i == cons_i:
                    continue
                hard, soft = compare_rows(P[cons_i], P[i])
                for s in soft:
                    soft_types[s] += 1
                if hard:
                    deviants.append((rids[i], P[i]["name_clean"], hard))
                    for h in hard:
                        hard_types[h] += 1
        else:
            # no anchor: compare strength/form/route among all rows
            ref = in_scope[0]
            for i in in_scope[1:]:
                hard, soft = compare_rows(P[ref], P[i])
                for s in soft:
                    soft_types[s] += 1
                for h in hard:
                    hard_types[h] += 1
                if hard:
                    deviants.append((rids[i], P[i]["name_clean"], hard))
        # biologic antigen check
        if ds & {"vaccine_biologic"}:
            ant_sets = {P[i]["antigens"] for i in in_scope if P[i]["antigens"]}
            if len(ant_sets) > 1:
                hard_types["antigen_mix"] += 1
                reasons.append("antigen_sets:" + " vs ".join("+".join(a) for a in sorted(ant_sets)))
            cores = {P[i]["ingredient_text"] for i in anchors}
            if len(cores) > 1:
                hard_types["biologic_multi_core"] += 1
                reasons.append("biologic_cores=%d" % len(cores))
        # radiopharm: activity/calibration -> never auto-coherent when >1 distinct strengths
        # registry cross-check
        reg_status = ""
        if reg_idx is not None:
            key = g.lstrip("0") or "0"
            if key in reg_idx.index and reg_idx.loc[key, "generic_name"]:
                rr = reg_idx.loc[key]
                reg_found += 1
                if cons_i is not None:
                    c = P[cons_i]
                    r_ing = rr["ingredients"]
                    ing_ok, ing_how = ingredients_match(c["ingredients"], r_ing)
                    # compare with the registry strength/form/route
                    str_ok = (c["strength_key"] == rr["strength_key"]) or conc_equal(c["conc_mg_per_ml"],
                                                                                    rr["conc_mg_per_ml"] if isinstance(rr["conc_mg_per_ml"], tuple) else None)
                    form_ok = c["form_key"] == rr["form_key"]
                    route_ok = route_class(c["route"]) == route_class(rr["route"])
                    if ing_ok and str_ok and form_ok and route_ok:
                        reg_status = "confirmed" if ing_how == "exact" else "confirmed(fuzzy_ingredient)"
                    elif ing_ok and (str_ok or form_ok):
                        reg_status = "partial(" + ",".join(n for n, ok in (("strength", str_ok), ("form", form_ok), ("route", route_ok)) if not ok) + ")"
                    elif ing_ok:
                        reg_status = "ingredient_only"
                    else:
                        reg_status = "mismatch"
                else:
                    reg_status = "in_registry_no_anchor"
            else:
                reg_status = "not_in_registry"
            reg_status_counter[reg_status.split("(")[0]] += 1
        # bucket decision
        if hard_types:
            bucket = "B"
        elif cons_i is None and len(in_scope) >= 2:
            bucket = "A"  # internally consistent, but ingredient unverifiable
            reasons.append("no_ingredient_anchor(all brand-first)")
        else:
            bucket = "A"
        if reg_status.startswith("mismatch"):
            bucket = "B"
            hard_types["registry_mismatch"] += 1
            reasons.append("registry_mismatch")
        if bucket == "B" and hard_types:
            reasons.append("hard:" + ",".join(f"{k}x{v}" for k, v in hard_types.items()))
        for t, v in soft_types.items():
            reasons.append(f"soft:{t}x{v}")
        cons = P[cons_i] if cons_i is not None else (P[in_scope[0]] if in_scope else None)
        cons_ing = " / ".join(cons["ingredients"]) if cons and cons["has_ingredient"] else ""
        for i, r in enumerate(rids):
            if i not in in_scope:
                row_bucket[r] = "OUT_OF_SCOPE"
                row_reason[r] = "scope=" + scopes[i]
                continue
            row_bucket[r] = bucket
            row_reason[r] = ";".join(reasons)
            if bucket == "B" and any(x[0] == r for x in deviants):
                row_reason[r] += ";DEVIANT_ROW"
        group_records.append({
            "gSrvCode": g, "rows": len(rids), "bucket": bucket, "scope": "/".join(sorted(scope_set)),
            "reasons": ";".join(reasons), "anchor": "yes" if cons_i is not None else "no",
            "consensus_ingredients": cons_ing,
            "consensus_strength": cons["strength_key"] if cons else "", "consensus_form": cons["form_key"] if cons else "",
            "consensus_route": cons["route"] if cons else "", "consensus_pack": cons["pack_key"] if cons else "",
            "registry_status": reg_status,
            "n_distinct_signatures": len({sig_tuple(P[i], tuple(cons["ingredients"]) if cons and cons["has_ingredient"] else None) for i in in_scope}),
            "deviant_examples": " || ".join(f"{d[0]}:{'+'.join(d[2])}:{d[1][:70]}" for d in deviants[:4]),
        })
    return pd.DataFrame(group_records), row_bucket, row_reason, reg_status_counter


# --------------------------------------------------------------------------------------
# 9. Bucket C (null gSrvCode) link candidates
# --------------------------------------------------------------------------------------
def link_null_rows(rows, groups_df, vocab, topk=3):
    """Candidates for rows with gSrvCode == '' using (1) exact L2 signature vs group consensus,
    (2) brand+signature seen elsewhere, (3) char-ngram TF-IDF on the cleaned name."""
    nulls = rows[(rows.gSrvCode == "") & rows.scope.isin(["drug", "vaccine_biologic", "radiopharmaceutical", "unknown"])]
    if nulls.empty:
        return pd.DataFrame(columns=["row_id", "wsSrvCode", "name", "rank", "method", "candidate_gSrvCode", "score", "confidence"])
    gd = groups_df[groups_df.bucket.isin(["A", "B"])].copy()
    sig2codes = defaultdict(list)
    for r in gd.itertuples():
        if r.consensus_ingredients:
            key = (tuple(r.consensus_ingredients.split(" / ")), r.consensus_strength, r.consensus_form, route_class(r.consensus_route))
            sig2codes[key].append(r.gSrvCode)
    # brand signature map from rows that DO have a gSrvCode
    brand_map = defaultdict(set)
    for r in rows[(rows.gSrvCode != "")].itertuples():
        P = r.P
        if P["pattern"] == "brand_first" and P["head_text"]:
            brand_map[(P["head_text"], P["strength_key"], P["form_key"], route_class(P["route"]))].add(r.gSrvCode)
    out = []
    unresolved = []
    for r in nulls.itertuples():
        P = r.P
        found = False
        if P["has_ingredient"]:
            key = (P["ingredients"], P["strength_key"], P["form_key"], route_class(P["route"]))
            for k, c in enumerate(sig2codes.get(key, [])[:topk]):
                out.append((r.row_id, r.wsSrvCode, r.name, k + 1, "exact_L2_signature", c, 1.0,
                            "high" if len(sig2codes[key]) == 1 else "medium(multiple_codes_share_signature)"))
                found = True
        elif P["pattern"] == "brand_first" and P["head_text"]:
            key = (P["head_text"], P["strength_key"], P["form_key"], route_class(P["route"]))
            cs = sorted(brand_map.get(key, []))
            for k, c in enumerate(cs[:topk]):
                out.append((r.row_id, r.wsSrvCode, r.name, k + 1, "brand+signature_seen_elsewhere", c, 1.0,
                            "high" if len(cs) == 1 else "medium(multiple_codes)"))
                found = True
        if not found:
            unresolved.append(r)
    # TF-IDF fallback (optional)
    if unresolved:
        try:
            from sklearn.feature_extraction.text import TfidfVectorizer
            from sklearn.preprocessing import normalize as sk_norm
            # one display string per group (consensus-like) built from the group's first anchored row
            disp = {}
            for r in rows[(rows.gSrvCode != "") & rows.scope.isin(["drug", "vaccine_biologic", "radiopharmaceutical"])].itertuples():
                if r.P["has_ingredient"] and r.gSrvCode not in disp:
                    disp[r.gSrvCode] = r.P["name_clean"].upper()
            codes = list(disp)
            if codes:
                vec = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), min_df=1, sublinear_tf=True)
                M = vec.fit_transform([disp[c] for c in codes])
                Q = vec.transform([re.sub(BRACKET_RE, " ", r.P["name_clean"]).upper() for r in unresolved])
                for s in range(0, Q.shape[0], 500):
                    sim = (Q[s:s + 500] @ M.T).toarray()
                    for i in range(sim.shape[0]):
                        idx = np.argsort(-sim[i])[:topk]
                        r = unresolved[s + i]
                        for k, j in enumerate(idx):
                            out.append((r.row_id, r.wsSrvCode, r.name, k + 1, "tfidf_char_ngram", codes[j], float(round(sim[i, j], 4)),
                                        "low(review)" if sim[i, j] < 0.85 else "medium(review)"))
        except Exception as e:  # sklearn missing or failure -> report and continue
            for r in unresolved:
                out.append((r.row_id, r.wsSrvCode, r.name, 1, "none", "", 0.0, f"unresolved({type(e).__name__})"))
    return pd.DataFrame(out, columns=["row_id", "wsSrvCode", "name", "rank", "method", "candidate_gSrvCode", "score", "confidence"])


# --------------------------------------------------------------------------------------
# 10. Bucket D cross-code duplicates
# --------------------------------------------------------------------------------------
def _cap_codes(codes, n=40):
    codes = list(codes)
    return ",".join(codes[:n]) + (f",...(+{len(codes) - n} more)" if len(codes) > n else "")


def cross_code_duplicates(groups_df):
    gd = groups_df[(groups_df.bucket.isin(["A", "B"])) & (groups_df.consensus_ingredients != "")].copy()
    gd["sig_incl_pack"] = list(zip(gd.consensus_ingredients, gd.consensus_strength, gd.consensus_form,
                                   gd.consensus_route.map(route_class), gd.consensus_pack))
    gd["sig_core"] = list(zip(gd.consensus_ingredients, gd.consensus_strength, gd.consensus_form,
                              gd.consensus_route.map(route_class)))
    recs = []
    for key, g in gd.groupby("sig_incl_pack"):
        if len(g) > 1:
            recs.append({"type": "true_duplicate_codes(same L2 + same pack)", "ingredients": key[0], "strength": key[1],
                         "form": key[2], "route": key[3], "pack": key[4], "n_codes": len(g),
                         "codes": _cap_codes(g.gSrvCode), "total_rows": int(g.rows.sum()),
                         "bucket_mix": "".join(sorted(set(g.bucket)))})
    for key, g in gd.groupby("sig_core"):
        packs = set(g.consensus_pack)
        if len(g) > 1 and len(packs) > 1:
            recs.append({"type": "pack_level_split(same L2, different pack - may be IDL design)", "ingredients": key[0],
                         "strength": key[1], "form": key[2], "route": key[3], "pack": "|".join(sorted(packs)),
                         "n_codes": len(g), "codes": _cap_codes(g.gSrvCode), "total_rows": int(g.rows.sum()),
                         "bucket_mix": "".join(sorted(set(g.bucket)))})
    # soft: same ingredients+form+route, strengths equal in mg/mL (e.g. 20% vs 200 mg/mL) are caught by strength key equality only
    # when written the same way, so also compare by concentration where available (done at row level in audit).
    return pd.DataFrame(recs)


# --------------------------------------------------------------------------------------
# 11. Orchestration
# --------------------------------------------------------------------------------------
def _reg_agree(c):
    num = c.get("confirmed", 0)
    den = num + c.get("partial", 0) + c.get("mismatch", 0) + c.get("ingredient_only", 0)
    return f"{num}/{den} = {num / den:.1%}" if den else "n/a"


def md_table(d):
    return "\n".join(f"- **{k}**: {v}" for k, v in d.items())


def run(args):
    os.makedirs(args.out, exist_ok=True)
    df, colmap = load_tamin(args.tamin, args.sheet)
    print(f"[load] {len(df):,} rows; columns mapped: {colmap}")

    # (1) name length stats
    nl = name_length_stats(df)
    json.dump(nl, open(os.path.join(args.out, "name_length_stats.json"), "w", encoding="utf-8"), indent=2, ensure_ascii=False)
    print(f"[names] max={nl['max_len']} rows_at_max={nl['rows_at_max']} ({nl['share_at_max']:.4%}); {nl['interpretation']}")

    # (2) coverage inheritance test
    cov, cand = coverage_inheritance_test(df)
    json.dump(cov, open(os.path.join(args.out, "coverage_inheritance.json"), "w", encoding="utf-8"), indent=2, ensure_ascii=False)
    print(f"[coverage] decision={cov['decision']} - {cov['decision_reason']}")

    # registry
    reg_codes, vocab = None, set()
    if args.pdf or args.registry_csv:
        cache = args.registry_csv or os.path.join(args.out, "registry_rows.csv")
        reg = build_registry_from_pdf(args.pdf, cache_csv=cache) if args.pdf else pd.read_csv(cache, dtype=str, keep_default_na=False)
        reg_codes = registry_code_table(reg)
        reg_codes.to_csv(os.path.join(args.out, "registry_codes_parsed.csv"), index=False, encoding="utf-8-sig")
        vocab = build_ingredient_vocab(reg_codes)
        print(f"[registry] rows={len(reg):,} codes={len(reg_codes):,} codes_with_clean_generic={int((reg_codes.quality=='clean').sum()):,} vocab={len(vocab):,}")

    # (3,4) parse + scope
    parsed = [finalise_ingredients(parse_name(n), vocab) for n in df["name"]]
    df["P"] = parsed
    sc = [classify_scope(n, p, vocab) for n, p in zip(df["name"], parsed)]
    df["scope"], df["scope_conf"], df["scope_reason"] = zip(*sc)
    print("[scope]", dict(Counter(df.scope)))
    print("[pattern]", dict(Counter(p["pattern"] for p in parsed)))

    # (5) audit
    groups_df, row_bucket, row_reason, reg_status = audit_groups(df, reg_codes, vocab)
    df["bucket"] = df["row_id"].map(row_bucket).fillna("")
    df["bucket_reason"] = df["row_id"].map(row_reason).fillna("")
    df.loc[df.gSrvCode == "", "bucket"] = np.where(df.loc[df.gSrvCode == "", "scope"].isin(
        ["drug", "vaccine_biologic", "radiopharmaceutical", "unknown"]), "C", "OUT_OF_SCOPE")
    df.loc[df.gSrvCode == "", "bucket_reason"] = "null gSrvCode"
    links = link_null_rows(df, groups_df, vocab)
    dup = cross_code_duplicates(groups_df)

    # coverage candidates (never overwrite)
    df["srvBimSw_candidate"] = df["row_id"].map(lambda r: cand.get(r, ("", ""))[0])
    df["covStatus_candidate"] = df["row_id"].map(lambda r: cand.get(r, ("", ""))[1])
    if args.fill_coverage:
        if cov["decision"] == "supported":
            df["srvBimSw_filled"] = np.where(df.srvBimSw == "", df.srvBimSw_candidate, df.srvBimSw)
            df["covStatus_filled"] = np.where(df.srvBimSw == "", df.covStatus_candidate, df.covStatus)
            print("[coverage] --fill-coverage applied to *_filled columns (originals untouched).")
        else:
            print(f"[coverage] --fill-coverage REFUSED: test decision is '{cov['decision']}'.")

    # outputs
    def flat(p):
        return {"pattern": p["pattern"], "brand_tag": p["brand_tag"], "head_text": p["head_text"],
                "ingredients": " / ".join(p["ingredients"]) if p["has_ingredient"] else "",
                "salts": " / ".join(s for s in p["salts"] if s), "strength_key": p["strength_key"],
                "conc_mg_per_ml": p["conc_mg_per_ml"], "form_key": p["form_key"], "route": p["route"],
                "pack_key": p["pack_key"], "antigens": "+".join(p["antigens"]), "parse_flags": ",".join(p["flags"])}
    flat_df = pd.DataFrame([flat(p) for p in parsed], index=df.index)
    rows_out = pd.concat([df.drop(columns=["P"]), flat_df], axis=1)
    rows_out.to_csv(os.path.join(args.out, "rows_audited.csv"), index=False, encoding="utf-8-sig")
    groups_df.to_csv(os.path.join(args.out, "groups_audit.csv"), index=False, encoding="utf-8-sig")
    links.to_csv(os.path.join(args.out, "bucketC_link_candidates.csv"), index=False, encoding="utf-8-sig")
    dup.to_csv(os.path.join(args.out, "bucketD_cross_code_duplicates.csv"), index=False, encoding="utf-8-sig")
    groups_df[groups_df.bucket == "B"].to_csv(os.path.join(args.out, "bucketB_review_queue.csv"), index=False, encoding="utf-8-sig")

    # report
    rb = df.bucket.value_counts().to_dict()
    gb = groups_df.bucket.value_counts().to_dict()
    lines = [f"# Drug audit report", f"- input: `{args.tamin}`  rows: **{len(df):,}**",
             "", "## 1. Name length", md_table({k: v for k, v in nl.items() if k in (
                 "max_len", "rows_at_max", "share_at_max", "mean_len", "percentiles", "counts_at_or_above", "counts_near_max", "interpretation")}),
             "", "## 2. Coverage inheritance test", md_table({k: v for k, v in cov.items() if k not in ("by_role",)}),
             "", "### by role", md_table({k: v for k, v in cov["by_role"].items()}),
             "", "## 3. Scope", md_table(dict(Counter(df.scope))),
             "", "## 4. Parser patterns", md_table(dict(Counter(p["pattern"] for p in parsed))),
             "", "## 5. Buckets", f"- rows by bucket: {rb}", f"- groups by bucket: {gb}",
             f"- bucket C rows: {int((df.bucket=='C').sum())}; with >=1 high-confidence candidate: "
             f"{links[links.confidence.str.startswith('high')].row_id.nunique() if len(links) else 0}",
             f"- bucket D cross-code duplicate sets: {len(dup)} ({dict(Counter(dup['type'])) if len(dup) else {}})",
             (f"- registry status over groups: {dict(reg_status)}; agreement among groups found in registry (confirmed / (confirmed+partial+mismatch+ingredient_only)): "
              f"{_reg_agree(reg_status)}") if reg_codes is not None else "- registry: not provided"]
    open(os.path.join(args.out, "audit_report.md"), "w", encoding="utf-8").write("\n".join(lines))
    print(f"[done] outputs in {args.out}/  (rows_audited.csv, groups_audit.csv, bucketB_review_queue.csv, "
          f"bucketC_link_candidates.csv, bucketD_cross_code_duplicates.csv, audit_report.md, ...)")
    print("[buckets] rows:", rb, "| groups:", gb)
    return df, groups_df, links, dup, nl, cov


# --------------------------------------------------------------------------------------
# 12. Self-test
# --------------------------------------------------------------------------------------
SELFTESTS = [
    # (raw name, expected dict subset)
    ("ROSUVASTATIN (AS CALCIUM) 10 mg TABLET ORAL", dict(pattern="canonical", ingredients=("ROSUVASTATIN",), strength_key="10mg", form_key="TABLET", route="ORAL")),
    ("ROSUVASTATIN (AS CALCIUM) 10 mg TABLET ORAL [AMISTOR]", dict(brand_tag="AMISTOR", strength_key="10mg")),
    ("METFORMIN HYDROCHLORIDE 500 mg TABLET ORAL", dict(ingredients=("METFORMIN",), strength_key="500mg")),
    ("ACETAMINOPHEN / CAFFEINE / IBUPROFEN 325 mg/40 mg/200 mg CAPSULE ORAL", dict(ingredients=("ACETAMINOPHEN", "CAFFEINE", "IBUPROFEN"), strength_key="325mg/40mg/200mg")),
    ("SITAGLIPTIN (AS PHOSPHATE) / METFORMIN HYDROCHLORIDE 50 mg/1000 mg/1 TABLET ORAL", dict(strength_key="50mg/1000mg", form_key="TABLET")),
    ("IMMUNE GLOBULIN 50 mg/1mL 100 mL INJECTION INTRAVENOUS", dict(strength_key="50mg/1mL", pack_key="100mL", form_key="INJECTION", route="INTRAVENOUS")),
    ("ALBUMIN (HUMAN) 20% 50 mL INJECTION, SOLUTION PARENTERAL", dict(strength_key="20%", pack_key="50mL", form_key="INJECTION")),
    ("ALBUMIN (HUMAN) 0.2/1 50 mL INJECTION, SOLUTION PARENTERAL", dict(strength_key="20%")),
    ("ALBUMIN (HUMAN) 20%/1 50 mL INJECTION, SOLUTION PARENTERAL", dict(strength_key="20%")),
    ("DEXTROSE / ETHANOL 5 %/5 % 1000 mL INJECTION, SOLUTION INTRAVENOUS", dict(ingredients=("DEXTROSE", "ETHANOL"), strength_key="5%/5%", pack_key="1000mL")),
    ("WATER 2 mL INJECTION PARENTERAL", dict(strength_key="", pack_key="2mL", ingredients=("WATER",))),
    ("AMYL NITRITE INHALANT RESPIRATORY 0.3 mL 0.3 mL", dict(pack_key="0.3mL", form_key="INHALANT", route="RESPIRATORY")),
    ("PANTOPRAZOLE (AS SODIUM) 40 mg INJECTION, POWDER, LYOPHILIZED, FOR SOLUTION PARENTERAL [PANTOPRAZOLE NORMOGEN]", dict(ingredients=("PANTOPRAZOLE",), strength_key="40mg", form_key="INJECTION|LYO|POWDER|RECON_SOLN")),
    ("ARASIMET TABLET ORAL 50 mg/500 mg", dict(strength_key="50mg/500mg", form_key="TABLET", route="ORAL")),
    ("UMAN ALBUMIN INJECTION, SOLUTION PARENTERAL 20 % 50 mL", dict(strength_key="20%", pack_key="50mL")),
    ("ALUMINIUM/MAGNESIUM SUSPENSION ORAL 225 mg/200 mg/5 mL 240 mL", dict(strength_key="225mg/200mg/5mL", pack_key="240mL")),
    ("ACETAMINOPHEN SOLUTION/ DROPS ORAL 100 mg/1mL 15 mL", dict(strength_key="100mg/1mL", pack_key="15mL", form_key="SOLUTION|DROPS")),
    ("LIDOCAINE SPRAY TOPICAL 10 mg/1{dose} 20 mL", dict(strength_key="10mg/1dose", pack_key="20mL")),
    ("INFLUVAC TETRA VACCINE INJECTION PARENTERAL 1 {DOSE}", dict(strength_key="", form_key="INJECTION")),
    ("2004 VISIT CEDAR EXTRACT SHAMPOO SOLUTION TOPICAL 400 mL", dict(pack_key="400mL", form_key="SOLUTION")),
    ("TABLET ORAL 10 mg", dict(strength_key="10mg")),
    ("EMPAGLIFLOZIN 10 mg TABLET ORAL [EMABET]", dict(form_key="TABLET", ingredients=("EMPAGLIFLOZIN",))),
    ("CEFTRIAXONE (AS SODIUM) 500 mg INJECTION, POWDER, FOR SOLUTION PARENTERAL", dict(form_key="INJECTION|POWDER|RECON_SOLN")),
    ("OMEPRAZOLE 20 mg CAPSULE, DELAYED RELEASE PELLETS ORAL", dict(form_key="CAPSULE|DR")),
]
SCOPE_TESTS = [
    ("(18F) FLUDEOXYGLUCOSE 10 mCi INJECTION PARENTERAL", "radiopharmaceutical"),
    ("2004 VISIT CEDAR EXTRACT SHAMPOO SOLUTION TOPICAL 400 mL", "cosmetic_personal_care"),
    ("100% WHEY PROTEIN CONCENTRATE POWDER ORAL 2 kg", "supplement_food"),
    ("INFLUVAC TETRA VACCINE INJECTION PARENTERAL 1 {DOSE}", "vaccine_biologic"),
    ("METFORMIN HYDROCHLORIDE 500 mg TABLET ORAL", "drug"),
    ("ALBUMIN (HUMAN) 20% 50 mL INJECTION, SOLUTION PARENTERAL", "vaccine_biologic"),
]


def selftest():
    bad = 0
    for raw, exp in SELFTESTS:
        p = finalise_ingredients(parse_name(raw), {"ROSUVASTATIN", "METFORMIN", "ACETAMINOPHEN", "CAFFEINE", "IBUPROFEN", "WATER"})
        for k, v in exp.items():
            got = p[k] if k not in ("ingredients",) else p["ingredients"]
            if got != v:
                bad += 1
                print(f"FAIL  {raw}\n      {k}: expected {v!r} got {got!r}")
    for raw, exp in SCOPE_TESTS:
        p = finalise_ingredients(parse_name(raw), {"METFORMIN"})
        cat, conf, why = classify_scope(raw, p, {"METFORMIN"})
        if cat != exp:
            bad += 1
            print(f"FAIL scope {raw}: expected {exp} got {cat} ({why})")
    # coverage-test branch checks
    def mk(n, agree):
        rows = []
        for i in range(n):
            g = f"{i:05d}"
            rows.append((g, g, "X", "2", "ok"))                       # parent
            rows.append((f"c{i}", g, "Y", "2" if agree else "1", "ok"))  # informative child
            rows.append((f"e{i}", g, "Z", "", "ok"))                  # empty child
        return pd.DataFrame(rows, columns=["wsSrvCode", "gSrvCode", "name", "srvBimSw", "covStatus"]).assign(row_id=lambda d: range(len(d)))
    for n, agree, exp in ((300, True, "supported"), (300, False, "not_supported"), (20, True, "insufficient_evidence")):
        r, cand = coverage_inheritance_test(mk(n, agree))
        if r["decision"] != exp or (exp == "supported" and len(cand) != n):
            bad += 1
            print(f"FAIL coverage test n={n} agree={agree}: got {r['decision']} (candidates={len(cand)})")
    print(f"selftest: {len(SELFTESTS) + len(SCOPE_TESTS) - bad}/{len(SELFTESTS) + len(SCOPE_TESTS) + 3} passed" if bad else
          f"selftest: all {len(SELFTESTS) + len(SCOPE_TESTS) + 3} checks passed")
    return bad


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--tamin", help="Tamin drug list (.xlsx/.csv). Columns auto-mapped (Persian or English headers).")
    ap.add_argument("--sheet", default=None, help="Excel sheet name (default: first sheet).")
    ap.add_argument("--pdf", help="IRC registry PDF (26.pdf). Parsed once and cached as registry_rows.csv in --out.")
    ap.add_argument("--registry-csv", help="Previously parsed registry rows CSV (skips PDF parsing).")
    ap.add_argument("--out", default="audit_out")
    ap.add_argument("--fill-coverage", action="store_true", help="Create *_filled coverage columns ONLY if the inheritance test supports it.")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()
    if args.selftest:
        sys.exit(1 if selftest() else 0)
    if not args.tamin:
        ap.error("--tamin is required (or use --selftest)")
    run(args)


if __name__ == "__main__":
    main()
