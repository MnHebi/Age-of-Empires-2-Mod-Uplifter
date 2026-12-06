"""Read, write, verify, and defringe AoE2:DE SMX (``SMPX`` v2) sprite files.

Rome at War's SD (``_x1``) sprites are stored in ``SMPX`` v2 format using
palette 28 (``b_scen.pal``, 1024 entries across four 256-color sections) with
``4plus1`` pixel packing. When those sprites were downscaled or exported from
magenta (``#FF00FF``) chroma-key sources without alpha-aware filtering, edge
pixels blended with ``(255, 0, 255)``, leaving glowing magenta halos and
pink-tinted edges across hundreds of buildings and units.

This module provides:
* A lossless pure-Python ``SMPX`` v2 parser, encoder, and structural verifier
  (preserving untouched frames and shadow/outline layers byte-for-byte).
* A palette-aware chroma-key defringer (``defringe_smx``) that:
  1. Loads the real AoE2:DE ``palettes.conf`` + ``*.pal`` tables.
  2. Restricts editing to magenta-contaminated normal pixels (`op == 1`)
     connected to transparency (unbounded BFS through strong magenta) plus
     unmistakable bright neon-magenta chroma-key slits and 1px rose fringe
     bordering warm/neutral pixels — leaving interior purple artwork (such as
     flowers or banners) and player-color pixels (`op == 2`) untouched.
  3. Solves linear alpha compositing against ``#FF00FF`` using each pixel's
     clean local neighbors: pixels mostly key background (``alpha < alpha_cut``)
     become transparent; pixels mostly foreground (``alpha >= alpha_cut``) are
     unblended and snapped to the nearest clean color in the same palette.
* Parallel batch directory cleaning (``clean_smx_tree``) with dry-run auditing,
  JSON reporting, and optional before/after PNG previews (zero third-party
  imaging dependencies required).
"""

from __future__ import annotations

import json
import os
import shutil
import struct
import zlib
from collections import deque
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from aoe2_uplift import paths

SMX_MAGIC = b'SMPX'
SMX_HEADER_SIZE = 32
SMX_FRAME_HEADER_SIZE = 6
SMX_LAYER_HEADER_SIZE = 16

FRAME_HAS_MAIN = 0x01
FRAME_HAS_SHADOW = 0x02
FRAME_HAS_OUTLINE = 0x04
FRAME_8TO5 = 0x08

OP_SKIP = 0
OP_DRAW = 1
OP_PLAYER = 2
OP_EOL = 3

KEY_RGB = (255.0, 0.0, 255.0)
DEFAULT_ALPHA_CUT = 0.50


# ---------------------------------------------------------------------------
# Palette loading & magenta classification
# ---------------------------------------------------------------------------

def load_jasc_pal(path: Path) -> list[tuple[int, int, int]]:
    """Parse a JASC-PAL ``.pal`` or ``.palx`` file into ``[(r, g, b), ...]``."""
    lines = path.read_text(encoding='utf-8', errors='replace').splitlines()
    colors: list[tuple[int, int, int]] = []
    # Standard JASC-PAL starts with: JASC-PAL / 0100 / <count>
    start = 3 if len(lines) >= 3 and lines[0].strip().upper().startswith('JASC-PAL') else 0
    for line in lines[start:]:
        parts = line.split()
        if len(parts) < 3:
            continue
        try:
            colors.append((int(parts[0]), int(parts[1]), int(parts[2])))
        except ValueError:
            continue
    return colors


def load_palette_table(palettes_dir: Path | None = None) -> dict[int, list[tuple[int, int, int]]]:
    """Load ``palette_number -> [(r, g, b), ...]`` from AoE2:DE's palettes folder."""
    if palettes_dir is None:
        palettes_dir = paths.game_install_dir() / 'resources' / '_common' / 'palettes'
    conf = palettes_dir / 'palettes.conf'
    if not conf.is_file():
        raise FileNotFoundError(
            f'palettes.conf not found in {palettes_dir}; pass --palettes explicitly'
        )
    table: dict[int, list[tuple[int, int, int]]] = {}
    for raw_line in conf.read_text(encoding='utf-8', errors='replace').splitlines():
        line = raw_line.split('//', 1)[0].strip()
        if not line or ',' not in line:
            continue
        num_str, filename = line.split(',', 1)
        try:
            pal_num = int(num_str.strip())
        except ValueError:
            continue
        pal_path = palettes_dir / filename.strip()
        if pal_path.is_file():
            colors = load_jasc_pal(pal_path)
            if colors:
                table[pal_num] = colors
    return table


