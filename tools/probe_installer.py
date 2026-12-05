"""Identify a mod's installer without running it.

Candidate mods arrive in one of a few wrappers, and each needs a different
unpacker - so this reads the file and says which one it is. Nothing is
executed: the checks are signature scans plus the PE section table and the
archive footers.

    Inno Setup      -> the setup data header, and `innoextract` can unpack it
    NSIS            -> `Nullsoft Install System`; 7-Zip unpacks it
    7z / RAR / ZIP  -> 7-Zip unpacks it
    FreeArc (SFX)   -> the `ArC\\x01` block signature and an
                       `lzma:<dict>:<mode>:<matchfinder>:<depth>` footer; 7-Zip
                       and innoextract cannot read it, `unarc`/`arc` (FreeArc)
                       or PeaZip can
    UPX-packed stub -> the stub itself is compressed, so its own strings are
                       not readable; the payload after the last section is what
                       the scan is really looking at

Usage: py -3.12 tools/probe_installer.py <setup.exe> [...]
"""

from __future__ import annotations

import struct
import sys
from pathlib import Path

SIGNATURES = {
    'FreeArc block': (bytes.fromhex('41724301'), b'FreeArc'),
    'Inno Setup data': (b'InnoSetupSetupData', b'Inno Setup'),
    'Inno Setup (UTF-16)': ('Inno Setup Setup Data'.encode('utf-16-le'), None),
    'NSIS': (b'Nullsoft Install System', None),
    'NSIS exehead': (b'NullsoftInst', None),
    '7z': (bytes.fromhex('377abcaf271c'), None),
    'RAR': (bytes.fromhex('526172211a07'), None),
    'ZIP': (bytes.fromhex('504b0304'), None),
    'InstallShield': (b'InstallShield', None),
    'MSI': (bytes.fromhex('d0cf11e0a1b11ae1'), None),
    'CAB': (b'MSCF', None),
    'UPX stub': (b'UPX!', None),
}

#: FreeArc writes its compression settings in the footer, e.g.
#: `lzma:1mb:normal:bt4:32`.
ARC_PARAMS = ('lzma:', 'storing', 'rep:', 'aes')


def sections(path: Path, size: int) -> list[tuple[str, int, int]]:
    with path.open('rb') as handle:
        head = handle.read(4096)
        if head[:2] != b'MZ':
            return []
        pe = struct.unpack_from('<I', head, 0x3c)[0]
        handle.seek(pe)
        header = handle.read(4096)
        if header[:4] != b'PE\0\0':
            return []
        count = struct.unpack_from('<H', header, 6)[0]
        optional = struct.unpack_from('<H', header, 20)[0]
        table = 24 + optional
        out = []
        for index in range(count):
            entry = table + index * 40
            name = header[entry:entry + 8].rstrip(b'\0').decode('latin-1')
            section_size, offset = struct.unpack_from('<II', header, entry + 16)
            out.append((name, section_size, offset))
        return out


def main() -> int:
    for argument in sys.argv[1:]:
        path = Path(argument)
        if not path.is_file():
            print(f'=== {argument}: not a file')
            continue
        size = path.stat().st_size
        print(f'=== {path.name}  {size:,} bytes ({size / 1e6:.1f} MB)')
        found: dict[str, int] = {}
        chunk_size = 8 * 1024 * 1024
        with path.open('rb') as handle:
            offset, tail = 0, b''
            while True:
                chunk = handle.read(chunk_size)
                if not chunk:
                    break
                data = tail + chunk
                for name, (needle, _) in SIGNATURES.items():
                    if name in found:
                        continue
                    position = data.find(needle)
                    if position >= 0:
                        found[name] = offset - len(tail) + position
                offset += len(chunk)
                tail = data[-64:]
        frame = sections(path, size)
        if frame:
            last = max(offset + section_size
                       for _, section_size, offset in frame)
            print(f'    PE sections: '
                  f'{", ".join(f"{name}({section_size:,})" for name, section_size, _ in frame)}')
            print(f'    stub ends at {last:,}; payload is the other '
                  f'{size - last:,} bytes')
        if found:
            for name, position in sorted(found.items(), key=lambda item: item[1]):
                print(f'    {name:<20} at {position:,}')
        else:
            print('    no known archive or installer signature found')

        with path.open('rb') as handle:
            handle.seek(max(0, size - 4096))
            tail = handle.read()
        text = tail.decode('latin-1')
        hits = [token for token in ARC_PARAMS if token in text]
        if hits:
            where = min(text.find(token) for token in hits)
            print(f'    FreeArc compression settings in the footer: '
                  f'{text[where:where + 40]!r}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
