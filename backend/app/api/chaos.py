from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, StrictBool, StrictStr
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import ChaosOperation
from app.services.chaos import chaos_mode_enabled, reset_chaos_scenario, run_chaos_scenario, set_chaos_mode

router = APIRouter(prefix="/api/chaos", tags=["chaos mode"])


class ChaosToggle(BaseModel):
    enabled: StrictBool


class ChaosRun(BaseModel):
    order_id: StrictStr


@router.get("/state")
def get_state(db: Session = Depends(get_db)):
    return {"enabled": chaos_mode_enabled(db)}


@router.put("/state")
def put_state(request: ChaosToggle, db: Session = Depends(get_db)):
    return {"enabled": set_chaos_mode(db, request.enabled)}


@router.post("/run")
def run(request: ChaosRun, db: Session = Depends(get_db)):
    try:
        operation = run_chaos_scenario(db, request.order_id)
        return {"operation_id": operation.operation_id, "order_id": operation.order_id,
                "status": operation.status, "attempts": operation.attempts, "detail": operation.detail}
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/reset")
def reset(request: ChaosRun, db: Session = Depends(get_db)):
    try:
        generation = reset_chaos_scenario(db, request.order_id)
        return {"order_id": request.order_id, "generation": generation,
                "detail": "Synthetic scenario reset. Previous operation records remain available for audit."}
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/operations")
def operations(db: Session = Depends(get_db)):
    return [{"operation_id": op.operation_id, "order_id": op.order_id, "scenario": op.scenario,
             "generation": op.generation, "status": op.status, "attempts": op.attempts, "detail": op.detail}
            for op in db.query(ChaosOperation).order_by(ChaosOperation.created_at.desc()).limit(100)]
