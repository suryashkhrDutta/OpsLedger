from datetime import UTC, date, datetime, timedelta
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

from app.models import Account, Order, Refund, Shipment
from app.tools.operations import eligibility_engine, order_lookup, refund_executor
from app.tools.schemas import EligibilityInput, OrderId, RefundExecutionInput, RequestedAction
from app.services.refund_actions import cancel_refund_action, confirm_refund_action, prepare_refund_action
from app.models import PendingRefundAction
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


def test_fraud_hold_blocks_standard_and_enterprise_and_carries_policy_citation(db, client):
    seed_test_db(client[1])
    hold_order = db.get(Order, "ORD-FRAUD-HOLD")
    account = db.get(Account, hold_order.account_id)
    assert account.fraud_hold is True
    request = EligibilityInput(order_id="ORD-FRAUD-HOLD", requested_action=RequestedAction.REFUND)
    for tier in ("Standard", "Enterprise"):
        account.tier = tier
        db.commit()
        decision = eligibility_engine(db, request)
        assert not decision.eligible
        assert any("Trust and Safety hold" in reason for reason in decision.reasons)
        assert "[Fraud Escalation — Fraud review and customer updates]" in decision.citations


def test_no_fraud_hold_keeps_otherwise_eligible_order_eligible(db, client):
    seed_test_db(client[1])
    shipment = db.query(Shipment).filter_by(order_id="ORD-20260009").one()
    shipment.delivered_at = datetime.combine(date.today() - timedelta(days=10), datetime.min.time())
    shipment.return_requested_at = datetime.combine(date.today() - timedelta(days=5), datetime.min.time())
    shipment.return_delivered_at = datetime.combine(date.today() - timedelta(days=1), datetime.min.time())
    shipment.return_inspection_status = "passed"
    account = db.get(Account, "ACC-0009")
    account.fraud_hold = False
    db.commit()
    assert eligibility_engine(db, EligibilityInput(order_id="ORD-20260009", requested_action=RequestedAction.REFUND)).eligible


def test_hold_added_after_proposal_blocks_confirmation(db, client):
    seed_test_db(client[1])
    shipment = db.query(Shipment).filter_by(order_id="ORD-20260009").one()
    shipment.delivered_at = datetime.combine(date.today() - timedelta(days=10), datetime.min.time())
    shipment.return_requested_at = datetime.combine(date.today() - timedelta(days=5), datetime.min.time())
    shipment.return_delivered_at = datetime.combine(date.today() - timedelta(days=1), datetime.min.time())
    shipment.return_inspection_status = "passed"
    db.commit()
    action = prepare_refund_action(db, "ORD-20260009")
    account = db.get(Account, db.get(Order, action.order_id).account_id)
    account.fraud_hold = True
    db.commit()
    import pytest
    with pytest.raises(ValueError, match="eligibility or balance changed"):
        confirm_refund_action(db, action.action_id)
    assert db.query(Refund).filter_by(order_id=action.order_id).count() == 0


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


def _make_eligible(db, client):
    seed_test_db(client[1])
    shipment = db.query(Shipment).filter_by(order_id="ORD-20260009").one()
    shipment.delivered_at = datetime.combine(date.today() - timedelta(days=10), datetime.min.time())
    shipment.return_requested_at = datetime.combine(date.today() - timedelta(days=5), datetime.min.time())
    shipment.return_delivered_at = datetime.combine(date.today() - timedelta(days=1), datetime.min.time())
    shipment.return_inspection_status = "passed"
    db.query(Account).filter_by(account_id="ACC-0009").one().tier = "Standard"
    db.commit()


def test_pending_action_does_not_refund_before_confirmation(db, client):
    _make_eligible(db, client)
    action = prepare_refund_action(db, "ORD-20260009")
    assert action.status == "pending" and action.amount > 0 and action.idempotency_key
    assert db.query(Refund).filter_by(order_id=action.order_id).count() == 0


def test_confirm_action_executes_and_duplicate_confirmation_returns_original(db, client):
    _make_eligible(db, client)
    action = prepare_refund_action(db, "ORD-20260009")
    confirmed = confirm_refund_action(db, action.action_id)
    again = confirm_refund_action(db, action.action_id)
    assert confirmed.status == "confirmed" and confirmed.refund_id
    assert again.refund_id == confirmed.refund_id
    assert db.query(Refund).filter_by(order_id=action.order_id).count() == 1


