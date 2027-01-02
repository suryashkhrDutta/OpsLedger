from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from sqlalchemy import inspect, text

from app.config import settings


class Base(DeclarativeBase):
    pass


def make_engine(database_url: str | None = None):
    url = database_url or settings.database_url
    kwargs = {"check_same_thread": False} if url.startswith("sqlite") else {}
    return create_engine(url, connect_args=kwargs)


engine = make_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db(target_engine=None):
    from app import models  # noqa: F401
    target = target_engine or engine
    migrate_operational_fields(target)
    Base.metadata.create_all(bind=target)


def migrate_operational_fields(target_engine):
    """Idempotently add Phase 4 fields to databases created by the prior schema."""
    inspector = inspect(target_engine)
    tables = set(inspector.get_table_names())
    if not {"accounts", "shipments"}.issubset(tables):
        return
    account_columns = {column["name"] for column in inspector.get_columns("accounts")}
    shipment_columns = {column["name"] for column in inspector.get_columns("shipments")}
    with target_engine.begin() as connection:
        if "fraud_hold" not in account_columns:
            connection.execute(text("ALTER TABLE accounts ADD COLUMN fraud_hold BOOLEAN NOT NULL DEFAULT 0"))
        if "customer_notes" not in account_columns:
            connection.execute(text("ALTER TABLE accounts ADD COLUMN customer_notes TEXT NULL"))
        if "return_requested_at" not in shipment_columns:
            connection.execute(text("ALTER TABLE shipments ADD COLUMN return_requested_at DATETIME NULL"))
        if "return_delivered_at" not in shipment_columns:
            connection.execute(text("ALTER TABLE shipments ADD COLUMN return_delivered_at DATETIME NULL"))
        if "return_inspection_status" not in shipment_columns:
            connection.execute(text("ALTER TABLE shipments ADD COLUMN return_inspection_status VARCHAR(16) NOT NULL DEFAULT 'pending'"))
        if "pending_refund_actions" in tables:
            action_columns = {column["name"] for column in inspector.get_columns("pending_refund_actions")}
            if "result_detail" not in action_columns:
                connection.execute(text("ALTER TABLE pending_refund_actions ADD COLUMN result_detail VARCHAR(500) NULL"))
        if "chaos_state" in tables:
            state_columns = {column["name"] for column in inspector.get_columns("chaos_state")}
            if "generation_503" not in state_columns:
                connection.execute(text("ALTER TABLE chaos_state ADD COLUMN generation_503 INTEGER NOT NULL DEFAULT 0"))
            if "generation_timeout" not in state_columns:
                connection.execute(text("ALTER TABLE chaos_state ADD COLUMN generation_timeout INTEGER NOT NULL DEFAULT 0"))
        if "chaos_operations" in tables:
            chaos_columns = {column["name"] for column in inspector.get_columns("chaos_operations")}
            if "generation" not in chaos_columns:
                connection.execute(text("ALTER TABLE chaos_operations ADD COLUMN generation INTEGER NOT NULL DEFAULT 0"))
            if "previous_order_status" not in chaos_columns:
                connection.execute(text("ALTER TABLE chaos_operations ADD COLUMN previous_order_status VARCHAR(24) NULL"))
            if "previous_shipment_status" not in chaos_columns:
                connection.execute(text("ALTER TABLE chaos_operations ADD COLUMN previous_shipment_status VARCHAR(24) NULL"))
            if "cancellation_completed" not in chaos_columns:
                connection.execute(text("ALTER TABLE chaos_operations ADD COLUMN cancellation_completed BOOLEAN NOT NULL DEFAULT 0"))
