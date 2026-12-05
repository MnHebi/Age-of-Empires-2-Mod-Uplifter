from enum import Enum


def _version_key(value: str) -> tuple[int, ...]:
    """Compare DAT versions numerically (`VER 8.9` < `VER 8.10`), not lexically."""
    if not value.startswith('VER '):
        return (-1,)
    parts = value[4:].strip().split('.')
    try:
        return tuple(int(part) for part in parts)
    except ValueError:
        return (-1,)


class Version(Enum):
    UNDEFINED = 'UNDEFINED'
    VER_71 = 'VER 7.1'
    VER_72 = 'VER 7.2'
    VER_73 = 'VER 7.3'
    VER_74 = 'VER 7.4'
    VER_75 = 'VER 7.5'
    VER_76 = 'VER 7.6'
    VER_77 = 'VER 7.7'
    VER_78 = 'VER 7.8'
    VER_84 = 'VER 8.4'
    VER_88 = 'VER 8.8'
    VER_89 = 'VER 8.9'

    def __lt__(self, other: 'Version'):
        return _version_key(self.value) < _version_key(other.value)

    def __le__(self, other: 'Version'):
        return _version_key(self.value) <= _version_key(other.value)

    def __gt__(self, other: 'Version'):
        return _version_key(self.value) > _version_key(other.value)

    def __ge__(self, other: 'Version'):
        return _version_key(self.value) >= _version_key(other.value)
