from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Account, Order, Refund, Shipment
from app.services.policy_retrieval import load_policy_sections
from app.tools.schemas import (EligibilityDecision, EligibilityInput, OrderId,
                               OrderLookupResult, RefundExecutionInput,
                               RefundExecutionResult, RequestedAction)

def _eligibility_citations(action: RequestedAction, enterprise: bool = False, fraud_hold: bool = False) -> list[str]:
    wanted = {"standard_return_window"} if action == RequestedAction.RETURN else {"refund_standard", "standard_return_window"}
    if enterprise:
        wanted.add("enterprise_refund_exception")
    if fraud_hold:
        wanted.add("fraud_review_updates")
    return [f"[{s.document_name} — {s.heading}]" for s in load_policy_sections() if s.rule_id in wanted]


def order_lookup(db: Session, request: OrderId) -> OrderLookupResult:
    if request.order_id == "ORD-CHAOS-503":
        from app.services.chaos import chaos_mode_enabled, run_chaos_scenario
        if chaos_mode_enabled(db):
            operation = run_chaos_scenario(db, request.order_id)
            return OrderLookupResult(found=False,
                reason=f"Designated order lookup failed after {operation.attempts} bounded attempts and was escalated: {operation.detail}",
                operation_status=operation.status, operation_attempts=operation.attempts)
    order = db.get(Order, request.order_id)
    if order is None:
        return OrderLookupResult(found=False, reason="Order not found")
    shipment = db.scalar(select(Shipment).where(Shipment.order_id == order.order_id))
    account = db.get(Account, order.account_id)
    refunds = list(db.scalars(select(Refund).where(Refund.order_id == order.order_id).order_by(Refund.created_at)))
    return OrderLookupResult(
        found=True,
        order={"order_id": order.order_id, "order_date": order.order_date, "order_status": order.order_status,
               "total_amount": order.total_amount, "currency": order.currency, "product_name": order.product_name,
               "product_sku": order.product_sku, "quantity": order.quantity},
        account={"account_id": account.account_id, "tier": account.tier,
                 "fraud_hold": account.fraud_hold} if account else None,
        shipment={"shipment_id": shipment.shipment_id, "status": shipment.status, "carrier": shipment.carrier,
                  "tracking_number": shipment.tracking_number, "delivered_at": shipment.delivered_at,
                  "return_requested_at": shipment.return_requested_at,
                  "return_delivered_at": shipment.return_delivered_at,
                  "return_inspection_status": shipment.return_inspection_status} if shipment else None,
        past_refunds=[{"refund_id": r.refund_id, "amount": r.amount, "status": r.status, "created_at": r.created_at} for r in refunds],
    )


