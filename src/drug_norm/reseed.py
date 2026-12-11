"""Deterministic v4 canonical re-seed and dry-run reporting."""

import re
import hashlib
from collections import Counter, defaultdict
from functools import lru_cache
from pathlib import Path

import pandas as pd

from .name_key import form_qualifiers, normalized_name
from .parser import parse_name, route_class, split_ingredients, strip_salt
from .registry_index import load_registry_index, match_generic_code, normalize_code
from .scope_override import classify_scope, resolve_category

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_INPUT_DIR = ROOT / "out_v3_full" / "deliverable"
DEFAULT_TAMIN = ROOT / "tamin.csv.gz"
DEFAULT_OUT_DIR = ROOT / "out_v4"

_SCOPE_TO_CATEGORY = {
    "cosmetic": "cosmetic",
    "supplement": "supplement",
    "cleaning_product": "cleaning_product",
    "device": "device",
    "food": "food",
}
_OOS_CATEGORIES = {"cleaning_product", "food", "cosmetic"}
_SEARCH_CATEGORIES = {"drug", "supplement", "device"}
_TRAILING_BRAND_RE = re.compile(r"\[([^\]]+)\]\s*$")


def _read_csv(path):
    return pd.read_csv(path, dtype=str, keep_default_na=False)


def _as_bool(value):
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    text = str(value).strip().casefold()
    if text in {"1", "true", "yes", "y", "t"}:
        return True
    if text in {"0", "false", "no", "n", "f"}:
        return False
    return None


def _flag(value):
    return "TRUE" if value else "FALSE"


def _bracket_brand(name):
    match = _TRAILING_BRAND_RE.search(str(name).strip())
    return match.group(1).strip() if match else ""


@lru_cache(maxsize=None)
def _parsed_cached(name):
    parsed = parse_name(name)
    ingredient_text = parsed.get("ingredient_text", "")
    ingredients = split_ingredients(ingredient_text)[0] if ingredient_text else ()
    return parsed, tuple(ingredients)


def _parsed(name):
    return _parsed_cached(str(name))


@lru_cache(maxsize=None)
def _form_qualifiers_cached(name):
    return tuple(sorted(form_qualifiers(name)))


_SYNONYM_WHITELIST = {
    "PARACETAMOL": "ACETAMINOPHEN",
}

def _normalize_synonym_ingredients(ingredients):
    """Apply approved synonym normalisation to ingredient tokens.

    Only the approved synonym PARACETAMOL -> ACETAMINOPHEN is active.
    Replacement happens at the ingredient token level: if an ingredient token
    matches 'PARACETAMOL' exactly, or begins with 'PARACETAMOL' followed by
    either a space or a hyphen (indicating a brand/subsequent token),
    the base token is replaced with 'ACETAMINOPHEN'.

    This function is called during signature key generation so that equivalent
    PARACETAMOL and ACETAMINOPHEN formulations share a clinical concept only
    when all other clinically relevant identity attributes (strength, salt,
    form, route, qualifiers) are also compatible.
    """
    normalized = []
    for token in ingredients:
        if token == "PARACETAMOL":
            normalized.append("ACETAMINOPHEN")
        elif token.startswith("PARACETAMOL") and (len(token) == len("PARACETAMOL") or 
            token[len("PARACETAMOL")] in (' ', '-')):
            # Token starts with PARACETAMOL followed by space or hyphen
            normalized.append("ACETAMINOPHEN")
        else:
            normalized.append(token)
    return tuple(normalized)


def _signature_key(name, parsed, ingredients, category, salts=None):
    """Build a clinical concept signature from validated attributes.

    Brand and package size are intentionally excluded.
    Salt information is included to prevent silent merging of different salt forms.
    """
    form_base = parsed.get("form_base", "")
    route = route_class(parsed.get("route", ""))
    fq = tuple(sorted(form_qualifiers(name)))
    # Apply approved synonym normalisation at the ingredient identity level.
    # This ensures PARACETAMOL and ACETAMINOPHEN formulations share a clinical
    # concept when all other clinically relevant attributes are compatible.
    ingredient_tuple = _normalize_synonym_ingredients(ingredients)
    # Use the original order from parsed ingredients
    # Include salt information - default to empty tuple if not provided
    if salts is None:
        salts = parsed.get("salts", ())
    salt_tuple = tuple(salts)
    return (
        category,
        ingredient_tuple,
        parsed.get("strength_key", ""),
        form_base,
        route,
        fq,
        salt_tuple,
    )

