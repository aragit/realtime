#!/usr/bin/env python3
import json
import math
import os
import re
from collections import Counter, defaultdict
from pathlib import Path

import pandas as pd

try:
    import pdfplumber
except Exception:
    pdfplumber = None

ROOT = Path('/home/mobius/drug_dupp')
OUT = ROOT / 'eda_output'
OUT.mkdir(exist_ok=True)
XLSX = ROOT / 'Tamin-drugs.xlsx'
PDF = ROOT / '26.pdf'
SHEET = 'داروهای تأمین'

PLACEHOLDERS = {'', 'na', 'n/a', 'null', 'none', 'nan', '<na>', '-', '--', '#ref!', '#value!', '#n/a', '#name?', '#null!', '#div/0!'}
EXCEL_ERRORS = ['#REF!', '#NAME?', '#VALUE!', '#N/A', '#NULL!', '#DIV/0!', '#NUM!']

DOSAGE_FORMS = [
    'TABLET','CAPSULE','CAPLET','SYRUP','SUSPENSION','SOLUTION','INJECTION','CREAM','OINTMENT','GEL','LOTION',
    'SHAMPOO','SOAP','DROPS','DROP','SPRAY','AEROSOL','POWDER','GRANULE','SACHET','SUPPOSITORY','AMPoule','AMPOULE',
    'VIAL','PATCH','MOUTHWASH','GARGLE','SERUM','MASK','CLEANSER','SUNSCREEN','SCRUB','FOAM','EMULSION'
]
ROUTES = ['ORAL','TOPICAL','PARENTERAL','IV','IM','SC','SUBCUTANEOUS','INTRAVENOUS','INTRAMUSCULAR','RECTAL','OPHTHALMIC','NASAL','INHALATION','SUBLINGUAL','BUCCAL','VAGINAL','OTIC']
FORM_RE = re.compile(r'\b(' + '|'.join(sorted(set(DOSAGE_FORMS), key=len, reverse=True)) + r')s?\b', re.I)
ROUTE_RE = re.compile(r'\b(' + '|'.join(sorted(set(ROUTES), key=len, reverse=True)) + r')\b', re.I)
STRENGTH_RE = re.compile(r'\b\d+(?:[\./,]\d+)?\s*(?:mg/ml|mcg/ml|g/ml|iu/ml|mg|mcg|µg|g|kg|ml|mL|l|L|iu|IU|%|mmol|mEq)\b', re.I)
PACK_RE = re.compile(r'\b\d+(?:[\./,]\d+)?\s*(?:tablet|tablets|capsule|capsules|cap|caps|sachet|sachets|ampoule|ampoules|vial|vials|ml|mL|l|L|g|kg|pcs?)\b', re.I)
LEADING_CODE_DUP_RE = re.compile(r'^\s*(\d{2,})\s+\1\b')
NON_ASCII_RE = re.compile(r'[^\x00-\x7F]')
STRAY_PUNCT_RE = re.compile(r'(?:[_]{2,}|[?]{2,}|[!]{2,}|\.{3,}|[~`^]{2,}|[|]{2,})')
SHORT_RE = re.compile(r'^\W*\w{1,3}\W*$')

# product type cues (non-drug / personal care) - heuristic
COSME_CUES = [
    'SHAMPOO','CREAM','LOTION','SOAP','CLEANSER','MASK','SUNSCREEN','SERUM','SCRUB','DEODORANT','TOOTHPASTE',
    'MOUTHWASH','HAIR','SKIN','NAIL','ANTI ACNE','ANTI FRECKLE','MOISTUR','CONDITIONER','WAX','GEL ','BODY',
    'FACE','LIP','COSMETIC','PERFUME','COLOGNE','BABY','DIAPER','WET WIPE','HYGIENE','SANITIZER'
]
DRUG_CUES = [
    'TABLET','CAPSULE','INJECTION','SYRUP','SUSPENSION','AMPOULE','VIAL','SUPPOSITORY','ORAL','PARENTERAL','MG','MCG','IU','%',
    'ANTIBIOT','INSULIN','VACCIN','OMEPRAZ','AMOX','METFORM','ACETAMIN','IBUPROF','PREDNIS','CETIRIZ','AZITH'
]
COSME_RE = re.compile(r'\b(' + '|'.join([re.escape(c.strip()) for c in COSME_CUES]) + r')\b', re.I)
DRUG_RE = re.compile(r'\b(' + '|'.join([re.escape(c.strip()) for c in DRUG_CUES]) + r')\b', re.I)


