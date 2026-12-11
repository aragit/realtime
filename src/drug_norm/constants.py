"""Shared vocabularies, regexes and unit tables for drug-name normalization."""

import re

PLACEHOLDERS = {
    "", "null", "none", "nan", "n/a", "na", "-", "--", "#n/a", "#value!", "#ref!",
    "#name?", "#null!", "#div/0!", "<empty>", "<na>",
}
EXCEL_ERRORS = ["#REF!", "#NAME?", "#VALUE!", "#N/A", "#NULL!", "#DIV/0!", "#NUM!"]

ROUTES = [  # longest first
    "INTRA-ARTICULAR", "INTRAVENOUS", "INTRAMUSCULAR", "SUBCUTANEOUS", "INTRADERMAL", "INTRATHECAL",
    "INTRAVITREAL", "INTRAVESICAL", "INTRASPINAL", "INTRAOCULAR", "INTRALESIONAL", "ENDOTRACHEAL",
    "HEMODIALYSIS", "IRRIGATION", "TRANSDERMAL", "PERIODONTAL", "PARENTERAL", "OPHTHALMIC",
    "RESPIRATORY", "SUBLINGUAL", "CUTANEOUS", "EPIDURAL", "URETHRAL", "VAGINAL", "TOPICAL",
    "RECTAL", "BUCCAL", "DENTAL", "NASAL", "OTIC", "ORAL",
]
ROUTE_RE = r"(?P<route>" + "|".join(ROUTES) + r")(?:\s*\((?:INHALATION|[A-Z ]+)\))?"
PARENTERAL_UMBRELLA = {"PARENTERAL", "INTRAVENOUS", "INTRAMUSCULAR", "SUBCUTANEOUS", "INTRADERMAL"}

FORM_BASES = [
    "TABLET", "CAPSULE", "INJECTION", "SOLUTION", "SUSPENSION", "CREAM", "OINTMENT", "GEL", "SYRUP",
    "POWDER", "SPRAY", "SUPPOSITORY", "EMULSION", "PATCH", "LOTION", "DROPS", "DROP", "AEROSOL", "FILM",
    "GRANULE", "GRANULES", "PASTE", "LIQUID", "KIT", "IMPLANT", "INHALANT", "LOZENGE", "PELLET", "SHAMPOO",
    "ELIXIR", "FOAM", "INSERT", "TROCHE", "GUM", "WAFER", "CONCENTRATE", "DISC", "RING", "JELLY",
    "TINCTURE", "SPONGE", "DRESSING", "SWAB", "ENEMA", "IRRIGANT", "CLEANSER", "SOAP", "STICK", "MOUTHWASH",
    "FIBER", "DOUCHE", "OIL", "MASK",
]
FORM_ABBREV = {
    "TAB": "TABLET", "TABS": "TABLET", "CAP": "CAPSULE", "CAPS": "CAPSULE", "INJ": "INJECTION",
    "SYR": "SYRUP", "SUPP": "SUPPOSITORY", "SUSP": "SUSPENSION", "SOL": "SOLUTION",
    "OINT": "OINTMENT", "AMP": "INJECTION", "AMPOULE": "INJECTION",
}
FORM_QUALIFIER_MAP = [
    (r"EXTENDED[- ]RELEASE|SUSTAINED[- ]RELEASE|CONTROLLED[- ]RELEASE|PROLONGED", "ER"),
    (r"DELAYED[- ]RELEASE|ENTERIC", "DR"),
    (r"CHEWABLE", "CHEW"),
    (r"ORALLY DISINTEGRATING|DISPERSIBLE", "ODT"),
    (r"EFFERVESCENT", "EFFERV"),
    (r"FOR SUSPENSION", "RECON_SUSP"),
    (r"FOR SOLUTION", "RECON_SOLN"),
    (r"LYOPHILIZED", "LYO"),
    (r"CONCENTRATE", "CONC"),
    (r"EMULSION", "EMUL"),
    (r"LIPOSOM", "LIPO"),
    (r"METERED", "METERED"),
]
IGNORED_QUALIFIERS = r"FILM[- ]COATED|SUGAR[- ]COATED|GELATIN[- ]COATED|COATED|LIQUID FILLED|PELLETS"

