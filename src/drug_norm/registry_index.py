"""Iranian registry (26.pdf) index and hard pre-graph code gates.

The registry's ``کد ژنریک`` column is the clinical concept.  This module builds
a ``generic_code -> rows`` index from the PDF and exposes the hard invariant that
two rows from different registry codes must never be merged, regardless of the
match method (including W4 and W5).
"""

import re
from collections import defaultdict
from functools import lru_cache
from pathlib import Path

from .name_key import normalized_name

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_PDF = ROOT / "26.pdf"
CACHE_CSV = ROOT / ".cache" / "registry_26_rows.csv"

CODE_KEYS = ("generic_code", "gSrvCode", "g_srv_code", "registry_code", "code")
NAME_KEYS = (
    "generic_name",
    "generic_cell",
    "name",
    "raw_name",
    "raw_tamin_name",
    "name_raw",
    "drug_name",
    "نام ژنریک",
)

_INGREDIENT_TOKEN_RE = re.compile(r"[A-Z][A-Z0-9\-]{5,}")
_INGREDIENT_STOP = frozenset(
    {
        "TABLET", "TABLETS", "CAPSULE", "CAPSULES", "SOLUTION", "SUSPENSION",
        "INJECTION", "INJECTABLE", "INFUSION", "POWDER", "GRANULE", "GRANULES",
        "TOPICAL", "ORAL", "PARENTERAL", "INTRAVENOUS", "INTRAMUSCULAR",
        "SUBCUTANEOUS", "OPHTHALMIC", "NASAL", "RECTAL", "VAGINAL", "DENTAL",
        "EXTENDED", "RELEASE", "DELAYED", "SUSTAINED", "CONTROLLED", "PROLONGED",
        "DISINTEGRATING", "DISPERSIBLE", "EFFERVESCENT", "LYOPHILIZED",
        "LYOPHILISED", "CHEWABLE", "COATED", "FILM", "PREFILLED", "SYRINGE",
        "MOUTHWASH", "SHAMPOO", "CREAM", "LOTION", "OINTMENT", "GEL", "DROPS",
        "MILLILITER", "MILLILITRE", "MILLIGRAM", "GRAM", "CONCENTRATE",
        "SODIUM", "POTASSIUM", "CALCIUM", "MAGNESIUM", "CHLORIDE", "SULFATE",
        "SULPHATE", "HYDROCHLORIDE", "PHOSPHATE", "ACETATE", "CITRATE",
        "VITAMIN", "WATER", "ALCOHOL", "SILICONE", "PETROLEUM",
    }
)