def _clinical_concept_id(signature):
    """Generate deterministic clinical_concept_id from signature tuple.

    Format: CC_{category_hash}_{ingredient_strength_form_route_salt_fq}
    Brand and package size are intentionally excluded.
    Salt information is included to prevent silent merging of different salt forms.
    Form qualifiers (ODT/dispersible) are included to prevent silent merging
    of ODT and plain forms with different pharmaceutical formats.
    """
    category, ingredients, strength_key, form_base, route, fq, salt_tuple = signature
    # Hash the category for compact but deterministic ID
    cat_hash = int(hashlib.sha256(category.encode("utf-8")).hexdigest(), 16) % 10000
    # Build a compact key from the core clinical attributes
    ing_str = "+".join(ingredients) if ingredients else "none"
    form_str = form_base or "none"
    route_str = route or "none"
    salt_str = "+".join(salt_tuple) if salt_tuple else "none"
    # Include form qualifiers to differentiate ODT/dispersible from plain
    fq_str = "+".join(sorted(fq)) if fq else ""
    sig_key = f"{cat_hash:04d}_{ing_str}_{strength_key}_{form_str}_{fq_str}_{route_str}_{salt_str}"
    return f"CC_{sig_key}"


def _stable_clinical_concept_id(signature):
    """Generate versioned stable clinical_concept_id using SHA-256 of full signature.

    Uses the complete canonical clinical signature (category, ingredients,
    strength, form, route, qualifiers, salt) with brand and package size
    excluded. Produces a version-tagged ID reproducible across independent
    Python processes.

    Format: CCV2_{sha256_digest}
    """
    category, ingredients, strength_key, form_base, route, fq, salt_tuple = signature
    # Canonical serialization of the full signature (brand/package size excluded)
    ing_str = "+".join(ingredients) if ingredients else "none"
    form_str = form_base or "none"
    route_str = route or "none"
    salt_str = "+".join(salt_tuple) if salt_tuple else "none"
    fq_str = "+".join(sorted(fq)) if fq else ""
    serial = f"{category}|{ing_str}|{strength_key}|{form_str}|{route_str}|{fq_str}|{salt_str}"
    stable_hash = int(hashlib.sha256(serial.encode("utf-8")).hexdigest(), 16)
    return f"CCV2_{stable_hash:08d}"


def _legacy_canonical_id(name, parsed, ingredients, category):
    """Preserve the existing v4 canonical ID pattern.

    Format: DRUG_{number} or similar v4 pattern.
    """
    # Use normalized name + form qualifiers as the legacy identifier
    norm = normalized_name(name)
    fq_key = "|".join(form_qualifiers(name))
    legacy = f"DRUG_{norm}_{fq_key}"
    # Truncate if too long
    return legacy[:30]


def _registry_signature_maps(index):
    by_signature = defaultdict(set)
    by_code = defaultdict(Counter)
    for code, rows in index.items():
        for row in rows:
            name = row.get("generic_name", "")
            if not name:
                continue
            parsed, ingredients = _parsed(name)
            if not ingredients:
                continue
            category = classify_scope({"name": name})["category"]
            key = _signature_key(name, parsed, ingredients, category, parsed.get("salts"))
            by_signature[key].add(code)
            by_code[code][key] += 1
    signature_to_codes = {key: frozenset(codes) for key, codes in by_signature.items()}
    code_to_signature = {
        code: counter.most_common(1)[0][0] for code, counter in by_code.items() if counter
    }
    return signature_to_codes, code_to_signature


def _registry_code_for(name, signature, index, signature_to_codes):
    """Match only by registry name or a unique parsed registry signature."""
    exact = match_generic_code(name, index=index)
    if exact:
        return exact

    signature_codes = signature_to_codes.get(signature, frozenset())
    if len(signature_codes) == 1:
        return next(iter(signature_codes))
    return ""


def _load_tamin(tamin_path):
    frame = _read_csv(tamin_path)
    frame = frame.drop_duplicates("tamin_drug_code", keep="first")
    return {
        normalize_code(row["tamin_drug_code"]): (
            str(row["tamin_coverage_code"]),
            str(row["tamin_coverage_status"]),
        )
        for row in frame.to_dict("records")
    }


