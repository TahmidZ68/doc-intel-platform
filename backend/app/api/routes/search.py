from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.platform.search import answer_grounded_question, hybrid_search_documents

router = APIRouter(prefix="/api/v1/search", tags=["Search & RAG"])


class AskQuestionRequest(BaseModel):
    question: str


@router.get("")
def search_documents(
    q: str = Query(..., min_length=1),
    mode: str = Query(default="hybrid"),
    language: str | None = None,
    category: str | None = None,
    supplier: str | None = None,
    needs_review: bool | None = None,
    include_historical: bool = False,
    limit: int = Query(default=10, le=50),
    db: Session = Depends(get_db),
):
    results = hybrid_search_documents(
        db,
        q,
        mode=mode,
        language=language,
        category=category,
        supplier=supplier,
        needs_review=needs_review,
        include_historical=include_historical,
        limit=limit,
    )
    return {"query": q, "mode": mode, "include_historical": include_historical, "results": results}


@router.post("/ask")
def ask_documents(payload: AskQuestionRequest, db: Session = Depends(get_db)):
    return answer_grounded_question(db, payload.question)
