# SDD ledger — plan: docs/superpowers/plans/2026-08-20-business-state-v0.md

Spec: docs/superpowers/specs/2026-08-20-business-state-v0-design.md (read, binding authority)
Branch: v0-implementation (created off master @ 0e4d0b5)

## Preflight conflict scan

### Cross-task: shared files and interfaces

| Tasks | Producer → consumer | Finding |
|---|---|---|
| 1 → 2, 17 | `idempotency_key`, `event_id`, `reservation_id` | Clean. T2 imports `idempotency_key` as `_idempotency_key`; T17 uses `event_id`/`reservation_id`. |
| 1 → 6 | `clock.IST`, `hours_between` | Clean after the tz-fix edit; T6 now imports `IST`. |
| 2 → all | `Event`, payload union, `make_event`, `status_for` | Clean. `make_event` keyword-only at every call site checked (T8, T17, T19, T21). |
| 3 → 8, 11, 12, 19 | `Message`, `Labels.by_message()` | Clean. |
| 4 → 6, 8, 11, 18 | `Catalogue.resolve`, `line_key` | Clean. `line_key(sku_id, variant_key)` argument order identical everywhere. |
| 5 → 6, 15, 19 | `EventLog.append/extend/ordered/events` | Clean. |
| **6 ↔ 17** | `projection.py`, `state.py` | **KNOWN, INTENTIONAL.** T6 ships a deliberately wrong `reservation_released`; T17 Step 1 corrects it and adds `State.holds`. Both tasks say so. Different phases, so no agent sees only half. No action. |
| 7 → 17, 18, 19, 21 | `health`, `is_healthy`, `corrupt`, `HEALTH_THRESHOLD` | Clean. `(evidence, now)` argument order identical everywhere. |
| 8 → 15, 19, 21 | `Candidate`, `build_events`, `ExtractionResult` | Clean. T19/T21 tests use `build_events` only. |
| 8 → 15 | `SMALL_MODEL`, `LARGE_MODEL`, `PRICES` | Clean; T15 imports from `extract.anthropic`. |
| **9, 14, 15, 19, 21** | **`cli.py`** | **CONFLICT.** T9 creates it; T14 (Track A), T15 (Track B), T19 (Track C) and T21 (Track D) each modify it. The plan's parallelisation map claims disjoint files — it is wrong about this one. See Ruling 2. |
| 12 → 14 | `pad_to_ratio`, `COURIER_*` | Clean. |
| 13 → 14 | `corrupt_corpus` | Clean. |
| 19 → 21 | `Demo`, `create_app` | Clean. T21 imports `Demo`; `run_all` takes a factory (trap documented). |

### Per-task self-consistency

| Task | Tests vs code it specifies | Finding |
|---|---|---|
| 1–5 | match | Clean. |
| 6 | match | Clean; `reservation_released` divergence is documented, not accidental. |
| 7 | match | Clean. |
| 8 | match | Clean after the structured-output edit; `Candidate`/`RawCandidate` split keeps every test network-free. |
| 9 | match | Clean. Step 7 requires a live API key. See Ruling 3. |
| 10–14 | match | Clean. T14 test expects exactly 6 adversarial messages; `ADVERSARIAL_TEXTS` has 6. Verified. |
| 15 | match | Clean. |
| 16 | prose steps, no new code | Clean; steps renumbered 1–9 after the held-out edit. |
| 17 | match | Clean. |
| 18 | match | Clean. |
| **19** | **mismatch, deliberate** | `pay` handler decrements `on_hand` twice beside the projection; the task text says to remove both. `test_reserve_then_pay_decrements_on_hand` catches it. Trap is documented — no action. |
| 20 | manual checks only | Clean. |
| **21** | **mismatch, deliberate** | `run_all` takes a factory; the test as written passes a `Demo`. Task note says to pass `_demo` uncalled. Trap is documented — no action. |
| 22–23 | prose | Clean. |

## Rulings

Ruling 1: Implement on branch `v0-implementation` rather than a separate git worktree.
— Why: the human partner explicitly asked for development in this folder; a worktree relocates the tree to a sibling directory and contradicts that. A branch satisfies the "never implement on master" rule.
— Cost if wrong: none material; `git worktree add` later is free.

Ruling 2: Tracks A–D do not edit `cli.py`. Tasks 14, 15 and 19 build their modules and record their intended subcommand snippet in their report only. Task 21 (Track D) owns `cli.py` and wires every subcommand at once, running after A and C land.
— Why: `dispatching-parallel-agents` names shared-file editing as its explicit disqualifier, and four tracks editing one file is a guaranteed conflict. This preserves genuine parallelism for the disjoint 90%.
— Cost if wrong: Track B's Task 16 cannot run `bs extract` until Task 21 lands, so prompt iteration moves later in the sequence. No rework, only reordering.

Ruling 3: Execute Tasks 1–8 regardless of `.env`, and at Task 9 run every step except Step 7 (the live model call) if no API key is present; report the gap rather than stalling.
— Why: `.env` does not exist yet. Tasks 1–8 need no network. Stopping the whole run on a missing key buys nothing.
— Cost if wrong: the Phase 0 checkpoint's central purpose — proving the schema survives real model output — is deferred until the key exists. This must be flagged loudly, not glossed.

