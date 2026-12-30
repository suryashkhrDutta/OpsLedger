from sqlalchemy import inspect, text

from app.database import init_db, make_engine


def test_existing_phase4_predecessor_database_migrates_without_data_loss(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'legacy.db'}")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE accounts (account_id VARCHAR(32) PRIMARY KEY, name VARCHAR(120) NOT NULL, email VARCHAR(255) NOT NULL UNIQUE, tier VARCHAR(20) NOT NULL, created_at DATETIME NOT NULL)"))
        conn.execute(text("CREATE TABLE orders (order_id VARCHAR(32) PRIMARY KEY, account_id VARCHAR(32) NOT NULL, order_date DATE NOT NULL, order_status VARCHAR(24) NOT NULL, total_amount NUMERIC(10,2) NOT NULL, currency VARCHAR(3) NOT NULL, product_name VARCHAR(160) NOT NULL, product_sku VARCHAR(40) NOT NULL, quantity INTEGER NOT NULL)"))
        conn.execute(text("CREATE TABLE shipments (shipment_id VARCHAR(32) PRIMARY KEY, order_id VARCHAR(32) NOT NULL UNIQUE, status VARCHAR(24) NOT NULL, carrier VARCHAR(60) NOT NULL, tracking_number VARCHAR(80) NOT NULL UNIQUE, shipped_at DATETIME NULL, estimated_delivery DATE NULL, delivered_at DATETIME NULL)"))
        conn.execute(text("CREATE TABLE refunds (refund_id VARCHAR(32) PRIMARY KEY, order_id VARCHAR(32) NOT NULL, amount NUMERIC(10,2) NOT NULL, status VARCHAR(24) NOT NULL, idempotency_key VARCHAR(100) NOT NULL UNIQUE, created_at DATETIME NOT NULL)"))
        conn.execute(text("INSERT INTO accounts VALUES ('ACC-OLD', 'Old Account', 'old@example.test', 'Plus', '2025-01-01')"))
        conn.execute(text("INSERT INTO orders VALUES ('ORD-OLD', 'ACC-OLD', '2025-01-01', 'delivered', 12.00, 'USD', 'Old item', 'OLD-1', 1)"))
        conn.execute(text("INSERT INTO shipments VALUES ('SHP-OLD', 'ORD-OLD', 'delivered', 'Carrier', 'TRACK-OLD', NULL, NULL, '2025-01-02')"))
        conn.execute(text("INSERT INTO refunds VALUES ('RFD-OLD', 'ORD-OLD', 1.00, 'completed', 'legacy-key', '2025-01-03')"))
    init_db(engine)
    with engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM accounts")).scalar_one() == 1
        assert conn.execute(text("SELECT count(*) FROM orders")).scalar_one() == 1
        assert conn.execute(text("SELECT count(*) FROM shipments")).scalar_one() == 1
        assert conn.execute(text("SELECT count(*) FROM refunds")).scalar_one() == 1
        assert conn.execute(text("SELECT fraud_hold FROM accounts WHERE account_id='ACC-OLD'")).scalar_one() in (0, False)
        assert conn.execute(text("SELECT return_inspection_status FROM shipments WHERE shipment_id='SHP-OLD'")).scalar_one() == "pending"
    assert {"fraud_hold"}.issubset({c["name"] for c in inspect(engine).get_columns("accounts")})
    engine.dispose()