def _source_records(mapping, oos):
    records = []
    for row in mapping.to_dict("records"):
        ws = normalize_code(row.get("tamin_wsSrvCode", ""))
        records.append({
            "source_file": "mapping",
            "ws": ws,
            "name": str(row.get("raw_tamin_name", "")),
            "old_canonical_id": str(row.get("canonical_id", "")),
            "old_category": str(row.get("category", "")),
            "old_searchable": _as_bool(row.get("is_searchable", "")),
            "bucket": str(row.get("bucket", "")),
            "match_method": str(row.get("match_method", "")),
            "match_confidence": str(row.get("match_confidence", "")),
        })
    for row in oos.to_dict("records"):
        ws = normalize_code(row.get("wsSrvCode", ""))
        reason = str(row.get("scope_reason", ""))
        records.append({
            "source_file": "oos",
            "ws": ws,
            "name": str(row.get("name", "")),
            "old_canonical_id": "",
            "old_category": _SCOPE_TO_CATEGORY.get(reason, reason),
            "old_searchable": False,
            "bucket": "OOS",
            "match_method": "reseed_oos",
            "match_confidence": "",
        })
    return records


def _prepare_records(records, coverage, index, signature_to_codes, canonical_id_by_code=None):
    prepared = []
    scope_cache = {}
    for record in records:
        name = record["name"]
        parsed, ingredients = _parsed(name)
        # Extract salt information from ingredient_text using strip_salt
        # This ensures salt forms are captured in the clinical concept signature
        ingredient_text = parsed.get("ingredient_text", "")
        if ingredient_text:
            _, salt_str = strip_salt(ingredient_text)
            salt_tuple = (salt_str,) if salt_str else ()
        else:
            salt_tuple = ()
        # Resolve category via scope override FIRST, before building signature
        scope_key = (name, record["old_category"], record["old_searchable"])
        scope = scope_cache.get(scope_key)
        if scope is None:
            scope = classify_scope(
                {
                    "name": name,
                    "category": record["old_category"] or None,
                    "is_searchable": record["old_searchable"],
                },
                index=index,
            )
            scope_cache[scope_key] = scope
        resolved_category = scope["category"]
        # Now build signature using the RESOLVED category and salt info
        fq = _form_qualifiers_cached(name)
        # Use original v4 canonical_id if available, otherwise generate new one
        legacy_cid = canonical_id_by_code.get(record["ws"], "") if canonical_id_by_code else ""
        signature = _signature_key(name, parsed, ingredients, resolved_category, salt_tuple)
        clinical_concept_id = _clinical_concept_id(signature)
        stable_clinical_concept_id = _stable_clinical_concept_id(signature)
        # legacy_canonical_id now preserves the original v4 canonical ID
        legacy_canonical_id = legacy_cid if legacy_cid else _legacy_canonical_id(name, parsed, ingredients, resolved_category)
        registry_code = _registry_code_for(
            name,
            signature,
            index,
            signature_to_codes,
        )
        fq_key = "|".join(fq)
        if registry_code:
            identity_key = ("reg", registry_code, parsed.get("form_base", ""), parsed.get("strength_key", ""), parsed.get("route", ""))
        else:
            identity_key = ("name", normalized_name(name), fq_key, parsed.get("form_base", ""), parsed.get("strength_key", ""))
        complete = bool(
            ingredients
            and parsed.get("strength_key")
            and parsed.get("form_base")
            and parsed.get("route")
        )
        srv, cov_status = coverage.get(record["ws"], ("", ""))
        prepared.append({
            **record,
            "parsed": parsed,
            "ingredients": tuple(ingredients),
            "fq": fq,
            "stable_clinical_concept_id": stable_clinical_concept_id,
            "fq_key": fq_key,
            "signature": signature,
            "normalized_name": normalized_name(name),
            "registry_generic_code": registry_code,
            "clinical_concept_id": clinical_concept_id,
            "legacy_canonical_id": legacy_canonical_id,
            "scope_category": scope["category"],
            "scope_searchable": bool(scope["is_searchable"]),
            "scope_reason": scope["reason"],
            "complete": complete,
            "identity_key": identity_key,
            "srvBimSw": srv,
            "covStatus": cov_status,
        })
    return prepared


