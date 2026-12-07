"""Cross-version transform task migration tests (VER <8.4 -> >=8.4).

Between AoE2:DE VER 7.8 and VER 8.9, the engine stopped hardcoding transform
parameters for `action_type=125` (Unpack & Attack on packed siege units) and
`action_type=132/136` (Pickup/Drop Relic on Monks), reading the target unit ID
and work values directly from the `Task` rows instead.
"""

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

import aoe2_uplift  # noqa: E402,F401
from aoe2_uplift.uplift import (  # noqa: E402
    ACTION_DROP_RELIC,
    ACTION_PICKUP_RELIC,
    ACTION_UNPACK_ATTACK,
    DEFAULT_UNPACK_GATHER_TYPE,
    DEFAULT_UNPACK_WORK_VALUE_1,
    DEFAULT_UNPACK_WORK_VALUE_2,
    migrate_transform_tasks,
)


def make_task(action_type: int, unit_id: int = -1,
              work_value_1: float = 0.0, work_value_2: float = 0.0,
              gather_type: int = 0):
    return SimpleNamespace(
        action_type=action_type,
        unit_id=unit_id,
        work_value_1=work_value_1,
        work_value_2=work_value_2,
        gather_type=gather_type,
    )


def make_unit(name: str, kind: int = 80, cls: int = 51,
              transform_unit: int = -1, tasks=None):
    bird = SimpleNamespace(tasks=list(tasks)) if tasks is not None else None
    building = SimpleNamespace(transform_unit=transform_unit) if kind == 80 else None
    return SimpleNamespace(
        name=name,
        type=kind,
        class_=cls,
        bird=bird,
        building=building,
    )


