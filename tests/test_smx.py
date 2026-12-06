"""Tests for AoE2:DE SMX (SMPX v2) codec and chroma-key magenta defringing."""

from __future__ import annotations

import json
import struct
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

from aoe2_uplift import cli, smx  # noqa: E402


def _make_test_palette() -> list[tuple[int, int, int]]:
    """Build a small 1024-entry synthetic palette with clean, magenta, rose, and red colors."""
    colors = [(10, 10, 10)] * 1024
    colors[1] = (120, 90, 50)      # clean wood brown
    colors[2] = (90, 65, 35)       # dark wood brown
    colors[3] = (40, 130, 40)      # green foliage
    colors[4] = (140, 140, 140)    # neutral stone grey
    colors[5] = (149, 1, 30)       # deep crimson red (MUST NOT be treated as rose fringe)
    colors[121] = (213, 136, 156)  # rose fringe (warm wood slightly blended with #FF00FF)
    colors[349] = (218, 11, 218)   # neon magenta halo (mostly key)
    colors[358] = (191, 12, 184)   # neon magenta
    colors[788] = (100, 18, 81)    # dark magenta (wood/stone blended ~60% fg + 40% #FF00FF)
    colors[792] = (83, 10, 70)     # dark purple (e.g. flower petal OR dark edge bleed)
    colors[900] = (200, 180, 150)  # section 3 clean highlight
    return colors


