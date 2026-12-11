#!/usr/bin/env python3
import json
import re
from pathlib import Path

import pandas as pd

ROOT = Path('/home/mobius/drug_dupp')
XLSX = ROOT / 'Tamin-drugs.xlsx'
SHEET = 'داروهای تأمین'
OUT = ROOT / 'eda_output'
OUT.mkdir(exist_ok=True)

PLACEHOLDERS = {'', 'na', 'n/a', 'null', 'none', 'nan', '<na>', '-', '--'}

DOSAGE_FORMS = [
    'TABLET','CAPSULE','CAPLET','SYRUP','SUSPENSION','SOLUTION','INJECTION','CREAM','OINTMENT','GEL','LOTION',
    'SHAMPOO','SOAP','DROPS','DROP','SPRAY','AEROSOL','POWDER','GRANULE','SACHET','SUPPOSITORY','AMPoule','AMPOULE',
    'VIAL','PATCH','MOUTHWASH','GARGLE','SERUM','MASK','CLEANSER','SUNSCREEN','SCRUB','FOAM','EMULSION'
]
ROUTES = ['ORAL','TOPICAL','PARENTERAL','IV','IM','SC','SUBCUTANEOUS','INTRAVENOUS','INTRAMUSCULAR','RECTAL','OPHTHALMIC','NASAL','INHALATION','SUBLINGUAL','BUCCAL','VAGINAL','OTIC']
FORM_RE = re.compile(r'\b(' + '|'.join(sorted(set(DOSAGE_FORMS), key=len, reverse=True)) + r')s?\b', re.I)
ROUTE_RE = re.compile(r'\b(' + '|'.join(sorted(set(ROUTES), key=len, reverse=True)) + r')\b', re.I)


def norm_text(x):
    if x is None:
        return ''
    s = str(x).replace('\u200c', ' ').replace('\xa0', ' ')
    s = re.sub(r'\s+', ' ', s).strip()
    return s


def is_placeholder(x):
    return norm_text(x).lower() in PLACEHOLDERS


def norm_name_for_sig(name):
    s = norm_text(name).upper()
    s = re.sub(r'^\s*\d{2,}\s+', '', s)
    s = re.sub(r'\b\d+(?:[\./,]\d+)?\s*(?:MG/ML|MCG/ML|G/ML|IU/ML|MG|MCG|G|KG|ML|L|IU|%)\b', ' ', s)
    s = re.sub(r'\b\d+(?:[\./,]\d+)?\b', ' ', s)
    s = re.sub(r'[^A-Z0-9 ]+', ' ', s)
    s = re.sub(r'\s+', ' ', s).strip()
    return s


def extract_tokens(name):
    n = norm_text(name)
    forms = sorted(set(m.group(1).upper() for m in FORM_RE.finditer(n)))
    routes = sorted(set(m.group(1).upper() for m in ROUTE_RE.finditer(n)))
    strengths = sorted(set(m.group(0).upper() for m in re.finditer(r'\b\d+(?:[\./,]\d+)?\s*(?:MG/ML|MCG/ML|G/ML|IU/ML|MG|MCG|G|KG|ML|L|IU|%)\b', n, re.I)))
    return forms, routes, strengths


def signature(name):
    forms, routes, strengths = extract_tokens(name)
    return norm_name_for_sig(name) + '||' + '|'.join(forms) + '||' + '|'.join(routes) + '||' + '|'.join(strengths)