class TransformTasksMigrationTest(unittest.TestCase):
    def test_migrates_packed_siege_action_125_from_target(self):
        """Inherited packed siege units (`331 PTREB`) take target VER 8.9 task values."""
        dat = SimpleNamespace(
            version='VER 8.9',
            civs=[
                SimpleNamespace(name='Gaia', units=[
                    make_unit('TREBU', 80, 54, transform_unit=1, tasks=[]),
                    make_unit('PTREB', 80, 51, transform_unit=0,
                              tasks=[make_task(ACTION_UNPACK_ATTACK)]),
                ]),
                SimpleNamespace(name='Romans', units=[
                    make_unit('TREBU', 80, 54, transform_unit=1, tasks=[]),
                    make_unit('PTREB', 80, 51, transform_unit=0,
                              tasks=[make_task(ACTION_UNPACK_ATTACK)]),
                ]),
            ],
        )
        target_units = [[
            make_unit('TREBU', 80, 54, transform_unit=1, tasks=[]),
            make_unit('PTREB', 80, 51, transform_unit=0,
                      tasks=[make_task(ACTION_UNPACK_ATTACK, unit_id=0,
                                       work_value_1=50.0, work_value_2=1.0,
                                       gather_type=1)]),
        ]]
        result = migrate_transform_tasks(
            dat, target_units, source_version='VER 7.8')
        self.assertEqual(result['units'], 1)
        self.assertEqual(result['unpack_tasks'], 2)
        self.assertEqual(result['relic_tasks'], 0)
        for civ in dat.civs:
            task = civ.units[1].bird.tasks[0]
            self.assertEqual(task.unit_id, 0)
            self.assertEqual(task.work_value_1, 50.0)
            self.assertEqual(task.work_value_2, 1.0)
            self.assertEqual(task.gather_type, 1)

    def test_migrates_mod_added_packed_siege_using_transform_unit(self):
        """A mod-exclusive packed siege unit with no target slot uses building.transform_unit."""
        dat = SimpleNamespace(
            version='VER 8.9',
            civs=[SimpleNamespace(name='Romans', units=[
                make_unit('CustomUnpacked', 80, 54, transform_unit=1, tasks=[]),
                make_unit('CustomPacked', 80, 51, transform_unit=0,
                          tasks=[make_task(ACTION_UNPACK_ATTACK)]),
            ])],
        )
        result = migrate_transform_tasks(dat, [[]], source_version='VER 7.8')
        self.assertEqual(result['units'], 1)
        self.assertEqual(result['unpack_tasks'], 1)
        task = dat.civs[0].units[1].bird.tasks[0]
        self.assertEqual(task.unit_id, 0)
        self.assertEqual(task.work_value_1, DEFAULT_UNPACK_WORK_VALUE_1)
        self.assertEqual(task.work_value_2, DEFAULT_UNPACK_WORK_VALUE_2)
        self.assertEqual(task.gather_type, DEFAULT_UNPACK_GATHER_TYPE)

    def test_preserves_explicit_mod_action_125_task(self):
        """An action_type=125 task already populated by the mod is never overwritten."""
        dat = SimpleNamespace(
            version='VER 8.9',
            civs=[SimpleNamespace(name='Romans', units=[
                make_unit('TREBU', 80, 54, transform_unit=1, tasks=[]),
                make_unit('PTREB', 80, 51, transform_unit=0,
                          tasks=[make_task(ACTION_UNPACK_ATTACK, unit_id=0,
                                           work_value_1=25.0, work_value_2=2.0,
                                           gather_type=1)]),
            ])],
        )
        target_units = [[
            make_unit('TREBU', 80, 54, transform_unit=1, tasks=[]),
            make_unit('PTREB', 80, 51, transform_unit=0,
                      tasks=[make_task(ACTION_UNPACK_ATTACK, unit_id=0,
                                       work_value_1=50.0, work_value_2=1.0,
                                       gather_type=1)]),
        ]]
        result = migrate_transform_tasks(
            dat, target_units, source_version='VER 7.8')
        self.assertEqual(result['records'], 0)
        self.assertEqual(dat.civs[0].units[1].bird.tasks[0].work_value_1, 25.0)

    def test_migrates_relic_tasks_only_on_identity_matched_monks(self):
        """Monk 132/136 work_value_1 migrates when both source and partner identities match."""
        dat = SimpleNamespace(
            version='VER 8.9',
            civs=[SimpleNamespace(name='Romans', units=[
                None,
                make_unit('MONKX', 70, 18,
                          tasks=[make_task(ACTION_PICKUP_RELIC, unit_id=285, work_value_1=0.0)]),
                make_unit('RMONK', 70, 43,
                          tasks=[make_task(ACTION_DROP_RELIC, unit_id=104, work_value_1=0.0)]),
                make_unit('Unused', 70, 18,
                          tasks=[make_task(ACTION_PICKUP_RELIC, unit_id=285, work_value_1=0.0)]),
            ])],
        )
        target_units = [[
            None,
            make_unit('MONKX', 70, 18,
                      tasks=[make_task(ACTION_PICKUP_RELIC, unit_id=285, work_value_1=2.0)]),
            make_unit('RMONK', 70, 43,
                      tasks=[make_task(ACTION_DROP_RELIC, unit_id=104, work_value_1=1.0)]),
            make_unit('PRIEST', 70, 18,
                      tasks=[make_task(ACTION_PICKUP_RELIC, unit_id=285, work_value_1=2.0)]),
        ]]
        result = migrate_transform_tasks(
            dat, target_units, source_version='VER 7.8')
        self.assertEqual(result['units'], 2)
        self.assertEqual(result['relic_tasks'], 2)
        self.assertEqual(dat.civs[0].units[1].bird.tasks[0].work_value_1, 2.0)
        self.assertEqual(dat.civs[0].units[2].bird.tasks[0].work_value_1, 1.0)
        # Renamed slot 3 ('Unused' vs target 'PRIEST') must stay untouched:
        self.assertEqual(dat.civs[0].units[3].bird.tasks[0].work_value_1, 0.0)

    def test_ver_84_plus_source_and_target_owned_records_untouched(self):
        dat = SimpleNamespace(
            version='VER 8.9',
            civs=[SimpleNamespace(name='Romans', units=[
                make_unit('TREBU', 80, 54, transform_unit=1, tasks=[]),
                make_unit('PTREB', 80, 51, transform_unit=0,
                          tasks=[make_task(ACTION_UNPACK_ATTACK)]),
            ])],
        )
        res_84 = migrate_transform_tasks(dat, [[]], source_version='VER 8.4')
        self.assertEqual(res_84['records'], 0)
        self.assertEqual(dat.civs[0].units[1].bird.tasks[0].unit_id, -1)

        # Target-owned (not in raw_owned) must also stay untouched.
        res_owned = migrate_transform_tasks(
            dat, [[]], source_version='VER 7.8', raw_owned=frozenset())
        self.assertEqual(res_owned['records'], 0)
        self.assertEqual(dat.civs[0].units[1].bird.tasks[0].unit_id, -1)


if __name__ == '__main__':
    unittest.main()