def _build_smx(
    frames: list[tuple[int, int, int, list[list[tuple[int, int] | None]]]],
    *,
    header_nframes: int | None = None,
    corrupt_sizes: bool = False,
) -> bytes:
    """Build a valid (or intentionally header-truncated) SMPX v2 byte stream."""
    chunks: list[bytes] = []
    sum_ulen = 0
    for pal_num, w, h, grid in frames:
        edges, cmds, pix = smx.encode_main_layer_4plus1(w, h, grid)
        lsize = len(edges) + 8 + len(cmds) + len(pix)
        ulen = ((h * 8 + len(cmds) + 256 + 63) // 64) * 64
        sum_ulen += ulen
        frame = bytearray()
        frame.extend(struct.pack('<BBI', smx.FRAME_HAS_MAIN, pal_num, ulen))
        frame.extend(struct.pack('<HHHHII', w, h, w // 2, h // 2, lsize, 0))
        frame.extend(edges)
        frame.extend(struct.pack('<II', len(cmds), len(pix)))
        frame.extend(cmds)
        frame.extend(pix)
        chunks.append(bytes(frame))
    body = b''.join(chunks)
    nf = len(frames) if header_nframes is None else header_nframes
    fcomp = 0 if corrupt_sizes else len(body)
    funcomp = 0 if corrupt_sizes else sum_ulen
    hdr = struct.pack('<4sHHII16s', smx.SMX_MAGIC, 2, nf, fcomp, funcomp, b'\x00' * 16)
    return hdr + body


class SmxCodecAndDefringeTest(unittest.TestCase):
    def setUp(self) -> None:
        self.colors = _make_test_palette()
        self.profile = smx.PaletteProfile.from_colors(self.colors)

    def test_4plus1_round_trip_handles_long_runs_empty_rows_and_playercolor(self):
        w, h = 140, 5
        grid: list[list[tuple[int, int] | None]] = [[None] * w for _ in range(h)]
        # Row 0: empty
        # Row 1: 75px normal run (>64 forces split into 64+11) + 70px skip + 3px playercolor
        for x in range(2, 77):
            grid[1][x] = (smx.OP_DRAW, 900 if x % 2 == 0 else 1)
        for x in range(135, 138):
            grid[1][x] = (smx.OP_PLAYER, 349)
        # Row 3: single pixel (drawn % 4 != 0 padding check)
        grid[3][10] = (smx.OP_DRAW, 4)

        raw = _build_smx([(28, w, h, grid)])
        ok, errs = smx.verify_smx_bytes(raw)
        self.assertTrue(ok, errs)

        edges_start = 32 + 6 + 16
        edges = [struct.unpack_from('<HH', raw, edges_start + r * 4) for r in range(h)]
        cmd_len, pix_len = struct.unpack_from('<II', raw, edges_start + h * 4)
        cstart = edges_start + h * 4 + 8
        decoded = smx.decode_main_layer_4plus1(
            w, h, edges, raw[cstart:cstart + cmd_len],
            raw[cstart + cmd_len:cstart + cmd_len + pix_len],
        )
        self.assertEqual(decoded, grid)

    def test_defringe_removes_outer_halo_unblends_edge_and_preserves_flowers_red_and_pc(self):
        # 12x12 sprite:
        # - Border neon magenta halo (349) -> removed (None)
        # - Border dark magenta (788) next to brown wood (1) -> unblended to clean wood (not magenta)
        # - Interior purple flower (792) surrounded by green foliage (3) -> preserved untouched
        # - Border deep red (5) -> preserved untouched
        # - Playercolor (op=2, idx=349) -> preserved untouched
        w, h = 12, 12
        grid: list[list[tuple[int, int] | None]] = [[None] * w for _ in range(h)]

        # Solid wood block on rows 2..5, cols 3..6
        for y in range(2, 6):
            for x in range(3, 7):
                grid[y][x] = (smx.OP_DRAW, 1)
        # Outer neon halo on left of wood block (col 2, row 3)
        grid[3][2] = (smx.OP_DRAW, 349)
        # Dark-blended wood edge touching transparent (col 7, row 3)
        grid[3][7] = (smx.OP_DRAW, 788)
        # Deep red pixel on border (col 7, row 4)
        grid[4][7] = (smx.OP_DRAW, 5)
        # Playercolor pixel on border using magenta index 349 (col 7, row 5)
        grid[5][7] = (smx.OP_PLAYER, 349)

        # Green foliage patch on rows 7..11, cols 3..7 with purple flower at (5, 9)
        for y in range(7, 12):
            for x in range(3, 8):
                grid[y][x] = (smx.OP_DRAW, 3)
        grid[9][5] = (smx.OP_DRAW, 792)

        cleaned, rem, rec = smx.defringe_grid(w, h, grid, self.profile, alpha_cut=0.50)

        self.assertIsNone(cleaned[3][2], 'bright neon magenta halo must become transparent')
        self.assertIsNotNone(cleaned[3][7], 'high-alpha dark blended edge must be unblended, not deleted')
        self.assertEqual(cleaned[3][7][0], smx.OP_DRAW)
        self.assertNotIn(cleaned[3][7][1], self.profile.all_magenta_indices)
        self.assertEqual(cleaned[9][5], (smx.OP_DRAW, 792), 'interior purple flower must stay untouched')
        self.assertEqual(cleaned[4][7], (smx.OP_DRAW, 5), 'border deep red must stay untouched')
        self.assertEqual(cleaned[5][7], (smx.OP_PLAYER, 349), 'playercolor pixel must stay untouched')
        self.assertEqual(rem, 1)
        self.assertEqual(rec, 1)

    def test_clean_smx_repairs_truncated_header_and_passes_untouched_frames_verbatim(self):
        # Frame 0: clean, no magenta
        clean_grid = [[(smx.OP_DRAW, 4) for _ in range(4)] for _ in range(4)]
        # Frame 1: has outer magenta pixel
        dirty_grid = [[None] * 4 for _ in range(4)]
        dirty_grid[1][1] = (smx.OP_DRAW, 4)
        dirty_grid[1][2] = (smx.OP_DRAW, 349)

        raw = _build_smx(
            [(28, 4, 4, clean_grid), (28, 4, 4, dirty_grid)],
            header_nframes=10,
            corrupt_sizes=True,
        )
        cleaned, rep = smx.defringe_smx_bytes(raw, {28: self.profile})
        self.assertTrue(rep.read_back_ok, rep.errors)
        self.assertTrue(rep.header_repaired)
        self.assertEqual(rep.frames_total, 2)
        self.assertEqual(rep.frames_modified, 1)
        self.assertEqual(rep.pixels_removed, 1)

        magic, ver, nf, fcomp, funcomp = struct.unpack_from('<4sHHII', cleaned, 0)
        self.assertEqual((magic, ver, nf, fcomp), (smx.SMX_MAGIC, 2, 2, len(cleaned) - 32))
        self.assertGreater(funcomp, 0)

    def test_cli_clean_smx_directory_and_preview_generation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pal_dir = root / 'palettes'
            pal_dir.mkdir()
            (pal_dir / 'palettes.conf').write_text('28,b_scen.pal\n', encoding='utf-8')
            pal_lines = ['JASC-PAL', '0100', str(len(self.colors))]
            pal_lines.extend(f'{r} {g} {b}' for r, g, b in self.colors)
            (pal_dir / 'b_scen.pal').write_text('\n'.join(pal_lines) + '\n', encoding='utf-8')

            src = root / 'src_mod'
            (src / 'resources' / '_common' / 'drs' / 'graphics').mkdir(parents=True)
            (src / 'info.json').write_text('{"Title": "Test"}\n', encoding='utf-8')
            dirty_grid = [[None] * 6 for _ in range(6)]
            for y in range(2, 5):
                for x in range(2, 5):
                    dirty_grid[y][x] = (smx.OP_DRAW, 1)
            dirty_grid[2][1] = (smx.OP_DRAW, 349)
            (src / 'resources' / '_common' / 'drs' / 'graphics' / 'unit_x1.smx').write_bytes(
                _build_smx([(28, 6, 6, dirty_grid)])
            )

            out = root / 'out_mod'
            prev = root / 'previews'
            rep_path = root / 'report.json'
            rc = cli.main([
                'clean-smx', str(src), '-o', str(out),
                '--palettes', str(pal_dir),
                '--workers', '1',
                '--preview-dir', str(prev),
                '--report-out', str(rep_path),
            ])
            self.assertEqual(rc, 0)
            self.assertTrue((out / 'info.json').is_file())
            self.assertTrue((prev / 'unit_x1_before.png').is_file())
            self.assertTrue((prev / 'unit_x1_after.png').is_file())
            rep_data = json.loads(rep_path.read_text(encoding='utf-8'))
            self.assertEqual(rep_data['smx_files_total'], 1)
            self.assertEqual(rep_data['smx_files_modified'], 1)
            self.assertEqual(rep_data['pixels_removed'], 1)
            self.assertEqual(rep_data['read_back_failures'], 0)


if __name__ == '__main__':
    raise unittest.main(verbosity=2)
