from sqlalchemy import inspect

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