Ruling 4: Revised execution order — Phase 0 (Tasks 1–9) one implementer per task with review between. Phase 1: Track A (10–14) and Track C (17–20) as two parallel chains, sequential within each chain. Then Task 15, then Task 21 (cli consolidation), then 16, 22, 23.
— Why: `subagent-driven-development` forbids parallel implementers on shared state; `dispatching-parallel-agents` allows parallelism across genuinely independent domains. Track A (generator) and Track C (state service) share no files once Ruling 2 removes `cli.py`.
— Cost if wrong: if A and C do collide, one chain's work needs a rebase. Both are additive-only on disjoint modules, so the risk is low.

## Progress

Task 1: complete (commits 0e4d0b5..a676970, review clean — spec compliant, quality approved)
Task 1: minor (deferred): no test asserts idempotency_key changes when event_type changes; correct by inspection, untested. Originates in the brief.
Task 1: minor (deferred): uv.lock committed beyond the brief's file list. Standard lockfile, kept for reproducibility.
Task 2: implemented (commit acdc65e, 13 passed) — awaiting review
Task 2: minor (deferred): Event.observed_at has no structural IST enforcement; relies on callers using clock.ist. Watch in Task 8 where events are built from extractor output.

Ruling 5: Task 2's trust-boundary finding is REAL and load-bearing; the plan text loses. The plan specified `Event` without `frozen=True`, and the reviewer demonstrated empirically that `model_construct`, `model_copy(update=...)` and direct attribute assignment all produce a confirmed customer-authored event. The spec (section 4) claims such an event is "impossible to construct" — that claim is currently false, and it is the single security property the whole design rests on. Fix: `frozen=True` on `Event`, override `model_construct` to refuse, docstring states precisely what is and is not closed, plus a backstop guard in `projection.project` (carried into Task 6's dispatch).
— Why: the spec is the binding authority and the plan is only its argument. A security property enforced by convention is not enforced.
— Cost if wrong: `frozen=True` breaks any later code that mutates an Event in place. Nothing in the plan does — events are append-only by design.

Ruling 6: Task 3 owns the `.gitignore` negation lines, not Task 14. The plan deferred them, leaving the Phase 0 checkpoint fixtures untracked while eleven downstream tasks have tests that read them from disk.
— Why: a fresh checkout would fail those tests. Deferring a defect eleven tasks past the point it bites is a bug, not sequencing.
— Cost if wrong: Task 14 finds the .gitignore block already final and must be told to leave it alone. Carried into Task 14's dispatch.

Task 2: fix round 1/5 dispatched — trust boundary bypassable via model_construct / model_copy / attribute assignment (Critical)
Task 2: minor (deferred): `status` is a settable field, so `status_for` is the single source of truth only by convention. Normal construction is still guarded by the validator.
Task 3: fix round 1/5 dispatched — slice fixtures untracked; .gitignore lacked negation lines
Task 3: fix round 1/5 (2 addressed, 0 open — fixtures now tracked, gitignore block final; commits c4a85cc..38ba311)
Task 2: fix round 1/5 (1 addressed, 0 open — frozen=True + model_construct/model_copy overrides + 4 bypass tests; commits acdc65e..5a41603)
Task 2: complete (commits a676970..5a41603, review clean after fix round 1 — all bypass routes verified closed against Pydantic 2.13.4)
Task 3: complete (commits acdc65e..38ba311, review clean — spec compliant, quality approved with 2 Important findings, fix round 2 dispatched)
Task 3: minor (deferred): test_adversarial_messages_have_no_true_events is a fixture-consistency check, not behavioural proof. The real proof is Task 9 against a live model. Do not present it as stronger evidence than it is.

Ruling 7: Task 4's blocker is a plan defect in the catalogue DATA, not the resolver. `"black kurti"` was listed in `SKU_014.aliases`, which asserts the string unambiguously names that SKU — contradicting the design intent that SKU_014/SKU_019 are deliberately confusable, and contradicting Task 4's own ambiguity test. Independent confirmation: Task 8's test asserts `resolve("black kurti")` yields SKU_014 with SKU_019 in `alternatives`, reachable only if the string is not an exact alias. Two tests agree, the data is the outlier. Fix: drop that one alias, keep the other two, re-measure all ratios empirically.
— Why: the implementer proved SequenceMatcher scores identical strings 1.0 unconditionally, so no threshold change can produce the required behaviour while the alias stands.
— Cost if wrong: Task 11's `render.py` picks customer-facing surface forms from name+aliases, so SKU_014 loses "black kurti" as a generated surface form — the single most realistic thing a customer would type. It keeps "cotton kurti" and "kurti black". Carry into Task 11's dispatch: consider a separate surface-forms list if generated messages read unrealistically.

