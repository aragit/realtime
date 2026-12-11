#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
drug_audit.py (v2) - L2 unification audit for an insurer drug list (Tamin).

Design target: the doctor-facing app searches at the L2 clinical-concept level
(ingredient + strength + dose form + route). Pack/presentation are child *variants*;
coverage/tariff stay on the specific code (wsSrvCode). Nothing is deleted or overwritten.

Pipeline
  0  strict-string load (zero-padded codes preserved)
  1  name-length stats            2  coverage-inheritance test        3  code-series check (7xxxx etc.)
  4  parser (canonical / tail-strength / brand-first / class placeholder; [BRAND]; conc vs pack; units)
  5  scope classifier (evidence-based; clinical injections override supplement words; Persian-only devices)
  6  registry (IRC PDF) -> generic code table with brand-prefix stripping + alias normalisation
  7  group audit  -> buckets  A coherent | B internal conflict | C null gSrvCode | U unverifiable | OUT_OF_SCOPE
     + verification level per group (V3..V1) + graded registry check (never creates B by itself)
  8  L2 concepts + pack variants + true-duplicate / pack-variant sets (bucket D)
  9  bucket C link proposals (resolved against L2 concepts, pack as tie-breaker, constrained TF-IDF)

Examples
  python drug_audit.py --tamin Tamin-drugs.xlsx --sheet "داروهای تأمین" --pdf 26.pdf --out out_full
  python drug_audit.py --tamin sample.csv --registry-csv registry_rows.csv --out out_sample
  python drug_audit.py --regrade out_full/groups_audit.csv --registry-csv out_full/registry_rows.csv --out regrade
  python drug_audit.py --selftest
