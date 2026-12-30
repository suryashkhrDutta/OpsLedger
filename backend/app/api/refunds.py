from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database import get_db
from app.schemas.refunds import RefundOut
from app.services.refunds import list_refunds

router = APIRouter(prefix="/api/refunds", tags=["refunds"])


@router.get("", response_model=list[RefundOut])
def get_refunds(db: Session = Depends(get_db)):
    return list_refunds(db)
