"""FastAPI entrypoint. Run with: uvicorn app.main:app --reload"""
from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .config import settings
from .logging_setup import logger
from .routes import router

app = FastAPI(title="Inbox Cleaner", version="0.1.0")
logger.info("Inbox Cleaner starting; logging to %s", settings.log_file)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.frontend_origin],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router)


@app.get("/healthz")
def healthz() -> dict:
    return {"ok": True}
