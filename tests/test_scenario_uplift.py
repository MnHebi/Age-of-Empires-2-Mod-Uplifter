"""Tests for `.aoe2campaign` container round-trip and `.aoe2scenario` uplifting."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

import aoe2_uplift  # noqa: E402,F401
from aoe2_uplift import campaign, cli, scenario_uplift  # noqa: E402

try:
    from AoE2ScenarioParser import settings as _asp_settings
    from AoE2ScenarioParser.datasets.conditions import ConditionId
    from AoE2ScenarioParser.datasets.effects import EffectId
    from AoE2ScenarioParser.datasets.trigger_lists import ObjectAttribute, Operation
    from AoE2ScenarioParser.scenarios.aoe2_de_scenario import AoE2DEScenario
    from AoE2ScenarioParser.scenarios.scenario_store import store as _asp_store
    _asp_settings.PRINT_STATUS_UPDATES = False
    _asp_settings.SHOW_SCENARIO_VERSION_WARNINGS = False
    HAS_ASP = True
except ImportError:
    HAS_ASP = False


class CampaignContainerTest(unittest.TestCase):
    def test_v200_round_trip_and_offset_recalculation(self):
        orig = campaign.CampaignFile(
            version='2.00',
            name='Rome at War Test',
            dependencies=[2, 3, 4, 7],
            scenarios=[
                campaign.CampaignScenario(
                    name='Mission 1.aoe2scenario',
                    filename='Mission 1.aoe2scenario',
                    data=b'1.53' + b'A' * 100,
                ),
                campaign.CampaignScenario(
                    name='Mission 2.aoe2scenario',
                    filename='Mission 2.aoe2scenario',
                    data=b'1.51' + b'B' * 250,
                ),
            ],
        )
        raw = orig.to_bytes()
        parsed = campaign.CampaignFile.from_bytes(raw)
        self.assertEqual(parsed.version, '2.00')
        self.assertEqual(parsed.name, 'Rome at War Test')
        self.assertEqual(parsed.dependencies, [2, 3, 4, 7])
        self.assertEqual(len(parsed.scenarios), 2)
        self.assertEqual(parsed.scenarios[0].data, orig.scenarios[0].data)
        self.assertEqual(parsed.scenarios[1].data, orig.scenarios[1].data)
        self.assertEqual(parsed.to_bytes(), raw)

        # Resize first scenario and verify second scenario offset recalculates cleanly.
        parsed.scenarios[0].data = b'1.53' + b'X' * 500
        repacked = campaign.CampaignFile.from_bytes(parsed.to_bytes())
        self.assertEqual(repacked.scenarios[0].data, b'1.53' + b'X' * 500)
        self.assertEqual(repacked.scenarios[1].data, orig.scenarios[1].data)

    def test_v100_round_trip(self):
        orig = campaign.CampaignFile(
            version='1.00',
            name='Legacy Campaign',
            scenarios=[
                campaign.CampaignScenario(
                    name='Map 1',
                    filename='map1.scx',
                    data=b'1.21payload',
                ),
            ],
        )
        raw = orig.to_bytes()
        parsed = campaign.CampaignFile.from_bytes(raw)
        self.assertEqual(parsed.version, '1.00')
        self.assertEqual(parsed.name, 'Legacy Campaign')
        self.assertEqual(parsed.scenarios[0].filename, 'map1.scx')
        self.assertEqual(parsed.scenarios[0].data, b'1.21payload')
        self.assertEqual(parsed.to_bytes(), raw)

    def test_unsupported_version_raises(self):
        with self.assertRaises(ValueError):
            campaign.CampaignFile.from_bytes(b'9.99' + b'\x00' * 300)


class ScenarioMapsTest(unittest.TestCase):
    def test_from_report_dict_merges_provenance_and_carried_terrains(self):
        doc = {
            'provenance': {
                'unit': {'source_to_destination': {'1881': 2671, '4': 4}, 'dropped': [999]},
                'tech': {'source_to_destination': {'600': 1400}, 'dropped': []},
                'graphic': {'source_to_destination': {'5442': 19000}, 'dropped': []},
                'terrain': {'source_to_destination': {}, 'dropped': []},
            },
            'raw_owned_terrains_carried': [
                {'source_terrain': 26, 'destination_terrain': 134},
                {'source_terrain': 117, 'destination_terrain': 136},
            ],
        }
        maps = scenario_uplift.ScenarioMaps.from_report_dict(doc)
        self.assertEqual(maps.map_for('unit')[1881], 2671)
        self.assertEqual(maps.dropped_for('unit'), frozenset({999}))
        self.assertEqual(maps.map_for('tech')[600], 1400)
        self.assertEqual(maps.map_for('graphic')[5442], 19000)
        self.assertEqual(maps.map_for('terrain'), {26: 134, 117: 136})
        self.assertEqual(maps.moved_ids('unit'), {1881: 2671})


@unittest.skipUnless(HAS_ASP, 'AoE2ScenarioParser not installed')
class ScenarioUpliftEndToEndTest(unittest.TestCase):
    def _build_synthetic_scenario(self, path: Path) -> None:
        scen = AoE2DEScenario.from_default()
        try:
            # Placed units: one moved (1881 -> 2671), one unchanged (4), one dropped (999)
            u1 = scen.unit_manager.add_unit(player=1, unit_const=1881, x=5, y=5)
            scen.unit_manager.add_unit(player=1, unit_const=4, x=6, y=6)
            scen.unit_manager.add_unit(player=1, unit_const=999, x=7, y=7)

            # Map terrain: tile 0 uses carried terrain 117, tile 1 uses layer 26
            scen.map_manager.terrain[0].terrain_id = 117
            scen.map_manager.terrain[1].layer = 26

            # Options disabled lists
            opt = scen.sections['Options']
            opt.disabled_tech_ids_player_1 = [600, 10]
            opt.disabled_unit_ids_player_1 = [1881]
            opt.disabled_building_ids_player_2 = [2040]

            # Trigger covering conditions + effects + Modify Attribute + resource safety
            trig = scen.trigger_manager.add_trigger('Test Trigger')
            # Condition: OWN_OBJECTS (unit 1881)
            c1 = trig.new_condition.own_objects(object_list=1881, source_player=1, quantity=1)
            self.assertEqual(c1.condition_type, ConditionId.OWN_OBJECTS)
            # Condition: RESEARCH_TECHNOLOGY (tech 600)
            trig.new_condition.research_technology(technology=600, source_player=1)
            # Condition: DESTROY_OBJECT uses map unit reference_id, NOT unit_const!
            # Give it reference_id == u1.reference_id; even if reference_id were in
            # the unit map, unit_object must NEVER be rewritten.
            trig.new_condition.destroy_object(unit_object=u1.reference_id)

            # Effect: CREATE_OBJECT (unit 1881, item_id mirrors 1881)
            e_create = trig.new_effect.create_object(
                object_list_unit_id=1881, source_player=1, location_x=10, location_y=10,
            )
            e_create.item_id = 1881
            # Effect: REPLACE_OBJECT (unit 1881 -> unit 2040)
            e_rep = trig.new_effect.replace_object(
                object_list_unit_id=1881, object_list_unit_id_2=2040, source_player=1,
            )
            e_rep.item_id = 1881
            # Effect: CHANGE_TECHNOLOGY_LOCATION (tech 600 -> building 2040)
            e_tloc = trig.new_effect.change_technology_location(
                technology=600, object_list_unit_id_2=2040, source_player=1,
            )
            e_tloc.item_id = 600
            # Effect: TRIBUTE (resource 3; item_id=3 must NEVER be treated as unit/tech!)
            e_trib = trig.new_effect.tribute(
                source_player=1, target_player=2, tribute_list=3, quantity=100,
            )
            e_trib.item_id = 3
            # Effect: MODIFY_ATTRIBUTE SET DEAD_UNIT_ID (unit 1881 -> dead unit 2040)
            trig.new_effect.modify_attribute(
                object_list_unit_id=1881,
                source_player=1,
                object_attributes=ObjectAttribute.DEAD_UNIT_ID,
                operation=Operation.SET,
                quantity=2040,
            )
            # Effect: MODIFY_ATTRIBUTE SET STANDING_GRAPHIC (unit 1881 -> graphic 5442)
            trig.new_effect.modify_attribute(
                object_list_unit_id=1881,
                source_player=1,
                object_attributes=ObjectAttribute.STANDING_GRAPHIC,
                operation=Operation.SET,
                quantity=5442,
            )
            # Effect: MODIFY_ATTRIBUTE SET HIT_POINTS (scalar 1881 must NOT remap!)
            trig.new_effect.modify_attribute(
                object_list_unit_id=4,
                source_player=1,
                object_attributes=ObjectAttribute.HIT_POINTS,
                operation=Operation.SET,
                quantity=1881,
            )
            # Effect: MODIFY_ATTRIBUTE ADD DEAD_UNIT_ID (ADD must NOT remap quantity!)
            trig.new_effect.modify_attribute(
                object_list_unit_id=4,
                source_player=1,
                object_attributes=ObjectAttribute.DEAD_UNIT_ID,
                operation=Operation.ADD,
                quantity=1881,
            )

            scen.write_to_file(str(path))
        finally:
            try:
                _asp_store.remove_scenario(scen.uuid)
            except Exception:
                pass

    def _maps(self) -> scenario_uplift.ScenarioMaps:
        return scenario_uplift.ScenarioMaps(
            spaces={
                'unit': {3: 9001, 4: 4, 1881: 2671, 2040: 2914},
                'tech': {3: 9002, 10: 10, 600: 1400},
                'graphic': {5442: 19000},
                'terrain': {26: 134, 117: 136},
            },
            dropped={'unit': frozenset({999})},
        )

    def test_scenario_uplift_remaps_all_id_consumers_and_preserves_non_ids(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src = root / 'in.aoe2scenario'
            dst = root / 'out.aoe2scenario'
            self._build_synthetic_scenario(src)

            res = scenario_uplift.uplift_scenario_file(src, dst, self._maps())
            self.assertTrue(res.read_back_ok)
            # Dropped unit 999 reported, never silently clamped
            self.assertEqual(len(res.dropped_refs), 1)
            self.assertEqual(res.dropped_refs[0]['source_id'], 999)

            # Re-open and inspect persisted binary values
            out_scen = AoE2DEScenario.from_file(str(dst))
            try:
                consts = [u.unit_const for u in out_scen.unit_manager.get_all_units()]
                self.assertEqual(consts, [2671, 4, 999])

                self.assertEqual(out_scen.map_manager.terrain[0].terrain_id, 136)
                self.assertEqual(out_scen.map_manager.terrain[1].layer, 134)

                opt = out_scen.sections['Options']
                self.assertEqual(list(opt.disabled_tech_ids_player_1), [1400, 10])
                self.assertEqual(list(opt.disabled_unit_ids_player_1), [2671])
                self.assertEqual(list(opt.disabled_building_ids_player_2), [2914])

                trig = out_scen.trigger_manager.triggers[0]
                self.assertEqual(trig.conditions[0].object_list, 2671)
                self.assertEqual(trig.conditions[1].technology, 1400)
                # unit_object is a map instance reference_id, untouched
                self.assertEqual(
                    trig.conditions[2].unit_object,
                    out_scen.unit_manager.get_all_units()[0].reference_id,
                )

                effs = trig.effects
                # CREATE_OBJECT + item_id mirror
                self.assertEqual(effs[0].object_list_unit_id, 2671)
                self.assertEqual(effs[0].item_id, 2671)
                # REPLACE_OBJECT both unit fields + item_id mirror
                self.assertEqual(effs[1].object_list_unit_id, 2671)
                self.assertEqual(effs[1].object_list_unit_id_2, 2914)
                self.assertEqual(effs[1].item_id, 2671)
                # CHANGE_TECHNOLOGY_LOCATION tech + building + item_id mirror
                self.assertEqual(effs[2].technology, 1400)
                self.assertEqual(effs[2].object_list_unit_id_2, 2914)
                self.assertEqual(effs[2].item_id, 1400)
                # TRIBUTE resource 3 NOT remapped even though 3 is in unit/tech maps!
                self.assertEqual(effs[3].tribute_list, 3)
                self.assertEqual(effs[3].item_id, 3)
                # MODIFY_ATTRIBUTE SET DEAD_UNIT_ID
                self.assertEqual(effs[4].object_list_unit_id, 2671)
                self.assertEqual(effs[4].quantity, 2914)
                # MODIFY_ATTRIBUTE SET STANDING_GRAPHIC
                self.assertEqual(effs[5].object_list_unit_id, 2671)
                self.assertEqual(effs[5].quantity, 19000)
                # MODIFY_ATTRIBUTE SET HIT_POINTS (scalar 1881 preserved)
                self.assertEqual(effs[6].quantity, 1881)
                # MODIFY_ATTRIBUTE ADD DEAD_UNIT_ID (non-SET preserved)
                self.assertEqual(effs[7].quantity, 1881)
            finally:
                try:
                    _asp_store.remove_scenario(out_scen.uuid)
                except Exception:
                    pass

    def test_campaign_mod_dir_cli_and_embedded_dir_uplift(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            scen_path = root / 'm1.aoe2scenario'
            self._build_synthetic_scenario(scen_path)

            # Build a synthetic campaign mod directory with .aoe2campaign, .per, info.json
            mod_in = root / 'camp-mod-src'
            (mod_in / 'resources' / '_common' / 'campaign').mkdir(parents=True)
            (mod_in / 'resources' / '_common' / 'ai').mkdir(parents=True)
            (mod_in / 'info.json').write_text(
                json.dumps({'Title': 'Test Campaign', 'Author': 'Orig'}),
                encoding='utf-8',
            )
            (mod_in / 'resources' / '_common' / 'ai' / 'bot.per').write_text(
                '(defconst custom-ship 1881)\n(defconst gl-flag 1881)\n',
                encoding='utf-8',
            )
            camp = campaign.CampaignFile(
                version='2.00',
                name='Test Campaign',
                dependencies=[2, 3],
                scenarios=[
                    campaign.CampaignScenario(
                        name='Mission 1.aoe2scenario',
                        filename='Mission 1.aoe2scenario',
                        data=scen_path.read_bytes(),
                    ),
                ],
            )
            camp.save(mod_in / 'resources' / '_common' / 'campaign' / 'test.aoe2campaign')

            # Write uplift-report.json with no dropped refs so CLI exits 0
            rep_path = root / 'uplift-report.json'
            rep_path.write_text(json.dumps({
                'provenance': {
                    'unit': {'source_to_destination': {'1881': 2671, '2040': 2914}, 'dropped': []},
                    'tech': {'source_to_destination': {'600': 1400}, 'dropped': []},
                    'graphic': {'source_to_destination': {'5442': 19000}, 'dropped': []},
                },
                'raw_owned_terrains_carried': [
                    {'source_terrain': 26, 'destination_terrain': 134},
                    {'source_terrain': 117, 'destination_terrain': 136},
                ],
            }), encoding='utf-8')

            mod_out = root / 'camp-mod-out'
            code = cli.main([
                'uplift-scenarios', str(mod_in),
                '-o', str(mod_out),
                '--report', str(rep_path),
                '--mod-version', '2026-12-05.1',
            ])
            self.assertEqual(code, 0)

            info = json.loads((mod_out / 'info.json').read_text(encoding='utf-8'))
            self.assertEqual(info['Title'], 'Test Campaign 2026-12-05.1')

            rep = json.loads(
                (root / 'camp-mod-out.reports' / 'scenario-uplift-report.json')
                .read_text(encoding='utf-8')
            )
            self.assertTrue(rep['all_read_back_ok'])
            self.assertEqual(len(rep['campaigns']), 1)
            self.assertGreater(rep['total_remapped'], 10)
            # AI audit caught `custom-ship 1881` and skipped `gl-flag`
            self.assertEqual(len(rep['ai_scripts_audit']), 1)
            self.assertEqual(rep['ai_scripts_audit'][0]['unit_id_matches'], 1)
            self.assertEqual(
                rep['ai_scripts_audit'][0]['unit_examples'][0]['const'],
                'custom-ship',
            )

            # Verify uplift_embedded_in_dir handles standalone scenario inside a mod
            emb_dir = root / 'embedded-mod'
            (emb_dir / 'resources' / '_common' / 'scenario').mkdir(parents=True)
            (emb_dir / 'resources' / '_common' / 'scenario' / 's1.aoe2scenario').write_bytes(
                scen_path.read_bytes()
            )
            emb_rep = scenario_uplift.uplift_embedded_in_dir(
                emb_dir, scenario_uplift.ScenarioMaps.from_report(rep_path),
            )
            self.assertIsNotNone(emb_rep)
            self.assertTrue(emb_rep.all_read_back_ok)
            self.assertEqual(len(emb_rep.scenarios), 1)

    def test_mixed_version_campaign_isolates_asp_state(self):
        """Regression: uplifting a 1.59 scenario followed by a 1.54 scenario.

        `AoE2ScenarioParser` caches class-level manager links for the first
        loaded scenario version; mixing versions in one process raises
        `UnsupportedAttributeError` on write unless mismatched versions run
        in an isolated worker process.
        """
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            p159 = root / 'm_159.aoe2scenario'
            p154 = root / 'm_154.aoe2scenario'
            # Generate 1.59 and 1.54 scenarios in separate clean processes via
            # AoE2DEScenario.from_default so the test itself stays isolated.
            import os, subprocess
            env = dict(os.environ)
            for ver, out_p in (('1.59', p159), ('1.54', p154)):
                code = (
                    "from AoE2ScenarioParser import settings; "
                    "settings.PRINT_STATUS_UPDATES = False; "
                    "settings.SHOW_SCENARIO_VERSION_WARNINGS = False; "
                    "from AoE2ScenarioParser.scenarios.aoe2_de_scenario import AoE2DEScenario; "
                    f"s = AoE2DEScenario.from_default({ver!r}); "
                    "s.unit_manager.add_unit(player=1, unit_const=1881, x=5, y=5); "
                    f"s.write_to_file({str(out_p)!r})"
                )
                proc = subprocess.run(
                    [sys.executable, '-c', code], env=env, capture_output=True, text=True,
                )
                self.assertEqual(proc.returncode, 0, proc.stderr)

            camp_in = root / 'mixed.aoe2campaign'
            camp_out = root / 'mixed_out.aoe2campaign'
            campaign.CampaignFile(
                version='2.00',
                name='Mixed Versions',
                dependencies=[2, 3],
                scenarios=[
                    campaign.CampaignScenario('M1.aoe2scenario', 'M1.aoe2scenario', p159.read_bytes()),
                    campaign.CampaignScenario('M2.aoe2scenario', 'M2.aoe2scenario', p154.read_bytes()),
                ],
            ).save(camp_in)

            res = scenario_uplift.uplift_campaign_file(camp_in, camp_out, self._maps())
            self.assertTrue(res.read_back_ok)
            self.assertEqual(len(res.scenarios), 2)
            self.assertEqual([s.scenario_version for s in res.scenarios], ['1.59', '1.54'])
            self.assertEqual(res.scenarios[0].total_remapped, 1)
            self.assertEqual(res.scenarios[1].total_remapped, 1)


if __name__ == '__main__':
    raise unittest.main(verbosity=2)
