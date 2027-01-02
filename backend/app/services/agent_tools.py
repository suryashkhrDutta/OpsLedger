"""Allowlisted, read-only Groq tool contracts and validated dispatch."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, StrictStr
from sqlalchemy.orm import Session

from app.services.policy_retrieval import PolicyAnswer, answer_policy_question
from app.tools.operations import eligibility_engine, order_lookup
from app.tools.schemas import EligibilityInput, OrderId, RequestedAction


class StrictToolArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")


class OrderLookupArgs(StrictToolArgs):
    order_id: StrictStr = Field(pattern=r"^ORD-[A-Za-z0-9-]+$")


class EligibilityArgs(OrderLookupArgs):
    requested_action: RequestedAction


class PolicyRetrievalArgs(StrictToolArgs):
    question: StrictStr = Field(min_length=1, max_length=1000)


TOOL_DEFINITIONS = [
    {"type": "function", "function": {"name": "order_lookup", "description": "Read order, account, shipment and refund history for one order. Use for explicit order-status or order-detail questions.", "parameters": {"type": "object", "properties": {"order_id": {"type": "string", "pattern": "^ORD-[A-Za-z0-9-]+$"}}, "required": ["order_id"], "additionalProperties": False}}},
    {"type": "function", "function": {"name": "eligibility_engine", "description": "Read deterministic backend eligibility and refundable balance. This does not authorize or execute a refund.", "parameters": {"type": "object", "properties": {"order_id": {"type": "string", "pattern": "^ORD-[A-Za-z0-9-]+$"}, "requested_action": {"type": "string", "enum": ["refund", "return"]}}, "required": ["order_id", "requested_action"], "additionalProperties": False}}},
    {"type": "function", "function": {"name": "policy_retrieval", "description": "Retrieve applicable policy statements and citations for a general policy question.", "parameters": {"type": "object", "properties": {"question": {"type": "string", "minLength": 1, "maxLength": 1000}}, "required": ["question"], "additionalProperties": False}}},
]


@dataclass(frozen=True)
class ToolResult:
    name: str
    payload: dict[str, Any]
    policy_answer: PolicyAnswer | None = None


def dispatch_read_tool(name: str, raw_arguments: str | dict[str, Any], db: Session) -> ToolResult:
    """Validate model-supplied JSON and execute one explicit read-only tool."""
    import json

    arguments = json.loads(raw_arguments) if isinstance(raw_arguments, str) else raw_arguments
    if not isinstance(arguments, dict):
        raise ValueError("Tool arguments must be an object")
    if name == "order_lookup":
        request = OrderLookupArgs.model_validate(arguments)
        result = order_lookup(db, OrderId(order_id=request.order_id.upper()))
        return ToolResult(name, result.model_dump(mode="json"))
    if name == "eligibility_engine":
        request = EligibilityArgs.model_validate(arguments)
        result = eligibility_engine(db, EligibilityInput(order_id=request.order_id.upper(), requested_action=request.requested_action))
        return ToolResult(name, result.model_dump(mode="json"))
    if name == "policy_retrieval":
        request = PolicyRetrievalArgs.model_validate(arguments)
        answer = answer_policy_question(request.question)
        payload = {"answer": answer.answer, "abstained": answer.abstained,
                   "citations": list(answer.citations),
                   "sections": [{"document_name": section.document_name, "heading": section.heading,
                                 "text": section.text, "effective_date": section.effective_date.isoformat() if section.effective_date else None}
                                for section in answer.sections]}
        return ToolResult(name, payload, answer)
    raise ValueError("Requested tool is not available")
