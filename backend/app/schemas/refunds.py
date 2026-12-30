from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict


class RefundOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    refund_id: str
    order_id: str
    amount: Decimal
    status: str
    idempotency_key: str
    created_at: datetime
