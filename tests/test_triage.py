"""Triaging candidates: what is measured, what is cached, what is written."""

import itertools
import json
import os
import shutil
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

import aoe2_uplift  # noqa: E402,F401
from aoe2_uplift import triage  # noqa: E402

#: The system temp directory is outside the workspace sandbox here, so scratch
#: directories are created inside the repository and cleaned up best-effort.
SCRATCH = ROOT / 'data' / 'scratch'
_COUNTER = itertools.count()


class FixtureCase(unittest.TestCase):
    """A candidate mod folder built from scratch, plus a cache beside it."""

    def setUp(self) -> None:
        SCRATCH.mkdir(parents=True, exist_ok=True)
        self.folder = SCRATCH / f'triage-case-{os.getpid()}-{next(_COUNTER)}'
        self.folder.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, self.folder, ignore_errors=True)
        self.candidate = self.folder / 'Candidate One'
        self.cache_dir = self.folder / 'cache'

    def write(self, relative: str, text: str) -> Path:
        path = self.candidate / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')
        return path

    def make_mod(self) -> Path:
        """A candidate with a UI layer, side data and a random map script."""
        self.write('info.json', json.dumps({
            'Title': 'Candidate One 1.2',
            'Description': 'a data mod written for patch 7.7',
            'Author': 'nobody'}))
        self.write('resources/_common/dat/civilizations.json',
                   json.dumps({'civilization_list': [{'data_name': 'A-CIV'}]}))
        self.write('resources/_common/dat/civTechTrees.json',
                   json.dumps({'civs': [{'civ_id': 0}]}))
        # A defect the tolerant reader reports rather than refusing to read.
        self.write('resources/_common/dat/futuravailableunits.json',
                   '{"units": [\n    { "id": 1 },\n  ]\n}\n')
        self.write('widgetui/icons.json', json.dumps({'Units': {'1': 'A'}}))
        (self.candidate / 'widgetui/textures/menu/civs').mkdir(parents=True)
        (self.candidate / 'widgetui/textures/menu/civs/a.png').write_bytes(b'x')
        self.write('resources/_common/random-map-scripts/a.rms', '<RANDOM_MAP>\n')
        self.write('resources/en/strings/key-value/strings-utf8.txt', '1 "a"\n')
        return self.candidate

    def cache(self, **kwargs) -> triage.Cache:
        return triage.Cache(self.cache_dir, protected=(self.candidate,),
                            **kwargs)


class CacheTest(FixtureCase):
    def test_round_trip_and_the_facts_version(self):
        cache = self.cache()
        cache.put('dat', 'abc', {'path': 'x'}, {'version': 'VER 7.7'})
        again = self.cache()
        self.assertEqual(again.get('dat', 'abc')['facts'],
                         {'version': 'VER 7.7'})
        self.assertEqual((again.hits, again.misses), (1, 0))

        path = self.cache_dir / 'dat' / 'abc.json'
        document = json.loads(path.read_text(encoding='utf-8'))
        document['facts_version'] = triage.FACTS_VERSION - 1
        path.write_text(json.dumps(document), encoding='utf-8')
        self.assertIsNone(self.cache().get('dat', 'abc'))

    def test_refresh_ignores_what_is_cached(self):
        self.cache().put('dat', 'abc', {'path': 'x'}, {'version': 'VER 7.7'})
        self.assertIsNone(self.cache(refresh=True).get('dat', 'abc'))

    def test_a_cache_inside_a_candidate_is_refused(self):
        with self.assertRaises(ValueError) as caught:
            triage.Cache(self.candidate / 'data' / 'cache',
                         protected=(self.candidate,))
        self.assertIn('never writes into a candidate', str(caught.exception))

    def test_a_report_inside_a_candidate_is_refused(self):
        cache = self.cache()
        with self.assertRaises(ValueError):
            cache.guard(self.candidate / 'triage-report.json')


