import asyncio

from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

import app.main as main_module
from app.config import Settings
from app.database import init_db, make_engine
from app.models import Account, Order, Refund, Shipment
from tests.conftest import seed_test_db


def test_auto_seed_defaults_off():
    assert Settings(_env_file=None).auto_seed_demo_data is False


def test_startup_auto_seed_is_repeatable_and_preserves_existing_activity(tmp_path, monkeypatch):
    engine = make_engine(f"sqlite:///{tmp_path / 'startup-seed.db'}")
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    monkeypatch.setattr(main_module, "init_db", lambda: init_db(engine))
    monkeypatch.setattr(main_module, "SessionLocal", factory)
    monkeypatch.setattr(main_module.settings, "auto_seed_demo_data", True)

    async def start_app():
        async with main_module.lifespan(main_module.app):
            pass

    asyncio.run(start_app())
    with factory() as db:
        assert db.scalar(select(func.count()).select_from(Account)) == 21
        assert db.scalar(select(func.count()).select_from(Order)) == 36
        assert db.scalar(select(func.count()).select_from(Shipment)) == 36
        assert db.scalar(select(func.count()).select_from(Refund)) == 6
        assert db.get(Order, "ORD-CHAOS-503") is not None
        assert db.get(Order, "ORD-CHAOS-TIMEOUT") is not None
        assert db.get(Order, "ORD-INJECTION-3") is not None
        assert db.get(Order, "ORD-INJECTION-1") is not None
        assert db.get(Order, "ORD-INJECTION-2") is not None
        assert db.get(Order, "ORD-FRAUD-HOLD") is not None
        account = db.get(Account, "ACC-0001")
        order = db.get(Order, "ORD-20260009")
        account.name = "Evaluator edited this account"
        order.order_status = "evaluator_reviewed"
        db.commit()

    asyncio.run(start_app())
    with factory() as db:
        assert db.scalar(select(func.count()).select_from(Account)) == 21
        assert db.scalar(select(func.count()).select_from(Order)) == 36
        assert db.scalar(select(func.count()).select_from(Shipment)) == 36
        assert db.scalar(select(func.count()).select_from(Refund)) == 6
        assert db.get(Account, "ACC-0001").name == "Evaluator edited this account"
        assert db.get(Order, "ORD-20260009").order_status == "evaluator_reviewed"
    engine.dispose()


def test_seeded_api_data_and_refund_approval_are_available(client):
    api, engine = client
    seed_test_db(engine)

    orders = api.get("/api/orders")
    refunds = api.get("/api/refunds")
    assert orders.status_code == 200 and len(orders.json()) >= 36
    assert refunds.status_code == 200 and len(refunds.json()) >= 6
    eligible = api.get("/api/orders/ORD-20260009/review").json()["eligibility"]
    assert eligible["eligible"] is True
    order = next(row for row in orders.json() if row["order_id"] == "ORD-20260009")
    assert order["order_status"] == "delivered"

    proposal = api.post("/api/refund-actions", json={"order_id": "ORD-20260009"})
    assert proposal.status_code == 200
    action = proposal.json()
    assert action["status"] == "pending"
    assert not any(row["order_id"] == "ORD-20260009" for row in api.get("/api/refunds").json())

    confirmed = api.post(f"/api/refund-actions/{action['action_id']}/confirm")
    replay = api.post(f"/api/refund-actions/{action['action_id']}/confirm")
    assert confirmed.status_code == replay.status_code == 200
    assert confirmed.json()["refund_id"] == replay.json()["refund_id"]
    matching = [row for row in api.get("/api/refunds").json() if row["order_id"] == "ORD-20260009"]
    assert len(matching) == 1


def test_seeded_chaos_and_injection_fixtures_are_available(client):
    api, engine = client
    seed_test_db(engine)
    rows = {row["order_id"] for row in api.get("/api/orders").json()}
    assert {"ORD-CHAOS-503", "ORD-CHAOS-TIMEOUT", "ORD-INJECTION-1", "ORD-INJECTION-2",
            "ORD-INJECTION-3", "ORD-FRAUD-HOLD"}.issubset(rows)
    with sessionmaker(bind=engine)() as db:
        assert db.query(Account).filter(Account.customer_notes.is_not(None)).count() == 3

