"""Strength, concentration and pack-size parsing."""

from .constants import CHAIN_RE, COMP_RE, UNIT_MAP, UNITLESS_RATIO_RE
from .text_norm import fnum


def _unit_info(u):
    if not u:
        return None
    key = u.upper()
    if key not in UNIT_MAP and key.replace("UNITS", "UNIT") in UNIT_MAP:
        key = key.replace("UNITS", "UNIT")
    return UNIT_MAP.get(key)


def parse_chain(chain):
    """Parse '325 mg/40 mg/200 mg' | '100 mg/1mL' | '5 %/5 %' | '40 mg/1'."""
    comps = []
    for part in chain.split("/"):
        m = COMP_RE.fullmatch(part.strip().replace("{dose}", "{DOSE}"))
        if not m:
            return None
        comps.append((fnum(m.group("num")), (m.group("unit") or "").upper()))
    return comps


def classify_chain(comps):
    """Classify a parsed quantity chain into strengths, per-unit denominator and mg/mL."""
    flags = []
    fam = [(_unit_info(u)[1] if _unit_info(u) else ("none" if u == "" else "unk")) for _, u in comps]
    per = None
    strengths = list(comps)
    last_v, last_u = comps[-1]
    if len(comps) >= 2:
        last_fam = fam[-1]
        prev_fam = fam[-2]
        is_den = (
            (last_fam in ("vol", "dose"))
            or (last_fam == "none" and last_v == 1)
            or (
                last_fam == "mass"
                and last_v == 1
                and prev_fam == "mass"
                and comps[-2][1] in ("MG", "MCG", "UG")
                and last_u in ("G", "GM")
            )
        )
        if is_den and prev_fam not in ("vol", "dose"):
            per = (last_v, last_u)
            strengths = comps[:-1]
        elif last_fam == "none" and last_v != 1:
            flags.append("unitless_component")
    canon = []
    for v, u in strengths:
        info = _unit_info(u)
        canon.append((v, info[0] if info else (u.lower() if u else "")))
    per_c = None
    if per:
        info = _unit_info(per[1])
        per_c = (per[0], info[0] if info else (per[1].lower() if per[1] else ""))
        if per_c[1] == "" and per_c[0] == 1:
            per_c = None
            flags.append("unitless_denominator_1")
    conc_list = []
    ok = True
    for (v, _u_c), (_, u_raw) in zip(canon, strengths):
        info = _unit_info(u_raw)
        if not info:
            ok = False
            break
        if info[1] == "pct":
            conc_list.append(v * 10.0)
        elif info[1] == "mass" and per_c and per_c[1] == "mL":
            conc_list.append(v * info[2] / per_c[0])
        elif info[1] == "mass" and per_c and per_c[1] == "L":
            conc_list.append(v * info[2] / (per_c[0] * 1000.0))
        else:
            ok = False
            break
    conc = tuple(round(c, 6) for c in conc_list) if ok and conc_list else None
    kind = "ratio" if per_c else ("single" if len(canon) == 1 else "combo")
    return {"strengths": canon, "per": per_c, "conc_mg_per_ml": conc, "kind": kind, "flags": flags}


def split_strength_and_pack(text):
    """Find the first active quantity as strength and the last product-size chain as pack."""
    chains = []
    for m in CHAIN_RE.finditer(text):
        comps = parse_chain(m.group("chain"))
        if comps:
            chains.append((m.start(), m.end(), m.group("chain"), comps))
    res = {
        "strength": None, "pack": None, "strength_span": None, "first_qty_pos": None,
        "flags": [], "strength_raw": None, "pack_raw": None,
    }
    has_active = False
    for _s, _e, _raw, _c in chains:
        _f = [(_unit_info(u)[1] if _unit_info(u) else "unk") for _, u in _c]
        if not all(f in ("vol", "dose") for f in _f) and not (
            len(_c) == 1 and _f[0] == "mass" and _c[0][1] in ("G", "KG", "GM")
        ):
            has_active = True
    if not has_active:
        m = UNITLESS_RATIO_RE.search(text)
        if m:
            a, b = [fnum(x) for x in m.group("chain").split("/")]
            if b == 1 and 0 < a < 1:
                res["strength"] = {
                    "strengths": [(fnum(str(round(a * 100, 6))), "%")], "per": None, "kind": "single",
                    "conc_mg_per_ml": (round(a * 1000, 6),), "flags": ["unitless_ratio_assumed_w_v"],
                }
                res["strength_raw"] = m.group("chain")
                res["strength_span"] = (m.start(), m.end())
                res["flags"].append("unitless_ratio_assumed_w_v")
                res["first_qty_pos"] = min([m.start()] + [c[0] for c in chains])
                if not chains:
                    return res
    if not chains:
        return res
    if res["first_qty_pos"] is None:
        res["first_qty_pos"] = chains[0][0]
    pack_candidates = []
    for s, e, raw, comps in chains:
        info = classify_chain(comps)
        fams = [(_unit_info(u)[1] if _unit_info(u) else "unk") for _, u in comps]
        only_product_size = all(f in ("vol", "dose") for f in fams) or (
            len(comps) == 1 and fams[0] == "mass" and comps[0][1] in ("G", "KG", "GM")
        )
        if res["strength"] is None and not only_product_size:
            res["strength"] = info
            res["strength_raw"] = raw
            res["strength_span"] = (s, e)
        else:
            pack_candidates.append((s, raw, comps))
    if pack_candidates:
        _s, raw, comps = pack_candidates[-1]
        if len(comps) == 1:
            v, u = comps[0]
            info = _unit_info(u)
            res["pack"] = (v, info[0] if info else u.lower())
            res["pack_raw"] = raw
    return res