def is_placeholder(x):
    if x is None:
        return True
    s = str(x).strip()
    return s.lower() in PLACEHOLDERS


def norm_text(s):
    s = '' if s is None else str(s)
    s = s.replace('\u200c', ' ').replace('\xa0', ' ')
    s = re.sub(r'\s+', ' ', s).strip()
    return s


def norm_name_for_sig(name):
    s = norm_text(name).upper()
    s = re.sub(r'^\s*\d{2,}\s+', '', s)  # remove leading code-like token
    s = re.sub(r'\b\d+(?:[\./,]\d+)?\s*(?:MG/ML|MCG/ML|G/ML|IU/ML|MG|MCG|G|KG|ML|L|IU|%)\b', ' ', s)
    s = re.sub(r'\b\d+(?:[\./,]\d+)?\b', ' ', s)
    s = re.sub(r'[^A-Z0-9 ]+', ' ', s)
    s = re.sub(r'\s+', ' ', s).strip()
    return s


def detect_product_type(name):
    n = norm_text(name).upper()
    cos = bool(COSME_RE.search(n))
    drug = bool(DRUG_RE.search(n))
    if cos and not drug:
        return 'cosmeceutical/personal-care/otc-like'
    if drug and not cos:
        return 'clinical/pharmaceutical-like'
    if cos and drug:
        return 'mixed/ambiguous'
    return 'unknown'


def extract_tokens(name):
    n = norm_text(name)
    forms = sorted(set(m.group(1).upper() for m in FORM_RE.finditer(n)))
    routes = sorted(set(m.group(1).upper() for m in ROUTE_RE.finditer(n)))
    strengths = [m.group(0) for m in STRENGTH_RE.finditer(n)]
    packs = [m.group(0) for m in PACK_RE.finditer(n)]
    return forms, routes, strengths, packs


def conflict_flags(name):
    n = norm_text(name).upper()
    flags = []
    product_form_conflicts = [
        ('SHAMPOO', {'LOTION','AEROSOL','SOLUTION','CREAM','GEL','SPRAY'}),
        ('SOAP', {'LOTION','AEROSOL','SOLUTION','CREAM'}),
        ('MASK', {'LOTION','AEROSOL','SOLUTION'}),
        ('SERUM', {'LOTION','AEROSOL'}),
        ('MOUTHWASH', {'TABLET','CAPSULE'}),
    ]
    forms = set(m.group(1).upper() for m in FORM_RE.finditer(n))
    for prod, bad_forms in product_form_conflicts:
        if prod in n and (forms & bad_forms):
            flags.append(f'{prod}+{"/".join(sorted(forms & bad_forms))}')
    # shampoo/cleanser etc should usually be topical; flag odd oral/parenteral
    if any(p in n for p in ['SHAMPOO','SOAP','CLEANSER','SUNSCREEN','LOTION','CREAM','SERUM','MASK']) and any(r in n for r in [' ORAL',' PARENTERAL',' INTRAVENOUS',' INTRAMUSCULAR']):
        flags.append('topical-product-with-systemic-route')
    return flags


def row_to_str_cols(row):
    return {k: norm_text(v) for k, v in row.items()}


