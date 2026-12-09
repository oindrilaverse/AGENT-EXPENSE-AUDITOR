"""
schemas.py – Pydantic structured output models for ExpenseAuditor agent.
"""
from __future__ import annotations

from datetime import date
from enum import Enum
from typing import List, Optional

from pydantic import BaseModel, Field, field_validator


# ── Receipt parsing ──────────────────────────────────────────

class LineItem(BaseModel):
    description: str
    amount: float = 0.0
    quantity: int = 1


class ExtractedExpense(BaseModel):
    vendor:       str   = Field(..., description="Merchant or vendor name")
    amount:       float = Field(..., gt=0)
    category:     str   = Field(..., description="Travel|Office Supplies|Meals|Software|Other")
    expense_date: str   = Field(..., description="YYYY-MM-DD")
    line_items:   List[LineItem] = Field(default_factory=list)
    currency:     str   = Field(default="USD")
    confidence:   float = Field(default=1.0, ge=0.0, le=1.0)
    notes:        str   = Field(default="", description="Additional receipt text/notes")

    @field_validator("line_items", mode="before")
    @classmethod
    def _coerce_line_items(cls, value):
        if not value:
            return []
        normalized = []
        for item in value:
            if isinstance(item, str):
                normalized.append({"description": item, "amount": 0.0, "quantity": 1})
            elif isinstance(item, dict):
                normalized.append(item)
            else:
                normalized.append(item)
        return normalized


# ── Audit verdict ────────────────────────────────────────────

class AuditStatus(str, Enum):
    APPROVED           = "APPROVED"
    FLAGGED            = "FLAGGED"
    NEEDS_HUMAN_REVIEW = "NEEDS_HUMAN_REVIEW"


class AuditVerdict(BaseModel):
    status:             AuditStatus
    risk_score:         int    = Field(..., ge=0, le=100)
    violated_rules:     List[str] = Field(default_factory=list)
    reasoning:          str
    recommended_action: str
    duplicate_found:    bool  = False
    budget_status:      str   = "OK"
    vendor_risk_flag:   bool  = False


# ── Agent trace ──────────────────────────────────────────────

class AgentStep(BaseModel):
    step_number:   int
    tool_called:   str
    input_summary: str
    observation:   str
    reasoning:     str


class RunMetrics(BaseModel):
    model_used:         str   = ""
    latency_ms:         float = 0.0
    tool_calls:         int   = 0
    llm_calls:          int   = 0
    input_tokens:       int   = 0
    output_tokens:      int   = 0
    total_tokens:       int   = 0
    estimated_cost_usd: float = 0.0


class AgentTrace(BaseModel):
    expense_id:    Optional[int]          = None
    steps:         List[AgentStep]        = Field(default_factory=list)
    final_verdict: Optional[AuditVerdict] = None
    total_steps:   int                    = 0
    metrics:       Optional[RunMetrics]   = None
