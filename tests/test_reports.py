"""Build diagnostics live beside the mod tree, never inside it."""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

import aoe2_uplift  # noqa: E402,F401
from aoe2_uplift import reports  # noqa: E402


class ReportsDirTest(unittest.TestCase):
    def test_default_is_a_sibling_of_the_mod_tree(self):
        build = Path('test-mods') / 'raw-datamod-uplift'
        where = reports.reports_dir(build)
        self.assertEqual(where, Path('test-mods') / 'raw-datamod-uplift.reports')
        self.assertEqual(where.parent, build.parent)

    def test_nothing_is_written_inside_the_mod_tree(self):
        build = Path('test-mods') / 'raw-datamod-uplift'
        for name in (reports.UPLIFT_REPORT, reports.MIGRATION_REPORT):
            path = reports.report_path(build, name)
            self.assertEqual(path.name, name)
            self.assertNotIn(build, path.parents)
            self.assertEqual(path.parent, reports.reports_dir(build))

    def test_an_override_is_used_as_given(self):
        build = Path('test-mods') / 'raw-datamod-uplift'
        where = Path('data') / 'out' / 'somewhere'
        self.assertEqual(reports.reports_dir(build, where), where)
        self.assertEqual(reports.report_path(build, reports.UPLIFT_REPORT, where),
                         where / 'uplift-report.json')

    def test_a_trailing_separator_does_not_break_the_name(self):
        build = Path('test-mods/raw-datamod-uplift/')
        self.assertEqual(reports.reports_dir(build).name,
                         'raw-datamod-uplift.reports')


if __name__ == '__main__':
    raise unittest.main(verbosity=2)
