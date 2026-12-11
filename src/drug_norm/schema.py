"""Common internal record schema for all normalized drug sources.

Every normalized source row must contain these keys. The ``source`` key
identifies the originating system and drives which identity/identity-mapping
logic applies. All code-like fields are strings; empty values are coerced to
``""`` (empty string), never ``None`` or ``np.nan``.
"""

from __future__ import annotations

from typing import Dict


# ---------------------------------------------------------------------------
# Required keys on every normalized source row
# ---------------------------------------------------------------------------

SOURCE_TAMIN = "tamin"
SOURCE_SAKHAD = "sakhad"

SourceId = str  # one of SOURCE_TAMIN, SOURCE_SAKHAD, or future values

Record = Dict[str, str | dict]

#: Keys that must be present on every record, regardless of source.
REQUIRED_KEYS = frozenset(
    {
        "source",        # "tamin" | "sakhad" | future
        "raw_code",      # billing code, string
        "raw_name",      # drug name
        "parent_code",   # optional, "" if none
        "parent_name",   # optional
        "form_code",     # optional
        "coverage_code", # optional pass-through
        "coverage_status", # optional pass-through
        "extra",         # insurer-only leftovers
    }
)

# ---------------------------------------------------------------------------
# Coercion helper: ensure a dict conforms to the schema. Empty/None → "".
# ---------------------------------------------------------------------------

_empty_guard = frozenset({"", "None", "none", "NA", "N/A", "null", "Nan", "nan"})


def coerce_record(raw: dict) -> Record:
    """Ensure *raw* dict satisfies the common schema.

    - Guarantees all ``REQUIRED_KEYS`` are present.
    - Coerces empty/None/NaN values to ``""``.
    - Casts code-like fields to ``str`` so leading zeros are preserved.
    - Preserves ``extra`` as ``dict``; never stringifies it.
    """
    record: Record = {}
    for key in REQUIRED_KEYS:
        val = raw.get(key, "")
        if key == "extra":
            if val is None:
                val = {}
            elif not isinstance(val, dict):
                val = {}
            record[key] = val
            continue
        if val is None:
            val = ""
        elif isinstance(val, dict):
            val = str(val)
        elif str(val).strip() in _empty_guard:
            val = ""
        else:
            val = str(val)
        record[key] = val
    return record
