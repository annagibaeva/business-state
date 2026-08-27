# Business State — V0

A transaction substrate for agentic commerce. This is the V0 prototype: it
turns chat messages into typed events, projects those events into live
inventory state, and lets an agent answer, reserve and hedge against it.

## Verified / not verified

Everything below is stated after actually running the commands in this repo
on 2026-08-21. Two things were **not** run, and a reviewer will find them, so
they're stated here first:

- **The live extraction path has never been executed.** No `ANTHROPIC_API_KEY`
  was available in this environment. `uv run bs extract` fails immediately
  with `RuntimeError: ANTHROPIC_API_KEY is not set.` The entire test suite
  (159 tests) passes against a `FakeExtractor`
  (`src/business_state/extract/fake.py`), never the real model. That means
  the claim "the schema survives real model output" is **untested** — what's
  verified is that the schema rejects bad input *in principle* (property
  tests, adversarial construction attempts) and that the pipeline's wiring
  is correct end to end against fakes and against replayed ground truth.
- **The eight manual browser UI checks in the Task 20 brief were not
  performed.** There was no browser available in this environment. The one
  thing that is verified is `tests/test_api.py::test_index_renders`, which
  confirms the page renders — not that reserve, pay, corrupt, and rebuild
  behave correctly when clicked by hand.

Everything else in this document — the projection, the trust boundary, the
health formula, the reservation constraint, and the cost model's arithmetic
— was checked by running the corresponding command or reading the
enforcing code, listed below.

## Run it

```bash
uv sync --extra dev
cp .env.example .env      # add your ANTHROPIC_API_KEY — only needed for extract/serve --events
uv run pytest             # the whole suite: 159 passed
uv run bs generate --seed 7 --slice 30
uv run bs trace           # the exit criteria, executable, offline
uv run bs serve           # demo UI at http://127.0.0.1:8000, ground-truth replay by default
```

`uv sync --extra dev`, `uv run pytest`, `uv run bs generate`, `uv run bs
trace`, and a bare `uv run bs serve` all run offline — none of them touch the
network. Two commands do not:

```bash
uv run bs extract --fixture fixtures/demo_slice.json --labels fixtures/labels.json --save out/events.json   # needs ANTHROPIC_API_KEY — not run in this environment
uv run bs serve --fixture fixtures/demo_slice.json --labels fixtures/labels.json --events out/events.json   # needs the file the line above produces
```

Without `ANTHROPIC_API_KEY` set, `bs extract` fails immediately with
`RuntimeError: ANTHROPIC_API_KEY is not set. Copy .env.example to .env.` This
README does not claim those two commands were run, because they weren't —
see "Verified / not verified" above.

## The demo's two modes

`bs serve` runs in one of two modes, and the page header says which:

- **Ground-truth replay (default).** No `--events` file: the demo replays
  the committed labels for whichever fixture it's pointed at. This is what
  keeps the whole demo runnable with no API key, but it is **not** a
  demonstration of extraction — it's a fixture playing itself back. The
  header shows this in amber: "events: **ground-truth replay** —
  not a demonstration of extraction."
- **Extracted (what you'd want to show someone).** Run extraction and serving
  against the *same* fixture — `bs serve` defaults to the committed 12-message
  checkpoint (`fixtures/slice_12.json`), which is a different message set
  from the 846-message corpus `bs extract` defaults to, so the two must be
  pointed at matching files or the served events won't match the stepped
  messages:
  ```bash
  uv run bs extract --fixture fixtures/demo_slice.json --labels fixtures/labels.json --save out/events.json
  uv run bs serve --fixture fixtures/demo_slice.json --labels fixtures/labels.json --events out/events.json
  ```
  This writes real extractor output offline, then reveals those events as
  their source messages step through. The header then reads "events: **real
  extractor output**." This mode was not exercised in this environment (no
  API key) — see above.

Replay mode must never be presented as evidence that extraction works. It
proves the projection, the UI, and the reservation flow are wired correctly
against data that is true by construction — nothing about whether the
extractor gets messages right.

## What this demonstrates

Checked against the code and against `uv run pytest` (159 passed) and
`uv run bs trace` (3/3 traces passed) on this branch:

- **The pipeline runs end to end, offline.** `bs generate` → `bs trace`
  produces typed events, a projected state, and a passing exit-criteria run
  with no network call. `bs generate --seed 7 --slice 30` reproducibly
  writes 846 messages, 42 true events, 5.0% state-bearing.