"""
import argparse
import hashlib
import json
import math
import os
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from difflib import SequenceMatcher

import numpy as np
import pandas as pd

from src.drug_norm.inheritance import METHOD_AMBIGUOUS, METHOD_INHERITED, resolve_self_referential
from src.drug_norm.scope import (
    apply_scope_disposition,
    build_out_of_scope_register,
    classify_scope_rows,
    scope_summary,
)

# ======================================================================================
# 0. Constants / vocabularies
# ======================================================================================
PLACEHOLDERS = {"", "null", "none", "nan", "n/a", "na", "-", "--", "#n/a", "#value!", "#ref!", "<empty>"}

ROUTES = [
    "INTRA-ARTICULAR", "INTRAVENOUS", "INTRAMUSCULAR", "SUBCUTANEOUS", "INTRADERMAL", "INTRATHECAL",
    "INTRAVITREAL", "INTRAVESICAL", "INTRASPINAL", "INTRAOCULAR", "INTRALESIONAL", "ENDOTRACHEAL",
    "HEMODIALYSIS", "IRRIGATION", "TRANSDERMAL", "PERIODONTAL", "PARENTERAL", "OPHTHALMIC",
    "RESPIRATORY", "SUBLINGUAL", "CUTANEOUS", "EPIDURAL", "URETHRAL", "VAGINAL", "TOPICAL",
    "RECTAL", "BUCCAL", "DENTAL", "NASAL", "OTIC", "ORAL",
]
ROUTE_RE = r"(?P<route>" + "|".join(ROUTES) + r")(?:\s*\((?:INHALATION|[A-Z ]+)\))?"
PARENTERAL_UMBRELLA = {"PARENTERAL", "INTRAVENOUS", "INTRAMUSCULAR", "SUBCUTANEOUS", "INTRADERMAL"}
INJECTION_ROUTES = PARENTERAL_UMBRELLA | {"INTRATHECAL", "INTRAVITREAL", "INTRASPINAL", "INTRAOCULAR", "INTRALESIONAL",
                                          "INTRA-ARTICULAR", "EPIDURAL", "INTRAVESICAL", "ENDOTRACHEAL", "HEMODIALYSIS", "IRRIGATION"}

FORM_BASES = [
    "TABLET", "CAPSULE", "INJECTABLE", "INJECTION", "SOLUTION", "SUSPENSION", "CREAM", "OINTMENT", "GEL", "SYRUP",
    "POWDER", "SPRAY", "SUPPOSITORY", "EMULSION", "PATCH", "LOTION", "DROPS", "DROP", "AEROSOL", "FILM",
    "GRANULES", "GRANULE", "PASTE", "LIQUID", "KIT", "IMPLANT", "INHALANT", "LOZENGE", "PELLET", "SHAMPOO",
    "ELIXIR", "FOAM", "INSERT", "TROCHE", "GUM", "WAFER", "CONCENTRATE", "DISC", "RING", "JELLY",
    "TINCTURE", "SPONGE", "DRESSING", "SWAB", "ENEMA", "IRRIGANT", "CLEANSER", "SOAP", "STICK", "MOUTHWASH",
    "FIBER", "DOUCHE", "OIL", "MASK", "GAS",
]
FORM_ABBREV = {"TAB": "TABLET", "TABS": "TABLET", "CAP": "CAPSULE", "CAPS": "CAPSULE", "INJ": "INJECTION",
               "INJECTABLE": "INJECTION", "SYR": "SYRUP", "SUPP": "SUPPOSITORY", "SUSP": "SUSPENSION",
               "SOL": "SOLUTION", "OINT": "OINTMENT", "AMP": "INJECTION", "AMPOULE": "INJECTION"}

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
IGNORED_QUALIFIERS = r"FILM[- ]COATED|SUGAR[- ]COATED|GELATIN[- ]COATED|COATED|LIQUID FILLED|PELLETS|SOLUBLE|PRE-DISPENSED"
SOFT_FORM_FLAGS = {"SOLN", "DROPS", "CONC", "LYO"}
LIQUID_SEMI = {"SOLUTION", "INJECTION", "SUSPENSION", "SYRUP", "EMULSION", "DROPS", "ELIXIR", "LIQUID", "POWDER",
               "CREAM", "OINTMENT", "GEL", "LOTION", "PASTE", "SPRAY", "FOAM", "SHAMPOO", "TINCTURE"}

SALT_WORDS = {
    "HYDROCHLORIDE", "HCL", "SODIUM", "POTASSIUM", "CALCIUM", "SULFATE", "SULPHATE", "MALEATE", "FUMARATE",
    "TARTRATE", "MESYLATE", "BESYLATE", "ACETATE", "PHOSPHATE", "CITRATE", "SUCCINATE", "BROMIDE",
    "CHLORIDE", "HYDROCHIORIDE", "NITRATE", "HYDROBROMIDE", "DIHYDRATE", "MONOHYDRATE", "TRIHYDRATE", "ANHYDROUS",
    "HEMIHYDRATE", "TROMETHAMINE", "MAGNESIUM", "DISODIUM", "LACTATE", "GLUCONATE", "OXALATE", "PAMOATE",
    "DIPROPIONATE", "VALERATE", "PROPIONATE", "BITARTRATE", "BESILATE", "MESILATE", "DIHYDROCHLORIDE",
}
CONTAIN_EXTRA_OK = SALT_WORDS | {"HYDROXIDE", "OXIDE", "CARBONATE", "HYDRATE", "TRISILICATE"}
ELEMENT_ONLY = {"SODIUM", "POTASSIUM", "CALCIUM", "MAGNESIUM", "ZINC", "IRON", "LITHIUM", "AMMONIUM",
                "SILVER", "COPPER", "SELENIUM", "WATER"}
VOCAB_STOP = {"COLD", "PREPARATION", "PREPARATIONS", "ADULT", "CHILD", "CHILDREN", "COMPOUND", "COMBINATION",
              "ELECTROLYTE", "ANTIHISTAMINE", "DECONGESTANT", "EXTRACT", "HERBAL", "PRODUCT", "MIXTURE", "SOFT",
              "FORTE", "PLUS", "SOLUTION", "TABLET", "CAPSULE", "INJECTION", "FORMULA", "COMPLEX", "ACTIVE"}
SMALL_STOP = {"AND", "WITH", "PLUS", "FOR", "OF", "IN", "THE"}

# default alias map (editable via --aliases CSV with columns alias,canonical)
ALIASES = {
    "PARACETAMOL": "ACETAMINOPHEN", "ADRENALINE": "EPINEPHRINE", "NORADRENALINE": "NOREPINEPHRINE",
    "FRUSEMIDE": "FUROSEMIDE", "SALBUTAMOL": "ALBUTEROL", "LIGNOCAINE": "LIDOCAINE", "ASA": "ASPIRIN",
    "ACETYLSALICYLIC ACID": "ASPIRIN", "GLYCERYL TRINITRATE": "NITROGLYCERIN", "ALUMINUM": "ALUMINIUM",
    "PROSTAGLANDIN E1": "ALPROSTADIL", "PROSTAGLANDIN E1 (ALPROSTADIL)": "ALPROSTADIL",
    "ALPROSTADIL (PROSTAGLANDIN E1)": "ALPROSTADIL", "AMINOACID": "AMINO ACID", "AMINO ACIDS": "AMINO ACID",
    "SULPHATE": "SULFATE", "PHENOBARBITONE": "PHENOBARBITAL", "CICLOSPORIN": "CYCLOSPORINE",
    "RIFAMPICIN": "RIFAMPIN", "THYROXINE": "LEVOTHYROXINE", "VITAMIN C": "ASCORBIC ACID",
    "SAPROPTERINE": "SAPROPTERIN",
}

# ---- scope keyword sets --------------------------------------------------------------------------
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
                       r"BANDAGE|GAUZE|DRESSING|MASKS?|GLOVES?|THERMOMETER|SPACER|NEBULI[ZS]ER|OSTOMY|STOMA)\b", re.I)
DEVICE_FA_RE = re.compile(r"(قلم|سرنگ|سوزن|نوار|دستگاه|گلوکومتر|کیسه|استومی|کلستومی|ایلئوستومی|یورستومی|پانسمان|"
                          r"باند|سوند|ماسک|دستکش|چسب|کاتتر|ترمومتر|فشارسنج|کمربند|بریس|عصا|ویلچر|اسپیسر|نبولایزر|"
                          r"لنز|محلول لنز|پد|گاز استریل|لوله)")
INJECTION_CUE_RE = re.compile(r"\b(PREFILLED|PRE-FILLED|SYRINGE|CARTRIDGE|VIAL|AMPOULE|AMPULE|AUTOINJECTOR|INJECTOR)\b", re.I)
CLINICAL_WHITELIST_RE = re.compile(r"\b(ANTICOAGULANT|PHOXILIUM|HEMOFILTRATION|HEMODIAFILTRATION|POTABA|METHENAMINE|NITROUS OXIDE)\b")
CLINICAL_FORM_ROUTE = {"INTRAVENOUS", "INTRAMUSCULAR", "SUBCUTANEOUS", "PARENTERAL", "OPHTHALMIC", "NASAL",
                       "VAGINAL", "RECTAL", "SUBLINGUAL", "ORAL", "RESPIRATORY", "OTIC", "TRANSDERMAL"} | INJECTION_ROUTES
PLACEHOLDER_ING_RE = re.compile(r"\(\s*\d+(?:\s*-\s*\d+)?\s*\)\s*$|\bPREPARATIONS?\b|^ANTIHISTAMINE DECONGESTANT", re.I)

DRUG_LIKE = {"drug", "vaccine_biologic", "radiopharmaceutical"}
UNVERIFIED = {"unknown", "unverified_product"}
OUT_SCOPES = {"cosmetic_personal_care", "supplement_food", "device", "non_latin_unclassified"}

# ---- numbers / units ----------------------------------------------------------------------------
UNIT_MAP = {
    "MG": ("mg", "mass", 1.0), "MCG": ("mcg", "mass", 0.001), "UG": ("mcg", "mass", 0.001), "G": ("g", "mass", 1000.0),
    "GM": ("g", "mass", 1000.0), "KG": ("kg", "mass", 1e6), "NG": ("ng", "mass", 1e-6),
    "ML": ("mL", "vol", 1.0), "L": ("L", "vol", 1000.0), "DL": ("dL", "vol", 100.0),
    "IU": ("IU", "iu", 1.0), "[IU]": ("IU", "iu", 1.0), "U": ("unit", "iu", 1.0), "UNIT": ("unit", "iu", 1.0),
    "UNITS": ("unit", "iu", 1.0), "[USP'U]": ("unit", "iu", 1.0), "MEQ": ("mEq", "meq", 1.0),
    "MMOL": ("mmol", "meq", 1.0), "MOL": ("mol", "meq", 1000.0), "%": ("%", "pct", 1.0),
    "MCI": ("mCi", "act", 1.0), "UCI": ("uCi", "act", 0.001), "CI": ("Ci", "act", 1000.0),
    "MBQ": ("MBq", "act", 1 / 37.0), "GBQ": ("GBq", "act", 1000 / 37.0),
    "{DOSE}": ("dose", "dose", 1.0), "DOSE": ("dose", "dose", 1.0), "DOSES": ("dose", "dose", 1.0),
}
UNIT_RE = (r"(?:\{[A-Za-z]+\}|\[IU\]|\[USP'U\]|MG|MCG|UG|NG|KG|GM|G|ML|DL|L|IU|UNITS?|U|MEQ|MMOL|MOL|MCI|UCI|CI|"
           r"MBQ|GBQ|DOSES?|%)")
NUM_RE = r"(?:\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?(?:[eE][+-]?\d+)?|\.\d+)"
QTY_RE = rf"(?:{NUM_RE})\s*(?:{UNIT_RE})?(?![A-Za-z])"
CHAIN_RE = re.compile(rf"(?<![\w.])(?P<chain>{NUM_RE}\s*(?:{UNIT_RE})(?![A-Za-z])(?:\s*/\s*{QTY_RE})*)", re.I)
UNITLESS_RATIO_RE = re.compile(rf"(?<![\w.])(?P<chain>{NUM_RE}\s*/\s*{NUM_RE})(?![\w%])")
COMP_RE = re.compile(rf"(?P<num>{NUM_RE})\s*(?P<unit>{UNIT_RE})?(?![A-Za-z])", re.I)

BRACKET_RE = re.compile(r"\[([^\]]*)\]")
BRACKET_UNIT_CONTENTS = {k.strip("[]").upper() for k in UNIT_MAP if k.startswith("[")}
PERSIAN_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


# ======================================================================================
# Generic helpers
# ======================================================================================
def is_placeholder(x):
    return x is None or (isinstance(x, float) and math.isnan(x)) or str(x).strip().lower() in PLACEHOLDERS


def norm_fa(s):
    if s is None:
        return ""
    s = str(s).translate(PERSIAN_DIGITS)
    s = s.replace("ي", "ی").replace("ك", "ک").replace("\u200c", " ").replace("\u200f", "").replace("\u200e", "")
    return unicodedata.normalize("NFKC", s)


def clean_name(raw):
    s = norm_fa(raw)
    s = s.replace('"', " ").replace("\u201c", " ").replace("\u201d", " ")
    s = re.sub(r"[®™©]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def fnum(x):
    v = float(str(x).replace(",", ""))
    return int(v) if v == int(v) else round(v, 6)


def load_aliases(path):
    if not path:
        return
    a = pd.read_csv(path, dtype=str, keep_default_na=False)
    for _, r in a.iterrows():
        ALIASES[str(r.iloc[0]).strip().upper()] = str(r.iloc[1]).strip().upper()


def series_of(code):
    if not code:
        return "none"
    if not str(code).isdigit():
        return "alpha"
    n = int(code)
    return "<50000" if n < 50000 else ("50000-69999" if n < 70000 else ("70000-79999" if n < 80000 else ">=80000"))


# ======================================================================================
# 1. Loader (strict strings)
# ======================================================================================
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
        out[c] = out[c].str.replace(r"\.0$", "", regex=True)
    out["row_id"] = np.arange(len(out))
    return out, mapping


# ======================================================================================
# 2. Name-length statistics
# ======================================================================================
def name_length_stats(df):
    raw_len = df["name"].str.len()
    mx = int(raw_len.max())
    vc = raw_len.value_counts().sort_index()
    at_max = int((raw_len == mx).sum())
    near = {int(k): int(vc.get(k, 0)) for k in range(max(mx - 5, 0), mx + 1)}
    pct = {f"p{p}": float(np.percentile(raw_len, p)) for p in (50, 90, 95, 99, 99.9)}
    thr = {f">={t}": int((raw_len >= t).sum()) for t in (60, 80, 100, 120, 150, 200, 255)}
    hist = raw_len.groupby((raw_len // 10) * 10).size()
    prev = near.get(mx - 1, 0)
    pileup = at_max >= 20 and (at_max / len(df) >= 0.002 or at_max >= 5 * max(prev, 1))
    return {"rows": int(len(df)), "max_len": mx, "rows_at_max": at_max, "share_at_max": at_max / len(df),
            "mean_len": float(raw_len.mean()), "percentiles": pct, "counts_at_or_above": thr, "counts_near_max": near,
            "histogram_bin10": {f"{int(k)}-{int(k) + 9}": int(v) for k, v in hist.items()},
            "suspected_source_cap": bool(pileup),
            "interpretation": ("PILE-UP at the max length -> the source column may be capped." if pileup else
                               "No pile-up at the maximum -> no evidence of a hard cap in the source column.")}


# ======================================================================================
# 3. Coverage-inheritance test
# ======================================================================================
def coverage_inheritance_test(df, min_pairs=200, agree_threshold=0.98):
    d = df.copy()
    d["has_g"] = d["gSrvCode"] != ""
    d["is_self"] = d["has_g"] & (d["wsSrvCode"] == d["gSrvCode"])
    d["inf"] = d["srvBimSw"].isin(["1", "2"])
    parents = d[d.is_self].drop_duplicates("gSrvCode").set_index("gSrvCode")
    d["group_has_parent"] = d["gSrvCode"].isin(parents.index)

    def role(r):
        if not r.has_g:
            return "null_gSrvCode"
        if r.is_self:
            return "parent_row(ws==g)"
        return "child_in_group_with_parent" if r.group_has_parent else "child_in_group_without_parent"

    d["role"] = d.apply(role, axis=1)
    by_role = {rl: {"rows": int(len(x)), "informative_share": float(x.inf.mean()),
                    "srvBimSw_counts": {k or "<EMPTY>": int(v) for k, v in x.srvBimSw.value_counts().items()}}
               for rl, x in d.groupby("role")}
    ch = d[d.role == "child_in_group_with_parent"].copy()
    ch["parent_sw"] = ch["gSrvCode"].map(parents["srvBimSw"])
    ch["parent_inf"] = ch["parent_sw"].isin(["1", "2"])
    both = ch[ch.inf & ch.parent_inf]
    agree = float((both.srvBimSw == both.parent_sw).mean()) if len(both) else float("nan")
    confusion = {f"child={a}|parent={b}": int(v) for (a, b), v in both.groupby(["srvBimSw", "parent_sw"]).size().items()}
    fillable = ch[(~ch.inf) & ch.parent_inf]
    infc = ch[ch.inf]
    sib = infc.groupby("gSrvCode").srvBimSw.nunique()
    multi = sib[infc.groupby("gSrvCode").size() >= 2]
    sib_un = float((multi == 1).mean()) if len(multi) else float("nan")
    if len(both) < min_pairs:
        decision, why = "insufficient_evidence", f"only {len(both)} informative child/parent pairs (need >= {min_pairs})"
    elif agree >= agree_threshold:
        decision, why = "supported", f"agreement {agree:.3f} >= {agree_threshold} over {len(both)} pairs"
    else:
        decision, why = "not_supported", f"agreement {agree:.3f} < {agree_threshold} over {len(both)} pairs"
    cand = {int(rid): (sw, st) for rid, sw, st in zip(fillable.row_id, fillable.parent_sw,
                                                      fillable.gSrvCode.map(parents["covStatus"]))}
    return {"by_role": by_role, "children_in_parented_groups": int(len(ch)), "pairs_both_informative": int(len(both)),
            "agreement_rate": None if math.isnan(agree) else agree, "confusion": confusion,
            "children_empty_with_informative_parent_(fillable)": int(len(fillable)),
            "fill_value_distribution": {k: int(v) for k, v in fillable.parent_sw.value_counts().items()},
            "sibling_unanimity_rate_(groups>=2_informative_children)": None if math.isnan(sib_un) else sib_un,
            "groups_total": int(d[d.has_g].gSrvCode.nunique()), "groups_with_parent_row": int(d[d.is_self].gSrvCode.nunique()),
            "decision": decision, "decision_reason": why,
            "semantic_warning": "Empty srvBimSw/covStatus = 'not declared', NOT 'covered'. Treat inherited values as inferred."}, cand


# ======================================================================================
# 4. Parser
# ======================================================================================
FORM_PHRASE = (r"(?P<form>(?:" + "|".join(FORM_BASES) + r")(?:\s*/\s*[A-Z]+)?"
               r"(?:\s*,\s*[A-Z][A-Z\- ]*?)*)")
FORM_ROUTE_RE = re.compile(rf"(?<![A-Z0-9\-]){FORM_PHRASE}\s+{ROUTE_RE}(?![A-Z])")
ROUTE_FORM_RE = re.compile(rf"(?<![A-Z0-9\-]){ROUTE_RE}\s+{FORM_PHRASE}(?![A-Z])")
FORM_ONLY_RE = re.compile(r"(?<![A-Z0-9\-])(?P<form>" + "|".join(sorted(set(FORM_BASES) | set(FORM_ABBREV), key=len, reverse=True))
                          + r")(?![A-Z])")


def normalise_form(form_raw):
    f = form_raw.upper()
    f = re.sub(IGNORED_QUALIFIERS, " ", f)
    flags = [tag for pat, tag in FORM_QUALIFIER_MAP if re.search(pat, f)]
    base = re.match(r"[A-Z]+", f.strip())
    base = base.group(0) if base else ""
    base = FORM_ABBREV.get(base, base)
    if base == "DROP":
        base = "DROPS"
    if "/" in f:
        parts = [p.strip() for p in f.split(",")[0].split("/")]
        base = FORM_ABBREV.get(parts[0], parts[0])
        if len(parts) > 1 and parts[1].startswith("DROP"):
            flags.append("DROPS")
    if base == "INJECTION":
        if "SUSPENSION" in f:
            flags.append("SUSP")
        if re.search(r"\bPOWDER\b", f):
            flags.append("POWDER")
        if re.search(r"\bSOLUTION\b", f) and "POWDER" not in flags:
            flags.append("SOLN")
    if base == "POWDER" and "RECON_SUSP" not in flags and "SUSPENSION" in f:
        flags.append("RECON_SUSP")
    flags = sorted(set(flags))
    if base == "INJECTION" and flags == ["SOLN"]:
        flags = []
    return "|".join([base] + flags), base, flags


def _unit_info(u):
    if not u:
        return None
    k = u.upper()
    if k.startswith("{") and k not in UNIT_MAP:
        return ("dose", "dose", 1.0)           # {Puff}, {actuat}, {spray} ... all behave like a dose
    return UNIT_MAP.get(k)


def parse_chain(chain):
    comps = []
    for part in chain.split("/"):
        m = COMP_RE.fullmatch(part.strip())
        if not m:
            return None
        comps.append((fnum(m.group("num")), (m.group("unit") or "").upper()))
    return comps


def make_strength_key(strengths, per):
    return "/".join(f"{v}{u}" for v, u in strengths) + (f"/{per[0]}{per[1]}" if per else "")


def classify_chain(comps):
    flags = []
    fam = [(_unit_info(u)[1] if _unit_info(u) else ("none" if u == "" else "unk")) for _, u in comps]
    per, strengths = None, list(comps)
    last_v, last_u = comps[-1]
    if len(comps) >= 2:
        last_fam, prev_fam = fam[-1], fam[-2]
        is_den = ((last_fam in ("vol", "dose")) or (last_fam == "none" and last_v == 1) or
                  (last_fam == "mass" and last_v == 1 and prev_fam == "mass" and comps[-2][1] in ("MG", "MCG", "UG")
                   and last_u in ("G", "GM")))
        if is_den and prev_fam not in ("vol", "dose"):
            per, strengths = (last_v, last_u), comps[:-1]
        elif last_fam == "none" and last_v != 1:
            flags.append("unitless_component")
    canon = [(v, (_unit_info(u)[0] if _unit_info(u) else (u.lower() if u else ""))) for v, u in strengths]
    per_c = None
    if per:
        info = _unit_info(per[1])
        per_c = (per[0], info[0] if info else (per[1].lower() if per[1] else ""))
        if per_c[1] == "" and per_c[0] == 1:
            per_c = None
            flags.append("unitless_denominator_1")
    conc, basis, ok, vals = None, None, True, []
    for (v, _), (_, u_raw) in zip(canon, strengths):
        info = _unit_info(u_raw)
        if not info:
            ok = False
            break
        if info[1] == "pct":
            vals.append(v * 10.0)                                  # 1 % == 10 mg/mL (w/v) or 10 mg/g (w/w)
        elif info[1] == "mass" and per_c and per_c[1] in ("mL", "L"):
            vals.append(v * info[2] / (per_c[0] * (1000.0 if per_c[1] == "L" else 1.0)))
            basis = "vol"
        elif info[1] == "mass" and per_c and per_c[1] in ("g", "kg"):
            vals.append(v * info[2] / (per_c[0] * (1000.0 if per_c[1] == "kg" else 1.0)))
            basis = "mass"
        else:
            ok = False
            break
    if ok and vals:
        conc = tuple(round(x, 6) for x in vals)
    kind = "ratio" if per_c else ("single" if len(canon) == 1 else "combo")
    return {"strengths": canon, "per": per_c, "conc": conc, "conc_basis": basis, "kind": kind, "flags": flags}


def split_strength_and_pack(text):
    chains = []
    for m in CHAIN_RE.finditer(text):
        comps = parse_chain(m.group("chain"))
        if comps:
            chains.append((m.start(), m.end(), m.group("chain"), comps))
    res = {"strength": None, "pack": None, "first_qty_pos": None, "flags": [], "strength_raw": None, "pack_raw": None}

    def only_product_size(comps):
        f = [(_unit_info(u)[1] if _unit_info(u) else "unk") for _, u in comps]
        return all(x in ("vol", "dose") for x in f) or (len(comps) == 1 and f[0] == "mass" and comps[0][1] in ("G", "KG", "GM"))

    has_active = any(not only_product_size(c[3]) for c in chains)
    if not has_active:
        m = UNITLESS_RATIO_RE.search(text)
        if m:
            a, b = [fnum(x) for x in m.group("chain").split("/")]
            if b == 1 and 0 < a < 1:
                res["strength"] = {"strengths": [(fnum(str(round(a * 100, 6))), "%")], "per": None, "kind": "single",
                                   "conc": (round(a * 1000, 6),), "conc_basis": None, "flags": ["unitless_ratio_assumed_w_v"]}
                res["strength_raw"] = m.group("chain")
                res["flags"].append("unitless_ratio_assumed_w_v")
                res["first_qty_pos"] = min([m.start()] + [c[0] for c in chains])
    if not chains:
        return res
    if res["first_qty_pos"] is None:
        res["first_qty_pos"] = chains[0][0]
    pack_c = []
    for s, e, raw, comps in chains:
        if res["strength"] is None and not only_product_size(comps):
            res["strength"], res["strength_raw"] = classify_chain(comps), raw
        else:
            pack_c.append((s, raw, comps))
    if pack_c:
        s, raw, comps = pack_c[-1]
        if len(comps) == 1:
            info = _unit_info(comps[0][1])
            res["pack"] = (comps[0][0], info[0] if info else comps[0][1].lower())
            res["pack_raw"] = raw
    return res


def strip_salt(ingr):
    s = ingr.strip()
    salt = [x.strip().upper() for x in re.findall(r"\(\s*AS\s+([^)]+)\)", s, flags=re.I)]
    s = re.sub(r"\(\s*AS\s+[^)]+\)", " ", s, flags=re.I)
    toks = s.upper().split()
    removed = 0
    while len(toks) > 1 and toks[-1] in SALT_WORDS and removed < 2:
        if len(toks) == 2 and toks[0] in ELEMENT_ONLY:
            break
        salt.append(toks[-1])
        toks = toks[:-1]
        removed += 1
    return " ".join(toks).strip(" -,"), "+".join(salt)


def canon_ing(b):
    b = re.sub(r"\s+", " ", b.upper()).strip()
    return ALIASES.get(b, b)


def split_ingredients(ing_txt):
    parts = [p.strip() for p in re.split(r"\s*/\s*|\s+\+\s+|\s+AND\s+", ing_txt) if p.strip()]
    base, full, salts = [], [], []
    for p in parts:
        b, s = strip_salt(p)
        base.append(canon_ing(b))
        full.append(re.sub(r"\s+", " ", re.sub(r"\(\s*AS\s+[^)]+\)", " ", p, flags=re.I)).strip().upper())
        salts.append(s)
    order = sorted(range(len(base)), key=lambda i: base[i])
    return tuple(base[i] for i in order), tuple(full[i] for i in order), tuple(salts[i] for i in order), order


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
    if "HIB" not in keys and "VACCINE" in t and re.search(r"INFLUENZA|\bFLU\b", t):
        keys.add("INFLUENZA")
    return keys


def parse_name(raw):
    name = clean_name(raw)
    out = {"name_clean": name, "latin": bool(re.search(r"[A-Za-z]", name)), "brand_tag": "", "pattern": "unparsed",
           "ingredient_text": "", "ingredients": (), "ingredient_full": (), "salts": (), "form_raw": "", "form_key": "",
           "form_base": "", "route": "", "strength_kind": "", "strength_key": "", "strengths": (), "per": None,
           "conc_mg_per_ml": None, "conc_basis": None, "pack": None, "pack_key": "", "head_text": "", "flags": [],
           "has_ingredient": False, "ingredient_placeholder": False, "antigens": ()}
    if not name:
        out["flags"].append("empty_name")
        return out
    brand_tags = []

    def _strip_bracket(m):
        content = m.group(1).strip()
        if content.upper() in BRACKET_UNIT_CONTENTS:
            return m.group(0)
        brand_tags.append(content)
        return " "

    body = re.sub(r"\s+", " ", BRACKET_RE.sub(_strip_bracket, name)).strip()
    out["brand_tag"] = " | ".join(t for t in brand_tags if t)
    U = body.upper()

    m = FORM_ROUTE_RE.search(U)
    if m:
        out["form_raw"], out["route"] = m.group("form").strip(), m.group("route")
        head, tail = U[:m.start()].strip(), U[m.end():].strip()
    else:
        mrf = ROUTE_FORM_RE.search(U)
        if mrf:
            out["form_raw"], out["route"] = mrf.group("form").strip(), mrf.group("route")
            head, tail = U[:mrf.start()].strip(), U[mrf.end():].strip()
        else:
            out["flags"].append("no_form_route_pair")
            matches = list(FORM_ONLY_RE.finditer(U))
            if matches:
                grp = [matches[0]]
                for mm in matches[1:]:
                    if mm.start() - grp[-1].end() <= 3:
                        grp.append(mm)
                    else:
                        break
                toks = [FORM_ABBREV.get(x.group("form"), x.group("form")) for x in grp]
                base = "INJECTION" if "INJECTION" in toks else toks[0]
                out["form_raw"] = base + "".join(", " + t for t in toks if t != base)
                head, tail = U[:grp[0].start()].strip(), U[grp[-1].end():].strip()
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

    sp_head, sp_tail = split_strength_and_pack(head), split_strength_and_pack(tail)
    strength_in = "head" if sp_head["strength"] is not None else ("tail" if sp_tail["strength"] is not None else None)
    sp = sp_head if strength_in == "head" else (sp_tail if strength_in == "tail" else None)
    pack = sp_head["pack"] or sp_tail["pack"]
    out["flags"] += sp_head["flags"] + sp_tail["flags"]
    if sp:
        st = sp["strength"]
        out["strength_kind"], out["strengths"], out["per"] = st["kind"], tuple(st["strengths"]), st["per"]
        out["conc_mg_per_ml"], out["conc_basis"] = st["conc"], st["conc_basis"]
        out["flags"] += st["flags"]
        out["strength_key"] = make_strength_key(st["strengths"], st["per"])
    if pack:
        out["pack"], out["pack_key"] = pack, f"{pack[0]}{pack[1]}"
    if strength_in == "head":
        ing_txt, out["pattern"] = head[:sp_head["first_qty_pos"]].strip(" -,/"), "canonical"
    elif strength_in == "tail":
        ing_txt, out["pattern"] = head.strip(" -,/"), "tail_strength"
    else:
        cut = sp_head["first_qty_pos"]
        ing_txt, out["pattern"] = (head[:cut] if cut is not None else head).strip(" -,/"), "no_strength"
    out["head_text"] = out["ingredient_text"] = ing_txt
    return out


def _tokens3(txt):
    return re.findall(r"[A-Z]{3,}", txt.upper())


def finalise_ingredients(p, vocab):
    p = dict(p)
    txt = p["ingredient_text"]
    placeholder = bool(txt) and bool(PLACEHOLDER_ING_RE.search(txt))
    toks = _tokens3(txt)
    ok_toks = (lambda t: t in vocab or t in SALT_WORDS or t in SMALL_STOP)
    has_vocab_hit = any(len(t) >= 5 and t in vocab for t in toks)
    if p["pattern"] == "canonical":
        p["has_ingredient"] = bool(txt)
    elif p["pattern"] == "tail_strength":
        if toks and has_vocab_hit and all(ok_toks(t) for t in toks):
            p["pattern"], p["has_ingredient"] = "tail_ingredient_first", True
        else:
            p["pattern"], p["has_ingredient"] = "brand_first", False
    elif p["pattern"] == "no_strength":
        if toks and has_vocab_hit and all(ok_toks(t) for t in toks) and p["form_base"]:
            p["pattern"], p["has_ingredient"] = "no_strength_ingredient_first", True
        else:
            p["has_ingredient"] = False
    if placeholder:
        p["has_ingredient"], p["ingredient_placeholder"], p["pattern"] = False, True, "class_placeholder"
    if p["has_ingredient"] and txt:
        b, f, s, order = split_ingredients(txt)
        p["ingredients"], p["ingredient_full"], p["salts"] = b, f, s
        if p["strengths"] and len(order) > 1 and len(order) == len(p["strengths"]):
            p["strengths"] = tuple(p["strengths"][i] for i in order)
            if p["conc_mg_per_ml"] and len(p["conc_mg_per_ml"]) == len(order):
                p["conc_mg_per_ml"] = tuple(p["conc_mg_per_ml"][i] for i in order)
            p["strength_key"] = make_strength_key(p["strengths"], p["per"])
    p["antigens"] = tuple(sorted(antigen_keys(p["name_clean"])))
    return p


def build_self_vocab(parsed_raw, min_count=3):
    """Ingredient tokens learnt from INN-first (canonical) rows of the insurer file itself.
    Conservative: clinical forms/routes only, mass/IU strengths or injections, no cosmetic/supplement words."""
    cnt = Counter()
    for p in parsed_raw:
        if p["pattern"] != "canonical" or not p["ingredient_text"]:
            continue
        if p["route"] not in CLINICAL_FORM_ROUTE and p["route"] not in INJECTION_ROUTES:
            continue
        if COSMETIC_RE.search(p["ingredient_text"]) or SUPPLEMENT_RE.search(p["ingredient_text"]):
            continue
        fams = {(_unit_info(u)[1] if _unit_info(u) else "") for _, u in p["strengths"]}
        if not (fams & {"mass", "iu", "meq"}) and p["route"] not in INJECTION_ROUTES:
            continue
        for t in set(re.findall(r"[A-Z]{5,}", p["ingredient_text"].upper())):
            if t not in VOCAB_STOP and t not in SALT_WORDS and t not in FORM_BASES:
                cnt[t] += 1
    return {t for t, c in cnt.items() if c >= min_count}


# ======================================================================================
# 5. Scope classifier
# ======================================================================================
def classify_scope(raw_name, parsed, vocab):
    n = clean_name(raw_name)
    U = n.upper()
    why_parts = []

    def res(cat, conf, why):
        return cat, conf, "; ".join(why_parts + [why])

    if not parsed.get("latin", True):                       # Persian-only names
        if DEVICE_FA_RE.search(n):
            return res("device", "medium", "persian-only name with device keyword")
        return res("non_latin_unclassified", "low", "persian-only name, no device keyword (review)")
    if RADIO_RE.search(U):
        return res("radiopharmaceutical", "high", "radiopharm keyword/unit")
    ing_hit = [t for t in re.findall(r"[A-Z]{5,}", U) if t in vocab] if vocab else []
    clin_inj = parsed.get("form_base") == "INJECTION" and parsed.get("route") in INJECTION_ROUTES
    bio = BIOLOGIC_RE.search(U)
    if bio:
        return res("vaccine_biologic", "high" if re.search("VACCINE|TOXOID|GLOBULIN|ALBUMIN", U) else "medium",
                   f"biologic keyword {bio.group(0)}")
    if clin_inj:                                           # AMINO ACID injections etc. are drugs
        return res("drug", "high", "clinical injection (overrides supplement/cosmetic words)")
    U_no_brand = BRACKET_RE.sub(" ", U).upper()
    cos, sup, dev = COSMETIC_RE.search(U), SUPPLEMENT_RE.search(U), DEVICE_RE.search(U)
    if cos:
        if ing_hit and parsed.get("strength_key"):
            return res("drug", "low", f"cosmetic keyword {cos.group(0)} but ingredient {ing_hit[0]} + strength -> medicated, review")
        return res("cosmetic_personal_care", "high" if not ing_hit else "medium", f"cosmetic keyword {cos.group(0)}")
    if sup:
        if ing_hit and parsed.get("strength_key") and parsed.get("route") in CLINICAL_FORM_ROUTE:
            return res("drug", "low", f"supplement keyword {sup.group(0)} but ingredient hit; review")
        return res("supplement_food", "medium", f"supplement keyword {sup.group(0)}")
    has_clinical_ingredient = bool(ing_hit or parsed.get("has_ingredient"))
    has_strength_or_route = bool(parsed.get("strength_key") or parsed.get("route") in CLINICAL_FORM_ROUTE)
    dev_ctx = DEVICE_RE.search(U_no_brand)
    if dev:
        if dev_ctx:
            if not (has_clinical_ingredient and has_strength_or_route):
                return res("device", "medium", f"device keyword {dev_ctx.group(0)}")
            why_parts.append(f"device keyword {dev_ctx.group(0)} ignored: clinical ingredient+strength/route")
        else:
            why_parts.append(f"device keyword {dev.group(0)} only in brand tag")
    inj_cue = INJECTION_CUE_RE.search(U_no_brand)
    if inj_cue and has_clinical_ingredient and (parsed.get("strength_key") or parsed.get("route") in INJECTION_ROUTES):
        return res("drug", "medium", f"injection/prefilled cue {inj_cue.group(0)} with clinical evidence")
    if parsed.get("form_base") and parsed.get("route") in CLINICAL_FORM_ROUTE:
        evidence = bool(ing_hit or parsed.get("strength_key") or parsed.get("has_ingredient")
                        or parsed.get("route") in {"RESPIRATORY", "OPHTHALMIC", "NASAL", "VAGINAL", "RECTAL", "SUBLINGUAL"} and parsed.get("strength_key"))
        if evidence:
            return res("drug", "high" if (ing_hit or parsed.get("strength_key")) else "medium", "clinical form+route with ingredient/strength evidence")
        clinical_hint = CLINICAL_WHITELIST_RE.search(U_no_brand)
        if clinical_hint:
            return res("drug", "low", f"clinical whitelist term {clinical_hint.group(0)}")
        return res("unverified_product", "low", "clinical-looking form+route but no ingredient/strength evidence")
    if parsed.get("form_base") and (ing_hit or parsed.get("strength_key")):
        return res("drug", "medium", "form + ingredient/strength")
    if dev_ctx and has_clinical_ingredient and has_strength_or_route:
        return res("drug", "low", "device term ignored for clinical ingredient+strength/route")
    clinical_hint = CLINICAL_WHITELIST_RE.search(U_no_brand)
    if clinical_hint:
        return res("drug", "low", f"clinical whitelist term {clinical_hint.group(0)}")
    return res("unknown", "low", "no decisive signal")


# ======================================================================================
# 6. Ingredient / strength / form relations
# ======================================================================================
def _nospace(s):
    return re.sub(r"[^A-Z0-9]", "", s.upper())


def ing_aliases(name):
    n = re.sub(r"\s+", " ", name.upper()).strip()
    out = {n}
    m = re.match(r"^(.+?)\s*\(([^()]+)\)$", n)
    if m:
        out.add(m.group(1).strip())
        inner = m.group(2).strip()
        if len(inner) >= 5 and inner not in {"HUMAN", "RECOMBINANT", "PEGYLATED", "LIPOSOMAL", "CONJUGATED", "ANHYDROUS"}:
            out.add(inner)
    out |= {ALIASES[x] for x in list(out) if x in ALIASES}
    return {o for o in out if o}


def ing_pair_match(a, b, thr=0.9):
    if a == b:
        return "exact"
    A, B = ing_aliases(a), ing_aliases(b)
    if A & B:
        return "alias"
    if {_nospace(x) for x in A} & {_nospace(x) for x in B}:
        return "normalised"
    for x in A:
        for y in B:
            tx, ty = set(_tokens3(x)), set(_tokens3(y))
            if tx and ty and (tx < ty or ty < tx):
                small, big = (tx, ty) if tx < ty else (ty, tx)
                if max(len(t) for t in small) >= 5 and (big - small) <= CONTAIN_EXTRA_OK:
                    return "containment"
    for x in A:
        for y in B:
            if SequenceMatcher(None, x, y).ratio() >= thr:
                return "fuzzy"
    return ""


_HOW_RANK = {"exact": 0, "alias": 1, "normalised": 1, "containment": 2, "fuzzy": 3}


def ingredients_equivalent(mine, theirs):
    """Greedy bipartite match; returns (ok, weakest_how)."""
    mine, theirs = list(mine), list(theirs)
    if not mine or not theirs or len(mine) != len(theirs):
        return False, ""
    used, worst = set(), "exact"
    for a in mine:
        hit = None
        for j, b in enumerate(theirs):
            if j in used:
                continue
            h = ing_pair_match(a, b)
            if h:
                hit = (j, h)
                break
        if hit is None:
            return False, ""
        used.add(hit[0])
        if _HOW_RANK[hit[1]] > _HOW_RANK[worst]:
            worst = hit[1]
    return True, worst


def conc_equal(a, b, tol=1e-6):
    if a is None or b is None or len(a) != len(b):
        return False
    return all(abs(x - y) <= tol * max(1.0, abs(x), abs(y)) for x, y in zip(a, b))


def _strength_core(p):
    per = p["per"] if p["per"] != (1, "dose") else None
    return tuple(sorted(p["strengths"])), per


def strength_relation(p, q):
    if not p["strength_key"] or not q["strength_key"]:
        return "unknown"
    if p["strength_key"] == q["strength_key"]:
        return "equal"
    if _strength_core(p) == _strength_core(q):
        return "equal_normalised"                # combo order, '/1dose' vs plain
    pc, qc = p["conc_mg_per_ml"], q["conc_mg_per_ml"]
    if pc and qc and conc_equal(tuple(sorted(pc)), tuple(sorted(qc))) and (
            p["conc_basis"] == q["conc_basis"] or p["conc_basis"] is None or q["conc_basis"] is None):
        return "equal_converted"                 # 20 % == 200 mg/mL, 0.2/1 == 20 %
    return "differs"


def _form_canon(k, route):
    parts = k.split("|")
    base, fl = parts[0], set(parts[1:])
    if base in ("INHALANT", "AEROSOL") or (base == "POWDER" and "METERED" in fl) or (base == "SPRAY" and route == "RESPIRATORY"):
        return ("INHAL", frozenset())
    if base == "POWDER" and "RECON_SUSP" in fl:
        base = "SUSPENSION"
        fl.discard("RECON_SUSP")
    return (base, frozenset(fl - SOFT_FORM_FLAGS))


def form_relation(a_key, a_route, b_key, b_route):
    if not a_key or not b_key:
        return "unknown"
    if a_key == b_key:
        return "exact"
    return "soft" if _form_canon(a_key, a_route) == _form_canon(b_key, b_route) else "hard"


def route_relation(a, b):
    if not a or not b:
        return "unknown"
    if a == b:
        return "exact"
    if a in PARENTERAL_UMBRELLA and b in PARENTERAL_UMBRELLA and "PARENTERAL" in (a, b):
        return "soft"
    return "hard"


def form_sig(p_or_key, route=""):
    key = p_or_key if isinstance(p_or_key, str) else p_or_key["form_key"]
    if not key:
        return ""
    b, fl = _form_canon(key, route)
    return "|".join([b] + sorted(fl))


def strength_canon(p):
    if p["conc_mg_per_ml"] and p["form_base"] in LIQUID_SEMI:
        return "c:" + "/".join(f"{x:g}" for x in p["conc_mg_per_ml"])
    return p["strength_key"]


def sig_tuple(p):
    return (p["ingredients"] if p["has_ingredient"] else (), p["strength_key"], p["form_key"], p["route"])


def compare_rows(a, b):
    hard, soft = [], []
    if a["has_ingredient"] and b["has_ingredient"]:
        ok, how = ingredients_equivalent(a["ingredients"], b["ingredients"])
        if not ok:
            hard.append("ingredient")
        elif how not in ("exact",):
            soft.append("ingredient_variant")
    sr = strength_relation(a, b)
    if sr == "differs":
        hard.append("strength")
    elif sr in ("equal_normalised", "equal_converted"):
        soft.append("strength_" + sr.split("_")[1])
    fr = form_relation(a["form_key"], a["route"], b["form_key"], b["route"])
    if fr == "hard":
        hard.append("form")
    elif fr == "soft":
        soft.append("form_soft")
    rr = route_relation(a["route"], b["route"])
    if rr == "hard":
        hard.append("route")
    elif rr == "soft":
        soft.append("route_umbrella")
    if a["pack_key"] and b["pack_key"] and a["pack_key"] != b["pack_key"]:
        soft.append("pack")
    return hard, soft


# ======================================================================================
# 7. Registry (IRC PDF)
# ======================================================================================
def build_registry_from_pdf(pdf_path, cache_csv=None):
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
            for w in p.extract_words(use_text_flow=True):          # stream order, not x-sorted
                if w["text"] == "IRC":
                    cur = []
                elif re.fullmatch(r"\d{16}", w["text"]):
                    rows.append((pi + 1, to_cells(cur), w["text"]))
                    cur = []
                else:
                    cur.append(w)
    recs = []
    for page, cs, irc in rows:
        generic, code, brand = "", "", ""
        if len(cs) >= 3 and re.fullmatch(r"\d{1,6}", cs[-1]):
            code, generic = cs[-1], cs[-2]
            brand = cs[-3] if len(cs) >= 4 or not re.search(r"[\u0600-\u06FF]", cs[-3]) else ""
        elif cs:
            m = re.search(r"(?<!\d)(\d{1,6})$", cs[-1])
            if m:
                code, generic = m.group(1), cs[-1][:m.start()].strip()
        if not code:
            m = re.search(r"(?<!\d)(\d{1,6})\s*$", " ".join(cs))
            code = m.group(1) if m else ""
        recs.append({"page": page, "generic_code": code, "irc": irc, "brand_cell": brand, "generic_cell": generic,
                     "quality": "clean" if FORM_ROUTE_RE.search(generic.upper()) else "ambiguous"})
    reg = pd.DataFrame(recs)
    if cache_csv:
        reg.to_csv(cache_csv, index=False, encoding="utf-8-sig")
    return reg


_MARKER_UNITS = {"MG", "MCG", "UG", "ML", "G", "KG", "IU", "U", "MG/ML", "MCG/ML", "DOSE", "DOSES", "PUFF", "VIAL", "BOTTLE",
                 "AMPOULE", "AMPULE", "SACHET", "CARTRIDGE", "SYRINGE", "PREFILLED", "PACKAGING", "BOX", "VIALS", "TABLETS"}
_MARKER_RE = re.compile(r"^[-+]?\d+(?:[.,]\d+)?[A-Z%/]*$")


def _is_marker(tok):
    return bool(_MARKER_RE.match(tok)) or tok in _MARKER_UNITS or (tok.startswith("-") and len(tok) > 1)


def strip_brand_prefix(tokens):
    """'ERBITUX 5 MG/ML VIAL 20 ML CETUXIMAB' -> 'CETUXIMAB' (cut after the last pack/strength marker)."""
    last = -1
    for i, t in enumerate(tokens):
        if _is_marker(t):
            last = i
    if last == -1:
        return tokens, "as_is"
    rest = tokens[last + 1:]
    if not rest:
        return tokens, "as_is"
    rest, _ = strip_salt(" ".join(rest))
    rest = rest.split()
    return (rest, "marker_strip") if rest else (tokens, "as_is")


def _fix_merged(U):
    U = re.sub(r"(?<=\d)\s*(MG|MCG|UG|ML|G|KG|IU|DOSES?|PUFFS?)(?=[A-Z]{3,})", r"\1 ", U)
    U = re.sub(r"\b(VIAL|BOTTLE|AMPOULE|AMPULE|SACHET|CARTRIDGE|SYRINGE)(?=[A-Z]{4,})", r"\1 ", U)
    return U


def split_registry_cell(cell):
    U = _fix_merged(clean_name(cell).upper())
    m = FORM_ROUTE_RE.search(U)
    if not m:
        return None
    head = U[:m.start()].strip()
    mid = U[m.start():m.end()].strip()
    tail = re.sub(r"(?<=[A-Z%\]\}\)])\s+\d{1,6}$", "", U[m.end():].strip())      # drop a code glued to the tail
    return head, mid, tail


def registry_code_table(reg):
    """One generic definition per code. Head = longest suffix shared by >=50% of the code's rows
    (brand prefixes differ, the INN does not); otherwise cut after the last pack/strength marker."""
    recs, reg_P = [], {}
    for code, g in reg.groupby("generic_code"):
        if not code:
            continue
        parts = [x for x in (split_registry_cell(c) for c in g.generic_cell) if x]
        if not parts:
            recs.append({"generic_code": code, "n_irc_rows": len(g), "n_usable_rows": 0, "generic_name_raw": "",
                         "generic_name_clean": "", "head_method": "none", "ingredients": "", "strength_key": "",
                         "form_key": "", "route": "", "pack_key": "", "quality": "unparsed"})
            continue
        heads = [h.split() for h, _, _ in parts]
        n = len(heads)
        method, head_tokens = "", None
        if n >= 2:
            cnt = Counter()
            for h in heads:
                for k in range(1, len(h) + 1):
                    cnt[tuple(h[-k:])] += 1
            thr = max(2, math.ceil(0.5 * n))
            cands = [s for s, c in cnt.items() if c >= thr]
            if cands:
                head_tokens, method = list(max(cands, key=len)), "common_suffix"
        if head_tokens is None:
            head_tokens, method = list(min(heads, key=len)), "shortest"
        head_tokens, m2 = strip_brand_prefix(head_tokens)
        if m2 == "marker_strip":
            method += "+marker_strip"
        # tail/mid from the most frequent (mid, tail) pair
        mt = Counter((mid, tail) for _, mid, tail in parts).most_common(1)[0][0]
        head = " ".join(head_tokens)
        clean = f"{head} {mt[0]} {mt[1]}".strip()
        p = parse_name(clean)
        p["ingredient_text"], p["has_ingredient"] = head, bool(head)
        if head:
            b, f, s, order = split_ingredients(head)
            p["ingredients"], p["ingredient_full"], p["salts"] = b, f, s
            if p["strengths"] and len(order) > 1 and len(order) == len(p["strengths"]):
                p["strengths"] = tuple(p["strengths"][i] for i in order)
                p["strength_key"] = make_strength_key(p["strengths"], p["per"])
        reg_P[code] = p
        recs.append({"generic_code": code, "n_irc_rows": len(g), "n_usable_rows": n,
                     "generic_name_raw": Counter(g.generic_cell).most_common(1)[0][0], "generic_name_clean": clean,
                     "head_method": method, "ingredients": " / ".join(p["ingredients"]), "strength_key": p["strength_key"],
                     "form_key": p["form_key"], "route": p["route"], "pack_key": p["pack_key"], "quality": "ok"})
    return pd.DataFrame(recs), reg_P


def build_ingredient_vocab(reg_P):
    vocab = Counter()
    for p in reg_P.values():
        for ing in p["ingredients"]:
            for tok in re.findall(r"[A-Z]{4,}", ing.upper()):
                if tok not in SALT_WORDS and tok not in FORM_BASES and tok not in VOCAB_STOP:
                    vocab[tok] += 1
    return set(vocab)


def p_from_consensus(ing_str, strength_key, form_key, route):
    p = {"ingredients": tuple(x.strip() for x in ing_str.split(" / ")) if ing_str else (), "has_ingredient": bool(ing_str),
         "strength_key": strength_key or "", "strengths": (), "per": None, "conc_mg_per_ml": None, "conc_basis": None,
         "form_key": form_key or "", "form_base": (form_key or "").split("|")[0], "route": route or "", "pack_key": ""}
    if strength_key:
        sp = split_strength_and_pack(strength_key)
        if sp["strength"]:
            st = sp["strength"]
            p.update(strengths=tuple(st["strengths"]), per=st["per"], conc_mg_per_ml=st["conc"], conc_basis=st["conc_basis"])
    return p


def grade_registry(c, r):
    """Graded witness check. Returns (grade, detail). Never escalates to bucket B by itself."""
    ing_ok, how = ingredients_equivalent(c["ingredients"], r["ingredients"])
    sr = strength_relation(c, r)
    fr = form_relation(c["form_key"], c["route"], r["form_key"], r["route"])
    rr = route_relation(c["route"], r["route"])
    s_ok = sr in ("equal", "equal_normalised", "equal_converted", "unknown")
    f_ok = fr in ("exact", "soft", "unknown")
    r_ok = rr in ("exact", "soft", "unknown")
    detail = f"ing={how or 'no'};strength={sr};form={fr};route={rr}"
    if ing_ok and s_ok and f_ok and r_ok:
        return ("confirmed" if how in ("exact", "alias", "normalised") else "confirmed_fuzzy"), detail
    if ing_ok:
        bad = [n for n, ok in (("strength", s_ok), ("form", f_ok), ("route", r_ok)) if not ok]
        return "partial(" + ",".join(bad) + ")", detail
    if s_ok and f_ok and r_ok and sr != "unknown":
        return "ingredient_naming_differs", detail
    return "conflict_unrelated", detail


# ======================================================================================
# 8. Group audit
# ======================================================================================
def audit_groups(rows, reg_P):
    recs, row_bucket, row_reason = [], {}, {}
    reg_counter = Counter()
    for g, grp in rows[rows.gSrvCode != ""].groupby("gSrvCode", sort=False):
        P, scopes, rids = list(grp["P"]), list(grp["scope"]), list(grp["row_id"])
        scope_set = set(scopes)
        drug_idx = [i for i, s in enumerate(scopes) if s in DRUG_LIKE]
        unv_idx = [i for i, s in enumerate(scopes) if s in UNVERIFIED]
        out_idx = [i for i, s in enumerate(scopes) if s in OUT_SCOPES]
        base = {"gSrvCode": g, "rows": len(rids), "series": series_of(g), "scope": "/".join(sorted(scope_set))}
        if not drug_idx:
            if out_idx:
                bucket, why = "OUT_OF_SCOPE", "non-drug scope: " + "/".join(sorted(scope_set & OUT_SCOPES))
            else:
                bucket, why = "U", "no drug evidence in any row (scope unknown/unverified_product)"
            for r in rids:
                row_bucket[r], row_reason[r] = bucket, why
            recs.append({**base, "bucket": bucket, "verification": "" if bucket == "OUT_OF_SCOPE" else "U_unverifiable",
                         "reasons": why, "anchor": "no", "singleton": len(rids) == 1})
            continue
        cmp_idx = drug_idx + [i for i in unv_idx if P[i]["form_base"]]
        reasons, hard_types, soft_types = [], Counter(), Counter()
        votes = Counter(scopes[i] for i in drug_idx)
        group_scope = votes.most_common(1)[0][0]
        if len(votes) > 1:
            if "radiopharmaceutical" in votes:
                hard_types["scope_mix"] += 1
                reasons.append("scope_mix:" + "/".join(sorted(votes)))
            else:
                reasons.append("soft:scope_vote_" + "/".join(f"{k}x{v}" for k, v in votes.most_common()))
        if out_idx:
            hard_types["scope_mix"] += 1
            reasons.append("scope_mix_with_nondrug:" + "/".join(sorted(scope_set)))
        anchors = [i for i in cmp_idx if P[i]["has_ingredient"]]
        cons_i = None
        if anchors:
            top = Counter(sig_tuple(P[i]) for i in anchors).most_common(1)[0][0]
            cons_i = next(i for i in anchors if sig_tuple(P[i]) == top)
        deviants = []
        ref = cons_i if cons_i is not None else (cmp_idx[0] if cmp_idx else None)
        if ref is not None:
            for i in cmp_idx:
                if i == ref:
                    continue
                hard, soft = compare_rows(P[ref], P[i])
                for s in soft:
                    soft_types[s] += 1
                for h in hard:
                    hard_types[h] += 1
                if hard:
                    deviants.append((rids[i], P[i]["name_clean"], hard))
        if group_scope == "vaccine_biologic":
            ant = {P[i]["antigens"] for i in cmp_idx if P[i]["antigens"]}
            if len(ant) > 1:
                hard_types["antigen_mix"] += 1
                reasons.append("antigen_sets:" + " vs ".join("+".join(a) for a in sorted(ant)))
            if len({P[i]["ingredient_text"] for i in anchors}) > 1:
                hard_types["biologic_multi_core"] += 1
                reasons.append("biologic_cores")
        if any(P[i]["ingredient_placeholder"] for i in cmp_idx):
            reasons.append("soft:class_placeholder")
        cons = P[cons_i] if cons_i is not None else (P[ref] if ref is not None else None)
        complete = bool(cons and cons["has_ingredient"] and cons["strength_key"] and cons["form_key"] and cons["route"])
        # ---- registry witness (never creates B)
        reg_grade, reg_detail = "", ""
        key = g.lstrip("0") or "0"
        if reg_P is not None:
            if key in reg_P and reg_P[key]["ingredients"]:
                if cons is not None and cons["has_ingredient"]:
                    reg_grade, reg_detail = grade_registry(cons, reg_P[key])
                else:
                    reg_grade = "in_registry_no_anchor"
            else:
                reg_grade = "not_in_registry"
            reg_counter[reg_grade.split("(")[0]] += 1
        bucket = "B" if hard_types else "A"
        if hard_types:
            reasons.append("hard:" + ",".join(f"{k}x{v}" for k, v in hard_types.items()))
        for t, v in soft_types.items():
            reasons.append(f"soft:{t}x{v}")
        if cons_i is None:
            reasons.append("no_ingredient_anchor")
        # ---- verification level
        if cons_i is not None and complete and reg_grade.startswith("confirmed"):
            ver = "V3_registry_confirmed"
        elif cons_i is not None and complete:
            ver = "V3_complete_parse"
        elif cons_i is not None:
            ver = "V2_anchored_partial"
        elif cons is not None and cons["strength_key"]:
            ver = "V1_unanchored_with_strength"
        else:
            ver = "V1_unanchored_no_strength"
        for i, r in enumerate(rids):
            if i in out_idx:
                row_bucket[r], row_reason[r] = "OUT_OF_SCOPE", "scope=" + scopes[i]
            else:
                row_bucket[r] = bucket
                row_reason[r] = ";".join(reasons) + (";DEVIANT_ROW" if any(d[0] == r for d in deviants) else "")
        rec = {**base, "bucket": bucket, "verification": ver, "reasons": ";".join(reasons),
               "anchor": "yes" if cons_i is not None else "no", "singleton": len(rids) == 1,
               "cross_checked": len(cmp_idx) >= 2,
               "consensus_ingredients": " / ".join(cons["ingredients"]) if cons and cons["has_ingredient"] else "",
               "consensus_strength": cons["strength_key"] if cons else "",
               "consensus_strength_canon": strength_canon(cons) if cons else "",
               "consensus_form": cons["form_key"] if cons else "", "consensus_form_sig": form_sig(cons, cons["route"]) if cons else "",
               "consensus_route": cons["route"] if cons else "", "consensus_pack": cons["pack_key"] if cons else "",
               "registry_grade": reg_grade, "registry_detail": reg_detail,
               "n_distinct_signatures": len({sig_tuple(P[i]) for i in cmp_idx}),
               "deviant_examples": " || ".join(f"{d[0]}:{'+'.join(d[2])}:{d[1][:70]}" for d in deviants[:4])}
        recs.append(rec)
    return pd.DataFrame(recs), row_bucket, row_reason, reg_counter


# ======================================================================================
# 9. L2 concepts, pack variants, bucket D
# ======================================================================================
def l2_id_of(ing, scanon, fsig, route):
    return "L2-" + hashlib.sha1("|".join([ing, scanon, fsig, route]).encode("utf-8")).hexdigest()[:10]


LIQUID_FORMS_NEED_PACK = {"SOLUTION", "INJECTION", "SUSPENSION", "SYRUP", "EMULSION", "ELIXIR", "LIQUID",
                          "CREAM", "OINTMENT", "GEL", "LOTION", "SPRAY", "DROPS"}


def build_l2(groups_df):
    gd = groups_df[(groups_df.bucket.isin(["A", "B"])) & (groups_df.anchor == "yes")].copy()
    if gd.empty:
        return pd.DataFrame(), pd.DataFrame(), pd.DataFrame()
    gd["route_k"] = gd.consensus_route
    gd["l2_id"] = [l2_id_of(i, s, f, r) for i, s, f, r in zip(gd.consensus_ingredients, gd.consensus_strength_canon,
                                                             gd.consensus_form_sig, gd.route_k)]

    def hold(r):
        h = []
        if r.bucket == "B":
            h.append("group_in_bucket_B")
        if not r.consensus_strength and r.scope not in ("vaccine_biologic", "radiopharmaceutical") and "vaccine" not in r.scope:
            h.append("empty_strength")
        base = r.consensus_form.split("|")[0] if r.consensus_form else ""
        if base in LIQUID_FORMS_NEED_PACK and not r.consensus_pack:
            h.append("liquid_or_semisolid_missing_pack")
        return ",".join(h)

    gd["hold_reason"] = gd.apply(hold, axis=1)
    reg_ok = gd.registry_grade.str.startswith("confirmed")
    gd["_rank"] = list(zip(~reg_ok, gd.series == "70000-79999", -gd.rows.astype(int), gd.gSrvCode))
    variants, concepts, dsets = [], [], []
    for l2, g in gd.groupby("l2_id"):
        for pack, gp in g.groupby("consensus_pack"):
            gp = gp.sort_values("_rank")
            canon = gp.iloc[0].gSrvCode
            for _, r in gp.iterrows():
                variants.append({"l2_id": l2, "gSrvCode": r.gSrvCode, "pack": pack, "n_rows": int(r.rows), "series": r.series,
                                 "registry_grade": r.registry_grade, "verification": r.verification, "bucket": r.bucket,
                                 "role": "canonical" if r.gSrvCode == canon else f"duplicate_of:{canon}",
                                 "hold_reason": r.hold_reason})
            if len(gp) > 1:
                held = ",".join(sorted(set(x for x in gp.hold_reason if x)))
                dsets.append({"type": "true_duplicate_codes" if not held else "true_duplicate_codes_HELD",
                              "l2_id": l2, "ingredients": g.iloc[0].consensus_ingredients, "strength": g.iloc[0].consensus_strength,
                              "form": g.iloc[0].consensus_form, "route": g.iloc[0].consensus_route, "pack": pack,
                              "n_codes": len(gp), "canonical_gcode": canon, "codes": _cap(gp.gSrvCode),
                              "total_rows": int(gp.rows.sum()), "series_mix": "+".join(sorted(set(gp.series))),
                              "hold_reason": held})
        packs = sorted({p for p in g.consensus_pack if p})
        if len(packs) > 1:
            dsets.append({"type": "pack_variants_by_design", "l2_id": l2, "ingredients": g.iloc[0].consensus_ingredients,
                          "strength": g.iloc[0].consensus_strength, "form": g.iloc[0].consensus_form,
                          "route": g.iloc[0].consensus_route, "pack": "|".join(packs), "n_codes": g.gSrvCode.nunique(),
                          "canonical_gcode": "", "codes": _cap(g.gSrvCode), "total_rows": int(g.rows.sum()),
                          "series_mix": "+".join(sorted(set(g.series))), "hold_reason": ""})
        top = g.sort_values("_rank").iloc[0]
        concepts.append({"l2_id": l2, "ingredients": top.consensus_ingredients, "strength": top.consensus_strength,
                         "strength_canon": top.consensus_strength_canon, "form": top.consensus_form, "route": top.consensus_route,
                         "n_gcodes": g.gSrvCode.nunique(), "n_rows": int(g.rows.sum()),
                         "n_pack_variants": len({p for p in g.consensus_pack if p}) or 1, "canonical_gcode": top.gSrvCode,
                         "registry_confirmed": bool(g.registry_grade.str.startswith("confirmed").any()),
                         "has_true_duplicates": bool((g.groupby("consensus_pack").gSrvCode.nunique() > 1).any()),
                         "has_7xxxx": bool((g.series == "70000-79999").any()),
                         "member_gcodes": _cap(g.gSrvCode)})
    return pd.DataFrame(concepts), pd.DataFrame(variants), pd.DataFrame(dsets)


def _cap(codes, n=40):
    codes = list(codes)
    return ",".join(codes[:n]) + (f",...(+{len(codes) - n} more)" if len(codes) > n else "")


# ======================================================================================
# 10. Bucket C - link proposals against L2 concepts
# ======================================================================================
def link_null_rows(rows, groups_df, concepts, variants, min_tfidf=0.95, margin=0.05, topk=3):
    cols = ["row_id", "wsSrvCode", "name", "srvBimSw", "rank", "method", "proposed_l2_id", "proposed_gSrvCode", "score",
            "confidence", "note"]
    nulls = rows[(rows.gSrvCode == "") & rows.scope.isin(list(DRUG_LIKE | UNVERIFIED))]
    if nulls.empty or variants.empty:
        return pd.DataFrame(columns=cols)
    gcode_l2 = dict(zip(variants.gSrvCode, variants.l2_id))
    l2_packs = defaultdict(lambda: defaultdict(list))
    for r in variants.itertuples():
        l2_packs[r.l2_id][r.pack].append((r.gSrvCode, r.role))
    key2l2 = {}
    key2l2_noroute = defaultdict(set)
    gd = groups_df[(groups_df.anchor == "yes") & groups_df.bucket.isin(["A", "B"])]
    for r in gd.itertuples():
        l2 = gcode_l2.get(r.gSrvCode)
        key2l2[(r.consensus_ingredients, r.consensus_strength_canon, r.consensus_form_sig, r.consensus_route)] = l2
        if l2:
            key2l2_noroute[(r.consensus_ingredients, r.consensus_strength_canon, r.consensus_form_sig)].add(l2)
    brand_map = defaultdict(set)
    for r in rows[rows.gSrvCode != ""].itertuples():
        P = r.P
        if P["pattern"] == "brand_first" and P["head_text"]:
            brand_map[(P["head_text"], strength_canon(P), form_sig(P, P["route"]), P["route"])].add(r.gSrvCode)
    out, unresolved = [], []
    for r in nulls.itertuples():
        P, found = r.P, False
        base = (r.row_id, r.wsSrvCode, r.name, r.srvBimSw)
        if P["has_ingredient"] and P["strength_key"]:
            ing_key, scanon, fsig = " / ".join(P["ingredients"]), strength_canon(P), form_sig(P, P["route"])
            key = (ing_key, scanon, fsig, P["route"])
            l2 = key2l2.get(key)
            route_fallback = False
            if not l2:
                cand = key2l2_noroute.get((ing_key, scanon, fsig), set())
                if len(cand) == 1:
                    l2 = next(iter(cand))
                    route_fallback = True
            if l2:
                packs = l2_packs[l2]
                pk = P["pack_key"]
                if pk and pk in packs:
                    codes = packs[pk]
                    canon = [c for c, role in codes if role == "canonical"]
                    out.append((*base, 1, "l2_concept+pack", l2, canon[0] if canon else codes[0][0], 1.0,
                                "high" if len(codes) == 1 else "high(cluster:canonical_of_%d_codes)" % len(codes), ""))
                else:
                    note = f"concept has packs {sorted(p for p in packs if p)}; row pack '{pk}'"
                    if route_fallback:
                        note += "; route-tolerant concept match"
                    out.append((*base, 1, "l2_concept_only", l2, "", 1.0, "medium(new_or_unknown_pack_variant)", note))
                found = True
        elif P["pattern"] == "brand_first" and P["head_text"]:
            key = (P["head_text"], strength_canon(P), form_sig(P, P["route"]), P["route"])
            cs = sorted(brand_map.get(key, []))
            for k, c in enumerate(cs[:topk]):
                out.append((*base, k + 1, "brand+signature_seen_elsewhere", gcode_l2.get(c, ""), c, 1.0,
                            "high" if len(cs) == 1 else "medium(multiple_codes)", ""))
                found = True
        if not found and P["latin"] and P["form_base"]:
            unresolved.append(r)
    if unresolved:
        try:
            from sklearn.feature_extraction.text import TfidfVectorizer
            disp, blocks = {}, {}
            for r in rows[(rows.gSrvCode != "") & rows.scope.isin(list(DRUG_LIKE))].itertuples():
                if r.P["has_ingredient"] and r.gSrvCode not in disp:
                    disp[r.gSrvCode] = BRACKET_RE.sub(" ", r.P["name_clean"]).upper()
                    blocks[r.gSrvCode] = (form_sig(r.P, r.P["route"]), r.P["route"])
            codes = list(disp)
            if codes:
                vec = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), sublinear_tf=True)
                M = vec.fit_transform([disp[c] for c in codes])
                Q = vec.transform([BRACKET_RE.sub(" ", r.P["name_clean"]).upper() for r in unresolved])
                blk = np.array([blocks[c] for c in codes], dtype=object)
                for s in range(0, Q.shape[0], 400):
                    sim = (Q[s:s + 400] @ M.T).toarray()
                    for i in range(sim.shape[0]):
                        r = unresolved[s + i]
                        want = (form_sig(r.P, r.P["route"]), r.P["route"])
                        mask = np.array([(b[0] == want[0] and b[1] == want[1]) for b in blk])     # same form+route block
                        sc = np.where(mask, sim[i], 0.0)
                        idx = np.argsort(-sc)[:topk]
                        if sc[idx[0]] >= min_tfidf and (len(idx) < 2 or sc[idx[0]] - sc[idx[1]] >= margin):
                            j = idx[0]
                            out.append((r.row_id, r.wsSrvCode, r.name, r.srvBimSw, 1, "tfidf_char_ngram_constrained",
                                        gcode_l2.get(codes[j], ""), codes[j], float(round(sc[j], 4)), "review(never_auto)",
                                        "same form+route block; margin>=%.2f" % margin))
        except Exception as e:  # noqa
            out.append((-1, "", "", "", 0, "tfidf_unavailable", "", "", 0.0, "none", repr(e)))
    return pd.DataFrame(out, columns=cols)


# ======================================================================================
# 11. Code-series check (7xxxx etc.)
# ======================================================================================
def code_series_check(df, groups_df, dsets, variants):
    d = df.copy()
    d["g_series"] = d.gSrvCode.map(series_of)
    d["ws_series"] = d.wsSrvCode.map(series_of)
    d["is_self"] = (d.gSrvCode != "") & (d.wsSrvCode == d.gSrvCode)
    d["informative"] = d.srvBimSw.isin(["1", "2"])
    rows = []
    gb = groups_df.set_index("gSrvCode") if len(groups_df) else None
    for s, x in d.groupby("g_series"):
        gcodes = set(x.gSrvCode) - {""}
        sub = gb.loc[[c for c in gcodes if c in gb.index]] if gb is not None else pd.DataFrame()
        rec = {"series": s, "rows": int(len(x)), "groups": len(gcodes), "self_pointer_rows": int(x.is_self.sum()),
               "self_pointer_share": float(x.is_self.mean()), "informative_cov_share": float(x.informative.mean()),
               "cov_srvBimSw": {k or "<EMPTY>": int(v) for k, v in x.srvBimSw.value_counts().items()},
               "singleton_groups": int((x.groupby("gSrvCode").size() == 1).sum()) if len(gcodes) else 0}
        if len(sub):
            rec["buckets"] = {k: int(v) for k, v in sub.bucket.value_counts().items()}
            rec["registry_grade"] = {k.split("(")[0] or "": int(v) for k, v in sub.registry_grade.str.replace(r"\(.*", "", regex=True).value_counts().items()}
            rec["verification"] = {k: int(v) for k, v in sub.verification.value_counts().items()}
        rows.append(rec)
    summary = pd.DataFrame(rows)
    # ws-series vs g-series crosstab
    ct = pd.crosstab(d.ws_series, d.g_series)
    # 7xxxx merge candidates from true-duplicate sets
    cands = []
    if dsets is not None and len(dsets):
        td = dsets[dsets.type.str.startswith("true_duplicate")]
        pc = {}
        parent_cov = d[d.is_self].drop_duplicates("gSrvCode").set_index("gSrvCode").srvBimSw.to_dict()
        for r in td.itertuples():
            codes = [c for c in r.codes.split(",") if c and not c.startswith("...")]
            sev = [c for c in codes if series_of(c) == "70000-79999"]
            if not sev:
                continue
            for c in sev:
                cands.append({"series7_code": c, "canonical_gcode": r.canonical_gcode, "l2_id": r.l2_id,
                              "ingredients": r.ingredients, "strength": r.strength, "form": r.form, "pack": r.pack,
                              "set_type": r.type, "set_size": r.n_codes, "canonical_series": series_of(r.canonical_gcode),
                              "series7_cov": parent_cov.get(c, ""), "canonical_cov": parent_cov.get(r.canonical_gcode, ""),
                              "cov_agree": (parent_cov.get(c, "") == parent_cov.get(r.canonical_gcode, ""))
                              if parent_cov.get(c, "") and parent_cov.get(r.canonical_gcode, "") else ""})
    return summary, ct, pd.DataFrame(cands)


# ======================================================================================
# 12. Scope diagnostics (what is hiding in unverified / unknown groups?)
# ======================================================================================
def scope_diagnostics(df, top=40, per_sample=15):
    d = df[df.scope.isin(list(UNVERIFIED | {"drug"})) & (df.anchor_flag == False)].copy()  # noqa: E712
    d["series"] = d.gSrvCode.map(series_of)
    recs, samples = [], []
    for (s, sc), x in d.groupby(["series", "scope"]):
        cnt = Counter()
        for n in x.name:
            for t in set(re.findall(r"[A-Z]{4,}", clean_name(n).upper())):
                cnt[t] += 1
        for t, c in cnt.most_common(top):
            recs.append({"series": s, "scope": sc, "token": t, "n_rows": c, "share": round(c / len(x), 4), "rows_in_cell": len(x)})
        for _, r in x.sample(min(per_sample, len(x)), random_state=7).iterrows():
            samples.append({"series": s, "scope": sc, "gSrvCode": r.gSrvCode, "wsSrvCode": r.wsSrvCode, "name": r["name"]})
    return pd.DataFrame(recs), pd.DataFrame(samples)


# ======================================================================================
# 13. Regrade mode (re-grade registry witness on an existing groups_audit.csv)
# ======================================================================================
def regrade(groups_path, reg_P):
    g = pd.read_csv(groups_path, dtype=str, keep_default_na=False)
    out = []
    for r in g.itertuples():
        key = r.gSrvCode.lstrip("0") or "0"
        if getattr(r, "anchor", "") != "yes" or not getattr(r, "consensus_ingredients", ""):
            out.append(("", ""))
            continue
        if key not in reg_P or not reg_P[key]["ingredients"]:
            out.append(("not_in_registry", ""))
            continue
        c = p_from_consensus(r.consensus_ingredients, r.consensus_strength, r.consensus_form, r.consensus_route)
        out.append(grade_registry(c, reg_P[key]))
    g["registry_grade_v2"], g["registry_detail_v2"] = zip(*out) if out else ([], [])
    return g


# ======================================================================================
# 14. Orchestration
# ======================================================================================
def md_table(d):
    return "\n".join(f"- **{k}**: {v}" for k, v in d.items())


def load_registry(args):
    cache = args.registry_csv or os.path.join(args.out, "registry_rows.csv")
    reg = build_registry_from_pdf(args.pdf, cache_csv=cache) if args.pdf else pd.read_csv(cache, dtype=str, keep_default_na=False)
    reg_codes, reg_P = registry_code_table(reg)
    reg_codes.to_csv(os.path.join(args.out, "registry_codes_parsed.csv"), index=False, encoding="utf-8-sig")
    return reg, reg_codes, reg_P


def run(args):
    os.makedirs(args.out, exist_ok=True)
    load_aliases(args.aliases)
    df, colmap = load_tamin(args.tamin, args.sheet)
    print(f"[load] {len(df):,} rows; columns mapped: {colmap}")

    df, inheritance = resolve_self_referential(df, return_summary=True)
    json.dump(inheritance, open(os.path.join(args.out, "inheritance_summary.json"), "w", encoding="utf-8"), indent=2, ensure_ascii=False)
    df[df.resolution_method == METHOD_INHERITED].to_csv(
        os.path.join(args.out, "inheritance_resolved.csv"), index=False, encoding="utf-8-sig"
    )
    df[df.resolution_method == METHOD_AMBIGUOUS].to_csv(
        os.path.join(args.out, "inheritance_ambiguous.csv"), index=False, encoding="utf-8-sig"
    )
    print(f"[inheritance] {inheritance}")

    nl = name_length_stats(df)
    json.dump(nl, open(os.path.join(args.out, "name_length_stats.json"), "w", encoding="utf-8"), indent=2, ensure_ascii=False)
    print(f"[names] max={nl['max_len']} rows_at_max={nl['rows_at_max']} ({nl['share_at_max']:.4%}); {nl['interpretation']}")
    cov, cand = coverage_inheritance_test(df)
    json.dump(cov, open(os.path.join(args.out, "coverage_inheritance.json"), "w", encoding="utf-8"), indent=2, ensure_ascii=False)
    print(f"[coverage] decision={cov['decision']} - {cov['decision_reason']}")

    reg_P, reg_vocab = None, set()
    if args.pdf or args.registry_csv:
        reg, reg_codes, reg_P = load_registry(args)
        reg_vocab = build_ingredient_vocab(reg_P)
        print(f"[registry] rows={len(reg):,} codes={len(reg_codes):,} parsed={int((reg_codes.quality=='ok').sum()):,} vocab={len(reg_vocab):,}")

    parsed0 = [parse_name(n) for n in df["name"]]
    self_vocab = set() if args.no_self_vocab else build_self_vocab(parsed0)
    vocab = reg_vocab | self_vocab
    print(f"[vocab] registry={len(reg_vocab):,} self-learnt={len(self_vocab):,}")
    parsed = [finalise_ingredients(p, vocab) for p in parsed0]
    df["P"] = parsed
    sc = [classify_scope(n, p, vocab) for n, p in zip(df["name"], parsed)]
    df["scope"], df["scope_conf"], df["scope_reason"] = zip(*sc)
    df["code_series"] = df.gSrvCode.map(series_of)
    print("[scope]", dict(Counter(df.scope)))
    print("[pattern]", dict(Counter(p["pattern"] for p in parsed)))

    scope_details = classify_scope_rows(df["name"], parsed, df["scope"])
    groups_df, row_bucket, row_reason, reg_counter = audit_groups(df, reg_P)
    df["bucket"] = df["row_id"].map(row_bucket).fillna("")
    df["bucket_reason"] = df["row_id"].map(row_reason).fillna("")
    nullmask = df.gSrvCode == ""
    df.loc[nullmask, "bucket"] = np.where(df.loc[nullmask, "scope"].isin(list(DRUG_LIKE | UNVERIFIED)), "C", "OUT_OF_SCOPE")
    df.loc[nullmask, "bucket_reason"] = "null gSrvCode"
    df = apply_scope_disposition(df, scope_details)
    print("[scope-disposition]", dict(Counter(df.scope_disposition)))
    ver = dict(zip(groups_df.gSrvCode, groups_df.verification))
    df["verification"] = df.gSrvCode.map(ver).fillna("")
    anch = dict(zip(groups_df.gSrvCode, groups_df.anchor == "yes"))
    df["anchor_flag"] = df.gSrvCode.map(anch).fillna(False)

    concepts, variants, dsets = build_l2(groups_df)
    links = link_null_rows(df, groups_df, concepts, variants, args.min_tfidf, args.tfidf_margin)
    series_sum, series_ct, series7 = code_series_check(df, groups_df, dsets, variants)
    diag_tok, diag_samp = scope_diagnostics(df)

    df["srvBimSw_candidate"] = df["row_id"].map(lambda r: cand.get(r, ("", ""))[0])
    df["covStatus_candidate"] = df["row_id"].map(lambda r: cand.get(r, ("", ""))[1])
    if args.fill_coverage:
        if cov["decision"] == "supported":
            df["srvBimSw_filled"] = np.where(df.srvBimSw == "", df.srvBimSw_candidate, df.srvBimSw)
            df["covStatus_filled"] = np.where(df.srvBimSw == "", df.covStatus_candidate, df.covStatus)
            print("[coverage] *_filled columns created (originals untouched).")
        else:
            print(f"[coverage] --fill-coverage REFUSED: decision is '{cov['decision']}'.")

    def flat(p):
        return {"pattern": p["pattern"], "brand_tag": p["brand_tag"], "head_text": p["head_text"],
                "ingredients": " / ".join(p["ingredients"]) if p["has_ingredient"] else "",
                "salts": " / ".join(s for s in p["salts"] if s), "strength_key": p["strength_key"],
                "form_key": p["form_key"], "route": p["route"], "pack_key": p["pack_key"],
                "antigens": "+".join(p["antigens"]), "parse_flags": ",".join(p["flags"])}
    rows_out = pd.concat([df.drop(columns=["P"]), pd.DataFrame([flat(p) for p in parsed], index=df.index)], axis=1)
    out = lambda n: os.path.join(args.out, n)  # noqa: E731
    wr = lambda d_, n: d_.to_csv(out(n), index=False, encoding="utf-8-sig")  # noqa: E731
    wr(rows_out, "rows_audited.csv")
    wr(build_out_of_scope_register(rows_out), "out_of_scope_register.csv")
    json.dump(scope_summary(rows_out), open(out("scope_summary.json"), "w", encoding="utf-8"), indent=2, ensure_ascii=False)
    wr(groups_df, "groups_audit.csv")
    wr(groups_df[groups_df.bucket == "B"], "bucketB_review_queue.csv")
    reg_issues = groups_df[groups_df.registry_grade.str.match(r"^(partial|ingredient_naming_differs|conflict_unrelated)", na=False)] \
        if "registry_grade" in groups_df else pd.DataFrame()
    wr(reg_issues, "registry_witness_issues.csv")
    wr(links, "bucketC_link_proposals.csv")
    wr(dsets, "bucketD_cross_code_sets.csv")
    wr(concepts, "l2_concepts.csv")
    wr(variants, "l2_variants.csv")
    wr(series_sum.astype(str), "code_series_summary.csv")
    series_ct.to_csv(out("code_series_crosstab_ws_vs_g.csv"), encoding="utf-8-sig")
    wr(series7, "series7xxxx_merge_candidates.csv")
    wr(diag_tok, "scope_diagnostics_tokens.csv")
    wr(diag_samp, "scope_diagnostics_samples.csv")

    gb = groups_df.bucket.value_counts().to_dict()
    rb = df.bucket.value_counts().to_dict()
    A = groups_df[groups_df.bucket == "A"]
    vcount = A.verification.value_counts().to_dict()
    vrows = A.groupby("verification").rows.sum().to_dict()
    lines = ["# Drug audit report (v2)", f"- input: `{args.tamin}`  rows: **{len(df):,}**", "",
             "## 1. Name length", md_table({k: v for k, v in nl.items() if k in (
                 "max_len", "rows_at_max", "share_at_max", "percentiles", "counts_at_or_above", "interpretation")}),
             "", "## 2. Coverage inheritance test", md_table({k: v for k, v in cov.items() if k != "by_role"}),
             "", "## 3. Scope", md_table(dict(Counter(df.scope))), "", "## 4. Parser patterns", md_table(dict(Counter(p["pattern"] for p in parsed))),
             "", "## 5. Buckets", f"- rows: {rb}", f"- groups: {gb}",
             f"- bucket A verification (groups): {vcount}", f"- bucket A verification (rows): {vrows}",
             f"- A groups cross-checked (>=2 comparable rows): {int(A.get('cross_checked', pd.Series(dtype=bool)).fillna(False).sum())}; singletons: {int(A.singleton.sum())}",
             f"- registry witness over groups: {dict(reg_counter)}" if reg_P is not None else "- registry: not provided",
             "", "### Bucket B composition (internal conflicts only)",
             md_table(dict(Counter(re.sub(r"x\d+", "", t) for r in groups_df[groups_df.bucket == 'B'].reasons
                                   for t in re.findall(r"hard:([^;]*)", r) for t in t.split(",")))),
             "", "## 6. Bucket C proposals",
             md_table(links.groupby(["method", "confidence"]).row_id.nunique().to_dict()) if len(links) else "none",
             "", "## 7. Bucket D / L2",
             f"- L2 concepts: {len(concepts):,}; variants: {len(variants):,}",
             md_table(dsets.groupby("type").size().to_dict()) if len(dsets) else "none",
             "", "## 8. Code series", series_sum.astype(str).to_markdown(index=False) if hasattr(series_sum, "to_markdown") else str(series_sum)]
    open(out("audit_report.md"), "w", encoding="utf-8").write("\n".join(lines))
    print(f"[done] outputs in {args.out}/")
    print("[buckets] rows:", rb, "| groups:", gb)
    print("[A verification] groups:", vcount)
    return df, groups_df, links, dsets, concepts, variants


# ======================================================================================
# 15. Self-test (includes regressions from the real full-run outputs)
# ======================================================================================
TV = {"ROSUVASTATIN", "METFORMIN", "ACETAMINOPHEN", "CAFFEINE", "IBUPROFEN", "WATER", "SITAGLIPTIN", "CETUXIMAB", "AMYL"}
SELFTESTS = [
    ("ROSUVASTATIN (AS CALCIUM) 10 mg TABLET ORAL", dict(pattern="canonical", ingredients=("ROSUVASTATIN",), strength_key="10mg", form_key="TABLET", route="ORAL")),
    ("ROSUVASTATIN (AS CALCIUM) 10 mg TABLET ORAL [AMISTOR]", dict(brand_tag="AMISTOR", strength_key="10mg")),
    ("METFORMIN HYDROCHLORIDE 500 mg TABLET ORAL", dict(ingredients=("METFORMIN",), strength_key="500mg")),
    ("ACETAMINOPHEN / CAFFEINE / IBUPROFEN 325 mg/40 mg/200 mg CAPSULE ORAL", dict(ingredients=("ACETAMINOPHEN", "CAFFEINE", "IBUPROFEN"), strength_key="325mg/40mg/200mg")),
    ("SITAGLIPTIN (AS PHOSPHATE) / METFORMIN HYDROCHLORIDE 50 mg/1000 mg/1 TABLET ORAL", dict(ingredients=("METFORMIN", "SITAGLIPTIN"), strength_key="1000mg/50mg")),
    ("METFORMIN / SITAGLIPTIN 1000 mg/50 mg TABLET ORAL", dict(strength_key="1000mg/50mg")),
    ("IMMUNE GLOBULIN 50 mg/1mL 100 mL INJECTION INTRAVENOUS", dict(strength_key="50mg/1mL", pack_key="100mL", form_key="INJECTION", route="INTRAVENOUS")),
    ("ALBUMIN (HUMAN) 20% 50 mL INJECTION, SOLUTION PARENTERAL", dict(strength_key="20%", pack_key="50mL", form_key="INJECTION")),
    ("ALBUMIN (HUMAN) 0.2/1 50 mL INJECTION, SOLUTION PARENTERAL", dict(strength_key="20%")),
    ("ALBUMIN (HUMAN) 20%/1 50 mL INJECTION, SOLUTION PARENTERAL", dict(strength_key="20%")),
    ("DEXTROSE / ETHANOL 5 %/5 % 1000 mL INJECTION, SOLUTION INTRAVENOUS", dict(ingredients=("DEXTROSE", "ETHANOL"), strength_key="5%/5%", pack_key="1000mL")),
    ("WATER 2 mL INJECTION PARENTERAL", dict(strength_key="", pack_key="2mL", ingredients=("WATER",))),
    ("AMYL NITRITE INHALANT RESPIRATORY 0.3 mL 0.3 mL", dict(pack_key="0.3mL", form_key="INHALANT", route="RESPIRATORY")),
    ("PANTOPRAZOLE (AS SODIUM) 40 mg INJECTION, POWDER, LYOPHILIZED, FOR SOLUTION PARENTERAL [PANTOPRAZOLE NORMOGEN]", dict(ingredients=("PANTOPRAZOLE",), strength_key="40mg", form_key="INJECTION|LYO|POWDER|RECON_SOLN")),
    ("ARASIMET TABLET ORAL 50 mg/500 mg", dict(strength_key="50mg/500mg", form_key="TABLET", route="ORAL", pattern="brand_first")),
    ("UMAN ALBUMIN INJECTION, SOLUTION PARENTERAL 20 % 50 mL", dict(strength_key="20%", pack_key="50mL")),
    ("ALUMINIUM/MAGNESIUM SUSPENSION ORAL 225 mg/200 mg/5 mL 240 mL", dict(strength_key="225mg/200mg/5mL", pack_key="240mL")),
    ("ACETAMINOPHEN SOLUTION/ DROPS ORAL 100 mg/1mL 15 mL", dict(strength_key="100mg/1mL", pack_key="15mL", form_key="SOLUTION|DROPS")),
    ("LIDOCAINE SPRAY TOPICAL 10 mg/1{dose} 20 mL", dict(strength_key="10mg/1dose", pack_key="20mL")),
    ("INFLUVAC TETRA VACCINE INJECTION PARENTERAL 1 {DOSE}", dict(strength_key="", form_key="INJECTION")),
    ("2004 VISIT CEDAR EXTRACT SHAMPOO SOLUTION TOPICAL 400 mL", dict(pack_key="400mL", form_key="SOLUTION")),
    ("EMPAGLIFLOZIN 10 mg TABLET ORAL [EMABET]", dict(form_key="TABLET", ingredients=("EMPAGLIFLOZIN",))),
    ("OMEPRAZOLE 20 mg CAPSULE, DELAYED RELEASE PELLETS ORAL", dict(form_key="CAPSULE|DR")),
    # ---- regressions from the full-run B queue (v1 artefacts) ----
    ("EXTAVIA® POWDER INJ", dict(form_key="INJECTION|POWDER")),
    ("CAELYX INJECTABLE, LIPOSOMAL PARENTERAL 2 mg/1mL 10 mL", dict(form_key="INJECTION|LIPO", route="PARENTERAL", strength_key="2mg/1mL", pack_key="10mL", pattern="brand_first")),
    ("BUDECORT INHALANT RESPIRATORY (INHALATION) 200 ug/1{Puff} 200 {Puff}", dict(strength_key="200mcg/1dose", pack_key="200dose", route="RESPIRATORY")),
    ("SOFT COLD-DAY CAPSULE, LIQUID FILLED ORAL 500 mg/5 mg/10 mg", dict(pattern="brand_first", form_key="CAPSULE", strength_key="500mg/5mg/10mg")),
    ("INTERFERON BETA-1A INJECTION PARENTERAL 1.2e+007 [iU]/0.5mL", dict(strength_key="12000000IU/0.5mL")),
    ("ADULT COLD PREPARATIONS (4-11) 325 mg/2 mg/5 mg CAPSULE ORAL", dict(pattern="class_placeholder", has_ingredient=False)),
    ("TABLET, SOLUBLE ORAL 100 mg", dict(strength_key="100mg")),
    ("NITROUS OXIDE 7 kg GAS RESPIRATORY", dict(form_key="GAS", route="RESPIRATORY", strength_key="", form_base="GAS")),
    ("ACETAMINOPHEN 500 mg ORAL TABLET", dict(form_key="TABLET", route="ORAL", strength_key="500mg")),
]
SCOPE_TESTS = [
    ("(18F) FLUDEOXYGLUCOSE 10 mCi INJECTION PARENTERAL", "radiopharmaceutical"),
    ("2004 VISIT CEDAR EXTRACT SHAMPOO SOLUTION TOPICAL 400 mL", "cosmetic_personal_care"),
    ("100% WHEY PROTEIN CONCENTRATE POWDER ORAL 2 kg", "supplement_food"),
    ("INFLUVAC TETRA VACCINE INJECTION PARENTERAL 1 {DOSE}", "vaccine_biologic"),
    ("METFORMIN HYDROCHLORIDE 500 mg TABLET ORAL", "drug"),
    ("ALBUMIN (HUMAN) 20% 50 mL INJECTION, SOLUTION PARENTERAL", "vaccine_biologic"),
    ("AMINO ACID 10% 500 mL INJECTION, SOLUTION INTRAVENOUS", "drug"),
    ("کیسه کلستومی/ایلئوستومی دو تکه", "device"),
    ("خمیر استومی", "device"),
    ("ABCDEF HERBAL TABLET ORAL", "unverified_product"),
    ("PENICILLIN V (AS POTASSIUM) 500 mg TABLET ORAL [PEN-VK]", "drug"),
    ("AVONEX® 30MCG SYRINGE", "drug"),
    ("REBIF® 44MCG/0.5ML SYRINGE", "drug"),
    ("NITROUS OXIDE 7 kg GAS RESPIRATORY", "drug"),
    ("PHOXILIUM SOLUTION PARENTERAL 5000 mL", "drug"),
    ("BUDESONIDE 0.25 mg/1mL 2 mL SUSPENSION RESPIRATORY [PULMICORT NEBULISER]", "drug"),
    ("TRIAMCINOLONE ACETONIDE 40 mg/1mL 1 mL INJECTION INTRA-ARTICULAR", "drug"),
    ("RNJ CAFFEINE STRIP ORAL 40 mg", "drug"),
]
REGISTRY_CLEAN_TESTS = [
    ("ERBITUX 5 MG/ML VIAL 20 ML CETUXIMAB INJECTION PARENTERAL 5 mg/1mL 20 mL", "CETUXIMAB"),
    ("PULMICORT 400 MCG 100 DOSESBUDESONIDE INHALANT RESPIRATORY (INHALATION) 400 ug/1{dose} 100 {dose}", "BUDESONIDE"),
    ("TEGRETOL 2% BOTTLE 250 ML CARBAMAZEPINE SUSPENSION ORAL 100 mg/5mL 250 mL", "CARBAMAZEPINE"),
    ("ATRIN 1% OPHTHALMIC 10 ML ATROPINE SULFATE SOLUTION/ DROPS OPHTHALMIC 1 %", "ATROPINE"),
    ("THYMOGLOBULINE 25 MG VIALANTITHYMOCYTE IMMUNOGLOBULIN INJECTION, POWDER, LYOPHILIZED, FOR SOLUTION PARENTERAL 25 mg", "ANTITHYMOCYTE IMMUNOGLOBULIN"),
]
GRADE_TESTS = [
    # (consensus ing, strength, form, route) , (registry ing, strength, form, route), expected grade
    (("ALUMINIUM HYDROXIDE / MAGNESIUM HYDROXIDE", "225mg/200mg/5mL", "SUSPENSION", "ORAL"), ("ALUMINIUM / MAGNESIUM", "225mg/200mg/5mL", "SUSPENSION", "ORAL"), "confirmed_fuzzy"),
    (("PROSTAGLANDIN E1 (ALPROSTADIL)", "20mcg", "INJECTION|POWDER|RECON_SOLN", "PARENTERAL"), ("ALPROSTADIL", "20mcg", "INJECTION|LYO|POWDER|RECON_SOLN", "PARENTERAL"), "confirmed"),
    (("IRINOTECAN", "20mg/1mL", "INJECTION|CONC|SOLN", "PARENTERAL"), ("IRINOTECAN HYDROCHIORIDE", "20mg/1mL", "INJECTION", "PARENTERAL"), "confirmed_fuzzy"),
    (("ATROPINE", "1%", "SOLUTION", "OPHTHALMIC"), ("ATROPINE", "1%", "SOLUTION|DROPS", "OPHTHALMIC"), "confirmed"),
    (("SAPROPTERIN", "100mg", "TABLET", "ORAL"), ("SAPROPTERINE", "100mg", "TABLET", "ORAL"), "confirmed"),
    (("ACETAMINOPHEN / CHLORPHENIRAMINE", "160mg/1mg/5mL", "SYRUP", "ORAL"), ("LENALIDOMIDE", "15mg", "CAPSULE", "ORAL"), "conflict_unrelated"),
    (("METFORMIN", "500mg", "TABLET", "ORAL"), ("METFORMIN", "850mg", "TABLET", "ORAL"), "partial(strength)"),
    (("AMINO ACID", "10%", "INJECTION", "INTRAVENOUS"), ("AMINOACID / ELECTROLYTE", "5%", "INJECTION", "INTRAVENOUS"), "conflict_unrelated"),
]


def selftest():
    bad = 0
    for raw, exp in SELFTESTS:
        p = finalise_ingredients(parse_name(raw), TV)
        for k, v in exp.items():
            if p[k] != v:
                bad += 1
                print(f"FAIL parse  {raw}\n      {k}: expected {v!r} got {p[k]!r}")
    for raw, exp in SCOPE_TESTS:
        p = finalise_ingredients(parse_name(raw), {"METFORMIN"})
        cat, conf, why = classify_scope(raw, p, {"METFORMIN"})
        if cat != exp:
            bad += 1
            print(f"FAIL scope {raw}: expected {exp} got {cat} ({why})")
    for raw, exp in REGISTRY_CLEAN_TESTS:
        parts = split_registry_cell(raw)
        toks, _ = strip_brand_prefix(parts[0].split())
        got = " ".join(toks)
        if got != exp:
            bad += 1
            print(f"FAIL registry head {raw[:60]}: expected {exp!r} got {got!r}")
    for (ci, cs, cf, cr), (ri, rs, rf, rr), exp in GRADE_TESTS:
        c, r = p_from_consensus(ci, cs, cf, cr), p_from_consensus(ri, rs, rf, rr)
        got, det = grade_registry(c, r)
        if got != exp:
            bad += 1
            print(f"FAIL grade {ci}|{cs} vs {ri}|{rs}: expected {exp} got {got} ({det})")

    def mk(n, agree):
        rows = []
        for i in range(n):
            g = f"{i:05d}"
            rows += [(g, g, "X", "2", "ok"), (f"c{i}", g, "Y", "2" if agree else "1", "ok"), (f"e{i}", g, "Z", "", "ok")]
        return pd.DataFrame(rows, columns=["wsSrvCode", "gSrvCode", "name", "srvBimSw", "covStatus"]).assign(row_id=lambda d: range(len(d)))
    for n, agree, exp in ((300, True, "supported"), (300, False, "not_supported"), (20, True, "insufficient_evidence")):
        r, cand = coverage_inheritance_test(mk(n, agree))
        if r["decision"] != exp or (exp == "supported" and len(cand) != n):
            bad += 1
            print(f"FAIL coverage n={n} agree={agree}: {r['decision']}")
    # Bucket C candidate-generation regression: route-before-form null row must still match its L2 concept.
    try:
        vocab_t = {"IMMUNE", "GLOBULIN"}
        gname = "IMMUNE GLOBULIN 50 mg/1mL 100 mL INJECTION INTRAVENOUS"
        cname = "IMMUNE GLOBULIN 50 mg/1mL 100 mL INTRAVENOUS INJECTION"
        gp = finalise_ingredients(parse_name(gname), vocab_t)
        cp = finalise_ingredients(parse_name(cname), vocab_t)
        rows_t = pd.DataFrame([
            {"row_id": 0, "wsSrvCode": "C001", "gSrvCode": "", "name": cname, "srvBimSw": "", "scope": "drug", "P": cp},
            {"row_id": 1, "wsSrvCode": "G001", "gSrvCode": "G001", "name": gname, "srvBimSw": "1", "scope": "drug", "P": gp},
        ])
        groups_t = pd.DataFrame([{
            "gSrvCode": "G001", "bucket": "A", "anchor": "yes", "rows": 1, "scope": "drug",
            "consensus_ingredients": " / ".join(gp["ingredients"]),
            "consensus_strength_canon": strength_canon(gp),
            "consensus_form_sig": form_sig(gp, gp["route"]),
            "consensus_route": gp["route"],
        }])
        variants_t = pd.DataFrame([{"gSrvCode": "G001", "l2_id": "L2-SELFTEST", "pack": gp["pack_key"], "role": "canonical"}])
        links_t = link_null_rows(rows_t, groups_t, pd.DataFrame(), variants_t)
        if len(links_t) != 1 or links_t.iloc[0]["method"] != "l2_concept+pack":
            bad += 1
            print("FAIL bucket C candidate generation:", links_t[["method", "confidence", "note"]].to_dict("records"))
    except Exception as e:  # noqa
        bad += 1
        print("FAIL bucket C candidate generation exception:", repr(e))
    assert series_of("73803") == "70000-79999" and series_of("W0629") == "alpha" and series_of("80000") == ">=80000"
    total = len(SELFTESTS) + len(SCOPE_TESTS) + len(REGISTRY_CLEAN_TESTS) + len(GRADE_TESTS) + 3 + 1
    print(f"selftest: all {total} checks passed" if not bad else f"selftest: {bad} FAILED of {total}")
    return bad


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--tamin", help="Tamin drug list (.xlsx/.csv); Persian or English headers auto-mapped.")
    ap.add_argument("--sheet", default=None)
    ap.add_argument("--pdf", help="IRC registry PDF (parsed once; cached as registry_rows.csv).")
    ap.add_argument("--registry-csv", help="Cached registry rows CSV (skips PDF parsing).")
    ap.add_argument("--aliases", help="CSV with columns alias,canonical (extends the built-in ingredient alias map).")
    ap.add_argument("--out", default="audit_out")
    ap.add_argument("--fill-coverage", action="store_true")
    ap.add_argument("--no-self-vocab", action="store_true", help="Do not learn ingredient tokens from the insurer file itself.")
    ap.add_argument("--min-tfidf", type=float, default=0.95)
    ap.add_argument("--tfidf-margin", type=float, default=0.05)
    ap.add_argument("--regrade", help="Existing groups_audit.csv: re-grade the registry witness only (needs --registry-csv/--pdf).")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()
    if args.selftest:
        sys.exit(1 if selftest() else 0)
    if args.regrade:
        os.makedirs(args.out, exist_ok=True)
        load_aliases(args.aliases)
        _, _, reg_P = load_registry(args)
        g = regrade(args.regrade, reg_P)
        g.to_csv(os.path.join(args.out, "groups_regraded.csv"), index=False, encoding="utf-8-sig")
        print("[regrade] v2 registry grades:", g.registry_grade_v2.str.replace(r"\(.*", "", regex=True).value_counts().to_dict())
        return
    if not args.tamin:
        ap.error("--tamin is required (or --selftest / --regrade)")
    run(args)


if __name__ == "__main__":
    main()