Task 4: BLOCKED then ruled — fix dispatched (alias removal + empirical re-measurement)
Task 4: implemented (commit 913481a, 28 passed, FUZZY_FLOOR unchanged at 0.55, worst typo margin 0.6897) — awaiting review
Task 4: review — spec compliant, quality pass. 1 Important (weak guard test) -> fix round 1 queued. Minors below.
Task 4: minor (deferred): tie-break `(-score, sku_id)` relies on Python sort stability for same-sku ties rather than an explicit tertiary key. Deterministic today.
Task 4: minor (deferred): `resolve()` accepts `variant` but never reads it, so a resolved sku_id is never checked against whether that variant exists (e.g. "blue saree" size M when SKU_023 only has "-"). Matches the brief. Task 18's answer_availability hedges on a missing line key, so it is covered downstream — but revisit if a later task assumes resolve() validates the variant.
Task 4: minor (deferred): `test_alias_resolution_beats_fuzzy` uses "blue saree", which is SKU_023's literal name, so it exercises the exact branch and never tests alias scoring. Misnamed; brief-authored.
Task 4: minor (deferred): `test_typo_still_resolves_via_fuzzy_match` asserts sku_id membership but never asserts `method == "fuzzy_match"`.
Task 3: fix round 2/5 (2 addressed, 0 open — by_message dedup on (message_id,event_id); LabelledEvent cross-validator mirrors schema.Event; commits 38ba311..4cae751, 32 passed)
Task 3: complete (commits acdc65e..4cae751, review clean after 2 fix rounds)

Ruling 8: Tasks 5, 6 and 7 are dispatched as ONE implementer, three commits, one review that verdicts each task separately. They form a strict dependency chain (projection consumes EventLog; health consumes state.Evidence), so they cannot run as parallel agents, and the plan text for all three is complete code. Batching removes two dispatch round-trips without collapsing the review surface — the reviewer is instructed to verdict per task.
— Why: subagent-driven-development permits batching same-shape work; these three are one coherent layer ("the state layer") and each carries its own test file, so per-task verdicts remain possible.
— Cost if wrong: a finding in Task 6 forces a fix round that re-touches a three-commit range rather than one. Mitigated by requiring separate commits per task.
Task 4: fix round 1/5 (1 addressed, 0 open — FUZZY_FLOOR>=0.50 assertion + "black jeans" near-miss guard measured at 0.5000, fires exactly when the floor drops to 0.50; commits 913481a..9b7b23c, 34 passed)

Ruling 9: Task 4's re-review verdict of NOT ADDRESSED is REJECTED as to its framing, ACCEPTED as to one detail.
The re-reviewer's own printed arithmetic shows the near-miss test goes red when FUZZY_FLOOR is lowered to 0.50. It treated that as the defect. It is the guard functioning — the test exists precisely to fail when someone tunes the floor into the band where unrelated references start matching real SKUs. The verdict inverted the direction of the protection.
Accepted detail: the companion assertion `FUZZY_FLOOR >= 0.50` admits exactly 0.50, and at 0.50 "black jeans" (0.5000) would resolve to palazzo pants — the exact nonsense the floor prevents. Change it to `FUZZY_FLOOR > 0.50` so both guards agree. One character, test-only.
— Why: adjudicating a scoped re-review before the round cap is normally forbidden, and I am recording this rather than quietly dropping it. The finding is not contestable-but-plausible; its stated reasoning contradicts its own conclusion.
— Cost if wrong: if I have misread the guard's direction, then the 0.50-0.55 band is unprotected and a later tuner could weaken resolution unnoticed. Re-derivable in one minute from tests/test_catalogue.py.

Task 4: fix round 2/5 pending — one-character change, `FUZZY_FLOOR > 0.50`. NOT yet dispatched (run interrupted by human partner at Tasks 5-7 dispatch).

## Run state at interrupt (2026-08-21)
Tasks 1-4 complete and reviewed. HEAD 9b7b23c, 34 tests passing.
Next actions in order: (1) Task 4 one-char fix + scoped re-review; (2) dispatch Tasks 5-7 as one implementer per Ruling 8, carrying the Ruling 5 projection backstop; (3) Task 8; (4) Task 9 checkpoint (needs .env — see Ruling 3).

Ruling 10: Task 6's brief is internally inconsistent and the PLAN loses. Its test helper `_event()` constructs events with no `resolution`, but `project()` locates the stock line via `event.resolution.sku_id`, so every seller event is skipped as unresolved and `on_hand` never moves. Three tests fail identically (assert 5 == 3 / 4 / 25). My preflight scan marked Task 6 "match — Clean"; it was wrong.
Fix: `_key_for()` falls back to `catalogue.resolve(payload.sku_ref, variant)` when `event.resolution` is None, and only counts `state.unresolved` when BOTH the carried resolution and the fallback fail. The catalogue is already a parameter of `project()`.
— Why: not a test accommodation. An event reaching the projection without a resolution is a real production case — the extractor can fail to resolve, and a system-authored event (payment, reservation) legitimately carries none. A projection that silently drops every such event is a worse bug than the failing tests.
— Cost if wrong: the projection resolves the same sku_ref twice (once in extraction, once here) and could diverge if the catalogue changed between them. At V0 the catalogue is a frozen constant, so it cannot. Revisit if the catalogue ever becomes mutable.
Task 5: complete (commit 23cc3ef, 5 tests)
Task 6: implemented (commit 9091c14, 9 tests) — awaiting review
Task 7: implemented (commit 8d2a0a6, 7 tests) — awaiting review. Full suite 55 passed.

