"""
db.py – Database helper: Dual-mode Oracle pool
  - local_11g: Thick mode (oci.dll) for Oracle 11g XE
  - oci_cloud: Thin mode supporting both Wallet mTLS and Walletless TLS DSN
Supports DEMO_FALLBACK=true for graceful read-only degradation when cloud DB is paused.
"""
from __future__ import annotations

import atexit
import os
import re
import oracledb
from contextlib import contextmanager
from datetime import date, datetime
from typing import Any, Optional

import config

# ── Dual-mode Oracle client initialization ───────────────────
if config.DB_MODE == "local_11g":
    try:
        oracledb.init_oracle_client(lib_dir=config.ORACLE_LIB_DIR)
    except oracledb.ProgrammingError:
        pass  # already initialised
elif config.DB_MODE != "oci_cloud":
    raise ValueError(
        f"Unsupported DB_MODE={config.DB_MODE!r}. Use 'local_11g' or 'oci_cloud'."
    )

_pool: oracledb.ConnectionPool | None = None

_DEMO_BUDGET_LIMITS: dict[str, float] = {
    "Meals":           2000.0,
    "Office Supplies": 1500.0,
    "Software":        3000.0,
    "Travel":          5000.0,
}


def get_oracle_mode_label() -> str:
    """Human-readable description of the active Oracle connection mode."""
    if config.DB_MODE == "local_11g":
        return "Thick Mode (Oracle 11g XE)"
    if config.OCI_WALLET_DIR:
        return "Thin Mode (OCI Wallet mTLS)"
    return "Thin Mode (OCI Walletless TLS)"


def _get_pool() -> oracledb.ConnectionPool:
    global _pool
    if _pool is None:
        is_cloud = config.DB_MODE == "oci_cloud"
        pool_kwargs: dict[str, Any] = {
            "user":      config.ORACLE_USER,
            "password":  config.ORACLE_PASSWORD,
            "dsn":       config.ORACLE_DSN,
            "min":       0 if is_cloud else 1,
            "max":       4,
            "increment": 1,
        }
        if is_cloud and config.OCI_WALLET_DIR and os.path.isdir(config.OCI_WALLET_DIR):
            pool_kwargs["config_dir"]      = config.OCI_WALLET_DIR
            pool_kwargs["wallet_location"] = config.OCI_WALLET_DIR
            if config.OCI_WALLET_PASSWORD:
                pool_kwargs["wallet_password"] = config.OCI_WALLET_PASSWORD
        _pool = oracledb.create_pool(**pool_kwargs)
    return _pool


def _close_pool() -> None:
    global _pool
    if _pool is not None:
        try:
            _pool.close(force=True)
        except Exception:
            pass
        _pool = None


atexit.register(_close_pool)


@contextmanager
def get_connection():
    pool = _get_pool()
    conn = pool.acquire()
    try:
        yield conn
    finally:
        pool.release(conn)


# ════════════════════════════════════════════════════════════
# Legacy helpers (kept for backward compat)
# ════════════════════════════════════════════════════════════

def receipt_exists(receipt_hash: str) -> bool:
    sql = "SELECT 1 FROM expenses WHERE receipt_hash = :h AND ROWNUM = 1"
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, {"h": receipt_hash})
            return cur.fetchone() is not None


def month_spend(category: str, ref_date: date) -> float:
    sql = """
        SELECT NVL(SUM(amount), 0)
          FROM expenses
         WHERE category = :cat
           AND TRUNC(expense_date, 'MM') = TRUNC(:dt, 'MM')
           AND NVL(status, 'PENDING') = 'APPROVED'
    """
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, {"cat": category, "dt": ref_date})
            row = cur.fetchone()
            return float(row[0]) if row else 0.0


def budget_limit(category: str) -> Optional[float]:
    sql = "SELECT monthly_limit FROM budget_rules WHERE category = :cat"
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, {"cat": category})
            row = cur.fetchone()
            return float(row[0]) if row else None