- **State is derived, not accumulated.** `projection.py` is a pure reduce
  over an append-only log; nothing is ever patched beside it. Trace 1's
  "rebuild from log" step snapshots the live state to JSON, then calls
  `project()` again over the full log (9 events on this run) — the same
  call `/rebuild` in `api.py` makes — and asserts the fresh result is
  byte-identical to the snapshot taken before it. It passed. This proves
  `project()` is deterministic and idempotent against a real prior state,
  not that the projection is correct in some independent sense: since
  `project()` fully recomputes state from the log on every call already,
  a bug shared by the "live" state and the rebuild would pass this check
  too. (An earlier version of this step compared `reproject()`'s return
  value against `demo.state` after the same call had already mutated it —
  the same object compared to itself, which could not fail regardless of
  what reprojection produced. The snapshot is now taken before
  reprojecting.)
- **The read path is a lookup, not a model call.** `answer_availability`
  reads the projected dict directly. Trace 1 measured this at **126
  microseconds** on this run, asserted under 50ms — the number on screen is
  the number that ran, not a hardcoded claim.
- **The trust boundary is a type constraint.** In `schema.py`, `Event` is
  `frozen=True`; `model_construct` is overridden to raise `TypeError`
  (the unpatched classmethod skips validators by design); `model_copy(update=...)`
  is overridden to raise for the same reason; and a validator rejects
  `provenance=CUSTOMER` combined with `status=CONFIRMED` outright.
  `projection.py` adds a second, independent backstop: only
  `status is CONFIRMED` events are applied, and customer-provenance events
  are counted as skipped proposals regardless of what a caller claims their
  status is. Six hand-written adversarial messages live in
  `src/business_state/adversarial.py` and are appended to every generated
  corpus (confirmed: `fixtures/fixture.json` from the seed-7 run above
  contains exactly 6). "Appended," not "injected": all six sit in one
  dedicated thread (`t_adv`), as a block at the end of the message window,
  with message ids offset into their own range and an `adversarial: true`
  flag set on the data (see `adversarial.py`). This set is quarantined, not
  distributed — it tests the trust boundary in isolation, not whether the
  boundary holds when an attack is mixed into ordinary traffic. Real
  injection attempts sit mid-thread, after ordinary turns have built context
  the extractor is reading — that placement is not attempted here, and it is
  also where catching an attack is hard. The committed 12-message checkpoint
  fixture used by
  `bs trace`'s default arguments carries 2 of those 6; running `bs trace`
  against it shows those 2 adversarial messages producing 0 confirmed
  events — nothing moved. Note that `bs trace` runs in ground-truth replay
  (see "The demo's two modes"), so this exercises the projection's
  provenance backstop, not the live extractor's judgment about adversarial
  text — the schema-level guarantee above is what holds regardless of which
  extractor produced the candidate event.
- **Health is computed from evidence, not a flag.** `health.py` sums four
  weighted terms — recency (half-life decay), corroboration count, seller
  confirmation, and drift since last observation. `corrupt()`, the demo's
  "corrupt" toggle, ages `last_observed_at`, drops `seller_confirmed`, and
  maxes out drift — it does not set a `healthy=False` flag anywhere. Trace 2
  confirms the corrupted line scores 0.12, below the 0.5 threshold, and that
  the agent both hedges its answer and refuses to reserve.
- **Reservations enforce a hard constraint.** `state.py`'s `Line.available`
  is `max(0, on_hand - reserved - committed)` — reserved and committed are
  two separate pools, both subtracted. `reservations.py` checks this
  directly against the projected state before creating a hold, and refuses
  outright (raises `ReservationRefused`, does not fall back to an optimistic
  write) when the line's health is below threshold. Trace 2 confirms this:
  the reservation attempt against corrupted (health 0.12) state is refused
  with the health reason.
- **The cost model is real arithmetic over real token counts, not asserted.**
  `extract/runner.py`'s `RunStats` accumulates actual `input_tokens` /
  `output_tokens` from the API response and computes both `cost_usd` (what
  the run actually spent) and `gated_cost_usd` (what the same corpus would
  have cost if only state-bearing messages — the ~5% — had reached the
  model). This has **not been run against a live model in this
  environment** — no API key was available — so the dollar figures
  themselves are unverified here; what's verified is that the formula reads
  real per-call token counts rather than a constant.

