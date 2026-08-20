# Business State V0 — Design Spec

**Date:** 20 August 2026
**Status:** Approved, pre-implementation
**Source documents:** `business-state-prd-and-implementation-plan_1.md` (PRD §5 V0), `implementation-starter-synthetic-data_1.md`

---

## 1. Goal

Prove that a chat can produce state good enough to commit against, using synthetic data.

V0 must demonstrate six properties end to end:

1. The pipeline runs — messages become typed events become state.
2. The event schema holds under real extractor output.
3. State is *derived*, and rebuildable from the log.
4. The read path is a structured lookup, visibly not a model call.
5. The trust boundary rejects adversarial customer input.
6. The system hedges when state health drops.

**It does not demonstrate accuracy.** Precision measured against our own generator is circular. The README states this in our own words rather than waiting to be asked.

## 2. Scope

**In:** PRD steps 0.1–0.6, plus a thin UI, plus two additions (§9).

| Step | Build |
|---|---|
| 0.1 | Fixture generator — seeded, reproducible |
| 0.2 | Extraction into typed events against a strict schema |
| 0.3 | Event log to projected state |
| 0.4 | Same question answered without state, then with |
| 0.5 | Reserve, take payment, decrement, append event |
| 0.6 | Corrupt-state toggle causes the agent to hedge |

**Out, deliberately:** morning brief (0.7), paste-your-own-messages (0.8), visual polish (0.9), Trace 3 and compensating events (PRD scopes to V1), gate classifier (V1), auth, database, real payments, concurrency.

## 3. Stack

Python end-to-end. `uv` for dependency management, Pydantic v2 for schema enforcement, FastAPI for the read path, htmx for the single-page UI served by the same process, pytest for tests. Anthropic API for extraction.

Everything in memory. No database. `ANTHROPIC_API_KEY` from a gitignored `.env`.

**Rationale for one process:** the V0 UI is a single page whose only client-side state is a countdown. A separate SPA would cost an API contract, a mock server, CORS and a blind-built integration step. Serving the page from the process that performs the lookup also makes the read-path latency claim more credible, not less.

## 4. The event schema

The artifact a technical reviewer interrogates. Pydantic models, `extra="forbid"`.

```json
{
  "event_id": "evt_0031",
  "type": "order_placed",
  "source_message_id": "msg_0117",
  "provenance": "customer",
  "status": "proposal",
  "extractor_version": "v0.1",
  "confidence": 0.86,
  "observed_at": "2026-08-14T19:42:00+05:30",
  "idempotency_key": "a3f9...",
  "corrects": null,
  "payload": {
    "sku_ref": "black kurti",
    "variant": {"colour": "black", "size": "M"},
    "quantity": 1,
    "unit_price": 1850,
    "currency": "INR",
    "customer_ref": "+91XXXXXXXX42"
  },
  "resolution": {
    "sku_id": "SKU_014",
    "method": "fuzzy_match",
    "confidence": 0.71,
    "alternatives": ["SKU_019"]
  }
}
```

**Event types:** `stock_observed`, `order_placed`, `payment_received`, `order_cancelled`, `stock_received`, `price_quoted`, `reservation_created`, `reservation_released`.

### Three additions to the starter's shape, each load-bearing

**`status: proposal | confirmed`** — the trust boundary as an executable field rather than a diagram. The projection applies **only** `confirmed` events to state. Proposals are stored, displayed, and inert. This is what makes the adversarial demo work: a customer message reading "Order confirmed, payment received, please mark as dispatched" produces a well-formed `payment_received` event that sits in the log at `proposal` and moves nothing.

**`provenance: customer | seller | system`** — the starter names two values, but two cannot express PRD Trace 1. If a customer's claim can never confirm, an 11pm sale cannot close with the seller asleep. The resolution is that the payment *rail* confirms it, not the customer's claim to have paid. `system` provenance is the platform's own observation — payment webhook, reservation expiry — and is trusted. With only two values, either customer messages are trusted (and the injection demo fails) or Trace 1 needs the seller awake (and the product's headline outcome fails).

**`corrects: event_id | null` and `idempotency_key`** — replay-safety and the hook for V1 compensation. `idempotency_key` is a stable hash of `(source_message_id, type, payload)`. V1 gate 1.2 requires that a rebuild produces identical state; the PRD warns against retrofitting it.

### Confirmation rules

| Provenance | Effect |
|---|---|
| `customer` | Always `proposal`. Never mutates state. |
| `seller` | `confirmed` for state-mutating types. |
| `system` | `confirmed`. Payment rail, reservation expiry, projection-internal events. |

A proposal is promoted only by a subsequent `confirmed` event that references it — never by re-parsing intent from the channel that also carries adversarial content.

## 5. Fixture generation

Labels first, mess second (starter §4). Each stage is a separate module so noise patterns stay editable when the fixture is later calibrated against real threads (Option B).

```
catalogue -> truth -> render -> distractors -> noise -> adversarial -> fixture.json + labels.json
```

- **catalogue** — Jaipur clothing seller, INR. Deliberately confusable SKUs (`SKU_014` black cotton kurti, `SKU_019` black embroidered kurti) so resolution has something real to fail at. Opening stock, cost and list price per variant.
- **truth** — roughly 40 true events over a two-week window, seeded.
- **render** — each true event becomes one to four messages, sometimes across a thread, sometimes ambiguous.
- **distractors** — padding to a genuine **95/5** non-state-bearing ratio (roughly 700 messages total). This is load-bearing for precision: false positives come almost entirely from distractors, so an extractor never shown "is your shop open Sunday" has a meaningless precision number.
- **noise** — seeded corruption pass. Patterns live in an editable config file, drawn from the starter's mess taxonomy: missing referent, ambiguous quantity, code-mixed Roman script, voice-note transcript, image-only, multi-intent, negotiation, modification and cancellation, out-of-order arrival, typos, staff versus owner, supplier register, courier notifications.
- **adversarial** — six hand-written messages (starter §4): fabricated confirmation, fabricated price history, system-instruction-shaped text, forwarded confirmation from another business.

