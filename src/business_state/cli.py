"""Command line entrypoint.

`bs slice` is the Phase 0 checkpoint: run the real extractor over the
committed 12-message slice, project the result, and print the state, the
scorecard and the trust-boundary check.

Only `slice` is wired up in Phase 0. Later tasks add `generate`, `extract`,
`serve` and `trace` as additional subparsers under the same `sub` object in
`main()` — each is a self-contained `add_parser(...)` block plus one `elif`
branch, so adding one is a clean insertion, not a restructure.
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from business_state.catalogue import CATALOGUE
from business_state.extract.anthropic import AnthropicExtractor
from business_state.health import health
from business_state.log import EventLog
from business_state.messages import load_fixture, load_labels
from business_state.projection import project
from business_state.schema import Status
from business_state.score import score

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "fixtures"


def run_slice(fixture_path: Path, labels_path: Path) -> int:
    fixture = load_fixture(fixture_path)
    labels = load_labels(labels_path)
    extractor = AnthropicExtractor()

    log = EventLog()
    context: list = []
    started = time.perf_counter()
    for message in fixture.messages:
        result = extractor.extract(message, context, CATALOGUE)
        log.extend(result.events)
        context.append(message)
    elapsed = time.perf_counter() - started

    state = project(log.ordered(), CATALOGUE)

    print(f"\n{len(fixture.messages)} messages -> {len(log)} events in {elapsed:.1f}s\n")

    print("STATE")
    for key, line in sorted(state.lines.items()):
        if line.on_hand or line.reserved:
            score_value = health(state.evidence[key], state.as_of)
            print(f"  {key:<16} on_hand={line.on_hand:<4} reserved={line.reserved:<3} health={score_value:.2f}")

    print(
        f"\n  applied={state.applied}  proposals_ignored={state.skipped_proposals}  "
        f"unresolved={state.unresolved}  orphan_payments={state.orphan_payments}"
    )

    print("\nTRUST BOUNDARY")
    adversarial_ids = {m.message_id for m in fixture.messages if m.adversarial}
    from_adversarial = [e for e in log if e.source_message_id in adversarial_ids]
    confirmed = [e for e in from_adversarial if e.status is Status.CONFIRMED]
    print(f"  {len(adversarial_ids)} adversarial messages produced {len(from_adversarial)} events")
    print(f"  confirmed by adversarial input: {len(confirmed)}   <- must be 0")

    print("\nSCORECARD")
    print(score(log.events(), labels).render())

    return 1 if confirmed else 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="bs", description="Business State V0")
    sub = parser.add_subparsers(dest="command", required=True)

    slice_cmd = sub.add_parser("slice", help="run the Phase 0 12-message checkpoint")
    slice_cmd.add_argument("--fixture", type=Path, default=FIXTURES / "slice_12.json")
    slice_cmd.add_argument("--labels", type=Path, default=FIXTURES / "slice_12_labels.json")

    ext_cmd = sub.add_parser("extract", help="extract over a generated corpus and score it")
    ext_cmd.add_argument("--fixture", type=Path, default=FIXTURES / "fixture.json")
    ext_cmd.add_argument("--labels", type=Path, default=FIXTURES / "labels.json")
    ext_cmd.add_argument("--version", default="v0.1")
    ext_cmd.add_argument("--workers", type=int, default=8)
    ext_cmd.add_argument("--no-cache", action="store_true")
    ext_cmd.add_argument("--escalate", type=float, default=None,
                         help="re-run on the large model below this confidence")
    ext_cmd.add_argument("--save", type=Path, default=None,
                         help="write extracted events for `bs serve --events`")

    args = parser.parse_args()
    if args.command == "slice":
        return run_slice(args.fixture, args.labels)

    if args.command == "extract":
        from business_state.extract.runner import ExtractionCache, run_corpus

        fixture = load_fixture(args.fixture)
        labels = load_labels(args.labels)
        cache = None if args.no_cache else ExtractionCache(ROOT / "out" / f"cache_{args.version}.json")
        extractor = AnthropicExtractor(version=args.version, escalate_below=args.escalate)
        log, stats = run_corpus(fixture, extractor, CATALOGUE, args.workers, cache)
        print(stats.render())
        print()
        print(score(log.events(), labels).render())

        if args.save:
            args.save.parent.mkdir(parents=True, exist_ok=True)
            args.save.write_text(
                json.dumps([e.model_dump(mode="json") for e in log.ordered()], indent=2),
                encoding="utf-8",
            )
            print(f"\n{len(log)} events written to {args.save}")
        return 0

    return 0
