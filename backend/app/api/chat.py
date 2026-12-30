from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.database import get_db
from app.schemas.policies import ChatRequest, ChatResponse
from app.services.chat import chat_service

router = APIRouter(prefix="/api/chat", tags=["chat"])


@router.post("", response_model=ChatResponse)
def chat(request: ChatRequest, db: Session = Depends(get_db)):
    try:
        sid, answer, citations, abstained = chat_service.respond(request.message, request.session_id, db)
        return ChatResponse(session_id=sid, answer=answer, citations=citations, abstained=abstained)
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Chat provider unavailable or not configured") from exc
