#!/usr/bin/env python3
"""Export 50 stratified gSrvCode groups."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from drug_norm.cli import main

if __name__ == "__main__":
    sys.exit(main(["groups", *sys.argv[1:]]))
