"""A local review page where the author decides where each entry lands.

The engine proposes a mapping from the patch lineage, but insertion and
deletion make some placements a judgement call - an entry the lineage could
only interpolate, or one with no counterpart at all. Those are exactly the
decisions the author should make: keep the ID it has, move it to a specific ID,
or leave it out.

The page is served from the standard library only. Decisions are written to
the plan file immediately, so the plan stays the single source of truth and can
be kept in the mod's repository and reviewed as a diff.
"""

from __future__ import annotations

import json
import threading
import webbrowser
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from aoe2_uplift import spaces
from aoe2_uplift.identity import describe_entry
from aoe2_uplift.plan import KEEP, DROP, Plan
from aoe2_uplift.uplift import UpliftContext, _unit_header_resolution

#: How many free target IDs to offer as move destinations per space.
FREE_ID_SAMPLE = 40


def build_state(context: UpliftContext, plan: Plan) -> dict:
    """Everything the page needs, as plain JSON-serialisable data."""
    resolved = plan.resolve(context.lineages)
    _unit_header_resolution(resolved)

    payload_spaces = []
    for name, space in spaces.SPACES.items():
        resolution = resolved[name]
        lineage = context.lineages[name]
        source_entries = context.source.entries(name)
        target_entries = context.target.entries(name)
        target_length = len(target_entries)
        overrides = plan.space(name).overrides

        claimed = {new for new in resolution.mapping.values() if new >= 0}
        free_ids = [index for index in range(target_length)
                    if index not in claimed][:FREE_ID_SAMPLE]

        rows = []
        for old_index, entry in enumerate(source_entries):
            if entry is None:
                continue
            proposed = resolution.mapping.get(old_index)
            decision = overrides.get(old_index)
            inferred = old_index in resolution.inferred
            needs_review = inferred or proposed is None or decision is not None
            if not needs_review and proposed == old_index:
                continue  # unchanged and certain: not worth a row
            rows.append({
                'old': old_index,
                'name': describe_entry(name, entry)[:70],
                'proposed': proposed,
                'inferred': inferred,
                'decision': decision,
                'needs_review': needs_review,
            })
        rows.sort(key=lambda row: (not row['needs_review'], row['old']))

        payload_spaces.append({
            'name': name,
            'label': space.label,
            'policy': resolution.policy,
            'target_length': target_length,
            'source_length': len(source_entries),
            'matched': len(lineage.matches),
            'added': lineage.added,
            'removed': lineage.removed,
            'inferred': len(resolution.inferred),
            'unmapped': sum(1 for row in rows if row['proposed'] is None),
            'pinned': len(resolution.pinned),
            'free_ids': free_ids,
            'has_keys': lineage.has_keys,
            'rows': rows,
        })
    return {'source': plan.source, 'target': plan.target,
            'spaces': payload_spaces}


def _apply_decision(plan: Plan, payload: dict) -> str | None:
    space = payload.get('space')
    if space not in spaces.SPACES:
        return f'unknown space {space!r}'
    try:
        old = int(payload.get('old'))
    except (TypeError, ValueError):
        return 'old must be an integer'
    action = payload.get('action')
    space_plan = plan.space(space)
    if action == 'auto':
        space_plan.overrides.pop(old, None)
    elif action == KEEP:
        space_plan.overrides[old] = KEEP
    elif action == DROP:
        space_plan.overrides[old] = DROP
    elif action == 'move':
        try:
            space_plan.overrides[old] = int(payload.get('value'))
        except (TypeError, ValueError):
            return 'move needs an integer value'
    else:
        return f'unknown action {action!r}'
    return None