SALT_WORDS = {
    "HYDROCHLORIDE", "HCL", "SODIUM", "POTASSIUM", "CALCIUM", "SULFATE", "SULPHATE", "MALEATE", "FUMARATE",
    "TARTRATE", "MESYLATE", "BESYLATE", "ACETATE", "PHOSPHATE", "CITRATE", "SUCCINATE", "BROMIDE",
    "CHLORIDE", "NITRATE", "HYDROBROMIDE", "DIHYDRATE", "MONOHYDRATE", "TRIHYDRATE", "ANHYDROUS",
    "HEMIHYDRATE", "TROMETHAMINE", "MAGNESIUM", "DISODIUM", "LACTATE", "GLUCONATE", "OXALATE", "PAMOATE",
    "DIPROPIONATE", "VALERATE", "PROPIONATE", "BITARTRATE", "BESILATE", "MESILATE", "DIHYDROCHLORIDE",
}
ELEMENT_ONLY = {
    "SODIUM", "POTASSIUM", "CALCIUM", "MAGNESIUM", "ZINC", "IRON", "LITHIUM", "AMMONIUM",
    "SILVER", "COPPER", "SELENIUM", "WATER",
}

RADIO_RE = re.compile(
    r"\b(MCI|MBQ|GBQ|KBQ|FLUDEOXYGLUCOSE|TECHNETIUM|THALLIUM|LUTETIUM|GALLIUM|SM-EDTMP|"
    r"IODINE[- ]?131|I-131|SAMARIUM|RADIO\w*|99M?TC|MIBI|MDP|DTPA|SESTAMIBI)\b|\(\s*\d+\s*F\s*\)",
    re.I,
)
BIOLOGIC_RE = re.compile(
    r"\b(VACCINE|TOXOID|IMMUNE GLOBULIN|IMMUNOGLOBULIN|GLOBULIN|ANTIVENOM|ANTITOXIN|"
    r"ANTISERUM|ALBUMIN|FACTOR (?:VII|VIII|IX|X|XIII)|\w+MAB|\w+CEPT|INTERFERON|"
    r"ERYTHROPOIETIN|ERYTHROPOETIN|\w*GRASTIM|FIBRINOGEN|THROMBIN|BOTULINUM|HYALURONIDASE|"
    r"STREPTOKINASE|ALTEPLASE|TENECTEPLASE|\w+KINASE)\b",
    re.I,
)
COSMETIC_RE = re.compile(
    r"\b(SHAMPOO|CONDITIONER|BODY WASH|HAIR MASK|MASK|MOISTURI[ZS]\w*|SUNSCREEN|SUN CARE|"
    r"MOUTHWASH|TOOTHPASTE|DEODORANT|LIP BALM|SOAP|WIPES?|CLEANSER|TONER|MICELLAR|"
    r"HAIR (?:OIL|SERUM|COLOR|DYE|SPRAY|GEL)|FACE WASH|SCRUB|PERFUME|COLOGNE|NAIL|"
    r"SHAVING|AFTER ?SHAVE|BODY (?:LOTION|CREAM|MIST|BUTTER)|HAND CREAM|FOOT CREAM|"
    r"ANTI[- ]?(?:ACNE|WRINKLE|AGING)|HYDRATING|EXTRACT|ARGAN)\b",
    re.I,
)
SUPPLEMENT_RE = re.compile(
    r"\b(WHEY|CREATINE|PROTEIN|BCAA|AMINO ACIDS?|MASS GAINER|PRE[- ]WORKOUT|ICE CREAM|"
    r"FORMULA|COMPOSITE|NUTRITION\w*|DIETARY|21ST CENTURY|OMEGA[- ]?3|COLLAGEN|PROBIOTIC|"
    r"HAIR, SKIN)\b",
    re.I,
)
DEVICE_RE = re.compile(
    r"\b(DEVICE|NEEDLE|SYRINGE|CATHETER|GLUCOMETER|LANCET|TEST STRIP|STRIPS?|PEN|"
    r"BANDAGE|GAUZE|DRESSING|MASKS?|GLOVES?|THERMOMETER|SPACER|NEBULI[ZS]ER)\b",
    re.I,
)
DEVICE_FA_RE = re.compile(r"(قلم|سرنگ|سوزن|نوار|دستگاه|گلوکومتر)")
CLINICAL_FORM_ROUTE = {
    "INTRAVENOUS", "INTRAMUSCULAR", "SUBCUTANEOUS", "PARENTERAL", "OPHTHALMIC", "NASAL",
    "VAGINAL", "RECTAL", "SUBLINGUAL", "ORAL", "RESPIRATORY", "OTIC", "TRANSDERMAL",
}

