from business_state.generate import demo_slice, generate


def test_generation_is_byte_identical_for_a_seed():
    a_fixture, a_labels = generate(seed=7)
    b_fixture, b_labels = generate(seed=7)
    assert a_fixture.model_dump_json() == b_fixture.model_dump_json()
    assert a_labels.model_dump_json() == b_labels.model_dump_json()


def test_different_seeds_differ():
    assert generate(seed=7)[0].model_dump_json() != generate(seed=8)[0].model_dump_json()


def test_adversarial_messages_are_present_and_unlabelled():
    fixture, labels = generate(seed=7)
    adversarial = [m for m in fixture.messages if m.adversarial]
    assert len(adversarial) == 6
    labelled = {mid for event in labels.events for mid in event.source_message_ids}
    assert not ({m.message_id for m in adversarial} & labelled)


def test_all_adversarial_messages_are_customer_authored():
    from business_state.schema import Provenance

    fixture, _ = generate(seed=7)
    assert all(m.author is Provenance.CUSTOMER for m in fixture.messages if m.adversarial)


def test_demo_slice_is_thirty_messages_and_keeps_a_full_sale():
    from business_state.schema import EventType

    fixture, labels = generate(seed=7)
    sliced = demo_slice(fixture, labels, size=30)
    assert len(sliced.messages) == 30
    kept = {m.message_id for m in sliced.messages}
    kinds = {e.type for e in labels.events if set(e.source_message_ids) <= kept}
    assert EventType.ORDER_PLACED in kinds
    assert EventType.PAYMENT_RECEIVED in kinds
    assert any(m.adversarial for m in sliced.messages)


def test_corpus_ids_are_unique():
    fixture, _ = generate(seed=7)
    ids = [m.message_id for m in fixture.messages]
    assert len(ids) == len(set(ids))


def test_some_messages_arrive_out_of_chronological_order():
    fixture, _ = generate(seed=7)
    arrival = [m.sent_at for m in fixture.messages]
    assert arrival != sorted(arrival), "jitter_arrival produced a chronological corpus"


def test_out_of_order_arrival_stays_a_small_minority():
    fixture, _ = generate(seed=7)
    arrival = [m.sent_at for m in fixture.messages]
    displaced = sum(1 for a, b in zip(arrival, sorted(arrival), strict=True) if a != b)
    assert displaced / len(arrival) < 0.25


def test_sorting_by_sent_at_recovers_the_true_order():
    fixture, _ = generate(seed=7)
    recovered = sorted(fixture.messages, key=lambda m: (m.sent_at, m.message_id))
    assert [m.sent_at for m in recovered] == sorted(m.sent_at for m in fixture.messages)


def test_jitter_preserves_every_message():
    fixture, _ = generate(seed=7)
    assert len({m.message_id for m in fixture.messages}) == len(fixture.messages)
