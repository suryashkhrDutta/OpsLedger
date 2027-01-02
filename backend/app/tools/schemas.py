from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, StrictStr


class OrderId(BaseModel):
    order_id: StrictStr = Field(pattern=r"^ORD-[A-Za-z0-9-]+$")


class RequestedAction(StrEnum):
    RETURN = "return"
    REFUND = "refund"


class OrderLookupResult(BaseModel):
    found: bool
    order: dict | None = None
    account: dict | None = None
    shipment: dict | None = None
    past_refunds: list[dict] = Field(default_factory=list)
    reason: str | None = None
    operation_status: str | None = None
    operation_attempts: int | None = None


class EligibilityInput(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)
    order_id: StrictStr = Field(pattern=r"^ORD-[A-Za-z0-9-]+$")
    requested_action: RequestedAction


class EligibilityDecision(BaseModel):
    eligible: bool
    order_id: str
    action: RequestedAction
    currency: str | None = None
    requested_amount: Decimal | None = None
    remaining_refundable: Decimal = Decimal("0.00")
    reasons: list[str]
    citations: list[str] = Field(default_factory=list)


class RefundExecutionInput(BaseModel):
    order_id: StrictStr = Field(pattern=r"^ORD-[A-Za-z0-9-]+$")
    approved_amount: Decimal = Field(gt=0, max_digits=10, decimal_places=2)
    idempotency_key: StrictStr = Field(min_length=8, max_length=100)


class RefundExecutionResult(BaseModel):
    success: bool
    duplicate: bool = False
    refund_id: str | None = None
    order_id: str
    amount: Decimal | None = None
    currency: str | None = None
    status: str
    reason: str | None = None