UNIT_MAP = {  # raw -> (canonical, family, factor_to_base)
    "MG": ("mg", "mass", 1.0), "MCG": ("mcg", "mass", 0.001), "UG": ("mcg", "mass", 0.001),
    "G": ("g", "mass", 1000.0), "GM": ("g", "mass", 1000.0), "KG": ("kg", "mass", 1e6),
    "NG": ("ng", "mass", 1e-6), "ML": ("mL", "vol", 1.0), "L": ("L", "vol", 1000.0),
    "DL": ("dL", "vol", 100.0), "IU": ("IU", "iu", 1.0), "[IU]": ("IU", "iu", 1.0),
    "U": ("unit", "iu", 1.0), "UNIT": ("unit", "iu", 1.0), "UNITS": ("unit", "iu", 1.0),
    "[USP'U]": ("unit", "iu", 1.0), "MEQ": ("mEq", "meq", 1.0), "MMOL": ("mmol", "meq", 1.0),
    "MOL": ("mol", "meq", 1000.0), "%": ("%", "pct", 1.0), "MCI": ("mCi", "act", 1.0),
    "UCI": ("uCi", "act", 0.001), "CI": ("Ci", "act", 1000.0), "MBQ": ("MBq", "act", 1 / 37.0),
    "GBQ": ("GBq", "act", 1000 / 37.0), "{DOSE}": ("dose", "dose", 1.0),
    "DOSE": ("dose", "dose", 1.0), "DOSES": ("dose", "dose", 1.0), "[IU]/ML": None,
}
UNIT_RE = r"(?:\{DOSE\}|\[IU\]|\[USP'U\]|MG|MCG|UG|NG|KG|GM|G|ML|DL|L|IU|UNITS?|U|MEQ|MMOL|MOL|MCI|UCI|CI|MBQ|GBQ|DOSES?|%)"
NUM_RE = r"(?:\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?|\.\d+)"
QTY_RE = rf"(?:{NUM_RE})\s*(?:{UNIT_RE})?(?![A-Za-z])"
CHAIN_RE = re.compile(
    rf"(?<![\w.])(?P<chain>{NUM_RE}\s*(?:{UNIT_RE})(?![A-Za-z])(?:\s*/\s*{QTY_RE})*)",
    re.I,
)
UNITLESS_RATIO_RE = re.compile(rf"(?<![\w.])(?P<chain>{NUM_RE}\s*/\s*{NUM_RE})(?![\w%])")
COMP_RE = re.compile(rf"(?P<num>{NUM_RE})\s*(?P<unit>{UNIT_RE})?(?![A-Za-z])", re.I)

BRACKET_RE = re.compile(r"\[([^\]]*)\]")
PERSIAN_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")