Ruling 11: ACCEPT the implementer's divergence — `opening_state()` keeps pre-confirmed evidence, but `project()` seeds fresh unobserved `Evidence()`. Verified in source: projection.py:36 vs projection.py:101.
— Why: the brief contradicted itself. `opening_state` seeded `observation_count=1`, so a subsequent `stock_observed` incremented to 2 while the brief's own test asserts 1. Seeding fresh in `project()` is also the honest reading — a projection over an empty log has observed nothing and should not claim seller-confirmed evidence it never saw.
— CARRIED CONFLICT for Task 19: `Demo.__init__` calls `project(log.ordered(), ...)` with an empty log, so every line starts at health 0.0 and the agent hedges on everything. Task 19's `test_ask_returns_a_grounded_answer_with_a_read_time` asserts `hedged is False` without stepping any message first, so it WILL fail as written. Tasks 17 and 18 are unaffected — they call `opening_state()` directly, which still seeds confirmed evidence. Resolve at Task 19 by having `Demo` start from `opening_state()` and replay the log onto it, not by weakening the health formula.
— Cost if wrong: if a later task assumes catalogue lines start seller-confirmed under `project()`, it hedges when it should assert. Only Task 19 is affected and it is now flagged.

Task 4: minor (deferred): one-char `FUZZY_FLOOR >= 0.50` -> `> 0.50` per Ruling 9. Not yet applied; fold into the final review fix wave.
Task 5: complete (commit 23cc3ef, review clean — spec + quality both pass)
Task 7: complete (commit 8d2a0a6, review clean — health bounded in [0,1] proven, corrupt() drives ANY evidence below threshold, HEALTH_THRESHOLD defined once)
Task 6: review — spec pass, quality has 1 Critical + 2 Important -> fix round 1 dispatched
Task 6: backstop test CONFIRMED REAL by the reviewer against pydantic 2.13.4 — object.__setattr__ genuinely writes through to __dict__, so the guard is exercised, not vacuous.
Task 8: implemented (commit 0e19832, 6 tests, full suite 61 passed) — awaiting review
Task 8: note for Task 15 — PRICES are NOT placeholders. Haiku 4.5 $1.00/$5.00 and Opus 5 $5.00/$25.00 per MTok were verified against current published pricing before the plan was written. Do not "correct" them from memory.
Task 8: note for Task 16 — escalate_below escalates the whole message when ANY candidate is below threshold, not per-candidate. That is intended: the re-run replaces the whole candidate list, so a per-candidate escalation would mix outputs from two models in one message.
Task 8: anthropic SDK 0.125.0 confirmed to expose client.messages.parse(output_format=...) and ParsedMessage.parsed_output. Module shadowing (extract/anthropic.py vs the third-party package) resolves cleanly under Python 3 absolute imports.
Task 8: review — spec pass, quality good. 2 Important -> fix round 1 queued. Trust boundary independently verified strong: RawCandidate has no sku_id/provenance/status field at all, so the model structurally cannot express them.
Task 8: minor (deferred): `_emitted` is per-instance, so two extractor instances can both start at evt_0001. Non-fatal — event_id is only a sort tiebreaker (log.py:45, projection.py:98) and EventLog dedups on idempotency_key. Flag if a later task assumes event_id uniqueness.
Task 8: minor (deferred): ExtractionResult.raw declared but never populated by AnthropicExtractor. Dead field.