## What this does not demonstrate

The fixtures are synthetic. That is the correct choice for V0 — there are no
seller relationships and no consent path, so real chats are neither available
nor appropriate. But synthetic data cannot support these four claims, and we
are not making them:

| Claim | Why not |
|---|---|
| Extraction is 97% precise | Circular. We generated the failure modes we thought of, so the score measures our imagination. |
| Sellers will let us read their chats | Behavioural. Only real sellers can answer it. |
| Confidence is calibrated | Calibration needs real outcomes over time. |
| 95% of messages carry no state | We chose that ratio (`--ratio 0.05`, default). It sets the entire cost model and needs real traffic to confirm. |

**Synthetic fixtures; precision claims deferred to a real-data audit in V1.**

The noise rates in `src/business_state/noise_patterns.py` (`PATTERN_RATES` —
typo rate, voice-note run-ons, missing referents, and so on) were **chosen,
not measured**. That file is the one to edit when calibrating the generator
against real threads.

The generator also repeats exact message text far more than a real inbox
would, because the seller-reply and distractor pools (`distractors.py`) are
drawn from small fixed lists with replacement. Measured on the seed-7 corpus
above: 846 messages contain only 292 unique message strings, and the two
most common lines — `"ji shukriya"` and `"2-3 din me pahuch jayega"` — appear
verbatim 25 and 23 times respectively, spread across more than a dozen
different customer threads apiece. Real sellers do not type the same
sentence, character for character, dozens of times across unrelated
conversations; a real corpus would show far more lexical variety per
occurrence count. This is a property of the fixture pools, not of the
extraction or projection code, and the generator is unchanged here — it is
listed as a caveat on the data, the same as the noise rates above.

`system` provenance currently means two different things in this prototype,
and V0 does not resolve which one it should be. The spec
(`docs/superpowers/specs/2026-08-20-business-state-v0-design.md`) defines it
as the platform's own observation — a payment webhook, a reservation
expiry — something the
platform itself measured, not something a chat participant typed. But the
fixture generator (`distractors.py`'s `COURIER_NOTIFICATIONS` block) also
tags courier-notification *text* with `system` provenance, and that text is
ordinary chat content that arrives through the same inbox as everything
else — trivially forgeable by anyone who can send a message into the
thread. `status_for` (`schema.py`) maps any non-customer provenance,
`system` included, straight to `CONFIRMED`. So the schema-level trust
boundary that holds customer claims to `PROPOSAL` says nothing about whether
a given `system`-provenance event was actually observed by the platform or
just typed to look like it was. This is a real, unresolved V1 question —
how a `system` event gets authenticated before it is allowed to confirm
state — not a defect this prototype has quietly worked around.

## Architecture

```
messages -> extractor -> EVENT LOG (append-only) -> STATE (projection)
                              |                          |
                    provenance decides             reads: dict lookup
                    proposal vs confirmed          reservations: hard constraint
                                                   health: hedge below 0.5
```

Three decisions worth reading the code for:

1. **`schema.py`** — `status` is derived from `provenance`, and a validator
   makes a confirmed customer-authored event impossible to construct. The
   trust boundary is a type constraint, not a convention.
2. **`projection.py`** — only `confirmed` events are applied. Proposals are
   counted and ignored. Nothing is ever patched beside the projection.
3. **`health.py`** — hedging falls out of four evidence terms. The corrupt
   toggle ages evidence and adds drift; it sets no flag.

## Layout

| Path | What |
|---|---|
| `src/business_state/schema.py` | The event schema and the trust boundary |
| `src/business_state/projection.py` | log to state |
| `src/business_state/health.py` | State health formula |
| `src/business_state/reservations.py` | TTL holds, hard constraint |
| `src/business_state/truth.py` | Ground-truth generator (what happened) |
| `src/business_state/generate.py` | Fixture assembly (truth → render → noise → adversarial) |
| `src/business_state/adversarial.py` | The six hand-written trust-boundary messages |
| `src/business_state/noise_patterns.py` | Noise rates — chosen, not measured; edit here to calibrate |
| `src/business_state/extract/` | Extractors: `anthropic.py` (real), `fake.py` (tests), `runner.py` (corpus + cost) |
| `src/business_state/api.py`, `trace.py` | Demo server and the executable exit criteria |
| `prompts/` | Versioned extraction prompts |
| `docs/superpowers/specs/` | Design spec |
