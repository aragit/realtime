"""Deterministic graph-based entity resolution for Tamin drug rows."""

import re
from collections import defaultdict
from itertools import combinations

import networkx as nx
import pandas as pd

from .parser import parse_name, split_ingredients
from .synonyms import INGREDIENT_SYNONYMS, normalize_ingredients
from .text_norm import clean_name

W1_GCODE = 1.0
W2_L2_EXACT = 0.98
W3_L2_SYNONYM = 0.95
W4_ING_FORM_STRENGTH = 0.85
W5_PACK_SIZE = 0.90
W6_DIFFERENT_STRENGTH = 0.80
W7_BRAND_PREFIX = 0.75

WEIGHT_METHODS = {
    W1_GCODE: "W1_gSrvCode",
    W2_L2_EXACT: "W2_L2_Signature",
    W3_L2_SYNONYM: "W3_Synonym_L2_Signature",
    W4_ING_FORM_STRENGTH: "W4_Ingredient_Form_Strength",
    W5_PACK_SIZE: "W5_Pack_Size",
    W6_DIFFERENT_STRENGTH: "W6_Different_Strength",
    W7_BRAND_PREFIX: "W7_Brand_Prefix",
}

_NAME_COLUMNS = ("name", "name_raw", "raw_tamin_name", "preferred_name", "name_clean", "_name")
_GCODE_COLUMNS = ("gSrvCode", "g_srv_code", "gsrvcode", "_gcode")
_IRC_COLUMNS = ("has_irc_match", "in_irc", "registry_confirmed", "irc_match", "has_registry_match", "_has_irc_match")
_STRENGTH_COLUMNS = ("strength_key", "strength", "strength_canon", "_strength")
_FORM_COLUMNS = ("form_key", "form", "_form_key", "_form_base")
_ROUTE_COLUMNS = ("route", "_route")
_NUM_UNIT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*([A-Z%]+)", re.I)
_MASS_PACK_UNITS = {"G", "MG", "MCG", "KG"}
_PACK_SIZE_RE = re.compile(
    r"\s+\d+(?:[.,]\d+)?\s*(?:ML|MILLILITER|MILLILITRE|L|LITER|LITRE|G|GRAM|KG|MG|MCG|IU|OZ|LB|GAL)\s*$",
    re.I,
)
_SYNONYM_PATTERNS = tuple(
    (
        key,
        INGREDIENT_SYNONYMS[key],
        re.compile(r"(?<![A-Z0-9])" + re.escape(key) + r"(?![A-Z0-9])"),
    )
    for key in sorted(INGREDIENT_SYNONYMS, key=len, reverse=True)
    if len(key) >= 2
)


def _is_missing(value):
    if value is None:
        return True
    try:
        if pd.isna(value):
            return True
    except (TypeError, ValueError):
        pass
    return str(value).strip().lower() in {"", "nan", "none", "null", "<na>", "nat"}


def _first(row, columns, default=""):
    for column in columns:
        if column in row and not _is_missing(row[column]):
            return row[column]
    return default


def _truthy(value):
    return str(value).strip().lower() in {"true", "1", "yes", "y", "t"}


def _norm_name(value):
    return re.sub(r"\s+", " ", clean_name(value).upper()).strip()


def _norm_strength(value):
    if _is_missing(value):
        return ""
    return re.sub(r"\s+", "", str(value).upper())


def _strength_parts(value):
    return [(float(number), unit.upper()) for number, unit in _NUM_UNIT_RE.findall(str(value))]


def strength_within_tolerance(a, b, tolerance=0.05):
    a = _norm_strength(a)
    b = _norm_strength(b)
    if not a or not b:
        return False
    if a == b:
        return True
    parts_a = _strength_parts(a)
    parts_b = _strength_parts(b)
    if not parts_a or len(parts_a) != len(parts_b):
        return False
    for (value_a, unit_a), (value_b, unit_b) in zip(parts_a, parts_b):
        if unit_a != unit_b:
            return False
        scale = max(abs(value_a), abs(value_b), 1e-9)
        if abs(value_a - value_b) > tolerance * scale:
            return False
    return True


