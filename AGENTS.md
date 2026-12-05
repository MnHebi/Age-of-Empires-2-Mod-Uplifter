# Repository instructions — Age of Empires II Modding Tools

These instructions apply to every coding agent working in this repository, irrespective of model or harness. The goal is to produce reproducible, behavior-preserving mod uplifts **without restricting the agent's choice of implementation**. Follow higher-priority user instructions for the current task; surface any conflict with the invariants rather than quietly relaxing them.

## Six non-negotiable rules

1. **An ID is not an identity.** An existing, in-range reference is only structurally valid. Establish what it resolves to in its *source* and *destination* namespaces, and prove that the result is semantically intended. Names alone are insufficient when ambiguous.
2. **Changing a table invalidates its consumers.** When a table is replaced, expanded, reordered, or inherited from a different game version, revalidate *all* relevant references into it, including unchanged numbers, retained game records, sidecars, RMS/scenarios, and graphics. Validate behavior where identity is not enough.
3. **Never guess at sentinel or version-dependent semantics.** Verify `-1`, `0`, missing research locations, resource IDs, effect command arguments, task types, terrain restriction indices, and cross-version field relocations before using them. A “disabled” transformation that actually makes a bonus global is a correctness failure.
4. **Maintain provenance and intended behavior.** Explicitly distinguish mod-owned, game-owned, inherited-but-modified, newly generated, and external data. Retained modern-game records and intentional Rome at War behavior both deserve protection. Do not silently sacrifice one to preserve the other.
5. **Report evidence at its real strength.** Separate measured facts, verified equivalence, causal reproduction, inference, and untested hypotheses. State exactly what a validator compared; never describe an ID/name check as a whole-record or behavioral audit.
6. **Finish with gates, not confidence.** Fix the transformation, regenerate from frozen clean inputs, run appropriate automated semantic checks, and perform or explicitly request required runtime checks. A passing parser, read-back, or test suite is not a claim that random-map placement or gameplay works.

## Read the relevant contract before working

| Task | Required reading |
| --- | --- |
| Any DAT/GFX/ID/layout change | `docs/engineering/INVARIANTS.md` and `docs/engineering/UPLIFT_CONTRACT.md` |
| Investigating a bug or preparing a diagnostic | `docs/engineering/INVESTIGATION_PROTOCOL.md`; consult relevant invariants |
| Regeneration, release candidate, or claims of completion | `docs/engineering/RELEASE_REQUIREMENTS.md` and applicable sections above |

When working across boundaries, read all relevant documents. Existing audits in `data/audit/` are historical evidence, **not self-updating proof**; remeasure changed artifacts. The known-good human rebuild is a behavioral comparison, not automatically the specification for every intentional RaW feature.

## Daily working rules

- Preserve reference sources and installed/released mods. Do not modify or overwrite them while investigating; use isolated output directories and record input hashes for migrations/diagnostics.
- Keep tasks economical: inspect the affected code/data and run focused tests during implementation. Reserve full audits/suites for an integrated candidate or changes that truly require them. Never save tokens by dropping necessary coverage.
- For a read-only task, write no project changes unless the user has authorized new analysis artifacts. For implementation, describe the intended behavior and evidence before any destructive or broad transformation.
- Prefer machine-readable change/exception manifests to unverifiable prose. An exception requires owner, source/destination identity, justification, and an appropriate test.
- Never paper over an unresolved reference with clamping, arbitrary `-1`, or a convenient substitute. If a valid translation cannot be established, stop that path and report the exact blocker.
- A diagnostic build is **not announced by version/name** until the build exists in the stated location, passes relevant static/read-back checks, and has a documented change set. A game crash does not answer an unrelated gameplay experiment.
- Do not assert a runtime check was performed unless it was actually run. Provide an exact user-run checklist when automated gameplay testing is unavailable.
- When discovering a new failure class, add a regression gate for the general class. Agents may propose improvements to procedures; do **not** silently weaken invariants or release criteria to obtain a passing result.
- Follow YAGNI principles. Prefer the simplest clear, robust, and verifiable solution that satisfies the current requirement. Do not optimize for minimum line count: avoid speculative abstractions and complexity, but favor readable code and explicit intermediate steps when they improve correctness, debugging, or validation.
- For trivial, self-contained shell operations, prefer a single command over creating temporary scripts or elaborate machinery. For anything involving multiple transformations, state changes, error handling, or non-obvious logic, favor explicit steps.

**Definition of done:** the delivered change preserves documented intentional behavior, satisfies all applicable contracts/gates, and has an honest report of what was and was not verified. If mandatory runtime evidence is outstanding, mark the build *candidate / awaiting verification*, never *certified*.