def _parent_signature(members, code_to_signature):
    registry_codes = {
        member["registry_generic_code"]
        for member in members
        if member["registry_generic_code"]
    }
    if len(registry_codes) == 1:
        code = next(iter(registry_codes))
        signature = code_to_signature.get(code)
        if signature is not None:
            _category, ingredients, strength_key, form, route, fq, _salt = signature
            if ingredients and form:
                return (tuple(ingredients), form, route, tuple(fq))

    representative = max(
        members,
        key=lambda row: (
            int(bool(row["ingredients"]))
            + int(bool(row["parsed"].get("form_base")))
            + int(bool(row["parsed"].get("route"))),
            row["normalized_name"],
            row["ws"],
        ),
    )
    ingredients = representative["ingredients"]
    form = representative["parsed"].get("form_base", "")
    route = route_class(representative["parsed"].get("route", ""))
    if not ingredients or not form:
        return None
    return (tuple(ingredients), form, route, tuple(representative["fq"]))


def _canonical_search(members, category):
    searchable = all(member["scope_searchable"] for member in members)
    if category in {"cleaning_product", "food"}:
        return False
    if any(member["bucket"] == "review" for member in members):
        searchable = False
    for member in members:
        if member["bucket"] == "U":
            if not (member["complete"] and category in _SEARCH_CATEGORIES):
                searchable = False
    return bool(searchable)


def _preferred_name(members):
    counts = Counter(member["name"] for member in members)
    return sorted(counts.items(), key=lambda item: (-item[1], item[0].casefold(), item[0]))[0][0]


def _representative(members, preferred_name):
    for member in members:
        if member["name"] == preferred_name:
            return member
    return sorted(members, key=lambda row: row["ws"])[0]


def _ingredients_compatible(a, b):
    left, right = set(a), set(b)
    return not (left and right and left != right)


def _split_hard_conflicts(members):
    """Refuse merges where two non-empty parsed ingredient sets differ."""
    clusters = []
    for member in sorted(members, key=lambda row: (not bool(row["ingredients"]), row["ws"])):
        for cluster in clusters:
            if all(
                _ingredients_compatible(member["ingredients"], other["ingredients"])
                for other in cluster
            ):
                cluster.append(member)
                break
        else:
            clusters.append([member])
    return clusters


def _old_name_split_groups(mapping):
    grouped = mapping.groupby("raw_tamin_name")["canonical_id"].nunique()
    return set(grouped[grouped > 1].index)


def _old_odt_mixed_canonicals(mapping):
    mixed = []
    for canonical_id, group in mapping.groupby("canonical_id"):
        qualifiers = [form_qualifiers(name) for name in group["raw_tamin_name"]]
        has_odt = any("ODT" in item for item in qualifiers)
        has_non_odt = any("ODT" not in item for item in qualifiers)
        if has_odt and has_non_odt:
            mixed.append(canonical_id)
    return set(mixed)


def _old_mixed_category_canonicals(mapping):
    grouped = mapping.groupby("canonical_id")["category"].nunique()
    return set(grouped[grouped > 1].index)