def normalize_code(value):
    """Return a code as a stripped string; never coerce through ``int``."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return str(value)
    text = str(value).strip()
    if text.endswith(".0") and text[:-2].isdigit():
        text = text[:-2]
    return text


def _value(row, keys):
    if isinstance(row, dict):
        for key in keys:
            if key in row and row[key] is not None and str(row[key]).strip() != "":
                return row[key]
        return None
    for key in keys:
        value = getattr(row, key, None)
        if value is not None and str(value).strip() != "":
            return value
    return None


def _row_name(row):
    if row is None:
        return ""
    if isinstance(row, str):
        return row
    value = _value(row, NAME_KEYS)
    return "" if value is None else str(value)


def _row_code(row):
    if row is None or isinstance(row, str):
        return ""
    value = _value(row, CODE_KEYS)
    return normalize_code(value)


def _row_record(row):
    code = _row_code(row)
    name = _row_name(row)
    brand = _value(row, ("brand", "brand_cell", "brand_name")) or ""
    irc = _value(row, ("irc", "IRC")) or ""
    page = _value(row, ("page",)) or ""
    quality = _value(row, ("quality",)) or ""
    return {
        "generic_code": code,
        "generic_name": str(name).strip(),
        "brand": str(brand).strip(),
        "irc": normalize_code(irc),
        "page": page,
        "quality": str(quality),
    }


def build_registry_index(rows):
    """Build ``generic_code -> tuple(rows)`` from an iterable of row mappings."""
    grouped = defaultdict(list)
    for row in rows:
        record = _row_record(row)
        if not record["generic_code"]:
            continue
        grouped[record["generic_code"]].append(record)
    return {
        code: tuple(sorted(grouped[code], key=lambda r: (str(r["page"]), r["irc"], r["generic_name"])))
        for code in sorted(grouped)
    }


def _cache_is_fresh(cache_path, pdf_path):
    try:
        return cache_path.exists() and cache_path.stat().st_mtime >= pdf_path.stat().st_mtime
    except OSError:
        return False


def _load_pdf_rows(pdf_path):
    from .registry import build_registry_from_pdf

    cache_path = CACHE_CSV
    try:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
    except OSError:
        cache_path = None

    if cache_path is not None and not _cache_is_fresh(cache_path, pdf_path):
        try:
            if cache_path.exists():
                cache_path.unlink()
        except OSError:
            cache_path = None

    frame = build_registry_from_pdf(
        str(pdf_path),
        cache_csv=str(cache_path) if cache_path is not None else None,
    )
    return frame.to_dict("records")


@lru_cache(maxsize=4)
def _load_index(pdf_path_str):
    pdf_path = Path(pdf_path_str)
    rows = _load_pdf_rows(pdf_path)
    return build_registry_index(rows)


def load_registry_index(pdf_path=None):
    """Return the registry index, loading ``26.pdf`` with pdfplumber if needed."""
    path = Path(pdf_path) if pdf_path is not None else DEFAULT_PDF
    return _load_index(str(path.resolve()))


def _ensure_index(index):
    if index is None:
        return load_registry_index()
    if isinstance(index, dict):
        if all(isinstance(v, (tuple, list)) for v in index.values()):
            return index
        # A name -> code mapping is also accepted for compact test fixtures.
        if all(isinstance(v, str) for v in index.values()):
            rebuilt = defaultdict(list)
            for name, code in index.items():
                rebuilt[normalize_code(code)].append(
                    {"generic_code": normalize_code(code), "generic_name": str(name)}
                )
            return {code: tuple(rows) for code, rows in rebuilt.items()}
    return build_registry_index(index)


@lru_cache(maxsize=4)
def _name_lookup_cached(index_id):
    index = _INDEX_CACHE[index_id]
    lookup = defaultdict(set)
    for code, rows in index.items():
        for row in rows:
            key = normalized_name(row.get("generic_name", ""))
            if key:
                lookup[key].add(code)
    return {key: frozenset(codes) for key, codes in lookup.items()}


_INDEX_CACHE = {}


def _name_lookup(index):
    marker = id(index)
    _INDEX_CACHE[marker] = index
    return _name_lookup_cached(marker)


def _codes_for(value, index):
    if value is None:
        return frozenset()
    if isinstance(value, dict) or not isinstance(value, str):
        explicit_code = _row_code(value)
        if explicit_code and explicit_code in index:
            return frozenset({explicit_code})
        value = _row_name(value)
    text = str(value)
    candidate = normalize_code(text)
    if candidate and candidate in index:
        return frozenset({candidate})
    return _name_lookup(index).get(normalized_name(text), frozenset())


def match_generic_code(value, index=None):
    """Return a unique registry code for a name/row, or ``None`` if unmatched."""
    index = _ensure_index(index)
    codes = _codes_for(value, index)
    if len(codes) == 1:
        return next(iter(codes))
    return None


def same_registry_code(a, b, index=None):
    """True if both sides map to the same code, False if different, None if unmatched."""
    index = _ensure_index(index)
    codes_a = _codes_for(a, index)
    codes_b = _codes_for(b, index)
    if not codes_a or not codes_b:
        return None
    return codes_a == codes_b


def merge_allowed(a, b, method="", index=None):
    """Registry hard gate: different matched codes are never mergeable."""
    same = same_registry_code(a, b, index=index)
    if same is None:
        return True
    return bool(same)


def _ingredient_tokens(text):
    return {
        token
        for token in _INGREDIENT_TOKEN_RE.findall(str(text).upper())
        if token not in _INGREDIENT_STOP
    }


@lru_cache(maxsize=4)
def _token_rows_cached(index_id):
    index = _INDEX_CACHE[index_id]
    token_rows = defaultdict(list)
    for code, rows in index.items():
        for row in rows:
            for token in _ingredient_tokens(row.get("generic_name", "")):
                token_rows[token].append((code, row))
    return {
        token: tuple(items)
        for token, items in token_rows.items()
    }


def _token_rows(index):
    marker = id(index)
    _INDEX_CACHE[marker] = index
    return _token_rows_cached(marker)


@lru_cache(maxsize=4)
def _registry_tokens_cached(index_id):
    return frozenset(_token_rows_cached(index_id))


def _registry_tokens(index):
    marker = id(index)
    _INDEX_CACHE[marker] = index
    return _registry_tokens_cached(marker)


def find_registry_hit(value, index=None, allow_ingredient=True):
    """Return a registry-hit record for a name/row, or ``None``.

    Exact normalized generic-name matches win.  For scope only, a distinctive
    ingredient token present in the registry is accepted as a hit; this lets a
    product such as chlorhexidine mouthwash inherit registry drug scope even
    when the exact pack/form string is not listed.
    """
    index = _ensure_index(index)
    codes = _codes_for(value, index)
    exact = bool(codes)
    rows = tuple(
        row for code in sorted(codes) for row in index.get(code, ())
    )
    if not exact and allow_ingredient:
        query_tokens = _ingredient_tokens(_row_name(value))
        matched_tokens = query_tokens & set(_registry_tokens(index))
        if matched_tokens:
            token = sorted(matched_tokens)[0]
            token_rows = _token_rows(index).get(token, ())
            rows = tuple(row for _code, row in token_rows)
            codes = frozenset(code for code, _row in token_rows)
            exact = False
    if not rows:
        return None
    return {
        "codes": tuple(sorted(codes)),
        "rows": rows,
        "names": tuple(row.get("generic_name", "") for row in rows),
        "exact": exact,
    }


__all__ = [
    "build_registry_index",
    "find_registry_hit",
    "load_registry_index",
    "match_generic_code",
    "merge_allowed",
    "normalize_code",
    "same_registry_code",
]
