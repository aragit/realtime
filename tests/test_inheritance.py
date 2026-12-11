import numpy as np
import pandas as pd
import pytest

from drug_norm.inheritance import (
    CONFIDENCE_AMBIGUOUS,
    CONFIDENCE_INHERITED,
    METHOD_AMBIGUOUS,
    METHOD_INHERITED,
    normalize_name,
    resolve_self_referential,
)

COLS = ["wsSrvCode", "gSrvCode", "name", "srvBimSw", "covStatus"]

REAL_PAIRS = [
    ("50181", "(18F) FLUDEOXYGLUCOSE 10 mCi INJECTION, SOLUTION PARENTERAL", "66715", "50181"),
    ("19011", "ABIRATERONE ACETATE 250 mg TABLET ORAL", "66252", "19011"),
    ("52063", "ABIRATERONE ACETATE 500 mg TABLET ORAL", "66950", "52063"),
    ("00003", "ACETAMINOPHEN 100 mg/1mL 15 mL SOLUTION, DROPS ORAL", "60002", "00003"),
    ("00005", "ACETAMINOPHEN 120 mg/5mL 120 mL SUSPENSION ORAL", "60010", "00005"),
    ("14254", "ACETAMINOPHEN 10 mg/1mL 100 mL INJECTION, SOLUTION INTRAVENOUS", "65764", "14254"),
    ("21791", "ACETAMINOPHEN 120 mg/5mL 120 mL SOLUTION ORAL", "66440", "21791"),
    ("52159", "ACETAMINOPHEN / CAFFEINE / CODEINE PHOSPHATE 300 mg/15 mg/15 mg TABLET ORAL", "60622", "52159"),
    ("02015", "ACARBOSE 100 mg TABLET ORAL", "63319", "02015"),
    ("02243", "ACETAMINOPHEN / CODEINE PHOSPHATE 300 mg/20 mg TABLET ORAL", "63555", "02243"),
    ("08979", "ACETAMINOPHEN / CAFFEINE / IBUPROFEN 325 mg/40 mg/200 mg CAPSULE ORAL", "65090", "08979"),
    ("12650", "ACETAMINOPHEN / CAFFEINE 500 mg/65 mg TABLET ORAL", "65588", "12650"),
    ("17416", "ACETAMINOPHEN / CAFFEINE / ASA 250 mg/65 mg/250 mg TABLET ORAL", "66952", "17416"),
    ("52919", "ABEMACICLIB 150 mg TABLET ORAL", "71074", "52919"),
    ("52922", "ACETAMINOPHEN / CODEINE PHOSPHATE 500 mg/8 mg TABLET ORAL", "71043", "52922"),
]


def pair_frame(parent_ws, name, child_ws, code, child_name=None):
    return pd.DataFrame(
        [
            (parent_ws, "", name, "1", "parent"),
            (child_ws, code, child_name if child_name is not None else name, "2", "child"),
        ],
        columns=COLS,
    )


def empty_row(ws, name):
    return (ws, "", name, "1", "empty")


def child_row(ws, code, name):
    return (ws, code, name, "2", "child")


@pytest.mark.parametrize("parent_ws,name,child_ws,code", REAL_PAIRS)
def test_real_self_referential_pairs(parent_ws, name, child_ws, code):
    result, summary = resolve_self_referential(pair_frame(parent_ws, name, child_ws, code), return_summary=True)
    parent = result[result["wsSrvCode"] == parent_ws].iloc[0]
    assert parent["gSrvCode"] == code
    assert isinstance(parent["gSrvCode"], str)
    assert parent["resolution_method"] == METHOD_INHERITED
    assert parent["resolution_confidence"] == CONFIDENCE_INHERITED
    assert parent["resolution_source_wsSrvCode"] == child_ws
    assert summary["inherited"] == 1
    assert summary["ambiguous"] == 0
    assert summary["untouched"] == 0
    assert summary["total_empty_before"] == 1


def test_no_overwrite():
    df = pd.DataFrame(
        [("00001", "12345", "EXISTING 10 mg TABLET ORAL", "2", "ok")],
        columns=COLS,
    )
    result = resolve_self_referential(df)
    assert result.loc[0, "gSrvCode"] == "12345"
    assert result.loc[0, "resolution_method"] is None


def test_ambiguous_multiple_codes():
    df = pd.DataFrame(
        [
            empty_row("00001", "AMBIGUOUS 10 mg TABLET ORAL"),
            child_row("00002", "11111", "AMBIGUOUS 10 mg TABLET ORAL"),
            child_row("00003", "22222", "AMBIGUOUS 10 mg TABLET ORAL"),
        ],
        columns=COLS,
    )
    result, summary = resolve_self_referential(df, return_summary=True)
    parent = result[result["wsSrvCode"] == "00001"].iloc[0]
    assert parent["gSrvCode"] == ""
    assert parent["resolution_method"] == METHOD_AMBIGUOUS
    assert parent["resolution_confidence"] == CONFIDENCE_AMBIGUOUS
    assert parent["resolution_source_wsSrvCode"] is None
    assert summary == {
        "inherited": 0,
        "ambiguous": 1,
        "untouched": 0,
        "total_empty_before": 1,
        "precision_target": 0.99,
        "coverage_columns_unchanged": True,
    }


