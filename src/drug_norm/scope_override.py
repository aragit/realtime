"""Deterministic pre-graph scope overrides.

The rules are applied in this order, first hit wins:

1. registry hit
2. household/cleaning product
3. clinical promote (supplement or device)
4. beauty/cosmetic
5. leave the existing category untouched

No coverage column is read here.
"""

import re

from .constants import BIOLOGIC_RE, RADIO_RE
from .registry_index import find_registry_hit

CATEGORY_PRIORITY = (
    "drug",
    "vaccine_biologic",
    "radiopharmaceutical",
    "device",
    "supplement",
    "cosmetic",
    "food",
    "cleaning_product",
)
_PRIORITY_INDEX = {category: position for position, category in enumerate(CATEGORY_PRIORITY)}

_CATEGORY_ALIASES = {
    "drug": "drug",
    "medicine": "drug",
    "medication": "drug",
    "in_scope_drug": "drug",
    "vaccine_biologic": "vaccine_biologic",
    "vaccine": "vaccine_biologic",
    "biologic": "vaccine_biologic",
    "radiopharmaceutical": "radiopharmaceutical",
    "radio": "radiopharmaceutical",
    "device": "device",
    "medical_device": "device",
    "supplement": "supplement",
    "supplement_food": "supplement",
    "cosmetic": "cosmetic",
    "cosmetic_personal_care": "cosmetic",
    "beauty": "cosmetic",
    "food": "food",
    "cleaning_product": "cleaning_product",
    "household": "cleaning_product",
}

_NAME_KEYS = (
    "name",
    "raw_tamin_name",
    "name_raw",
    "raw_name",
    "drug_name",
    "generic_name",
    "generic_cell",
)
_CATEGORY_KEYS = ("category", "scope", "scope_hint", "existing_category")
_SEARCHABLE_KEYS = ("is_searchable", "searchable")

_HOUSEHOLD_RE = re.compile(
    r"\b(?:SOFTNER|SOFTENER|WASHING\s+CLOTHES|DISHWASHER\s+SALT|LAUNDRY|BLEACH\w*|"
    r"CARPET\s+SHAMPOO)\b",
    re.IGNORECASE,
)
_HOUSEHOLD_BRANDS = ("ANITAL", "SOFTLAN", "ZOTAS", "NATAWEST", "FAKHER SHIMI")
_CLEANER_CONTEXT_RE = re.compile(
    r"\b(?:CLEANER|CLEANING|DETERGENT|DISHWASH\w*|WASH\w*|LAUNDRY|BLEACH\w*|"
    r"POLISH\w*|RINSE|STAIN|AIR\s+FRESHENER|SHAMPOO|SOFTNER|SOFTENER|FABRIC)\b",
    re.IGNORECASE,
)

_CLINICAL_DRUG_PROMOTE_RE = re.compile(r"\bCHLORHEXIDINE\b", re.IGNORECASE)
_DEVICE_PROMOTE_RE = re.compile(
    r"\b(?:OSTOMY|STOMA|COLOSTOMY|ILEOSTOMY|UROSTOMY|TEST\s+STRIP|INSULIN\s+NEEDLE|"
    r"NEEDLE|SYRINGE|MEMBRANEBLUE|SIL[-\s]?5000|DEFLUX|HYALGAN)\b"
    r"|(استومی|نوار\s*تست|سرسوزن|سرنگ|سوزن)",
    re.IGNORECASE,
)
_SUPPLEMENT_PROMOTE_RE = re.compile(
    r"\b(?:PRENATAL|OMEGA|VITAMIN|FOLIC|IRON)\b",
    re.IGNORECASE,
)
_BEAUTY_HOUSEHOLD_GUARD_RE = re.compile(
    r"\b(?:HAIR|SHAMPOO|CREAM|COLOR|FOUNDATION|SOFTNER|SOFTENER|DETERGENT)\b",
    re.IGNORECASE,
)
_BEAUTY_RE = re.compile(
    r"\b(?:HAIR\s+COLOR|FOUNDATION|CONCEALER|MASCARA|LIP\s+GLOSS|PERFUME)\b",
    re.IGNORECASE,
)


def canonical_category(value):
    """Map a category label to the closed canonical vocabulary if possible."""
    if value is None:
        return None
    key = str(value).strip().casefold()
    if not key:
        return None
    return _CATEGORY_ALIASES.get(key, str(value).strip())


def _extract(value, keys):
    if isinstance(value, dict):
        for key in keys:
            if key in value and value[key] is not None and str(value[key]).strip() != "":
                return value[key]
        return None
    for key in keys:
        item = getattr(value, key, None)
        if item is not None and str(item).strip() != "":
            return item
    return None


