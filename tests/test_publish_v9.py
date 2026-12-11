"""Acceptance tests for the v9 publish/naming pass.

Focus: brand-free concept labels, frozen identity, mapping/variant consistency,
sport/cosmetic gating, and demo handoff artifacts.
"""

import csv
import json
import os
import re
import sqlite3

import pytest

BASE = '/home/mobius/drug_dupp_03/out_v9_publish_naming'
BRACKET_RE = re.compile(r'\[[A-Z0-9][^\]]*\]')


def _load_csv(name):
    with open(os.path.join(BASE, name), newline='', encoding='utf-8') as f:
        return list(csv.DictReader(f))


def _load_json(name):
    with open(os.path.join(BASE, name), encoding='utf-8') as f:
        return json.load(f)


@pytest.fixture(scope='session')
def v9():
    return {
        'concepts': _load_csv('doctor_search_concepts_v9.csv'),
        'variants': _load_csv('doctor_search_variants_v9.csv'),
        'mapping': _load_csv('doctor_search_old_new_mapping_v9.csv'),
        'aliases': _load_csv('doctor_search_aliases_v9.csv'),
        'oos': _load_csv('out_of_scope_register_v9.csv'),
        'review': _load_csv('pharmacist_review_queue_v9.csv'),
        'summary': _load_json('summary.json'),
        'examples': _load_csv(os.path.join('demo', 'meeting_examples.csv')),
    }


@pytest.fixture(scope='session')
def concept_by_id(v9):
    return {c['stable_clinical_concept_id']: c for c in v9['concepts']}


class TestConservationAndIdentity:
    def test_conservation(self, v9):
        s = v9['summary']
        assert s['drug_search_ws'] + s['oos_ws'] + s['pharmacist_review_ws'] == s['total_ws']
        assert s['total_ws'] == 59368

    def test_disjoint_buckets(self, v9):
        ds = {r['tamin_wsSrvCode'] for r in v9['variants']}
        oos = {r['tamin_wsSrvCode'] for r in v9['oos']}
        rev = {r['tamin_wsSrvCode'] for r in v9['review']}
        assert len(ds) == v9['summary']['drug_search_ws']
        assert len(oos) == v9['summary']['oos_ws']
        assert len(rev) == v9['summary']['pharmacist_review_ws']
        assert not (ds & oos) and not (ds & rev) and not (oos & rev)
        assert len(ds | oos | rev) == 59368

    def test_ccv2_and_one_to_many(self, v9):
        assert v9['summary']['one_to_many_count'] == 0
        assert all(c['stable_clinical_concept_id'].startswith('CCV2_') for c in v9['concepts'])


class TestBrandFreeConceptLabels:
    def test_no_bracket_brands_in_concepts(self, v9):
        bad = [c['display_name'] for c in v9['concepts'] if BRACKET_RE.search(c['display_name'])]
        assert not bad, f'{len(bad)} bracket brand labels: {bad[:5]}'
        assert v9['summary']['brand_bracket_concepts'] == 0

    def test_no_bracket_brands_in_mapping_labels(self, v9):
        bad = [r['new_display_name'] for r in v9['mapping'] if BRACKET_RE.search(r['new_display_name'])]
        assert not bad, f'{len(bad)} bracket brands in mapping: {bad[:5]}'

    def test_abiraterone_zolpidem_abemaciclib_labels(self, v9, concept_by_id):
        names = [c['display_name'] for c in v9['concepts']]
        assert any(n.startswith('ABIRATERONE ACETATE 250mg') for n in names)
        assert any(n.startswith('ABEMACICLIB 150mg') for n in names)
        zol5 = [n for n in names if 'ZOLPIDEM TARTRATE 5mg' in n]
        assert any('ODT' in z for z in zol5)
        assert any('ODT' not in z for z in zol5)
        assert any('ZOLPIDEM' in n and 'ER' in n for n in names)
        assert len(zol5) >= 2

    def test_paracetamol_display_policy(self, v9):
        assert all('PARACETAMOL' not in c['display_name'].upper() for c in v9['concepts'])
        assert any(a['alias_text'] == 'PARACETAMOL' and a['alias_type'] == 'synonym'
                   for a in v9['aliases'])
        assert sum(1 for c in v9['concepts'] if 'ACETAMINOPHEN' in c['display_name'].upper()) > 0


