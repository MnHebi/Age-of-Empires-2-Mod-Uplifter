"""Exercise the review page backend: state, page markup, and a decision round-trip."""

import json
import sys
import threading
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from aoe2_uplift import paths as _paths  # noqa: E402

import aoe2_uplift  # noqa: E402,F401
from aoe2_uplift import review  # noqa: E402
from aoe2_uplift.uplift import UpliftContext  # noqa: E402

SOURCE = (_paths.local_mods_dir() / 'RaW data fix' / 'resources' / '_common' / 'dat')
TARGET = _paths.game_dat_dir()
TARGET = _paths.game_dat_dir()


def main() -> int:
    context = UpliftContext.create(SOURCE, TARGET)
    plan = context.proposed_plan()
    plan_path = ROOT / 'data' / 'out' / 'review-plan.json'
    plan_path.parent.mkdir(parents=True, exist_ok=True)

    state = review.build_state(context, plan)
    print('spaces in state:')
    for space in state['spaces']:
        print(f"  {space['name']:<18} rows={len(space['rows']):<6} "
              f"needs_review="
              f"{sum(1 for r in space['rows'] if r['needs_review']):<6} "
              f"proposed_new_ids={len(space['free_ids'])}")

    review.Handler.plan = plan
    review.Handler.context = context
    review.Handler.plan_path = plan_path
    review.Handler.state = state
    server = review.ThreadingHTTPServer(('127.0.0.1', 8791), review.Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    base = 'http://127.0.0.1:8791'
    html = urllib.request.urlopen(f'{base}/', timeout=10).read().decode()
    print(f'\npage bytes={len(html)} has_table={"<table>" in html} '
          f'has_tabs={"tabs" in html} has_decide={"decide(" in html}')

    fetched = json.loads(urllib.request.urlopen(f'{base}/api/state',
                                                timeout=10).read())
    print(f'api/state spaces={len(fetched["spaces"])}')

    body = json.dumps({'space': 'unit', 'old': 4, 'action': 'keep'}).encode()
    request = urllib.request.Request(f'{base}/api/decision', data=body,
                                     headers={'Content-Type': 'application/json'})
    print('decision response:', json.loads(
        urllib.request.urlopen(request, timeout=10).read())['ok'])

    body = json.dumps({'space': 'unit', 'old': 5, 'action': 'move',
                       'value': 2749}).encode()
    request = urllib.request.Request(f'{base}/api/decision', data=body,
                                     headers={'Content-Type': 'application/json'})
    urllib.request.urlopen(request, timeout=10).read()

    saved = json.loads(plan_path.read_text(encoding='utf-8'))
    print('plan file unit overrides:',
          saved['spaces']['unit']['overrides'])

    server.shutdown()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