def _ingredient_tuple(value):
    if _is_missing(value):
        return ()
    base, _full, _salts = split_ingredients(str(value))
    return tuple(sorted({item for item in base if item}))


def _molecule_ingredients(ingredients):
    out = set()
    for item in ingredients or ():
        text = str(item).strip().upper()
        if not text:
            continue
        matched = False
        for _key, canonical, pattern in _SYNONYM_PATTERNS:
            if pattern.search(text):
                out.add(canonical)
                matched = True
        if not matched:
            out.add(text)
    return tuple(sorted(out))


def _strip_pack_size(name, pack):
    text = str(name)
    if pack:
        match = re.search(r"(\d+(?:[.,]\d+)?)\s*([A-Z%]+)", str(pack), re.I)
        if match:
            text = re.sub(
                rf"\b{re.escape(match.group(1))}\s*{re.escape(match.group(2))}\b",
                " ",
                text,
                flags=re.I,
            )
    text = _PACK_SIZE_RE.sub("", text)
    return re.sub(r"\s+", " ", text).strip().upper()


def _brand_prefix(name, brand_tag=""):
    if not _is_missing(brand_tag):
        return str(brand_tag).strip().upper()
    text = re.sub(r"[^A-Z0-9-]+", " ", str(name).upper()).strip()
    return text.split()[0] if text else ""


def prepare_rows(df):
    work = df.copy()
    if work.empty:
        for column in (
            "_node_id", "_name", "_name_norm", "_ingredients", "_ingredients_syn",
            "_strength", "_form_key", "_form_base", "_route", "_gcode",
            "_sig_exact", "_sig_syn", "_complete_sig", "_block",
            "_structured_count", "_has_irc_match", "_is_target",
        ):
            work[column] = pd.Series(dtype=object)
        return work

    if "_node_id" in work.columns and "_ingredients_syn" in work.columns:
        return work

    if "row_id" in work.columns:
        raw_ids = [str(value).strip() for value in work["row_id"].tolist()]
    else:
        raw_ids = [str(index) for index in range(len(work))]
    seen = set()
    node_ids = []
    for raw in raw_ids:
        base = raw or "row"
        candidate = base
        suffix = 1
        while candidate in seen:
            candidate = f"{base}__{suffix}"
            suffix += 1
        seen.add(candidate)
        node_ids.append(candidate)

    rows = work.to_dict("records")
    prepared = []
    for node_id, row in zip(node_ids, rows):
        name = clean_name(_first(row, _NAME_COLUMNS, ""))
        parsed = parse_name(name) if name else {}

        ingredients = _ingredient_tuple(_first(row, ("ingredients", "ingredient_text", "ingredient"), ""))
        if not ingredients:
            ingredients = _ingredient_tuple(parsed.get("head_text", ""))
        if not ingredients:
            ingredients = tuple(sorted({str(x).strip().upper() for x in (parsed.get("ingredients") or ()) if str(x).strip()}))

        strength = _norm_strength(
            _first(row, _STRENGTH_COLUMNS, "") or parsed.get("strength_key", "")
        )
        form_key = str(
            _first(row, _FORM_COLUMNS, "") or parsed.get("form_key", "") or parsed.get("form_base", "")
        ).strip().upper()
        form_base = str(row.get("form_base", "") or "").strip().upper()
        if not form_base:
            form_base = form_key.split("|")[0]
        route = str(
            _first(row, _ROUTE_COLUMNS, "") or parsed.get("route", "")
        ).strip().upper()
        gcode = str(_first(row, _GCODE_COLUMNS, "")).strip()
        pack = str(
            _first(row, ("pack_key", "pack", "pack_size", "packSize"), "") or parsed.get("pack_key", "")
        ).strip().upper()
        pack_as_strength = ""
        if not strength and pack:
            pack_match = _NUM_UNIT_RE.search(pack)
            if pack_match and pack_match.group(2).upper() in _MASS_PACK_UNITS:
                pack_as_strength = _norm_strength(pack)
        brand_tag = str(row.get("brand_tag", "") or "").strip()

        ingredients_syn = tuple(sorted(normalize_ingredients(set(ingredients))))
        molecule_key = _molecule_ingredients(ingredients_syn)
        base_name_no_pack = _strip_pack_size(name, pack)
        brand_prefix = _brand_prefix(name, brand_tag)
        exact_signature = (ingredients, strength, form_key, route)
        synonym_signature = (ingredients_syn, strength, form_key, route)
        complete = bool(ingredients and strength and form_key and route)
        block = "".join(ingredients_syn)[:2] if ingredients_syn else "__"

        is_target = row.get("_is_target", row.get("is_target", False))
        prepared.append({
            **row,
            "_node_id": node_id,
            "_name": name,
            "_name_norm": _norm_name(name),
            "_ingredients": ingredients,
            "_ingredients_syn": ingredients_syn,
            "_strength": strength,
            "_form_key": form_key,
            "_form_base": form_base,
            "_route": route,
            "_gcode": gcode,
            "_pack": pack,
            "_pack_as_strength": pack_as_strength,
            "_base_name_no_pack": base_name_no_pack,
            "_molecule_key": molecule_key,
            "_brand_prefix": brand_prefix,
            "_sig_exact": exact_signature,
            "_sig_syn": synonym_signature,
            "_complete_sig": complete,
            "_block": block,
            "_structured_count": int(bool(strength)) + int(bool(form_key)) + int(bool(route)),
            "_has_irc_match": _truthy(_first(row, _IRC_COLUMNS, "")),
            "_is_target": bool(is_target),
        })
    return pd.DataFrame(prepared, index=work.index)