def main():
    df = pd.read_excel(XLSX, sheet_name=SHEET, dtype=str)
    df.columns = [norm_text(c) for c in df.columns]
    raw_rows = len(df)
    # standardize expected names if present
    colmap = {}
    for c in df.columns:
        cl = c.lower()
        if 'wssrvcode' in cl or 'srvcode' in cl and 'g' not in cl.replace('ws',''):
            colmap.setdefault('wsSrvCode', c)
        if 'gsrvcode' in cl or 'ژنریک' in c:
            colmap.setdefault('gSrvCode', c)
        if c == 'نام دارو' or 'name' in cl:
            colmap.setdefault('name', c)
        if 'srvbimsw' in cl or 'کد پوشش' in c:
            colmap.setdefault('srvBimSw', c)
        if 'وضعیت پوشش' in c or 'covstatus' in cl:
            colmap.setdefault('covStatus', c)
    # fallback by exact known names
    for k,v in [('wsSrvCode','کد دارو در تأمین (wsSrvCode)'),('gSrvCode','کد ژنریک (gSrvCode)'),('name','نام دارو'),('srvBimSw','کد پوشش (srvBimSw)'),('covStatus','وضعیت پوشش')]:
        if v in df.columns: colmap[k]=v

    summary = {}
    summary['dataset'] = {
        'path': str(XLSX),
        'sheet': SHEET,
        'rows': raw_rows,
        'columns': df.columns.tolist(),
        'column_map': colmap,
    }

    # schema / null / placeholder
    schema = []
    for c in df.columns:
        s = df[c]
        nulls = int(s.isna().sum())
        empties = int(s.fillna('').astype(str).map(is_placeholder).sum())
        nonempty = s.fillna('').astype(str).map(lambda x: not is_placeholder(x))
        inferred = str(s[nonempty].astype(str).map(lambda x: 'int' if re.fullmatch(r'-?\d+', x.strip()) else 'float' if re.fullmatch(r'-?\d+\.\d+', x.strip()) else 'str').mode().iloc[0]) if nonempty.any() else 'empty'
        schema.append({
            'column': c,
            'dtype': str(s.dtype),
            'inferred': inferred,
            'null_count': nulls,
            'null_pct': round(nulls/raw_rows*100, 4),
            'placeholder_count': empties,
            'placeholder_pct': round(empties/raw_rows*100, 4),
            'nonempty_count': int(nonempty.sum()),
            'unique_nonempty': int(s[nonempty].astype(str).str.strip().nunique()),
        })
    summary['schema'] = schema

    # duplicates
    df_str = df.fillna('').astype(str).apply(lambda col: col.str.strip())
    exact_dups = int(df_str.duplicated().sum())
    df_lower = df_str.apply(lambda col: col.str.lower())
    ci_dups = int(df_lower.duplicated().sum())
    summary['duplicates'] = {
        'exact_duplicate_rows': exact_dups,
        'case_insensitive_duplicate_rows': ci_dups,
        'exact_duplicate_pct': round(exact_dups/raw_rows*100,4),
        'case_insensitive_duplicate_pct': round(ci_dups/raw_rows*100,4),
    }

    # primary/service ID uniqueness
    id_cols = [colmap.get('wsSrvCode'), colmap.get('gSrvCode')]
    id_cols = [c for c in dict.fromkeys(id_cols) if c]
    id_report = {}
    for c in id_cols:
        s = df[c].fillna('').astype(str).str.strip()
        nonempty = s[~s.map(is_placeholder)]
        dup_vals = nonempty[nonempty.duplicated(keep=False)]
        top_dups = dup_vals.value_counts().head(15).to_dict()
        id_report[c] = {
            'nonempty': int(len(nonempty)),
            'unique_nonempty': int(nonempty.nunique()),
            'duplicate_rows': int(dup_vals.shape[0]),
            'duplicate_values': int(dup_vals.nunique()),
            'top_duplicates': top_dups,
        }
    summary['id_uniqueness'] = id_report

    # text/noise checks
    name_col = colmap.get('name')
    text_cols = [c for c in df.columns if df[c].dtype == object]
    noise = {}
    for c in text_cols:
        s = df[c].fillna('').astype(str)
        nonempty_mask = ~s.map(lambda x: is_placeholder(x))
        sn = s[nonempty_mask]
        noise[c] = {
            'excel_formula_errors': {e: int(sn.str.contains(re.escape(e), case=False, na=False).sum()) for e in EXCEL_ERRORS},
            'non_ascii_rows': int(sn.map(lambda x: bool(NON_ASCII_RE.search(norm_text(x)))).sum()),
            'stray_punct_rows': int(sn.map(lambda x: bool(STRAY_PUNCT_RE.search(norm_text(x)))).sum()),
            'very_short_rows': int(sn.map(lambda x: bool(SHORT_RE.match(norm_text(x)))).sum()),
            'mixed_script_rows': int(sn.map(lambda x: bool(re.search(r'[A-Za-z]', x)) and bool(re.search(r'[\u0600-\u06FF]', x))).sum()),
        }
        if c == name_col:
            noise[c]['duplicated_leading_code_rows'] = int(sn.map(lambda x: bool(LEADING_CODE_DUP_RE.match(norm_text(x)))).sum())
            noise[c]['duplicated_leading_code_examples'] = sn[sn.map(lambda x: bool(LEADING_CODE_DUP_RE.match(norm_text(x))))].head(10).tolist()
    summary['string_noise'] = noise

    # name token parsing
    token_summary = {}
    if name_col:
        names = df[name_col].fillna('').astype(str).map(norm_text)
        forms, routes, strengths, packs = [], [], [], []
        form_counter, route_counter = Counter(), Counter()
        unit_counter, pack_counter = Counter(), Counter()
        conflict_rows = []
        for idx, n in names.items():
            f,r,st,pk = extract_tokens(n)
            forms.append(f); routes.append(r); strengths.append(st); packs.append(pk)
            form_counter.update(f); route_counter.update(r)
            for s in st:
                m = re.search(r'(mg/ml|mcg/ml|g/ml|iu/ml|mg|mcg|µg|g|kg|ml|mL|l|L|iu|IU|%|mmol|mEq)', s, re.I)
                if m: unit_counter[m.group(1).lower()] += 1
            for p in pk:
                m = re.search(r'(tablet|tablets|capsule|capsules|cap|caps|sachet|sachets|ampoule|ampoules|vial|vials|ml|mL|l|L|g|kg|pcs?)', p, re.I)
                if m: pack_counter[m.group(1).lower()] += 1
            cf = conflict_flags(n)
            if cf:
                conflict_rows.append({'row_index': int(idx), 'name': n, 'conflicts': cf})
        token_summary = {
            'rows_with_any_form_token': int(sum(1 for f in forms if f)),
            'rows_with_any_route_token': int(sum(1 for r in routes if r)),
            'rows_with_any_strength_token': int(sum(1 for s in strengths if s)),
            'rows_with_any_pack_token': int(sum(1 for p in packs if p)),
            'top_forms': form_counter.most_common(25),
            'top_routes': route_counter.most_common(25),
            'top_strength_units': unit_counter.most_common(25),
            'top_pack_units': pack_counter.most_common(25),
            'product_type_dosage_form_conflicts': {
                'count': len(conflict_rows),
                'examples': conflict_rows[:30],
            }
        }
    summary['name_token_parsing'] = token_summary

    # coverage/domain breakdown
    cov = {}
    srv_col = colmap.get('srvBimSw')
    cov_col = colmap.get('covStatus')
    if srv_col and cov_col:
        ct = pd.crosstab(df[srv_col].fillna('').astype(str).str.strip().replace({'':'<EMPTY>'}),
                         df[cov_col].fillna('').astype(str).str.strip().replace({'':'<EMPTY>'}), dropna=False)
        ct_records = []
        for i, row in ct.iterrows():
            for j, val in row.items():
                ct_records.append({'srvBimSw': i, 'covStatus': j, 'count': int(val), 'pct': round(val/raw_rows*100,4)})
        cov['crosstab'] = ct_records
        cov['srvBimSw_counts'] = df[srv_col].fillna('').astype(str).str.strip().replace({'':'<EMPTY>'}).value_counts().to_dict()
        cov['covStatus_counts'] = df[cov_col].fillna('').astype(str).str.strip().replace({'':'<EMPTY>'}).value_counts().to_dict()
    # domain heuristic
    if name_col:
        ptype = df[name_col].fillna('').astype(str).map(detect_product_type)
        df['_ptype'] = ptype
        cov['product_type_counts'] = ptype.value_counts().to_dict()
        if cov_col:
            by_cov = df.groupby([df[cov_col].fillna('').astype(str).str.strip().replace({'':'<EMPTY>'}), '_ptype']).size().reset_index(name='count')
            cov['product_type_by_covStatus'] = by_cov.to_dict(orient='records')
        if srv_col:
            by_srv = df.groupby([df[srv_col].fillna('').astype(str).str.strip().replace({'':'<EMPTY>'}), '_ptype']).size().reset_index(name='count')
            cov['product_type_by_srvBimSw'] = by_srv.to_dict(orient='records')
    summary['coverage_domain'] = cov

    # grouping / fan-out
    fanout = {}
    gcol = colmap.get('gSrvCode')
    if gcol and name_col:
        tmp = df.copy()
        tmp['_name_norm'] = tmp[name_col].fillna('').astype(str).map(norm_name_for_sig)
        toks = tmp[name_col].fillna('').astype(str).map(extract_tokens)
        tmp['_forms'] = toks.map(lambda x: '|'.join(x[0]))
        tmp['_routes'] = toks.map(lambda x: '|'.join(x[1]))
        tmp['_strengths'] = toks.map(lambda x: '|'.join(sorted(set(x[2]))))
        tmp['_sig'] = tmp['_name_norm'] + '||' + tmp['_forms'] + '||' + tmp['_routes'] + '||' + tmp['_strengths']
        g = tmp[gcol].fillna('').astype(str).str.strip()
        valid = ~g.map(is_placeholder)
        grp = tmp.loc[valid].groupby(g[valid])
        multi = []
        for gcode, sub in grp:
            sigs = sub['_sig'].nunique()
            names_n = sub['_name_norm'].nunique()
            if sigs > 1 or names_n > 1:
                examples = sub[[colmap.get('wsSrvCode', sub.columns[0]), name_col, '_forms', '_routes', '_strengths']].head(8)
                ex = []
                for _, r in examples.iterrows():
                    ex.append({
                        'wsSrvCode': norm_text(r.get(colmap.get('wsSrvCode',''), '')),
                        'name': norm_text(r.get(name_col,'')),
                        'forms': norm_text(r.get('_forms','')),
                        'routes': norm_text(r.get('_routes','')),
                        'strengths': norm_text(r.get('_strengths','')),
                    })
                multi.append({
                    'gSrvCode': gcode,
                    'row_count': int(len(sub)),
                    'distinct_signatures': int(sigs),
                    'distinct_norm_names': int(names_n),
                    'examples': ex,
                })
        multi.sort(key=lambda x: (x['distinct_signatures'], x['row_count']), reverse=True)
        fanout['gSrvCode_fanout'] = {
            'groups_total': int(grp.ngroups),
            'groups_multi_signature': len(multi),
            'groups_multi_norm_name': int(sum(1 for m in multi if m['distinct_norm_names'] > 1)),
            'top_examples': multi[:25],
        }
        # also wsSrvCode->multiple names/signatures? rare, but useful
    summary['grouping_fanout'] = fanout

    # PDF registry profiling
    pdf_report = {'path': str(PDF), 'parsed': False}
    if PDF.exists() and pdfplumber is not None:
        try:
            rows = []
            with pdfplumber.open(PDF) as pdf:
                for pi, page in enumerate(pdf.pages):
                    tables = page.extract_tables() or []
                    for t in tables:
                        for r in t:
                            if not r: continue
                            cells = [norm_text(c) for c in r]
                            if not any(cells): continue
                            rows.append({'page': pi+1, 'cells': cells})
            # detect header
            data_rows = []
            header = None
            for r in rows:
                cells = r['cells']
                joined = ' '.join(cells)
                if 'IRC' in joined and ('کیرنژ' in joined or 'مان' in joined):
                    header = cells
                    continue
                # skip repeated header-like rows
                if 'IRC' in cells or 'کیرنژ دک' in joined:
                    continue
                data_rows.append(r)
            # Heuristic: last col IRC, 4th generic code, 3rd generic name
            parsed = []
            for r in data_rows:
                c = r['cells']
                # pad
                c = c + ['']*(6-len(c))
                irc = c[-1] if len(c)>=1 else ''
                gcode = c[3] if len(c) > 4 else ''
                gname = c[2] if len(c) > 3 else ''
                trade = c[1] if len(c) > 2 else ''
                maker = c[0] if len(c) > 1 else ''
                # clean IRC/gcode numeric-ish
                irc_clean = re.sub(r'\D','', irc)
                gcode_clean = re.sub(r'\D','', gcode)
                if not gcode_clean and not irc_clean and not gname:
                    continue
                parsed.append({
                    'page': r['page'], 'maker': maker, 'trade_name': trade, 'generic_name': gname,
                    'generic_code': gcode_clean or gcode, 'irc': irc_clean or irc
                })
            pdf_df = pd.DataFrame(parsed)
            pdf_report['parsed'] = True
            pdf_report['rows'] = int(len(pdf_df))
            pdf_report['columns_detected'] = ['maker','trade_name','generic_name','generic_code','irc']
            pdf_report['header_detected'] = header
            if not pdf_df.empty:
                # errors/malformed
                err_mask = pdf_df.apply(lambda col: col.astype(str).str.contains('|'.join([re.escape(e) for e in EXCEL_ERRORS]), case=False, na=False)).any(axis=1)
                pdf_report['excel_error_rows'] = int(err_mask.sum())
                pdf_report['excel_error_examples'] = pdf_df[err_mask].head(20).to_dict(orient='records')
                pdf_report['null_or_empty_generic_code'] = int(pdf_df['generic_code'].fillna('').astype(str).map(is_placeholder).sum())
                pdf_report['null_or_empty_generic_name'] = int(pdf_df['generic_name'].fillna('').astype(str).map(is_placeholder).sum())
                # fan-out by generic code
                pdf_df['_forms'] = pdf_df['generic_name'].map(lambda x: '|'.join(extract_tokens(x)[0]))
                pdf_df['_routes'] = pdf_df['generic_name'].map(lambda x: '|'.join(extract_tokens(x)[1]))
                pdf_df['_strengths'] = pdf_df['generic_name'].map(lambda x: '|'.join(sorted(set(extract_tokens(x)[2]))))
                pdf_df['_packs'] = pdf_df['generic_name'].map(lambda x: '|'.join(sorted(set(extract_tokens(x)[3]))))
                multi = []
                for gcode, sub in pdf_df[pdf_df['generic_code'].fillna('').astype(str).str.strip()!=''].groupby('generic_code'):
                    sig = (sub['_forms']+'||'+sub['_routes']+'||'+sub['_strengths']+'||'+sub['_packs'])
                    if sig.nunique() > 1:
                        multi.append({
                            'generic_code': gcode,
                            'row_count': int(len(sub)),
                            'distinct_signature_count': int(sig.nunique()),
                            'forms': sorted(set('|'.join(sub['_forms']).split('|')) - {''}),
                            'routes': sorted(set('|'.join(sub['_routes']).split('|')) - {''}),
                            'strengths': sorted(set('|'.join(sub['_strengths']).split('|')) - {''})[:15],
                            'packs': sorted(set('|'.join(sub['_packs']).split('|')) - {''})[:15],
                            'examples': sub[['trade_name','generic_name','irc','page']].head(6).to_dict(orient='records'),
                        })
                multi.sort(key=lambda x:(x['distinct_signature_count'], x['row_count']), reverse=True)
                pdf_report['generic_code_multi_signature'] = {
                    'groups_total': int(pdf_df['generic_code'].nunique()),
                    'groups_multi_signature': len(multi),
                    'top_examples': multi[:25],
                }
        except Exception as e:
            pdf_report['error'] = str(e)
    summary['pdf_registry'] = pdf_report

    # diagnostic sample slice
    sample_rows = []
    seen_idx = set()
    def add_rows(mask, reason, n):
        if isinstance(mask, pd.Series):
            idxs = df.index[mask].tolist()
        else:
            idxs = list(mask)
        count = 0
        for i in idxs:
            if i in seen_idx:
                continue
            seen_idx.add(i)
            rec = {'sample_reason': reason}
            for k in ['wsSrvCode','gSrvCode','name','srvBimSw','covStatus']:
                c = colmap.get(k)
                rec[k] = norm_text(df.at[i,c]) if c else ''
            rec['product_type'] = detect_product_type(rec['name'])
            forms, routes, strengths, packs = extract_tokens(rec['name'])
            rec['forms'] = '|'.join(forms)
            rec['routes'] = '|'.join(routes)
            rec['strengths'] = '|'.join(strengths[:4])
            rec['conflicts'] = '|'.join(conflict_flags(rec['name']))
            rec['dup_leading_code'] = bool(LEADING_CODE_DUP_RE.match(rec['name']))
            sample_rows.append(rec)
            count += 1
            if count >= n:
                break

    if name_col:
        ptype = df[name_col].fillna('').astype(str).map(detect_product_type)
        drug_like = ptype.isin(['clinical/pharmaceutical-like','mixed/ambiguous'])
        covstatus = df[colmap.get('covStatus')].fillna('').astype(str) if colmap.get('covStatus') else pd.Series(['']*len(df))
        srv = df[colmap.get('srvBimSw')].fillna('').astype(str) if colmap.get('srvBimSw') else pd.Series(['']*len(df))
        covered = covstatus.str.contains('تحت پوشش|پوشش', na=False) & ~covstatus.str.contains('بدون پوشش', na=False) | srv.str.strip().eq('1')
        uncovered = covstatus.str.contains('بدون پوشش', na=False) | srv.str.strip().eq('2')
        add_rows((drug_like & covered), 'covered_drug_like', 8)
        add_rows((drug_like & uncovered), 'uncovered_drug_like', 8)
        cosme = ptype.eq('cosmeceutical/personal-care/otc-like') | df[name_col].fillna('').astype(str).str.contains('ZIXAR', case=False, na=False)
        add_rows(cosme, 'cosmeceutical_personal_care', 8)
        conflict_mask = df[name_col].fillna('').astype(str).map(lambda x: len(conflict_flags(x))>0)
        dup_mask = df[name_col].fillna('').astype(str).map(lambda x: bool(LEADING_CODE_DUP_RE.match(norm_text(x))))
        err_mask = df.apply(lambda col: col.fillna('').astype(str).str.contains('|'.join([re.escape(e) for e in EXCEL_ERRORS]), case=False, na=False)).any(axis=1)
        add_rows((conflict_mask | dup_mask | err_mask), 'conflict_dup_or_noise', 8)
        # multi-signature group examples
        gcol = colmap.get('gSrvCode')
        if gcol:
            tmp = df[[gcol, name_col]].copy()
            tmp['_sig'] = tmp[name_col].fillna('').astype(str).map(lambda n: norm_name_for_sig(n)+'||'+'|'.join(extract_tokens(n)[0])+'||'+'|'.join(extract_tokens(n)[1])+'||'+'|'.join(sorted(set(extract_tokens(n)[2]))))
            g = tmp[gcol].fillna('').astype(str).str.strip()
            valid = ~g.map(is_placeholder)
            counts = tmp.loc[valid].groupby(g[valid])['_sig'].nunique()
            multi_codes = set(counts[counts>1].index.astype(str).tolist())
            add_rows(df[gcol].fillna('').astype(str).str.strip().isin(multi_codes), 'multi_signature_gSrvCode', 8)

    sample_df = pd.DataFrame(sample_rows).head(40)
    sample_path = OUT / 'sample_slice.csv'
    sample_df.to_csv(sample_path, index=False)

    # write outputs
    json_path = OUT / 'eda_summary.json'
    with open(json_path, 'w', encoding='utf-8') as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)

    md_path = OUT / 'eda_summary.md'
    md = []
    md.append('# Tamin-drugs EDA Summary\n')
    md.append('## Dataset & Schema\n')
    md.append(f"- Rows: **{summary['dataset']['rows']}**")
    md.append(f"- Columns: {', '.join(summary['dataset']['columns'])}")
    md.append(f"- Column map: `{json.dumps(summary['dataset']['column_map'], ensure_ascii=False)}`")
    md.append(f"- Exact duplicate rows: **{summary['duplicates']['exact_duplicate_rows']}** ({summary['duplicates']['exact_duplicate_pct']}%)")
    md.append(f"- Case-insensitive duplicate rows: **{summary['duplicates']['case_insensitive_duplicate_rows']}** ({summary['duplicates']['case_insensitive_duplicate_pct']}%)\n")
    md.append('| Column | dtype | inferred | null % | placeholder % | unique nonempty |')
    md.append('|---|---|---:|---:|---:|---:|')
    for s in summary['schema']:
        md.append(f"| {s['column']} | {s['dtype']} | {s['inferred']} | {s['null_pct']} | {s['placeholder_pct']} | {s['unique_nonempty']} |")
    md.append('\n## ID Uniqueness\n')
    for c, r in summary['id_uniqueness'].items():
        md.append(f"- **{c}**: nonempty={r['nonempty']}, unique={r['unique_nonempty']}, duplicate_rows={r['duplicate_rows']}, duplicate_values={r['duplicate_values']}")
        if r['top_duplicates']:
            md.append(f"  - top duplicates: {list(r['top_duplicates'].items())[:5]}")
    md.append('\n## String Noise / Extraction\n')
    for c, r in summary['string_noise'].items():
        err_total = sum(r['excel_formula_errors'].values())
        md.append(f"- **{c}**: excel_errors={err_total}, non_ascii={r['non_ascii_rows']}, stray_punct={r['stray_punct_rows']}, very_short={r['very_short_rows']}, mixed_script={r['mixed_script_rows']}" + (f", dup_leading_code={r.get('duplicated_leading_code_rows',0)}" if c==name_col else ''))
    if summary.get('name_token_parsing'):
        tp = summary['name_token_parsing']
        md.append('\n## Name Token Parsing\n')
        md.append(f"- rows with form: {tp['rows_with_any_form_token']}, route: {tp['rows_with_any_route_token']}, strength: {tp['rows_with_any_strength_token']}, pack: {tp['rows_with_any_pack_token']}")
        md.append(f"- top forms: {tp['top_forms'][:10]}")
        md.append(f"- top routes: {tp['top_routes'][:10]}")
        md.append(f"- top strength units: {tp['top_strength_units'][:10]}")
        md.append(f"- conflicts: {tp['product_type_dosage_form_conflicts']['count']}")
        for ex in tp['product_type_dosage_form_conflicts']['examples'][:10]:
            md.append(f"  - row {ex['row_index']}: {ex['conflicts']} | {ex['name'][:140]}")
    md.append('\n## Coverage & Domain\n')
    cov = summary.get('coverage_domain',{})
    if cov.get('srvBimSw_counts'): md.append(f"- srvBimSw counts: {cov['srvBimSw_counts']}")
    if cov.get('covStatus_counts'): md.append(f"- covStatus counts: {cov['covStatus_counts']}")
    if cov.get('product_type_counts'): md.append(f"- product type heuristic: {cov['product_type_counts']}")
    md.append('\n## Grouping / Fan-out\n')
    gf = summary.get('grouping_fanout',{}).get('gSrvCode_fanout')
    if gf:
        md.append(f"- gSrvCode groups: {gf['groups_total']}, multi-signature: {gf['groups_multi_signature']}, multi-norm-name: {gf['groups_multi_norm_name']}")
        for ex in gf['top_examples'][:10]:
            md.append(f"  - gSrvCode {ex['gSrvCode']}: rows={ex['row_count']}, sigs={ex['distinct_signatures']}, names={ex['distinct_norm_names']}")
            for e in ex['examples'][:2]:
                md.append(f"    - {e['wsSrvCode']} | {e['name'][:120]} | {e['forms']} | {e['routes']} | {e['strengths']}")
    md.append('\n## PDF Registry (26.pdf)\n')
    pr = summary.get('pdf_registry',{})
    md.append(f"- parsed: {pr.get('parsed')} rows={pr.get('rows')} excel_errors={pr.get('excel_error_rows')} empty_gcode={pr.get('null_or_empty_generic_code')} empty_gname={pr.get('null_or_empty_generic_name')}")
    if pr.get('generic_code_multi_signature'):
        ms = pr['generic_code_multi_signature']
        md.append(f"- generic code groups: {ms['groups_total']}, multi-signature: {ms['groups_multi_signature']}")
        for ex in ms['top_examples'][:10]:
            md.append(f"  - gcode {ex['generic_code']}: rows={ex['row_count']}, sigs={ex['distinct_signature_count']}, forms={ex['forms'][:5]}, routes={ex['routes'][:5]}")
    md.append('\n## Outputs\n')
    md.append(f"- `{json_path}`\n- `{md_path}`\n- `{sample_path}`")
    with open(md_path, 'w', encoding='utf-8') as f:
        f.write('\n'.join(md) + '\n')

    # concise terminal summary
    print('EDA complete')
    print(f"rows={summary['dataset']['rows']} cols={len(summary['dataset']['columns'])}")
    print(f"exact_dups={summary['duplicates']['exact_duplicate_rows']} ci_dups={summary['duplicates']['case_insensitive_duplicate_rows']}")
    if name_col:
        tp = summary['name_token_parsing']
        print(f"name_noise: dup_leading_code={summary['string_noise'][name_col].get('duplicated_leading_code_rows',0)} excel_errors={sum(summary['string_noise'][name_col]['excel_formula_errors'].values())} conflicts={tp['product_type_dosage_form_conflicts']['count']}")
    if gf:
        print(f"gSrvCode fanout: groups={gf['groups_total']} multi_signature={gf['groups_multi_signature']}")
    pr = summary.get('pdf_registry',{})
    if pr.get('parsed'):
        ms = pr.get('generic_code_multi_signature',{})
        print(f"pdf: rows={pr.get('rows')} multi_sig_gcode={ms.get('groups_multi_signature',0)} excel_errors={pr.get('excel_error_rows',0)}")
    print(f"outputs: {json_path}, {md_path}, {sample_path}")

if __name__ == '__main__':
    main()
