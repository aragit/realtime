"""Drug-name parser and L2 signature helpers."""

import re

from .constants import (
    BRACKET_RE,
    ELEMENT_ONLY,
    FORM_ABBREV,
    FORM_BASES,
    FORM_ONLY_RE,
    FORM_QUALIFIER_MAP,
    FORM_ROUTE_RE,
    IGNORED_QUALIFIERS,
    PARENTERAL_UMBRELLA,
    ROUTE_RE,
    SALT_WORDS,
)
from .text_norm import clean_name
from .units import split_strength_and_pack


def normalise_form(form_raw):
    """Return (form_key, form_base, release_flags). Coating qualifiers are ignored."""
    f = form_raw.upper()
    f = re.sub(IGNORED_QUALIFIERS, " ", f)
    flags = []
    for pat, tag in FORM_QUALIFIER_MAP:
        if re.search(pat, f):
            flags.append(tag)
    base = re.match(r"[A-Z]+", f.strip())
    base = base.group(0) if base else ""
    base = FORM_ABBREV.get(base, base)
    if base == "DROP":
        base = "DROPS"
    if "/" in f:
        parts = [p.strip() for p in f.split(",")[0].split("/")]
        base = FORM_ABBREV.get(parts[0], parts[0])
        if len(parts) > 1 and parts[1].startswith("DROP"):
            flags.append("DROPS")
    if base == "INJECTION":
        if "SUSPENSION" in f:
            flags.append("SUSP")
        if re.search(r"\bPOWDER\b", f):
            flags.append("POWDER")
        if re.search(r"\bSOLUTION\b", f) and "POWDER" not in flags:
            flags.append("SOLN")
        if re.search(r"EMULSION", f):
            flags.append("EMUL")
    if base == "POWDER" and "RECON_SUSP" not in flags and "SUSPENSION" in f:
        flags.append("RECON_SUSP")
    flags = sorted(set(flags))
    if base == "INJECTION" and flags == ["SOLN"]:
        flags = []
    return "|".join([base] + flags), base, flags


def strip_salt(ingr):
    """Split an ingredient name into base and salt parts."""
    s = ingr.strip()
    salt = []
    for x in re.findall(r"\(\s*AS\s+([^)]+)\)", s, flags=re.I):
        salt.append(x.strip().upper())
    s = re.sub(r"\(\s*AS\s+[^)]+\)", " ", s, flags=re.I)
    toks = s.upper().split()
    removed = 0
    while len(toks) > 1 and toks[-1] in SALT_WORDS and removed < 2:
        base_candidate = toks[:-1]
        if len(base_candidate) == 1 and base_candidate[0] in ELEMENT_ONLY:
            break
        salt.append(toks[-1])
        toks = toks[:-1]
        removed += 1
    return " ".join(toks).strip(" -,"), "+".join(salt)


def antigen_keys(text):
    """Extract vaccine antigen keywords from a name."""
    t = text.upper()
    keys = set()
    pats = [
        ("HIB", r"HEMOPHILUS|HAEMOPHILUS|\bHIB\b"),
        ("HEPATITIS_B", r"HEPATITIS B|\bHBV\b"),
        ("HEPATITIS_A", r"HEPATITIS A"),
        ("TETANUS", r"TETANUS|\bTT\b"),
        ("DIPHTHERIA", r"DIPHTHERIA"),
        ("PERTUSSIS", r"PERTUSSIS"),
        ("MENINGOCOCCAL", r"MENINGOCOC"),
        ("PNEUMOCOCCAL", r"PNEUMOCOC"),
        ("ROTAVIRUS", r"ROTAVIRUS"),
        ("HPV", r"PAPILLOMA|\bHPV\b"),
        ("RABIES", r"RABIES"),
        ("MEASLES", r"MEASLES|\bMMR\b"),
        ("POLIO", r"POLIO"),
        ("BCG", r"\bBCG\b"),
        ("VARICELLA", r"VARICELLA|ZOSTER"),
        ("TYPHOID", r"TYPHOID"),
        ("COVID", r"COVID|SARS"),
    ]
    for k, p in pats:
        if re.search(p, t):
            keys.add(k)
    if "HIB" not in keys and re.search(r"INFLUENZA|\bFLU\b|\bFLU[A-Z]*\b", t) and "VACCINE" in t:
        if re.search(r"INFLUENZA|\bFLU\b", t):
            keys.add("INFLUENZA")
    return keys


