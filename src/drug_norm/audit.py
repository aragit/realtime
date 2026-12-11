"""Coverage testing, L2 group audit and duplicate/link buckets."""

import json
import math
import os
from collections import Counter

import numpy as np
import pandas as pd

from .constants import PARENTERAL_UMBRELLA
from .inheritance import METHOD_AMBIGUOUS, METHOD_INHERITED, resolve_self_referential
from .io_loader import load_tamin
from .linking import link_null_rows
from .parser import (
    conc_equal,
    finalise_ingredients,
    ingredients_match,
    parse_name,
    route_class,
    sig_tuple,
    strength_equal,
)
from .registry import build_ingredient_vocab, build_registry_from_pdf, registry_code_table
from .scope import (
    apply_scope_disposition,
    build_out_of_scope_register,
    classify_scope,
    classify_scope_rows,
    scope_summary,
)


def name_length_stats(df):
    """Descriptive name-length and possible source-cap statistics."""
    raw_len = df["name"].str.len()
    mx = int(raw_len.max())
    vc = raw_len.value_counts().sort_index()
    at_max = int((raw_len == mx).sum())
    near = {int(k): int(vc.get(k, 0)) for k in range(max(mx - 5, 0), mx + 1)}
    pct = {f"p{_p}": float(np.percentile(raw_len, _p)) for _p in (50, 90, 95, 99, 99.9)}
    thresholds = {f">={t}": int((raw_len >= t).sum()) for t in (60, 80, 100, 120, 150, 200, 255)}
    hist = raw_len.groupby((raw_len // 10) * 10).size()
    prev = near.get(mx - 1, 0)
    pileup = at_max >= 20 and (at_max / len(df) >= 0.002 or at_max >= 5 * max(prev, 1))
    return {
        "rows": int(len(df)), "max_len": mx, "rows_at_max": at_max, "share_at_max": at_max / len(df),
        "mean_len": float(raw_len.mean()), "percentiles": pct, "counts_at_or_above": thresholds,
        "counts_near_max": near,
        "histogram_bin10": {f"{int(k)}-{int(k) + 9}": int(v) for k, v in hist.items()},
        "suspected_source_cap": bool(pileup),
        "interpretation": (
            "PILE-UP at the max length -> the source column may be capped; ask the insurer for untruncated names."
            if pileup
            else "No pile-up at the maximum -> no evidence of a hard cap in the source column."
        ),
    }


def cov_informative(df):
    return df["srvBimSw"].isin(["1", "2"])


def coverage_inheritance_test(df, min_pairs=200, agree_threshold=0.98):
    """Empirically test whether child coverage can be inherited from a group parent row."""
    d = df.copy()
    d["has_g"] = d["gSrvCode"] != ""
    d["is_self"] = d["has_g"] & (d["wsSrvCode"] == d["gSrvCode"])
    d["inf"] = cov_informative(d)
    gsize = d[d.has_g].groupby("gSrvCode").size()
    parents = d[d.is_self].set_index("gSrvCode")
    d["group_has_parent"] = d["gSrvCode"].isin(parents.index)
    d["group_size"] = d["gSrvCode"].map(gsize).fillna(0).astype(int)

    def role(r):
        if not r.has_g:
            return "null_gSrvCode"
        if r.is_self:
            return "parent_row(ws==g)"
        return "child_in_group_with_parent" if r.group_has_parent else "child_in_group_without_parent"

    d["role"] = d.apply(role, axis=1)
    by_role = {}
    for rl, x in d.groupby("role"):
        by_role[rl] = {
            "rows": int(len(x)),
            "informative_share": float(x.inf.mean()),
            "srvBimSw_counts": {k or "<EMPTY>": int(v) for k, v in x.srvBimSw.value_counts().items()},
        }

    ch = d[(d.role == "child_in_group_with_parent")].copy()
    ch["parent_sw"] = ch["gSrvCode"].map(parents["srvBimSw"])
    ch["parent_inf"] = ch["parent_sw"].isin(["1", "2"])
    both = ch[ch.inf & ch.parent_inf]
    agree = float((both.srvBimSw == both.parent_sw).mean()) if len(both) else float("nan")
    confusion = {
        f"child={a}|parent={b}": int(v)
        for (a, b), v in both.groupby(["srvBimSw", "parent_sw"]).size().items()
    }
    fillable = ch[(~ch.inf) & ch.parent_inf]
    infc = ch[ch.inf]
    sib = infc.groupby("gSrvCode").srvBimSw.nunique()
    multi = sib[infc.groupby("gSrvCode").size() >= 2]
    sib_unanimous = float((multi == 1).mean()) if len(multi) else float("nan")

    if len(both) < min_pairs:
        decision = "insufficient_evidence"
        why = (
            f"only {len(both)} child/parent pairs have BOTH values informative (need >= {min_pairs}); "
            "the association H1 can be described but H2 (agreement) cannot be validated."
        )
    elif agree >= agree_threshold:
        decision = "supported"
        why = f"agreement {agree:.3f} >= {agree_threshold} over {len(both)} pairs"
    else:
        decision = "not_supported"
        why = f"agreement {agree:.3f} < {agree_threshold} over {len(both)} pairs"

    cand = {}
    for rid, sw, st in zip(fillable.row_id, fillable.parent_sw, fillable.gSrvCode.map(parents["covStatus"])):
        cand[int(rid)] = (sw, st)
    return {
        "by_role": by_role,
        "children_in_parented_groups": int(len(ch)),
        "pairs_both_informative": int(len(both)),
        "agreement_rate": None if math.isnan(agree) else agree,
        "confusion": confusion,
        "children_empty_with_informative_parent_(fillable)": int(len(fillable)),
        "fill_value_distribution": {k: int(v) for k, v in fillable.parent_sw.value_counts().items()},
        "sibling_unanimity_rate_(groups>=2_informative_children)": None if math.isnan(sib_unanimous) else sib_unanimous,
        "groups_total": int(d[d.has_g].gSrvCode.nunique()),
        "groups_with_parent_row": int(d[d.is_self].gSrvCode.nunique()),
        "decision": decision, "decision_reason": why,
        "semantic_warning": (
            "Empty srvBimSw/covStatus means 'Tamin did not declare', which is NOT the same as 'covered'. "
            "Even when the data test passes, treat inherited values as inferred and confirm the rule with the insurer."
        ),
    }, cand


def compare_rows(a, b):
    """Return hard conflicts and soft differences between two parsed rows."""
    hard, soft = [], []
    if a["has_ingredient"] and b["has_ingredient"] and a["ingredients"] != b["ingredients"]:
        hard.append("ingredient")
    se = strength_equal(a, b)
    if se is False:
        hard.append("strength")
    if a["form_base"] and b["form_base"]:
        if a["form_key"] != b["form_key"]:
            (hard if a["form_base"] != b["form_base"] or set(a["form_key"].split("|")[1:]) != set(b["form_key"].split("|")[1:]) else soft).append("form")
    if a["route"] and b["route"] and a["route"] != b["route"]:
        if a["route"] in PARENTERAL_UMBRELLA and b["route"] in PARENTERAL_UMBRELLA and "PARENTERAL" in (a["route"], b["route"]):
            soft.append("route_umbrella")
        else:
            hard.append("route")
    if a["pack_key"] and b["pack_key"] and a["pack_key"] != b["pack_key"]:
        soft.append("pack")
    if a["has_ingredient"] and b["has_ingredient"] and a["ingredients"] == b["ingredients"] and a["salts"] != b["salts"]:
        soft.append("salt")
    return hard, soft


def audit_groups(rows, reg_codes, vocab):
    """Audit gSrvCode groups into A/B/OUT_OF_SCOPE and annotate rows."""
    group_records = []
    row_bucket, row_reason = {}, {}
    drug_like = {"drug", "vaccine_biologic", "radiopharmaceutical", "unknown"}
    reg_idx = reg_codes.set_index("generic_code") if reg_codes is not None and len(reg_codes) else None
    reg_status_counter = Counter()

    for g, grp in rows[rows.gSrvCode != ""].groupby("gSrvCode", sort=False):
        P = list(grp["P"])
        scopes = list(grp["scope"])
        rids = list(grp["row_id"])
        scope_set = set(scopes)
        in_scope = [i for i, s in enumerate(scopes) if s in drug_like]
        if not in_scope:
            for r in rids:
                row_bucket[r] = "OUT_OF_SCOPE"
                row_reason[r] = "scope=" + "/".join(sorted(scope_set))
            group_records.append({
                "gSrvCode": g, "rows": len(rids), "bucket": "OUT_OF_SCOPE",
                "scope": "/".join(sorted(scope_set)), "reasons": "non-drug scope", "anchor": "",
                "consensus_ingredients": "", "consensus_strength": "", "consensus_form": "",
                "consensus_route": "", "consensus_pack": "", "registry_status": "",
            })
            continue
        reasons = []
        hard_types = Counter()
        votes = Counter(scopes[i] for i in in_scope if scopes[i] != "unknown")
        group_scope = votes.most_common(1)[0][0] if votes else "unknown"
        ds = {group_scope}
        if len(votes) > 1:
            if "radiopharmaceutical" in votes:
                hard_types["scope_mix"] += 1
                reasons.append("scope_mix:" + "/".join(sorted(votes)))
            else:
                reasons.append("soft:scope_vote_" + "/".join(f"{k}x{v}" for k, v in votes.most_common()))
        if (scope_set - drug_like) and in_scope:
            hard_types["scope_mix"] += 1
            reasons.append("scope_mix_with_nondrug:" + "/".join(sorted(scope_set)))
        anchors = [i for i in in_scope if P[i]["has_ingredient"]]
        cons_i = None
        if anchors:
            sigc = Counter(sig_tuple(P[i]) for i in anchors)
            top_sig = sigc.most_common(1)[0][0]
            cons_i = next(i for i in anchors if sig_tuple(P[i]) == top_sig)
        deviants = []
        soft_types = Counter()
        if cons_i is not None:
            for i in in_scope:
                if i == cons_i:
                    continue
                hard, soft = compare_rows(P[cons_i], P[i])
                for s in soft:
                    soft_types[s] += 1
                if hard:
                    deviants.append((rids[i], P[i]["name_clean"], hard))
                    for h in hard:
                        hard_types[h] += 1
        else:
            ref = in_scope[0]
            for i in in_scope[1:]:
                hard, soft = compare_rows(P[ref], P[i])
                for s in soft:
                    soft_types[s] += 1
                for h in hard:
                    hard_types[h] += 1
                if hard:
                    deviants.append((rids[i], P[i]["name_clean"], hard))
        if ds & {"vaccine_biologic"}:
            ant_sets = {P[i]["antigens"] for i in in_scope if P[i]["antigens"]}
            if len(ant_sets) > 1:
                hard_types["antigen_mix"] += 1
                reasons.append("antigen_sets:" + " vs ".join("+".join(a) for a in sorted(ant_sets)))
            cores = {P[i]["ingredient_text"] for i in anchors}
            if len(cores) > 1:
                hard_types["biologic_multi_core"] += 1
                reasons.append("biologic_cores=%d" % len(cores))
        reg_status = ""
        if reg_idx is not None:
            key = g.lstrip("0") or "0"
            if key in reg_idx.index and reg_idx.loc[key, "generic_name"]:
                rr = reg_idx.loc[key]
                if cons_i is not None:
                    c = P[cons_i]
                    ing_ok, ing_how = ingredients_match(c["ingredients"], rr["ingredients"])
                    str_ok = (c["strength_key"] == rr["strength_key"]) or conc_equal(
                        c["conc_mg_per_ml"], rr["conc_mg_per_ml"] if isinstance(rr["conc_mg_per_ml"], tuple) else None
                    )
                    form_ok = c["form_key"] == rr["form_key"]
                    route_ok = route_class(c["route"]) == route_class(rr["route"])
                    if ing_ok and str_ok and form_ok and route_ok:
                        reg_status = "confirmed" if ing_how == "exact" else "confirmed(fuzzy_ingredient)"
                    elif ing_ok and (str_ok or form_ok):
                        reg_status = "partial(" + ",".join(
                            n for n, ok in (("strength", str_ok), ("form", form_ok), ("route", route_ok)) if not ok
                        ) + ")"
                    elif ing_ok:
                        reg_status = "ingredient_only"
                    else:
                        reg_status = "mismatch"
                else:
                    reg_status = "in_registry_no_anchor"
            else:
                reg_status = "not_in_registry"
            reg_status_counter[reg_status.split("(")[0]] += 1
        if hard_types:
            bucket = "B"
        elif cons_i is None and len(in_scope) >= 2:
            bucket = "A"
            reasons.append("no_ingredient_anchor(all brand-first)")
        else:
            bucket = "A"
        if reg_status.startswith("mismatch"):
            bucket = "B"
            hard_types["registry_mismatch"] += 1
            reasons.append("registry_mismatch")
        if bucket == "B" and hard_types:
            reasons.append("hard:" + ",".join(f"{k}x{v}" for k, v in hard_types.items()))
        for t, v in soft_types.items():
            reasons.append(f"soft:{t}x{v}")
        cons = P[cons_i] if cons_i is not None else (P[in_scope[0]] if in_scope else None)
        cons_ing = " / ".join(cons["ingredients"]) if cons and cons["has_ingredient"] else ""
        for i, r in enumerate(rids):
            if i not in in_scope:
                row_bucket[r] = "OUT_OF_SCOPE"
                row_reason[r] = "scope=" + scopes[i]
                continue
            row_bucket[r] = bucket
            row_reason[r] = ";".join(reasons)
            if bucket == "B" and any(x[0] == r for x in deviants):
                row_reason[r] += ";DEVIANT_ROW"
        group_records.append({
            "gSrvCode": g, "rows": len(rids), "bucket": bucket, "scope": "/".join(sorted(scope_set)),
            "reasons": ";".join(reasons), "anchor": "yes" if cons_i is not None else "no",
            "consensus_ingredients": cons_ing,
            "consensus_strength": cons["strength_key"] if cons else "", "consensus_form": cons["form_key"] if cons else "",
            "consensus_route": cons["route"] if cons else "", "consensus_pack": cons["pack_key"] if cons else "",
            "registry_status": reg_status,
            "n_distinct_signatures": len({
                sig_tuple(P[i], tuple(cons["ingredients"]) if cons and cons["has_ingredient"] else None) for i in in_scope
            }),
            "deviant_examples": " || ".join(f"{d[0]}:{'+'.join(d[2])}:{d[1][:70]}" for d in deviants[:4]),
        })
    return pd.DataFrame(group_records), row_bucket, row_reason, reg_status_counter


def _cap_codes(codes, n=40):
    codes = list(codes)
    return ",".join(codes[:n]) + (f",...(+{len(codes) - n} more)" if len(codes) > n else "")


def cross_code_duplicates(groups_df):
    """Find true duplicate codes and pack-level splits across A/B groups."""
    gd = groups_df[(groups_df.bucket.isin(["A", "B"])) & (groups_df.consensus_ingredients != "")].copy()
    gd["sig_incl_pack"] = list(zip(
        gd.consensus_ingredients, gd.consensus_strength, gd.consensus_form,
        gd.consensus_route.map(route_class), gd.consensus_pack,
    ))
    gd["sig_core"] = list(zip(
        gd.consensus_ingredients, gd.consensus_strength, gd.consensus_form,
        gd.consensus_route.map(route_class),
    ))
    recs = []
    for key, g in gd.groupby("sig_incl_pack"):
        if len(g) > 1:
            recs.append({
                "type": "true_duplicate_codes(same L2 + same pack)", "ingredients": key[0],
                "strength": key[1], "form": key[2], "route": key[3], "pack": key[4],
                "n_codes": len(g), "codes": _cap_codes(g.gSrvCode), "total_rows": int(g.rows.sum()),
                "bucket_mix": "".join(sorted(set(g.bucket))),
            })
    for key, g in gd.groupby("sig_core"):
        packs = set(g.consensus_pack)
        if len(g) > 1 and len(packs) > 1:
            recs.append({
                "type": "pack_level_split(same L2, different pack - may be IDL design)",
                "ingredients": key[0], "strength": key[1], "form": key[2], "route": key[3],
                "pack": "|".join(sorted(packs)), "n_codes": len(g), "codes": _cap_codes(g.gSrvCode),
                "total_rows": int(g.rows.sum()), "bucket_mix": "".join(sorted(set(g.bucket))),
            })
    return pd.DataFrame(recs)


def _reg_agree(c):
    num = c.get("confirmed", 0)
    den = num + c.get("partial", 0) + c.get("mismatch", 0) + c.get("ingredient_only", 0)
    return f"{num}/{den} = {num / den:.1%}" if den else "n/a"


def md_table(d):
    return "\n".join(f"- **{k}**: {v}" for k, v in d.items())


def flatten_parsed(p):
    return {
        "pattern": p["pattern"], "brand_tag": p["brand_tag"], "head_text": p["head_text"],
        "ingredients": " / ".join(p["ingredients"]) if p["has_ingredient"] else "",
        "salts": " / ".join(s for s in p["salts"] if s), "strength_key": p["strength_key"],
        "conc_mg_per_ml": p["conc_mg_per_ml"], "form_key": p["form_key"], "route": p["route"],
        "pack_key": p["pack_key"], "antigens": "+".join(p["antigens"]), "parse_flags": ",".join(p["flags"]),
    }


def run_audit(tamin, out, sheet=None, pdf=None, registry_csv=None, fill_coverage=False):
    """Run the full L2 audit pipeline and write its artifacts."""
    os.makedirs(out, exist_ok=True)
    df, colmap = load_tamin(tamin, sheet)
    print(f"[load] {len(df):,} rows; columns mapped: {colmap}")

    df, inheritance = resolve_self_referential(df, return_summary=True)
    with open(os.path.join(out, "inheritance_summary.json"), "w", encoding="utf-8") as f:
        json.dump(inheritance, f, indent=2, ensure_ascii=False)
    df[df.resolution_method == METHOD_INHERITED].to_csv(
        os.path.join(out, "inheritance_resolved.csv"), index=False, encoding="utf-8-sig"
    )
    df[df.resolution_method == METHOD_AMBIGUOUS].to_csv(
        os.path.join(out, "inheritance_ambiguous.csv"), index=False, encoding="utf-8-sig"
    )
    print(f"[inheritance] {inheritance}")

    nl = name_length_stats(df)
    with open(os.path.join(out, "name_length_stats.json"), "w", encoding="utf-8") as f:
        json.dump(nl, f, indent=2, ensure_ascii=False)
    print(f"[names] max={nl['max_len']} rows_at_max={nl['rows_at_max']} ({nl['share_at_max']:.4%}); {nl['interpretation']}")

    cov, cand = coverage_inheritance_test(df)
    with open(os.path.join(out, "coverage_inheritance.json"), "w", encoding="utf-8") as f:
        json.dump(cov, f, indent=2, ensure_ascii=False)
    print(f"[coverage] decision={cov['decision']} - {cov['decision_reason']}")

    reg_codes, vocab = None, set()
    if pdf or registry_csv:
        cache = registry_csv or os.path.join(out, "registry_rows.csv")
        reg = build_registry_from_pdf(pdf, cache_csv=cache) if pdf else pd.read_csv(cache, dtype=str, keep_default_na=False)
        reg_codes = registry_code_table(reg)
        reg_codes.to_csv(os.path.join(out, "registry_codes_parsed.csv"), index=False, encoding="utf-8-sig")
        vocab = build_ingredient_vocab(reg_codes)
        print(f"[registry] rows={len(reg):,} codes={len(reg_codes):,} codes_with_clean_generic={int((reg_codes.quality == 'clean').sum()):,} vocab={len(vocab):,}")

    parsed = [finalise_ingredients(parse_name(n), vocab) for n in df["name"]]
    df["P"] = parsed
    sc = [classify_scope(n, p, vocab) for n, p in zip(df["name"], parsed)]
    df["scope"], df["scope_conf"], df["scope_reason"] = zip(*sc)
    print("[scope]", dict(Counter(df.scope)))
    print("[pattern]", dict(Counter(p["pattern"] for p in parsed)))

    scope_details = classify_scope_rows(df["name"], parsed, df["scope"])
    groups_df, row_bucket, row_reason, reg_status = audit_groups(df, reg_codes, vocab)
    df["bucket"] = df["row_id"].map(row_bucket).fillna("")
    df["bucket_reason"] = df["row_id"].map(row_reason).fillna("")
    df.loc[df.gSrvCode == "", "bucket"] = np.where(
        df.loc[df.gSrvCode == "", "scope"].isin(["drug", "vaccine_biologic", "radiopharmaceutical", "unknown"]),
        "C", "OUT_OF_SCOPE",
    )
    df.loc[df.gSrvCode == "", "bucket_reason"] = "null gSrvCode"
    df = apply_scope_disposition(df, scope_details)
    print("[scope-disposition]", dict(Counter(df.scope_disposition)))
    links = link_null_rows(df, groups_df, vocab)
    dup = cross_code_duplicates(groups_df)

    df["srvBimSw_candidate"] = df["row_id"].map(lambda r: cand.get(r, ("", ""))[0])
    df["covStatus_candidate"] = df["row_id"].map(lambda r: cand.get(r, ("", ""))[1])
    if fill_coverage:
        if cov["decision"] == "supported":
            df["srvBimSw_filled"] = np.where(df.srvBimSw == "", df.srvBimSw_candidate, df.srvBimSw)
            df["covStatus_filled"] = np.where(df.srvBimSw == "", df.covStatus_candidate, df.covStatus)
            print("[coverage] --fill-coverage applied to *_filled columns (originals untouched).")
        else:
            print(f"[coverage] --fill-coverage REFUSED: test decision is '{cov['decision']}'.")

    flat_df = pd.DataFrame([flatten_parsed(p) for p in parsed], index=df.index)
    rows_out = pd.concat([df.drop(columns=["P"]), flat_df], axis=1)
    rows_out.to_csv(os.path.join(out, "rows_audited.csv"), index=False, encoding="utf-8-sig")
    build_out_of_scope_register(rows_out).to_csv(
        os.path.join(out, "out_of_scope_register.csv"), index=False, encoding="utf-8-sig"
    )
    with open(os.path.join(out, "scope_summary.json"), "w", encoding="utf-8") as f:
        json.dump(scope_summary(rows_out), f, indent=2, ensure_ascii=False)
    groups_df.to_csv(os.path.join(out, "groups_audit.csv"), index=False, encoding="utf-8-sig")
    links.to_csv(os.path.join(out, "bucketC_link_candidates.csv"), index=False, encoding="utf-8-sig")
    dup.to_csv(os.path.join(out, "bucketD_cross_code_duplicates.csv"), index=False, encoding="utf-8-sig")
    groups_df[groups_df.bucket == "B"].to_csv(os.path.join(out, "bucketB_review_queue.csv"), index=False, encoding="utf-8-sig")

    rb = df.bucket.value_counts().to_dict()
    gb = groups_df.bucket.value_counts().to_dict()
    lines = [
        "# Drug audit report", f"- input: `{tamin}`  rows: **{len(df):,}**",
        "", "## 1. Name length", md_table({k: v for k, v in nl.items() if k in (
            "max_len", "rows_at_max", "share_at_max", "mean_len", "percentiles",
            "counts_at_or_above", "counts_near_max", "interpretation")}),
        "", "## 2. Coverage inheritance test", md_table({k: v for k, v in cov.items() if k not in ("by_role",)}),
        "", "### by role", md_table({k: v for k, v in cov["by_role"].items()}),
        "", "## 3. Scope", md_table(dict(Counter(df.scope))),
        "", "## 4. Parser patterns", md_table(dict(Counter(p["pattern"] for p in parsed))),
        "", "## 5. Buckets", f"- rows by bucket: {rb}", f"- groups by bucket: {gb}",
        f"- bucket C rows: {int((df.bucket == 'C').sum())}; with >=1 high-confidence candidate: "
        f"{links[links.confidence.str.startswith('high')].row_id.nunique() if len(links) else 0}",
        f"- bucket D cross-code duplicate sets: {len(dup)} ({dict(Counter(dup['type'])) if len(dup) else {}})",
        (f"- registry status over groups: {dict(reg_status)}; agreement among groups found in registry "
         f"(confirmed / (confirmed+partial+mismatch+ingredient_only)): {_reg_agree(reg_status)}")
        if reg_codes is not None else "- registry: not provided",
    ]
    with open(os.path.join(out, "audit_report.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    print(f"[done] outputs in {out}/  (rows_audited.csv, groups_audit.csv, bucketB_review_queue.csv, "
          f"bucketC_link_candidates.csv, bucketD_cross_code_duplicates.csv, audit_report.md, ...)")
    print("[buckets] rows:", rb, "| groups:", gb)
    return df, groups_df, links, dup, nl, cov
