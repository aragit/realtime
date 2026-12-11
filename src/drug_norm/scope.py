"""Scope classifier: drug vs cosmetic/supplement/device/radiopharmaceutical."""

import re

from .constants import (
    BIOLOGIC_RE,
    CLINICAL_FORM_ROUTE,
    COSMETIC_RE,
    DEVICE_FA_RE,
    DEVICE_RE,
    RADIO_RE,
    SUPPLEMENT_RE,
)
from .text_norm import clean_name


def classify_scope(raw_name, parsed, vocab):
    """Return (category, confidence, reason) for a parsed row."""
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
        return res(
            "vaccine_biologic",
            "high" if re.search("VACCINE|TOXOID|GLOBULIN|ALBUMIN", U) else "medium",
            f"biologic keyword {bio.group(0)}",
        )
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

# ---------------------------------------------------------------------------
# Explicit out-of-scope reason taxonomy / deterministic classifier
# ---------------------------------------------------------------------------
from functools import lru_cache
from pathlib import Path

from .constants import OUT_OF_SCOPE_CODES, SCOPE_REASON_CODES
from .parser import parse_name, split_ingredients

DATA_DIR = Path(__file__).resolve().parents[2] / "data"

RADIO_INGREDIENT_RE = re.compile(
    r"^(?:18F|68Ga|177Lu|131I|99mTc|225Ac|153Sm|11C|90Y)\b", re.I
)
RADIO_NAME_RE = re.compile(
    r"\b(?:18\s*F|68\s*Ga|177\s*Lu|131\s*I|99m?\s*Tc|225\s*Ac|153\s*Sm|11\s*C|90\s*Y)\b"
    r"|\b(?:MCI|MBQ|GBQ)\b|\(\s*\d+\s*F\s*\)",
    re.I,
)
VACCINE_RE = re.compile(r"\b(VACCINE|IMMUNOGLOBULIN|TOXOID)\b", re.I)
DEVICE_OUT_RE = re.compile(
    r"\b(SYRINGE|CATHETER|DRESSING|BANDAGE|TEST KIT|NEEDLE|GLOVE|OSTOMY|STOMA|"
    r"COLOSTOMY|ILEOSTOMY|UROSTOMY|URINE BAG|FEEDING TUBE|STRIP)\b"
    r"|(قلم|سرنگ|سرسوزن|سوزن|نوار تست|دستگاه|کیسه|استومی|چسب|کاتتر|سوند)",
    re.I,
)
CLEANING_RE = re.compile(
    r"\b(DETERGENT|BLEACH\w*|DISHWASH\w*|LAUNDRY|OVEN CLEANER|SURFACE CLEANER|"
    r"SURFACES?|TEXTILES?|FABRIC SOFTENER|RINSE AID|WASHING LIQUID|WASHING MACHINE|"
    r"HAND ?WASH(?:ING)?(?: (?:LIQUID|POWDER))?|GLASS CLEANER|CARPET|RUGS?|"
    r"MULTI PURPOSE CLEANER|CLEANER|STAIN REMOVER|STAIN PEN|INK|MARKER|GLUE|SPONGE|"
    r"ALCOHOL|ANTISEPTIC|SANITI[ZS]ER|DISINFECT\w*)\b",
    re.I,
)
GENERAL_SOAP_RE = re.compile(r"\bSOAP\b", re.I)
COSMETIC_SOAP_GUARD_RE = re.compile(
    r"BATH\s+SOAP|TOILET|BABY|FACE\s+SOAP|BEAUTY\s+SOAP|COSMETIC\s+SOAP|"
    r"BODY\s+SOAP|HAND\s+SOAP|MOISTUR|CREAM|LOTION",
    re.I,
)
COSMETIC_OUT_RE = re.compile(
    r"\b(?:CREAM|LOTION|SHAMPOO|CONDITIONER|SOAP|TOOTHPASTE|TOOTH PASTE|BATH SOAP|"
    r"FACE MASK|SUNSCREEN|HAND AND FACE|MOISTURIZING|ANTI CRACK|ANTI FRECKLE|"
    r"ANTI ACNE|WHITENING)\b|" + COSMETIC_RE.pattern,
    re.I,
)
SUPPLEMENT_OUT_RE = re.compile(
    r"\b(?:VITAMIN|MINERAL|WHEY|PROTEIN|COLLAGEN|5-HTP|5-MTHF|"
    r"METHYLTETRAHYDROFOLATE|OMEGA|FISH OIL|EVENING PRIMROSE|L-CARNITINE|"
    r"CREATINE|MULTIVITAMINS?|ZINC|MAGNESIUM|CALCIUM|IRON|FOLIC ACID|BIOTIN|"
    r"COENZYME Q10|COQ10|BCAA|AMINO ACIDS?|MASS GAINER|PRE[- ]WORKOUT|PROBIOTIC|"
    r"NUTRITION\w*|DIETARY|PRE[- ]?NATAL|PRENATAL|SOFTGEL|SUPPLEMENTS?|COMPOSITE|"
    r"GLUTAMINE|CITRULLINE|ARGININE|TAURINE|HMB|CLA|OMEGA[- ]?\d*|SELENIUM|"
    r"MELATONIN|LUTEIN|BIOFLAVONOIDS?|BILBERRY|GLUCOSAMINE|CHONDROITIN|MSM|"
    r"HAIR,? SKIN)\b|\bFORMULA\b",
    re.I,
)
FOOD_RE = re.compile(
    r"\b(HONEY|OLIVE OIL|SESAME OIL|INFANT FORMULA|SIMILAC|TEA|HERBAL TEA|JUICE|"
    r"PANIR|CHEESE|DAIRY|CAKE|COOKIE|BISCUIT|CHOCOLATE|ICE CREAM|CANDY|SNACK|"
    r"JAM|SAFFRON|NOODLE|RICE|FLOUR)\b",
    re.I,
)
MEDICINAL_RE = re.compile(r"\b(MEDICINAL|MEDICATED)\b", re.I)
VETERINARY_RE = re.compile(r"\b(VETERINARY|ANIMAL FEED|POULTRY|LIVESTOCK)\b", re.I)
FOOD_GUARD_RE = re.compile(r"\b(INFANT FORMULA|HONEY|OLIVE OIL|SESAME OIL|TEA|JUICE)\b", re.I)
STRONG_COSMETIC_CONTEXT_RE = re.compile(
    r"\b(FACE WASH|CLEANSER|TONER|MICELLAR|SHAMPOO|CONDITIONER|BODY WASH|"
    r"HAIR (?:SERUM|OIL|MASK|COLOR|DYE|SPRAY|TREATMENT)|SOAP|TOOTHPASTE|"
    r"TOOTH PASTE|MOUTHWASH|SUNSCREEN|SCRUB|FACE MASK|MOISTURIZ\w*|"
    r"HAND WASH|SHOWER GEL|BATH|BODY LOTION|BODY CREAM|MASK|SERUM|HYDRATING)\b",
    re.I,
)