class Handler(BaseHTTPRequestHandler):
    """Serves the review page and mutates the plan on request."""

    plan: Plan
    context: UpliftContext
    state: dict
    plan_path: Path
    lock = threading.Lock()

    def log_message(self, *args) -> None:  # keep the console readable
        pass

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def _json(self, payload: object, status: int = 200) -> None:
        self._send(status, json.dumps(payload).encode('utf-8'),
                   'application/json; charset=utf-8')

    def do_GET(self) -> None:  # noqa: N802
        route = urlparse(self.path).path
        if route in ('/', '/index.html'):
            self._send(200, page().encode('utf-8'), 'text/html; charset=utf-8')
        elif route == '/api/state':
            self._json(Handler.state)
        elif route == '/api/plan':
            self._json(Handler.plan.to_json())
        else:
            self._json({'error': 'not found'}, 404)

    def do_POST(self) -> None:  # noqa: N802
        route = urlparse(self.path).path
        length = int(self.headers.get('Content-Length') or 0)
        raw = self.rfile.read(length) if length else b'{}'
        try:
            payload = json.loads(raw or b'{}')
        except json.JSONDecodeError as error:
            self._json({'error': f'invalid JSON: {error}'}, 400)
            return
        if route not in ('/api/decision', '/api/policy'):
            self._json({'error': 'not found'}, 404)
            return

        with Handler.lock:
            if route == '/api/decision':
                error = _apply_decision(Handler.plan, payload)
            else:
                error = _apply_policy(Handler.plan, payload)
            if error:
                self._json({'error': error}, 400)
                return
            Handler.plan.save(Handler.plan_path)
            Handler.state = build_state(Handler.context, Handler.plan)
            self._json({'ok': True, 'plan': Handler.plan.to_json()})


def _apply_policy(plan: Plan, payload: dict) -> str | None:
    space = payload.get('space')
    policy = payload.get('policy')
    if space not in spaces.SPACES:
        return f'unknown space {space!r}'
    if policy not in ('follow', 'source', 'target'):
        return f'unknown policy {policy!r}'
    plan.space(space).policy = policy
    return None


@dataclass
class ReviewServer:
    context: UpliftContext
    plan: Plan
    plan_path: Path
    port: int = 8765

    def serve(self, *, open_browser: bool = True) -> None:
        Handler.plan = self.plan
        Handler.context = self.context
        Handler.plan_path = self.plan_path
        Handler.state = build_state(self.context, self.plan)
        server = ThreadingHTTPServer(('127.0.0.1', self.port), Handler)
        url = f'http://127.0.0.1:{self.port}/'
        print(f'review page: {url}')
        print(f'plan file  : {self.plan_path}')
        print('decisions are saved as you make them; ctrl-c to stop')
        if open_browser:
            threading.Timer(0.4, lambda: webbrowser.open(url)).start()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print('\nstopped')
        finally:
            server.server_close()
            self.plan.save(self.plan_path)


def page() -> str:
    """The review page markup, kept in one place for readability."""
    return '\n'.join(PAGE_LINES)


