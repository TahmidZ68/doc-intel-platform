from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import documents, financial, health, jobs, monitoring, reconcile, search
from app.config import get_settings

settings = get_settings()

app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description="Multilingual AI Document Intelligence & Reconciliation Platform with Financial Validation and Versioned Evidence",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list or ["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(health.router)
app.include_router(documents.router)
app.include_router(jobs.router)
app.include_router(financial.router)
app.include_router(reconcile.router)
app.include_router(search.router)
app.include_router(monitoring.router)