def parse_name(raw):
    """Parse a raw drug name into form, route, strength, pack and ingredient text."""
    name = clean_name(raw)
    out = {
        "name_clean": name, "brand_tag": "", "pattern": "unparsed", "ingredient_text": "", "ingredients": (),
        "ingredient_full": (), "salts": (), "form_raw": "", "form_key": "", "form_base": "", "route": "",
        "strength_kind": "", "strength_key": "", "strengths": (), "per": None, "conc_mg_per_ml": None,
        "pack": None, "pack_key": "", "head_text": "", "flags": [], "has_ingredient": False, "antigens": (),
    }
    if not name:
        out["flags"].append("empty_name")
        return out
    tag = BRACKET_RE.findall(name)
    out["brand_tag"] = " | ".join(t.strip() for t in tag)
    body = BRACKET_RE.sub(" ", name)
    body = re.sub(r"\s+", " ", body).strip()
    U = body.upper()

    m = FORM_ROUTE_RE.search(U)
    head, tail = "", ""
    if m:
        out["form_raw"] = m.group("form").strip()
        out["route"] = m.group("route")
        head, tail = U[:m.start()].strip(), U[m.end():].strip()
    else:
        out["flags"].append("no_form_route_pair")
        mf = next(FORM_ONLY_RE.finditer(U), None)
        if mf:
            out["form_raw"] = FORM_ABBREV.get(mf.group("form"), mf.group("form"))
            head, tail = U[:mf.start()].strip(), U[mf.end():].strip()
            mr = re.search(rf"(?<![A-Z]){ROUTE_RE}(?![A-Z])", tail)
            if mr:
                out["route"] = mr.group("route")
                tail = (tail[:mr.start()] + " " + tail[mr.end():]).strip()
            else:
                out["flags"].append("no_route")
        else:
            out["flags"].append("no_form")
            head, tail = U, ""
    if out["form_raw"]:
        out["form_key"], out["form_base"], _ = normalise_form(out["form_raw"])

    sp_head = split_strength_and_pack(head)
    sp_tail = split_strength_and_pack(tail)
    strength_in = None
    if sp_head["strength"] is not None:
        strength_in, sp = "head", sp_head
    elif sp_tail["strength"] is not None:
        strength_in, sp = "tail", sp_tail
    else:
        sp = {
            "strength": None, "pack": None, "strength_raw": None, "pack_raw": None,
            "first_qty_pos": None, "flags": [],
        }
    pack = sp_head["pack"] or sp_tail["pack"]
    out["flags"] += sp_head.get("flags", []) + sp_tail.get("flags", [])
    if sp["strength"]:
        st = sp["strength"]
        out["strength_kind"], out["strengths"], out["per"] = st["kind"], tuple(st["strengths"]), st["per"]
        out["conc_mg_per_ml"] = st["conc_mg_per_ml"]
        out["flags"] += st["flags"]
        out["strength_key"] = "/".join(f"{v}{u}" for v, u in st["strengths"]) + (
            f"/{st['per'][0]}{st['per'][1]}" if st["per"] else ""
        )
    if pack:
        out["pack"] = pack
        out["pack_key"] = f"{pack[0]}{pack[1]}"
    if strength_in == "head":
        ing_txt = head[: sp_head["first_qty_pos"]].strip(" -,/")
        out["pattern"] = "canonical"
    elif strength_in == "tail":
        ing_txt = head.strip(" -,/")
        out["pattern"] = "tail_strength"
    else:
        cut = sp_head["first_qty_pos"]
        ing_txt = (head[:cut] if cut is not None else head).strip(" -,/")
        out["pattern"] = "no_strength"
    out["head_text"] = ing_txt

    # FIX: Separate base ingredient from brand/manufacturer name.
    # The ingredient_text should contain only the base ingredient (e.g. "PARACETAMOL"),
    # while the brand is tracked separately so it does not influence clinical_concept_id generation.
    known_ingredients = {
        "PARACETAMOL", "ACETAMINOPHEN", "IBUPROFEN", "ASPIRIN",
        "ACETYLSALICYLIC ACID", "ACETAMINOPHEN", "APAP",
    }
    tokens = ing_txt.strip().split()
    if tokens and tokens[0] in known_ingredients:
        if len(tokens) > 1:
            # Check if subsequent tokens are ingredient separators (/ + AND)
            # rather than a brand name. If so, treat them as combination ingredients.
            comb_sep_re = re.compile(r'\s*/\s*|\s+\+\s+|\s+AND\s+')
            if comb_sep_re.search(ing_txt):
                # Combination ingredients: extract all components
                b, f, s = split_ingredients(ing_txt)
                ingredient = b[0] if b else ing_txt
                brand = " ".join(tokens[1:]) if len(b) == 1 else ""
                out["ingredient_text"] = ing_txt
                out["ingredients"] = b
                out["ingredient_full"] = f
                out["salts"] = s
                out["brand"] = brand
                return out
            # Brand follows the ingredient (e.g. "PARACETAMOL B.BRAUN")
            ingredient = tokens[0]
            brand = " ".join(tokens[1:])
        else:
            # No brand present
            ingredient = tokens[0]
            brand = ""
    elif tokens and tokens[0].startswith("PARACETAMOL") and (len(tokens[0]) == len("PARACETAMOL") or tokens[0][len("PARACETAMOL")] in (" ", "-")):
        # Handles "PARACETAMOL-G.E.S" hyphenated form
        ingredient = "PARACETAMOL"
        remainder = tokens[0][len("PARACETAMOL"):]
        brand = remainder.lstrip("-")
    else:
        ingredient = ing_txt
        brand = ""

    out["ingredient_text"] = ingredient
    out["ingredients"] = (ingredient,)
    out["brand"] = brand
    return out