def eligibility_engine(db: Session, request: EligibilityInput, *, today: date | None = None) -> EligibilityDecision:
    if request.order_id == "ORD-CHAOS-503":
        from app.services.chaos import chaos_mode_enabled, run_chaos_scenario
        if chaos_mode_enabled(db):
            operation = run_chaos_scenario(db, request.order_id)
            return EligibilityDecision(eligible=False, order_id=request.order_id,
                action=request.requested_action, reasons=[operation.detail])
    order = db.get(Order, request.order_id)
    reasons: list[str] = []
    if order is None:
        return EligibilityDecision(eligible=False, order_id=request.order_id, action=request.requested_action,
                                  reasons=["Order not found"], citations=_eligibility_citations(request.requested_action))
    shipment = db.scalar(select(Shipment).where(Shipment.order_id == order.order_id))
    account = db.get(Account, order.account_id)
    refunds = list(db.scalars(select(Refund).where(Refund.order_id == order.order_id)))
    refunded = sum((r.amount for r in refunds if r.status.lower() not in {"failed", "rejected", "cancelled"}), Decimal("0.00"))
    remaining = max(Decimal("0.00"), order.total_amount - refunded)
    if request.requested_action == RequestedAction.RETURN:
        if shipment is None or shipment.status.lower() != "delivered" or shipment.delivered_at is None:
            reasons.append("Return eligibility requires a delivered shipment")
        else:
            delivered_date = shipment.delivered_at.date()
            requested_date = shipment.return_requested_at.date() if shipment.return_requested_at else (today or date.today())
            if (requested_date - delivered_date).days < 0 or (requested_date - delivered_date).days > 30:
                reasons.append("The standard 30-calendar-day return window has expired")
        eligible = not reasons
    else:
        if account is None:
            reasons.append("Verified account information is unavailable")
        elif account.fraud_hold:
            reasons.append("Account is on a Trust and Safety hold; specialist review is required before refund approval")
        if shipment is None or shipment.status.lower() != "delivered" or shipment.delivered_at is None:
            reasons.append("Refund eligibility requires a delivered order")
        elif shipment.return_requested_at is None:
            reasons.append("No return request is recorded")
        elif (shipment.return_requested_at.date() - shipment.delivered_at.date()).days < 0 or (shipment.return_requested_at.date() - shipment.delivered_at.date()).days > 30:
            reasons.append("The return request is outside the 30-calendar-day eligibility window")
        enterprise_exception = bool(
            account and account.tier.lower() == "enterprise" and not account.fraud_hold and order is not None
            and shipment and shipment.return_delivered_at is not None
        )
        if shipment and not enterprise_exception:
            if shipment.return_delivered_at is None:
                reasons.append("Return must be recorded as delivered to the returns facility")
            if (shipment.return_inspection_status or "").lower() != "passed":
                reasons.append("Return must pass inspection before refund approval")
        if remaining <= 0:
            reasons.append("No refundable balance remains after previous refunds")
        eligible = not reasons
    return EligibilityDecision(eligible=eligible, order_id=order.order_id, action=request.requested_action,
                               currency=order.currency, remaining_refundable=remaining, reasons=reasons or ["Eligible under current backend rules"],
                               citations=_eligibility_citations(
                                   request.requested_action,
                                   bool(request.requested_action == RequestedAction.REFUND and account and account.tier.lower() == "enterprise"),
                                   bool(request.requested_action == RequestedAction.REFUND and account and account.fraud_hold)))


def refund_executor(db: Session, request: RefundExecutionInput) -> RefundExecutionResult:
    """Execute within a database-level write transaction (not a process mutex)."""
    bind = db.get_bind()
    if bind.dialect.name == "sqlite":
        with bind.connect() as connection:
            connection.exec_driver_sql("BEGIN IMMEDIATE")
            tx_db = Session(bind=connection, expire_on_commit=False)
            try:
                result = _refund_executor_locked(tx_db, request)
                tx_db.commit()
                connection.commit()
                return result
            except Exception:
                tx_db.rollback()
                raise
            finally:
                tx_db.close()
    with Session(bind=bind, expire_on_commit=False) as tx_db:
        with tx_db.begin():
            tx_db.scalar(select(Order).where(Order.order_id == request.order_id).with_for_update())
            return _refund_executor_locked(tx_db, request)


def _refund_executor_locked(db: Session, request: RefundExecutionInput) -> RefundExecutionResult:
    prior_key = db.scalar(select(Refund).where(Refund.idempotency_key == request.idempotency_key))
    if prior_key:
        if prior_key.order_id != request.order_id:
            return RefundExecutionResult(success=False, order_id=request.order_id, status="rejected",
                reason="Idempotency key is already associated with a different order")
        return RefundExecutionResult(success=True, duplicate=True, refund_id=prior_key.refund_id,
            order_id=prior_key.order_id, amount=prior_key.amount, status=prior_key.status, reason="Idempotent replay")
    decision = eligibility_engine(db, EligibilityInput(order_id=request.order_id, requested_action=RequestedAction.REFUND))
    if not decision.eligible:
        return RefundExecutionResult(success=False, order_id=request.order_id, currency=decision.currency,
            status="rejected", reason="; ".join(decision.reasons))
    if request.approved_amount > decision.remaining_refundable:
        return RefundExecutionResult(success=False, order_id=request.order_id, currency=decision.currency,
            status="rejected", reason="Approved amount exceeds remaining refundable balance")
    refund = Refund(refund_id=f"RFD-{uuid4().hex[:12].upper()}", order_id=request.order_id,
                    amount=request.approved_amount, status="pending", idempotency_key=request.idempotency_key,
                    created_at=datetime.now(UTC).replace(tzinfo=None))
    db.add(refund)
    db.flush()
    return RefundExecutionResult(success=True, refund_id=refund.refund_id, order_id=refund.order_id,
        amount=refund.amount, currency=decision.currency, status=refund.status)