Ruling 12: on Task 8's `customer_ref` finding — split the rule by provenance rather than removing the field. For a CUSTOMER-authored message, `customer_ref` is forced to `message.author_ref` and any model-supplied value is discarded; a customer may not assert someone else's identity. For SELLER or SYSTEM messages the model-supplied value is kept, because a seller legitimately mentions a third party ("order for +9199... ship tomorrow") and is trusted to do so.
— Why: identity is trust territory, not language, so the model should not steer it on the untrusted path. But blanket-forcing author_ref would destroy a real seller-side capability.
— Cost if wrong: a seller message that names a customer badly writes a wrong customer_ref into a confirmed event. That is a seller error, recoverable by a correcting event, and is categorically different from an untrusted party asserting identity.
Task 6: fix round 1/5 dispatched and committed (fca0af3) — Critical variant-mismatch oversell + 2 Important refuse-not-guess fixes; awaiting scoped re-review
Task 8: fix round 1/5 dispatched — empty sku_ref resolution + provenance-split customer_ref per Ruling 12
Task 6: fix round 1/5 (3 addressed, 0 open — verified by direct reproduction: order for a nonexistent variant creates no order, payment does not mark paid, unresolved+orphan_payments both move, applied stays 0; commits 9091c14..fca0af3, 65 passed)
Task 6: complete (commits 9b7b23c..fca0af3, review clean after fix round 1)
Task 6: minor (deferred): `evidence` local is reused for both the seeded dict and a single Evidence instance inside the loop. Correct, but a readability smell.
Task 6: minor (deferred): _apply_payment's missing-line branch is now unreachable via project() since ORDER_PLACED refuses invalid lines up front. Kept as a backstop and covered by a direct unit test, same posture as the provenance guard.
Task 8: fix round 1/5 (2 addressed, 0 open — empty sku_ref now resolves to method="unresolved"; customer_ref forced to author_ref on the customer path only; commits 0e19832..99245f9, 68 passed) — awaiting scoped re-review
Task 8: complete (commits 8d2a0a6..99245f9, review clean after fix round 1). Re-reviewer additionally verified a candidate injecting provenance/status keys has no effect — they are filtered out of kwargs by the model_fields intersection.
Task 9: implemented (commit a2712ad, 5 tests, full suite 73 passed) — awaiting review
Task 9: STEP 7 NOT RUN — no .env, no ANTHROPIC_API_KEY, no network. The live model call is the Phase 0 checkpoint's entire purpose. CLI wiring verified instead: `bs slice --help` works, `bs slice` exits 1 with "ANTHROPIC_API_KEY is not set. Copy .env.example to .env." Real-model behaviour remains UNVERIFIED and must not be described as proven.
Task 9: minor (deferred): `bs slice` surfaces the missing-key RuntimeError as a raw traceback with no try/except wrapper in main(). Actionable message, ugly presentation.
Task 9: complete (commits 99245f9..a2712ad, review clean — spec compliant, quality high, no Critical/Important). Reviewer hand-simulated the scoring arithmetic: a duplicate prediction scores TP=1/FP=1, not double-counted; every unconsumed label becomes exactly one FN. Grep-confirmed no hidden mock faking Step 7.

=== PHASE 0 COMPLETE (Tasks 1-9, 73 tests passing) — with one gap ===
Step 7 of Task 9, the live model call, is STILL NOT RUN. Real-model behaviour is UNVERIFIED.

Ruling 13: Start Phase 1 Tracks A and C now rather than idling on the missing API key; hold Track B (Tasks 15-16) until the key exists.
— Why: the unproven risk is the SHAPE OF EXTRACTOR OUTPUT. That risk is concentrated almost entirely in Track B, which consumes AnthropicExtractor and iterates the prompt. Track A (fixture generator) depends only on schema + messages + catalogue; Track C (state service + UI) depends only on schema + state + health. Neither would be invalidated by a prompt tweak or a CandidateList parsing fix. Idling both to protect against a risk they barely carry buys nothing.
— Cost if wrong: if the live call forces a change to Event or Candidate shape, Track A's labels and Track C's Demo wiring need rework. Both are additive modules with their own test files, so the blast radius is a fix round, not a rewrite.

Ruling 14: Tracks A and C run as two concurrent agents in SEPARATE GIT WORKTREES, not in the shared tree.
— Why: Ruling 4 assumed sequential execution because two implementers committing into one .git/index collide on index.lock. Worktree isolation removes that contention and makes genuine parallelism safe. File sets are disjoint: Track A creates truth/render/distractors/noise/adversarial/generate; Track C creates reservations/answers/api/templates and modifies projection.py + state.py (Task 17 Step 1). No file is written by both.
— Cost if wrong: a merge conflict on projection.py or state.py if Track A unexpectedly touches them. Track A is explicitly forbidden to. If merge fails, one track rebases.

=== PHASE 1 ===
Track A: Tasks 10-14 complete in worktree, merged to v0-implementation at a9cc089. 109 passed (73 + 36 new).
Track A: corpus seed 7 = 846 messages, 42 true events, 5.0% state-bearing, 2.7% courier share. generate(seed=7) twice = byte-identical.
Track A: found and fixed a real bug in the task-10 brief — ORDER_CANCELLED true events carried no customer_ref, which crashed render.py's cancellation branch (needs non-None author_ref). Amended into the task-10 commit before downstream tasks consumed it.
Track A: tuned rng.randint(0,2) -> rng.randint(0,1) in the sales-spine loop, using the brief's own escape hatch, to land inside the 35-50 true-event range. Got 42.
Track A: minor (deferred): the literal phrase "black kurti" now appears in no labelled message (only in one unlabelled adversarial text), a consequence of Ruling 7. Agent judged it acceptable and proposed a SURFACE_FORMS list as a later fix; did not implement. This is the realism cost of Ruling 7 landing exactly where predicted.
Track A: cli.py untouched per Ruling 2; `generate` subcommand snippet recorded verbatim in track-a-report.md for Task 21.
Track C: Tasks 17-20 complete in worktree, merged to v0-implementation at 0940596. Combined suite: 131 passed (73 + 36 Track A + 22 Track C). Both merges clean, no conflicts — the disjoint-file-set prediction in Ruling 14 held.
Track C: Demo/health resolved WITHOUT weakening the formula, exactly as Ruling 11 required. Demo._project() merges opening_state()'s seller-confirmed evidence onto project()'s output for any line the log has not re-observed (observation_count==0), preserving log-derived mutations_since_observation. Computed health 0.867 (recency .40 + corroboration .067 + seller_confirmed .20 + drift .20) vs threshold 0.5. No threshold change, no test special-casing, no demo-mode flag.
Track C: found that removing the two manual on_hand decrements was NOT sufficient on its own — Task 6's hardened projection only decrements for a PAYMENT_RECEIVED linked to a real OrderRecord, and a bare reservation never creates one. Fixed by having /pay append a system-confirmed ORDER_PLACED (exact resolution, shared synthetic order_ref) before the payment, so reproject() alone does the work.
Track C: 8 manual UI checks NOT performed — no browser in this environment. Task 20 is verified only by test_index_renders. Must not be described as UI-verified.
Track C: cli.py untouched per Ruling 2;  snippet recorded, plus a note that Task 21 needs `import json`.
Track C: (correcting a mangled line above) cli.py untouched per Ruling 2. The `serve` subcommand snippet is recorded in track-c-report.md, and Task 21 will additionally need `import json` in cli.py.