@dataclass
class PaletteProfile:
    """Precomputed magenta classification and cached clean-color lookup for one palette."""

    colors: tuple[tuple[int, int, int], ...]
    neon_indices: frozenset[int]
    strong_indices: frozenset[int]
    rose_indices: frozenset[int]
    all_magenta_indices: frozenset[int]
    clean_entries: tuple[tuple[int, tuple[int, int, int]], ...]
    _cache: dict[int, int] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_colors(cls, colors: list[tuple[int, int, int]]) -> PaletteProfile:
        neon: set[int] = set()
        strong: set[int] = set()
        rose: set[int] = set()
        for i, (r, g, b) in enumerate(colors):
            rg = r - g
            bg = b - g
            if r >= 145 and b >= 135 and g <= 35 and min(rg, bg) >= 0.65 * max(rg, bg):
                neon.add(i)
                strong.add(i)
            elif rg >= 28 and bg >= 28 and min(rg, bg) >= 0.45 * max(rg, bg):
                strong.add(i)
            elif rg >= 25 and bg >= 12 and r > b and b >= 80:
                # Warm/tan wood or stone slightly tinted pink by #FF00FF.
                # Requiring b >= 80 excludes deep crimson reds like (149, 1, 30).
                rose.add(i)

        all_mag = strong | rose
        seen_rgb: set[tuple[int, int, int]] = set()
        clean_entries: list[tuple[int, tuple[int, int, int]]] = []
        for i, rgb in enumerate(colors):
            if i in all_mag or rgb in seen_rgb:
                continue
            seen_rgb.add(rgb)
            clean_entries.append((i, rgb))
        if not clean_entries:
            clean_entries = list(enumerate(colors))

        return cls(
            colors=tuple(colors),
            neon_indices=frozenset(neon),
            strong_indices=frozenset(strong),
            rose_indices=frozenset(rose),
            all_magenta_indices=frozenset(all_mag),
            clean_entries=tuple(clean_entries),
        )

    def nearest_clean(self, r: float, g: float, b: float) -> int:
        ri = max(0, min(31, int(r) >> 3))
        gi = max(0, min(31, int(g) >> 3))
        bi = max(0, min(31, int(b) >> 3))
        key = (ri << 10) | (gi << 5) | bi
        hit = self._cache.get(key)
        if hit is not None:
            return hit
        qr = ri * 8 + 4
        qg = gi * 8 + 4
        qb = bi * 8 + 4
        best_i = 0
        best_d = 1 << 60
        for pi, (pr, pg, pb) in self.clean_entries:
            dr = qr - pr
            dg = qg - pg
            db = qb - pb
            d = 2 * dr * dr + 4 * dg * dg + 3 * db * db
            if d < best_d:
                best_d = d
                best_i = pi
        self._cache[key] = best_i
        return best_i


# ---------------------------------------------------------------------------
# SMPX v2 low-level codec
# ---------------------------------------------------------------------------

def decode_4plus1(pix: bytes, count: int) -> list[int]:
    """Decode ``count`` palette indices from ``4plus1`` packed bytes (LSB sections)."""
    out = [0] * count
    chunks = (count + 3) // 4
    i = 0
    for c in range(chunks):
        off = c * 5
        s = pix[off + 4]
        for k in range(4):
            if i >= count:
                break
            out[i] = ((s >> (2 * k)) & 3) * 256 + pix[off + k]
            i += 1
    return out


def encode_4plus1(indices: list[int]) -> bytes:
    """Encode palette indices ``0..1023`` into ``4plus1`` packed bytes (5B per 4px)."""
    n = len(indices)
    chunks = (n + 3) // 4
    out = bytearray(chunks * 5)
    for c in range(chunks):
        base = c * 4
        off = c * 5
        sec_byte = 0
        for k in range(4):
            pos = base + k
            if pos < n:
                val = indices[pos]
                out[off + k] = val & 0xFF
                sec_byte |= ((val >> 8) & 3) << (2 * k)
        out[off + 4] = sec_byte
    return bytes(out)


def decode_main_layer_4plus1(
    w: int,
    h: int,
    edges: list[tuple[int, int]],
    cmds: bytes,
    pix: bytes,
) -> list[list[tuple[int, int] | None]]:
    """Decode a ``4plus1`` main layer into a ``h x w`` grid of ``(op, pal_idx) | None``."""
    drawn = 0
    for c in cmds:
        op = c & 3
        if op == OP_DRAW or op == OP_PLAYER:
            drawn += (c >> 2) + 1
    decoded = decode_4plus1(pix, drawn)
    grid: list[list[tuple[int, int] | None]] = [[None] * w for _ in range(h)]
    pi = 0
    ci = 0
    cmd_len = len(cmds)
    for y in range(h):
        lpad, rpad = edges[y]
        if lpad == 0xFFFF or rpad == 0xFFFF:
            continue
        x = lpad
        while ci < cmd_len:
            c = cmds[ci]
            ci += 1
            op = c & 3
            cnt = (c >> 2) + 1
            if op == OP_EOL:
                break
            if op == OP_SKIP:
                x += cnt
            else:
                for _ in range(cnt):
                    if x < w:
                        grid[y][x] = (op, decoded[pi])
                    pi += 1
                    x += 1
    return grid


