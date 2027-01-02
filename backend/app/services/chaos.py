"""Deterministic, opt-in chaos scenarios restricted to documented fixture orders."""
import logging
import time
from datetime import UTC, datetime
from uuid import NAMESPACE_URL, uuid5

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy import select

from app.models import ChaosOperation, ChaosState, Order, PendingRefundAction, Shipment

log = logging.getLogger("opsledger.chaos")
ORDER_503 = "ORD-CHAOS-503"
ORDER_TIMEOUT = "ORD-CHAOS-TIMEOUT"
MAX_ATTEMPTS = 3
MAX_TOOL_LOOPS = 4


class SimulatedHTTPFailure(Exception):
    def __init__(self, status_code: int):
        super().__init__(f"simulated HTTP {status_code}")
        self.status_code = status_code


def _designated_operation(order_id: str) -> None:
    """Stand-in for the backend operation that is deliberately fault-injected."""
    if order_id == ORDER_503:
        raise SimulatedHTTPFailure(503)


def _simulated_refund_operation(order_id: str) -> None:
    if order_id == ORDER_TIMEOUT:
        raise TimeoutError("simulated refund timeout")


def set_chaos_mode(db: Session, enabled: bool) -> bool:
    state = db.get(ChaosState, 1)
    if state is None:
        state = ChaosState(id=1, enabled=enabled)
        db.add(state)
    else:
        state.enabled = enabled
    db.commit()
    return enabled


def chaos_mode_enabled(db: Session) -> bool:
    state = db.get(ChaosState, 1)
    return bool(state and state.enabled)


def recover_interrupted_chaos_operations(db: Session) -> int:
    """Resolve persisted in-flight operations after a process restart."""
    operations = db.scalars(select(ChaosOperation).where(ChaosOperation.status == "running")).all()
    recovered = 0
    for operation in operations:
        if operation.scenario == "cancel_then_refund_timeout" and operation.previous_order_status:
            order = db.get(Order, operation.order_id)
            if order is not None:
                order.order_status = operation.previous_order_status
            shipment = db.scalar(select(Shipment).where(Shipment.order_id == operation.order_id))
            if shipment is not None and operation.previous_shipment_status:
                shipment.status = operation.previous_shipment_status
            operation.status = "compensated_escalated"
            operation.detail = "Process stopped during refund timeout handling; prior order status restored and case escalated."
        else:
            operation.status = "failed_escalated"
            operation.detail = "Process stopped during operation; no success recorded and case escalated."
        recovered += 1
    if recovered:
        db.commit()
        log.warning("Recovered interrupted chaos operations count=%s", recovered)
    return recovered


def reset_chaos_scenario(db: Session, order_id: str) -> int:
    if order_id not in {ORDER_503, ORDER_TIMEOUT}:
        raise ValueError("Chaos reset is restricted to designated synthetic test orders")
    state = db.get(ChaosState, 1)
    if state is None:
        state = ChaosState(id=1, enabled=False)
        db.add(state)
        db.flush()
    running = db.scalar(select(ChaosOperation).where(
        ChaosOperation.order_id == order_id, ChaosOperation.status == "running"))
    if running:
        raise ValueError("Cannot reset a running Chaos Mode operation")
    if order_id == ORDER_503:
        state.generation_503 += 1
        generation = state.generation_503
    else:
        state.generation_timeout += 1
        generation = state.generation_timeout
    db.commit()
    log.info("Chaos scenario reset order_id=%s generation=%s", order_id, generation)
    return generation


