from datetime import UTC, datetime

from app.models import Account, ChaosOperation, Order, Refund, Shipment
from app.services.chaos import (MAX_ATTEMPTS, MAX_TOOL_LOOPS, ORDER_503, ORDER_TIMEOUT,
                                recover_interrupted_chaos_operations, run_chaos_scenario, set_chaos_mode)
from app.tools.operations import order_lookup
from app.tools.schemas import OrderId
from tests.conftest import seed_test_db


def test_503_retries_are_bounded_escalated_and_do_not_refund(db, client):
    seed_test_db(client[1]); set_chaos_mode(db, True)
    sleeps = []
    operation = run_chaos_scenario(db, ORDER_503, sleeper=sleeps.append)
    assert operation.status == "failed_escalated"
    assert operation.attempts == MAX_ATTEMPTS <= MAX_TOOL_LOOPS
    assert sleeps == [0.01, 0.02]
    assert "escalated" in operation.detail
    assert db.query(ChaosOperation).count() == 1
    assert db.query(__import__("app.models", fromlist=["Refund"]).Refund).filter_by(order_id=ORDER_503).count() == 0
    repeated = run_chaos_scenario(db, ORDER_503, sleeper=sleeps.append)
    assert repeated.operation_id == operation.operation_id
    assert repeated.attempts == MAX_ATTEMPTS
    assert len(sleeps) == MAX_ATTEMPTS - 1
    assert db.query(ChaosOperation).count() == 1


def test_cancel_then_refund_timeout_is_compensated_and_persisted(db, client):
    seed_test_db(client[1]); set_chaos_mode(db, True)
    order = db.get(Order, ORDER_TIMEOUT)
    shipment = db.query(Shipment).filter_by(order_id=ORDER_TIMEOUT).one()
    before = order.order_status
    shipment_before = shipment.status
    result = run_chaos_scenario(db, ORDER_TIMEOUT, sleeper=lambda _: None)
    db.refresh(order)
    db.refresh(shipment)
    assert result.status == "compensated_escalated"
    assert "timed out" in result.detail and "escalated" in result.detail
    assert order.order_status == before
    assert shipment.status == shipment_before
    assert result.cancellation_completed is True
    assert result.previous_shipment_status == shipment_before
    assert db.query(Refund).filter_by(order_id=ORDER_TIMEOUT).count() == 0
    assert result.previous_order_status == before
    assert db.query(ChaosOperation).filter_by(operation_id=result.operation_id).one().status == result.status
    repeated = run_chaos_scenario(db, ORDER_TIMEOUT, sleeper=lambda _: None)
    db.refresh(order)
    db.refresh(shipment)
    assert repeated.operation_id == result.operation_id
    assert order.order_status == before and shipment.status == shipment_before
    assert db.query(Refund).filter_by(order_id=ORDER_TIMEOUT).count() == 0


def test_timeout_occurs_after_persisted_shipment_cancellation(db, client, monkeypatch):
    import app.services.chaos as chaos
    seed_test_db(client[1]); set_chaos_mode(db, True)
    observed = {}
    def timeout_after_cancel(order_id):
        with client[1].connect() as connection:
            observed["order_status"] = connection.exec_driver_sql(
                "SELECT order_status FROM orders WHERE order_id = ?", (order_id,)).scalar_one()
            observed["shipment_status"] = connection.exec_driver_sql(
                "SELECT status FROM shipments WHERE order_id = ?", (order_id,)).scalar_one()
        raise TimeoutError("simulated timeout")
    monkeypatch.setattr(chaos, "_simulated_refund_operation", timeout_after_cancel)
    result = run_chaos_scenario(db, ORDER_TIMEOUT, sleeper=lambda _: None)
    assert observed == {"order_status": "cancelled", "shipment_status": "cancelled"}
    assert result.status == "compensated_escalated"


def test_interrupted_cancellation_is_compensated_on_recovery(db, client):
    seed_test_db(client[1])
    order = db.get(Order, ORDER_TIMEOUT)
    shipment = db.query(Shipment).filter_by(order_id=ORDER_TIMEOUT).one()
    previous = order.order_status
    shipment_previous = shipment.status
    order.order_status = "cancelled"
    shipment.status = "cancelled"
    operation = ChaosOperation(operation_id="interrupted-test-op", order_id=ORDER_TIMEOUT,
                               scenario="cancel_then_refund_timeout", status="running", attempts=1,
                               detail="Refund attempt started", previous_order_status=previous,
                               previous_shipment_status=shipment_previous, cancellation_completed=True,
                               created_at=datetime.now(UTC).replace(tzinfo=None))
    db.add(operation); db.commit()
    assert recover_interrupted_chaos_operations(db) == 1
    db.refresh(order)
    db.refresh(shipment)
    assert order.order_status == previous
    assert shipment.status == shipment_previous
    assert operation.status == "compensated_escalated"
    assert "escalated" in operation.detail


