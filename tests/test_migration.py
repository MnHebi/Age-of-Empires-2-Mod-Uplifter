"""Classification of held and dropped records."""

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

import aoe2_uplift  # noqa: E402,F401
from aoe2_uplift.migration import _classify  # noqa: E402
from aoe2_uplift.reach import InboundIndex, _UNKNOWN_SPACE  # noqa: E402


def unit(name: str, identifier: int, type_: int = 70) -> SimpleNamespace:
    return SimpleNamespace(name=name, id=identifier, type=type_)


def indexes(*, raw_dat=(), raw_sidecar=(), base_dat=(), untyped=()) -> dict:
    result = {
        'raw_mod_dat': InboundIndex('raw_mod_dat'),
        'raw_mod_sidecar': InboundIndex('raw_mod_sidecar'),
        'current_base_dat': InboundIndex('current_base_dat'),
    }
    for identifier in raw_dat:
        result['raw_mod_dat'].add('unit', identifier, f'units[{identifier}].x')
    for identifier in raw_sidecar:
        result['raw_mod_sidecar'].add('unit', identifier, 'sharedbuildings:Unit')
    for identifier in base_dat:
        result['current_base_dat'].add('unit', identifier, 'units[0].y')
    for identifier in untyped:
        result['raw_mod_sidecar'].add(_UNKNOWN_SPACE, identifier,
                                      'futuravailableunits:ID')
    return result


class ClassifyTest(unittest.TestCase):
    def test_kept_over_a_base_record_is_a_shadow(self):
        record = _classify('unit', 5, 'kept_at_raw_id',
                           [None] * 6, [None] * 5 + [unit('BASE', 5)],
                           indexes())
        self.assertEqual(record['target_record_kind'], 'different')
        self.assertEqual(record['classification'], 'shadows_base_content')

    def test_kept_where_the_base_has_nothing_is_collision_free(self):
        record = _classify('unit', 5, 'kept_at_raw_id',
                           [None] * 6, [None] * 6, indexes())
        self.assertEqual(record['classification'], 'collision_free')

    def test_kept_past_the_end_of_the_base_array(self):
        record = _classify('unit', 9, 'kept_at_raw_id',
                           [None] * 10, [None] * 6, indexes())
        self.assertEqual(record['target_record_kind'], 'beyond_range')
        self.assertEqual(record['classification'], 'collision_free')

    def test_same_record_as_base_is_not_a_collision(self):
        entry = unit('ARCHR', 5)
        record = _classify('unit', 5, 'kept_at_raw_id',
                           [None] * 5 + [entry], [None] * 5 + [unit('ARCHR', 5)],
                           indexes())
        self.assertEqual(record['classification'], 'same_record_as_base')

    def test_dropped_record_the_mod_references_needs_a_decision(self):
        record = _classify('unit', 7, 'dropped', [None] * 8, [None] * 8,
                           indexes(raw_dat=[7]))
        self.assertEqual(record['classification'], 'dropped_but_referenced_by_mod')
        self.assertTrue(record['needs_decision'])
        self.assertEqual(record['raw_mod_dat_refs'], 1)

    def test_untyped_sidecar_evidence_also_forces_a_decision(self):
        record = _classify('unit', 7, 'dropped', [None] * 8, [None] * 8,
                           indexes(untyped=[7]))
        self.assertTrue(record['needs_decision'])
        self.assertEqual(record['raw_mod_sidecar_untyped_refs'], 1)

    def test_orphan_that_the_base_uses_is_distinguished(self):
        orphan = _classify('unit', 7, 'dropped', [None] * 8, [None] * 8,
                           indexes())
        self.assertEqual(orphan['classification'], 'orphan_unused')
        self.assertFalse(orphan['needs_decision'])
        used = _classify('unit', 7, 'dropped', [None] * 8, [None] * 8,
                         indexes(base_dat=[7]))
        self.assertEqual(used['classification'], 'orphan_base_uses_that_id')

    def test_all_five_evidence_dimensions_are_reported(self):
        record = _classify('unit', 3, 'kept_at_raw_id', [None] * 4,
                           [None] * 4,
                           indexes(raw_dat=[3], raw_sidecar=[3], base_dat=[3]))
        for field in ('raw_mod_dat_refs', 'raw_mod_sidecar_refs',
                      'generated_sidecar_refs', 'current_base_dat_refs',
                      'current_base_sidecar_refs'):
            self.assertIn(field, record)
        self.assertTrue(record['current_base_slot_used'])


class PathQualifiedReachTest(unittest.TestCase):
    """Sidecar reachability must honour path-qualified and polymorphic schemas."""

    def test_json_inbound_matches_path_qualified_and_polymorphic_keys(self):
        import itertools
        import json
        import os
        import shutil
        from aoe2_uplift import reach

        scratch = ROOT / 'data' / 'scratch' / f'reach-{os.getpid()}'
        scratch.mkdir(parents=True, exist_ok=True)
        self.addCleanup(shutil.rmtree, scratch, ignore_errors=True)

        (scratch / 'futuravailableunits.json').write_text(json.dumps({
            'Buildings': [{'ID': 701}],
            'Units': [{'ID': 702, 'PrereqTech': 801}],
            'Techs': [{'ID': 802, 'RequiredTechID': 801}],
        }), encoding='utf-8')
        (scratch / 'eras.json').write_text(json.dumps([{
            'Name': 'base',
            'TechDisplayOverrides': [{'TechId': 803}],
        }]), encoding='utf-8')
        (scratch / 'CivTechTrees').mkdir()
        (scratch / 'CivTechTrees' / 'BRITONS.json').write_text(json.dumps({
            'civ_techs_units': [
                {'Node Type': 'Research', 'Node ID': 804,
                 'Link Node Type': 'Research', 'Link ID': 805,
                 'Prerequisite IDs': [703, 806, 0],
                 'Prerequisite Types': ['Unit', 'Tech', 'None']},
            ],
        }), encoding='utf-8')

        interesting = {
            'unit': {701, 702, 703},
            'tech': {801, 802, 803, 804, 805, 806},
        }
        index, problems = reach.json_inbound(scratch, interesting, 'test')
        self.assertEqual(problems, [])
        self.assertEqual(index.count('unit', 701), 1)
        self.assertEqual(index.count('unit', 702), 1)
        self.assertEqual(index.count('unit', 703), 1)
        self.assertEqual(index.count('tech', 801), 2)
        self.assertEqual(index.count('tech', 802), 1)
        self.assertEqual(index.count('tech', 803), 1)
        self.assertEqual(index.count('tech', 804), 1)
        self.assertEqual(index.count('tech', 805), 1)
        self.assertEqual(index.count('tech', 806), 1)


if __name__ == '__main__':
    unittest.main(verbosity=2)
