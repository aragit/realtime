"""Invariants for the deterministic pre-graph name/registry/scope gates."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for path in (ROOT, ROOT / "src"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from drug_norm.name_key import form_qualifiers, normalized_name  # noqa: E402
from drug_norm.registry_index import (  # noqa: E402
    load_registry_index,
    match_generic_code,
    merge_allowed,
    normalize_code,
    same_registry_code,
)
from drug_norm.scope_override import classify_scope, resolve_category  # noqa: E402


def test_ad_drop_strings_normalize_equal():
    first = "A+D SOLUTION, DROPS ORAL 15 mL"
    second = "A+D SOLUTION, DROPS ORAL 15 ML"
    assert normalized_name(first) == normalized_name(second)


def test_mass_unit_case_normalizes_equal():
    assert normalized_name("15 G") == normalized_name("15 g")
    assert normalized_name("15 UG") == normalized_name("15 mcg")


def test_bracketed_brand_is_kept():
    key = normalized_name("PERMETHRIN 1% 60 mL SHAMPOO TOPICAL [NIXAMOL]")
    assert "[nixamol]" in key


def test_code_keeps_leading_zero_and_string_type():
    code = normalize_code("00270")
    assert code == "00270"
    assert isinstance(code, str)
    assert code != 270


def test_form_qualifiers_separate_odt_and_er_from_plain():
    plain = form_qualifiers("ACETAMINOPHEN 500 mg TABLET ORAL")
    odt = form_qualifiers("ACETAMINOPHEN 500 mg ORALLY DISINTEGRATING TABLET ORAL")
    dispersible = form_qualifiers("ACETAMINOPHEN 500 mg DISPERSIBLE TABLET ORAL")
    er = form_qualifiers("ISOSORBIDE MONONITRATE 50 mg EXTENDED RELEASE TABLET ORAL")
    ir = form_qualifiers("ISOSORBIDE MONONITRATE 50 mg TABLET ORAL")

    assert plain == frozenset()
    assert "ODT" in odt
    assert "ODT" in dispersible
    assert "ER" in er
    assert ir == frozenset()
    assert odt != plain
    assert er != ir


def test_registry_codes_4_and_5_cannot_merge_on_w4_or_w5():
    index = load_registry_index()
    solution = {
        "name": "ACETAMINOPHEN SOLUTION ORAL 120 mg/5mL 60 mL",
        "generic_code": "4",
    }
    suspension = {
        "name": "ACETAMINOPHEN SUSPENSION ORAL 120 mg/5mL 120 mL",
        "generic_code": "5",
    }
    assert match_generic_code(solution, index=index) == "4"
    assert match_generic_code(suspension, index=index) == "5"
    assert same_registry_code(solution, suspension, index=index) is False
    assert merge_allowed(solution, suspension, "W4", index=index) is False
    assert merge_allowed(solution, suspension, "W5", index=index) is False


def test_two_code_1779_permethrin_shampoos_can_merge():
    index = load_registry_index()
    first = {
        "name": "PERMETHRIN SHAMPOO TOPICAL 1 % 60 mL",
        "generic_code": "1779",
    }
    second = {
        "name": "PERMETHRIN SHAMPOO TOPICAL 1 % 60 mL [NIXETRIN]",
        "generic_code": "1779",
    }
    assert same_registry_code(first, second, index=index) is True
    assert merge_allowed(first, second, "W4", index=index) is True
    assert merge_allowed(first, second, "W5", index=index) is True


def test_permethrin_shampoo_registry_scope_beats_shampoo_keyword():
    result = classify_scope("PERMETHRIN SHAMPOO TOPICAL 1 % 60 mL")
    assert result["category"] == "drug"
    assert result["is_searchable"] is True


def test_chlorhexidine_mouthwash_registry_scope_beats_mouthwash_keyword():
    result = classify_scope("CHLORHEXIDINE GLUCONATE 0.2% 250ML MOUTHWASH")
    assert result["category"] == "drug"
    assert result["is_searchable"] is True


def test_anital_fabric_softner_is_cleaning_and_not_searchable():
    result = classify_scope("ANITAL FABRIC SOFTNER SOLUTION TOPICAL 1.5 L")
    assert result["category"] == "cleaning_product"
    assert result["is_searchable"] is False


def test_mixed_drug_supplement_cluster_resolves_to_drug():
    categories = ["drug"] * 16 + ["supplement"] * 4
    assert resolve_category(categories) == "drug"