COSMETIC_FORMS = {
    "CREAM", "LOTION", "GEL", "PASTE", "BAR", "SOLUTION", "SOAP", "EMULSION",
    "OIL", "SHAMPOO", "POWDER", "MASK", "MOUTHWASH", "SUSPENSION", "STICK",
    "SPRAY", "AEROSOL", "FOAM", "LIQUID", "GUM", "CLEANSER", "OINTMENT",
    "GRANULE", "CONCENTRATE", "SERUM", "WAX", "SOLID",
}
SUPPLEMENT_FORMS = {
    "TABLET", "CAPSULE", "SOFTGEL", "POWDER", "GRANULE", "GRANULES", "SYRUP",
    "SOLUTION", "LIQUID", "EMULSION", "OIL", "STICK", "GEL", "PATCH",
    "SUSPENSION", "DROPS", "SACHET", "BAR", "CONCENTRATE",
}


def _norm_allowlist_text(value):
    text = clean_name(value).upper()
    text = re.sub(r"\([^)]*\)", " ", text)
    return re.sub(r"\s+", " ", text).strip()


@lru_cache(maxsize=1)
def load_drug_exclusions():
    """Load normalized active-drug phrases that block cosmetic/supplement rules."""
    path = DATA_DIR / "known_drug_ingredients.txt"
    if not path.exists():
        return ()
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        value = _norm_allowlist_text(line)
        if value:
            out.append(value)
    return tuple(sorted(set(out)))


@lru_cache(maxsize=1)
def load_rx_combinations():
    """Load normalized prescription-name prefixes that block supplement rules."""
    path = DATA_DIR / "known_rx_combinations.txt"
    if not path.exists():
        return ()
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        value = _norm_allowlist_text(line)
        if value:
            out.append(value)
    return tuple(sorted(set(out)))


def _get(row, key, default=None):
    try:
        return row.get(key, default)
    except AttributeError:
        return getattr(row, key, default)


def _contains_phrase(text, phrase):
    return re.search(r"(?<![A-Z0-9])" + re.escape(phrase) + r"(?![A-Z0-9])", text) is not None


