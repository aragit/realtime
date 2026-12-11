import pandas as pd

from drug_norm.audit import coverage_inheritance_test


def _mk(n, agree):
    rows = []
    for i in range(n):
        g = f"{i:05d}"
        rows.append((g, g, "X", "2", "ok"))
        rows.append((f"c{i}", g, "Y", "2" if agree else "1", "ok"))
        rows.append((f"e{i}", g, "Z", "", "ok"))
    return pd.DataFrame(rows, columns=["wsSrvCode", "gSrvCode", "name", "srvBimSw", "covStatus"]).assign(
        row_id=lambda d: range(len(d))
    )


def test_coverage_supported():
    result, cand = coverage_inheritance_test(_mk(300, True))
    assert result["decision"] == "supported"
    assert len(cand) == 300


def test_coverage_not_supported():
    result, _ = coverage_inheritance_test(_mk(300, False))
    assert result["decision"] == "not_supported"


def test_coverage_insufficient():
    result, _ = coverage_inheritance_test(_mk(20, True))
    assert result["decision"] == "insufficient_evidence"
