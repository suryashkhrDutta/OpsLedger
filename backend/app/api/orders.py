from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database import get_db
from app.schemas.orders import OrderOut
from app.services.orders import list_orders

router = APIRouter(prefix="/api/orders", tags=["orders"])


@router.get("", response_model=list[OrderOut])
def get_orders(db: Session = Depends(get_db)):
    return list_orders(db)