def _parse_context(row, name):
    parsed = _get(row, "parsed")
    if isinstance(parsed, dict):
        p = dict(parsed)
    else:
        p = parse_name(name)
    ingredients = _get(row, "ingredients")
    if not ingredients and isinstance(p.get("ingredients"), (list, tuple)):
        ingredients = p.get("ingredients")
    if not ingredients and p.get("ingredient_text"):
        ingredients = split_ingredients(p["ingredient_text"])[0]
    if not ingredients:
        ingredients = _get(row, "ingredients", ())
    if isinstance(ingredients, str):
        ingredients = tuple(x.strip() for x in re.split(r"\s*/\s*", ingredients) if x.strip())
    ingredient_text = " ".join(str(x) for x in (ingredients or ()))
    if not ingredient_text:
        ingredient_text = str(p.get("ingredient_text") or "")
    form_base = str(_get(row, "form_base") or p.get("form_base") or "").upper()
    form_key = str(_get(row, "form_key") or p.get("form_key") or "").upper()
    if not form_base and form_key:
        form_base = form_key.split("|")[0]
    route = str(_get(row, "route") or p.get("route") or "").upper()
    scope_hint = str(_get(row, "scope") or _get(row, "scope_hint") or "")
    previously = _get(row, "previously_in_quarantine")
    if previously is None:
        previously = str(_get(row, "bucket") or "").upper() == "OUT_OF_SCOPE"
    has_l2 = _get(row, "has_l2_signature")
    if has_l2 is None:
        has_l2 = bool(_get(row, "gSrvCode") or _get(row, "l2_concept_id"))
    return {
        "name": name,
        "parsed": p,
        "ingredients": tuple(ingredients or ()),
        "ingredient_text": ingredient_text,
        "form_base": form_base,
        "form_key": form_key,
        "route": route,
        "scope_hint": scope_hint,
        "previously_in_quarantine": bool(previously),
        "has_l2_signature": bool(has_l2),
    }


def _detail(reason, rule, confidence, evidence):
    return {
        "scope_reason": reason,
        "matched_rule_name": rule,
        "scope_confidence": confidence,
        "example_evidence": evidence,
    }


def classify_out_of_scope_detail(row):
    """Return an auditable classification dict, or None for a plausible drug."""
    raw_name = _get(row, "name")
    if raw_name is None:
        raw_name = _get(row, "name_raw", "")
    name = clean_name(raw_name).upper()
    if not name:
        return None
    ctx = _parse_context(row, name)
    ingredient_blob = " ".join(ctx["ingredients"]).upper()
    search_blob = f"{name} {ingredient_blob}".strip()
    form = ctx["form_base"]

    strong_cosmetic_context = bool(STRONG_COSMETIC_CONTEXT_RE.search(name))
    exclusions = load_drug_exclusions()
    if not strong_cosmetic_context and any(
        _contains_phrase(name, phrase) or _contains_phrase(ingredient_blob, phrase)
        for phrase in exclusions
    ):
        return None
    if any(_contains_phrase(name, phrase) for phrase in load_rx_combinations()):
        return None

    m = RADIO_INGREDIENT_RE.search(ingredient_blob)
    if not m:
        m = RADIO_NAME_RE.search(name)
    if m:
        return _detail("radiopharmaceutical", "R1_radiopharmaceutical", 0.98, m.group(0))

    m = VACCINE_RE.search(ingredient_blob) or VACCINE_RE.search(name)
    if m and (form in {"INJECTION", "SUSPENSION"} or re.search(r"\b(INJECTION|SUSPENSION)\b", name)):
        if not ctx["has_l2_signature"]:
            return _detail("vaccine_biologic", "R2_vaccine_biologic", 0.98, m.group(0))

    m = DEVICE_OUT_RE.search(name)
    if m:
        return _detail("device", "R3_device", 0.98, m.group(0))

    m = CLEANING_RE.search(name)
    if m:
        return _detail("cleaning_product", "R4_cleaning_product", 0.98, m.group(0))
    if GENERAL_SOAP_RE.search(name) and not COSMETIC_SOAP_GUARD_RE.search(name):
        return _detail("cleaning_product", "R4_cleaning_product", 0.98, "SOAP")

    m = COSMETIC_OUT_RE.search(name)
    if m and (not form or form in COSMETIC_FORMS or ctx["scope_hint"] == "cosmetic_personal_care"):
        return _detail("cosmetic", "R5_cosmetic", 0.90, m.group(0))

    m = SUPPLEMENT_OUT_RE.search(search_blob)
    food_guard = bool(FOOD_GUARD_RE.search(name)) and not MEDICINAL_RE.search(name)
    if m and not food_guard and (
        not form or form in SUPPLEMENT_FORMS or ctx["scope_hint"] == "supplement_food"
    ):
        return _detail("supplement", "R6_supplement", 0.90, m.group(0))

    m = FOOD_RE.search(name)
    if m and not MEDICINAL_RE.search(name):
        return _detail("food", "R7_food", 0.98, m.group(0))

    m = VETERINARY_RE.search(name)
    if m:
        return _detail("veterinary", "R8_veterinary", 0.98, m.group(0))

    if ctx["previously_in_quarantine"] and not ctx["has_l2_signature"]:
        return _detail(
            "unknown_non_drug",
            "R9_unknown_non_drug",
            0.50,
            "quarantine fallback; no L2 signature",
        )
    return None


