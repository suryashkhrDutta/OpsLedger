from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Refund


def list_refunds(db: Session) -> list[Refund]:
    return list(db.scalars(select(Refund).order_by(Refund.created_at.desc(), Refund.refund_id)))
