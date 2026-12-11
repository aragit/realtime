"""Deterministic self-referential gSrvCode inheritance for Tamin source rows."""

import logging
import re
import unicodedata
from collections import defaultdict

import pandas as pd

from .text_norm import is_placeholder

LOG = logging.getLogger(__name__)

METHOD_INHERITED = "self_referential_inheritance"
METHOD_AMBIGUOUS = "self_referential_ambiguous"
CONFIDENCE_INHERITED = 0.99
CONFIDENCE_AMBIGUOUS = 0.0
PRECISION_TARGET = 0.99
RESOLUTION_COLUMNS = [
    "resolution_method",
    "resolution_confidence",
    "resolution_source_wsSrvCode",
]


def normalize_name(value):
    """Normalize a drug name for exact self-reference matching."""
    if value is None:
        return ""
    text = unicodedata.normalize("NFKC", str(value))
    text = re.sub(r"\s+", " ", text, flags=re.UNICODE)
    return text.strip().upper()


def _is_empty_code(value):
    if value is None:
        return True
    try:
        if pd.isna(value):
            return True
    except (TypeError, ValueError):
        pass
    return is_placeholder(value)


def _as_code(value):
    if _is_empty_code(value):
        return ""
    code = str(value).strip()
    if re.fullmatch(r"\d+\.0", code):
        code = code[:-2]
    return code


def _summary(out, inherited, ambiguous, untouched, total_empty_before, coverage_unchanged):
    return {
        "inherited": int(inherited),
        "ambiguous": int(ambiguous),
        "untouched": int(untouched),
        "total_empty_before": int(total_empty_before),
        "precision_target": PRECISION_TARGET,
        "coverage_columns_unchanged": bool(coverage_unchanged),
    }


def resolve_self_referential(df: pd.DataFrame, return_summary: bool = False):
    """Inherit a unique gSrvCode from an identical-name child row.

    The pass is intentionally exact and conservative: names are NFKC-normalized,
    whitespace-collapsed, and uppercased, but brackets, strength, form, and route
    remain part of the matching key. Non-empty codes and coverage fields are never
    modified. Running the pass twice produces an identical DataFrame.
    """
    out = df.copy(deep=True)
    for column in RESOLUTION_COLUMNS:
        if column not in out:
            out[column] = pd.Series([None] * len(out), index=out.index, dtype=object)
        else:
            out[column] = out[column].astype(object)

    coverage_cols = [c for c in ("srvBimSw", "covStatus") if c in out.columns]
    coverage_before = out[coverage_cols].copy(deep=True) if coverage_cols else None

    empty_before = out["gSrvCode"].map(_is_empty_code)
    total_empty_before = int(empty_before.sum())

    lookup = defaultdict(lambda: defaultdict(set))
    for row in out.itertuples(index=False):
        code = _as_code(getattr(row, "gSrvCode"))
        if not code:
            continue
        key = normalize_name(getattr(row, "name"))
        if not key:
            continue
        source = _as_code(getattr(row, "wsSrvCode"))
        lookup[key][code].add(source)

    inherited = 0
    ambiguous = 0
    untouched = 0
    for idx in out.index[empty_before]:
        key = normalize_name(out.at[idx, "name"])
        candidates = lookup.get(key, {})
        if len(candidates) == 1:
            code = next(iter(candidates))
            sources = sorted(lookup[key][code])
            out.at[idx, "gSrvCode"] = code
            out.at[idx, "resolution_method"] = METHOD_INHERITED
            out.at[idx, "resolution_confidence"] = CONFIDENCE_INHERITED
            out.at[idx, "resolution_source_wsSrvCode"] = sources[0] if sources else None
            inherited += 1
        elif len(candidates) > 1:
            out.at[idx, "resolution_method"] = METHOD_AMBIGUOUS
            out.at[idx, "resolution_confidence"] = CONFIDENCE_AMBIGUOUS
            out.at[idx, "resolution_source_wsSrvCode"] = None
            ambiguous += 1
        else:
            untouched += 1

    coverage_unchanged = True if coverage_before is None else coverage_before.equals(out[coverage_cols])
    summary = _summary(out, inherited, ambiguous, untouched, total_empty_before, coverage_unchanged)
    LOG.info("self_referential_inheritance %s", summary)
    if return_summary:
        return out, summary
    return out
