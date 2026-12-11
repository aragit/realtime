"""Command-line interface for the drug normalization/audit toolkit."""

import argparse
import json
import sys
from pathlib import Path

from .audit import run_audit
from .eda import DEFAULT_SHEET, run_eda
from .groups import run_export_groups
from .inheritance import METHOD_AMBIGUOUS, METHOD_INHERITED, resolve_self_referential
from .io_loader import load_tamin
from .parser import parse_name
from .scope import (
    apply_scope_disposition,
    build_out_of_scope_register,
    classify_scope,
    classify_scope_rows,
    scope_summary,
)
from .selftest import run_selftest

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _find_raw(name):
    for p in (
        PROJECT_ROOT / name,
        PROJECT_ROOT / "data" / "raw" / name,
        PROJECT_ROOT / "claude" / name,
    ):
        if p.exists():
            return str(p)
    return str(PROJECT_ROOT / name)


def build_parser():
    ap = argparse.ArgumentParser(prog="drug-norm", description="Drug list EDA and L2 audit toolkit")
    sub = ap.add_subparsers(dest="command", required=True)

    audit = sub.add_parser("audit", help="Run the full L2 audit pipeline")
    audit.add_argument("--tamin", default=_find_raw("Tamin-drugs.xlsx"))
    audit.add_argument("--sheet", default=None)
    audit.add_argument("--pdf", default=_find_raw("26.pdf"))
    audit.add_argument("--registry-csv", default=None)
    audit.add_argument("--out", default=str(PROJECT_ROOT / "artifacts" / "audit_out"))
    audit.add_argument("--fill-coverage", action="store_true")

    eda = sub.add_parser("eda", help="Run the deterministic EDA/profiling pipeline")
    eda.add_argument("--tamin", default=_find_raw("Tamin-drugs.xlsx"))
    eda.add_argument("--sheet", default=DEFAULT_SHEET)
    eda.add_argument("--pdf", default=_find_raw("26.pdf"))
    eda.add_argument("--out", default=str(PROJECT_ROOT / "artifacts" / "eda_output"))

    groups = sub.add_parser("groups", help="Export 50 stratified gSrvCode groups")
    groups.add_argument("--tamin", default=_find_raw("Tamin-drugs.xlsx"))
    groups.add_argument("--sheet", default=DEFAULT_SHEET)
    groups.add_argument("--out", default=str(PROJECT_ROOT / "artifacts" / "group_export"))

    inheritance = sub.add_parser("inheritance", help="Resolve empty gSrvCode rows from identical-name child rows")
    inheritance.add_argument("--tamin", default=_find_raw("Tamin-drugs.xlsx"))
    inheritance.add_argument("--sheet", default=None)
    inheritance.add_argument("--out", default=str(PROJECT_ROOT / "artifacts" / "inheritance"))

    scope = sub.add_parser("scope-audit", help="Export the explicit out-of-scope register and summary")
    scope.add_argument("--tamin", default=_find_raw("Tamin-drugs.xlsx"))
    scope.add_argument("--sheet", default=None)
    scope.add_argument("--out", default=str(PROJECT_ROOT / "artifacts" / "scope_audit"))

    sub.add_parser("selftest", help="Run legacy parser/scope/coverage self-tests")
    return ap


def main(argv=None):
    args = build_parser().parse_args(argv)
    if args.command == "audit":
        run_audit(args.tamin, args.out, sheet=args.sheet, pdf=args.pdf,
                  registry_csv=args.registry_csv, fill_coverage=args.fill_coverage)
        return 0
    if args.command == "eda":
        run_eda(args.tamin, args.pdf, args.out, sheet=args.sheet)
        return 0
    if args.command == "groups":
        run_export_groups(args.tamin, args.out, sheet=args.sheet)
        return 0
    if args.command == "inheritance":
        df, _ = load_tamin(args.tamin, args.sheet)
        resolved, summary = resolve_self_referential(df, return_summary=True)
        out = Path(args.out)
        out.mkdir(parents=True, exist_ok=True)
        resolved[resolved.resolution_method == METHOD_INHERITED].to_csv(
            out / "inheritance_resolved.csv", index=False, encoding="utf-8-sig"
        )
        resolved[resolved.resolution_method == METHOD_AMBIGUOUS].to_csv(
            out / "inheritance_ambiguous.csv", index=False, encoding="utf-8-sig"
        )
        (out / "inheritance_summary.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"[inheritance] {summary}")
        return 0
    if args.command == "scope-audit":
        df, _ = load_tamin(args.tamin, args.sheet)
        parsed = [parse_name(n) for n in df["name"]]
        old_scope = [classify_scope(n, p, set())[0] for n, p in zip(df["name"], parsed)]
        non_drug = {"cosmetic_personal_care", "supplement_food", "device"}
        df["bucket"] = ["OUT_OF_SCOPE" if s in non_drug else "needs_review" for s in old_scope]
        details = classify_scope_rows(df["name"], parsed, old_scope)
        df = apply_scope_disposition(df, details)
        out = Path(args.out)
        out.mkdir(parents=True, exist_ok=True)
        build_out_of_scope_register(df).to_csv(
            out / "out_of_scope_register.csv", index=False, encoding="utf-8-sig"
        )
        summary = scope_summary(df)
        (out / "scope_summary.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"[scope-audit] {summary}")
        return 0
    if args.command == "selftest":
        return 1 if run_selftest() else 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