def _pair_weight(row_a, row_b):
    if row_a["_gcode"] and row_a["_gcode"] == row_b["_gcode"]:
        return W1_GCODE
    if row_a["_complete_sig"] and row_b["_complete_sig"] and row_a["_sig_exact"] == row_b["_sig_exact"]:
        return W2_L2_EXACT
    if row_a["_complete_sig"] and row_b["_complete_sig"] and row_a["_sig_syn"] == row_b["_sig_syn"]:
        return W3_L2_SYNONYM

    same_ingredients = (
        bool(row_a["_ingredients_syn"]) and row_a["_ingredients_syn"] == row_b["_ingredients_syn"]
    )
    same_form = bool(row_a["_form_base"]) and row_a["_form_base"] == row_b["_form_base"]
    same_route = bool(row_a["_route"]) and row_a["_route"] == row_b["_route"]

    if (
        same_ingredients
        and same_form
        and same_route
        and row_a["_strength"] == row_b["_strength"]
        and row_a["_pack"]
        and row_b["_pack"]
        and row_a["_pack"] != row_b["_pack"]
        and row_a["_base_name_no_pack"]
        and row_a["_base_name_no_pack"] == row_b["_base_name_no_pack"]
    ):
        return W5_PACK_SIZE

    strength_a = row_a["_strength"] or row_a["_pack_as_strength"]
    strength_b = row_b["_strength"] or row_b["_pack_as_strength"]
    if (
        same_ingredients
        and same_form
        and strength_a
        and strength_b
        and strength_within_tolerance(strength_a, strength_b)
    ):
        return W4_ING_FORM_STRENGTH

    same_molecule = bool(row_a["_molecule_key"]) and row_a["_molecule_key"] == row_b["_molecule_key"]
    if (
        same_molecule
        and same_form
        and same_route
        and row_a["_strength"]
        and row_b["_strength"]
        and row_a["_strength"] != row_b["_strength"]
    ):
        return W6_DIFFERENT_STRENGTH

    if (
        same_molecule
        and same_form
        and same_route
        and row_a["_brand_prefix"]
        and row_a["_brand_prefix"] == row_b["_brand_prefix"]
        and (
            not row_a["_strength"]
            or not row_b["_strength"]
            or strength_within_tolerance(row_a["_strength"], row_b["_strength"], tolerance=0.20)
        )
    ):
        return W7_BRAND_PREFIX
    return None