PAGE_LINES = [
    '<!doctype html>',
    '<html lang="en">',
    '<head>',
    '<meta charset="utf-8">',
    '<title>aoe2-uplift review</title>',
    '<style>',
    '  :root { color-scheme: dark; }',
    '  body { margin: 0; font: 14px/1.45 system-ui, sans-serif; background: #14161a;',
    '         color: #e8e8ea; }',
    '  header { padding: 14px 18px; background: #1c1f26;',
    '           border-bottom: 1px solid #2b2f38; position: sticky; top: 0; z-index: 2; }',
    '  h1 { font-size: 15px; margin: 0 0 4px; font-weight: 600; }',
    '  .muted { color: #98a0ad; }',
    '  nav { display: flex; gap: 6px; flex-wrap: wrap; padding: 10px 18px 0; }',
    '  nav button { background: #232733; border: 1px solid #333a48; color: #cfd4dd;',
    '               padding: 5px 10px; border-radius: 6px; cursor: pointer; }',
    '  nav button.on { background: #2f6feb; border-color: #2f6feb; color: #fff; }',
    '  main { padding: 14px 18px 60px; }',
    '  table { border-collapse: collapse; width: 100%; }',
    '  th, td { text-align: left; padding: 4px 8px; border-bottom: 1px solid #23262e; }',
    '  th { position: sticky; top: 0; background: #14161a; font-weight: 600;',
    '       color: #98a0ad; }',
    '  tr.inferred td:first-child { box-shadow: inset 3px 0 0 #d0a12a; }',
    '  tr.unmapped td:first-child { box-shadow: inset 3px 0 0 #e05561; }',
    '  tr.pinned td:first-child { box-shadow: inset 3px 0 0 #3bb273; }',
    '  code { color: #9ecbff; }',
    '  input[type=number] { width: 84px; background: #1c1f26; color: #e8e8ea;',
    '                       border: 1px solid #333a48; border-radius: 4px;',
    '                       padding: 2px 4px; }',
    '  .act { background: #232733; border: 1px solid #333a48; color: #cfd4dd;',
    '         border-radius: 4px; padding: 2px 7px; cursor: pointer; }',
    '  .act.k { border-color: #3bb273; }',
    '  .bar { display: flex; gap: 14px; align-items: center; flex-wrap: wrap;',
    '         margin: 8px 0 10px; }',
    '  .stat { background: #1c1f26; border: 1px solid #2b2f38; border-radius: 6px;',
    '          padding: 4px 9px; }',
    '  .pill { font-size: 12px; padding: 1px 6px; border-radius: 999px;',
    '          background: #232733; border: 1px solid #333a48; }',
    '</style>',
    '</head>',
    '<body>',
    '<header>',
    '  <h1>Uplift review</h1>',
    '  <div class="muted" id="ctx"></div>',
    '</header>',
    '<nav id="tabs"></nav>',
    '<main>',
    '  <div class="bar" id="policybar"></div>',
    '  <div class="bar">',
    '    <label><input type="checkbox" id="only-review" checked> needs review only</label>',
    '    <label>search <input id="search" placeholder="name or id"></label>',
    '    <span class="muted" id="count"></span>',
    '    <a class="muted" href="/api/plan" download="uplift-plan.json">download plan</a>',
    '  </div>',
    '  <div id="tablewrap"></div>',
    '</main>',
    '<script>',
    'let state = null, active = null;',
    'const el = (id) => document.getElementById(id);',
    '',
    'async function post(url, body) {',
    '  const res = await fetch(url, {method: "POST",',
    '    headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)});',
    '  if (!res.ok) { alert((await res.json()).error || res.statusText); return false; }',
    '  return true;',
    '}',
    '',
    'function findRow(space, old) {',
    '  return state.spaces.find(s => s.name === space).rows.find(r => r.old === old);',
    '}',
    '',
    'async function decide(space, old, action, value) {',
    '  if (!await post("/api/decision", {space, old, action, value})) return;',
    '  const row = findRow(space, old);',
    '  if (action === "auto") delete row.decision;',
    '  else if (action === "move") row.decision = value;',
    '  else row.decision = action;',
    '  render();',
    '}',
    '',
    'async function setPolicy(space, policy) {',
    '  if (!await post("/api/policy", {space, policy})) return;',
    '  state.spaces.find(s => s.name === space).policy = policy;',
    '  render();',
    '}',
    '',
    'function escapeHtml(text) {',
    '  return text.replace(/[&<>"]/g,',
    '    c => ({"&":"&amp;","<":"&lt;",">":"&gt;","\\"":"&quot;"}[c]));',
    '}',
    '',
    'function rowHTML(r) {',
    '  const cls = r.decision === "keep" ? "pinned"',
    '            : r.decision === "drop" ? "unmapped"',
    '            : r.proposed === null ? "unmapped"',
    '            : r.inferred ? "inferred" : "";',
    '  const decision = r.decision === undefined ? "<span class=\\"muted\\">auto</span>"',
    '                 : "<code>" + r.decision + "</code>";',
    '  const proposed = r.proposed === null ? "<span class=\\"muted\\">none</span>"',
    '                 : r.proposed + (r.inferred ? " <span class=\\"muted\\">inferred</span>" : "");',
    '  return "<tr class=\\"" + cls + "\\">"',
    '    + "<td>" + r.old + "</td>"',
    '    + "<td>" + escapeHtml(r.name) + "</td>"',
    '    + "<td>" + proposed + "</td>"',
    '    + "<td>" + decision + "</td>"',
    '    + "<td>"',
    '    + "<button class=\\"act k\\" onclick=\\"decide(active," + r.old + ",\'keep\')\\">keep id</button> "',
    '    + "<button class=\\"act\\" onclick=\\"decide(active," + r.old + ",\'drop\')\\">drop</button> "',
    '    + "<input type=number id=\\"mv" + r.old + "\\" placeholder=\\"move to\\"> "',
    '    + "<button class=\\"act\\" onclick=\\"moveTo(" + r.old + ")\\">move</button> "',
    '    + "<button class=\\"act\\" onclick=\\"decide(active," + r.old + ",\'auto\')\\">auto</button>"',
    '    + "</td></tr>";',
    '}',
    '',
    'function moveTo(old) {',
    '  const value = parseInt(document.getElementById("mv" + old).value, 10);',
    '  if (Number.isNaN(value)) { alert("enter a target id first"); return; }',
    '  decide(active, old, "move", value);',
    '}',
    '',
    'function render() {',
    '  const space = state.spaces.find(s => s.name === active);',
    '  el("ctx").textContent = "source " + state.source + "  ->  target " + state.target;',
    '  el("tabs").innerHTML = state.spaces.map(s =>',
    '    "<button class=\\"" + (s.name === active ? "on" : "") + "\\" onclick=\\"select_(\'" + s.name + "\')\\">"',
    '    + s.label + " <span class=\\"muted\\">"',
    '    + s.rows.filter(r => r.needs_review).length + "</span></button>").join("");',
    '  el("policybar").innerHTML = "<span class=\\"stat\\">policy</span>"',
    '    + ["follow", "source", "target"].map(p =>',
    '        "<button class=\\"act " + (space.policy === p ? "k" : "") + "\\" onclick=\\"setPolicy(\'"',
    '        + space.name + "\',\'" + p + "\')\\">" + p + "</button>").join("")',
    '    + pill("target ids", space.target_length)',
    '    + pill("mod ids", space.source_length)',
    '    + pill("matched", space.matched)',
    '    + pill("added", space.added)',
    '    + pill("removed", space.removed)',
    '    + pill("inferred", space.inferred)',
    '    + pill("unmapped", space.unmapped)',
    '    + (space.has_keys ? "" : pill("no identity key in this space", ""));',
    '  const onlyReview = el("only-review").checked;',
    '  const needle = el("search").value.trim().toLowerCase();',
    '  let rows = space.rows.filter(r => !onlyReview || r.needs_review);',
    '  if (needle) rows = rows.filter(r => r.name.toLowerCase().includes(needle)',
    '    || String(r.old) === needle || String(r.proposed) === needle);',
    '  const shown = rows.slice(0, 600);',
    '  el("count").textContent = shown.length + " of " + rows.length + " rows shown";',
    '  el("tablewrap").innerHTML = "<table><thead><tr><th>id</th><th>entry</th>"',
    '    + "<th>proposed</th><th>decision</th><th></th></tr></thead><tbody>"',
    '    + shown.map(rowHTML).join("") + "</tbody></table>"',
    '    + (space.free_ids.length',
    '       ? "<p class=\\"muted\\">free target ids: "',
    '         + space.free_ids.map(i => "<code>" + i + "</code>").join(" ") + "</p>"',
    '       : "");',
    '}',
    '',
    'function pill(label, value) {',
    '  return "<span class=\\"pill\\">" + label + " " + value + "</span>";',
    '}',
    '',
    'function select_(name) { active = name; render(); }',
    '',
    'el("only-review").addEventListener("change", render);',
    'el("search").addEventListener("input", render);',
    '',
    'fetch("/api/state").then(r => r.json()).then(data => {',
    '  state = data;',
    '  const first = state.spaces.find(s => s.rows.some(r => r.needs_review));',
    '  active = first ? first.name : state.spaces[0].name;',
    '  render();',
    '});',
    '</script>',
    '</body>',
    '</html>',
]
