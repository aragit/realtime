#!/usr/bin/env python3
"""Thin wrapper for Sakhad evaluation (defaults to --source sakhad)."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
for path in (ROOT, ROOT / "src", SCRIPTS):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import evaluate_v4  # noqa: E402


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--source" not in argv:
        argv = ["--source", "sakhad", *argv]
    return evaluate_v4.main(argv)


if __name__ == "__main__":
    raise SystemExit(main())
