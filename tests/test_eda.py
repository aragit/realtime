import json
from pathlib import Path

import pandas as pd

from drug_norm.eda import run_eda
from drug_norm.groups import run_export_groups

FIXTURE = Path(__file__).parent / "fixtures" / "sample_rows.csv"


def test_eda_on_fixture(tmp_path):
    out = tmp_path / "eda"
    summary = run_eda(FIXTURE, tmp_path / "missing.pdf", out)
    assert summary["dataset"]["rows"] == 6
    assert (out / "eda_summary.json").exists()
    assert (out / "eda_summary.md").exists()
    assert (out / "sample_slice.csv").exists()
    data = json.loads((out / "eda_summary.json").read_text(encoding="utf-8"))
    assert data["duplicates"]["exact_duplicate_rows"] >= 0


def test_group_export_on_fixture(tmp_path):
    xlsx = tmp_path / "sample.xlsx"
    df = pd.read_csv(FIXTURE, dtype=str).fillna("")
    with pd.ExcelWriter(xlsx) as writer:
        df.to_excel(writer, sheet_name="داروهای تأمین", index=False)
    out = tmp_path / "groups"
    export, summary = run_export_groups(xlsx, out)
    assert summary["selected_groups"] == 6
    assert len(export) == 6
    assert (out / "gsrvcode_50_groups.csv").exists()
    assert (out / "gsrvcode_50_groups.json").exists()