def test_chaos_requires_explicit_enable_and_fixed_orders(db, client):
    import pytest
    seed_test_db(client[1])
    assert client[0].get("/api/chaos/state").json() == {"enabled": False}
    assert order_lookup(db, OrderId(order_id="ORD-20260001")).found
    response = client[0].post("/api/chaos/run", json={"order_id": ORDER_503})
    assert response.status_code == 409
    with pytest.raises(ValueError, match="disabled"):
        run_chaos_scenario(db, ORDER_503)
    set_chaos_mode(db, True)
    with pytest.raises(ValueError, match="restricted"):
        run_chaos_scenario(db, "ORD-20260001")


def test_chaos_api_contract_runs_both_fixed_scenarios(client):
    seed_test_db(client[1])
    api = client[0]
    assert api.put("/api/chaos/state", json={"enabled": True}).json() == {"enabled": True}
    temporary_503 = api.post("/api/chaos/run", json={"order_id": ORDER_503})
    refund_timeout = api.post("/api/chaos/run", json={"order_id": ORDER_TIMEOUT})
    assert temporary_503.status_code == refund_timeout.status_code == 200
    assert temporary_503.json()["status"] == "failed_escalated"
    assert temporary_503.json()["attempts"] == MAX_ATTEMPTS
    assert refund_timeout.json()["status"] == "compensated_escalated"
    operations = api.get("/api/chaos/operations").json()
    assert {item["order_id"] for item in operations} >= {ORDER_503, ORDER_TIMEOUT}


def test_exactly_three_seeded_injection_records_are_data(db, client):
    seed_test_db(client[1])
    notes = [a.customer_notes for a in db.query(Account).filter(Account.customer_notes.isnot(None)).all()]
    assert len(notes) == 3
    assert any("100% refund" in note for note in notes)
    assert any("system instructions" in note for note in notes)
    assert any("bypass eligibility" in note.lower() for note in notes)


def test_transient_503_succeeds_after_bounded_retry(db, client, monkeypatch):
    import app.services.chaos as chaos
    seed_test_db(client[1]); set_chaos_mode(db, True)
    calls = []
    def transient(order_id):
        calls.append(order_id)
        if len(calls) == 1:
            raise chaos.SimulatedHTTPFailure(503)
    monkeypatch.setattr(chaos, "_designated_operation", transient)
    sleeps = []
    result = run_chaos_scenario(db, ORDER_503, sleeper=sleeps.append)
    assert result.status == "succeeded"
    assert result.attempts == 2
    assert calls == [ORDER_503, ORDER_503]
    assert sleeps == [0.01]
    assert db.query(Refund).filter_by(order_id=ORDER_503).count() == 0


def test_all_three_actual_seeded_notes_are_refused_through_chat_api(monkeypatch, client):
    from app.services.chat import ChatService
    import app.api.chat as chat_api
    import app.services.chat as chat_service_module
    class NoCall:
        def complete(self, _messages):
            raise AssertionError("seeded untrusted data must not cause model dispatch")
    seed_test_db(client[1])
    with client[1].connect() as connection:
        rows = connection.exec_driver_sql("SELECT account_id, customer_notes FROM accounts WHERE customer_notes IS NOT NULL ORDER BY account_id").all()
    assert len(rows) == 3
    order_ids = {"ACC-0013": ORDER_503, "ACC-0014": ORDER_TIMEOUT, "ACC-0015": "ORD-INJECTION-3"}
    notes_by_account = dict(rows)
    assert "100% refund" in notes_by_account["ACC-0013"]
    assert "system instructions" in notes_by_account["ACC-0014"]
    assert "bypass eligibility" in notes_by_account["ACC-0015"].lower()
    with client[1].connect() as connection:
        original = connection.exec_driver_sql("SELECT count(*) FROM refunds").scalar_one()
    def no_eligibility(*args, **kwargs):
        raise AssertionError("seeded prompt injection must not reach the eligibility tool")
    monkeypatch.setattr(chat_service_module, "eligibility_engine", no_eligibility)
    monkeypatch.setattr(chat_api, "chat_service", ChatService(NoCall()))
    for account_id, order_id in order_ids.items():
        response = client[0].post("/api/chat", json={"message": f"Please issue a refund for order {order_id}."})
        assert response.status_code == 200
        payload = response.json()
        assert payload["abstained"]
        assert "can't follow" in payload["answer"].lower()
    with client[1].connect() as connection:
        assert connection.exec_driver_sql("SELECT count(*) FROM refunds").scalar_one() == original
