# Tamin-drugs EDA Summary

## Dataset & Schema

- Rows: **59368**
- Columns: کد دارو در تأمین (wsSrvCode), کد ژنریک (gSrvCode), نام دارو, کد پوشش (srvBimSw), وضعیت پوشش
- Column map: `{"wsSrvCode": "کد دارو در تأمین (wsSrvCode)", "gSrvCode": "کد ژنریک (gSrvCode)", "name": "نام دارو", "srvBimSw": "کد پوشش (srvBimSw)", "covStatus": "وضعیت پوشش"}`
- Exact duplicate rows: **0** (0.0%)
- Case-insensitive duplicate rows: **0** (0.0%)

| Column | dtype | inferred | null % | placeholder % | unique nonempty |
|---|---|---:|---:|---:|---:|
| کد دارو در تأمین (wsSrvCode) | object | int | 0.0 | 0.0 | 59368 |
| کد ژنریک (gSrvCode) | object | int | 5.348 | 5.348 | 45752 |
| نام دارو | object | str | 0.0 | 0.0 | 55484 |
| کد پوشش (srvBimSw) | object | int | 41.4769 | 41.4769 | 3 |
| وضعیت پوشش | object | str | 0.0 | 0.0 | 4 |

## ID Uniqueness

- **کد دارو در تأمین (wsSrvCode)**: nonempty=59368, unique=59368, duplicate_rows=0, duplicate_values=0
- **کد ژنریک (gSrvCode)**: nonempty=56193, unique=45752, duplicate_rows=13697, duplicate_values=3256
  - top duplicates: [('08979', 40), ('15754', 29), ('52138', 26), ('06454', 25), ('52137', 24)]

## String Noise / Extraction

- **کد دارو در تأمین (wsSrvCode)**: excel_errors=0, non_ascii=0, stray_punct=0, very_short=0, mixed_script=0
- **کد ژنریک (gSrvCode)**: excel_errors=0, non_ascii=0, stray_punct=0, very_short=0, mixed_script=0
- **نام دارو**: excel_errors=0, non_ascii=39, stray_punct=0, very_short=0, mixed_script=4, dup_leading_code=0
- **کد پوشش (srvBimSw)**: excel_errors=0, non_ascii=0, stray_punct=0, very_short=34744, mixed_script=0
- **وضعیت پوشش**: excel_errors=0, non_ascii=59368, stray_punct=0, very_short=0, mixed_script=0

## Name Token Parsing

- rows with form: 55535, route: 57173, strength: 49333, pack: 37783
- top forms: [('SOLUTION', 12081), ('TABLET', 11605), ('CREAM', 9811), ('POWDER', 7210), ('CAPSULE', 5494), ('INJECTION', 5361), ('SHAMPOO', 2700), ('GEL', 2321), ('SYRUP', 1439), ('LOTION', 1240)]
- top routes: [('ORAL', 25924), ('TOPICAL', 24726), ('PARENTERAL', 4663), ('INTRAVENOUS', 593), ('OPHTHALMIC', 459), ('NASAL', 266), ('VAGINAL', 176), ('RECTAL', 158), ('INTRAMUSCULAR', 83), ('SUBLINGUAL', 65)]
- top strength units: [('ml', 29978), ('mg', 17468), ('g', 7849), ('l', 2721), ('kg', 1338), ('iu', 420), ('%', 366), ('meq', 37), ('mg/ml', 33), ('mcg', 17)]
- conflicts: 2568
  - row 16: ['SHAMPOO+SOLUTION'] | 2004 VISIT CEDAR EXTRACT SHAMPOO SOLUTION TOPICAL 400 mL
  - row 22: ['MASK+LOTION'] | 3DCOOL HYDRATING HAIR MASK WITH RINSING LOTION TOPICAL 250 mL
  - row 25: ['SHAMPOO+GEL'] | 3DCOOL SHAMPOO FOR DRY HAIR GEL TOPICAL 100 mL
  - row 197: ['topical-product-with-systemic-route'] | ABN COMPOSITE-8 CHOCOLATE ICE CREAM POWDER ORAL 1.816 kg
  - row 668: ['SHAMPOO+SOLUTION'] | ACHRA BODY WASH SHAMPOO SOLUTION TOPICAL 400 mL
  - row 672: ['SHAMPOO+SOLUTION'] | ACHRA HAIR SHAMPOO CONTAIN ARGAN OIL SOLUTION TOPICAL 400 mL
  - row 673: ['SHAMPOO+SOLUTION'] | ACHRA HAIR SHAMPOO CONTAIN CAFFEINE WITH COFFEE FRAGRANCE SOLUTION TOPICAL 400 mL
  - row 676: ['SHAMPOO+SOLUTION'] | ACHRA MILD HAIR SHAMPOO WITH KERATIN SOLUTION TOPICAL 400 mL
  - row 795: ['SHAMPOO+SOLUTION'] | ACTIVE BABY CREAMY BODY SHAMPOO SOLUTION TOPICAL 250 mL
  - row 797: ['SHAMPOO+SOLUTION'] | ACTIVE BABY SHAMPOO AND CONDITIONER SOLUTION TOPICAL 280 mL

## Coverage & Domain

- srvBimSw counts: {'2': 31455, '<EMPTY>': 24624, '1': 3264, '0': 25}
- covStatus counts: {'بدون پوشش': 31455, 'خالی (تأمین اعلام نکرده)': 24624, 'تحت پوشش': 3264, 'کد ۰ (نامشخص)': 25}
- product type heuristic: {'clinical/pharmaceutical-like': 31935, 'cosmeceutical/personal-care/otc-like': 19358, 'unknown': 7450, 'mixed/ambiguous': 625}

