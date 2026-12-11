"""Deterministic Sakhad identity and ``out_v4_sakhad`` emitter.

This module is additive: it never touches the Tamin ``out_v4`` contract or the
Tamin identity rules.  It consumes the Phase-1 Sakhad adapter records, groups
them with the ``parent_then_name`` identity key, applies the existing scope
classifier plus a small Sakhad tag pack, and writes the Sakhad deliverables.

Coverage columns are pass-through only.  They are never read by
:func:`sakhad_identity_key`.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from functools import lru_cache
from pathlib import Path

import pandas as pd

from .adapters import sakhad as sakhad_adapter
from .name_key import form_qualifiers, normalized_name
from .parser import parse_name
from .scope import classify_out_of_scope_detail
from .scope_override import classify_scope, resolve_category

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SAKHAD = ROOT / "Sakhad-drugs.xlsx"
DEFAULT_OUT_DIR = ROOT / "out_v4_sakhad"

IDENTITY_MODE = "parent_then_name"
CANONICAL_PREFIX = "S4_"
PARENT_CONCEPT_PREFIX = "P4S_"

_SEARCHABLE_CATEGORIES = {
    "drug",
    "supplement",
    "device",
    "radiopharmaceutical",
    "vaccine_biologic",
}
_NONCLINICAL_CATEGORIES = {"cleaning_product", "food", "cosmetic"}

_REASON_TO_CATEGORY = {
    "supplement": "supplement",
    "cosmetic": "cosmetic",
    "device": "device",
    "cleaning_product": "cleaning_product",
    "food": "food",
    "radiopharmaceutical": "radiopharmaceutical",
    "vaccine_biologic": "vaccine_biologic",
    "veterinary": "veterinary",
    "unknown_non_drug": "unknown_non_drug",
}

# Sakhad-specific tag pack (Persian labels are matched as plain substrings).
_SUPPLEMENT_TAG_RE = re.compile(r"SUPPLEMENT|مكمل|مکمل", re.IGNORECASE)
_HERBAL_TAG_RE = re.compile(r"گياهي|گیاهی|طبيعي|طبیعی|HERBAL", re.IGNORECASE)
_SUPPLIES_TAG_RE = re.compile(r"ملزومات", re.IGNORECASE)


@lru_cache(maxsize=None)
def _parsed(name):
    return parse_name(str(name))


@lru_cache(maxsize=None)
def _form_qualifiers(name):
    return frozenset(form_qualifiers(str(name)))


def strength_bucket(raw_name):
    """Best-effort strength bucket; empty string when unknown."""
    if not raw_name:
        return ""
    try:
        return _parsed(raw_name).get("strength_key", "") or ""
    except Exception:  # pragma: no cover - defensive, parser is deterministic
        return ""


def sakhad_identity_key(record):
    """Return the deterministic Sakhad identity key for one adapter record.

    Rules (coverage is deliberately *not* an input):

    * parent present and different from raw code ->
      ``("parent", parent_code, frozenset(form_qualifiers), strength_bucket)``
    * self-parent or blank parent ->
      ``("name", normalized_name, frozenset(form_qualifiers), strength_bucket)``
    """
    raw_code = str(record.get("raw_code", "") or "").strip()
    parent_code = str(record.get("parent_code", "") or "").strip()
    raw_name = str(record.get("raw_name", "") or "")
    qualifiers = _form_qualifiers(raw_name)
    bucket = strength_bucket(raw_name)
    if parent_code and parent_code != raw_code:
        return ("parent", parent_code, qualifiers, bucket)
    return ("name", normalized_name(raw_name), qualifiers, bucket)


def _key_sort(key):
    kind, value, qualifiers, bucket = key
    return (kind, value, tuple(sorted(qualifiers)), bucket)


@lru_cache(maxsize=None)
def _classify_sakhad_scope(raw_name):
    """Return ``(category, is_searchable, reason)`` for one Sakhad raw name.

    Rule order is deterministic:

    1. existing out-of-scope classifier (radiopharm, vaccine, device,
       cleaning, cosmetic, supplement, food, veterinary)
    2. Sakhad ``ملزومات`` tag -> device-like
    3. Sakhad ``SUPPLEMENT`` / ``مكمل`` tags -> supplement unless a clear
       non-supplement conflict was found in step 1
    4. Sakhad herbal tags (``گياهي`` / ``گیاهی`` / ``طبيعي`` / ``طبیعی``) ->
       supplement unless a clear non-supplement conflict was found
    5. otherwise the existing classifier's category (``drug`` when plausibly
       clinical)
    """
    name = str(raw_name or "")
    # Run the existing override stack without the registry so Sakhad identity
    # stays self-contained (no PDF/network dependency).  Household/beauty and
    # clinical promotions are reused verbatim.
    override = classify_scope({"name": name}, index={})
    if override["reason"] != "unchanged":
        base_category = override["category"]
        base_reason = override["reason"]
    else:
        detail = classify_out_of_scope_detail({"name": name})
        base_reason = detail["scope_reason"] if detail else "plausible_drug"
        base_category = _REASON_TO_CATEGORY.get(base_reason, "drug")

    if _SUPPLIES_TAG_RE.search(name):
        return "device", True, "sakhad_tag_supplies"

    if _SUPPLEMENT_TAG_RE.search(name) or _HERBAL_TAG_RE.search(name):
        if base_category not in _NONCLINICAL_CATEGORIES and base_category not in {
            "radiopharmaceutical",
            "vaccine_biologic",
            "device",
            "veterinary",
        }:
            return "supplement", True, "sakhad_tag_supplement"

    searchable = base_category in _SEARCHABLE_CATEGORIES
    return base_category, searchable, base_reason


def _preferred_name(members):
    """Deterministic preferred-name election.

    Non-empty ``parent_name`` clinical text wins, then the most frequent raw
    name, with lexical order as the final tie-breaker.
    """
    parent_names = [
        member["parent_name"].strip()
        for member in members
        if member["parent_name"].strip()
    ]
    if parent_names:
        counts = Counter(parent_names)
        return sorted(
            counts.items(), key=lambda item: (-item[1], item[0].casefold(), item[0])
        )[0][0]
    counts = Counter(
        member["raw_name"].strip()
        for member in members
        if member["raw_name"].strip()
    )
    if not counts:
        return ""
    return sorted(
        counts.items(), key=lambda item: (-item[1], item[0].casefold(), item[0])
    )[0][0]


def _representative(members):
    return sorted(
        members,
        key=lambda member: (
            member["drug_code"],
            member["raw_name"].casefold(),
            member["raw_name"],
        ),
    )[0]


def _canonical_reason(members):
    reasons = [member["scope_reason"] for member in members if member["scope_reason"]]
    for reason in sorted(set(reasons)):
        if reason != "plausible_drug":
            return reason
    return reasons[0] if reasons else "not_searchable"


def build_sakhad_frames(records):
    """Group adapter records and build the Sakhad deliverable frames.

    Returns a dict with ``mapping``, ``master``, ``variant``, ``oos`` and a
    ``metrics`` mapping.  Raises ``ValueError`` on duplicate source codes.
    """
    prepared = []
    seen_codes = set()
    for record in records:
        drug_code = str(record.get("raw_code", "") or "").strip()
        if not drug_code:
            raise ValueError("Sakhad record with empty raw_code")
        if drug_code in seen_codes:
            raise ValueError(f"duplicate Sakhad drug_code: {drug_code}")
        seen_codes.add(drug_code)

        raw_name = str(record.get("raw_name", "") or "")
        parent_code = str(record.get("parent_code", "") or "").strip()
        parent_name = str(record.get("parent_name", "") or "")
        category, searchable, reason = _classify_sakhad_scope(raw_name)
        key = sakhad_identity_key(record)
        prepared.append({
            "drug_code": drug_code,
            "raw_name": raw_name,
            "parent_code": parent_code,
            "parent_name": parent_name,
            "coverage_code": str(record.get("coverage_code", "") or ""),
            "coverage_status": str(record.get("coverage_status", "") or ""),
            "form_qualifiers": _form_qualifiers(raw_name),
            "strength_bucket": key[3],
            "identity_key": key,
            "scope_category": category,
            "scope_searchable": bool(searchable),
            "scope_reason": reason,
            "is_self_parent": bool(parent_code and parent_code == drug_code),
            "is_blank_parent": not bool(parent_code),
        })

    groups = defaultdict(list)
    for row in prepared:
        groups[row["identity_key"]].append(row)

    ordered_keys = sorted(
        groups,
        key=lambda key: (
            min(member["drug_code"] for member in groups[key]),
            _key_sort(key),
        ),
    )

    canonical_rows = {}
    for position, key in enumerate(ordered_keys, start=1):
        canonical_id = f"{CANONICAL_PREFIX}{position:06d}"
        members = groups[key]
        category = resolve_category([member["scope_category"] for member in members])
        if not category:
            category = "unknown_non_drug"
        searchable = all(member["scope_searchable"] for member in members)
        searchable = searchable and category in _SEARCHABLE_CATEGORIES
        if category in _NONCLINICAL_CATEGORIES:
            searchable = False
        canonical_rows[canonical_id] = {
            "identity_key": key,
            "members": members,
            "category": category,
            "is_searchable": bool(searchable),
            "reason": _canonical_reason(members),
        }
        for member in members:
            member["canonical_id"] = canonical_id
            member["category"] = category
            member["is_searchable"] = bool(searchable)

    parent_codes = {}
    for canonical_id, data in canonical_rows.items():
        codes = {
            member["parent_code"]
            for member in data["members"]
            if member["parent_code"]
        }
        parent_codes[canonical_id] = next(iter(codes)) if len(codes) == 1 else ""

    family_members = defaultdict(list)
    for canonical_id, code in parent_codes.items():
        if code:
            family_members[code].append(canonical_id)
    family_ids = {}
    position = 0
    for code in sorted(family_members):
        if len(family_members[code]) < 2:
            continue
        position += 1
        family_id = f"{PARENT_CONCEPT_PREFIX}{position:06d}"
        for canonical_id in family_members[code]:
            family_ids[canonical_id] = family_id

    for canonical_id, data in canonical_rows.items():
        data["parent_concept_id"] = family_ids.get(canonical_id, "")
        for member in data["members"]:
            member["parent_concept_id"] = data["parent_concept_id"]

    mapping_rows = []
    for row in sorted(prepared, key=lambda item: item["drug_code"]):
        kind = row["identity_key"][0]
        if kind == "parent":
            method = "parent_then_name"
            confidence = "1.00"
        elif row["strength_bucket"]:
            method = "name_form"
            confidence = "0.90"
        else:
            method = "name_form"
            confidence = "0.60"
        mapping_rows.append({
            "source": "sakhad",
            "drug_code": row["drug_code"],
            "raw_name": row["raw_name"],
            "parent_code": row["parent_code"],
            "parent_name": row["parent_name"],
            "canonical_id": row["canonical_id"],
            "category": row["category"],
            "is_searchable": _flag(row["is_searchable"]),
            "match_method": method,
            "match_confidence": confidence,
            "form_qualifiers": "|".join(sorted(row["form_qualifiers"])),
            "parent_concept_id": row["parent_concept_id"],
            "coverage_code": row["coverage_code"],
            "coverage_status": row["coverage_status"],
        })
    mapping_columns = [
        "source",
        "drug_code",
        "raw_name",
        "parent_code",
        "parent_name",
        "canonical_id",
        "category",
        "is_searchable",
        "match_method",
        "match_confidence",
        "form_qualifiers",
        "parent_concept_id",
        "coverage_code",
        "coverage_status",
    ]
    mapping = pd.DataFrame(mapping_rows, columns=mapping_columns)

    master_rows = []
    for canonical_id in sorted(canonical_rows):
        data = canonical_rows[canonical_id]
        members = data["members"]
        preferred = _preferred_name(members)
        representative = _representative(members)
        master_rows.append({
            "canonical_id": canonical_id,
            "preferred_name": preferred,
            "category": data["category"],
            "is_searchable": _flag(data["is_searchable"]),
            "cluster_size": len(members),
            "parent_concept_id": data["parent_concept_id"],
            "form_qualifiers": "|".join(
                sorted(data["identity_key"][2])
            ),
            "strength": data["identity_key"][3],
            "identity_mode": IDENTITY_MODE,
        })
    master_columns = [
        "canonical_id",
        "preferred_name",
        "category",
        "is_searchable",
        "cluster_size",
        "parent_concept_id",
        "form_qualifiers",
        "strength",
        "identity_mode",
    ]
    master = pd.DataFrame(master_rows, columns=master_columns)

    variant_rows = [
        {
            "canonical_id": row["canonical_id"],
            "drug_code": row["drug_code"],
            "raw_name": row["raw_name"],
            "parent_code": row["parent_code"],
            "form_qualifiers": "|".join(sorted(row["form_qualifiers"])),
        }
        for row in sorted(prepared, key=lambda item: item["drug_code"])
    ]
    variant_columns = [
        "canonical_id",
        "drug_code",
        "raw_name",
        "parent_code",
        "form_qualifiers",
    ]
    variant = pd.DataFrame(variant_rows, columns=variant_columns)

    oos_rows = []
    canonical_reasons = {
        canonical_id: data["reason"] for canonical_id, data in canonical_rows.items()
    }
    for row in sorted(prepared, key=lambda item: item["drug_code"]):
        if row["is_searchable"]:
            continue
        oos_rows.append({
            "drug_code": row["drug_code"],
            "raw_name": row["raw_name"],
            "category": row["category"],
            "is_searchable": _flag(row["is_searchable"]),
            "reason": canonical_reasons.get(row["canonical_id"], "not_searchable"),
        })
    oos_columns = ["drug_code", "raw_name", "category", "is_searchable", "reason"]
    oos = pd.DataFrame(oos_rows, columns=oos_columns)

    metrics = {
        "input_rows": len(records),
        "unique_codes": len(seen_codes),
        "mapping_rows": len(mapping),
        "master_canonicals": len(master),
        "variant_rows": len(variant),
        "oos_rows": len(oos),
        "conservation_delta": len(records) - len(mapping),
        "unique_code_delta": len(seen_codes) - len(mapping),
        "mixed_category_canonicals": int(
            mapping.groupby("canonical_id")["category"].nunique().gt(1).sum()
        ),
        "searchable_rows": int(mapping["is_searchable"].eq("TRUE").sum()),
        "non_searchable_rows": int(mapping["is_searchable"].eq("FALSE").sum()),
        "searchable_canonicals": int(master["is_searchable"].eq("TRUE").sum()),
        "self_parent_rows": sum(1 for row in prepared if row["is_self_parent"]),
        "blank_parent_rows": sum(1 for row in prepared if row["is_blank_parent"]),
        "category_histogram": dict(
            sorted(Counter(mapping["category"]).items())
        ),
        "match_method_histogram": dict(
            sorted(Counter(mapping["match_method"]).items())
        ),
        "searchable_cleaning_food": int(
            (
                mapping["category"].isin(["cleaning_product", "food"])
                & mapping["is_searchable"].eq("TRUE")
            ).sum()
        ),
        "coverage_not_used_for_identity": True,
        "tamin_generic_code_registry_fallback": "disabled",
    }
    return {
        "mapping": mapping,
        "master": master,
        "variant": variant,
        "oos": oos,
        "metrics": metrics,
    }


def _flag(value):
    return "TRUE" if value else "FALSE"


def _write_report(path, metrics):
    histogram = metrics["category_histogram"]
    methods = metrics["match_method_histogram"]
    lines = [
        "# Sakhad v4 re-seed report",
        "",
        f"source: sakhad",
        f"identity_mode: {IDENTITY_MODE}",
        "coverage_not_used_for_identity: true",
        "tamin_generic_code_registry_fallback: disabled",
        "tamin out_v4 was not modified by this run.",
        "",
        "## Conservation",
        "",
        "| Metric | Value |",
        "| --- | ---: |",
        f"| input rows | {metrics['input_rows']} |",
        f"| unique drug codes | {metrics['unique_codes']} |",
        f"| mapping rows | {metrics['mapping_rows']} |",
        f"| conservation delta | {metrics['conservation_delta']} |",
        f"| unique-code delta | {metrics['unique_code_delta']} |",
        f"| master canonicals | {metrics['master_canonicals']} |",
        f"| variant rows | {metrics['variant_rows']} |",
        f"| oos rows | {metrics['oos_rows']} |",
        "",
        "## Scope and identity",
        "",
        "| Metric | Value |",
        "| --- | ---: |",
        f"| searchable mapping rows | {metrics['searchable_rows']} |",
        f"| non-searchable mapping rows | {metrics['non_searchable_rows']} |",
        f"| searchable canonicals | {metrics['searchable_canonicals']} |",
        f"| mixed-category canonicals | {metrics['mixed_category_canonicals']} |",
        f"| searchable cleaning/food rows | {metrics['searchable_cleaning_food']} |",
        f"| self-parent rows | {metrics['self_parent_rows']} |",
        f"| blank-parent rows | {metrics['blank_parent_rows']} |",
        "",
        "## Category histogram (mapping rows)",
        "",
        "| Category | Rows |",
        "| --- | ---: |",
    ]
    for category, count in histogram.items():
        lines.append(f"| {category} | {count} |")
    lines += [
        "",
        "## Match method histogram (mapping rows)",
        "",
        "| Method | Rows |",
        "| --- | ---: |",
    ]
    for method, count in methods.items():
        lines.append(f"| {method} | {count} |")
    lines += [
        "",
        "## Identity rules",
        "",
        "- parent present and different from raw code: "
        "`(\"parent\", parent_code, form_qualifiers, strength_bucket)`",
        "- self-parent or blank parent: "
        "`(\"name\", normalized_name, form_qualifiers, strength_bucket)`",
        "- different strength buckets never merge; ODT/plain qualifiers never merge.",
        "- coverage_code / coverage_status are pass-through and never enter the key.",
        "- `parent_concept_id` groups canonical ids that share a non-empty "
        "parent_code family (at least two canonicals).",
        "",
        "## Scope rule order",
        "",
        "1. existing deterministic out-of-scope classifier",
        "2. `ملزومات` tag -> device",
        "3. `SUPPLEMENT` / `مكمل` / `مکمل` tag -> supplement unless a clear "
        "non-supplement conflict was found",
        "4. herbal tags (`گياهي` / `گیاهی` / `طبيعي` / `طبیعی`) -> supplement "
        "unless a clear non-supplement conflict was found",
        "5. otherwise the existing category (`drug` for plausible clinical rows)",
        "",
        "cleaning_product / food / cosmetic canonicals are never searchable.",
        "",
    ]
    Path(path).write_text("\n".join(lines), encoding="utf-8")


def build_sakhad_reseed(sakhad_path=None, out_dir=DEFAULT_OUT_DIR):
    """Load Sakhad data, build frames, write ``out_v4_sakhad`` deliverables."""
    path = Path(sakhad_path) if sakhad_path else DEFAULT_SAKHAD
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    records = sakhad_adapter.load(path)
    result = build_sakhad_frames(records)
    mapping = result["mapping"]
    master = result["master"]
    variant = result["variant"]
    oos = result["oos"]

    mapping.to_csv(out_dir / "mapping.csv", index=False, encoding="utf-8-sig")
    master.to_csv(out_dir / "master.csv", index=False, encoding="utf-8-sig")
    variant.to_csv(out_dir / "variant.csv", index=False, encoding="utf-8-sig")
    oos.to_csv(out_dir / "oos.csv", index=False, encoding="utf-8-sig")
    _write_report(out_dir / "report.md", result["metrics"])

    return {
        **result,
        "report_path": out_dir / "report.md",
        "input_rows": result["metrics"]["input_rows"],
        "input_unique_codes": result["metrics"]["unique_codes"],
    }


if __name__ == "__main__":
    build_sakhad_reseed()
