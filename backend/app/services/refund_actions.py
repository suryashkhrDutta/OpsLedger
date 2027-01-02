from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy.orm import Session

from app.models import Order, PendingRefundAction
from app.services.chaos import ORDER_TIMEOUT, chaos_mode_enabled, run_chaos_scenario
from app.tools.operations import eligibility_engine, refund_executor
from app.tools.schemas import EligibilityInput, RefundExecutionInput, RequestedAction

ACTION_TTL = timedelta(minutes=15)


def prepare_refund_action(db: Session, order_id: str) -> PendingRefundAction:
    order = db.get(Order, order_id)
    decision = eligibility_engine(db, EligibilityInput(order_id=order_id, requested_action=RequestedAction.REFUND))
    if not decision.eligible or order is None:
        raise ValueError("Refund is not eligible: " + "; ".join(decision.reasons))
    action = PendingRefundAction(action_id=str(uuid4()), order_id=order_id,
        amount=decision.remaining_refundable, currency=order.currency,
        reason="Eligible refund; awaiting explicit customer confirmation",
        idempotency_key=f"refund-action:{uuid4()}", status="pending",
        expires_at=datetime.now(UTC).replace(tzinfo=None) + ACTION_TTL,
        created_at=datetime.now(UTC).replace(tzinfo=None))
    db.add(action)
    db.commit()
    db.refresh(action)
    return action


def confirm_refund_action(db: Session, action_id: str) -> PendingRefundAction:
    action = db.get(PendingRefundAction, action_id)
    if action is None:
        raise ValueError("Pending refund action not found")
    if action.status in {"confirmed", "compensated_escalated", "failed_escalated"}:
        return action
    if action.status != "pending":
        raise ValueError(f"Pending refund action is {action.status}")
    if datetime.now(UTC).replace(tzinfo=None) >= action.expires_at:
        action.status = "expired"
        db.commit()
        raise ValueError("Pending refund action expired")
    decision = eligibility_engine(db, EligibilityInput(order_id=action.order_id, requested_action=RequestedAction.REFUND))
    if not decision.eligible or action.amount > decision.remaining_refundable:
        action.status = "rejected"
        db.commit()
        raise ValueError("Refund eligibility or balance changed; prepare a new action")
    if action.order_id == ORDER_TIMEOUT and chaos_mode_enabled(db):
        operation = run_chaos_scenario(db, action.order_id, approved_action_id=action.action_id)
        action.status = operation.status
        action.result_detail = operation.detail
        db.commit()
        db.refresh(action)
        return action
    result = refund_executor(db, RefundExecutionInput(order_id=action.order_id,
        approved_amount=action.amount, idempotency_key=action.idempotency_key))
    if not result.success:
        action.status = "rejected"
        db.commit()
        raise ValueError(result.reason or "Refund execution rejected")
    action.status = "confirmed"
    action.refund_id = result.refund_id
    db.commit()
    db.refresh(action)
    return action


def cancel_refund_action(db: Session, action_id: str) -> PendingRefundAction:
    action = db.get(PendingRefundAction, action_id)
    if action is None:
        raise ValueError("Pending refund action not found")
    if action.status == "cancelled":
        return action
    if action.status != "pending":
        raise ValueError(f"Pending refund action is {action.status}")
    action.status = "cancelled"
    db.commit()
    db.refresh(action)
    return action
