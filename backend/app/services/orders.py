from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Order


def list_orders(db: Session) -> list[Order]:
    return list(db.scalars(select(Order).order_by(Order.order_date.desc(), Order.order_id)))