class ModFactsTest(FixtureCase):
    def test_what_a_candidate_ships_is_inventoried(self):
        candidate = self.make_mod()
        facts = triage.measure_mod(candidate, self.cache(), with_scenarios=False)
        self.assertFalse(facts['has_dat'])          # no DAT in the fixture
        self.assertEqual(facts['tech_tree']['kind'], 'monolithic')
        self.assertIn('civilizations.json', facts['tech_tree']['present'])
        self.assertTrue(facts['side_data']['civTechTrees.json']['present'])
        self.assertIn('hotkeys.json', facts['tech_tree']['missing'])
        self.assertEqual(facts['widgetui']['files'], 2)
        self.assertEqual(facts['widgetui']['textures']['files'], 1)
        self.assertEqual(facts['widgetui']['json'], ['icons.json'])
        self.assertEqual(facts['maps']['random_map_scripts'],
                         ['resources/_common/random-map-scripts/a.rms'])
        self.assertEqual(facts['payload']['text_files'],
                         ['resources/en/strings/key-value/strings-utf8.txt'])

        files = {Path(item['file']).name for item in facts['json_health']}
        self.assertIn('futuravailableunits.json', files)
        issue = next(item for item in facts['json_health']
                     if Path(item['file']).name == 'futuravailableunits.json')
        self.assertIsNone(issue['error'])
        self.assertTrue(issue['issues'])

    def test_the_second_measurement_of_a_candidate_comes_from_the_cache(self):
        candidate = self.make_mod()
        triage.measure_mod(candidate, self.cache(), with_scenarios=False)
        cache = self.cache()
        triage.measure_mod(candidate, cache, with_scenarios=False)
        self.assertEqual((cache.hits, cache.misses), (1, 0))


class AgreementTest(unittest.TestCase):
    def test_a_shared_entry_counts_and_a_missing_one_does_not(self):
        base = [['A'], ['B'], ['C'], ['D']]
        self.assertEqual(triage.agreement(base, base)['agreement'], 1.0)
        self.assertEqual(triage.agreement([['A']], base)['agreement'], 0.25)
        self.assertEqual(triage.agreement([], base)['agreement'], 0.0)


class LineageCountsTest(unittest.TestCase):
    def test_an_insertion_shifts_what_follows_it(self):
        counts = triage.lineage_counts([['A'], ['B'], ['C']],
                                      [['A'], ['X'], ['B'], ['C']], 'tech')
        self.assertEqual((counts['exact'], counts['inferred']), (3, 0))
        self.assertEqual(counts['new_only'], 1)
        self.assertEqual(counts['shifts'], {'1': 2, '0': 1})

    def test_an_entry_with_nowhere_to_go_is_left_to_the_author(self):
        counts = triage.lineage_counts([['A'], ['X'], ['B']],
                                      [['A'], ['B']], 'tech')
        self.assertEqual(counts['exact'], 2)
        self.assertEqual(counts['inferred'], 0)
        self.assertEqual(counts['unmapped'], 1)


class ReportTest(FixtureCase):
    def test_the_report_and_both_tables_render_without_a_dat(self):
        candidate = self.make_mod()
        second = self.folder / 'Candidate Two'
        (second / 'widgetui').mkdir(parents=True)
        (second / 'widgetui/icons.json').write_text('{}', encoding='utf-8')

        report = triage.triage([candidate, second], cache=self.cache(),
                               with_scenarios=False)
        self.assertEqual(len(report['candidates']), 2)
        self.assertEqual(report['cache']['misses'], 2)   # one per candidate
        self.assertIn('no empires2_x2_p1.dat',
                      report['candidates'][0]['error'])
        json.dumps(report)                               # must be serializable

        first = report['candidates'][0]
        paths = {item['path'] for item in first['exercises']}
        self.assertIn('gui/merge', paths)
        self.assertIn('side-data/monolithic-tree', paths)
        self.assertIn('json/tolerant-repair', paths)
        self.assertIn('resources/carry', paths)
        self.assertIn('maps/random-map-scripts', paths)
        self.assertIn('scenario/terrain-decode', report['untested_paths'])

        text = triage.table(report)
        self.assertIn('Candidate One', text)
        self.assertIn('no DAT', text)
        values = triage.value_table(report)
        self.assertIn('Candidate One', values)
        self.assertIn('paths no candidate in this run exercises', values)

    def test_main_writes_the_report_outside_every_candidate(self):
        candidate = self.make_mod()
        report_path = self.folder / 'out' / 'triage.json'
        code = triage.main([str(candidate), '--cache', str(self.cache_dir),
                            '--json', str(report_path), '--quiet',
                            '--no-scenarios', '--no-table'])
        self.assertEqual(code, 0)
        document = json.loads(report_path.read_text(encoding='utf-8'))
        self.assertEqual(document['candidates'][0]['name'], 'Candidate One')

    def test_main_refuses_to_write_into_a_candidate(self):
        candidate = self.make_mod()
        with self.assertRaises(ValueError):
            triage.main([str(candidate), '--cache', str(self.cache_dir),
                         '--json', str(candidate / 'triage.json'),
                         '--quiet', '--no-scenarios', '--no-table'])
