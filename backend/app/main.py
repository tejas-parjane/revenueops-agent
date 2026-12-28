import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.router import router
from app.core.config import settings
from app.core.logging import RequestContextMiddleware, configure_logging
from app.db.base import Base
from app.db.session import SessionLocal, engine
from app.services.agent import recover_stale_tasks
from app.services.demo import ensure_demo_account
from app.services.execution import recover_stale_executions

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    if settings.auto_create_tables or settings.environment == "test":
        Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        recover_stale_executions(db)
        recover_stale_tasks(db)
        if settings.demo_auto_seed:
            try:
                ensure_demo_account(db)
            except Exception:
                db.rollback()
                logger.exception("Demo account auto-seed failed")
    yield


app = FastAPI(
    title="RevenueOps Agent API",
    version="1.0.0",
    description="Evidence-backed revenue operations investigation and approved action execution.",
    lifespan=lifespan,
)

configure_logging(settings.log_level)
app.add_middleware(RequestContextMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(router)


@app.get("/health", tags=["system"])
def health():
    return {"status": "ok", "environment": settings.environment}