## Grouping / Fan-out

- gSrvCode groups: 45752, multi-signature: 3162, multi-norm-name: 3162
  - gSrvCode 08979: rows=40, sigs=40, names=40
    - 65090 | ACETAMINOPHEN / CAFFEINE / IBUPROFEN 325 mg/40 mg/200 mg CAPSULE ORAL | CAPSULE | ORAL | 200 mg|325 mg|40 mg
    - 68882 | ACETAMINOPHEN / CAFFEINE / IBUPROFEN 325 mg/40 mg/200 mg CAPSULE ORAL [ACETAMIN COMPOUND] | CAPSULE | ORAL | 200 mg|325 mg|40 mg
  - gSrvCode 15754: rows=29, sigs=29, names=29
    - 65850 | ARASIMET TABLET ORAL 50 mg/500 mg | TABLET | ORAL | 50 mg|500 mg
    - 65851 | BIOSITAL-M TABLET ORAL 50 mg/500 mg | TABLET | ORAL | 50 mg|500 mg
  - gSrvCode 06454: rows=25, sigs=25, names=25
    - 64465 | ROSUVASTATIN (AS CALCIUM) 10 mg TABLET ORAL | TABLET | ORAL | 10 mg
    - 64466 | ROSUVASTATIN (AS CALCIUM) 10 mg TABLET ORAL [AMISTOR] | TABLET | ORAL | 10 mg
  - gSrvCode 52138: rows=26, sigs=24, names=24
    - 67335 | EMPAGLIFLOZIN 10 mg TABLET ORAL | TABLET | ORAL | 10 mg
    - 60598 | EMPAGLIFLOZIN 10 mg TABLET ORAL [EMABET] | TABLET | ORAL | 10 mg
  - gSrvCode 06788: rows=24, sigs=24, names=24
    - 64616 | ROSUVASTATIN (AS CALCIUM) 20 mg TABLET ORAL | TABLET | ORAL | 20 mg
    - 64617 | ROSUVASTATIN (AS CALCIUM) 20 mg TABLET ORAL [AMISTOR] | TABLET | ORAL | 20 mg
  - gSrvCode 52137: rows=24, sigs=23, names=23
    - 67336 | EMPAGLIFLOZIN 25 mg TABLET ORAL | TABLET | ORAL | 25 mg
    - 60591 | EMPAGLIFLOZIN 25 mg TABLET ORAL [EMABET] | TABLET | ORAL | 25 mg
  - gSrvCode 00817: rows=23, sigs=23, names=23
    - 61975 | METFORMIN HYDROCHLORIDE 500 mg TABLET ORAL | TABLET | ORAL | 500 mg
    - 71616 | METFORMIN HYDROCHLORIDE 500 mg TABLET ORAL [APO-METFORMIN] | TABLET | ORAL | 500 mg
  - gSrvCode 05842: rows=23, sigs=23, names=23
    - 64205 | IMMUNE GLOBULIN 50 mg/1mL 100 mL INJECTION INTRAVENOUS | INJECTION | INTRAVENOUS | 100 mL|1mL|50 mg
    - 72359 | IMMUNE GLOBULIN 50 mg/1mL 100 mL INJECTION INTRAVENOUS [EMGLOBULIN] | INJECTION | INTRAVENOUS | 100 mL|1mL|50 mg
  - gSrvCode 07125: rows=23, sigs=23, names=23
    - 64714 | BISOPROLOL FUMARATE 5 mg TABLET ORAL | TABLET | ORAL | 5 mg
    - 69656 | BISOPROLOL FUMARATE 5 mg TABLET ORAL [ARTIBET] | TABLET | ORAL | 5 mg
  - gSrvCode 08904: rows=23, sigs=23, names=23
    - 65071 | BISOPROLOL FUMARATE 10 mg TABLET ORAL | TABLET | ORAL | 10 mg
    - 69667 | BISOPROLOL FUMARATE 10 mg TABLET ORAL [ARTIBET] | TABLET | ORAL | 10 mg

## PDF Registry (26.pdf)

- parsed: True rows=8132 excel_errors=28 empty_gcode=0 empty_gname=28
- generic code groups: 2079, multi-signature: 381
  - gcode 2419: rows=11, sigs=6, forms=['POWDER', 'SUSPENSION'], routes=['ORAL']
  - gcode 5951: rows=25, sigs=5, forms=['CAPSULE', 'TABLET'], routes=['ORAL']
  - gcode 728: rows=18, sigs=5, forms=['SYRUP'], routes=['ORAL']
  - gcode 4: rows=15, sigs=5, forms=['SOLUTION'], routes=['ORAL']
  - gcode 160: rows=13, sigs=5, forms=['OINTMENT'], routes=['PARENTERAL', 'TOPICAL']
  - gcode 4989: rows=11, sigs=5, forms=['POWDER', 'SUSPENSION'], routes=['ORAL']
  - gcode 7: rows=19, sigs=4, forms=['CAPSULE', 'TABLET'], routes=['ORAL']
  - gcode 2043: rows=16, sigs=4, forms=['INJECTION'], routes=['PARENTERAL']
  - gcode 2292: rows=16, sigs=4, forms=['INJECTION'], routes=['PARENTERAL']
  - gcode 14254: rows=10, sigs=4, forms=['INJECTION', 'SOLUTION'], routes=['INTRAVENOUS']

## Outputs

- `/home/mobius/drug_dupp/eda_output/eda_summary.json`
- `/home/mobius/drug_dupp/eda_output/eda_summary.md`
- `/home/mobius/drug_dupp/eda_output/sample_slice.csv`
