"""Candidate linking for rows with a missing gSrvCode (bucket C)."""

import re
from collections import defaultdict

import numpy as np
import pandas as pd

from .constants import BRACKET_RE
from .parser import route_class


def link_null_rows(rows, groups_df, vocab, topk=3):
    """Link null-gSrvCode rows by exact L2 signature, brand+signature, then TF-IDF fallback."""
    nulls = rows[
        (rows.gSrvCode == "")
        & rows.scope.isin(["drug", "vaccine_biologic", "radiopharmaceutical", "unknown"])
    ]
    if nulls.empty:
        return pd.DataFrame(columns=[
            "row_id", "wsSrvCode", "name", "rank", "method", "candidate_gSrvCode", "score", "confidence"
        ])
    gd = groups_df[groups_df.bucket.isin(["A", "B"])].copy()
    sig2codes = defaultdict(list)
    for r in gd.itertuples():
        if r.consensus_ingredients:
            key = (
                tuple(r.consensus_ingredients.split(" / ")),
                r.consensus_strength, r.consensus_form, route_class(r.consensus_route),
            )
            sig2codes[key].append(r.gSrvCode)
    brand_map = defaultdict(set)
    for r in rows[(rows.gSrvCode != "")].itertuples():
        P = r.P
        if P["pattern"] == "brand_first" and P["head_text"]:
            brand_map[(P["head_text"], P["strength_key"], P["form_key"], route_class(P["route"]))].add(r.gSrvCode)
    out = []
    unresolved = []
    for r in nulls.itertuples():
        P = r.P
        found = False
        if P["has_ingredient"]:
            key = (P["ingredients"], P["strength_key"], P["form_key"], route_class(P["route"]))
            for k, c in enumerate(sig2codes.get(key, [])[:topk]):
                out.append((
                    r.row_id, r.wsSrvCode, r.name, k + 1, "exact_L2_signature", c, 1.0,
                    "high" if len(sig2codes[key]) == 1 else "medium(multiple_codes_share_signature)",
                ))
                found = True
        elif P["pattern"] == "brand_first" and P["head_text"]:
            key = (P["head_text"], P["strength_key"], P["form_key"], route_class(P["route"]))
            cs = sorted(brand_map.get(key, []))
            for k, c in enumerate(cs[:topk]):
                out.append((
                    r.row_id, r.wsSrvCode, r.name, k + 1, "brand+signature_seen_elsewhere", c, 1.0,
                    "high" if len(cs) == 1 else "medium(multiple_codes)",
                ))
                found = True
        if not found:
            unresolved.append(r)
    if unresolved:
        try:
            from sklearn.feature_extraction.text import TfidfVectorizer

            disp = {}
            for r in rows[
                (rows.gSrvCode != "")
                & rows.scope.isin(["drug", "vaccine_biologic", "radiopharmaceutical"])
            ].itertuples():
                if r.P["has_ingredient"] and r.gSrvCode not in disp:
                    disp[r.gSrvCode] = r.P["name_clean"].upper()
            codes = list(disp)
            if codes:
                vec = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), min_df=1, sublinear_tf=True)
                M = vec.fit_transform([disp[c] for c in codes])
                Q = vec.transform([re.sub(BRACKET_RE, " ", r.P["name_clean"]).upper() for r in unresolved])
                for s in range(0, Q.shape[0], 500):
                    sim = (Q[s:s + 500] @ M.T).toarray()
                    for i in range(sim.shape[0]):
                        idx = np.argsort(-sim[i])[:topk]
                        r = unresolved[s + i]
                        for k, j in enumerate(idx):
                            out.append((
                                r.row_id, r.wsSrvCode, r.name, k + 1, "tfidf_char_ngram", codes[j],
                                float(round(sim[i, j], 4)),
                                "low(review)" if sim[i, j] < 0.85 else "medium(review)",
                            ))
        except Exception as e:
            for r in unresolved:
                out.append((r.row_id, r.wsSrvCode, r.name, 1, "none", "", 0.0, f"unresolved({type(e).__name__})"))
    return pd.DataFrame(out, columns=[
        "row_id", "wsSrvCode", "name", "rank", "method", "candidate_gSrvCode", "score", "confidence"
    ])
