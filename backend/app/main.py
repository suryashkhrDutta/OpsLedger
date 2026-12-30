from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.orders import router as orders_router
from app.api.chat import router as chat_router
from app.api.policies import router as policies_router
from app.api.refunds import router as refunds_router
from app.api.refund_actions import router as refund_actions_router
from app.api.chaos import router as chaos_router
from app.config import settings
from app.database import init_db
from app.database import SessionLocal
from app.services.chaos import recover_interrupted_chaos_operations


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    with SessionLocal() as db:
        recover_interrupted_chaos_operations(db)
    yield


app = FastAPI(title="OpsLedger API", version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.frontend_origin, "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(orders_router)
app.include_router(refunds_router)
app.include_router(policies_router)
app.include_router(chat_router)
app.include_router(refund_actions_router)
app.include_router(chaos_router)


@app.get("/health", tags=["health"])
def health():
    return {"status": "ok"}