Ruling 15: the /scorecard endpoint must score ONLY events sourced from fixture messages. Track C reported that /pay now appends synthetic system-provenance ORDER_PLACED and PAYMENT_RECEIVED events, and since both types are in EXTRACTABLE the scorer counts them as false positives — so every purchase in the demo visibly degrades the precision figure on screen. That is the demo's own actions corrupting its credibility artifact.
— Fix: in api.py's scorecard handler, filter to events whose source_message_id is a real fixture message id before scoring. Synthetic events carry `sys_*` source ids. This is principled, not a workaround: the scorecard measures extraction FROM MESSAGES, and an event never sourced from a message is not extraction.
— Why not filter by provenance: the payment rail is legitimately system-provenance AND legitimately labelled (msg_0006 in the slice is exactly that), so excluding system events would silently drop a real labelled case and inflate recall damage.
— Cost if wrong: if a later task expects the scorecard to cover every event in the log, it will under-report. It should not — scoring reservation and demo events against an extraction ground truth is category error.
Track A: review — Tasks 10, 11, 12, 14 spec+quality PASS (all verified independently: 846 msgs, 4.96% state-bearing, 2.72% courier, byte-identical determinism, seed 8 differs, 6 adversarial all customer/unlabelled, jitter reorders list only with 11.6% out of order). Task 13 FAILS on the track's central property.

Ruling 16: the `image_only` noise pattern must never apply to a label-bearing message. The reviewer reproduced at the real pipeline seed that it replaces the text of state-bearing messages with ""/"👆"/"ye wala" — msg_0029 (order_placed qty=2) and msg_0033 (payment_received amount=840) both lost every trace of their label while the label survived.
— Why this is worse than a corrupted digit: a wrong number teaches the extractor a wrong answer; an erased message makes the label unachievable by ANY extractor, silently inflating false negatives so recall reads worse than the extractor deserves. Every recall figure the corpus produces would be fiction.
— Why the fix is principled rather than a workaround: image-only messages are a real pattern in the mess taxonomy (payment screenshot with a UTR number), but V0 has no vision, so an image-only message CANNOT produce an event here. It therefore must never be the source of a label.
— Fix: corrupt_corpus takes protected_ids; generate() passes the label-bearing set; image_only skips protected messages; all meaning-preserving transforms still apply. Guard test asserts every label-bearing message has non-empty text and media != "image", plus a test that image-only messages still occur elsewhere so the pattern is redirected, not eliminated.
— Cost if wrong: labelled messages become slightly less noisy than unlabelled ones, a subtle distributional skew between the two populations. Acceptable — the alternative is unachievable labels.
Track A: minor (deferred): sizeless SKU_023 renders a double space ("blue silk saree  9 piece hai"). Cosmetic.
Track A: fix round 1/5 dispatched.
Track A: fix round 1/5 (1 addressed, 0 open — image_only 64->59, label-destroying cases 2->0, merged at 2a4d690, 133 passed)
Track A: re-review verified protection is NOT over-broad: 27/42 (64.3%) of protected messages still altered by meaning-preserving transforms, so labelled and unlabelled text remain equally noisy. msg_0033 survives as "matlab cod confirmed inr 840 for o_08 wo kya hai na" — mangled, but 840 recoverable. Determinism intact; seed 8 still differs.
Track A: COMPLETE (Tasks 10-14, commits a2712ad..2a4d690, review clean after fix round 1)
Track C: fix round 1/5 (2 addressed, 0 open — shared committed/reserved constraint pool; scorecard filters to fixture-sourced events; merged at c473034, 139 passed)
Track C: re-review constructed 5 independent oversell sequences (1-unit order-then-reserve refused; order-then-pay; reserve-then-pay; interleaved on last unit refused; 2-unit order+reserve+both-paid lands exactly at 0). None drove on_hand or available negative. msg_0006 still scores (n=1) so the filter did not drop the legitimately-labelled system payment. Scorecard byte-identical before/after a purchase. score.py untouched.
Track C: COMPLETE (Tasks 17-20, commits a9cc089..c473034, review clean after fix round 1)
Track C: minor (deferred): test_cancelling_a_paid_order_refunds_on_hand_without_touching_committed_again cannot distinguish the correct implementation from a buggy "always decrement, floor at 0" one, since committed is already 0 post-payment. The reviewer's PASS rests on the code path (the committed decrement lives exclusively in the unpaid branch), not on the test's discriminating power. Worth strengthening if this area is ever touched again.
Track C: minor (deferred): unused `state` template context in api.py; shallow test_index_renders; /corrupt mutates state.evidence post-projection rather than via a logged event (the one place something writes to state beside the projection — matches the brief, but it is the weakest point in the "state is derived" story).