def classify_out_of_scope(row):
    """Return (scope_reason, matched_rule_name, confidence), or None for a drug."""
    detail = classify_out_of_scope_detail(row)
    if detail is None:
        return None
    return detail["scope_reason"], detail["matched_rule_name"], detail["scope_confidence"]


def assert_scope_reason_closed(reason):
    """Raise ValueError if a reason code is outside the closed taxonomy."""
    if reason is not None and reason not in OUT_OF_SCOPE_CODES:
        raise ValueError(f"scope reason outside SCOPE_REASON_CODES: {reason}")
    return reason


def reason_label(reason):
    """Human label for a scope reason code."""
    return SCOPE_REASON_CODES.get(reason, {}).get("human_label", "")


def classify_scope_rows(names, parsed_rows, scopes):
    """Run the out-of-scope classifier for aligned name/parsed/scope sequences."""
    details = []
    for name, parsed, scope in zip(names, parsed_rows, scopes):
        details.append(classify_out_of_scope_detail({
            "name": name,
            "parsed": parsed,
            "scope": scope,
        }))
    return details


def apply_scope_disposition(df, details):
    """Attach terminal disposition columns using bucket + classifier evidence."""
    dispositions, reasons, rules, confs, evidence = [], [], [], [], []
    for detail, bucket in zip(details, df["bucket"].fillna("").astype(str)):
        if bucket == "OUT_OF_SCOPE":
            if detail is None:
                detail = _detail(
                    "unknown_non_drug",
                    "R9_unknown_non_drug",
                    0.50,
                    "quarantine fallback; no L2 signature",
                )
            disposition = "out_of_scope"
        elif bucket == "A":
            disposition = "in_scope_drug"
            detail = None
        else:
            disposition = "needs_review"
            detail = None
        dispositions.append(disposition)
        reasons.append(detail["scope_reason"] if detail else None)
        rules.append(detail["matched_rule_name"] if detail else None)
        confs.append(detail["scope_confidence"] if detail else None)
        evidence.append(detail["example_evidence"] if detail else None)
    df["scope_disposition"] = dispositions
    df["scope_reason"] = reasons
    df["scope_matched_rule_name"] = rules
    df["scope_confidence"] = confs
    df["scope_example_evidence"] = evidence
    return df


def build_out_of_scope_register(df):
    """Build the auditable out-of-scope register from an audited row frame."""
    mask = df["scope_disposition"].eq("out_of_scope")
    cols = {
        "row_id": "row_id",
        "wsSrvCode": "wsSrvCode",
        "gSrvCode": "gSrvCode",
        "name": "name",
        "scope_reason": "scope_reason",
        "matched_rule_name": "scope_matched_rule_name",
        "scope_confidence": "scope_confidence",
        "example_evidence": "scope_example_evidence",
    }
    return df.loc[mask, list(cols.values())].rename(columns={v: k for k, v in cols.items()})


def confidence_bucket(value):
    """Bucket a confidence value for QA reporting."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return "unknown"
    if v >= 0.9:
        return "0.9-1.0"
    if v >= 0.5:
        return "0.5-0.9"
    return "<0.5"


def scope_summary(df):
    """Summarize out-of-scope dispositions, reasons, confidence and unknown ratio."""
    out = df[df["scope_disposition"].eq("out_of_scope")]
    by_reason = {code: int((out["scope_reason"] == code).sum()) for code in sorted(OUT_OF_SCOPE_CODES)}
    by_conf = {"0.9-1.0": 0, "0.5-0.9": 0, "<0.5": 0, "unknown": 0}
    for value in out["scope_confidence"]:
        by_conf[confidence_bucket(value)] += 1
    total = int(len(out))
    unknown = int(by_reason.get("unknown_non_drug", 0))
    return {
        "total": total,
        "by_reason": by_reason,
        "by_confidence_bucket": by_conf,
        "unknown_non_drug_ratio": (unknown / total) if total else 0.0,
    }
