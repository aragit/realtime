from drug_norm.parser import finalise_ingredients, parse_name


def test_rosuvastatin_parse():
    p = finalise_ingredients(parse_name("ROSUVASTATIN (AS CALCIUM) 10 mg TABLET ORAL"), {"ROSUVASTATIN"})
    assert p["ingredients"] == ("ROSUVASTATIN",)
    assert p["strength_key"] == "10mg"
    assert p["form_key"] == "TABLET"
    assert p["route"] == "ORAL"


def test_combination_and_pack():
    p = finalise_ingredients(
        parse_name("IMMUNE GLOBULIN 50 mg/1mL 100 mL INJECTION INTRAVENOUS"),
        {"IMMUNE", "GLOBULIN"},
    )
    assert p["strength_key"] == "50mg/1mL"
    assert p["pack_key"] == "100mL"
    assert p["form_key"] == "INJECTION"


def test_shampoo_solution_is_solution_form():
    p = finalise_ingredients(parse_name("2004 VISIT CEDAR EXTRACT SHAMPOO SOLUTION TOPICAL 400 mL"), set())
    assert p["pack_key"] == "400mL"
    assert p["form_key"] == "SOLUTION"
