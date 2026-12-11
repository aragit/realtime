#!/usr/bin/env python3
"""Build deterministic graph-resolution drug master and mapping deliverables."""

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

import networkx as nx
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
for path in (ROOT, ROOT / "src"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from drug_norm.graph_resolution import (  # noqa: E402
    WEIGHT_METHODS,
    build_clusters,
    generate_edges,
    prepare_rows,
    select_canonical_row,
)
from drug_norm.scope import classify_out_of_scope_detail  # noqa: E402
from drug_norm.text_norm import clean_name  # noqa: E402

CATEGORIES = ("drug", "supplement", "cosmetic", "device", "cleaning_product", "food")
NON_SEARCHABLE = {"cleaning_product", "food"}
DRUG_SCOPE_REASONS = {"radiopharmaceutical", "vaccine_biologic", "veterinary"}

MASTER_COLUMNS = [
    "canonical_id",
    "preferred_name",
    "ingredients",
    "strength",
    "form",
    "route",
    "cluster_size",
    "has_irc_match",
    "category",
    "is_searchable",
    "pack_size_variants",
    "strength_variants",
    "brand_variants",
]
MAPPING_COLUMNS = [
    "tamin_wsSrvCode",
    "raw_tamin_name",
    "canonical_id",
    "match_method",
    "match_confidence",
    "bucket",
    "category",
    "is_searchable",
    "parent_concept_id",
]


def read_csv(path):
    return pd.read_csv(path, dtype=str, keep_default_na=False)


def normalize_code(value):
    text = str(value).strip()
    if not text:
        return ""
    return text.lstrip("0") or "0"


def find_variants(artifact_dir):
    artifact_dir = Path(artifact_dir)
    for candidate in (
        artifact_dir / "deliverable" / "doctor_code_variants.csv",
        artifact_dir / "doctor_code_variants.csv",
    ):
        if candidate.exists():
            return candidate
    raise FileNotFoundError(f"doctor_code_variants.csv not found under {artifact_dir}")


def load_inputs(artifact_dir):
    artifact_dir = Path(artifact_dir)
    source_path = find_variants(artifact_dir)
    variants = read_csv(source_path)
    processed = variants[
        variants["scope_disposition"].isin(["in_scope_drug", "needs_review"])
    ].copy()
    processed["_is_target"] = True

    registry_codes = set()
    registry_path = artifact_dir / "registry_codes_parsed.csv"
    if registry_path.exists():
        registry = read_csv(registry_path)
        registry_codes = {
            normalize_code(code) for code in registry["generic_code"].tolist() if str(code).strip()
        }
    processed["has_irc_match"] = processed["gSrvCode"].map(
        lambda code: normalize_code(code) in registry_codes
    )

    target_mask = (
        (variants["scope_disposition"] == "in_scope_drug") & (variants["l2_concept_id"] == "")
    ) | (variants["scope_disposition"] == "needs_review")
    reference_mask = (
        (variants["scope_disposition"] == "in_scope_drug") & (variants["l2_concept_id"] != "")
    )
    source_info = {
        "source_file": str(source_path),
        "total_rows_input": int(len(variants)),
        "source_scope_disposition_counts": {
            key: int(value)
            for key, value in variants["scope_disposition"].value_counts().items()
        },
        "out_of_scope_excluded_count": int(
            (variants["scope_disposition"] == "out_of_scope").sum()
        ),
        "target_rows_requiring_mapping": int(target_mask.sum()),
        "reference_rows": int(reference_mask.sum()),
    }
    return processed, variants.iloc[0:0].copy(), registry_codes, source_info


def _bucket_label(value):
    text = str(value).strip().upper()
    if text == "A":
        return "A"
    if text == "U":
        return "U"
    return "review"


def _join_ingredients(row):
    ingredients = row.get("_ingredients_syn") or row.get("_ingredients") or ()
    return " / ".join(str(item) for item in ingredients)


def _path_confidence(graph, source, target):
    try:
        path = nx.shortest_path(graph, source=source, target=target)
    except (nx.NetworkXNoPath, nx.NodeNotFound):
        return None
    return min(float(graph[left][right]["weight"]) for left, right in zip(path, path[1:]))


def _category_for_row(row):
    reason = str(row.get("scope_reason", "")).strip()
    if reason in CATEGORIES:
        return reason
    if reason in DRUG_SCOPE_REASONS:
        return "drug"
    if reason == "unknown_non_drug":
        return None

    name = row.get("_name") or row.get("name_raw") or row.get("name") or ""
    detail = classify_out_of_scope_detail({"name": name})
    if not detail:
        return None
    found = detail["scope_reason"]
    if found in CATEGORIES:
        return found
    if found in DRUG_SCOPE_REASONS:
        return "drug"
    return None


def _is_searchable(category):
    return "FALSE" if category in NON_SEARCHABLE else "TRUE"


def _strength_value(value):
    match = re.search(r"(\d+(?:\.\d+)?)", str(value or ""))
    return float(match.group(1)) if match else -1.0


def _json_list(items):
    return json.dumps(items, ensure_ascii=False)


def _variant_records(rows, field):
    seen = set()
    out = []
    for row in rows:
        value = str(row.get(field, "") or "").strip()
        ws = str(row.get("wsSrvCode", "") or "").strip()
        key = (value, ws)
        if value and key not in seen:
            seen.add(key)
            out.append((value, ws))
    return out


def _parent_groups(prepared, node_to_canonical):
    target_rows = prepared[prepared["_is_target"].astype(bool)]
    target_rows = target_rows[target_rows["_molecule_key"].map(len) > 0]
    parent_by_node = {}
    variants_by_parent = {}
    group_by_node = {}
    for key, group in target_rows.groupby(
        ["_molecule_key", "_form_base", "_route"], sort=False, dropna=False
    ):
        records = group.to_dict("records")
        strengths = [str(record.get("_strength", "")).strip() for record in records]
        strengths = [strength for strength in strengths if strength]
        if len(records) < 2 or not strengths:
            continue
        parent_row = sorted(
            records,
            key=lambda record: (
                -_strength_value(record.get("_strength", "")),
                clean_name(record.get("_name", "")).upper(),
                str(record.get("_node_id", "")),
            ),
        )[0]
        parent_node = parent_row["_node_id"]
        parent_id = node_to_canonical.get(parent_node, "")
        if not parent_id:
            continue
        variants = [
            {
                "strength": str(record.get("_strength", "")).strip(),
                "tamin_wsSrvCode": str(record.get("wsSrvCode", "")).strip(),
            }
            for record in sorted(
                records,
                key=lambda record: (
                    _strength_value(record.get("_strength", "")),
                    str(record.get("wsSrvCode", "")),
                ),
            )
        ]
        group_key = "|".join(str(part) for part in key)
        for record in records:
            parent_by_node[record["_node_id"]] = parent_id
            group_by_node[record["_node_id"]] = group_key
        variants_by_parent[group_key] = variants
    return parent_by_node, variants_by_parent, group_by_node


def build_graph_deliverables(target, reference=None, threshold=0.85):
    target = target.copy()
    if reference is None:
        reference = target.iloc[0:0].copy()
    else:
        reference = reference.copy()
    target["_is_target"] = True
    reference["_is_target"] = False

    combined = pd.concat([target, reference], ignore_index=True, sort=False)
    prepared = prepare_rows(combined)
    prepared["_category"] = [
        _category_for_row(row) for row in prepared.to_dict("records")
    ]

    edges = generate_edges(prepared)
    clusters = build_clusters(edges, threshold=threshold, nodes=prepared["_node_id"].tolist())

    graph = nx.Graph()
    graph.add_nodes_from(prepared["_node_id"].tolist())
    if len(edges):
        for row in edges[edges["weight"] >= threshold].itertuples(index=False):
            graph.add_edge(str(row.node_a_row_id), str(row.node_b_row_id), weight=float(row.weight))

    target_ids = set(prepared.loc[prepared["_is_target"].astype(bool), "_node_id"].tolist())
    membership = defaultdict(list)
    for node_id, cluster_id in clusters.items():
        membership[cluster_id].append(node_id)

    cluster_rows = {}
    for cluster_id, node_ids in membership.items():
        if not any(node_id in target_ids for node_id in node_ids):
            continue
        rows = prepared[prepared["_node_id"].isin(node_ids)]
        cluster_rows[cluster_id] = select_canonical_row(rows)

    ordered_clusters = sorted(
        cluster_rows.items(),
        key=lambda item: (
            clean_name(item[1].get("_name", "")).upper(),
            str(item[1].get("_node_id", "")),
        ),
    )
    canonical_by_cluster = {
        cluster_id: f"DRUG_{index:06d}"
        for index, (cluster_id, _row) in enumerate(ordered_clusters, start=1)
    }
    node_to_canonical = {}
    for cluster_id, canonical_id in canonical_by_cluster.items():
        for node_id in membership[cluster_id]:
            node_to_canonical[node_id] = canonical_id

    parent_by_node, strength_variants_by_parent, group_by_node = _parent_groups(
        prepared, node_to_canonical
    )

    master_rows = []
    canonical_node_by_cluster = {}
    for cluster_id, canonical_row in ordered_clusters:
        node_ids = membership[cluster_id]
        rows = prepared[prepared["_node_id"].isin(node_ids)]
        records = rows.to_dict("records")
        canonical_node_by_cluster[cluster_id] = canonical_row["_node_id"]

        pack_items = _variant_records(
            sorted(records, key=lambda record: (str(record.get("_pack", "")), str(record.get("wsSrvCode", "")))),
            "_pack",
        )
        pack_variants = (
            [{"pack_size": value, "tamin_wsSrvCode": ws} for value, ws in pack_items]
            if len({value for value, _ws in pack_items}) > 1
            else []
        )

        group_keys = {
            group_by_node[record["_node_id"]]
            for record in records
            if record["_node_id"] in group_by_node
        }
        strength_items = []
        seen_strength = set()
        for group_key in sorted(group_keys):
            for item in strength_variants_by_parent.get(group_key, []):
                key = (item["strength"], item["tamin_wsSrvCode"])
                if key not in seen_strength:
                    seen_strength.add(key)
                    strength_items.append(item)
        strength_items.sort(key=lambda item: (_strength_value(item["strength"]), item["tamin_wsSrvCode"]))

        brand_variants = sorted(
            {
                str(record.get("_brand_prefix", "")).strip()
                for record in records
                if str(record.get("_brand_prefix", "")).strip()
            }
        )

        target_records = [record for record in records if record.get("_is_target")]
        target_categories = [
            record["_category"] for record in target_records if record.get("_category")
        ]
        non_searchable = next(
            (category for category in target_categories if category in NON_SEARCHABLE), None
        )
        category = (
            non_searchable
            or canonical_row.get("_category")
            or (Counter(target_categories).most_common(1)[0][0] if target_categories else None)
        )
        category_text = category or "drug"

        master_rows.append({
            "canonical_id": canonical_by_cluster[cluster_id],
            "preferred_name": str(canonical_row.get("_name", "")).strip(),
            "ingredients": _join_ingredients(canonical_row),
            "strength": str(canonical_row.get("_strength", "")).strip(),
            "form": str(canonical_row.get("_form_key", "") or canonical_row.get("_form_base", "")).strip(),
            "route": str(canonical_row.get("_route", "")).strip(),
            "cluster_size": int(len(node_ids)),
            "has_irc_match": bool(rows["_has_irc_match"].astype(bool).any()),
            "category": category_text,
            "is_searchable": _is_searchable(category_text),
            "pack_size_variants": _json_list(pack_variants),
            "strength_variants": _json_list(strength_items),
            "brand_variants": _json_list(brand_variants),
        })
    master = pd.DataFrame(master_rows, columns=MASTER_COLUMNS)

    mapping_rows = []
    target_prepared = prepared[prepared["_is_target"].astype(bool)]
    for row in target_prepared.to_dict("records"):
        node_id = row["_node_id"]
        cluster_id = clusters[node_id]
        canonical_node = canonical_node_by_cluster[cluster_id]
        if node_id == canonical_node:
            method = "canonical"
            confidence = 1.0
        elif graph.has_edge(node_id, canonical_node):
            confidence = float(graph[node_id][canonical_node]["weight"])
            method = WEIGHT_METHODS.get(confidence, "W_transitive")
        else:
            confidence = _path_confidence(graph, node_id, canonical_node)
            method = "W_transitive" if confidence is not None else "component_member"
            confidence = confidence if confidence is not None else threshold
        category = row.get("_category") or "drug"
        mapping_rows.append({
            "tamin_wsSrvCode": str(row.get("wsSrvCode", "")).strip(),
            "raw_tamin_name": str(row.get("_name", "")).strip(),
            "canonical_id": canonical_by_cluster[cluster_id],
            "match_method": method,
            "match_confidence": round(confidence, 2),
            "bucket": _bucket_label(row.get("bucket", "")),
            "category": category,
            "is_searchable": _is_searchable(category),
            "parent_concept_id": parent_by_node.get(node_id, ""),
        })
    mapping = pd.DataFrame(mapping_rows, columns=MAPPING_COLUMNS)

    if len(mapping) != len(combined):
        raise ValueError(f"mapping rows {len(mapping)} != processed rows {len(combined)}")
    if mapping["tamin_wsSrvCode"].duplicated().any():
        raise ValueError("duplicate tamin_wsSrvCode in mapping")
    if master["canonical_id"].duplicated().any():
        raise ValueError("duplicate canonical_id in master")
    if not set(mapping["canonical_id"]).issubset(set(master["canonical_id"])):
        raise ValueError("mapping references a canonical_id absent from master")

    total_rows = int(len(combined))
    canonical_count = int(len(master))
    sizes = master["cluster_size"].astype(int)
    size_buckets = {
        "size_1": int((sizes == 1).sum()),
        "size_2_to_5": int(((sizes >= 2) & (sizes <= 5)).sum()),
        "size_6_to_20": int(((sizes >= 6) & (sizes <= 20)).sum()),
        "size_20_plus": int((sizes > 20).sum()),
    }
    top_clusters = (
        master.sort_values(["cluster_size", "preferred_name"], ascending=[False, True])
        .head(10)
        .to_dict("records")
    )
    category_counts = {
        category: int((mapping["category"] == category).sum()) for category in CATEGORIES
    }
    summary = {
        "threshold": float(threshold),
        "total_rows_processed": total_rows,
        "unmapped_target_rows": int(len(target)),
        "reference_rows": int(len(reference)),
        "edges": int(len(edges)),
        "edges_above_threshold": int((edges["weight"] >= threshold).sum()) if len(edges) else 0,
        "total_canonical_ids_generated": canonical_count,
        "merge_rate": round(1 - (canonical_count / total_rows), 6) if total_rows else 0.0,
        "clusters_by_size": size_buckets,
        "top_10_largest_clusters": [
            {
                "canonical_id": row["canonical_id"],
                "canonical_name": row["preferred_name"],
                "size": int(row["cluster_size"]),
            }
            for row in top_clusters
        ],
        "mapping_rows": int(len(mapping)),
        "is_searchable_counts": {
            "TRUE": int((mapping["is_searchable"] == "TRUE").sum()),
            "FALSE": int((mapping["is_searchable"] == "FALSE").sum()),
        },
        "category_counts": category_counts,
        "null_category_count": int((mapping["category"] == "NULL").sum()),
        "cleaning_product_rows_in_master": int((master["category"] == "cleaning_product").sum()),
        "cleaning_product_searchable_count": int(
            ((mapping["category"] == "cleaning_product") & (mapping["is_searchable"] == "TRUE")).sum()
        ),
        "match_method_counts": {
            key: int(value) for key, value in mapping["match_method"].value_counts().items()
        },
        "edge_method_counts": {
            WEIGHT_METHODS.get(round(float(weight), 2), f"weight_{weight}"): int(count)
            for weight, count in edges["weight"].value_counts().items()
        } if len(edges) else {},
        "bucket_counts": {
            key: int(value) for key, value in mapping["bucket"].value_counts().items()
        },
    }
    return master, mapping, summary


def write_deliverables(master, mapping, out_dir):
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    master_path = out_dir / "drug_master.csv"
    mapping_path = out_dir / "drug_mapping.csv"
    master.to_csv(master_path, index=False, encoding="utf-8-sig")
    mapping.to_csv(mapping_path, index=False, encoding="utf-8-sig")
    return master_path, mapping_path


def _sample_payload(mapping, master, name_pattern, limit=5, require_parent=False):
    selected = mapping[
        mapping["raw_tamin_name"].str.contains(name_pattern, case=False, na=False, regex=False)
    ]
    if require_parent:
        selected = selected[selected["parent_concept_id"] != ""]
    selected = selected.head(limit)
    master_by_id = master.set_index("canonical_id").to_dict("index")
    payload = []
    for row in selected.to_dict("records"):
        master_row = master_by_id.get(row["canonical_id"], {})
        payload.append({
            "tamin_wsSrvCode": row["tamin_wsSrvCode"],
            "raw_tamin_name": row["raw_tamin_name"],
            "canonical_id": row["canonical_id"],
            "parent_concept_id": row["parent_concept_id"],
            "category": row["category"],
            "is_searchable": row["is_searchable"],
            "pack_size_variants": master_row.get("pack_size_variants", "[]"),
            "strength_variants": master_row.get("strength_variants", "[]"),
            "brand_variants": master_row.get("brand_variants", "[]"),
        })
    return payload


def _samples(master, mapping):
    aban = _sample_payload(mapping, master, "ABAN BLEACHING", limit=5)
    htp = _sample_payload(mapping, master, "5-HTP CAPSULE", limit=5, require_parent=True)
    eco = _sample_payload(mapping, master, "4 ECO", limit=3)
    return {
        "aban_bleaching_liquid": aban,
        "htp_family": htp,
        "eco_dishwasher_family": eco,
        "aban_unique_canonical_ids": sorted({row["canonical_id"] for row in aban}),
        "htp_unique_parent_ids": sorted({row["parent_concept_id"] for row in htp}),
        "htp_unique_canonical_ids": sorted({row["canonical_id"] for row in htp}),
        "eco_all_non_searchable": all(row["is_searchable"] == "FALSE" for row in eco),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="Export deterministic graph-resolution drug deliverables")
    parser.add_argument("--artifacts", default=str(ROOT / "out_v2_full"))
    parser.add_argument("--out", default=str(ROOT / "out_v3_full" / "deliverable"))
    parser.add_argument("--threshold", type=float, default=0.85)
    args = parser.parse_args(argv)

    target, reference, _registry_codes, source_info = load_inputs(args.artifacts)
    processed = pd.concat([target, reference], ignore_index=True, sort=False)
    master, mapping, summary = build_graph_deliverables(processed, None, threshold=args.threshold)
    summary.update(source_info)
    summary["unmapped_target_rows"] = source_info["target_rows_requiring_mapping"]
    summary["generate_edges_input_file"] = source_info["source_file"]
    summary["generate_edges_input_rows"] = int(len(processed))
    summary["generate_edges_input_scope_disposition_counts"] = {
        key: int(value) for key, value in processed["scope_disposition"].value_counts().items()
    }
    summary["out_of_scope_present_in_generate_edges_input"] = bool(
        (processed["scope_disposition"] == "out_of_scope").any()
    )

    out_dir = Path(args.out)
    write_deliverables(master, mapping, out_dir)
    (out_dir / "graph_resolution_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    verification = dict(summary)
    verification["samples"] = _samples(master, mapping)
    (out_dir / "task_c_verification.json").write_text(
        json.dumps(verification, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(verification, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
