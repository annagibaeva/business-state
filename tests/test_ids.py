from datetime import datetime

from business_state.clock import IST, ist
from business_state.ids import event_id, idempotency_key, message_id, reservation_id


def test_ist_helper_builds_a_tz_aware_datetime():
    when = ist(2026, 8, 14, 19, 42)
    assert when == datetime(2026, 8, 14, 19, 42, tzinfo=IST)
    assert when.utcoffset().total_seconds() == 5.5 * 3600


def test_idempotency_key_is_stable_across_dict_ordering():
    a = idempotency_key("msg_0117", "order_placed", {"quantity": 1, "sku_ref": "black kurti"})
    b = idempotency_key("msg_0117", "order_placed", {"sku_ref": "black kurti", "quantity": 1})
    assert a == b


def test_idempotency_key_changes_when_payload_changes():
    a = idempotency_key("msg_0117", "order_placed", {"quantity": 1})
    b = idempotency_key("msg_0117", "order_placed", {"quantity": 2})
    assert a != b


def test_idempotency_key_changes_when_source_message_changes():
    a = idempotency_key("msg_0117", "order_placed", {"quantity": 1})
    b = idempotency_key("msg_0118", "order_placed", {"quantity": 1})
    assert a != b


def test_id_formatters_are_zero_padded():
    assert event_id(31) == "evt_0031"
    assert message_id(117) == "msg_0117"
    assert reservation_id(882) == "R-882"
