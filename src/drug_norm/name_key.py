"""Deterministic name keys and dosage-form qualifiers for pre-graph gating.

This module is intentionally self-contained: it does not read any table or
coverage column.  Its only inputs are the raw name strings it is given.
"""

import re
import unicodedata

# Canonical unit spellings.  Inputs are matched case-insensitively.
_UNIT_ALIASES = {
    "g": "g",
    "gm": "g",
    "mg": "mg",
    "ml": "ml",
    "ug": "mcg",
    "µg": "mcg",
    "μg": "mcg",
    "mcg": "mcg",
}

_UNIT_PATTERN = r"µg|μg|ug|mcg|mg|ml|gm|g"
_ATTACHED_UNIT_RE = re.compile(
    rf"(?<![a-z0-9])(\d+(?:[.,]\d+)?)\s*({_UNIT_PATTERN})(?![a-z0-9])",
    re.IGNORECASE,
)
_STANDALONE_UNIT_RE = re.compile(
    rf"(?<![a-z0-9])({_UNIT_PATTERN})(?![a-z0-9])",
    re.IGNORECASE,
)

_ODT_RE = re.compile(r"\b(?:ORALLY\s+DISINTEGRATING|DISPERSIBLE)\b", re.IGNORECASE)
_ER_RE = re.compile(
    r"\b(?:EXTENDED[-\s]+RELEASE|SUSTAINED[-\s]+RELEASE|CONTROLLED[-\s]+RELEASE|"
    r"PROLONGED[-\s]+RELEASE|SLOW[-\s]+RELEASE)\b|\b(?:ER|XR|SR)\b",
    re.IGNORECASE,
)
_DR_RE = re.compile(
    r"\b(?:DELAYED[-\s]+RELEASE|ENTERIC(?:[-\s]+COATED)?)\b|\bDR\b",
    re.IGNORECASE,
)
_CHEW_RE = re.compile(r"\b(?:CHEWABLE|CHEWING\s+GUM)\b|\bCHEW\b", re.IGNORECASE)
_EFFERV_RE = re.compile(r"\bEFFERVESCENT\b", re.IGNORECASE)
_LYO_RE = re.compile(r"\b(?:LYOPHILIZED|LYOPHILISED|FREEZE[-\s]+DRIED)\b", re.IGNORECASE)
_RECON_SUSP_RE = re.compile(
    r"\b(?:FOR|TO\s+MAKE)\s+(?:AN?\s+)?(?:ORAL\s+)?SUSPENSION\b|"
    r"\bDRY\s+POWDER\s+FOR\s+SUSPENSION\b|"
    r"\bRECONSTITUTED\s+SUSPENSION\b",
    re.IGNORECASE,
)
_RECON_SOLN_RE = re.compile(
    r"\b(?:FOR|TO\s+MAKE)\s+(?:AN?\s+)?(?:ORAL\s+|INJECTABLE\s+)?SOLUTION\b|"
    r"\bDRY\s+POWDER\s+FOR\s+SOLUTION\b|"
    r"\bRECONSTITUTED\s+SOLUTION\b",
    re.IGNORECASE,
)


def _canonical_unit(match):
    number, unit = match.group(1), match.group(2)
    canonical = _UNIT_ALIASES.get(unit.casefold(), unit.casefold())
    return f"{number} {canonical}"


def _normalize_units(text):
    """Canonicalize unit tokens while preserving numbers and brackets."""
    text = _ATTACHED_UNIT_RE.sub(_canonical_unit, text)
    text = _STANDALONE_UNIT_RE.sub(
        lambda m: _UNIT_ALIASES.get(m.group(1).casefold(), m.group(1).casefold()),
        text,
    )
    return text


def normalized_name(raw):
    """Return the deterministic comparison key for a raw name.

    Whitespace is collapsed, the text is case-folded, and mass/volume unit
    tokens are canonicalized.  Bracketed brand hints such as ``[NIXAMOL]``
    are deliberately retained.
    """
    if raw is None:
        return ""
    text = unicodedata.normalize("NFKC", str(raw))
    text = text.replace("\u200c", " ").replace("\xa0", " ")
    text = re.sub(r"\s+", " ", text).strip().casefold()
    return _normalize_units(text)


def form_qualifiers(raw):
    """Return the set of release/reconstitution qualifiers in a raw name."""
    if raw is None:
        return frozenset()
    text = unicodedata.normalize("NFKC", str(raw))
    text = re.sub(r"\s+", " ", text).strip()

    qualifiers = set()
    if _ODT_RE.search(text):
        qualifiers.add("ODT")
    if _ER_RE.search(text):
        qualifiers.add("ER")
    if _DR_RE.search(text):
        qualifiers.add("DR")
    if _CHEW_RE.search(text):
        qualifiers.add("CHEW")
    if _EFFERV_RE.search(text):
        qualifiers.add("EFFERV")
    if _LYO_RE.search(text):
        qualifiers.add("LYO")
    if _RECON_SUSP_RE.search(text):
        qualifiers.add("RECON_SUSP")
    if _RECON_SOLN_RE.search(text):
        qualifiers.add("RECON_SOLN")
    return frozenset(qualifiers)


__all__ = ["form_qualifiers", "normalized_name"]
