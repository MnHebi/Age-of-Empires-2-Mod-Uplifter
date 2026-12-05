# Release requirements and certification gates

This document defines the evidence needed before calling a generated uplift **release-ready**. Passing a parser/read-back check is a structural milestone, not certification. Apply every gate affected by the change; a complete DAT/GFX uplift requires all applicable gates below. Do not silently waive gates because they are expensive or the agent cannot launch the game.

## 1. Candidate discipline

Use a **new output directory** with frozen, hashed pristine inputs and a recorded target game version. Preserve installed and earlier released mods. Regenerate from transformation code; do not hand-patch the generated DAT/companion merely to satisfy checks. Record deterministic-rebuild result, output hashes, mod manifest/load-order assumptions, and the precise source commit/dirty state.

Before testing, create an **applicability matrix** showing which gates apply and why. An unapplied gate is `N/A` with justification, not a silent omission. A gate requiring game observation that has not happened is `PENDING RUNTIME`, not `PASS`.

## 2. Automated gates

| Gate | Requirement | Evidence of PASS |
| --- | --- | --- |
| A — RaW ownership | Every intentionally retained RaW-owned record, nested reference, mod-specific bonus and resource behavior survives, unless covered by an approved translation/retirement. | Complete source→output semantic identity manifest; zero unexplained losses, misplacements, or behavior-changing differences. |
| B — Retained game ownership | Every retained current-game reference still resolves to its intended identity/behavior, or is explicitly translated/retired. | Complete retained-game dependency audit; zero silent foreign-slot resolutions, including valid in-range civ/graphic/unit/effect IDs. |
| C — Cross-layer chains | Traverse civ→tech/effect, unit→graphics/tasks/death/upgrade/projectile, effect→resources/targets, GUI→assets, and relevant external consumers end to end. | Machine-readable chain results and documented intentional exceptions; zero unexplained mismatches. |
| D — Structural integrity | No new unresolved, out-of-range, invalid type/namespace, missing asset, malformed sidecar, or serializer-introduced references. | Read-back and model validation against declared baseline, plus artifact/file existence checks. Preexisting anomalies listed separately, never silently accepted as new defects. |
| E — Resource and automatic-tech semantics | Preserve intended resource producers, counters and payouts; no foreign tech becomes newly global or otherwise automatically reachable by playable RaW civs. | Producer/consumer cross-namespace audit, tech-scope/reachability report and named regression tests, including resource-291 gold failure class. |
| F — Terrain and placement | Every migrated relevant unit has semantically correct terrain-restriction/passability/buildability behavior; RMS objects retain compatible placement context. | Full affected-unit restriction comparison and RMS object/terrain availability matrix. No unexplained same-ID/different-behavior references. |
| G — Legacy and external consumers | Moved IDs used by supported RMS, sidecars, GUI, unit lines or scenario/campaign content are migrated/preserved with one plan. | External reference inventory with zero silently stranded references; unsupported/unmigratable assets declared explicitly. |
| H — GFX/GUI integration | Complete resolved unit graphic/sound chains; valid texture paths, formats, atlases/material references and intended overlays. | Asset existence and semantic-reference checks; no missing or accidentally repurposed graphic/texture dependencies. |
| I — Reproducibility and coverage | The repaired *pipeline* generates the candidate reproducibly and has regression tests for confirmed failure classes. | Input/output hashes, deterministic-build check or documented metadata-only variance, test summary and change manifest. |

A passing gate must say **what was compared**. “All IDs exist” counts only for Gate D; it cannot stand in for A, B, C or F. Where field semantics are not modeled, require documented source evidence or a focused behavioral check; do not silently equate unparsed fields with unchanged behavior.

### Required named regression classes

Maintain assertions for these **general classes**, not just the historical record IDs:

- **Foreign technology neutralisation:** detect any unintended source-specific→global transition (e.g., `Tech.civ=-1`) and prove neutralised bonus techs cannot affect playable civs, even when zero-cost/location-less/repeatable. Regression fixture includes the foreign razing-bounty resource-291 → RaW Town Center gold payout collision. Gaia retirement must be tested for actual unreachability rather than assumed universally safe.
- **Retained record/target collision:** compare every *retained* game record's resolved target after repurposed slots; equality of the record's own bytes is not proof.
- **Terrain table replacement:** inspect actual terrain restriction vectors for all affected units. Same numeric ID with differing behavior fails without approved translation.
- **Ordinary RMS object inheritance:** identify target-game-owned copies versus intentional RaW overrides; verify full destination-compatible records and terrain placement, including berries/fruit bushes, sheep/goats/other herdables, boars/deer/huntables and supporting scenery.
- **External ID migration:** scenarios/RMS/sidecars with moved IDs must either be translated or called out as not yet compatible.
- **GFX and GUI paths:** nested graphics preserve identity and all referenced textures actually exist in the deployed format; include a regression for `.png`/`.dds` mismatches.
- **Documented field relocation:** confirm legitimate 7.8→8.9 format moves (such as hotkeys) against the *actual target format*; a reported field mismatch must not conceal a real behavior change.

Do not mechanically enforce “no new gold task rows” or “all game objects must be bit-identical to vanilla.” RaW has intentional mechanics. The gate protects **correct ownership, interpretation, and reachability**, not arbitrary absence of functionality.

## 3. Focused runtime gates

Static checks do not prove game behavior. For a full DAT/GFX uplift, use a representative controlled set and record game version, enabled mods/load order, map/settings/civs and observed outcome. If the agent cannot run the game, provide a **brief exact manual test contract** and leave release certification pending the results.

| Runtime surface | Required observable outcome |
| --- | --- |
| Standard random-map food placement | On at least two suitable random maps, verify actual spawned (not merely graphically visible) berries/fruit bushes, herdables and huntables/boars using reveal/editor inspection where practical. Confirm correct graphics, availability and terrain placement; do not infer from record lookup. |
| Economy, immediate and idle | With representative different RaW civilizations in controlled idle starts, food/wood/stone/gold behave as intended, with **no spontaneous runaway gold**. Observe resource **pattern and onset**, not only whether “something increases.” |
| Intended RaW resource interactions | Verify features intentionally using overlapping counters still work when their actual activation conditions occur; neutralisation must not silently delete a legitimate civ bonus. |
| Units and graphics | Exercise representative ordinary game-owned and RaW-specific units/scenery; verify spawning, graphics, death/upgrade/projectile chains and basic intended behavior. |
| Research/civ scope | Check selected civ bonuses, automatic effects and availability; unintended foreign patch technologies must not be granted globally. |
| External content | Start at least one known formerly working supported campaign/scenario (including Julius Caesar if declared supported); verify starting objects and no immediate crashes or unit identity drift. |
| GUI companion | Check campaign-selection graphics and relevant custom UI resources in the **actual installed** mod combination, not just a separately built companion. |

Use targeted runtime tests for small changes, but never label a **complete uplift release** certified without the representative set above or an explicit, approved narrowing of supported behavior. Report real observations; static equivalence is not a substitute for the game.

## 4. Status and exceptions

Every gate must have one status: `PASS`, `FAIL`, `N/A`, or `PENDING RUNTIME`, with evidence location and scope. Any observed critical regression (e.g., gold overflow, absent RMS food, scenario startup crash, broken GUI assets) blocks a general “fixed/release-ready” claim, even when unrelated tests pass.

For each **approved intentional divergence**, record owner/affected IDs plus semantic identities, why the change is necessary, actual expected behavior, its risk, who accepted it and the regression test protecting it. Avoid bulk “expected differences” waivers whose member records have not been inspected.

A candidate with unresolved dependencies may be shared as a **diagnostic or explicitly limited preview** if the user requests it, with unsupported behavior conspicuously stated. It is not a certified release.

## 5. Report template

Produce a concise `REGENERATION_REPORT.md` and `RELEASE_VALIDATION.md` (or equivalent existing project report format) containing:

1. Inputs: version/hash, source ownership, git state, packaging and load order.
2. Generated artifacts: paths, hashes, reproducibility result, previous-artifact preservation.
3. Transformations: owned/inherited/translated/retired counts; identity manifest and reviewed exceptions.
4. Gate table A–I: status, check command/script, coverage, failures, evidence path.
5. Runtime matrix: who ran each check, exact environment, observations, and pending items.
6. Residual risks and release decision **without claiming tests not actually performed**.

Add a named regression gate whenever a failure uncovers a previously untested semantic class. Keep investigation reports and old audits as historical artifacts; clearly record later findings that supersede their conclusions.
