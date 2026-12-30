from datetime import date
from decimal import Decimal

from pydantic import BaseModel, ConfigDict


class OrderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    order_id: str
    account_id: str
    order_date: date
    order_status: str
    total_amount: Decimal
    currency: str
    product_name: str
    product_sku: str
    quantity: int