def insert_expense(expense: dict[str, Any]) -> int:
    """Legacy insert – uses trigger-based sequence for id."""
    sql = """
        INSERT INTO expenses (vendor, category, amount, expense_date,
                              receipt_hash, status)
        VALUES (:vendor, :category, :amount, :expense_date,
                :receipt_hash, :status)
    """
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, {k: expense[k] for k in
                              ("vendor","category","amount",
                               "expense_date","receipt_hash","status")})
            cur.execute("SELECT expenses_seq.CURRVAL FROM dual")
            new_id = int(cur.fetchone()[0])
            conn.commit()
            return new_id


def run_readonly_query(sql: str, params: dict | None = None) -> list[dict]:
    sql_upper = sql.strip().upper()
    if not sql_upper.startswith("SELECT"):
        raise ValueError("Only SELECT statements are allowed.")
    for forbidden in ("INSERT","UPDATE","DELETE","DROP","ALTER",
                      "CREATE","TRUNCATE","MERGE","GRANT","REVOKE"):
        if re.search(r"\b" + forbidden + r"\b", sql_upper):
            raise ValueError(f"Forbidden keyword: {forbidden}")
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, params or {})
            cols = [c[0].lower() for c in cur.description]
            return [dict(zip(cols, row)) for row in cur.fetchall()]


def get_all_categories() -> list[str]:
    try:
        rows = run_readonly_query("SELECT category FROM budget_rules ORDER BY 1")
        return [r["category"] for r in rows]
    except Exception:
        if config.DEMO_FALLBACK:
            return sorted(_DEMO_BUDGET_LIMITS.keys())
        raise


# ════════════════════════════════════════════════════════════
# New agentic helpers
# ════════════════════════════════════════════════════════════

def next_expense_id() -> int:
    """Reserve the next primary key from expenses_seq before auditing."""
    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT expenses_seq.NEXTVAL FROM dual")
                return int(cur.fetchone()[0])
    except Exception:
        if config.DEMO_FALLBACK:
            import time
            return 90000 + (int(time.time()) % 10000)
        raise


def insert_expense_full(expense: dict[str, Any]) -> int:
    """Insert with all new agentic columns; honours pre-reserved id if provided."""
    try:
        if expense.get("id") is not None:
            sql = """
                INSERT INTO expenses (id, vendor, category, amount, expense_date,
                                      receipt_hash, status, audit_status,
                                      risk_score, agent_reasoning)
                VALUES (:id, :vendor, :category, :amount, :expense_date,
                        :receipt_hash, :status, :audit_status,
                        :risk_score, :agent_reasoning)
            """
            keys = ("id","vendor","category","amount","expense_date","receipt_hash",
                    "status","audit_status","risk_score","agent_reasoning")
            with get_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(sql, {k: expense.get(k) for k in keys})
                    conn.commit()
                    return int(expense["id"])

        sql = """
            INSERT INTO expenses (vendor, category, amount, expense_date,
                                  receipt_hash, status, audit_status,
                                  risk_score, agent_reasoning)
            VALUES (:vendor, :category, :amount, :expense_date,
                    :receipt_hash, :status, :audit_status,
                    :risk_score, :agent_reasoning)
        """
        keys = ("vendor","category","amount","expense_date","receipt_hash",
                "status","audit_status","risk_score","agent_reasoning")
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(sql, {k: expense.get(k) for k in keys})
                cur.execute("SELECT expenses_seq.CURRVAL FROM dual")
                new_id = int(cur.fetchone()[0])
                conn.commit()
                return new_id
    except Exception:
        if config.DEMO_FALLBACK:
            return int(expense.get("id") or 90000)
        raise


