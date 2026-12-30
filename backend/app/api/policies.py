from fastapi import APIRouter

from app.schemas.policies import PolicyEvidence, PolicyQuestion, PolicyResponse
from app.services.policy_retrieval import answer_policy_question

router = APIRouter(prefix="/api/policies", tags=["policies"])


@router.post("/answer", response_model=PolicyResponse)
def answer_policy(request: PolicyQuestion):
    result = answer_policy_question(request.question, as_of=request.as_of, context=request.context)
    return PolicyResponse(
        answer=result.answer,
        abstained=result.abstained,
        citations=list(result.citations),
        sections=[PolicyEvidence(
            document_name=section.document_name,
            heading=section.heading,
            text=section.text,
            effective_date=section.effective_date,
        ) for section in result.sections],
        missing_context=list(result.missing_context),
    )
