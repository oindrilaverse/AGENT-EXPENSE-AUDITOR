"""
api.py – FastAPI REST Service for ExpenseAuditor.
Decouples the ReAct compliance agent & NL SQL Analyst behind typed endpoints.

Run locally:
    uvicorn api:app --reload --port 8000
Swagger UI:
    http://localhost:8000/docs
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal, Optional

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import config
import db
from agent import (
    process_expense_image,
    process_expense_text,
    process_manual_expense,
    run_nl_analyst,
)
from schemas import AuditVerdict, ExtractedExpense, RunMetrics

app = FastAPI(
    title="ExpenseAuditor AI API",
    version="3.0.0",
    description=(
        "Production REST API for Agentic Expense Compliance & Read-Only "
        "Oracle SQL Analytics (Oracle 11g Thick / OCI Cloud Thin + Gemini)."
    ),
)

STATIC_DIR = Path(__file__).resolve().parent / "static"
if STATIC_DIR.is_dir():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


# ── API Request / Response Models ────────────────────────────

class HealthResponse(BaseModel):
    status:             str
    oracle_connected:   bool
    db_mode:            str
    oracle_mode_detail: str
    demo_fallback:      bool = False
    oracle_banner:      Optional[str] = None
    gemini_configured:  bool
    gemini_model:       str


class AuditResponse(BaseModel):
    expense_id: int
    parsed:     dict[str, Any]
    verdict:    Optional[AuditVerdict] = None
    metrics:    Optional[RunMetrics]   = None
    trace:      dict[str, Any]


class ReviewDecisionRequest(BaseModel):
    decision:      Literal["APPROVED", "REJECTED"]
    reviewer_note: str = Field(default="", max_length=200)


class ReviewDecisionResponse(BaseModel):
    expense_id: int
    decision:   str
    message:    str


class AnalystQueryRequest(BaseModel):
    question: str = Field(..., min_length=3)


class AnalystQueryResponse(BaseModel):
    answer:      str
    sql_used:    str
    sql_history: list[dict[str, Any]] = Field(default_factory=list)
    attempts:    int
    rows:        list[dict[str, Any]] = Field(default_factory=list)
    metrics:     Optional[RunMetrics]   = None
    error:       Optional[str]        = None


# ── Endpoints ────────────────────────────────────────────────

@app.get("/", include_in_schema=False)
def serve_dashboard() -> FileResponse:
    """Serve the interactive ExpenseAuditor dark-glassmorphism dashboard."""
    index_path = STATIC_DIR / "index.html"
    if not index_path.is_file():
        raise HTTPException(status_code=404, detail="Dashboard static/index.html not found.")
    return FileResponse(str(index_path))


@app.get("/api/v1/info", tags=["System"])
def api_info() -> dict[str, Any]:
    """Service metadata & route index JSON."""
    return {
        "service":       "ExpenseAuditor AI API",
        "version":       app.version,
        "db_mode":       config.DB_MODE,
        "oracle_mode":   db.get_oracle_mode_label(),
        "demo_fallback": config.DEMO_FALLBACK,
        "docs":          "/docs",
        "health":        "/api/v1/health",
    }


@app.get("/api/v1/health", response_model=HealthResponse, tags=["System"])
def health_check() -> HealthResponse:
    """Check Oracle connection and Gemini configuration status."""
    oracle_ok = False
    demo_active = config.DEMO_FALLBACK
    banner: Optional[str] = None
    try:
        info        = db.check_db_health()
        oracle_ok   = bool(info.get("connected"))
        demo_active = bool(info.get("demo_fallback", config.DEMO_FALLBACK))
        banner      = info.get("banner")
    except Exception as exc:
        banner = f"Connection error: {exc}"

    gemini_ok = bool(config.GEMINI_API_KEY and config.GEMINI_API_KEY.strip())
    if oracle_ok and gemini_ok:
        overall = "ok"
    elif demo_active and gemini_ok:
        overall = "demo_fallback"
    else:
        overall = "degraded"

    return HealthResponse(
        status             = overall,
        oracle_connected   = oracle_ok,
        db_mode            = config.DB_MODE,
        oracle_mode_detail = db.get_oracle_mode_label(),
        demo_fallback      = demo_active,
        oracle_banner      = banner,
        gemini_configured  = gemini_ok,
        gemini_model       = config.GEMINI_MODEL,
    )


@app.post(
    "/api/v1/audit",
    response_model=AuditResponse,
    tags=["Compliance Agent"],
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {
                    "schema": ExtractedExpense.model_json_schema(),
                },
                "multipart/form-data": {
                    "schema": {
                        "type": "object",
                        "properties": {
                            "file":     {"type": "string", "format": "binary"},
                            "raw_text": {"type": "string"},
                        },
                    }
                },
            },
        }
    },
)
async def audit_expense(request: Request) -> AuditResponse:
    """
    Audit an expense from EITHER:
    - JSON (`ExtractedExpense` payload or `{"raw_text": "..."}`)
    - Multipart form (`file` image/PDF/text upload or `raw_text` field)
    """
    content_type = request.headers.get("content-type", "").lower()

    if "multipart/form-data" in content_type:
        form     = await request.form()
        upload   = form.get("file")
        raw_text = form.get("raw_text")

        if upload is not None and hasattr(upload, "read"):
            file_bytes = await upload.read()
            if not file_bytes:
                raise HTTPException(status_code=400, detail="Uploaded file is empty.")
            mime = (getattr(upload, "content_type", None) or "").lower()
            if mime.startswith("text/"):
                result = process_expense_text(file_bytes.decode("utf-8", errors="replace"))
            else:
                result = process_expense_image(file_bytes, mime or "image/jpeg")
        elif raw_text:
            result = process_expense_text(str(raw_text))
        else:
            raise HTTPException(
                status_code=400,
                detail="Multipart request must include 'file' or 'raw_text'.",
            )
    else:
        try:
            body = await request.json()
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Invalid JSON body: {exc}")

        if not isinstance(body, dict):
            raise HTTPException(status_code=400, detail="JSON body must be an object.")

        if "raw_text" in body and len(body) == 1:
            result = process_expense_text(str(body["raw_text"]))
        else:
            try:
                expense = ExtractedExpense(**body)
            except Exception as exc:
                raise HTTPException(status_code=422, detail=f"Validation error: {exc}")
            result = process_manual_expense(expense)

    return AuditResponse(**result)


@app.get("/api/v1/review-queue", tags=["HITL Review"])
def list_review_queue() -> dict[str, Any]:
    """Return all NEEDS_HUMAN_REVIEW expenses with their AUDIT_LOGS reasoning trace."""
    items = db.get_pending_review_expenses()
    enriched: list[dict[str, Any]] = []
    for item in items:
        exp_id = item.get("id")
        logs   = db.get_audit_logs_for_expense(int(exp_id)) if exp_id is not None else []
        enriched.append({
            **json.loads(json.dumps(item, default=str)),
            "audit_logs": json.loads(json.dumps(logs, default=str)),
        })
    return {"count": len(enriched), "items": enriched}


@app.post(
    "/api/v1/review-queue/{expense_id}/decide",
    response_model=ReviewDecisionResponse,
    tags=["HITL Review"],
)
def decide_review_item(
    expense_id: int,
    payload: ReviewDecisionRequest,
) -> ReviewDecisionResponse:
    """Approve or reject a flagged expense and append a HUMAN_REVIEW audit log."""
    existing = db.get_expense_by_id(expense_id)
    if existing is None:
        raise HTTPException(status_code=404, detail=f"Expense #{expense_id} not found.")

    db.approve_or_reject_expense(
        expense_id    = expense_id,
        decision      = payload.decision,
        reviewer_note = payload.reviewer_note or f"Marked {payload.decision} via API.",
    )
    return ReviewDecisionResponse(
        expense_id = expense_id,
        decision   = payload.decision,
        message    = f"Expense #{expense_id} updated to {payload.decision}.",
    )


@app.post(
    "/api/v1/analyst-query",
    response_model=AnalystQueryResponse,
    tags=["SQL Analyst"],
)
def analyst_query(payload: AnalystQueryRequest) -> AnalystQueryResponse:
    """Run the guarded, self-correcting Natural Language SQL Analyst."""
    res = run_nl_analyst(payload.question)
    safe_rows = json.loads(json.dumps(res.get("rows", []), default=str))
    return AnalystQueryResponse(
        answer      = res.get("answer", ""),
        sql_used    = res.get("sql_used", ""),
        sql_history = res.get("sql_history", []),
        attempts    = int(res.get("attempts", 0)),
        rows        = safe_rows,
        metrics     = res.get("metrics"),
        error       = res.get("error"),
    )
