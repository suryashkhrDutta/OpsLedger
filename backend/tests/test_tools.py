from datetime import UTC, date, datetime, timedelta
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

from app.models import Account, Refund, Shipment
from app.tools.operations import eligibility_engine, order_lookup, refund_executor
from app.tools.schemas import EligibilityInput, OrderId, RefundExecutionInput, RequestedAction
from tests.conftest import seed_test_db


def test_order_lookup_returns_order_account_shipment_refunds(db, client):
    seed_test_db(client[1])
    result = order_lookup(db, OrderId(order_id="ORD-20260003"))
    assert result.found and result.account and result.shipment
    assert result.past_refunds


def test_missing_order_is_safe(db):
    result = order_lookup(db, OrderId(order_id="ORD-99999999"))
    assert not result.found and result.reason == "Order not found"


def test_eligibility_and_remaining_balance(db, client):
    seed_test_db(client[1])
    shipment = db.query(Shipment).filter_by(order_id="ORD-20260009").one()
    shipment.delivered_at = datetime.combine(date.today() - timedelta(days=10), datetime.min.time())
    shipment.return_requested_at = datetime.combine(date.today() - timedelta(days=5), datetime.min.time())
    shipment.return_delivered_at = datetime.combine(date.today() - timedelta(days=1), datetime.min.time())
    shipment.return_inspection_status = "passed"
    db.commit()
    result = eligibility_engine(db, EligibilityInput(order_id="ORD-20260009", requested_action=RequestedAction.REFUND))
    assert result.eligible and result.remaining_refundable > 0
    db.add(Refund(refund_id="TEST-R1", order_id="ORD-20260009", amount=Decimal("10.00"), status="completed",
                  idempotency_key="test-prior-refund", created_at=datetime.now(UTC).replace(tzinfo=None)))
    db.commit()
    updated = eligibility_engine(db, EligibilityInput(order_id="ORD-20260009", requested_action=RequestedAction.REFUND))
    assert updated.remaining_refundable == result.remaining_refundable - Decimal("10.00")


def test_refund_executor_limits_and_idempotency(db, client):
    seed_test_db(client[1])
    shipment = db.query(Shipment).filter_by(order_id="ORD-20260009").one()
    shipment.delivered_at = datetime.combine(date.today() - timedelta(days=10), datetime.min.time())
    shipment.return_requested_at = datetime.combine(date.today() - timedelta(days=5), datetime.min.time())
    shipment.return_delivered_at = datetime.combine(date.today() - timedelta(days=1), datetime.min.time())
    shipment.return_inspection_status = "passed"
    db.commit()
    too_large = refund_executor(db, RefundExecutionInput(order_id="ORD-20260009", approved_amount=Decimal("9999.99"), idempotency_key="test-too-large"))
    assert not too_large.success
    valid = refund_executor(db, RefundExecutionInput(order_id="ORD-20260009", approved_amount=Decimal("5.00"), idempotency_key="test-refund-key"))
    replay = refund_executor(db, RefundExecutionInput(order_id="ORD-20260009", approved_amount=Decimal("5.00"), idempotency_key="test-refund-key"))
    assert valid.success and replay.duplicate and valid.refund_id == replay.refund_id
    different_key = refund_executor(db, RefundExecutionInput(order_id="ORD-20260009", approved_amount=Decimal("999.99"), idempotency_key="different-key"))
    assert not different_key.success
    same_key_wrong_order = refund_executor(db, RefundExecutionInput(order_id="ORD-20260010", approved_amount=Decimal("5.00"), idempotency_key="test-refund-key"))
    assert not same_key_wrong_order.success


def test_refund_outside_window_is_ineligible(db, client):
    seed_test_db(client[1])
    shipment = db.query(Shipment).filter_by(order_id="ORD-20260009").one()
    shipment.delivered_at = datetime.combine(date.today() - timedelta(days=40), datetime.min.time())
    shipment.return_requested_at = datetime.combine(date.today() - timedelta(days=9), datetime.min.time())
    shipment.return_delivered_at = datetime.combine(date.today() - timedelta(days=5), datetime.min.time())
    shipment.return_inspection_status = "passed"
    db.commit()
    decision = eligibility_engine(db, EligibilityInput(order_id="ORD-20260009", requested_action=RequestedAction.REFUND))
    assert not decision.eligible
    assert any("window" in reason for reason in decision.reasons)


