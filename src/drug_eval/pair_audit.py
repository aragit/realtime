"""Deterministic pair audit for a v4 deliverable directory.

Candidate pairs come only from two groupings: normalized name and non-empty
registry_generic_code.  No full cross-product of the mapping is built.
"""

import json
import re
from itertools import combinations
from pathlib import Path

import pandas as pd

from drug_norm.name_key import normalized_name
from drug_norm.sakhad_reseed import sakhad_identity_key

QUEUE_CAP = 500
QUEUE_COLUMNS = [
    "rule",
    "severity",
    "left_tamin_code",
    "right_tamin_code",
    "left_canonical_id",
    "right_canonical_id",
    "left_name",
    "right_name",
    "left_registry_code",
    "right_registry_code",
    "left_category",
    "right_category",
    "jaccard",
    "reason",
]
_TOKEN_RE = re.compile(r"[a-z0-9]+", re.IGNORECASE)


def _read(path):
    return pd.read_csv(path, dtype=str, keep_default_na=False)


def _tokens(text):
    return frozenset(
        token.casefold()
        for token in _TOKEN_RE.findall(str(text))
        if len(token) > 1
    )


def _jaccard(left, right):
    union = left | right
    return len(left & right) / len(union) if union else 0.0


def _queue_row(left, right, jaccard):
    return {
        "rule": "high_token_jaccard",
        "severity": "review",
        "left_tamin_code": left.get("tamin_wsSrvCode", ""),
        "right_tamin_code": right.get("tamin_wsSrvCode", ""),
        "left_canonical_id": left.get("canonical_id", ""),
        "right_canonical_id": right.get("canonical_id", ""),
        "left_name": left.get("raw_tamin_name", ""),
        "right_name": right.get("raw_tamin_name", ""),
        "left_registry_code": left.get("registry_generic_code", ""),
        "right_registry_code": right.get("registry_generic_code", ""),
        "left_category": left.get("category", ""),
        "right_category": right.get("category", ""),
        "jaccard": f"{jaccard:.6f}",
        "reason": f"token Jaccard {jaccard:.3f} >= 0.90",
    }


def _candidate_groups(frame, column):
    if column not in frame:
        return []
    grouped = frame.groupby(column, sort=True)
    return [
        group.sort_values("tamin_wsSrvCode", kind="stable")
        for _key, group in grouped
        if len(group) > 1
    ]


def _build_tamin_pair_audit(out_dir, eval_dir):
    out_dir = Path(out_dir)
    eval_dir = Path(eval_dir)
    eval_dir.mkdir(parents=True, exist_ok=True)

    mapping = _read(out_dir / "mapping.csv")
    frame = mapping.copy()
    has_names = "raw_tamin_name" in frame
    if has_names:
        frame["_norm"] = frame["raw_tamin_name"].map(normalized_name)

    counts = {
        "same_normalized_name_split_groups": 0,
        "same_registry_code_split_groups": 0,
        "high_jaccard_pairs": 0,
    }
    hard_failures = []

    if has_names:
        name_groups = frame.groupby("_norm", sort=True)["canonical_id"].nunique()
        name_splits = int((name_groups > 1).sum())
    else:
        name_splits = 0
    counts["same_normalized_name_split_groups"] = name_splits
    if name_splits:
        hard_failures.append(
            f"same normalized_name split across canonicals: {name_splits} group(s)"
        )

    registry = None
    if "registry_generic_code" in frame:
        registry = frame.copy()
        registry["_registry_code"] = (
            registry["registry_generic_code"].astype(str).str.strip()
        )
        registry = registry[registry["_registry_code"] != ""]
        registry_groups = registry.groupby("_registry_code", sort=True)[
            "canonical_id"
        ].nunique()
        registry_splits = int((registry_groups > 1).sum())
    else:
        registry_splits = 0
    counts["same_registry_code_split_groups"] = registry_splits
    if registry_splits:
        hard_failures.append(
            "same registry_generic_code split across canonicals: "
            f"{registry_splits} group(s)"
        )

    queue = []
    seen_pairs = set()
    groups = _candidate_groups(frame, "_norm") if has_names else []
    if registry is not None:
        groups += _candidate_groups(registry, "_registry_code")

    for group in groups:
        rows = group.to_dict("records")
        for left, right in combinations(rows, 2):
            left_code = left.get("tamin_wsSrvCode", "")
            right_code = right.get("tamin_wsSrvCode", "")
            pair_key = tuple(sorted((left_code, right_code)))
            if pair_key in seen_pairs:
                continue
            jaccard = _jaccard(
                _tokens(left.get("raw_tamin_name", "")),
                _tokens(right.get("raw_tamin_name", "")),
            )
            if jaccard < 0.9:
                continue
            seen_pairs.add(pair_key)
            queue.append(_queue_row(left, right, jaccard))
            if len(queue) >= QUEUE_CAP:
                break
        if len(queue) >= QUEUE_CAP:
            break

    counts["high_jaccard_pairs"] = len(queue)
    queue_frame = pd.DataFrame(queue, columns=QUEUE_COLUMNS)
    queue_path = eval_dir / "pair_review_queue.csv"
    queue_frame.to_csv(queue_path, index=False, encoding="utf-8-sig")

    result = {
        "passed_hard_gates": not hard_failures,
        "passed": not hard_failures,
        "hard_failures": hard_failures,
        "counts": counts,
        "queue_rows": int(len(queue_frame)),
        "queue_cap": QUEUE_CAP,
        "queue_path": str(queue_path),
    }
    (eval_dir / "pair_audit.json").write_text(
        json.dumps(result, indent=2), encoding="utf-8"
    )
    return result


