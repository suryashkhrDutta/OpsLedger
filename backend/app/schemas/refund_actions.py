from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, StrictStr


class PrepareRefundRequest(BaseModel):
    order_id: StrictStr = Field(pattern=r"^ORD-[A-Za-z0-9-]+$")


class RefundActionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    action_id: str
    order_id: str
    amount: Decimal
    currency: str
    reason: str
    status: str
    expires_at: datetime
    refund_id: str | None = None
    result_detail: str | None = None


class RefundActionDecision(BaseModel):
    action_id: str
