"""Text normalization helpers shared by the audit and EDA code."""

import math
import re
import unicodedata

from .constants import PERSIAN_DIGITS, PLACEHOLDERS


def is_placeholder(x):
    """Return True for null-like or placeholder-like values."""
    if x is None:
        return True
    if isinstance(x, float) and math.isnan(x):
        return True
    return str(x).strip().lower() in PLACEHOLDERS


def norm_fa(s):
    """Unify Arabic/Persian letters and digits; NFKC; strip zero-width chars."""
    if s is None:
        return ""
    s = str(s).translate(PERSIAN_DIGITS)
    s = s.replace("ي", "ی").replace("ك", "ک").replace("\u200c", " ").replace("\u200f", "").replace("\u200e", "")
    s = unicodedata.normalize("NFKC", s)
    return s


def clean_name(raw):
    """Normalize quotes and whitespace in a drug name."""
    s = norm_fa(raw)
    s = s.replace('"', " ").replace("\u201c", " ").replace("\u201d", " ")
    s = re.sub(r"\s+", " ", s).strip()
    return s


def norm_text(s):
    """Lightweight whitespace normalization used by the EDA helpers."""
    s = "" if s is None else str(s)
    s = s.replace("\u200c", " ").replace("\xa0", " ")
    s = re.sub(r"\s+", " ", s).strip()
    return s


def norm_name_for_sig(name):
    """Name-only signature component: upper-case, strip leading code and quantities."""
    s = norm_text(name).upper()
    s = re.sub(r"^\s*\d{2,}\s+", "", s)
    s = re.sub(r"\b\d+(?:[\./,]\d+)?\s*(?:MG/ML|MCG/ML|G/ML|IU/ML|MG|MCG|G|KG|ML|L|IU|%)\b", " ", s)
    s = re.sub(r"\b\d+(?:[\./,]\d+)?\b", " ", s)
    s = re.sub(r"[^A-Z0-9 ]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def fnum(x):
    """Parse a numeric string with optional thousands separators."""
    x = x.replace(",", "")
    v = float(x)
    return int(v) if v == int(v) else round(v, 6)
