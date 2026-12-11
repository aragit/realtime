"""IRC registry (26.pdf) extraction and generic-code table building."""

import os
import re
from collections import Counter

import pandas as pd

from .constants import FORM_BASES, FORM_ROUTE_RE, SALT_WORDS
from .parser import parse_name, route_class, split_ingredients


def build_registry_from_pdf(pdf_path, cache_csv=None):
    """Extract registry rows by PDF stream order and split cells at x-resets/gaps."""
    if cache_csv and os.path.exists(cache_csv):
        return pd.read_csv(cache_csv, dtype=str, keep_default_na=False)
    import pdfplumber

    def to_cells(ws):
        out, cell, prev = [], [], None
        for w in ws:
            if prev is not None and (
                w["x0"] < prev["x1"] - 1 or w["x0"] - prev["x1"] > 8 or abs(w["top"] - prev["top"]) > 4
            ):
                out.append(cell)
                cell = []
            cell.append(w)
            prev = w
        if cell:
            out.append(cell)
        return [" ".join(w["text"] for w in c) for c in out]

    rows, cur = [], []
    with pdfplumber.open(pdf_path) as pdf:
        for pi, p in enumerate(pdf.pages):
            for w in p.extract_words(use_text_flow=True):
                if w["text"] == "IRC":
                    cur = []
                    continue
                if re.fullmatch(r"\d{16}", w["text"]):
                    rows.append((pi + 1, to_cells(cur), w["text"]))
                    cur = []
                else:
                    cur.append(w)
    recs = []
    for page, cs, irc in rows:
        generic, code, brand, quality = "", "", "", "ambiguous"
        if len(cs) >= 3 and re.fullmatch(r"\d{1,6}", cs[-1]):
            code, generic = cs[-1], cs[-2]
            brand = cs[-3] if len(cs) >= 4 or not re.search(r"[\u0600-\u06FF]", cs[-3]) else ""
            quality = "clean" if FORM_ROUTE_RE.search(generic.upper()) else "ambiguous"
        elif cs:
            m = re.search(r"(?<!\d)(\d{1,6})$", cs[-1])
            if m:
                code = m.group(1)
                generic = cs[-1][: m.start()].strip()
        if not code:
            m = re.search(r"(?<!\d)(\d{1,6})\s*$", " ".join(cs))
            code = m.group(1) if m else ""
        recs.append({
            "page": page, "generic_code": code, "irc": irc, "brand_cell": brand,
            "generic_cell": generic, "quality": quality,
        })
    reg = pd.DataFrame(recs)
    if cache_csv:
        reg.to_csv(cache_csv, index=False, encoding="utf-8-sig")
    return reg


def registry_code_table(reg):
    """One generic string per code (mode over clean rows) plus parsed L2 signature."""
    rows = []
    for code, g in reg.groupby("generic_code"):
        clean = g[g.quality == "clean"]
        if len(clean):
            vc = clean.generic_cell.value_counts()
            gen, q = vc.index[0], "clean"
            alt = int(len(vc) - 1)
        else:
            gen, q, alt = "", "no_clean_row", 0
        p = parse_name(gen) if gen else None
        sig = None
        if p and p["strength_key"] is not None:
            ing = split_ingredients(p["ingredient_text"]) if p["ingredient_text"] else ((), (), ())
            sig = (ing[0], p["strength_key"], p["form_key"], route_class(p["route"]))
        rows.append({
            "generic_code": code, "n_irc_rows": len(g), "n_clean_rows": len(clean), "generic_name": gen,
            "n_alt_generic_strings": alt, "quality": q,
            "ingredients": " / ".join(ing[0]) if p and p["ingredient_text"] else "",
            "strength_key": p["strength_key"] if p else "", "form_key": p["form_key"] if p else "",
            "route": p["route"] if p else "", "pack_key": p["pack_key"] if p else "",
            "conc_mg_per_ml": p["conc_mg_per_ml"] if p else None,
        })
    return pd.DataFrame(rows)


def build_ingredient_vocab(reg_codes):
    """Build a vocabulary of uppercase ingredient tokens from registry rows."""
    vocab = Counter()
    for ing in reg_codes["ingredients"]:
        for part in str(ing).split(" / "):
            for tok in re.findall(r"[A-Z]{4,}", part.upper()):
                if tok not in SALT_WORDS and tok not in FORM_BASES:
                    vocab[tok] += 1
    return set(vocab)