def main():
    df = pd.read_excel(XLSX, sheet_name=SHEET, dtype=str).fillna('')
    df.columns = [norm_text(c) for c in df.columns]
    colmap = {
        'wsSrvCode': 'کد دارو در تأمین (wsSrvCode)',
        'gSrvCode': 'کد ژنریک (gSrvCode)',
        'name': 'نام دارو',
        'srvBimSw': 'کد پوشش (srvBimSw)',
        'covStatus': 'وضعیت پوشش',
    }
    for k, v in colmap.items():
        if v not in df.columns:
            # fallback loose match
            matches = [c for c in df.columns if k.lower() in c.lower() or v.split('(')[0].strip() in c]
            if matches:
                colmap[k] = matches[0]
            else:
                raise SystemExit(f'Missing column for {k}')

    for c in colmap.values():
        df[c] = df[c].map(norm_text)

    df['_sig'] = df[colmap['name']].map(signature)
    gcol = colmap['gSrvCode']
    valid = ~df[gcol].map(is_placeholder)
    gdf = df.loc[valid].copy()

    grp = gdf.groupby(gcol, dropna=False)
    stats = grp.agg(
        row_count=(colmap['name'], 'size'),
        distinct_signature_count=('_sig', 'nunique'),
    ).reset_index()
    stats['gSrvCode'] = stats[gcol].astype(str)

    # Strata
    def stratum_for(row):
        n = int(row['row_count'])
        s = int(row['distinct_signature_count'])
        if n == 1 or s == 1:
            return 'single_row_or_single_signature'
        if 2 <= s <= 5:
            return 'low_medium_fanout_2_5'
        if 6 <= s <= 20:
            return 'medium_high_fanout_6_20'
        if s >= 21:
            return 'highest_fanout_20_plus'
        return 'other'

    stats['stratum'] = stats.apply(stratum_for, axis=1)

    # Deterministic selection
    sel = []
    def pick(stratum, n, sort_cols, ascending):
        cand = stats[stats['stratum'] == stratum].sort_values(sort_cols, ascending=ascending)
        chosen = cand.head(n).copy()
        return chosen

    # For single-signature, include both single-row and multi-row single-sig for diversity, deterministic by row_count desc, gSrvCode
    s1 = stats[stats['stratum'] == 'single_row_or_single_signature'].sort_values(
        ['row_count', 'distinct_signature_count', 'gSrvCode'], ascending=[False, True, True]
    ).head(10)
    s2 = stats[stats['stratum'] == 'low_medium_fanout_2_5'].sort_values(
        ['distinct_signature_count', 'row_count', 'gSrvCode'], ascending=[False, False, True]
    ).head(15)
    s3 = stats[stats['stratum'] == 'medium_high_fanout_6_20'].sort_values(
        ['distinct_signature_count', 'row_count', 'gSrvCode'], ascending=[False, False, True]
    ).head(15)
    s4 = stats[stats['stratum'] == 'highest_fanout_20_plus'].sort_values(
        ['distinct_signature_count', 'row_count', 'gSrvCode'], ascending=[False, False, True]
    ).head(10)

    selected = pd.concat([s1, s2, s3, s4], ignore_index=True)
    selected_codes = set(selected['gSrvCode'].astype(str))

    # Export all member rows for selected groups
    members = gdf[gdf[gcol].astype(str).isin(selected_codes)].copy()
    meta = selected.set_index('gSrvCode')[['row_count', 'distinct_signature_count', 'stratum']].to_dict('index')
    members['group_row_count'] = members[gcol].astype(str).map(lambda x: int(meta[x]['row_count']))
    members['group_distinct_signature_count'] = members[gcol].astype(str).map(lambda x: int(meta[x]['distinct_signature_count']))
    members['stratum_label'] = members[gcol].astype(str).map(lambda x: meta[x]['stratum'])

    out_cols = [colmap['wsSrvCode'], gcol, colmap['name'], colmap['srvBimSw'], colmap['covStatus'],
                'group_row_count', 'group_distinct_signature_count', 'stratum_label']
    export = members[out_cols].copy()
    export = export.rename(columns={
        colmap['wsSrvCode']: 'wsSrvCode',
        gcol: 'gSrvCode',
        colmap['name']: 'name',
        colmap['srvBimSw']: 'srvBimSw',
        colmap['covStatus']: 'covStatus',
    })
    # stable ordering by stratum, group size desc, gSrvCode, wsSrvCode
    stratum_order = {
        'single_row_or_single_signature': 0,
        'low_medium_fanout_2_5': 1,
        'medium_high_fanout_6_20': 2,
        'highest_fanout_20_plus': 3,
    }
    export['_so'] = export['stratum_label'].map(stratum_order).fillna(9)
    export = export.sort_values(['_so', 'group_distinct_signature_count', 'group_row_count', 'gSrvCode', 'wsSrvCode'],
                                ascending=[True, False, False, True, True]).drop(columns=['_so'])

    csv_path = OUT / 'gsrvcode_50_groups.csv'
    json_path = OUT / 'gsrvcode_50_groups.json'
    export.to_csv(csv_path, index=False)
    export.to_json(json_path, orient='records', force_ascii=False, indent=2)

    # Summary
    summary = {
        'selected_groups': int(selected['gSrvCode'].nunique()),
        'total_exported_rows': int(len(export)),
        'stratum_group_counts': selected.groupby('stratum')['gSrvCode'].nunique().to_dict(),
        'stratum_row_counts': export.groupby('stratum_label').size().to_dict(),
        'outputs': {'csv': str(csv_path), 'json': str(json_path)},
    }
    print('Stratum group counts:', summary['stratum_group_counts'])
    print('Stratum row counts:', summary['stratum_row_counts'])
    print('Total selected groups:', summary['selected_groups'])
    print('Total exported rows:', summary['total_exported_rows'])
    print('CSV:', csv_path)
    print('JSON:', json_path)

if __name__ == '__main__':
    main()