def run_chaos_scenario(db: Session, order_id: str, *, sleeper=time.sleep,
                       approved_action_id: str | None = None) -> ChaosOperation:
    if not chaos_mode_enabled(db):
        raise ValueError("Chaos Mode is disabled")
    if order_id not in {ORDER_503, ORDER_TIMEOUT}:
        raise ValueError("Chaos Mode is restricted to designated test orders")
    order = db.get(Order, order_id)
    if order is None:
        raise ValueError("Chaos fixture order is missing; run the seed script")
    if order_id == ORDER_TIMEOUT:
        approved_action = db.get(PendingRefundAction, approved_action_id) if approved_action_id else None
        if not approved_action or approved_action.order_id != order_id or approved_action.status != "pending":
            raise ValueError("Timeout Chaos Mode requires a pending refund action being explicitly confirmed")
    state = db.get(ChaosState, 1)
    generation = (state.generation_503 if order_id == ORDER_503 else state.generation_timeout) if state else 0
    # Generation zero retains the original stable ID for existing databases.
    operation_key = f"opsledger-chaos:{order_id}" if generation == 0 else f"opsledger-chaos:{order_id}:{generation}"
    operation_id = str(uuid5(NAMESPACE_URL, operation_key))
    existing = db.get(ChaosOperation, operation_id)
    if existing is not None:
        return existing
    operation = ChaosOperation(operation_id=operation_id, order_id=order_id,
        scenario="temporary_503" if order_id == ORDER_503 else "cancel_then_refund_timeout",
        status="running", attempts=0, generation=generation, detail="Scenario started", created_at=datetime.now(UTC).replace(tzinfo=None))
    db.add(operation)
    try:
        db.commit()
    except IntegrityError:
        # Another request won the unique primary-key insert. Return its operation.
        db.rollback()
        existing = db.get(ChaosOperation, operation_id)
        if existing is not None:
            return existing
        raise
    try:
        if order_id == ORDER_503:
            # The retry budget is also bounded by the global tool-loop cap. Keep
            # this limit in the service so callers cannot create an unbounded loop.
            attempt_limit = min(MAX_ATTEMPTS, MAX_TOOL_LOOPS)
            for attempt in range(1, attempt_limit + 1):
                operation.attempts = attempt
                operation.detail = f"Simulated HTTP 503; retry {attempt}/{attempt_limit}"
                db.commit()
                try:
                    _designated_operation(order_id)
                except SimulatedHTTPFailure as exc:
                    if exc.status_code != 503:
                        raise
                else:
                    operation.status = "succeeded"
                    operation.detail = "Designated operation succeeded."
                    break
                if attempt < attempt_limit:
                    sleeper(0.01 * (2 ** (attempt - 1)))
            if operation.status != "succeeded":
                operation.status = "failed_escalated"
                operation.detail = f"Temporary 503 persisted after {attempt_limit} attempts; escalated. No refund created."
        else:
            previous_status = order.order_status
            shipment = db.scalar(select(Shipment).where(Shipment.order_id == order_id))
            previous_shipment_status = shipment.status if shipment else None
            operation.previous_order_status = previous_status
            operation.previous_shipment_status = previous_shipment_status
            order.order_status = "cancelled"
            if shipment is not None:
                shipment.status = "cancelled"
            operation.attempts = 1
            operation.detail = "Shipment/order cancellation succeeded; refund attempt started"
            operation.cancellation_completed = True
            db.commit()
            try:
                _simulated_refund_operation(order_id)
            except TimeoutError:
                # Safe compensation for this deterministic scenario: restore the prior state and escalate.
                order.order_status = previous_status
                if shipment is not None and previous_shipment_status is not None:
                    shipment.status = previous_shipment_status
                operation.status = "compensated_escalated"
                operation.detail = "Refund timed out after cancellation; prior order and shipment statuses restored and case escalated."
            else:
                operation.status = "succeeded"
                operation.detail = "Cancellation and refund operation succeeded."
        db.commit()
    except Exception as exc:
        db.rollback()
        log.error("Chaos operation failed operation_id=%s order_id=%s error_type=%s", operation.operation_id, order_id, type(exc).__name__)
        # Preserve an inspectable escalation state after failures outside the
        # expected injected failures. Never leave the operation marked running.
        try:
            db.refresh(operation)
            operation.status = "failed_escalated"
            operation.detail = f"Operation failed unexpectedly ({type(exc).__name__}); escalated for review."
            db.commit()
        except Exception:
            db.rollback()
        raise
    log.warning("Chaos scenario completed operation_id=%s order_id=%s status=%s attempts=%s", operation.operation_id, order_id, operation.status, operation.attempts)
    return operation
