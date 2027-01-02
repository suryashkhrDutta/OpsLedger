from sqlalchemy import inspect
from app.config import Settings

from tests.conftest import seed_test_db


def test_database_initialization(client):
    _, engine = client
    assert {"accounts", "orders", "shipments", "refunds"}.issubset(set(inspect(engine).get_table_names()))


def test_health(client):
    response = client[0].get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_orders_endpoint(client):
    seed_test_db(client[1])
    response = client[0].get("/api/orders")
    assert response.status_code == 200
    assert len(response.json()) >= 25
    assert {"order_id", "product_name", "total_amount"}.issubset(response.json()[0])


def test_refunds_endpoint(client):
    seed_test_db(client[1])
    response = client[0].get("/api/refunds")
    assert response.status_code == 200
    assert len(response.json()) >= 1
    assert {"refund_id", "order_id", "idempotency_key"}.issubset(response.json()[0])


def test_seed_data_count(client):
    seed_test_db(client[1])
    response = client[0].get("/api/orders")
    assert len(response.json()) >= 25


def test_cors_origins_use_environment_allowlist():
    configured = Settings(_env_file=None, frontend_origin="https://fallback.invalid",
                          cors_allowed_origins="https://ops.example, https://preview.example/")
    assert configured.allowed_origins == ["https://ops.example", "https://preview.example"]
    local = Settings(_env_file=None, frontend_origin="http://localhost:5173", cors_allowed_origins="")
    assert local.allowed_origins == ["http://localhost:5173", "http://127.0.0.1:5173"]


def test_local_cors_preflight_matches_frontend_origin(client):
    response = client[0].options("/api/orders", headers={
        "Origin": "http://localhost:5173",
        "Access-Control-Request-Method": "GET",
    })
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"


def test_order_review_matches_table_lookup_and_eligibility_for_20260030(client):
    seed_test_db(client[1])
    api = client[0]
    table_order = next(row for row in api.get("/api/orders").json() if row["order_id"] == "ORD-20260030")
    review = api.get("/api/orders/ORD-20260030/review")
    assert review.status_code == 200
    data = review.json()
    assert data["lookup"]["order"]["order_id"] == table_order["order_id"]
    assert data["lookup"]["order"]["order_status"] == table_order["order_status"]
    assert data["lookup"]["order"]["total_amount"] == str(table_order["total_amount"])
    assert data["lookup"]["shipment"]["status"] == "exception"
    assert data["lookup"]["shipment"]["return_delivered_at"] is None
    assert data["eligibility"]["remaining_refundable"] == "109.00"
    assert data["eligibility"]["eligible"] is False


def test_chat_returns_structured_human_approval_proposal_only_when_eligible(client, monkeypatch):
    from app.services.chat import ChatService
    import app.api.chat as chat_api
    class NoCall:
        def complete(self, _messages):
            raise AssertionError("deterministic order eligibility should not call the policy model")
    monkeypatch.setattr(chat_api, "chat_service", ChatService(NoCall()))
    seed_test_db(client[1])
    api = client[0]
    eligible = api.post("/api/chat", json={"message": "Can I get a refund for ORD-20260009?"})
    assert eligible.status_code == 200
    payload = eligible.json()
    assert payload["approval_required"] is True
    assert payload["approval_proposal"] == {
        "order_id": "ORD-20260009", "amount": "129.50", "currency": "USD",
        "reason": "Backend eligibility check passed; explicit user confirmation is required.",
    }
    assert len([row for row in api.get("/api/refunds").json() if row["order_id"] == "ORD-20260009"]) == 0

    ineligible = api.post("/api/chat", json={"message": "Can I get a refund for ORD-20260030?"})
    assert ineligible.status_code == 200
    assert ineligible.json()["approval_required"] is False
    assert ineligible.json()["approval_proposal"] is None


def test_provider_readiness_never_exposes_credentials(client, monkeypatch):
    from app.config import settings
    monkeypatch.setattr(settings, "groq_api_key", "do-not-return-this-secret")
    monkeypatch.setattr(settings, "groq_model", "configured-model")
    response = client[0].get("/api/provider/readiness")
    assert response.status_code == 200
    assert response.json() == {"configured": True, "status": "configured", "model": "configured-model"}
    assert "do-not-return-this-secret" not in response.text
