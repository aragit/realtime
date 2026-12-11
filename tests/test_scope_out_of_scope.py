from collections import Counter
from pathlib import Path

import pandas as pd
import pytest

from drug_norm.constants import OUT_OF_SCOPE_CODES, SCOPE_REASON_CODES
from drug_norm.parser import parse_name
from drug_norm.scope import (
    apply_scope_disposition,
    classify_out_of_scope,
    classify_out_of_scope_detail,
    classify_scope_rows,
)

EXPECTED_CODES = {
    "cleaning_product",
    "cosmetic",
    "supplement",
    "device",
    "food",
    "radiopharmaceutical",
    "vaccine_biologic",
    "veterinary",
    "unknown_non_drug",
}

POSITIVE_CASES = [
    ("4 ECO DISHWASHER GEL TOPICAL 1 L", "cleaning_product"),
    ("ABC++BLEACHING LIQUID SOLUTION TOPICAL 1 L", "cleaning_product"),
    ("ABAN CARPET SHAMPOO EMULSION TOPICAL 1 L", "cleaning_product"),
    ("A QUALITY MULTI PURPOSE CLEANER FOR SURFACES AND TEXTILES SOLUTION TOPICAL 750 mL", "cleaning_product"),
    ("4 ECO LAUNDRY DETERGENT EMULSION TOPICAL 2.5 L", "cleaning_product"),
    ("2004 CREAM ANTI CRACK 170 MILLILITER", "cosmetic"),
    ("2004 VISIT CEDAR EXTRACT SHAMPOO SOLUTION TOPICAL 400 mL", "cosmetic"),
    ("3DCOOL WHITENING TOOTHPASTE PASTE TOPICAL 100 mL", "cosmetic"),
    ("ABAN BATH SOAP BAR TOPICAL", "cosmetic"),
    ("2004 HANDSUN CREAM ANTI ACNE CREAM TOPICAL 170 mL", "cosmetic"),
    ("100% WHEY PROTEIN POWDER ORAL 1 kg", "supplement"),
    ("5-HTP CAPSULE ORAL", "supplement"),
    ("ABORNS SUPPLEMENTS VITAMIN C CHEWABLE TABLET ORAL 500 mg", "supplement"),
    ("ABIAN ACTI COLLAGEN POWDER ORAL 7.2 g", "supplement"),
    ("21ST CENTURY PRENATAL TABLET ORAL", "supplement"),
    ("(18F) FLUDEOXYGLUCOSE 10 mCi INJECTION, SOLUTION PARENTERAL", "radiopharmaceutical"),
    ("18F-FBP 5 mCi INJECTION, SOLUTION PARENTAL", "radiopharmaceutical"),
    ("153 Sm-EDTMP 150 mg INJECTION, POWDER, LYOPHILIZED, FOR SOLUTION PARENTERAL", "radiopharmaceutical"),
    ("(exipen)قلم تزریق انسولین", "device"),
    ("A.T.P VISC PREFILLED SYRINGE 2% 3 mL", "device"),
    ("ABOUKHALSA HONEY DERM OINTMENT TOPICAL 100 g", "food"),
    ("AB E PANIR GE POWDER ORAL 250 g", "food"),
    ("INFLUENZA VACCINE INJECTION SUSPENSION", "vaccine_biologic"),
    ("VETERINARY ANIMAL FEED POWDER ORAL", "veterinary"),
]

NEGATIVE_CASES = [
    "CLOTRIMAZOLE 1% CREAM TOPICAL 30 g",
    "HYDROCORTISONE 1% CREAM TOPICAL 15 g",
    "ABIRATERONE ACETATE 250 mg TABLET ORAL",
    "ACETAMINOPHEN 500 mg TABLET ORAL",
    "INSULIN GLARGINE 100 IU/1mL INJECTION PARENTERAL",
    "ABACAVIR (AS SULFATE) 300 mg TABLET ORAL",
]

ARTIFACT = Path(__file__).resolve().parents[1] / "out_v2_full" / "rows_audited.csv"


def test_closed_set():
    assert set(SCOPE_REASON_CODES) == EXPECTED_CODES
    assert OUT_OF_SCOPE_CODES == frozenset(EXPECTED_CODES)
    for code, meta in SCOPE_REASON_CODES.items():
        assert set(meta) == {"human_label", "description", "example_regex_or_keywords"}
        assert code in OUT_OF_SCOPE_CODES


