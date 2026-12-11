from drug_norm.parser import finalise_ingredients, parse_name
from drug_norm.scope import classify_scope


def _scope(name, vocab=None):
    vocab = vocab or set()
    return classify_scope(name, finalise_ingredients(parse_name(name), vocab), vocab)[0]


def test_scope_examples():
    assert _scope("(18F) FLUDEOXYGLUCOSE 10 mCi INJECTION PARENTERAL") == "radiopharmaceutical"
    assert _scope("2004 VISIT CEDAR EXTRACT SHAMPOO SOLUTION TOPICAL 400 mL") == "cosmetic_personal_care"
    assert _scope("100% WHEY PROTEIN CONCENTRATE POWDER ORAL 2 kg") == "supplement_food"
    assert _scope("INFLUVAC TETRA VACCINE INJECTION PARENTERAL 1 {DOSE}") == "vaccine_biologic"
    assert _scope("METFORMIN HYDROCHLORIDE 500 mg TABLET ORAL", {"METFORMIN"}) == "drug"