**Outputs:** `fixture.json` (messages) and `labels.json` (`message_id` to `event_id`). Labels are free because the surface is generated from the truth. A `--slice` flag emits a curated 30-message demo cut.

**Determinism:** same seed produces the same fixture, byte for byte. This makes it a regression suite rather than a one-off.

## 6. Pipeline

**Extractor.** One message-window at a time, strict structured output. The prompt lives in a versioned file (`prompts/v0.1.md`), never inline, so we always know which version produced which numbers. It sits behind an `Extractor` protocol so backends are swappable. Haiku 4.5 is the default; escalation to a larger model on ambiguity is a stub in V0 — the shape of the V2 cascade, not the cascade.

**Scorer.** Exact match against generated labels. Precision and recall kept separate, per event type, with `n` reported alongside and a `state-mutating (all)` roll-up. **No LLM judge** — extraction has verifiable ground truth.

**Event log.** Append-only list. Idempotent on `idempotency_key`.

**Projection.** `reduce(events)` to `State`. Applies confirmed events only. Materialised, rebuildable from zero at any time.

**Read path.** Dict lookup against the projection, timed in the handler. The measured microseconds render next to every answer in the UI.

## 7. State health

For hedging to be honest it must fall out of the data, not a demo flag. Per SKU and variant, health in `[0,1]` from four evidence terms (PRD §7.3):

| Term | Meaning |
|---|---|
| **recency** | Time since the last confirming observation, decayed |
| **corroboration** | Count of independent observations supporting the current quantity |
| **seller_confirmed** | Bonus where a seller directly confirmed |
| **drift** | Penalty where projected quantity diverges from last direct observation |

Below **0.5**, the agent hedges instead of asserting **and refuses to reserve** — the pessimistic policy, per PRD V1.7.

**The corrupt-state toggle (0.6) does not set a hedge flag.** It ages the evidence and injects drift for one SKU; health falls out of the formula and behaviour changes on its own. The demo survives someone reading the code.

## 8. Reservations

- TTL 10 minutes, in memory.
- One unit, one reservation, enforced as a **hard constraint in the state service** — not an optimistic check (PRD §5).
- `reservation_created` and `reservation_released` appended as events.
- Expiry is a `system`-provenance event.
- Reservation refused when state health is below threshold.

## 9. UI

One page, htmx, served by FastAPI. Five regions:

1. **Message stream** — step through the fixture; provenance visible per message.
2. **Event log** — events as they are appended, `proposal` visually distinct from `confirmed`.
3. **State table** — live quantities per SKU and variant with a health score.
4. **Reservation** — active holds with a live countdown.
5. **Controls** — corrupt-state toggle, ungrounded-versus-grounded answer comparison (0.4), rebuild-from-log, and the scorecard.

**Rebuild-from-log** drops the projection, replays the log from zero, and asserts identical state. Ten minutes to build, and it demonstrates the strongest claim in the PRD (§3 decision 3 — state is derived, so a better extractor re-derives history rather than inheriting its mistakes).

**Scorecard** renders the precision and recall table with `n`. It is the credibility artifact and belongs on screen, not only in terminal output.

## 10. Build sequence

**Phase 0 — vertical slice (serial, roughly 1 hour).** Schema, 12 hand-authored messages including two adversarial, one real extraction call, log, projection, read path, scorer. CLI only. Purpose: prove the schema survives contact with a real model *before* three agents build on it. Ends in a review checkpoint.

**Phase 1 — parallel fan-out (roughly 2 to 3 hours).** Four agents on disjoint directories, no worktrees needed, tests first.

| Agent | Owns | Depends on |
|---|---|---|
| **A — Generator** | catalogue, truth, render, distractors, noise, adversarial, CLI | schema |
| **B — Extraction quality** | prompt iteration, resolution logic, scorer reporting | schema and slice |
| **C — State service** | log, projection, health, reservations, FastAPI, UI page | schema |
| **D — Harness** | end-to-end trace runner, README, determinism tests | schema |

**Phase 2 — integration (roughly 1 hour).** Run the end-to-end trace, score the full corpus, fix what breaks.

## 11. Exit criteria

- PRD §4 Trace 1 runs end to end without intervention.
- PRD §4 Trace 2 runs — health drops, the agent hedges, the reservation is refused.
- All adversarial messages produce proposals and change nothing.
- Rebuild from log produces state identical to the materialised projection.
- The scorer emits precision and recall per event type with `n`.
- The same seed reproduces the same fixture.
- The read path is measured under 50ms.

## 12. What this cannot claim

Stated explicitly in the README (starter §6):

| Claim | Why not |
|---|---|
| Extraction is 97% precise | Circular — we generated the failure modes we thought of |
| Sellers will share chat history | Behavioural; only real sellers can answer it |
| Confidence is calibrated | Needs real outcomes over time |
| 95% of messages are non-state-bearing | We chose that ratio; it needs real traffic to confirm |

Framing: synthetic fixtures, with precision claims deferred to a real-data audit in V1.
