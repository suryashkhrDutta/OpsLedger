from fastapi import APIRouter, HTTPException

from app.schemas.policies import ChatRequest, ChatResponse
from app.services.chat import chat_service

router = APIRouter(prefix="/api/chat", tags=["chat"])


@router.post("", response_model=ChatResponse)
def chat(request: ChatRequest):
    try:
        sid, answer, citations, abstained = chat_service.respond(request.message, request.session_id)
        return ChatResponse(session_id=sid, answer=answer, citations=citations, abstained=abstained)
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Chat provider unavailable or not configured") from exc
