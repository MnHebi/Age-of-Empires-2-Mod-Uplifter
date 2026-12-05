"""The tolerant reader accepts what the game accepts, and counts it."""

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

import aoe2_uplift  # noqa: E402,F401
from aoe2_uplift import tolerant_json  # noqa: E402


class TolerantJsonTest(unittest.TestCase):
    def test_well_formed_json_reports_no_repairs(self):
        value, repairs = tolerant_json.loads('{"a": [1, 2], "b": {"c": true}}')
        self.assertEqual(value, {'a': [1, 2], 'b': {'c': True}})
        self.assertEqual(repairs, {})

    def test_trailing_comma_in_array(self):
        value, repairs = tolerant_json.loads('[1, 2, 3,]')
        self.assertEqual(value, [1, 2, 3])
        self.assertTrue(repairs)

    def test_trailing_comma_in_object(self):
        value, repairs = tolerant_json.loads('{"a": 1, "b": 2,}')
        self.assertEqual(value, {'a': 1, 'b': 2})
        self.assertTrue(repairs)

    def test_members_with_no_separator(self):
        value, _ = tolerant_json.loads('{"a": [1] "b": [2] "c": [3]}')
        self.assertEqual(sorted(value), ['a', 'b', 'c'])
        self.assertEqual(value['c'], [3])

    def test_object_closed_early_then_continued(self):
        text = '{"Cavalry": [1]}\n\n  "Monks": [2]\n}'
        value, repairs = tolerant_json.loads(text)
        self.assertEqual(sorted(value), ['Cavalry', 'Monks'])
        self.assertIn('premature closing brace', repairs)

    def test_scalars_and_escapes(self):
        value, _ = tolerant_json.loads(
            '{"n": -12.5e3, "s": "a\\"b\\nc", "t": true, "z": null}')
        self.assertEqual(value['n'], -12500.0)
        self.assertEqual(value['s'], 'a"b\nc')
        self.assertIs(value['t'], True)
        self.assertIsNone(value['z'])

    def test_nested_arrays_of_objects(self):
        text = '{"rows": [{"id": 1}, {"id": 2},]}'
        value, _ = tolerant_json.loads(text)
        self.assertEqual([row['id'] for row in value['rows']], [1, 2])

    def test_unreadable_input_still_fails(self):
        with self.assertRaises(Exception):
            tolerant_json.loads('{"a": ')

    def test_repair_summary_is_readable(self):
        _, repairs = tolerant_json.loads('[1,]')
        summary = tolerant_json.describe_repairs(repairs)
        self.assertIn('tolerated non-standard JSON', summary)
        self.assertEqual(tolerant_json.describe_repairs({}), '')


class StructuralRepairTest(unittest.TestCase):
    """The two shipped files that are short a closing bracket, as they are."""

    def test_a_list_left_open_before_the_next_object(self):
        # futuravailableunits.json: "Units": [ {...} then the building closes.
        text = ('{"Greeks": {"Buildings": [{"ID": 11, "Units": [{"ID": 1}, '
                '{"ID": 2}\n}, {"ID": 12, "Units": []}]}}')
        repaired, notes = tolerant_json.repair(text)
        self.assertEqual(len(notes), 1)
        self.assertIn('missing closer of a list', notes[0])
        document, _ = tolerant_json.loads(repaired)
        buildings = document['Greeks']['Buildings']
        self.assertEqual([u['ID'] for u in buildings[0]['Units']], [1, 2])
        self.assertEqual(buildings[1]['ID'], 12)

    def test_an_object_left_open_before_the_next_closer(self):
        # hotkeys.json: an entry object is never closed, and the comma that
        # follows separates the entries of the enclosing list.
        text = '{"hotkey_list": [{"data_name": "RAW_PACK"}\n, {"d": 2}]}'
        repaired, notes = tolerant_json.repair(text)
        self.assertEqual(notes, [])
        document, _ = tolerant_json.loads(repaired)
        self.assertEqual(document['hotkey_list'], [{'data_name': 'RAW_PACK'}, {'d': 2}])

    def test_the_entry_object_that_never_closed(self):
        text = ('{"hotkey_list": [{"data_name": "RAW_UNLOAD_RAM", '
                '"unit_list": [172]\n, {"data_name": "RAW_PACK"}]}')
        repaired, notes = tolerant_json.repair(text)
        self.assertEqual(len(notes), 1)
        self.assertIn('missing brace of the previous object', notes[0])
        document = json.loads(repaired)
        self.assertEqual([entry['data_name'] for entry in document['hotkey_list']],
                         ['RAW_UNLOAD_RAM', 'RAW_PACK'])
        self.assertEqual(document['hotkey_list'][0]['unit_list'], [172])

    def test_a_trailing_comma_before_a_closer_is_removed(self):
        text = '{"Techs": [{"ID": 15, "RequiredAge": 4,}]}'
        repaired, notes = tolerant_json.repair(text)
        self.assertEqual(len(notes), 1)
        self.assertIn('trailing comma', notes[0])
        self.assertEqual(json.loads(repaired)['Techs'][0]['RequiredAge'], 4)

    def test_two_values_with_no_comma_between_them(self):
        text = '{"Units": [{"ID": 1}\n{"ID": 2}]}'
        repaired, notes = tolerant_json.repair(text)
        self.assertEqual(len(notes), 1)
        self.assertIn('missing comma', notes[0])
        self.assertEqual([unit['ID'] for unit in json.loads(repaired)['Units']], [1, 2])

    def test_a_file_that_cannot_be_repaired_is_left_alone(self):
        text = '{"a": [1, 2} nonsense'
        repaired, notes = tolerant_json.repair(text)
        self.assertEqual(repaired, text)
        self.assertEqual(notes, [])

    def test_a_closed_file_is_returned_unchanged(self):
        text = '{"a": [1, 2], "b": {"c": 3}}'
        repaired, notes = tolerant_json.repair(text)
        self.assertEqual(repaired, text)
        self.assertEqual(notes, [])

    def test_unclosed_containers_are_closed_at_the_end(self):
        repaired, notes = tolerant_json.repair('{"a": [1, 2')
        self.assertEqual(notes, ["appended ']' at the end of the file",
                                 "appended '}' at the end of the file"])
        document, _ = tolerant_json.loads(repaired)
        self.assertEqual(document, {'a': [1, 2]})


if __name__ == '__main__':
    unittest.main(verbosity=2)
