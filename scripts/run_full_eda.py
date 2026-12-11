#!/usr/bin/env python3
"""Run the deterministic EDA/profiling pipeline."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from drug_norm.cli import main

if __name__ == "__main__":
    sys.exit(main(["eda", *sys.argv[1:]]))