def generate_edges(df):
    rows = df if "_node_id" in df.columns and "_ingredients_syn" in df.columns else prepare_rows(df)
    if len(rows) < 2:
        return pd.DataFrame(columns=["node_a_row_id", "node_b_row_id", "weight"])

    records = rows.reset_index(drop=True).to_dict("records")
    block_groups = defaultdict(list)
    gcode_groups = defaultdict(list)
    molecule_groups = defaultdict(list)
    for position, row in enumerate(records):
        block_groups[row["_block"]].append(position)
        if row["_gcode"]:
            gcode_groups[row["_gcode"]].append(position)
        if row["_molecule_key"]:
            molecule_groups[(row["_molecule_key"], row["_form_base"], row["_route"])].append(position)

    best = {}
    group_lists = list(block_groups.values()) + list(gcode_groups.values()) + list(molecule_groups.values())
    for group in group_lists:
        if len(group) < 2:
            continue
        for position_a, position_b in combinations(group, 2):
            weight = _pair_weight(records[position_a], records[position_b])
            if weight is None:
                continue
            key = (position_a, position_b) if position_a < position_b else (position_b, position_a)
            if weight > best.get(key, 0.0):
                best[key] = weight

    if not best:
        return pd.DataFrame(columns=["node_a_row_id", "node_b_row_id", "weight"])

    edges = [
        {
            "node_a_row_id": records[position_a]["_node_id"],
            "node_b_row_id": records[position_b]["_node_id"],
            "weight": weight,
        }
        for (position_a, position_b), weight in best.items()
    ]
    out = pd.DataFrame(edges, columns=["node_a_row_id", "node_b_row_id", "weight"])
    return out.sort_values(["node_a_row_id", "node_b_row_id"], kind="stable").reset_index(drop=True)


def build_clusters(edges, threshold=0.85, nodes=None):
    graph = nx.Graph()
    if nodes is not None:
        graph.add_nodes_from(str(node) for node in nodes)
    if len(edges):
        filtered = edges[edges["weight"] >= threshold]
        for row in filtered.itertuples(index=False):
            graph.add_edge(str(row.node_a_row_id), str(row.node_b_row_id), weight=float(row.weight))

    groups = []
    for component in nx.connected_components(graph):
        ordered = sorted(component, key=str)
        if len(ordered) == 1:
            groups.append(ordered)
            continue
        subgroups = []
        for node in ordered:
            for subgroup in subgroups:
                if all(
                    graph.has_edge(node, other)
                    and graph[node][other].get("weight", 0.0) >= threshold
                    for other in subgroup
                ):
                    subgroup.append(node)
                    break
            else:
                subgroups.append([node])
        groups.extend(subgroups)

    groups.sort(key=lambda group: group[0])
    clusters = {}
    for cluster_id, group in enumerate(groups):
        for node in group:
            clusters[node] = cluster_id
    return clusters


def _row_name(row):
    return str(_first(row, _NAME_COLUMNS, "")).strip()


def _row_gcode(row):
    return str(_first(row, _GCODE_COLUMNS, "")).strip()


def _row_irc(row):
    return _truthy(_first(row, _IRC_COLUMNS, ""))


def select_canonical_row(cluster_rows):
    if cluster_rows is None or len(cluster_rows) == 0:
        return None
    records = cluster_rows.to_dict("records")
    if "_name_norm" in cluster_rows.columns:
        normalized = cluster_rows["_name_norm"].astype(str).tolist()
    else:
        normalized = [_norm_name(_row_name(row)) for row in records]
    frequency = pd.Series(normalized).value_counts().to_dict()

    best_row = None
    best_key = None
    for index, row in enumerate(records):
        name_norm = normalized[index]
        has_irc = _row_irc(row)
        has_gcode = bool(_row_gcode(row))
        strength = str(_first(row, _STRENGTH_COLUMNS, "")).strip()
        form = str(_first(row, _FORM_COLUMNS, "")).strip()
        route = str(_first(row, _ROUTE_COLUMNS, "")).strip()
        completeness = int(bool(strength)) + int(bool(form)) + int(bool(route))
        node_id = str(row.get("_node_id", index))
        key = (
            0 if has_irc else 1,
            0 if has_gcode else 1,
            -int(frequency.get(name_norm, 0)),
            -completeness,
            name_norm,
            node_id,
        )
        if best_key is None or key < best_key:
            best_key = key
            best_row = row
    return best_row


def select_canonical_name(cluster_rows):
    row = select_canonical_row(cluster_rows)
    if row is None:
        return ""
    return _row_name(row)