def encode_main_layer_4plus1(
    w: int,
    h: int,
    grid: list[list[tuple[int, int] | None]],
) -> tuple[bytes, bytes, bytes]:
    """Encode a ``h x w`` grid back into ``(edges_bytes, cmds_bytes, pix_bytes)``."""
    edges_buf = bytearray(h * 4)
    cmds_buf = bytearray()
    drawn_indices: list[int] = []

    for y in range(h):
        row = grid[y]
        # Find first and last non-transparent pixel in this row
        first = -1
        for x in range(w):
            if row[x] is not None:
                first = x
                break
        if first < 0:
            struct.pack_into('<HH', edges_buf, y * 4, 0xFFFF, 0xFFFF)
            continue
        last = w - 1
        while last > first and row[last] is None:
            last -= 1
        lpad = first
        rpad = (w - 1) - last
        struct.pack_into('<HH', edges_buf, y * 4, lpad, rpad)

        x = first
        while x <= last:
            cell = row[x]
            if cell is None:
                run_start = x
                while x <= last and row[x] is None:
                    x += 1
                rem = x - run_start
                while rem > 0:
                    chunk = min(64, rem)
                    cmds_buf.append(((chunk - 1) << 2) | OP_SKIP)
                    rem -= chunk
            else:
                op = cell[0]
                run_start = x
                while x <= last and row[x] is not None and row[x][0] == op:
                    drawn_indices.append(row[x][1])
                    x += 1
                rem = x - run_start
                while rem > 0:
                    chunk = min(64, rem)
                    cmds_buf.append(((chunk - 1) << 2) | op)
                    rem -= chunk
        cmds_buf.append(OP_EOL)

    pix_bytes = encode_4plus1(drawn_indices)
    return bytes(edges_buf), bytes(cmds_buf), pix_bytes