def test_ambiguous_same_code_two_children():
    df = pd.DataFrame(
        [
            empty_row("00001", "SAME CODE 10 mg TABLET ORAL"),
            child_row("60002", "33333", "SAME CODE 10 mg TABLET ORAL"),
            child_row("60001", "33333", "SAME CODE 10 mg TABLET ORAL"),
        ],
        columns=COLS,
    )
    result = resolve_self_referential(df)
    parent = result[result["wsSrvCode"] == "00001"].iloc[0]
    assert parent["gSrvCode"] == "33333"
    assert parent["resolution_method"] == METHOD_INHERITED
    assert parent["resolution_source_wsSrvCode"] == "60001"


def test_whitespace_normalization():
    df = pair_frame("00001", "SPACED 500 mg TABLET ORAL", "00002", "44444", "SPACED   500 mg TABLET ORAL   ")
    result = resolve_self_referential(df)
    assert result.loc[0, "gSrvCode"] == "44444"


def test_case_normalization():
    df = pair_frame("00001", "CASE 500 mg TABLET ORAL", "00002", "55555", "case 500 mg tablet oral")
    result = resolve_self_referential(df)
    assert result.loc[0, "gSrvCode"] == "55555"


def test_unicode_nfkc():
    df = pair_frame("00001", "ACETAMINOPHEN 500 mg TABLET ORAL", "00002", "66666",
                    "ＡＣＥＴＡＭＩＮＯＰＨＥＮ ５００ ｍｇ ＴＡＢＬＥＴ ＯＲＡＬ")
    result = resolve_self_referential(df)
    assert result.loc[0, "gSrvCode"] == "66666"


def test_brackets_are_not_stripped():
    df = pair_frame("00001", "BRACKETED 10 mg TABLET ORAL", "00002", "77777",
                    "BRACKETED [BRAND] 10 mg TABLET ORAL")
    result = resolve_self_referential(df)
    assert result.loc[0, "gSrvCode"] == ""
    assert result.loc[0, "resolution_method"] is None


def test_idempotent():
    df = pair_frame("00003", "ACETAMINOPHEN 100 mg/1mL 15 mL SOLUTION, DROPS ORAL", "60002", "00003")
    first = resolve_self_referential(df)
    second = resolve_self_referential(first)
    pd.testing.assert_frame_equal(first, second)


def test_zero_padding():
    df = pair_frame("00003", "PADDED 100 mg/1mL 15 mL SOLUTION, DROPS ORAL", "60002", "00003")
    result = resolve_self_referential(df)
    code = result.loc[0, "gSrvCode"]
    assert code == "00003"
    assert isinstance(code, str)
    assert code != "3"


def test_no_side_effects():
    df = pair_frame("00003", "SIDE EFFECTS 100 mg TABLET ORAL", "60002", "00003")
    before = df.copy(deep=True)
    result = resolve_self_referential(df)
    assert result["srvBimSw"].tolist() == before["srvBimSw"].tolist()
    assert result["covStatus"].tolist() == before["covStatus"].tolist()


def test_counts_logged():
    df = pd.DataFrame(
        [
            empty_row("00001", "INHERITED 10 mg TABLET ORAL"),
            child_row("60001", "11111", "INHERITED 10 mg TABLET ORAL"),
            empty_row("00002", "UNTOUCHED 10 mg TABLET ORAL"),
            empty_row("00003", "AMBIGUOUS 10 mg TABLET ORAL"),
            child_row("60002", "22222", "AMBIGUOUS 10 mg TABLET ORAL"),
            child_row("60003", "33333", "AMBIGUOUS 10 mg TABLET ORAL"),
        ],
        columns=COLS,
    )
    empty_before = int((df["gSrvCode"] == "").sum())
    _, summary = resolve_self_referential(df, return_summary=True)
    assert summary["inherited"] + summary["ambiguous"] + summary["untouched"] == empty_before
    assert summary["total_empty_before"] == empty_before


def test_gSrvCode_dtype_strings_or_nan():
    df = pd.DataFrame(
        [
            empty_row("00001", "DTYPE 10 mg TABLET ORAL"),
            child_row("60001", "00001", "DTYPE 10 mg TABLET ORAL"),
            ("00002", np.nan, "NO MATCH 10 mg TABLET ORAL", "2", "ok"),
        ],
        columns=COLS,
    )
    result = resolve_self_referential(df)
    non_null_types = set(result.loc[result["gSrvCode"].notna(), "gSrvCode"].map(type))
    assert non_null_types == {str}
    assert result["gSrvCode"].map(type).nunique() <= 2


def test_normalize_name_keeps_brackets_and_quantities():
    assert normalize_name("  Drug\u00a0 [BRAND]   10 mg TABLET ORAL ") == "DRUG [BRAND] 10 MG TABLET ORAL"