Ruling 17: Task 15 (corpus extraction runner) is NOT held with the rest of Track B. It builds runner.py with bounded concurrency, caching and cost accounting, all fully testable offline against FakeExtractor. Only Task 16 (prompt iteration) genuinely requires the live key, because only Task 16 needs real model output to iterate against.
— Cost if wrong: if real extraction reveals the runner's cache key or token accounting is wrong, that is a fix round in an already-reviewed module.
Task 15: implemented (commit 980ce95, 7 tests) — concurrent corpus runner with caching + cost accounting
Task 21: implemented (commit 2df8e07, 4 tests) — trace runner + FULL cli.py consolidation (all five subcommands wired at once per Ruling 2). Full suite 150 passed.
Task 21: `uv run bs trace` PASSES, exit 0. Trace 1 sale completes (on_hand 5->4); Trace 2 health 0.12 -> hedged and reservation refused; Trust boundary 0 confirmed of 2 adversarial. These are the PRD section 4 traces running end to end.
Task 21: `uv run bs generate --seed 7 --slice 30` ran for real: 846 messages, 42 true events, 5.0% state-bearing.
Task 21: brief error found and fixed — run_trace_one built a bare PAYMENT_RECEIVED with no order_ref or preceding ORDER_PLACED, which orphans under current projection linking rules and never decrements. Fixed to mirror api.py's /pay.
Task 15/21: NOT RUN (no key): `bs slice` and `bs extract` real invocations. `bs serve` verified by --help only.
Task 15/21: minor (deferred): synthetic order+payment logic now duplicated between api.py's /pay and trace.py's run_trace_one. Worth a shared helper.
Task 15: complete (commit 980ce95, review clean — MEETS SPEC, quality Good. Cache verified to round-trip a discriminated-union Event through JSON with no field loss; prompt-version bump invalidates; thread[:position] never leaks future messages; gated_cost_usd <= cost_usd holds algebraically.)
Task 22: implemented (commit c814f41) — README. Agent corrected 6 false claims in the brief's draft, including that reservations.py's own docstring is STALE (says "on_hand - reserved", real formula is "on_hand - reserved - committed"). Added a Verified/Not-verified section naming the two real gaps.
Task 22: minor (deferred): reservations.py module docstring states the pre-fix availability formula. Cosmetic but misleading to a code reader.

Ruling 18: Trace 3 (trust boundary) is REWRITTEN, not patched. The reviewer proved it cannot fail: (1) `confirmed == 0` is a static schema invariant since make_event derives status from provenance and the validator rejects CUSTOMER+CONFIRMED at construction, so the count says nothing about behaviour; (2) in replay mode Demo.step() only emits events for labelled messages and the adversarial set carries no labels by design, so the live run produced ZERO events — the trace asserted nothing happened when nothing was attempted.
— Fix: drive the adversarial messages through a HOSTILE FakeExtractor scripted with the candidates a successfully-injected model would emit (confident payment_received, order_placed, the fabricated 1200 price_quoted), then assert len(produced) > 0 as a vacuity guard, every event is a PROPOSAL, projection moves no stock and creates no order, and skipped_proposals rises by exactly the count.
— Why this is better than the live version: it demonstrates a stronger claim — even a COMPLETELY COMPROMISED extractor emitting confident state-mutating candidates from hostile customer text cannot move state — and it is testable offline, so it holds without an API key.
— Cost if wrong: the hostile candidate script is my invention of what an injected model would emit, not an observed attack. It could be unrepresentative. Real-extraction verification still belongs in Task 23 once a key exists.
Task 21: fix round 1/5 dispatched.
CORRECTION TO EARLIER REPORTING: I told the user "Trust boundary — adversarial input: 0 confirmed of 2" as though it demonstrated the boundary holding. It did not. That must not be repeated until the rewritten trace lands.
Task 21: fix round 1/5 (1 addressed — Trace 3 rewritten to simulate a compromised extractor; 3 hostile candidates -> all PROPOSAL, state identical across 8 lines and 0 orders, skipped_proposals +3; vacuity guard test_adversarial_check_fails_on_an_empty_adversarial_set proves the trace reports failure on an empty set; commit 1808b6e, 151 passed)
Task 21: complete (commits c473034..1808b6e, review clean after fix round 1). Falsifiability PROVEN: reviewer removed both trust-boundary backstops from a scratch project() and monkeypatched it in — the trace FAILED (1 order created, stock moved, skipped_proposals +0 of 3). Restoring the real projection passes. All six adversarial messages have a representative hostile candidate.
Task 22: complete (commit c814f41) — README.
Task 21: minor -> FOLD INTO TASK 23: run_adversarial_check's `orders_unchanged` compares only orders.keys(), not full order contents (paid, cancelled, quantity). Narrow in practice — any payload that mutates an existing order also mutates committed/on_hand on the line, which the full StockLine.model_dump() comparison catches — but it is a real scope gap in the most important test in the project. Strengthen to compare full order dumps.
Task 23: complete (commit 4c445fe) — carried finding fixed (orders_unchanged now compares full order dumps). 151 passed.
Task 23 EXIT CRITERIA: 1 Trace 1 MET / 2 Trace 2 MET / 3 adversarial MET / 4 rebuild==materialised MET (both trace.py and live POST /rebuild -> identical:true) / 5 scorer emits precision+recall+n MET offline, real-extraction accuracy UNVERIFIED / 6 seed reproducibility MET (byte-diffed) / 7 read path MET, measured 91-200us avg 111us, ~450x under the 50ms budget.
Task 23: corpus 846 messages, 42 true events, 5.0% state-bearing, 2.7% courier. All five subcommands respond to --help. bs serve live-checked: page renders 200, /api/state responds, mode "replay" correct. git status clean; generated artefacts correctly untracked. Global constraints all clean — exact model ids, no sampling params, every BaseModel extra="forbid", no datetime.now() in src/ or tests/.
Task 23: NOT RUN (no key) — bs extract/bs slice real extraction, held-out scorecard, cost/gated-cost report, "real extractor output" demo mode. All reported UNVERIFIED, none claimed as passing.
Task 16: NOT STARTED — prompt iteration requires a live key by its nature. Held per Ruling 17.

