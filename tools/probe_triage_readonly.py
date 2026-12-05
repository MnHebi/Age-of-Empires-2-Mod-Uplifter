"""Prove a triage run wrote nothing into its candidates.

The constraint the triage runner is built around is that it never writes into a
candidate mod. This probe checks it the only way that settles the question:
fingerprint every file in each candidate (relative path, size, mtime) before the
run, fingerprint them again after, and compare. It also reports the newest
modification time inside each candidate, so a file touched by anything else in
the meantime would show up even if the fingerprint matched.

Usage:
    py -3.12 tools/probe_triage_readonly.py <candidate> [<candidate> ...]
    py -3.12 tools/probe_triage_readonly.py <candidate> -- --bases-from <dir>

Everything after `--` is passed to the triage runner unchanged.
"""

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

import aoe2_uplift  # noqa: E402,F401
from aoe2_uplift import triage  # noqa: E402


def fingerprint(root: Path) -> dict[str, tuple[int, int]]:
    out: dict[str, tuple[int, int]] = {}
    for path in sorted(root.rglob('*')):
        if path.is_file():
            stat = path.stat()
            out[str(path.relative_to(root)).replace('\\', '/')] = (
                stat.st_size, stat.st_mtime_ns)
    return out


def newest(root: Path) -> tuple[str, float]:
    best = ('', 0.0)
    for path in root.rglob('*'):
        if path.is_file():
            stamp = path.stat().st_mtime
            if stamp > best[1]:
                best = (str(path.relative_to(root)), stamp)
    return best


def main() -> int:
    if '--' in sys.argv:
        cut = sys.argv.index('--')
        candidates = [Path(item) for item in sys.argv[1:cut]]
        extra = sys.argv[cut + 1:]
    else:
        candidates = [Path(item) for item in sys.argv[1:]]
        extra = []
    if not candidates:
        print(__doc__)
        return 2

    before = {str(path): fingerprint(path) for path in candidates}
    started = time.time()
    arguments = [str(path) for path in candidates]
    code = triage.main(arguments + ['--quiet', '--no-table'] + extra)
    elapsed = time.time() - started

    problems = 0
    for path in candidates:
        after = fingerprint(path)
        original = before[str(path)]
        added = sorted(set(after) - set(original))
        removed = sorted(set(original) - set(after))
        changed = sorted(name for name in set(after) & set(original)
                         if after[name] != original[name])
        name, stamp = newest(path)
        print(f'{path}')
        print(f'    {len(after)} files; added {len(added)} removed '
              f'{len(removed)} changed {len(changed)}')
        for label, items in (('added', added), ('removed', removed),
                             ('changed', changed)):
            for item in items[:8]:
                print(f'      {label}: {item}')
        print(f'    newest file inside: {name} '
              f'({time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(stamp))}, '
              f'{time.time() - stamp:.0f}s before now)')
        problems += bool(added or removed or changed)
    print()
    print(f'triage exited {code} after {elapsed:.1f}s; '
          f'{len(candidates)} candidates checked; '
          + ('UNCHANGED, nothing was written' if not problems
             else 'A CANDIDATE CHANGED - triage is not read only'))
    return 1 if problems else 0


if __name__ == '__main__':
    raise SystemExit(main())