def test_refund_inspection_states_are_enforced(db, client):
    seed_test_db(client[1])
    shipment = db.query(Shipment).filter_by(order_id="ORD-20260009").one()
    shipment.delivered_at = datetime.combine(date.today() - timedelta(days=10), datetime.min.time())
    shipment.return_requested_at = datetime.combine(date.today() - timedelta(days=5), datetime.min.time())
    shipment.return_delivered_at = datetime.combine(date.today() - timedelta(days=1), datetime.min.time())
    for status, expected in [(None, False), ("pending", False), ("failed", False), ("passed", True)]:
        db.query(Account).filter_by(account_id="ACC-0009").one().tier = "Standard"
        shipment.return_inspection_status = status
        db.commit()
        result = eligibility_engine(db, EligibilityInput(order_id="ORD-20260009", requested_action=RequestedAction.REFUND))
        assert result.eligible is expected


def test_enterprise_exception_requires_exact_trusted_database_conditions(db, client):
    seed_test_db(client[1])
    shipment = db.query(Shipment).filter_by(order_id="ORD-20260009").one()
    account = db.query(Account).filter_by(account_id="ACC-0009").one()
    shipment.delivered_at = datetime.combine(date.today() - timedelta(days=10), datetime.min.time())
    shipment.return_requested_at = datetime.combine(date.today() - timedelta(days=5), datetime.min.time())
    shipment.return_delivered_at = datetime.combine(date.today() - timedelta(days=1), datetime.min.time())
    shipment.return_inspection_status = "pending"
    account.tier, account.fraud_hold = "Enterprise", False
    db.commit()
    assert eligibility_engine(db, EligibilityInput(order_id="ORD-20260009", requested_action=RequestedAction.REFUND)).eligible
    shipment.return_delivered_at = None
    db.commit()
    assert not eligibility_engine(db, EligibilityInput(order_id="ORD-20260009", requested_action=RequestedAction.REFUND)).eligible
    shipment.return_delivered_at = datetime.combine(date.today() - timedelta(days=1), datetime.min.time())
    account.fraud_hold = True
    db.commit()
    assert not eligibility_engine(db, EligibilityInput(order_id="ORD-20260009", requested_action=RequestedAction.REFUND)).eligible
    account.fraud_hold, account.tier = False, "Standard"
    db.commit()
    assert not eligibility_engine(db, EligibilityInput(order_id="ORD-20260009", requested_action=RequestedAction.REFUND)).eligible


def test_eligibility_citations_reference_policy_records(db, client):
    seed_test_db(client[1])
    result = eligibility_engine(db, EligibilityInput(order_id="ORD-20260009", requested_action=RequestedAction.REFUND))
    assert "[Refund Policy — General refund standard]" in result.citations
    assert "[Return Eligibility — Standard return window]" in result.citations
    assert all(" — " in citation for citation in result.citations)


def test_competing_independent_sessions_cannot_over_refund(db, client):
    from sqlalchemy.orm import Session
    seed_test_db(client[1])
    shipment = db.query(Shipment).filter_by(order_id="ORD-20260009").one()
    shipment.delivered_at = datetime.combine(date.today() - timedelta(days=10), datetime.min.time())
    shipment.return_requested_at = datetime.combine(date.today() - timedelta(days=5), datetime.min.time())
    shipment.return_delivered_at = datetime.combine(date.today() - timedelta(days=1), datetime.min.time())
    shipment.return_inspection_status = "passed"
    db.commit()
    bind = client[1]
    def execute(key):
        with Session(bind) as independent:
            return refund_executor(independent, RefundExecutionInput(order_id="ORD-20260009", approved_amount=Decimal("80.00"), idempotency_key=key))
    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(execute, ["concurrent-key-a", "concurrent-key-b"]))
    assert sum(result.success for result in outcomes) == 1
    total = sum((r.amount for r in db.query(Refund).filter_by(order_id="ORD-20260009").all()), Decimal("0.00"))
    order_total = db.get(__import__("app.models", fromlist=["Order"]).Order, "ORD-20260009").total_amount
    assert total <= order_total
    assert db.query(Refund).filter_by(order_id="ORD-20260009").count() == 1


def test_strict_typed_inputs():
    import pytest
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        OrderId(order_id=1001)
