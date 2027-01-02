from datetime import date
from decimal import Decimal

from pydantic import BaseModel, Field


class PolicyQuestion(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    as_of: date | None = None
    context: dict[str, str] = Field(default_factory=dict)


class PolicyEvidence(BaseModel):
    document_name: str
    heading: str
    text: str
    effective_date: date | None = None


class PolicyResponse(BaseModel):
    answer: str
    abstained: bool
    citations: list[str]
    sections: list[PolicyEvidence]
    missing_context: list[str] = Field(default_factory=list)


class ChatRequest(BaseModel):
    session_id: str | None = None
    message: str = Field(min_length=1, max_length=4000)


class RefundApprovalProposal(BaseModel):
    order_id: str
    amount: Decimal
    currency: str
    reason: str


class ChatResponse(BaseModel):
    session_id: str
    answer: str
    citations: list[str] = Field(default_factory=list)
    abstained: bool = False
    approval_required: bool = False
    approval_proposal: RefundApprovalProposal | None = None
    agent_mode: str = "deterministic_backend"
