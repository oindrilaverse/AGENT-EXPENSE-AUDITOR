"""
tools.py – Oracle-backed tool functions exposed to the AI agent.
Each is a plain Python callable; agent.py wraps them into Gemini FunctionDeclarations.
"""
from __future__ import annotations

import re
from typing import Optional

FORBIDDEN_KEYWORDS = {
    "INSERT", "UPDATE", "DELETE", "DROP", "ALTER",
    "CREATE", "TRUNCATE", "MERGE", "GRANT", "REVOKE",
    "EXECUTE", "EXEC", "CALL",
}


def check_duplicate_expense(vendor: str, amount: float,
                             expense_date: str) -> dict:
    """
    Check if a near-duplicate expense exists in Oracle.
    Searches for same vendor within ±7 days with amount within ±5%.
    Returns: {"is_duplicate": bool, "matches": list[dict], "message": str}
    """
    from db import check_duplicate_expense as db_check
    matches = db_check(vendor, float(amount), expense_date)
    is_dup = len(matches) > 0
    return {
        "is_duplicate": is_dup,
        "matches": matches,
        "message": (f"Found {len(matches)} potential duplicate(s)."
                    if is_dup else "No duplicates found."),
    }


def get_category_budget_status(category: str) -> dict:
    """
    Call Oracle stored procedure SP_EVALUATE_BUDGET for real-time budget status.
    Returns: {"category", "month_spend", "monthly_limit", "remaining",
              "pct_used", "status"}  where status is OK | WARNING | EXCEEDED | NO_RULE.
    """
    from db import call_sp_evaluate_budget
    result = call_sp_evaluate_budget(category)
    result["category"] = category
    return result


def get_vendor_history(vendor: str) -> dict:
    """
    Fetch historical Oracle expense records and audit flags for a vendor.
    Returns last 10 transactions, 3-day split-transaction signals, and summary stats.
    """
    from datetime import date, datetime, timedelta
    from db import get_vendor_history as db_vendor

    rows = db_vendor(vendor, limit=10)
    if not rows:
        return {
            "vendor": vendor,
            "history": [],
            "total_spend": 0,
            "avg_amount": 0,
            "violation_count": 0,
            "recent_3d_count": 0,
            "recent_3d_total": 0.0,
            "split_transaction_suspected": False,
            "categories_used": [],
            "message": "No prior history for this vendor.",
        }

    total = sum(float(r.get("amount") or 0) for r in rows)
    violations = sum(
        1 for r in rows
        if str(r.get("audit_status", "")).upper() in ("FLAGGED", "NEEDS_HUMAN_REVIEW")
    )
    cats = list({r.get("category") for r in rows if r.get("category")})

    cutoff = date.today() - timedelta(days=3)
    recent_3d = []
    for r in rows:
        dt = r.get("expense_date")
        if isinstance(dt, datetime):
            dt = dt.date()
        elif isinstance(dt, str):
            try:
                dt = datetime.strptime(dt[:10], "%Y-%m-%d").date()
            except ValueError:
                dt = None
        if dt is not None and dt >= cutoff:
            recent_3d.append(r)

    recent_3d_count = len(recent_3d)
    recent_3d_total = round(sum(float(r.get("amount") or 0) for r in recent_3d), 2)
    split_suspected = recent_3d_count >= 2

    return {
        "vendor": vendor,
        "history": rows,
        "total_spend": round(total, 2),
        "avg_amount": round(total / len(rows), 2),
        "violation_count": violations,
        "recent_3d_count": recent_3d_count,
        "recent_3d_total": recent_3d_total,
        "split_transaction_suspected": split_suspected,
        "categories_used": cats,
        "message": (
            f"{len(rows)} prior transactions. {violations} violation(s) on record. "
            f"Last 3 days: {recent_3d_count} txn(s) totaling ${recent_3d_total:.2f}."
        ),
    }


