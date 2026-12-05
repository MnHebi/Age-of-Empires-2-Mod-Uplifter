"""Locating and loading an AoE2 DE data set (DAT plus its JSON side data)."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from genieutils.datfile import DatFile

from aoe2_uplift import spaces

#: JSON side-data files the game reads alongside the DAT, newest revision first.
SIDE_DATA_FILES = (
    'eras.json',
    'civTechTrees.json',
    'linkedTechs.json',
    'linkedUnits.json',
    'unitlines.json',
    'unitcategories.json',
    'civilizations.json',
    'sharedbuildings.json',
    'dropsites.json',
    'objreplacement.json',
    'futuravailableunits.json',
    'hotkeys.json',
)

#: Directory holding per-civilization tech tree files in the newest layout.
CIV_TECH_TREE_DIR = 'CivTechTrees'

#: Candidate relative locations of the data directory inside a mod or install.
DATA_DIR_CANDIDATES = (
    Path('resources/_common/dat'),
    Path('.'),
)


def locate_data_dir(path: Path) -> Path:
    """Find the folder holding `empires2_x2_p1.dat` given a mod root or a dat folder."""
    path = path.resolve()
    if path.is_file():
        return path.parent
    for candidate in DATA_DIR_CANDIDATES:
        probe = path / candidate
        if (probe / 'empires2_x2_p1.dat').is_file():
            return probe
    return path


@dataclass
class Dataset:
    """A loaded DAT plus the JSON files that ship with it."""

    data_dir: Path
    dat: DatFile
    _side_data: dict[str, object] = field(default_factory=dict, repr=False)

    @property
    def dat_path(self) -> Path:
        return self.data_dir / 'empires2_x2_p1.dat'

    @classmethod
    def load(cls, path: Path | str, *, dat_name: str = 'empires2_x2_p1.dat') -> 'Dataset':
        data_dir = locate_data_dir(Path(path))
        dat_path = data_dir / dat_name
        if not dat_path.is_file():
            raise FileNotFoundError(f'no {dat_name} under {data_dir}')
        return cls(data_dir=data_dir, dat=DatFile.parse(dat_path))

    def save(self, target_dir: Path | str, *, dat_name: str = 'empires2_x2_p1.dat') -> Path:
        target = Path(target_dir)
        target.mkdir(parents=True, exist_ok=True)
        out = target / dat_name
        self.dat.save(out)
        return out

    # -- side data ------------------------------------------------------

    def has_file(self, name: str) -> bool:
        return (self.data_dir / name).is_file()

    def civ_tech_tree_files(self) -> list[Path]:
        directory = self.data_dir / CIV_TECH_TREE_DIR
        if not directory.is_dir():
            return []
        return sorted(directory.glob('*.json'))

    def layout(self) -> dict[str, object]:
        """Describe which side-data layout this dataset uses."""
        per_civ = self.civ_tech_tree_files()
        return {
            'data_dir': str(self.data_dir),
            'version': self.dat.version,
            'civs': len(self.dat.civs),
            'units': spaces.get('unit').length(self.dat),
            'techs': len(self.dat.techs),
            'effects': len(self.dat.effects),
            'graphics': len(self.dat.graphics),
            'sounds': len(self.dat.sounds),
            'monolithic_civ_tech_trees': self.has_file('civTechTrees.json'),
            'per_civ_tech_trees': len(per_civ),
            'linked_techs': self.has_file('linkedTechs.json'),
            'side_data': [name for name in SIDE_DATA_FILES if self.has_file(name)],
        }

    # -- space access ---------------------------------------------------

    def entries(self, space: str) -> list:
        """The master array for `space` (civilization 0's unit table for units)."""
        description = spaces.get(space)
        if space == 'unit':
            return self.dat.civs[0].units
        return description.containers(self.dat)[0]
