"""Legacy parser/scope/coverage self-tests preserved from the monolithic audit script."""

import pandas as pd

from .audit import coverage_inheritance_test
from .parser import finalise_ingredients, parse_name
from .scope import classify_scope

SELFTESTS = [
    ("ROSUVASTATIN (AS CALCIUM) 10 mg TABLET ORAL", dict(pattern="canonical", ingredients=("ROSUVASTATIN",), strength_key="10mg", form_key="TABLET", route="ORAL")),
    ("ROSUVASTATIN (AS CALCIUM) 10 mg TABLET ORAL [AMISTOR]", dict(brand_tag="AMISTOR", strength_key="10mg")),
    ("METFORMIN HYDROCHLORIDE 500 mg TABLET ORAL", dict(ingredients=("METFORMIN",), strength_key="500mg")),
    ("ACETAMINOPHEN / CAFFEINE / IBUPROFEN 325 mg/40 mg/200 mg CAPSULE ORAL", dict(ingredients=("ACETAMINOPHEN", "CAFFEINE", "IBUPROFEN"), strength_key="325mg/40mg/200mg")),
    ("SITAGLIPTIN (AS PHOSPHATE) / METFORMIN HYDROCHLORIDE 50 mg/1000 mg/1 TABLET ORAL", dict(strength_key="50mg/1000mg", form_key="TABLET")),
    ("IMMUNE GLOBULIN 50 mg/1mL 100 mL INJECTION INTRAVENOUS", dict(strength_key="50mg/1mL", pack_key="100mL", form_key="INJECTION", route="INTRAVENOUS")),
    ("ALBUMIN (HUMAN) 20% 50 mL INJECTION, SOLUTION PARENTERAL", dict(strength_key="20%", pack_key="50mL", form_key="INJECTION")),
    ("ALBUMIN (HUMAN) 0.2/1 50 mL INJECTION, SOLUTION PARENTERAL", dict(strength_key="20%")),
    ("ALBUMIN (HUMAN) 20%/1 50 mL INJECTION, SOLUTION PARENTERAL", dict(strength_key="20%")),
    ("DEXTROSE / ETHANOL 5 %/5 % 1000 mL INJECTION, SOLUTION INTRAVENOUS", dict(ingredients=("DEXTROSE", "ETHANOL"), strength_key="5%/5%", pack_key="1000mL")),
    ("WATER 2 mL INJECTION PARENTERAL", dict(strength_key="", pack_key="2mL", ingredients=("WATER",))),
    ("AMYL NITRITE INHALANT RESPIRATORY 0.3 mL 0.3 mL", dict(pack_key="0.3mL", form_key="INHALANT", route="RESPIRATORY")),
    ("PANTOPRAZOLE (AS SODIUM) 40 mg INJECTION, POWDER, LYOPHILIZED, FOR SOLUTION PARENTERAL [PANTOPRAZOLE NORMOGEN]", dict(ingredients=("PANTOPRAZOLE",), strength_key="40mg", form_key="INJECTION|LYO|POWDER|RECON_SOLN")),
    ("ARASIMET TABLET ORAL 50 mg/500 mg", dict(strength_key="50mg/500mg", form_key="TABLET", route="ORAL")),
    ("UMAN ALBUMIN INJECTION, SOLUTION PARENTERAL 20 % 50 mL", dict(strength_key="20%", pack_key="50mL")),
    ("ALUMINIUM/MAGNESIUM SUSPENSION ORAL 225 mg/200 mg/5 mL 240 mL", dict(strength_key="225mg/200mg/5mL", pack_key="240mL")),
    ("ACETAMINOPHEN SOLUTION/ DROPS ORAL 100 mg/1mL 15 mL", dict(strength_key="100mg/1mL", pack_key="15mL", form_key="SOLUTION|DROPS")),
    ("LIDOCAINE SPRAY TOPICAL 10 mg/1{dose} 20 mL", dict(strength_key="10mg/1dose", pack_key="20mL")),
    ("INFLUVAC TETRA VACCINE INJECTION PARENTERAL 1 {DOSE}", dict(strength_key="", form_key="INJECTION")),
    ("2004 VISIT CEDAR EXTRACT SHAMPOO SOLUTION TOPICAL 400 mL", dict(pack_key="400mL", form_key="SOLUTION")),
    ("TABLET ORAL 10 mg", dict(strength_key="10mg")),
    ("EMPAGLIFLOZIN 10 mg TABLET ORAL [EMABET]", dict(form_key="TABLET", ingredients=("EMPAGLIFLOZIN",))),
    ("CEFTRIAXONE (AS SODIUM) 500 mg INJECTION, POWDER, FOR SOLUTION PARENTERAL", dict(form_key="INJECTION|POWDER|RECON_SOLN")),
    ("OMEPRAZOLE 20 mg CAPSULE, DELAYED RELEASE PELLETS ORAL", dict(form_key="CAPSULE|DR")),
]
SCOPE_TESTS = [
    ("(18F) FLUDEOXYGLUCOSE 10 mCi INJECTION PARENTERAL", "radiopharmaceutical"),
    ("2004 VISIT CEDAR EXTRACT SHAMPOO SOLUTION TOPICAL 400 mL", "cosmetic_personal_care"),
    ("100% WHEY PROTEIN CONCENTRATE POWDER ORAL 2 kg", "supplement_food"),
    ("INFLUVAC TETRA VACCINE INJECTION PARENTERAL 1 {DOSE}", "vaccine_biologic"),
    ("METFORMIN HYDROCHLORIDE 500 mg TABLET ORAL", "drug"),
    ("ALBUMIN (HUMAN) 20% 50 mL INJECTION, SOLUTION PARENTERAL", "vaccine_biologic"),
]


def run_selftest():
    """Run legacy checks and return the number of failures."""
    bad = 0
    vocab = {"ROSUVASTATIN", "METFORMIN", "ACETAMINOPHEN", "CAFFEINE", "IBUPROFEN", "WATER"}
    for raw, exp in SELFTESTS:
        p = finalise_ingredients(parse_name(raw), vocab)
        for k, v in exp.items():
            got = p[k]
            if got != v:
                bad += 1
                print(f"FAIL  {raw}\n      {k}: expected {v!r} got {got!r}")
    for raw, exp in SCOPE_TESTS:
        p = finalise_ingredients(parse_name(raw), {"METFORMIN"})
        cat, _conf, why = classify_scope(raw, p, {"METFORMIN"})
        if cat != exp:
            bad += 1
            print(f"FAIL scope {raw}: expected {exp} got {cat} ({why})")

    def mk(n, agree):
        rows = []
        for i in range(n):
            g = f"{i:05d}"
            rows.append((g, g, "X", "2", "ok"))
            rows.append((f"c{i}", g, "Y", "2" if agree else "1", "ok"))
            rows.append((f"e{i}", g, "Z", "", "ok"))
        return pd.DataFrame(rows, columns=["wsSrvCode", "gSrvCode", "name", "srvBimSw", "covStatus"]).assign(
            row_id=lambda d: range(len(d))
        )

    for n, agree, exp in ((300, True, "supported"), (300, False, "not_supported"), (20, True, "insufficient_evidence")):
        r, cand = coverage_inheritance_test(mk(n, agree))
        if r["decision"] != exp or (exp == "supported" and len(cand) != n):
            bad += 1
            print(f"FAIL coverage test n={n} agree={agree}: got {r['decision']} (candidates={len(cand)})")
    total = len(SELFTESTS) + len(SCOPE_TESTS) + 3
    print(f"selftest: all {total} checks passed" if not bad else f"selftest: {total - bad}/{total} passed")
    return bad