SAKHAD_QUEUE_COLUMNS = [
    "rule",
    "severity",
    "left_drug_code",
    "right_drug_code",
    "left_canonical_id",
    "right_canonical_id",
    "left_name",
    "right_name",
    "left_category",
    "right_category",
    "jaccard",
    "reason",
]


def _sakhad_identity(record):
    return sakhad_identity_key({
        "raw_code": record.get("drug_code", ""),
        "raw_name": record.get("raw_name", ""),
        "parent_code": record.get("parent_code", ""),
    })


def _build_sakhad_pair_audit(out_dir, eval_dir):
    out_dir = Path(out_dir)
    eval_dir = Path(eval_dir)
    eval_dir.mkdir(parents=True, exist_ok=True)

    mapping = _read(out_dir / "mapping.csv")
    frame = mapping.copy()
    frame["_norm"] = frame["raw_name"].map(normalized_name)
    frame["_identity"] = frame.apply(_sakhad_identity, axis=1)

    identity_groups = frame.groupby("_identity", sort=True)["canonical_id"].nunique()
    identity_splits = int((identity_groups > 1).sum())
    name_groups = frame.groupby("_norm", sort=True)["canonical_id"].nunique()
    name_splits = int((name_groups > 1).sum())

    hard_failures = []
    if identity_splits:
        hard_failures.append(
            "same Sakhad identity_key split across canonicals: "
            f"{identity_splits} group(s)"
        )

    counts = {
        "same_normalized_name_split_groups": name_splits,
        "same_identity_key_split_groups": identity_splits,
        "high_jaccard_pairs": 0,
        "note": (
            "normalized-name splits are informational for Sakhad because "
            "parent_then_name and strength buckets may legitimately split a name"
        ),
    }

    queue = []
    seen_pairs = set()
    candidate_groups = [
        group.sort_values("drug_code", kind="stable")
        for _key, group in frame.groupby("_norm", sort=True)
        if len(group) > 1
    ]
    for group in candidate_groups:
        rows = group.to_dict("records")
        for left, right in combinations(rows, 2):
            left_code = left.get("drug_code", "")
            right_code = right.get("drug_code", "")
            pair_key = tuple(sorted((left_code, right_code)))
            if pair_key in seen_pairs:
                continue
            jaccard = _jaccard(
                _tokens(left.get("raw_name", "")),
                _tokens(right.get("raw_name", "")),
            )
            if jaccard < 0.9:
                continue
            seen_pairs.add(pair_key)
            queue.append({
                "rule": "high_token_jaccard",
                "severity": "review",
                "left_drug_code": left_code,
                "right_drug_code": right_code,
                "left_canonical_id": left.get("canonical_id", ""),
                "right_canonical_id": right.get("canonical_id", ""),
                "left_name": left.get("raw_name", ""),
                "right_name": right.get("raw_name", ""),
                "left_category": left.get("category", ""),
                "right_category": right.get("category", ""),
                "jaccard": f"{jaccard:.6f}",
                "reason": f"token Jaccard {jaccard:.3f} >= 0.90",
            })
            if len(queue) >= QUEUE_CAP:
                break
        if len(queue) >= QUEUE_CAP:
            break

    counts["high_jaccard_pairs"] = len(queue)
    queue_frame = pd.DataFrame(queue, columns=SAKHAD_QUEUE_COLUMNS)
    queue_path = eval_dir / "pair_review_queue.csv"
    queue_frame.to_csv(queue_path, index=False, encoding="utf-8-sig")

    result = {
        "source": "sakhad",
        "passed_hard_gates": not hard_failures,
        "passed": not hard_failures,
        "hard_failures": hard_failures,
        "counts": counts,
        "queue_rows": int(len(queue_frame)),
        "queue_cap": QUEUE_CAP,
        "queue_path": str(queue_path),
    }
    (eval_dir / "pair_audit.json").write_text(
        json.dumps(result, indent=2), encoding="utf-8"
    )
    return result


def build_pair_audit(out_dir, eval_dir, source="tamin"):
    """Source-aware pair audit; Tamin keeps the original hard gates."""
    if source == "sakhad":
        return _build_sakhad_pair_audit(out_dir, eval_dir)
    return _build_tamin_pair_audit(out_dir, eval_dir)