def _extract_name(value):
    if isinstance(value, str):
        return value
    name = _extract(value, _NAME_KEYS)
    return "" if name is None else str(name)


def _extract_searchable(value):
    raw = _extract(value, _SEARCHABLE_KEYS)
    if raw is None:
        return None
    if isinstance(raw, bool):
        return raw
    return str(raw).strip().casefold() in {"1", "true", "yes", "y", "t"}


def _registry_category(hit, name):
    names = " ".join(str(item) for item in hit.get("names", ())) + " " + str(name)
    if RADIO_RE.search(names):
        return "radiopharmaceutical"
    if BIOLOGIC_RE.search(names):
        return "vaccine_biologic"
    return "drug"


def _is_household(name):
    upper = name.upper()
    if _HOUSEHOLD_RE.search(upper):
        return True
    for brand in _HOUSEHOLD_BRANDS:
        if brand in upper:
            rest = re.sub(re.escape(brand), " ", upper)
            if _CLEANER_CONTEXT_RE.search(rest):
                return True
    return False


def classify_scope(value, category=None, is_searchable=None, index=None):
    """Apply the scope override stack and return an auditable result mapping."""
    name = _extract_name(value)
    existing_category = category if category is not None else _extract(value, _CATEGORY_KEYS)
    existing_searchable = (
        is_searchable if is_searchable is not None else _extract_searchable(value)
    )

    hit = find_registry_hit(name, index=index) if name.strip() else None
    if hit is not None:
        return {
            "category": _registry_category(hit, name),
            "is_searchable": True,
            "reason": "registry_hit",
            "registry_codes": hit.get("codes", ()),
        }

    if name.strip() and _is_household(name):
        return {
            "category": "cleaning_product",
            "is_searchable": False,
            "reason": "household_cleaning",
            "registry_codes": (),
        }

    if name.strip() and _CLINICAL_DRUG_PROMOTE_RE.search(name):
        return {
            "category": "drug",
            "is_searchable": True,
            "reason": "clinical_drug_promote",
            "registry_codes": (),
        }

    if name.strip() and _DEVICE_PROMOTE_RE.search(name):
        return {
            "category": "device",
            "is_searchable": True,
            "reason": "clinical_device_promote",
            "registry_codes": (),
        }

    supplement_tokens = {
        match.group(0).upper() for match in _SUPPLEMENT_PROMOTE_RE.finditer(name)
    }
    supplement_guarded = (
        supplement_tokens
        and supplement_tokens <= {"VITAMIN", "IRON"}
        and _BEAUTY_HOUSEHOLD_GUARD_RE.search(name) is not None
    )
    if name.strip() and supplement_tokens and not supplement_guarded:
        return {
            "category": "supplement",
            "is_searchable": True,
            "reason": "clinical_supplement_promote",
            "registry_codes": (),
        }

    if name.strip() and _BEAUTY_RE.search(name):
        return {
            "category": "cosmetic",
            "is_searchable": False,
            "reason": "beauty_cosmetic",
            "registry_codes": (),
        }

    return {
        "category": canonical_category(existing_category) if existing_category is not None else None,
        "is_searchable": existing_searchable,
        "reason": "unchanged",
        "registry_codes": (),
    }


def resolve_category(categories):
    """Resolve one canonical category from a cluster, using the fixed priority."""
    if categories is None:
        categories = ()
    elif isinstance(categories, str):
        categories = (categories,)
    elif isinstance(categories, dict):
        categories = tuple(categories.values())

    best = None
    best_rank = len(CATEGORY_PRIORITY) + 1
    for value in categories:
        if isinstance(value, dict):
            value = value.get("category")
        if value is None:
            continue
        category = canonical_category(value)
        rank = _PRIORITY_INDEX.get(category)
        if rank is not None and rank < best_rank:
            best = category
            best_rank = rank
    return best


def category_for(value, index=None):
    """Return only the category produced by the override stack."""
    return classify_scope(value, index=index)["category"]


def is_searchable_for(value, index=None):
    """Return only the searchable flag produced by the override stack."""
    return classify_scope(value, index=index)["is_searchable"]


apply_scope_override = classify_scope
override_scope = classify_scope
scope_override = classify_scope


__all__ = [
    "CATEGORY_PRIORITY",
    "apply_scope_override",
    "canonical_category",
    "category_for",
    "classify_scope",
    "is_searchable_for",
    "override_scope",
    "resolve_category",
    "scope_override",
]
