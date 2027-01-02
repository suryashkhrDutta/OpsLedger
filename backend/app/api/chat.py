import logging

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.database import get_db
from app.schemas.policies import ChatRequest, ChatResponse
from app.config import settings
from app.services.chat import GroqChatClient, ProviderFailure, chat_service

router = APIRouter(prefix="/api/chat", tags=["chat"])
log = logging.getLogger("opsledger.chat_api")


@router.post("", response_model=ChatResponse)
def chat(request: ChatRequest, db: Session = Depends(get_db)):
    try:
        sid, answer, citations, abstained, proposal = chat_service.respond(
            request.message, request.session_id, db, include_metadata=True)
        return ChatResponse(session_id=sid, answer=answer, citations=citations, abstained=abstained,
                            approval_required=proposal is not None, approval_proposal=proposal,
                            agent_mode=("groq_tool_calling" if isinstance(chat_service.client, GroqChatClient)
                                        and bool(settings.groq_api_key.strip()) else "deterministic_backend_fallback"))
    except ProviderFailure as exc:
        raise HTTPException(status_code=503, detail={"code": exc.code, "message": str(exc)}) from None
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    except Exception as exc:
        log.error("chat request failed error_type=%s", type(exc).__name__)
        raise HTTPException(status_code=503, detail={"code": "chat_unavailable", "message": "The support service could not complete this request. Please retry or escalate."}) from None