FORM_PHRASE = (
    r"(?P<form>(?:" + "|".join(FORM_BASES) + r")(?:\s*/\s*[A-Z]+)?"
    r"(?:\s*,\s*[A-Z][A-Z\- ]*?)*)"
)
FORM_ROUTE_RE = re.compile(rf"(?<![A-Z0-9\-]){FORM_PHRASE}\s+{ROUTE_RE}(?![A-Z])")
FORM_ONLY_RE = re.compile(
    r"(?<![A-Z0-9\-])(?P<form>" + "|".join(list(FORM_BASES) + list(FORM_ABBREV)) + r")(?![A-Z])"
)

# ---------------------------------------------------------------------------
# Out-of-scope disposition taxonomy
# ---------------------------------------------------------------------------
SCOPE_REASON_CODES = {
    "cleaning_product": {
        "human_label": "Cleaning product",
        "description": "Detergents, bleach, dishwasher/laundry products, and surface or textile cleaners.",
        "example_regex_or_keywords": r"DETERGENT|BLEACH|DISHWASH|LAUNDRY|SURFACE CLEANER|CARPET SHAMPOO",
    },
    "cosmetic": {
        "human_label": "Cosmetic / personal care",
        "description": "Creams, lotions, shampoos, soaps, toothpaste, sun care, and similar personal-care items.",
        "example_regex_or_keywords": r"CREAM|LOTION|SHAMPOO|SOAP|TOOTHPASTE|SUNSCREEN|MOISTURIZING",
    },
    "supplement": {
        "human_label": "Supplement",
        "description": "Vitamins, minerals, protein powders, herbal products, amino acids, and sports nutrition.",
        "example_regex_or_keywords": r"VITAMIN|MINERAL|WHEY|PROTEIN|COLLAGEN|BCAA|CREATINE|MULTIVITAMIN",
    },
    "device": {
        "human_label": "Medical device / supply",
        "description": "Syringes without an active drug, catheters, dressings, test kits, and ostomy supplies.",
        "example_regex_or_keywords": r"SYRINGE|CATHETER|DRESSING|BANDAGE|TEST KIT|NEEDLE|GLOVE|OSTOMY",
    },
    "food": {
        "human_label": "Food / beverage",
        "description": "Honey, food oils, infant formula, tea, juice, dairy, and other ingested food items.",
        "example_regex_or_keywords": r"HONEY|OLIVE OIL|INFANT FORMULA|SIMILAC|TEA|JUICE|PANIR|CHEESE",
    },
    "radiopharmaceutical": {
        "human_label": "Radiopharmaceutical",
        "description": "Radioisotope-labeled tracers and products dosed in mCi/MBq.",
        "example_regex_or_keywords": r"18F|68Ga|177Lu|131I|99mTc|225Ac|153Sm|11C|90Y|mCi|MBq",
    },
    "vaccine_biologic": {
        "human_label": "Vaccine / biologic",
        "description": "Vaccines, immunoglobulins, toxoids, and monoclonal antibodies not already resolved as a drug L2.",
        "example_regex_or_keywords": r"VACCINE|IMMUNOGLOBULIN|TOXOID|MAB|GLOBULIN",
    },
    "veterinary": {
        "human_label": "Veterinary product",
        "description": "Animal-only products, feeds, and livestock/poultry items.",
        "example_regex_or_keywords": r"VETERINARY|ANIMAL FEED|POULTRY|LIVESTOCK",
    },
    "unknown_non_drug": {
        "human_label": "Unknown non-drug",
        "description": "Quarantine fallback used only when no other reason rule fires and no L2 signature exists.",
        "example_regex_or_keywords": r"fallback:quarantine+no_l2_signature",
    },
}
OUT_OF_SCOPE_CODES = frozenset(SCOPE_REASON_CODES)
SCOPE_DISPOSITIONS = frozenset({"in_scope_drug", "out_of_scope", "needs_review"})