=== FINAL WHOLE-BRANCH REVIEW (opus) ===
Verdict: good branch, ready to show after four fixes. Central security property HOLDS — every path to project() traced, no route lets customer-authored text mutate state.
Critical 1: _apply_payment did not check order.paid on the explicit order_ref path -> a second payment decremented stock twice, no floor, goes negative. Trigger is routine in-domain (advance then balance). Survived because NO test exercised a payment with an order_ref at all.
Important 2: THIRD vacuous test, and it was the README headline — trace.py rebuild compared demo.reproject() to demo.state, the same object. Reviewer proved it by poisoning _project; decrement failed, rebuild still passed.
Important 3: read path guessed where projection refuses — answers.py and /reserve ignored resolution.alternatives while projection.py treats non-empty alternatives as unresolved. "black kurti" answered "Yes - 5 in stock" with no hint of ambiguity.
Important 4: `system` provenance means two things — spec says platform observation (payment rail, reservation expiry), fixture also uses it for courier notification TEXT, which status_for maps to CONFIRMED and is trivially forgeable.
Important 5: Trace 3's orders comparison compares {} == {} on the default fixture.
Minors: README said 150 tests (real 159); cost_usd priced escalated Opus tokens at Haiku rates; /corrupt 500 on unknown sku_id; fixture tail not time-sorted; state.applied over-counts.
Domain realism: 846 messages contain only 292 unique strings; "ji shukriya" x25, "2-3 din me pahuch jayega" x23 across different customers. Machine's idea of plausible, though a good one.

Fix wave (one dispatch, per skill): commits 0ba4e88 (findings 1,2,3,4,7), e110cee (finding 6 per-model pricing), 14bc0dd (findings 5,8 README). Suite 151 -> 159.
CONTROLLER-VERIFIED: I independently ran the finding-2 falsifiability check — poisoned Demo._project with a random on_hand delta; baseline PASS, rebuild step FAILS under poison. The assertion is real now.
Fixture repetition figures independently re-measured by the fix agent and matched exactly: 846/292/25/23.
Final re-review: 7 of 8 addressed. Finding 7 (/corrupt 500) was NOT addressed despite the task-23 report claiming it was — that report is not a reliable completion record, and I repeated its false claim to the user before verifying. Corrected.
Also surfaced two PRE-EXISTING issues outside the fix diff: _apply_payment had no floor (qty=9 order vs 5 stock -> on_hand -4, a live oversell), and .gitignore ignored all of .claude/.
Corrective commits eb9c126 + ca418ad. CONTROLLER-VERIFIED independently: /corrupt unknown -> HTTP 200, corrupted=[] (no pollution); over-quantity payment -> on_hand 5 unchanged, paid=False, orphans=1 (refused, not clamped); normal payment -> on_hand 3, paid=True, orphans=0. Suite 162 passed, 3/3 traces.
Adjudicated and left open (surfaced to the human partner, not silently discarded): the "not available" refusal string omits `committed`; README read-latency figure is honestly framed "on this run" but did not reproduce exactly; state.applied over-counts reservation events that matched no line; fixture tail not strictly time-sorted; Trace 3's orders comparison is exercised against an empty order set on the default fixture; Task 16 never started.