def test_cancel_action_does_not_create_refund(db, client):
    _make_eligible(db, client)
    action = prepare_refund_action(db, "ORD-20260009")
    cancelled = cancel_refund_action(db, action.action_id)
    assert cancelled.status == "cancelled"
    assert db.query(Refund).filter_by(order_id=action.order_id).count() == 0


def test_expired_action_rejected(db, client):
    from datetime import timedelta
    _make_eligible(db, client)
    action = prepare_refund_action(db, "ORD-20260009")
    action.expires_at = datetime(2000, 1, 1)
    db.commit()
    import pytest
    with pytest.raises(ValueError, match="expired"):
        confirm_refund_action(db, action.action_id)
    assert db.query(Refund).filter_by(order_id=action.order_id).count() == 0


def test_confirmation_rechecks_balance(db, client):
    _make_eligible(db, client)
    action = prepare_refund_action(db, "ORD-20260009")
    db.add(Refund(refund_id="OTHER-REFUND", order_id=action.order_id, amount=action.amount,
                  status="pending", idempotency_key="outside-action-refund", created_at=datetime.now()))
    db.commit()
    import pytest
    with pytest.raises(ValueError, match="eligibility or balance changed"):
        confirm_refund_action(db, action.action_id)
    assert db.query(Refund).filter_by(order_id=action.order_id).count() == 1


def _ready_client_order(client):
    from sqlalchemy.orm import Session
    seed_test_db(client[1])
    with Session(client[1]) as session:
        shipment = session.query(Shipment).filter_by(order_id="ORD-20260009").one()
        shipment.delivered_at = datetime.combine(date.today() - timedelta(days=10), datetime.min.time())
        shipment.return_requested_at = datetime.combine(date.today() - timedelta(days=5), datetime.min.time())
        shipment.return_delivered_at = datetime.combine(date.today() - timedelta(days=1), datetime.min.time())
        shipment.return_inspection_status = "passed"
        session.query(Account).filter_by(account_id="ACC-0009").one().tier = "Standard"
        session.commit()


def test_refund_action_api_end_to_end_and_duplicate_confirm(client):
    _ready_client_order(client)
    api = client[0]
    initial_refund_count = len(api.get("/api/refunds").json())
    prepared = api.post("/api/refund-actions", json={"order_id":"ORD-20260009"})
    assert prepared.status_code == 200
    action = prepared.json()
    assert action["amount"] and action["currency"] == "USD" and action["order_id"] == "ORD-20260009"
    assert len(api.get("/api/refunds").json()) == initial_refund_count
    confirmed = api.post(f"/api/refund-actions/{action['action_id']}/confirm")
    repeated = api.post(f"/api/refund-actions/{action['action_id']}/confirm")
    assert confirmed.status_code == 200 and confirmed.json()["status"] == "confirmed"
    assert repeated.status_code == 200 and repeated.json()["refund_id"] == confirmed.json()["refund_id"]
    assert len(api.get("/api/refunds").json()) == initial_refund_count + 1


def test_refund_action_api_cancel_and_invalid_ids(client):
    _ready_client_order(client)
    api = client[0]
    initial_refund_count = len(api.get("/api/refunds").json())
    prepared = api.post("/api/refund-actions", json={"order_id":"ORD-20260009"}).json()
    cancelled = api.post(f"/api/refund-actions/{prepared['action_id']}/cancel")
    assert cancelled.status_code == 200 and cancelled.json()["status"] == "cancelled"
    assert len(api.get("/api/refunds").json()) == initial_refund_count
    invalid = api.post("/api/refund-actions/not-a-real-action/confirm")
    assert invalid.status_code == 409


def test_ineligible_order_cannot_prepare_action(client):
    seed_test_db(client[1])
    initial_refund_count = len(client[0].get("/api/refunds").json())
    response = client[0].post("/api/refund-actions", json={"order_id":"ORD-20260001"})
    assert response.status_code == 409
    assert len(client[0].get("/api/refunds").json()) == initial_refund_count