def verify_smx_bytes(data: bytes) -> tuple[bool, list[str]]:
    """Structurally verify an ``SMPX`` v2 byte stream."""
    errors: list[str] = []
    if len(data) < SMX_HEADER_SIZE:
        return False, ['file shorter than 32-byte SMPX header']
    magic, ver, nframes, fcomp, funcomp = struct.unpack_from('<4sHHII', data, 0)
    if magic != SMX_MAGIC:
        errors.append(f'bad magic {magic!r}')
    if ver != 2:
        errors.append(f'unsupported version {ver}')
    if fcomp != len(data) - SMX_HEADER_SIZE:
        errors.append(f'file_size_comp ({fcomp}) != payload length ({len(data) - SMX_HEADER_SIZE})')

    pos = SMX_HEADER_SIZE
    sum_ulen = 0
    for fi in range(nframes):
        if pos + SMX_FRAME_HEADER_SIZE > len(data):
            errors.append(f'truncated frame header at frame {fi}/{nframes}')
            break
        ft, pal_num, ulen = struct.unpack_from('<BBI', data, pos)
        pos += SMX_FRAME_HEADER_SIZE
        sum_ulen += ulen
        is_8to5 = bool(ft & FRAME_8TO5)
        for bit in (FRAME_HAS_MAIN, FRAME_HAS_SHADOW, FRAME_HAS_OUTLINE):
            if not (ft & bit):
                continue
            if pos + SMX_LAYER_HEADER_SIZE > len(data):
                errors.append(f'truncated layer header at frame {fi} bit {bit}')
                return False, errors
            w, h, hx, hy, lsize, unk = struct.unpack_from('<HHHHII', data, pos)
            pos += SMX_LAYER_HEADER_SIZE
            if pos + lsize > len(data):
                errors.append(f'layer {bit} overflows EOF at frame {fi}')
                return False, errors
            if bit == FRAME_HAS_MAIN:
                if h * 4 + 8 > lsize:
                    errors.append(f'main layer too small at frame {fi}')
                    return False, errors
                cmd_len, pix_len = struct.unpack_from('<II', data, pos + h * 4)
                expected_lsize = h * 4 + 8 + cmd_len + pix_len
                if expected_lsize != lsize:
                    errors.append(
                        f'frame {fi} main lsize mismatch: header={lsize} actual={expected_lsize}'
                    )
                if not is_8to5:
                    non_empty = 0
                    for r in range(h):
                        lp, rp = struct.unpack_from('<HH', data, pos + r * 4)
                        if lp != 0xFFFF and rp != 0xFFFF:
                            non_empty += 1
                    cmds = data[pos + h * 4 + 8: pos + h * 4 + 8 + cmd_len]
                    eols = 0
                    drawn = 0
                    for c in cmds:
                        op = c & 3
                        if op == OP_EOL:
                            eols += 1
                        elif op == OP_DRAW or op == OP_PLAYER:
                            drawn += (c >> 2) + 1
                    if eols != non_empty:
                        errors.append(
                            f'frame {fi} EOL count ({eols}) != non-empty rows ({non_empty})'
                        )
                    expected_pix = ((drawn + 3) // 4) * 5
                    if expected_pix != pix_len:
                        errors.append(
                            f'frame {fi} 4plus1 pix_len ({pix_len}) != expected ({expected_pix})'
                        )
            else:
                if h * 4 + 4 > lsize:
                    errors.append(f'aux layer {bit} too small at frame {fi}')
                    return False, errors
                (cmd_len,) = struct.unpack_from('<I', data, pos + h * 4)
                expected_lsize = h * 4 + 4 + cmd_len
                if expected_lsize != lsize:
                    errors.append(
                        f'frame {fi} aux layer {bit} lsize mismatch: header={lsize} actual={expected_lsize}'
                    )
            pos += lsize
    if pos != len(data):
        errors.append(f'trailing bytes after {nframes} frames: pos={pos}, len={len(data)}')
    if funcomp != sum_ulen:
        errors.append(f'file_size_uncomp ({funcomp}) != sum(frame.ulen) ({sum_ulen})')
    return (not errors), errors


# ---------------------------------------------------------------------------
# Chroma-key magenta defringing
# ---------------------------------------------------------------------------

def _has_any_magenta_4plus1(
    cmds: bytes,
    pix: bytes,
    all_mag: frozenset[int],
) -> bool:
    """Fast pre-check: does this main layer contain any normal (`op==1`) magenta pixel?"""
    pi = 0
    for c in cmds:
        op = c & 3
        if op == OP_DRAW:
            cnt = (c >> 2) + 1
            for _ in range(cnt):
                off = (pi >> 2) * 5
                lane = pi & 3
                idx = ((pix[off + 4] >> (2 * lane)) & 3) * 256 + pix[off + lane]
                if idx in all_mag:
                    return True
                pi += 1
        elif op == OP_PLAYER:
            pi += (c >> 2) + 1
    return False


def defringe_grid(
    w: int,
    h: int,
    grid: list[list[tuple[int, int] | None]],
    profile: PaletteProfile,
    *,
    alpha_cut: float = DEFAULT_ALPHA_CUT,
) -> tuple[list[list[tuple[int, int] | None]], int, int]:
    """Remove or unblend chroma-key magenta fringe on a decoded frame grid.

    Returns ``(cleaned_grid, removed_count, recolored_count)``.
    """
    strong_set = profile.strong_indices
    neon_set = profile.neon_indices
    rose_set = profile.rose_indices
    all_mag = profile.all_magenta_indices
    colors = profile.colors

    strong_coords: set[tuple[int, int]] = set()
    neon_coords: set[tuple[int, int]] = set()
    rose_coords: set[tuple[int, int]] = set()

    for y in range(h):
        row = grid[y]
        for x in range(w):
            cell = row[x]
            if cell is not None and cell[0] == OP_DRAW:
                idx = cell[1]
                if idx in strong_set:
                    strong_coords.add((x, y))
                    if idx in neon_set:
                        neon_coords.add((x, y))
                elif idx in rose_set:
                    rose_coords.add((x, y))

    if not strong_coords and not rose_coords:
        return grid, 0, 0

    # 1. Unbounded BFS through STRONG_MAG seeded from:
    #    - transparent / frame-edge adjacent pixels
    #    - bright NEON_MAG chroma-key pixels (including enclosed 1px gate slits)
    targets: set[tuple[int, int]] = set()
    queue: deque[tuple[int, int]] = deque()
    for x, y in strong_coords:
        if (x, y) in neon_coords:
            targets.add((x, y))
            queue.append((x, y))
            continue
        touch = False
        for dy in (-1, 0, 1):
            ny = y + dy
            if ny < 0 or ny >= h:
                touch = True
                break
            nrow = grid[ny]
            for dx in (-1, 0, 1):
                nx = x + dx
                if nx < 0 or nx >= w or nrow[nx] is None:
                    touch = True
                    break
            if touch:
                break
        if touch:
            targets.add((x, y))
            queue.append((x, y))

    while queue:
        cx, cy = queue.popleft()
        for dy in (-1, 0, 1):
            ny = cy + dy
            for dx in (-1, 0, 1):
                nb = (cx + dx, ny)
                if nb in strong_coords and nb not in targets:
                    targets.add(nb)
                    queue.append(nb)

    # 2. 1px-border ROSE_FRINGE pixels touching transparency or a target pixel,
    #    only when clean local neighbors are warm/neutral (avg B <= avg G + 8).
    for x, y in rose_coords:
        touch = False
        for dy in (-1, 0, 1):
            ny = y + dy
            if ny < 0 or ny >= h:
                touch = True
                break
            nrow = grid[ny]
            for dx in (-1, 0, 1):
                nx = x + dx
                if nx < 0 or nx >= w or nrow[nx] is None or (nx, ny) in targets:
                    touch = True
                    break
            if touch:
                break
        if not touch:
            continue
        nb_g = 0
        nb_b = 0
        nb_n = 0
        for dy in (-1, 0, 1):
            ny = y + dy
            if 0 <= ny < h:
                nrow = grid[ny]
                for dx in (-1, 0, 1):
                    nx = x + dx
                    if 0 <= nx < w and (dx or dy):
                        cell = nrow[nx]
                        if cell is not None and cell[0] == OP_DRAW and cell[1] not in all_mag:
                            _, cg, cb = colors[cell[1]]
                            nb_g += cg
                            nb_b += cb
                            nb_n += 1
        if nb_n > 0 and (nb_b / nb_n) <= (nb_g / nb_n) + 8.0:
            targets.add((x, y))

    if not targets:
        return grid, 0, 0

    out = [row[:] for row in grid]
    kr, kg, kb = KEY_RGB
    inv_span = 1.0 / max(1e-6, 1.0 - alpha_cut)
    removed = 0
    recolored = 0

    for x, y in targets:
        obs_r, obs_g, obs_b = colors[grid[y][x][1]]
        fr_sum = fg_sum = fb_sum = 0
        nb_n = 0
        for rad in (1, 2):
            for dy in range(-rad, rad + 1):
                ny = y + dy
                if ny < 0 or ny >= h:
                    continue
                nrow = grid[ny]
                for dx in range(-rad, rad + 1):
                    if dx == 0 and dy == 0:
                        continue
                    nx = x + dx
                    if nx < 0 or nx >= w:
                        continue
                    cell = nrow[nx]
                    if (cell is not None and cell[0] == OP_DRAW
                            and (nx, ny) not in targets and cell[1] not in all_mag):
                        nr, ng, nb = colors[cell[1]]
                        fr_sum += nr
                        fg_sum += ng
                        fb_sum += nb
                        nb_n += 1
            if nb_n:
                break

        if not nb_n:
            out[y][x] = None
            removed += 1
            continue

        fr = fr_sum / nb_n
        fg = fg_sum / nb_n
        fb = fb_sum / nb_n
        vx = fr - kr
        vy = fg - kg
        vz = fb - kb
        vv = vx * vx + vy * vy + vz * vz
        if vv < 1e-6:
            out[y][x] = None
            removed += 1
            continue

        alpha = ((obs_r - kr) * vx + (obs_g - kg) * vy + (obs_b - kb) * vz) / vv
        if alpha < alpha_cut:
            out[y][x] = None
            removed += 1
            continue

        if alpha > 1.0:
            alpha = 1.0
        ur = (obs_r - (1.0 - alpha) * kr) / alpha
        ug = (obs_g - (1.0 - alpha) * kg) / alpha
        ub = (obs_b - (1.0 - alpha) * kb) / alpha
        w_obs = max(0.0, min(1.0, (alpha - alpha_cut) * inv_span))
        cr = max(0.0, min(255.0, w_obs * ur + (1.0 - w_obs) * fr))
        cg = max(0.0, min(255.0, w_obs * ug + (1.0 - w_obs) * fg))
        cb = max(0.0, min(255.0, w_obs * ub + (1.0 - w_obs) * fb))
        out[y][x] = (OP_DRAW, profile.nearest_clean(cr, cg, cb))
        recolored += 1

    return out, removed, recolored


@dataclass
class SmxCleanFileReport:
    path: str
    frames_total: int = 0
    frames_modified: int = 0
    pixels_removed: int = 0
    pixels_recolored: int = 0
    header_repaired: bool = False
    read_back_ok: bool = True
    errors: list[str] = field(default_factory=list)


def defringe_smx_bytes(
    data: bytes,
    profiles: dict[int, PaletteProfile],
    *,
    alpha_cut: float = DEFAULT_ALPHA_CUT,
    path_label: str = '<memory>',
    verify_read_back: bool = True,
) -> tuple[bytes, SmxCleanFileReport]:
    """Clean stray magenta fringe across all frames of one ``SMPX`` v2 byte stream."""
    report = SmxCleanFileReport(path=path_label)
    if len(data) < SMX_HEADER_SIZE:
        report.read_back_ok = False
        report.errors.append('file shorter than 32-byte SMPX header')
        return data, report

    magic, ver, hdr_nframes, hdr_fcomp, hdr_funcomp, comment = struct.unpack_from(
        '<4sHHII16s', data, 0
    )
    if magic != SMX_MAGIC or ver != 2:
        report.read_back_ok = False
        report.errors.append(f'unsupported SMX header magic={magic!r} version={ver}')
        return data, report

    pos = SMX_HEADER_SIZE
    out_frames: list[bytes] = []
    sum_ulen = 0
    actual_frames = 0
    any_change = False

    while actual_frames < hdr_nframes and pos + SMX_FRAME_HEADER_SIZE <= len(data):
        frame_start = pos
        ft, pal_num, orig_ulen = struct.unpack_from('<BBI', data, pos)
        pos += SMX_FRAME_HEADER_SIZE
        is_8to5 = bool(ft & FRAME_8TO5)

        main_slice: tuple[int, int, int, int, int, int, int, int] | None = None
        aux_chunks: list[bytes] = []

        for bit in (FRAME_HAS_MAIN, FRAME_HAS_SHADOW, FRAME_HAS_OUTLINE):
            if not (ft & bit):
                continue
            layer_start = pos
            w, h, hx, hy, lsize, unk = struct.unpack_from('<HHHHII', data, pos)
            pos += SMX_LAYER_HEADER_SIZE
            payload_start = pos
            pos += lsize
            if bit == FRAME_HAS_MAIN:
                main_slice = (w, h, hx, hy, lsize, unk, layer_start, payload_start)
            else:
                aux_chunks.append(data[layer_start:pos])

        frame_end = pos
        actual_frames += 1

        profile = profiles.get(pal_num)
        modified_frame = False
        if main_slice is not None and not is_8to5 and profile is not None:
            w, h, hx, hy, lsize, unk, layer_start, payload_start = main_slice
            cmd_len, pix_len = struct.unpack_from('<II', data, payload_start + h * 4)
            cstart = payload_start + h * 4 + 8
            cmds = data[cstart: cstart + cmd_len]
            pix = data[cstart + cmd_len: cstart + cmd_len + pix_len]

            if _has_any_magenta_4plus1(cmds, pix, profile.all_magenta_indices):
                edges = [
                    struct.unpack_from('<HH', data, payload_start + r * 4)
                    for r in range(h)
                ]
                grid = decode_main_layer_4plus1(w, h, edges, cmds, pix)
                cleaned, rem, rec = defringe_grid(
                    w, h, grid, profile, alpha_cut=alpha_cut
                )
                if rem or rec:
                    new_edges, new_cmds, new_pix = encode_main_layer_4plus1(w, h, cleaned)
                    new_lsize = len(new_edges) + 8 + len(new_cmds) + len(new_pix)
                    # Keep orig_ulen if commands did not grow; otherwise bump safely to 64B alignment.
                    if len(new_cmds) > cmd_len:
                        new_ulen = ((orig_ulen + (len(new_cmds) - cmd_len) * 2 + 63) // 64) * 64
                    else:
                        new_ulen = orig_ulen
                    frame_buf = bytearray()
                    frame_buf.extend(struct.pack('<BBI', ft, pal_num, new_ulen))
                    frame_buf.extend(struct.pack('<HHHHII', w, h, hx, hy, new_lsize, unk))
                    frame_buf.extend(new_edges)
                    frame_buf.extend(struct.pack('<II', len(new_cmds), len(new_pix)))
                    frame_buf.extend(new_cmds)
                    frame_buf.extend(new_pix)
                    for aux in aux_chunks:
                        frame_buf.extend(aux)
                    out_frames.append(bytes(frame_buf))
                    sum_ulen += new_ulen
                    report.frames_modified += 1
                    report.pixels_removed += rem
                    report.pixels_recolored += rec
                    modified_frame = True
                    any_change = True

        if not modified_frame:
            out_frames.append(data[frame_start:frame_end])
            sum_ulen += orig_ulen

    report.frames_total = actual_frames
    if actual_frames != hdr_nframes or hdr_fcomp != (pos - SMX_HEADER_SIZE) or hdr_funcomp != sum_ulen:
        report.header_repaired = True

    if not any_change and not report.header_repaired:
        return data, report

    body = b''.join(out_frames)
    header = struct.pack(
        '<4sHHII16s',
        SMX_MAGIC,
        ver,
        actual_frames,
        len(body),
        sum_ulen,
        comment,
    )
    result = header + body
    if verify_read_back:
        ok, errs = verify_smx_bytes(result)
        report.read_back_ok = ok
        report.errors.extend(errs)
    return result, report


# ---------------------------------------------------------------------------
# Pure-Python PNG preview renderer (for visual QA)
# ---------------------------------------------------------------------------

def render_smx_frame_png(
    smx_bytes: bytes,
    palettes: dict[int, list[tuple[int, int, int]]],
    out_png: Path,
    *,
    frame_index: int = 0,
    bg: tuple[int, int, int, int] = (64, 110, 56, 255),
) -> bool:
    """Render one frame of an ``SMPX`` v2 byte stream to a PNG file (pure Python)."""
    if len(smx_bytes) < SMX_HEADER_SIZE:
        return False
    magic, ver, nframes, _, _ = struct.unpack_from('<4sHHII', smx_bytes, 0)
    if magic != SMX_MAGIC or ver != 2 or frame_index >= nframes:
        return False
    pos = SMX_HEADER_SIZE
    for fi in range(nframes):
        if pos + SMX_FRAME_HEADER_SIZE > len(smx_bytes):
            return False
        ft, pal_num, _ = struct.unpack_from('<BBI', smx_bytes, pos)
        pos += SMX_FRAME_HEADER_SIZE
        for bit in (FRAME_HAS_MAIN, FRAME_HAS_SHADOW, FRAME_HAS_OUTLINE):
            if not (ft & bit):
                continue
            w, h, hx, hy, lsize, unk = struct.unpack_from('<HHHHII', smx_bytes, pos)
            pos += SMX_LAYER_HEADER_SIZE
            if fi == frame_index and bit == FRAME_HAS_MAIN and not (ft & FRAME_8TO5):
                colors = palettes.get(pal_num)
                if not colors or w == 0 or h == 0:
                    return False
                edges = [
                    struct.unpack_from('<HH', smx_bytes, pos + r * 4)
                    for r in range(h)
                ]
                cmd_len, pix_len = struct.unpack_from('<II', smx_bytes, pos + h * 4)
                cstart = pos + h * 4 + 8
                cmds = smx_bytes[cstart: cstart + cmd_len]
                pix = smx_bytes[cstart + cmd_len: cstart + cmd_len + pix_len]
                grid = decode_main_layer_4plus1(w, h, edges, cmds, pix)
                rows: list[bytes] = []
                for y in range(h):
                    buf = bytearray()
                    for x in range(w):
                        cell = grid[y][x]
                        if cell is None:
                            buf.extend(bg)
                        elif cell[0] == OP_PLAYER:
                            r, g, b = colors[cell[1]]
                            lum = (r + g + b) // 3
                            buf.extend((lum // 4, lum // 2, min(255, lum + 80), 255))
                        else:
                            r, g, b = colors[cell[1]]
                            buf.extend((r, g, b, 255))
                    rows.append(bytes(buf))
                _write_png_rgba(out_png, w, h, rows)
                return True
            pos += lsize
    return False


def _write_png_rgba(path: Path, w: int, h: int, rgba_rows: list[bytes]) -> None:
    def chunk(tag: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(tag + payload) & 0xFFFFFFFF
        return struct.pack('>I4s', len(payload), tag) + payload + struct.pack('>I', crc)

    raw = b''.join(b'\x00' + row for row in rgba_rows)
    ihdr = struct.pack('>IIBBBBB', w, h, 8, 6, 0, 0, 0)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(
        b'\x89PNG\r\n\x1a\n'
        + chunk(b'IHDR', ihdr)
        + chunk(b'IDAT', zlib.compress(raw, 6))
        + chunk(b'IEND', b'')
    )


# ---------------------------------------------------------------------------
# Batch tree cleaning (parallel across CPU cores)
# ---------------------------------------------------------------------------

_WORKER_PROFILES: dict[int, PaletteProfile] | None = None
_WORKER_PALETTES: dict[int, list[tuple[int, int, int]]] | None = None


def _init_worker(palettes: dict[int, list[tuple[int, int, int]]]) -> None:
    global _WORKER_PROFILES, _WORKER_PALETTES
    _WORKER_PALETTES = palettes
    _WORKER_PROFILES = {
        pal_num: PaletteProfile.from_colors(colors)
        for pal_num, colors in palettes.items()
    }


def _worker_clean_one(
    task: tuple[str, str | None, float, bool, str | None],
) -> SmxCleanFileReport:
    src_str, dst_str, alpha_cut, dry_run, preview_dir_str = task
    src = Path(src_str)
    data = src.read_bytes()
    assert _WORKER_PROFILES is not None and _WORKER_PALETTES is not None
    cleaned, rep = defringe_smx_bytes(
        data,
        _WORKER_PROFILES,
        alpha_cut=alpha_cut,
        path_label=src_str,
        verify_read_back=True,
    )
    if not dry_run and dst_str is not None:
        dst = Path(dst_str)
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(cleaned)
    if preview_dir_str is not None and (rep.pixels_removed or rep.pixels_recolored):
        pdir = Path(preview_dir_str)
        stem = src.stem
        render_smx_frame_png(data, _WORKER_PALETTES, pdir / f'{stem}_before.png')
        render_smx_frame_png(cleaned, _WORKER_PALETTES, pdir / f'{stem}_after.png')
    return rep


@dataclass
class SmxCleanTreeReport:
    source: str
    output: str | None
    dry_run: bool
    alpha_cut: float
    smx_files_total: int = 0
    smx_files_modified: int = 0
    other_files_copied: int = 0
    frames_total: int = 0
    frames_modified: int = 0
    pixels_removed: int = 0
    pixels_recolored: int = 0
    headers_repaired: int = 0
    read_back_failures: int = 0
    files: list[dict] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.read_back_failures == 0

    def summary(self) -> str:
        lines = [
            f'source        : {self.source}',
            f'output        : {self.output or "(dry-run)"}',
            f'alpha_cut     : {self.alpha_cut:.2f}',
            f'SMX files     : {self.smx_files_total} scanned, '
            f'{self.smx_files_modified} modified, '
            f'{self.headers_repaired} header(s) repaired',
            f'frames        : {self.frames_total} total, {self.frames_modified} modified',
            f'pixels cleaned: {self.pixels_removed + self.pixels_recolored:,} '
            f'({self.pixels_removed:,} removed -> transparent, '
            f'{self.pixels_recolored:,} unblended -> clean palette)',
            f'other files   : {self.other_files_copied} copied',
            f'read-back     : {"OK" if self.ok else f"FAILED ({self.read_back_failures})"}',
        ]
        return '\n'.join(lines)


def clean_smx_tree(
    source: Path,
    output: Path | None = None,
    *,
    palettes_dir: Path | None = None,
    alpha_cut: float = DEFAULT_ALPHA_CUT,
    workers: int | None = None,
    dry_run: bool = False,
    force: bool = False,
    preview_dir: Path | None = None,
    preview_limit: int = 0,
    report_out: Path | None = None,
    hardlink_other: bool = False,
) -> SmxCleanTreeReport:
    """Clean all ``.smx`` files under ``source`` (file or directory).

    When ``source`` is a directory and ``dry_run`` is False, mirrors non-SMX
    files into ``output`` so ``output`` is a complete, ready-to-enable mod tree.
    Never modifies ``source`` in place (refuses if ``output == source``).
    """
    src = Path(source).resolve()
    if not src.exists():
        raise FileNotFoundError(f'source does not exist: {src}')

    dst: Path | None = None
    if not dry_run:
        if output is None:
            raise ValueError('output path is required unless --dry-run is set')
        dst = Path(output).resolve()
        if dst == src:
            raise ValueError('refusing to overwrite source in place; choose a separate output path')
        if dst.exists():
            if not force:
                raise FileExistsError(f'output already exists: {dst} (pass --force to replace)')
            if dst.is_dir():
                shutil.rmtree(dst)
            else:
                dst.unlink()

    palettes = load_palette_table(palettes_dir)
    if not palettes:
        raise ValueError('no palettes loaded from palettes directory')

    report = SmxCleanTreeReport(
        source=str(src),
        output=str(dst) if dst is not None else None,
        dry_run=dry_run,
        alpha_cut=alpha_cut,
    )

    smx_pairs: list[tuple[Path, Path | None]] = []
    other_pairs: list[tuple[Path, Path]] = []

    if src.is_file():
        smx_pairs.append((src, dst))
    else:
        for item in sorted(src.rglob('*')):
            if not item.is_file():
                continue
            rel = item.relative_to(src)
            target = (dst / rel) if dst is not None else None
            if item.suffix.lower() == '.smx':
                smx_pairs.append((item, target))
            elif target is not None:
                other_pairs.append((item, target))

    # Copy/hardlink non-SMX files first
    for sfile, dfile in other_pairs:
        dfile.parent.mkdir(parents=True, exist_ok=True)
        if hardlink_other:
            try:
                os.link(sfile, dfile)
            except OSError:
                shutil.copy2(sfile, dfile)
        else:
            shutil.copy2(sfile, dfile)
        report.other_files_copied += 1

    # Filter palettes down to only the palette numbers actually referenced by SMX files
    # so worker startup only builds LUTs for palettes that are needed.
    needed_pals: set[int] = set()
    for sfile, _ in smx_pairs:
        with sfile.open('rb') as fh:
            hdr = fh.read(SMX_HEADER_SIZE + SMX_FRAME_HEADER_SIZE)
        if len(hdr) >= SMX_HEADER_SIZE + SMX_FRAME_HEADER_SIZE and hdr[:4] == SMX_MAGIC:
            needed_pals.add(hdr[SMX_HEADER_SIZE + 1])
    active_palettes = {
        num: cols for num, cols in palettes.items() if num in needed_pals
    } or palettes

    report.smx_files_total = len(smx_pairs)
    worker_count = workers if workers is not None else max(1, min(os.cpu_count() or 1, 12))
    tasks = [
        (
            str(sfile),
            str(dfile) if dfile is not None else None,
            alpha_cut,
            dry_run,
            None,
        )
        for sfile, dfile in smx_pairs
    ]

    results: list[SmxCleanFileReport] = []
    if worker_count <= 1 or len(tasks) <= 2:
        _init_worker(active_palettes)
        for task in tasks:
            results.append(_worker_clean_one(task))
    else:
        with ProcessPoolExecutor(
            max_workers=worker_count,
            initializer=_init_worker,
            initargs=(active_palettes,),
        ) as pool:
            for rep in pool.map(_worker_clean_one, tasks, chunksize=4):
                results.append(rep)

    for rep in results:
        report.frames_total += rep.frames_total
        report.frames_modified += rep.frames_modified
        report.pixels_removed += rep.pixels_removed
        report.pixels_recolored += rep.pixels_recolored
        if rep.frames_modified:
            report.smx_files_modified += 1
        if rep.header_repaired:
            report.headers_repaired += 1
        if not rep.read_back_ok:
            report.read_back_failures += 1
        rel_label = (
            str(Path(rep.path).relative_to(src))
            if src.is_dir() else Path(rep.path).name
        )
        if rep.frames_modified or rep.header_repaired or not rep.read_back_ok:
            report.files.append({
                'file': rel_label,
                'frames_total': rep.frames_total,
                'frames_modified': rep.frames_modified,
                'pixels_removed': rep.pixels_removed,
                'pixels_recolored': rep.pixels_recolored,
                'header_repaired': rep.header_repaired,
                'read_back_ok': rep.read_back_ok,
                'errors': rep.errors,
            })

    report.files.sort(
        key=lambda e: -(e['pixels_removed'] + e['pixels_recolored'])
    )

    if preview_dir is not None and not dry_run and dst is not None:
        pdir = Path(preview_dir)
        pdir.mkdir(parents=True, exist_ok=True)
        limit = preview_limit if preview_limit > 0 else 12
        for entry in report.files[:limit]:
            rel = entry['file']
            sfile = (src / rel) if src.is_dir() else src
            dfile = (dst / rel) if src.is_dir() else dst
            stem = sfile.stem
            render_smx_frame_png(sfile.read_bytes(), active_palettes, pdir / f'{stem}_before.png')
            render_smx_frame_png(dfile.read_bytes(), active_palettes, pdir / f'{stem}_after.png')

    if report_out is not None:
        rout = Path(report_out)
        rout.parent.mkdir(parents=True, exist_ok=True)
        rout.write_text(json.dumps({
            'source': report.source,
            'output': report.output,
            'dry_run': report.dry_run,
            'alpha_cut': report.alpha_cut,
            'smx_files_total': report.smx_files_total,
            'smx_files_modified': report.smx_files_modified,
            'other_files_copied': report.other_files_copied,
            'frames_total': report.frames_total,
            'frames_modified': report.frames_modified,
            'pixels_removed': report.pixels_removed,
            'pixels_recolored': report.pixels_recolored,
            'headers_repaired': report.headers_repaired,
            'read_back_failures': report.read_back_failures,
            'files': report.files,
        }, indent=2) + '\n', encoding='utf-8')

    return report
