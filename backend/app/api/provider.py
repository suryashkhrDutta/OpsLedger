from fastapi import APIRouter

from app.config import settings

router = APIRouter(prefix="/api/provider", tags=["provider"])


@router.get("/readiness")
def readiness():
    """Report only whether server-side configuration is present; no credential or live call."""
    configured = bool(settings.groq_api_key.strip() and settings.groq_model.strip())
    return {"configured": configured, "status": "configured" if configured else "not_configured",
            "model": settings.groq_model.strip() or None}
