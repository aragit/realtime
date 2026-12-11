"""Prompt-only LLM-as-judge support; no API is called by default."""

import json
import os
import random
from pathlib import Path

import pandas as pd

SEED = 20261205
LLM_ENV_KEYS = ("DRUG_EVAL_LLM_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY")


def _read(path):
    return pd.read_csv(path, dtype=str, keep_default_na=False)


def _evidence(mapping_row, master_row):
    return [dict(mapping_row), dict(master_row)]


def write_prompts(out_dir, eval_dir, sample=None, seed=SEED):
    out_dir = Path(out_dir)
    eval_dir = Path(eval_dir)
    eval_dir.mkdir(parents=True, exist_ok=True)
    mapping = _read(out_dir / "mapping.csv")
    master = _read(out_dir / "master.csv")
    spot_path = out_dir / "pharmacist_spotcheck.csv"

    if sample is None and spot_path.exists():
        source = _read(spot_path)
        source_name = "pharmacist_spotcheck.csv"
    else:
        size = int(sample if sample is not None else 250)
        source = mapping.sample(
            n=min(size, len(mapping)), random_state=seed
        ).reset_index(drop=True)
        source_name = "mapping.csv"
        source["stratum"] = "random_sample"
        source["reviewer_ok"] = ""

    master_idx = master.drop_duplicates("canonical_id").set_index("canonical_id")
    prompts_path = eval_dir / "llm_prompts.jsonl"
    count = 0
    with prompts_path.open("w", encoding="utf-8") as handle:
        for position, row in source.iterrows():
            canonical_id = str(row["canonical_id"])
            master_row = (
                master_idx.loc[canonical_id].to_dict()
                if canonical_id in master_idx.index
                else {}
            )
            prompt = {
                "id": f"eval_{position:06d}",
                "stratum": str(row.get("stratum", "")),
                "reviewer_ok": str(row.get("reviewer_ok", "")),
                "claim": {
                    "canonical_id": canonical_id,
                    "preferred_name": str(master_row.get("preferred_name", "")),
                    "category": str(row.get("category", "")),
                    "is_searchable": str(row.get("is_searchable", "")),
                    "registry_generic_code": str(row.get("registry_generic_code", "")),
                },
                "evidence_rows": _evidence(row.to_dict(), master_row),
                "question": {
                    "merge_ok": "Is this row correctly assigned to this canonical concept?",
                    "category_ok": "Is the assigned category clinically appropriate?",
                    "searchable_ok": "Should this row appear in clinical search results?",
                },
                "expected_schema": {
                    "verdict": "Y | N | UNCERTAIN",
                    "confidence": "number from 0 to 1",
                    "rationale": "short evidence-based explanation",
                },
            }
            handle.write(json.dumps(prompt, ensure_ascii=False) + "\n")
            count += 1

    result = {
        "prompts_path": str(prompts_path),
        "prompt_count": count,
        "source": source_name,
        "llm_called": False,
        "llm_note": "JSONL prompts only; no API call was made.",
    }
    (eval_dir / "llm_prompts_meta.json").write_text(
        json.dumps(result, indent=2), encoding="utf-8"
    )
    return result


def maybe_run_llm():
    """Return an explicit note instead of calling a provider."""
    if not any(os.environ.get(key) for key in LLM_ENV_KEYS):
        return "no LLM API key found; prompts only"
    return "LLM runner is not configured in this package; prompts only"


def aggregate_judgments(prompts_path, judgments_path, eval_dir):
    prompts = {}
    with Path(prompts_path).open(encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                item = json.loads(line)
                prompts[item["id"]] = item

    total = comparable = agreed = 0
    disagreements = []
    with Path(judgments_path).open(encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            judgment = json.loads(line)
            prompt = prompts.get(str(judgment.get("id", "")))
            if prompt is None:
                continue
            total += 1
            reviewer = str(prompt.get("reviewer_ok", "")).strip().upper()
            verdict = str(judgment.get("verdict", "")).strip().upper()
            if reviewer not in {"Y", "N"} or verdict not in {"Y", "N"}:
                continue
            comparable += 1
            if reviewer == verdict:
                agreed += 1
            else:
                disagreements.append({
                    "id": prompt["id"],
                    "reviewer_ok": reviewer,
                    "llm_verdict": verdict,
                    "confidence": judgment.get("confidence"),
                    "rationale": judgment.get("rationale", ""),
                })

    result = {
        "judgments_total": total,
        "comparable": comparable,
        "agreed": agreed,
        "agreement_rate": round(agreed / comparable, 4) if comparable else None,
        "disagreements": disagreements,
    }
    eval_dir = Path(eval_dir)
    eval_dir.mkdir(parents=True, exist_ok=True)
    (eval_dir / "llm_agreement.json").write_text(
        json.dumps(result, indent=2), encoding="utf-8"
    )
    return result
