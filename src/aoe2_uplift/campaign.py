"""Read and write AoE2:DE ``.aoe2campaign`` (format 2.00) and legacy 1.00 containers.

A ``.aoe2campaign`` file bundles one or more raw ``.aoe2scenario`` payloads
behind a compact binary table of contents:

Format ``2.00`` (AoE2:DE, measured from real campaign packages):
  * ``version``: 4-byte ASCII (``b'2.00'``)
  * ``num_dependencies``: ``uint32`` + ``num_dependencies`` x ``uint32`` DLC IDs
  * ``name_raw``: 256-byte null-terminated campaign name buffer
  * ``num_scenarios``: ``uint32``
  * ``num_scenarios`` table entries, each:
      - ``size``: ``uint32`` (byte length of embedded ``.aoe2scenario``)
      - ``offset``: ``uint32`` (absolute byte offset from file start)
      - ``name``: ``uint16`` marker (``0x0a60``) + ``uint16`` len + UTF-8 bytes
      - ``filename``: ``uint16`` marker (``0x0a60``) + ``uint16`` len + UTF-8 bytes
  * Sequential scenario binary payloads at the declared offsets.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field
from pathlib import Path

DE_STRING_MARKER = 0x0A60
NAME_BUFFER_LEN = 256
LEGACY_STRING_LEN = 255


@dataclass
class CampaignScenario:
    """One embedded scenario inside a ``.aoe2campaign`` container."""

    name: str
    filename: str
    data: bytes
    name_marker: int = DE_STRING_MARKER
    filename_marker: int = DE_STRING_MARKER
    #: Preserved raw fixed-width buffers for format ``1.00`` round-trips.
    raw_name: bytes | None = None
    raw_filename: bytes | None = None


@dataclass
class CampaignFile:
    """Parsed ``.aoe2campaign`` container with lossless binary round-trip."""

    version: str
    name: str
    scenarios: list[CampaignScenario] = field(default_factory=list)
    dependencies: list[int] = field(default_factory=list)
    #: Original 256-byte campaign name buffer (preserved for byte-exact round-trip
    #: unless ``name`` is modified).
    raw_name: bytes | None = None

    @classmethod
    def from_bytes(cls, data: bytes) -> 'CampaignFile':
        if len(data) < 4:
            raise ValueError('campaign file is too short to contain a version header')
        version = data[:4].decode('ascii', errors='replace')
        pos = 4
        if version == '2.00':
            if pos + 4 > len(data):
                raise ValueError('truncated 2.00 campaign dependency count')
            (dep_count,) = struct.unpack_from('<I', data, pos)
            pos += 4
            if pos + dep_count * 4 + NAME_BUFFER_LEN + 4 > len(data):
                raise ValueError('truncated 2.00 campaign header')
            dependencies = list(struct.unpack_from(f'<{dep_count}I', data, pos))
            pos += dep_count * 4
            raw_name = data[pos:pos + NAME_BUFFER_LEN]
            pos += NAME_BUFFER_LEN
            name = raw_name.split(b'\x00', 1)[0].decode('utf-8', errors='replace')
            (scenario_count,) = struct.unpack_from('<I', data, pos)
            pos += 4
            entries: list[tuple[int, int, str, str, int, int]] = []
            for _ in range(scenario_count):
                if pos + 8 > len(data):
                    raise ValueError('truncated 2.00 scenario table entry')
                size, offset = struct.unpack_from('<II', data, pos)
                pos += 8
                s_name, s_name_marker, pos = _read_de_string(data, pos)
                s_file, s_file_marker, pos = _read_de_string(data, pos)
                entries.append((size, offset, s_name, s_file, s_name_marker, s_file_marker))
            scenarios: list[CampaignScenario] = []
            for size, offset, s_name, s_file, s_name_marker, s_file_marker in entries:
                if offset + size > len(data):
                    raise ValueError(
                        f'scenario {s_file!r} span {offset}..{offset + size} '
                        f'exceeds campaign length {len(data)}'
                    )
                scenarios.append(CampaignScenario(
                    name=s_name,
                    filename=s_file,
                    data=data[offset:offset + size],
                    name_marker=s_name_marker,
                    filename_marker=s_file_marker,
                ))
            return cls(
                version=version,
                name=name,
                scenarios=scenarios,
                dependencies=dependencies,
                raw_name=raw_name,
            )

        if version == '1.00':
            if pos + NAME_BUFFER_LEN + 4 > len(data):
                raise ValueError('truncated 1.00 campaign header')
            raw_name = data[pos:pos + NAME_BUFFER_LEN]
            pos += NAME_BUFFER_LEN
            name = raw_name.split(b'\x00', 1)[0].decode('utf-8', errors='replace')
            (scenario_count,) = struct.unpack_from('<I', data, pos)
            pos += 4
            entry_size = 8 + LEGACY_STRING_LEN * 2
            if pos + scenario_count * entry_size > len(data):
                raise ValueError('truncated 1.00 scenario table')
            scenarios = []
            for _ in range(scenario_count):
                size, offset = struct.unpack_from('<II', data, pos)
                pos += 8
                r_name = data[pos:pos + LEGACY_STRING_LEN]
                pos += LEGACY_STRING_LEN
                r_file = data[pos:pos + LEGACY_STRING_LEN]
                pos += LEGACY_STRING_LEN
                if offset + size > len(data):
                    raise ValueError(
                        f'scenario span {offset}..{offset + size} exceeds '
                        f'campaign length {len(data)}'
                    )
                scenarios.append(CampaignScenario(
                    name=r_name.split(b'\x00', 1)[0].decode('utf-8', errors='replace'),
                    filename=r_file.split(b'\x00', 1)[0].decode('utf-8', errors='replace'),
                    data=data[offset:offset + size],
                    raw_name=r_name,
                    raw_filename=r_file,
                ))
            return cls(
                version=version,
                name=name,
                scenarios=scenarios,
                raw_name=raw_name,
            )

        raise ValueError(f'unsupported campaign container version {version!r}')

    @classmethod
    def from_file(cls, path: Path | str) -> 'CampaignFile':
        return cls.from_bytes(Path(path).read_bytes())

    def to_bytes(self) -> bytes:
        name_buf = _encode_fixed(self.name, NAME_BUFFER_LEN, self.raw_name)
        if self.version == '2.00':
            prefix = bytearray()
            prefix += b'2.00'
            prefix += struct.pack('<I', len(self.dependencies))
            if self.dependencies:
                prefix += struct.pack(f'<{len(self.dependencies)}I', *self.dependencies)
            prefix += name_buf
            prefix += struct.pack('<I', len(self.scenarios))

            encoded_meta: list[tuple[bytes, bytes]] = []
            table_len = 0
            for item in self.scenarios:
                enc_name = _write_de_string(item.name, item.name_marker)
                enc_file = _write_de_string(item.filename, item.filename_marker)
                encoded_meta.append((enc_name, enc_file))
                table_len += 8 + len(enc_name) + len(enc_file)

            offset = len(prefix) + table_len
            table = bytearray()
            payloads = bytearray()
            for item, (enc_name, enc_file) in zip(self.scenarios, encoded_meta):
                size = len(item.data)
                table += struct.pack('<II', size, offset)
                table += enc_name
                table += enc_file
                payloads += item.data
                offset += size
            return bytes(prefix + table + payloads)

        if self.version == '1.00':
            prefix = bytearray()
            prefix += b'1.00'
            prefix += name_buf
            prefix += struct.pack('<I', len(self.scenarios))
            table_len = len(self.scenarios) * (8 + LEGACY_STRING_LEN * 2)
            offset = len(prefix) + table_len
            table = bytearray()
            payloads = bytearray()
            for item in self.scenarios:
                size = len(item.data)
                table += struct.pack('<II', size, offset)
                table += _encode_fixed(item.name, LEGACY_STRING_LEN, item.raw_name)
                table += _encode_fixed(item.filename, LEGACY_STRING_LEN, item.raw_filename)
                payloads += item.data
                offset += size
            return bytes(prefix + table + payloads)

        raise ValueError(f'unsupported campaign container version {self.version!r}')

    def save(self, path: Path | str) -> Path:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(self.to_bytes())
        return target


def _read_de_string(data: bytes, pos: int) -> tuple[str, int, int]:
    if pos + 4 > len(data):
        raise ValueError('truncated 2.00 scenario metadata string header')
    marker, length = struct.unpack_from('<HH', data, pos)
    pos += 4
    if pos + length > len(data):
        raise ValueError('truncated 2.00 scenario metadata string body')
    text = data[pos:pos + length].decode('utf-8', errors='replace')
    return text, marker, pos + length


def _write_de_string(text: str, marker: int = DE_STRING_MARKER) -> bytes:
    raw = text.encode('utf-8')
    return struct.pack('<HH', marker, len(raw)) + raw


def _encode_fixed(text: str, width: int, preserved: bytes | None) -> bytes:
    if preserved is not None and len(preserved) == width:
        if preserved.split(b'\x00', 1)[0].decode('utf-8', errors='replace') == text:
            return preserved
    raw = text.encode('utf-8')[:width - 1]
    return raw + b'\x00' * (width - len(raw))