def update_expense_audit(expense_id: int, audit_status: str,
                         risk_score: int, agent_reasoning: str) -> None:
    sql = """
        UPDATE expenses
           SET audit_status    = :audit_status,
               risk_score      = :risk_score,
               agent_reasoning = :agent_reasoning,
               status          = :audit_status
         WHERE id = :id
    """
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, {
                "audit_status":    audit_status,
                "risk_score":      risk_score,
                "agent_reasoning": agent_reasoning[:1000],
                "id":              expense_id,
            })
            conn.commit()


def insert_audit_log(
    expense_id: Optional[int],
    step_name: str,
    tool_used: str,
    observation: str,
    latency_ms: Optional[float] = None,
    input_tokens: Optional[int] = None,
    output_tokens: Optional[int] = None,
    estimated_cost_usd: Optional[float] = None,
) -> None:
    sql = """
        INSERT INTO audit_logs (
            expense_id, step_name, tool_used, observation,
            latency_ms, input_tokens, output_tokens, estimated_cost_usd
        )
        VALUES (
            :expense_id, :step_name, :tool_used, :observation,
            :latency_ms, :input_tokens, :output_tokens, :estimated_cost_usd
        )
    """
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, {
                "expense_id":         expense_id,
                "step_name":          step_name[:100],
                "tool_used":          tool_used[:100],
                "observation":        observation[:2000],
                "latency_ms":         latency_ms,
                "input_tokens":       input_tokens,
                "output_tokens":      output_tokens,
                "estimated_cost_usd": estimated_cost_usd,
            })
            conn.commit()


def call_sp_evaluate_budget(category: str) -> dict:
    """Call Oracle SP_EVALUATE_BUDGET and return result dict."""
    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                p_month_spend   = cur.var(oracledb.NUMBER)
                p_monthly_limit = cur.var(oracledb.NUMBER)
                p_remaining     = cur.var(oracledb.NUMBER)
                p_pct_used      = cur.var(oracledb.NUMBER)
                p_status        = cur.var(oracledb.STRING)
                cur.callproc("SP_EVALUATE_BUDGET", [
                    category,
                    p_month_spend, p_monthly_limit,
                    p_remaining, p_pct_used, p_status,
                ])
                return {
                    "month_spend":   float(p_month_spend.getvalue()   or 0),
                    "monthly_limit": float(p_monthly_limit.getvalue() or 0),
                    "remaining":     float(p_remaining.getvalue()     or 0),
                    "pct_used":      float(p_pct_used.getvalue()      or 0),
                    "status":        str(p_status.getvalue()          or "NO_RULE"),
                }
    except Exception:
        if config.DEMO_FALLBACK:
            lim = _DEMO_BUDGET_LIMITS.get(category, 0.0)
            return {
                "month_spend":   0.0,
                "monthly_limit": lim,
                "remaining":     lim,
                "pct_used":      0.0,
                "status":        "OK" if lim > 0 else "NO_RULE",
                "demo_fallback": True,
            }
        raise


def get_vendor_history(vendor: str, limit: int = 10) -> list[dict]:
    sql = """
        SELECT * FROM (
            SELECT id, vendor, category, amount, expense_date,
                   audit_status, risk_score, status
              FROM expenses
             WHERE UPPER(vendor) LIKE UPPER(:v)
             ORDER BY expense_date DESC
        ) WHERE ROWNUM <= :lim
    """
    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(sql, {"v": f"%{vendor}%", "lim": limit})
                cols = [c[0].lower() for c in cur.description]
                return [dict(zip(cols, row)) for row in cur.fetchall()]
    except Exception:
        if config.DEMO_FALLBACK:
            return []
        raise