@pytest.mark.parametrize("name,expected", POSITIVE_CASES)
def test_positive_reason_cases(name, expected):
    detail = classify_out_of_scope_detail({"name": name})
    assert detail is not None
    assert detail["scope_reason"] == expected
    assert detail["scope_reason"] in OUT_OF_SCOPE_CODES
    assert detail["scope_confidence"] > 0
    assert detail["matched_rule_name"]
    assert detail["example_evidence"]
    assert classify_out_of_scope({"name": name}) == (
        detail["scope_reason"], detail["matched_rule_name"], detail["scope_confidence"]
    )


@pytest.mark.parametrize("name", NEGATIVE_CASES)
def test_negative_drug_cases(name):
    assert classify_out_of_scope({"name": name}) is None


def test_order_precedence():
    assert classify_out_of_scope({"name": "ABC CARPET SHAMPOO"})[0] == "cleaning_product"
    assert classify_out_of_scope({"name": "ABC CARPET SHAMPOO"})[1] == "R4_cleaning_product"


def test_exclusion_list_respected():
    assert classify_out_of_scope({"name": "CLOTRIMAZOLE VITAMIN C POWDER ORAL"}) is None
    assert classify_out_of_scope({"name": "HYDROCORTISONE VITAMIN E CREAM"}) is None
    assert classify_out_of_scope({"name": "SALICYLIC ACID 2% CREAM TOPICAL"}) is None


def test_unknown_fallback_requires_quarantine_and_no_l2():
    row = {"name": "MYSTERY PRODUCT", "previously_in_quarantine": True, "has_l2_signature": False}
    assert classify_out_of_scope(row) == ("unknown_non_drug", "R9_unknown_non_drug", 0.50)
    assert classify_out_of_scope({"name": "MYSTERY PRODUCT"}) is None
    assert classify_out_of_scope({
        "name": "MYSTERY PRODUCT",
        "previously_in_quarantine": True,
        "has_l2_signature": True,
    }) is None


def test_idempotent():
    row = {"name": "ABC CARPET SHAMPOO EMULSION TOPICAL 1 L"}
    assert classify_out_of_scope_detail(row) == classify_out_of_scope_detail(row)


def test_counts_conserve():
    df = pd.DataFrame({
        "name": [
            "ABAN CARPET SHAMPOO EMULSION TOPICAL 1 L",
            "ABIRATERONE ACETATE 250 mg TABLET ORAL",
            "UNKNOWN HOSPITAL PRODUCT",
        ],
        "bucket": ["OUT_OF_SCOPE", "A", "U"],
        "scope": ["cosmetic_personal_care", "drug", "unknown"],
    })
    parsed = [parse_name(n) for n in df["name"]]
    details = classify_scope_rows(df["name"], parsed, df["scope"])
    df = apply_scope_disposition(df, details)
    counts = df["scope_disposition"].value_counts().to_dict()
    assert set(counts) <= {"in_scope_drug", "out_of_scope", "needs_review"}
    assert sum(counts.values()) == len(df)
    assert counts["out_of_scope"] == 1
    assert counts["in_scope_drug"] == 1
    assert counts["needs_review"] == 1
    assert df.loc[df["bucket"] == "OUT_OF_SCOPE", "scope_reason"].iloc[0] == "cleaning_product"


@pytest.mark.skipif(not ARTIFACT.exists(), reason="real Tamin audit artifacts not present")
def test_real_data_unknown_ratio_and_sanity():
    df = pd.read_csv(ARTIFACT, dtype=str, keep_default_na=False)
    if "scope_disposition" in df.columns:
        out = df[df["scope_disposition"] == "out_of_scope"]
    else:
        out = df[df["bucket"] == "OUT_OF_SCOPE"]
    assert len(out) > 0
    reasons = []
    for row in out.to_dict("records"):
        detail = classify_out_of_scope_detail(row)
        reasons.append(detail["scope_reason"] if detail else "unknown_non_drug")
    counts = Counter(reasons)
    unknown = counts["unknown_non_drug"]
    assert unknown < 0.02 * len(reasons)
    assert counts["cleaning_product"] > 500
    assert counts["cosmetic"] > 500
    assert counts["supplement"] > 500
