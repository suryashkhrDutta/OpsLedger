from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database import get_db
from app.schemas.orders import OrderOut
from app.services.orders import list_orders
from app.tools.operations import order_lookup, eligibility_engine
from app.tools.schemas import OrderId, EligibilityInput, RequestedAction
from fastapi import HTTPException

router = APIRouter(prefix="/api/orders", tags=["orders"])


@router.get("", response_model=list[OrderOut])
def get_orders(db: Session = Depends(get_db)):
    return list_orders(db)


@router.get("/{order_id}/review")
def review_order(order_id: str, db: Session = Depends(get_db)):
    try:
        request = OrderId(order_id=order_id)
    except Exception as exc:
        raise HTTPException(status_code=422, detail="Invalid order ID") from exc
    lookup = order_lookup(db, request)
    if not lookup.found:
        raise HTTPException(status_code=404, detail="Order not found")
    eligibility = eligibility_engine(db, EligibilityInput(order_id=order_id, requested_action=RequestedAction.REFUND))
    return {"lookup": lookup.model_dump(mode="json"), "eligibility": eligibility.model_dump(mode="json")}