def build_reseed(
    input_dir=DEFAULT_INPUT_DIR,
    tamin_path=DEFAULT_TAMIN,
    out_dir=DEFAULT_OUT_DIR,
    registry_path=None,
    mapping_path=None,
    oos_path=None,
):
    input_dir = Path(input_dir)
    out_dir = Path(out_dir)
    mapping_path = Path(mapping_path) if mapping_path else input_dir / "drug_mapping.csv"
    oos_path = Path(oos_path) if oos_path else input_dir / "out_of_scope_register.csv"
    out_dir.mkdir(parents=True, exist_ok=True)

    mapping = _read_csv(mapping_path)
    oos = _read_csv(oos_path)
    index = load_registry_index(registry_path)
    signature_to_codes, code_to_signature = _registry_signature_maps(index)
    coverage = _load_tamin(tamin_path)

    # Preserve original v4 canonical_ids by joining on tamin_wsSrvCode
    # This ensures legacy_canonical_id reflects the actual v4 canonical ID, not a synthetic identifier
    canonical_id_by_code = {
        row["tamin_wsSrvCode"]: row["canonical_id"]
        for _, row in mapping.iterrows()
        if "tamin_wsSrvCode" in row and "canonical_id" in row
    }

    old_name_splits = _old_name_split_groups(mapping)
    old_odt_mixed = _old_odt_mixed_canonicals(mapping)
    old_mixed_category = _old_mixed_category_canonicals(mapping)

    records = _source_records(mapping, oos)
    prepared = _prepare_records(records, coverage, index, signature_to_codes, canonical_id_by_code)

    source_codes = [row["ws"] for row in prepared]
    if len(source_codes) != len(set(source_codes)):
        raise ValueError("duplicate source codes in mapping + oos input")

    groups = defaultdict(list)
    for row in prepared:
        groups[row["identity_key"]].append(row)

    clusters = []
    for key in sorted(groups):
        for members in _split_hard_conflicts(groups[key]):
            clusters.append((key, members))
    clusters.sort(
        key=lambda item: (
            item[0],
            tuple(sorted(member["ws"] for member in item[1])),
        )
    )

    canonical_rows = {}
    for position, (_key, members) in enumerate(clusters, start=1):
        canonical_id = f"C4_{position:06d}"
        category = resolve_category([member["scope_category"] for member in members])
        searchable = _canonical_search(members, category)
        canonical_rows[canonical_id] = {
            "members": members,
            "category": category,
            "is_searchable": searchable,
        }
        for member in members:
            member["canonical_id"] = canonical_id
            member["category"] = category
            member["is_searchable"] = searchable

    parent_groups = defaultdict(list)
    parent_key_by_canonical = {}
    for canonical_id, data in canonical_rows.items():
        parent_key = _parent_signature(data["members"], code_to_signature)
        if parent_key is not None:
            parent_groups[parent_key].append(canonical_id)
            parent_key_by_canonical[canonical_id] = parent_key

    parent_for_canonical = {}
    parent_keys = sorted(key for key, ids in parent_groups.items() if len(ids) > 1)
    for position, parent_key in enumerate(parent_keys, start=1):
        parent_id = f"P4_{position:06d}"
        for canonical_id in parent_groups[parent_key]:
            parent_for_canonical[canonical_id] = parent_id

    for canonical_id, data in canonical_rows.items():
        parent_id = parent_for_canonical.get(canonical_id, "")
        data["parent_concept_id"] = parent_id
        for member in data["members"]:
            member["parent_concept_id"] = parent_id

    mapping_columns = [
        "tamin_wsSrvCode",
        "raw_tamin_name",
        "canonical_id",
        "clinical_concept_id",
        "stable_clinical_concept_id",
        "legacy_canonical_id",
        "match_method",
        "match_confidence",
        "bucket",
        "category",
        "is_searchable",
        "parent_concept_id",
        "previous_canonical_id",
        "registry_generic_code",
        "form_qualifiers",
        "srvBimSw",
        "covStatus",
        "source_file",
    ]
    mapping_out = pd.DataFrame([
        {
            "tamin_wsSrvCode": row["ws"],
            "raw_tamin_name": row["name"],
            "canonical_id": row["canonical_id"],
            "match_method": row["match_method"],
            "match_confidence": row["match_confidence"],
            "bucket": row["bucket"],
            "category": row["category"] or "",
            "is_searchable": _flag(row["is_searchable"]),
            "parent_concept_id": row["parent_concept_id"],
            "previous_canonical_id": row["old_canonical_id"],
            "clinical_concept_id": row["clinical_concept_id"],
            "legacy_canonical_id": row["legacy_canonical_id"],
            "registry_generic_code": row["registry_generic_code"],
            "form_qualifiers": row["fq_key"],
            "srvBimSw": row["srvBimSw"],
            "covStatus": row["covStatus"],
            "source_file": row["source_file"],
        }
        for row in sorted(prepared, key=lambda item: item["ws"])
    ], columns=mapping_columns)
    mapping_out.to_csv(out_dir / "mapping.csv", index=False, encoding="utf-8-sig")

    master_rows = []
    for canonical_id in sorted(canonical_rows):
        data = canonical_rows[canonical_id]
        members = data["members"]
        preferred = _preferred_name(members)
        representative = _representative(members, preferred)
        parsed = representative["parsed"]
        previous_ids = sorted({
            member["old_canonical_id"]
            for member in members
            if member["old_canonical_id"]
        })
        registry_codes = {
            member["registry_generic_code"]
            for member in members
            if member["registry_generic_code"]
        }
        registry_code = next(iter(registry_codes)) if len(registry_codes) == 1 else ""
        master_rows.append({
            "canonical_id": canonical_id,
            "preferred_name": preferred,
            "ingredients": " / ".join(representative["ingredients"]),
            "strength": parsed.get("strength_key", ""),
            "form": parsed.get("form_base", ""),
            "route": parsed.get("route", ""),
            "form_qualifiers": representative["fq_key"],
            "category": data["category"] or "",
            "is_searchable": _flag(data["is_searchable"]),
            "verification_status": (
                "registry_matched"
                if registry_code
                else ("parsed_complete" if representative["complete"] else "needs_review")
            ),
            "registry_generic_code": registry_code,
            "parent_concept_id": data["parent_concept_id"],
            "clinical_concept_id": members[0]["clinical_concept_id"],
            "legacy_canonical_id": members[0]["legacy_canonical_id"],
            "cluster_size": len(members),
            "has_registry_match": _flag(bool(registry_code)),
            "previous_canonical_ids": "|".join(previous_ids),
        })
    master_columns = [
        "canonical_id",
        "preferred_name",
        "ingredients",
        "strength",
        "form",
        "route",
        "form_qualifiers",
        "category",
        "is_searchable",
        "verification_status",
        "registry_generic_code",
        "parent_concept_id",
        "clinical_concept_id",
        "legacy_canonical_id",
        "cluster_size",
        "has_registry_match",
        "previous_canonical_ids",
    ]
    master_out = pd.DataFrame(master_rows, columns=master_columns)
    master_out.to_csv(out_dir / "master.csv", index=False, encoding="utf-8-sig")

    def registry_brand(code):
        for row in index.get(code, ()):
            brand = str(row.get("brand", "")).strip()
            if brand:
                return brand
        return ""

    variant_rows = []
    for row in sorted(prepared, key=lambda item: item["ws"]):
        brand = row["parsed"].get("brand", "") or _bracket_brand(row["name"])
        if not brand and row["registry_generic_code"]:
            brand = registry_brand(row["registry_generic_code"])
        variant_rows.append({
            "canonical_id": row["canonical_id"],
            "clinical_concept_id": row["clinical_concept_id"],
            "legacy_canonical_id": row["legacy_canonical_id"],
            "tamin_wsSrvCode": row["ws"],
            "strength": row["parsed"].get("strength_key", ""),
            "pack_size": row["parsed"].get("pack_key", ""),
            "brand": brand,
            "form_qualifier": row["fq_key"],
        })
    variant_columns = [
        "canonical_id",
        "clinical_concept_id",
        "legacy_canonical_id",
        "tamin_wsSrvCode",
        "strength",
        "pack_size",
        "brand",
        "form_qualifier",
    ]
    variant_out = pd.DataFrame(variant_rows, columns=variant_columns)
    variant_out.to_csv(out_dir / "variant.csv", index=False, encoding="utf-8-sig")

    oos_rows = []
    for row in sorted(prepared, key=lambda item: item["ws"]):
        if (
            not row["is_searchable"]
            and row["category"] in _OOS_CATEGORIES
        ):
            oos_rows.append({
                "tamin_wsSrvCode": row["ws"],
                "raw_tamin_name": row["name"],
                "canonical_id": row["canonical_id"],
"clinical_concept_id": row["clinical_concept_id"],
            "stable_clinical_concept_id": row["stable_clinical_concept_id"],
            "legacy_canonical_id": row["legacy_canonical_id"],
                "category": row["category"],
                "is_searchable": _flag(row["is_searchable"]),
                "registry_generic_code": row["registry_generic_code"],
                "form_qualifiers": row["fq_key"],
                "source_file": row["source_file"],
            })
    oos_columns = [
        "tamin_wsSrvCode",
        "raw_tamin_name",
        "canonical_id",
        "clinical_concept_id",
        "legacy_canonical_id",
        "category",
        "is_searchable",
        "registry_generic_code",
        "form_qualifiers",
        "source_file",
    ]
    oos_out = pd.DataFrame(oos_rows, columns=oos_columns)
    oos_out.to_csv(out_dir / "oos.csv", index=False, encoding="utf-8-sig")

    new_canonical_by_old = defaultdict(set)
    for row in prepared:
        if row["old_canonical_id"]:
            new_canonical_by_old[row["old_canonical_id"]].add(row["canonical_id"])
    name_split_collapsed = sum(
        1
        for name in old_name_splits
        if len({row["canonical_id"] for row in prepared if row["name"] == name}) == 1
    )
    odt_split = sum(
        1
        for canonical_id in old_odt_mixed
        if len(new_canonical_by_old.get(canonical_id, set())) > 1
    )
    old_canonical_codes = defaultdict(set)
    for row in prepared:
        if row["old_canonical_id"] and row["registry_generic_code"]:
            old_canonical_codes[row["old_canonical_id"]].add(row["registry_generic_code"])
    refused_cross_code = sum(
        1 for codes in old_canonical_codes.values() if len(codes) > 1
    )
    new_mixed_category = sum(
        1
        for canonical_id, group in mapping_out.groupby("canonical_id")["category"]
        if group.nunique() > 1
    )
    permethrin_1779 = mapping_out[
        mapping_out["registry_generic_code"].eq("1779")
    ]["canonical_id"].nunique()
    code_00270 = mapping_out[mapping_out["tamin_wsSrvCode"].eq("00270")]
    anital = mapping_out[
        mapping_out["raw_tamin_name"].str.contains("ANITAL FABRIC SOFTNER", case=False, na=False)
    ]

    report_lines = [
        "# v4 re-seed dry-run report",
        "",
        "tamin_generic_code_registry_fallback: disabled",
        "",
        "| Metric | Value |",
        "| --- | ---: |",
        f"| input mapping rows | {len(mapping)} |",
        f"| input oos rows | {len(oos)} |",
        f"| input total rows | {len(mapping) + len(oos)} |",
        f"| output mapping rows | {len(mapping_out)} |",
        f"| output master canonicals | {len(master_out)} |",
        f"| output variant rows | {len(variant_out)} |",
        f"| output oos rows | {len(oos_out)} |",
        f"| conservation delta | {(len(mapping) + len(oos)) - len(mapping_out)} |",
        f"| registry-matched mapping rows | {int((mapping_out['registry_generic_code'] != '').sum())} |",
        f"| output clinical concepts | {mapping_out['clinical_concept_id'].nunique()} |",
        f"| legacy canonical IDs preserved | {mapping_out['legacy_canonical_id'].nunique()} |",
        "",
        "## Identity and form invariants",
        "",
        "| Metric | Value |",
        "| --- | ---: |",
        f"| old exact-name split groups before | {len(old_name_splits)} |",
        f"| old exact-name split groups collapsed | {name_split_collapsed} |",
        f"| old exact-name split groups still split | {len(old_name_splits) - name_split_collapsed} |",
        f"| old ODT/plain mixed canonicals before | {len(old_odt_mixed)} |",
        f"| old ODT/plain mixed canonicals now split | {odt_split} |",
        f"| old ODT/plain mixed canonicals still mixed | {len(old_odt_mixed) - odt_split} |",
        f"| old mixed-category canonicals before | {len(old_mixed_category)} |",
        f"| new mixed-category canonicals after | {new_mixed_category} |",
        f"| refused cross-registry-code merges | {refused_cross_code} |",
        "",
        "## Spot checks",
        "",
        "| Metric | Value |",
        "| --- | ---: |",
        f"| permethrin registry code 1779 canonical count | {permethrin_1779} |",
        f"| code 00270 canonical id | {', '.join(code_00270['canonical_id'].unique())} |",
        f"| code 00270 category | {', '.join(code_00270['category'].unique())} |",
        f"| code 00270 is_searchable | {', '.join(code_00270['is_searchable'].unique())} |",
        f"| code 00270 rows in oos.csv | {int(code_00270['tamin_wsSrvCode'].isin(oos_out['tamin_wsSrvCode']).sum())} |",
        f"| Anital fabric softner rows | {len(anital)} |",
        f"| Anital fabric softner category | {', '.join(anital['category'].unique())} |",
        f"| Anital fabric softner is_searchable | {', '.join(anital['is_searchable'].unique())} |",
        "",
    ]
    (out_dir / "report.md").write_text("\n".join(report_lines), encoding="utf-8")

    return {
        "mapping": mapping_out,
        "master": master_out,
        "variant": variant_out,
        "oos": oos_out,
        "report_path": out_dir / "report.md",
        "input_mapping_rows": len(mapping),
        "input_oos_rows": len(oos),
    }


if __name__ == "__main__":
    build_reseed()