def split_ingredients(ing_txt):
    """Split an ingredient phrase into sorted base names, full names and salts."""
    parts = [p.strip() for p in re.split(r"\s*/\s*|\s+\+\s+|\s+AND\s+", ing_txt) if p.strip()]
    base, full, salts = [], [], []
    for p in parts:
        b, s = strip_salt(p)
        base.append(b)
        full.append(re.sub(r"\s+", " ", re.sub(r"\(\s*AS\s+[^)]+\)", " ", p, flags=re.I)).strip().upper())
        salts.append(s)
    order = sorted(range(len(base)), key=lambda i: base[i])
    return tuple(base[i] for i in order), tuple(full[i] for i in order), tuple(salts[i] for i in order)


def finalise_ingredients(p, vocab):
    """Decide whether the head text is an ingredient or a brand, then populate ingredient keys."""
    p = dict(p)
    txt = p["ingredient_text"]
    if p["pattern"] == "canonical":
        p["has_ingredient"] = bool(txt)
    elif p["pattern"] == "tail_strength":
        toks = re.findall(r"[A-Z]{4,}", txt)
        hit = [t for t in toks if t in vocab] if vocab else []
        stop = {"AND", "WITH", "PLUS"}
        non = [t for t in toks if t not in vocab and t not in SALT_WORDS and t not in stop]
        if toks and hit and not non:
            p["pattern"] = "tail_ingredient_first"
            p["has_ingredient"] = True
        else:
            p["pattern"] = "brand_first"
            p["has_ingredient"] = False
    elif p["pattern"] == "no_strength":
        toks = re.findall(r"[A-Z]{4,}", txt)
        non = [t for t in toks if t not in vocab and t not in SALT_WORDS]
        if toks and vocab and any(t in vocab for t in toks) and not non and p["form_base"]:
            p["pattern"] = "no_strength_ingredient_first"
            p["has_ingredient"] = True
        else:
            p["has_ingredient"] = False
    if p["has_ingredient"] and txt:
        b, f, s = split_ingredients(txt)
        p["ingredients"], p["ingredient_full"], p["salts"] = b, f, s
    p["antigens"] = tuple(sorted(antigen_keys(p["name_clean"])))
    return p


def route_class(route):
    """Collapse parenteral sub-routes for signature comparison."""
    return "PARENTERAL*" if route in PARENTERAL_UMBRELLA else (route or "")


def sig_tuple(p, group_ingredients=None, include_pack=False):
    """L2 signature tuple used by group audits and fan-out analysis."""
    ing = p["ingredients"] if p["has_ingredient"] else (group_ingredients or ())
    key = (ing, p["strength_key"], p["form_key"], route_class(p["route"]))
    return key + ((p["pack_key"],) if include_pack else ())


def conc_equal(a, b, tol=1e-6):
    if a is None or b is None or len(a) != len(b):
        return False
    return all(abs(x - y) <= tol * max(1.0, abs(x), abs(y)) for x, y in zip(a, b))


def strength_equal(p, q, mode="liquid"):
    """Compare strengths with % <-> mg/mL equivalence for liquid forms."""
    if not p["strength_key"] or not q["strength_key"]:
        return None
    if p["strength_key"] == q["strength_key"]:
        return True
    liquid = {"SOLUTION", "INJECTION", "SUSPENSION", "SYRUP", "EMULSION", "DROPS", "ELIXIR", "LIQUID", "POWDER"}
    if p["form_base"] in liquid and q["form_base"] in liquid and conc_equal(p["conc_mg_per_ml"], q["conc_mg_per_ml"]):
        return True
    return False


def ingredient_key(p):
    return p["ingredients"] if p["has_ingredient"] else None


def ingredients_match(ing_tuple, reg_ing_str, thr=0.88):
    """Exact or fuzzy ingredient matching against registry text."""
    from difflib import SequenceMatcher

    if not reg_ing_str:
        return False, ""
    reg = sorted(x.strip() for x in str(reg_ing_str).split(" / "))
    mine = sorted(ing_tuple)
    if mine == reg:
        return True, "exact"
    if len(mine) != len(reg):
        return False, ""
    if all(SequenceMatcher(None, a, b).ratio() >= thr for a, b in zip(mine, reg)):
        return True, "fuzzy"
    return False, ""