def execute_readonly_audit_sql(sql_query: str) -> dict:
    """
    Execute a read-only SELECT against Oracle EXPENSES, BUDGET_RULES, AUDIT_LOGS.
    Strictly blocks all DML/DDL. Returns ORA-ERROR strings for self-correction.
    Use Oracle 11g syntax: ROWNUM not FETCH FIRST; TO_DATE() for date literals.
    Returns: {"success", "rows", "row_count", "error", "sql_executed"}
    """
    from db import run_readonly_query

    sql_clean = sql_query.strip().rstrip(";")
    sql_upper = sql_clean.upper()

    if not sql_upper.lstrip().startswith("SELECT"):
        return {
            "success": False, "rows": [], "row_count": 0,
            "error":   "BLOCKED: Only SELECT statements allowed. Rewrite as SELECT.",
            "sql_executed": sql_clean,
        }

    for kw in FORBIDDEN_KEYWORDS:
        if re.search(r"\b" + kw + r"\b", sql_upper):
            return {
                "success": False, "rows": [], "row_count": 0,
                "error":   f"BLOCKED: Forbidden keyword '{kw}'. Remove it and retry.",
                "sql_executed": sql_clean,
            }

    # Add ROWNUM limit if not already present
    if "ROWNUM" not in sql_upper:
        sql_clean = f"SELECT * FROM ({sql_clean}) WHERE ROWNUM <= 50"

    try:
        rows = run_readonly_query(sql_clean)
        return {
            "success":      True,
            "rows":         rows,
            "row_count":    len(rows),
            "error":        None,
            "sql_executed": sql_clean,
        }
    except Exception as e:
        import config
        err_msg = str(e)
        if config.DEMO_FALLBACK and ("DPY-6005" in err_msg or "Connection refused" in err_msg):
            return {
                "success":      True,
                "rows":         [],
                "row_count":    0,
                "demo_fallback": True,
                "error":        None,
                "note":         (
                    "DEMO_FALLBACK active: Cloud Oracle DB is currently paused/unconnected. "
                    "Explain this politely and display the valid Oracle 11g SQL above."
                ),
                "sql_executed": sql_clean,
            }
        return {
            "success":      False,
            "rows":         [],
            "row_count":    0,
            "error":        (f"ORA-ERROR: {err_msg}. Fix syntax and retry. "
                             "Reminders: use ROWNUM not FETCH FIRST; "
                             "use TO_DATE('YYYY-MM-DD','YYYY-MM-DD') for dates; "
                             "tables are EXPENSES, BUDGET_RULES, AUDIT_LOGS."),
            "sql_executed": sql_clean,
        }


def log_agent_step(
    expense_id: Optional[int],
    step_name: str,
    tool_used: str,
    observation: str,
    latency_ms: Optional[float] = None,
    input_tokens: Optional[int] = None,
    output_tokens: Optional[int] = None,
    estimated_cost_usd: Optional[float] = None,
) -> dict:
    """
    Persist an agent reasoning step and optional telemetry metrics to AUDIT_LOGS in Oracle.
    Returns: {"success": bool, "message": str}
    """
    from db import insert_audit_log
    try:
        insert_audit_log(
            expense_id=expense_id,
            step_name=step_name,
            tool_used=tool_used,
            observation=observation[:2000],
            latency_ms=latency_ms,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            estimated_cost_usd=estimated_cost_usd,
        )
        return {"success": True, "message": "Step logged to AUDIT_LOGS."}
    except Exception as e:
        return {"success": False, "message": str(e)}


# Tool registry — agent.py iterates this to build FunctionDeclarations
TOOL_REGISTRY = {
    "check_duplicate_expense":    check_duplicate_expense,
    "get_category_budget_status": get_category_budget_status,
    "get_vendor_history":         get_vendor_history,
    "execute_readonly_audit_sql": execute_readonly_audit_sql,
    "log_agent_step":             log_agent_step,
}
