from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.database import get_db
from app.schemas.refund_actions import PrepareRefundRequest, RefundActionOut, RefundActionDecision
from app.services.refund_actions import cancel_refund_action, confirm_refund_action, prepare_refund_action

router = APIRouter(prefix="/api/refund-actions", tags=["refund actions"])


@router.post("", response_model=RefundActionOut)
def prepare(request: PrepareRefundRequest, db: Session = Depends(get_db)):
    try:
        return prepare_refund_action(db, request.order_id)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/{action_id}/confirm", response_model=RefundActionOut)
def confirm(action_id: str, db: Session = Depends(get_db)):
    try:
        return confirm_refund_action(db, action_id)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/{action_id}/cancel", response_model=RefundActionOut)
def cancel(action_id: str, db: Session = Depends(get_db)):
    try:
        return cancel_refund_action(db, action_id)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
