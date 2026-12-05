"""The historical-reproduction switch, as a contract.

`--terrain-migration off-for-historical-reproduction` exists for one purpose: to
reconstruct a historical artifact's semantics while adding modern provenance. It
must not become a release configuration, and it must not quietly disable
anything else.

These tests read real artifacts, so they are skipped when those artifacts are
absent:

* default build  -> `terrain_migration == 'enabled'`, terrains carried;
* replica build  -> `'disabled_for_historical_replica'`, nothing carried;
* the switch changes nothing else: the replica's DAT is byte-identical to the
  historical `.40` DAT at the **uncompressed** level (they differ only in zlib
  compression, which is why file size is not compared);
* the release gate keys its refusal on exactly that report field.
"""

import json
import sys
import unittest
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

import aoe2_uplift  # noqa: E402,F401
from aoe2_uplift import paths  # noqa: E402

MODS = paths.local_mods_dir()
REPLICA_REPORT = ROOT / 'test-mods' / 'replica-control.reports' / 'uplift-report.json'
REPLICA_DAT = (ROOT / 'test-mods' / 'replica-control' / 'resources'
               / '_common' / 'dat' / 'empires2_x2_p1.dat')
HISTORICAL_DAT = (MODS / 'raw-datamod-uplifted' / 'resources' / '_common' / 'dat'
                  / 'empires2_x2_p1.dat')
#: A default-mode build made *after* the switch existed: terrain migration on,
#: three terrains carried. The narrow 3b report predates the field.
DEFAULT_REPORT = (ROOT / 'test-mods' / 'replica-wide-current.reports'
                  / 'uplift-report.json')


def report(path: Path) -> dict:
    return json.loads(path.read_text(encoding='utf-8'))


class SwitchContractTest(unittest.TestCase):
    @unittest.skipUnless(DEFAULT_REPORT.is_file(),
                         'no post-switch default-mode build report present')
    def test_default_mode_is_enabled_and_carries_terrains(self):
        document = report(DEFAULT_REPORT)
        self.assertEqual(document['terrain_migration'], 'enabled')
        # The artifact predates the field; an absent tag means the default, the
        # same way the pipeline treats it.
        self.assertEqual(document.get('restriction_ownership',
                                      'placement-provenance'),
                         'placement-provenance')
        self.assertEqual(len(document['raw_owned_terrains_carried']), 3)
        self.assertEqual([entry['destination_terrain'] for entry
                          in document['raw_owned_terrains_carried']],
                         [134, 135, 136])

    @unittest.skipUnless(REPLICA_REPORT.is_file(),
                         'no historical-reproduction replica present')
    def test_reproduction_mode_is_tagged_and_carries_nothing(self):
        document = report(REPLICA_REPORT)
        self.assertEqual(document['terrain_migration'],
                         'disabled_for_historical_replica')
        self.assertEqual(document['raw_owned_terrains_carried'], [])
        # Provenance is still emitted: the replica exists to add it.
        self.assertTrue(document['unit_ownership'])
        self.assertEqual(document['provenance']['unit']
                         ['source_to_destination'].__len__() > 0, True)

    @unittest.skipUnless(REPLICA_DAT.is_file() and HISTORICAL_DAT.is_file(),
                         'replica or historical DAT missing')
    def test_the_switch_changes_nothing_else(self):
        replica = zlib.decompress(REPLICA_DAT.read_bytes(), wbits=-15)
        historical = zlib.decompress(HISTORICAL_DAT.read_bytes(), wbits=-15)
        self.assertEqual(
            len(replica), len(historical),
            'the replica must differ from the historical artifact only in '
            'reporting/provenance, never in game data')
        self.assertEqual(replica, historical)

    @unittest.skipUnless(REPLICA_REPORT.is_file(),
                         'no historical-reproduction replica present')
    def test_the_release_gate_keys_its_refusal_on_that_field(self):
        """`tools/validate_build.py` refuses exactly this value."""
        gate = (ROOT / 'tools' / 'validate_build.py').read_text(encoding='utf-8')
        self.assertIn('disabled_for_historical_replica', gate)
        self.assertIn("'dat/terrain-migration'", gate)


if __name__ == '__main__':
    raise unittest.main(verbosity=2)
