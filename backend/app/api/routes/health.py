from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.session import get_db
from app.universal.ocr_engine import probe_ocr_capabilities

router = APIRouter(prefix="/api/v1", tags=["Health & Capabilities"])


@router.get("/health")
def health():
    cfg = get_settings()
    return {"status": "ok", "app": cfg.app_name, "version": cfg.app_version}


@router.get("/ready")
def ready(db: Session = Depends(get_db)):
    db_ok = False
    try:
        db.execute(text("SELECT 1"))
        db_ok = True
    except Exception:
        db_ok = False

    redis_ok = False
    try:
        import redis

        r = redis.from_url(get_settings().redis_url, socket_connect_timeout=1)
        redis_ok = bool(r.ping())
    except Exception:
        redis_ok = False

    return {
        "status": "ready" if db_ok else "degraded",
        "database": "connected" if db_ok else "unavailable",
        "redis": "connected" if redis_ok else "unavailable",
    }


@router.get("/health/capabilities")
def capabilities():
    caps = probe_ocr_capabilities()
    return {
        "core_status": "ok",
        "tesseract_installed": caps.tesseract_installed,
        "tesseract_languages": caps.tesseract_languages,
        "rapidocr_available": caps.rapidocr_available,
        "rapidocr_supported_scripts": caps.rapidocr_supported_scripts,
        "language_routes": caps.language_routes,
    }
