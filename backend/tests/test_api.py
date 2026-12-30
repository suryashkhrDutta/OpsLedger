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