def check_duplicate_expense(vendor: str, amount: float,
                             expense_date_str: str) -> list[dict]:
    """Find near-duplicates: same vendor, amount within 5%, within 7 days."""
    low  = amount * 0.95
    high = amount * 1.05
    sql = """
        SELECT id, vendor, amount, expense_date, audit_status, receipt_hash
          FROM expenses
         WHERE UPPER(vendor) LIKE UPPER(:v)
           AND amount BETWEEN :low AND :high
           AND expense_date BETWEEN TO_DATE(:dt,'YYYY-MM-DD') - 7
                                AND TO_DATE(:dt,'YYYY-MM-DD') + 7
    """
    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(sql, {
                    "v": f"%{vendor}%",
                    "low": low, "high": high,
                    "dt": expense_date_str,
                })
                cols = [c[0].lower() for c in cur.description]
                return [dict(zip(cols, row)) for row in cur.fetchall()]
    except Exception:
        if config.DEMO_FALLBACK:
            return []
        raise


def get_pending_review_expenses() -> list[dict]:
    sql = """
        SELECT id, vendor, category, amount, expense_date,
               audit_status, risk_score, agent_reasoning, status
          FROM expenses
         WHERE audit_status = 'NEEDS_HUMAN_REVIEW'
         ORDER BY risk_score DESC
    """
    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(sql)
                cols = [c[0].lower() for c in cur.description]
                return [dict(zip(cols, row)) for row in cur.fetchall()]
    except Exception:
        if config.DEMO_FALLBACK:
            return []
        raise


def approve_or_reject_expense(expense_id: int, decision: str,
                               reviewer_note: str) -> None:
    """Human reviewer approves or rejects a flagged expense."""
    sql = """
        UPDATE expenses
           SET audit_status = :decision,
               status       = :decision,
               agent_reasoning = SUBSTR(
                   NVL(agent_reasoning, '') || ' | Reviewer: ' || :note,
                   1, 1000
               )
         WHERE id = :id
    """
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, {
                "decision": decision,
                "note":     reviewer_note[:200],
                "id":       expense_id,
            })
            conn.commit()
    insert_audit_log(expense_id, "HUMAN_REVIEW", "human_reviewer",
                     f"Decision: {decision}. Note: {reviewer_note}")


def get_expense_by_id(expense_id: int) -> Optional[dict]:
    """Fetch a single expense row by primary key, or None if missing."""
    sql = """
        SELECT id, vendor, category, amount, expense_date,
               receipt_hash, status, audit_status, risk_score, agent_reasoning
          FROM expenses
         WHERE id = :id
    """
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, {"id": expense_id})
            row = cur.fetchone()
            if not row:
                return None
            cols = [c[0].lower() for c in cur.description]
            return dict(zip(cols, row))


def get_audit_logs_for_expense(expense_id: int) -> list[dict]:
    """Return ordered AUDIT_LOGS trace entries for one expense."""
    sql = """
        SELECT log_id, expense_id, step_name, tool_used, observation,
               created_at, latency_ms, input_tokens, output_tokens, estimated_cost_usd
          FROM audit_logs
         WHERE expense_id = :id
         ORDER BY log_id ASC
    """
    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(sql, {"id": expense_id})
                cols = [c[0].lower() for c in cur.description]
                return [dict(zip(cols, row)) for row in cur.fetchall()]
    except Exception:
        if config.DEMO_FALLBACK:
            return []
        raise


def check_db_health() -> dict:
    """Verify Oracle pool connectivity and return server version + mode."""
    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT banner FROM v$version WHERE ROWNUM = 1")
                row = cur.fetchone()
                banner = str(row[0]) if row else "Oracle Connected"
        return {
            "connected":     True,
            "db_mode":       config.DB_MODE,
            "mode_detail":   get_oracle_mode_label(),
            "demo_fallback": False,
            "banner":        banner,
        }
    except Exception as exc:
        if config.DEMO_FALLBACK:
            return {
                "connected":     False,
                "db_mode":       config.DB_MODE,
                "mode_detail":   get_oracle_mode_label(),
                "demo_fallback": True,
                "banner":        f"Demo fallback active (DB paused/unreachable: {str(exc)[:120]})",
            }
        raise
