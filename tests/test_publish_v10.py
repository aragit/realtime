"""Acceptance tests for v10.0 publish-only promote/demote."""

import csv
import json
import os
import re
import sys
from pathlib import Path

import pytest

BASE = str(Path(__file__).resolve().parents[1])
OUT = os.path.join(BASE, 'out_v10_promote')
V9 = os.path.join(BASE, 'out_v9_publish_naming')
BRACKET_RE = re.compile(r'\[[A-Z0-9][^\]]*\]')
CARNITINE_RE = re.compile(r'\b(L-CARNITINE|L CARNITINE|CARNITINE)\b', re.I)
SPORT_BRAND_RE = re.compile(r'\b(MUSCLE|SPORT|POWDER|GAINER|WHEY|AMINO|BCAA|PRE-WORKOUT)\b', re.I)
STRENGTH_RE = re.compile(r'\b\d+(?:\.\d+)?\s*(?:MG|MCG|G|ML|IU|MIU|MEQ|MMOL|U|UNITS)\b|\b\d+(?:\.\d+)?\s*%', re.I)
CLEAR_COSMETIC_RE = re.compile(
    r'\b(EYEBROW|EYELASH|VASELINE|PETROLEUM\s*JELLY|NAIL\s*GLUE|'
    r'HAIR\s*(GEL|STYLING|COLOR|DYE)|FACIAL\s*MASK|FACE\s*FLUID|BRIGHTENING\s*SERUM)\b',
    re.I,
)


def _load(path):
    with open(path, newline='', encoding='utf-8') as f:
        return list(csv.DictReader(f))


def _load_sig(path):
    with open(path, newline='', encoding='utf-8-sig') as f:
        return list(csv.DictReader(f))


def _json(path):
    with open(path, encoding='utf-8') as f:
        return json.load(f)


@pytest.fixture(scope='session')
def v10():
    return {
        'concepts': _load(os.path.join(OUT, 'doctor_search_concepts_v10.csv')),
        'variants': _load(os.path.join(OUT, 'doctor_search_variants_v10.csv')),
        'mapping': _load(os.path.join(OUT, 'doctor_search_old_new_mapping_v10.csv')),
        'aliases': _load(os.path.join(OUT, 'doctor_search_aliases_v10.csv')),
        'oos': _load(os.path.join(OUT, 'out_of_scope_register_v10.csv')),
        'review': _load(os.path.join(OUT, 'pharmacist_review_queue_v10.csv')),
        'audit': _load(os.path.join(OUT, 'promote_demote_audit.csv')),
        'residual': _load(os.path.join(OUT, 'residual_scan.csv')),
        'summary': _json(os.path.join(OUT, 'summary.json')),
        'v9_review': _load(os.path.join(V9, 'pharmacist_review_queue_v9.csv')),
        'v9_variants': _load(os.path.join(V9, 'doctor_search_variants_v9.csv')),
    }


class TestInvariants:
    def test_conservation_59368(self, v10):
        s = v10['summary']
        assert s['final']['total_ws'] == 59368
        assert s['final']['drug_search_ws'] + s['final']['oos_ws'] + s['final']['review_ws'] == 59368
        assert all(s['acceptance'].values())

    def test_xor_disjoint(self, v10):
        ds = {r['tamin_wsSrvCode'] for r in v10['variants']}
        oos = {r['tamin_wsSrvCode'] for r in v10['oos']}
        rev = {r['tamin_wsSrvCode'] for r in v10['review']}
        assert not (ds & oos)
        assert not (ds & rev)
        assert not (oos & rev)
        assert len(ds | oos | rev) == 59368

    def test_one_row_per_ws(self, v10):
        for rows, col in ((v10['variants'], 'tamin_wsSrvCode'),
                          (v10['mapping'], 'old_ws_code'),
                          (v10['audit'], 'tamin_wsSrvCode')):
            vals = [r[col] for r in rows]
            assert len(vals) == len(set(vals))

    def test_one_to_many_zero(self, v10):
        assert v10['summary']['acceptance']['one_to_many_zero'] is True
        rels = {r['relationship_type'] for r in v10['mapping']}
        assert rels <= {'one_to_one', 'many_to_one'}
        assert 'one_to_many' not in rels