class TestMappingAndVariants:
    def test_mapping_label_matches_concept(self, v9, concept_by_id):
        for r in v9['mapping']:
            c = concept_by_id[r['new_concept_id']]
            assert r['new_display_name'] == c['display_name']
            assert r['relationship_type'] in ('one_to_one', 'many_to_one')
            assert int(r['concept_ws_count']) > 0

    def test_relationship_counts(self, v9):
        assert v9['summary']['one_to_many_count'] == 0
        rels = {r['relationship_type'] for r in v9['mapping']}
        assert rels <= {'one_to_one', 'many_to_one'}

    def test_one_variant_per_ws_and_fields(self, v9, concept_by_id):
        ws = [r['tamin_wsSrvCode'] for r in v9['variants']]
        assert len(ws) == len(set(ws))
        for r in v9['variants']:
            assert r['display_name'] == concept_by_id[r['stable_clinical_concept_id']]['display_name']
            for field in ('original_product_name', 'coverage_status', 'srvBimSw'):
                assert field in r
            assert 'brand' in r and 'pack_size' in r


class TestGateAndNamingQuality:
    def test_no_sport_or_cosmetic_residual(self, v9):
        sports = re.compile(r'\b(WHEY|CREATINE|CASEIN|BCAA|EAA|SPORTS?|BETA[\s-]*ALANINE|'
                            r'PRE[\s-]*WORKOUT|MASS\s*(GAINER|BUILDER|GAIN))\b', re.I)
        for c in v9['concepts']:
            assert not sports.search(c['display_name']), c['display_name']
        assert v9['summary']['sport_residual_concepts'] == 0
        assert v9['summary']['blocklist_residual'] == 0

    def test_raw_fallback_reported_and_bounded(self, v9):
        s = v9['summary']
        assert 'raw_fallback_percent' in s
        assert s['raw_fallback_percent'] <= 25.0
        assert s['structured_naming_percent'] > 0
        report = open(os.path.join(BASE, 'report.md'), encoding='utf-8').read()
        assert 'Raw fallback share' in report

    def test_oos_and_review_examples_exist(self, v9):
        oos_names = [r['original_product_name'].upper() for r in v9['oos']]
        assert any('DISHWASH' in n for n in oos_names)
        assert any('WHEY' in n for n in oos_names)
        reasons = {r['reason_code'] for r in v9['review']}
        assert 'insulin_pen_device' in reasons
        assert 'supplement_dual_use' in reasons

    def test_ready_decision(self, v9):
        s = v9['summary']
        assert s['final_decision'] == 'READY_FOR_APP_HANDOFF'
        assert s['naming_gate_pass'] is True
        assert all(s['acceptance_criteria'].values())


class TestDemoHandoff:
    def test_sqlite_schema_and_rows(self, v9):
        db = os.path.join(BASE, 'demo', 'glinch_demo.sqlite')
        assert os.path.exists(db)
        conn = sqlite3.connect(db)
        cur = conn.cursor()
        tables = {r[0] for r in cur.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        assert {'concepts', 'variants', 'mapping', 'aliases'} <= tables
        indexes = {r[0] for r in cur.execute(
            "SELECT name FROM sqlite_master WHERE type='index'")}
        assert any('display_name' in i for i in indexes)
        assert any('old_ws' in i for i in indexes)
        assert any('alias' in i for i in indexes)
        for table, expected in (('concepts', len(v9['concepts'])),
                                ('variants', len(v9['variants'])),
                                ('mapping', len(v9['mapping']))):
            n = cur.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0]
            assert n == expected
        conn.close()

    def test_meeting_examples_cover_required_cases(self, v9):
        kinds = {e['example_type'] for e in v9['examples']}
        assert 'many_to_one_abiraterone_250' in kinds
        assert 'zolpidem_plain_5' in kinds
        assert 'zolpidem_odt' in kinds
        assert 'zolpidem_er' in kinds
        assert 'one_to_one_singleton' in kinds
        assert 'paracetamol_alias' in kinds
        assert 'oos_dishwasher' in kinds
        assert 'oos_whey' in kinds
        assert 'review_insulin_pen' in kinds
        assert 'review_dual_use_supplement' in kinds
        assert os.path.exists(os.path.join(BASE, 'demo', 'MEETING_EXAMPLES.md'))