class TestFrozenIdentity:
    def test_all_search_ids_are_frozen_ccv2(self, v10):
        for c in v10['concepts']:
            assert c['stable_clinical_concept_id'].startswith('CCV2_')
        for v in v10['variants']:
            assert v['stable_clinical_concept_id'].startswith('CCV2_')
        for m in v10['mapping']:
            assert m['new_concept_id'].startswith('CCV2_')

    def test_ids_exist_in_upstream_named_concepts(self, v10):
        frozen = {r['stable_clinical_concept_id'] for r in
                  _load(os.path.join(BASE, 'out_v5_phase5', 'clinical_concepts_named.csv'))}
        missing = [c['stable_clinical_concept_id'] for c in v10['concepts']
                   if c['stable_clinical_concept_id'] not in frozen]
        assert not missing, f'{len(missing)} search concept IDs not in frozen upstream'

    def test_mapping_ws_exist_in_frozen_mapping(self, v10):
        frozen = {r['tamin_wsSrvCode'] for r in
                  _load_sig(os.path.join(BASE, 'out_v5_phase4_release', 'mapping.csv'))}
        missing = [m['old_ws_code'] for m in v10['mapping'] if m['old_ws_code'] not in frozen]
        assert not missing, f'{len(missing)} search WS not in frozen mapping'


class TestResidualAndNaming:
    def test_residual_search_zero(self, v10):
        assert v10['residual'] == [], f"{len(v10['residual'])} residual hits in search"
        assert v10['summary']['acceptance']['residual_zero_after_cleanup'] is True

    def test_promotes_named_and_brand_free(self, v10):
        promoted = [a for a in v10['audit'] if a['action'] == 'promote_search']
        assert promoted, 'No promotes were produced'
        for a in promoted:
            assert a['new_display_name'].strip()
            assert not BRACKET_RE.search(a['new_display_name'])
            assert a['naming_quality'] in ('high', 'medium', 'low')

    def test_search_concepts_brand_free(self, v10):
        bad = [c['display_name'] for c in v10['concepts'] if BRACKET_RE.search(c['display_name'])]
        assert not bad

    def test_no_dual_use_promotes(self, v10):
        bad = [a for a in v10['audit']
               if a['action'] == 'promote_search' and a['dual_use_block'] == 'True']
        assert not bad, f'{len(bad)} dual-use rows promoted'

    def test_promoted_names_structured_or_strength(self, v10):
        promoted = [a for a in v10['audit'] if a['action'] == 'promote_search']
        bad = [a['new_display_name'] for a in promoted
               if a['display_name_source'] != 'structured_from_slots'
               and not STRENGTH_RE.search(a['new_display_name'])]
        assert not bad, f'{len(bad)} promoted labels missing strength: {bad[:3]}'

    def test_no_clear_cosmetics_in_search(self, v10):
        bad = [c['display_name'] for c in v10['concepts'] if CLEAR_COSMETIC_RE.search(c['display_name'])]
        assert not bad, f'{len(bad)} cosmetic labels in search: {bad[:3]}'


class TestPolicyExamples:
    def test_l_carnitine_sport_like_not_in_search(self, v10):
        hits = []
        for r in v10['variants']:
            name = (r.get('original_product_name', '') + ' ' + r.get('display_name', ''))
            if CARNITINE_RE.search(name) and SPORT_BRAND_RE.search(name):
                hits.append(name)
        assert not hits, f'{len(hits)} sport/amino-like carnitine rows in search: {hits[:3]}'

    def test_known_drugs_still_in_search(self, v10):
        names = [c['display_name'].upper() for c in v10['concepts']]
        assert any('ABIRATERONE' in n for n in names)
        assert any('ACETAMINOPHEN' in n for n in names)

    def test_paracetamol_alias_policy(self, v10):
        assert all('PARACETAMOL' not in c['display_name'].upper() for c in v10['concepts'])
        assert any(a['alias_text'] == 'PARACETAMOL' and a['alias_type'] == 'synonym'
                   for a in v10['aliases'])

    def test_every_v9_review_row_audited(self, v10):
        v9_ws = {r['tamin_wsSrvCode'] for r in v10['v9_review']}
        audited = {r['tamin_wsSrvCode'] for r in v10['audit']}
        assert v9_ws == audited


class TestOptionalScores:
    def test_default_no_scores(self, v10):
        s = v10['summary']
        assert s['model_id'] == 'hybrid_promote_v10_rules_nlp'
        assert s['thresholds']['embed_scores_provided'] is False
        assert s['thresholds']['calibrated_scores_provided'] is False

    def test_none_scores_loader_ok(self):
        sys.path.insert(0, os.path.join(BASE, 'scripts'))
        import export_publish_v10 as v10mod
        assert v10mod.load_optional_scores(None) == {}
