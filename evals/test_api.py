"""
evals/test_api.py – FastAPI integration tests using TestClient.
Verifies /api/v1/health, /api/v1/audit (JSON & multipart),
/api/v1/review-queue, /decide, and /api/v1/analyst-query end-to-end.

Run: python evals/test_api.py
"""
from __future__ import annotations

import sys
import time
from datetime import date
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from fastapi.testclient import TestClient

import db
from api import app

_TODAY = date.today().isoformat()


def _cleanup_api_eval_rows() -> None:
    with db.get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "DELETE FROM audit_logs WHERE expense_id IN "
                "(SELECT id FROM expenses WHERE vendor LIKE 'EvalAPI%')"
            )
            cur.execute("DELETE FROM expenses WHERE vendor LIKE 'EvalAPI%'")
            conn.commit()


def run_api_tests() -> bool:
    print("=" * 68)
    print("  ExpenseAuditor FastAPI Integration Suite (TestClient)")
    print("=" * 68)

    _cleanup_api_eval_rows()
    client = TestClient(app)
    results: list[tuple[str, bool, str]] = []

    # 0. GET / (Dashboard HTML) & GET /api/v1/info (JSON metadata)
    r_root = client.get("/")
    ok_root = (
        r_root.status_code == 200
        and "text/html" in r_root.headers.get("content-type", "")
        and "ExpenseAuditor" in r_root.text
    )
    results.append(("GET / (Dashboard HTML)", ok_root, f"status={r_root.status_code} bytes={len(r_root.text)}"))

    r_info = client.get("/api/v1/info")
    ok_info = (
        r_info.status_code == 200
        and r_info.json().get("docs") == "/docs"
        and r_info.json().get("health") == "/api/v1/health"
    )
    results.append(("GET /api/v1/info", ok_info, f"status={r_info.status_code} mode={r_info.json().get('oracle_mode')}"))

    # 1. GET /api/v1/health
    r = client.get("/api/v1/health")
    ok = (
        r.status_code == 200
        and r.json().get("oracle_connected") is True
        and r.json().get("gemini_configured") is True
        and r.json().get("db_mode") in ("local_11g", "oci_cloud")
        and bool(r.json().get("oracle_mode_detail"))
    )
    results.append(("GET /api/v1/health", ok, f"status={r.status_code} body={r.json()}"))

    # 2. POST /api/v1/audit (JSON ExtractedExpense — clean approved)
    payload_clean = {
        "vendor":       "EvalAPICleanCafe",
        "amount":       19.50,
        "category":     "Meals",
        "expense_date": _TODAY,
        "line_items":   [{"description": "Lunch", "amount": 19.50, "quantity": 1}],
        "currency":     "USD",
        "confidence":   0.98,
    }
    r = client.post("/api/v1/audit", json=payload_clean)
    data = r.json()
    ok = (
        r.status_code == 200
        and data.get("verdict", {}).get("status") == "APPROVED"
        and (data.get("metrics") or {}).get("latency_ms", 0) > 0
    )
    results.append(("POST /api/v1/audit (JSON clean)", ok, f"id={data.get('expense_id')} verdict={data.get('verdict', {}).get('status')}"))

    # 3. POST /api/v1/audit (multipart text receipt — duplicate -> NEEDS_HUMAN_REVIEW)
    receipt_txt = f"EvalAPICleanCafe $19.50 on {_TODAY}. Category: Meals. Lunch.".encode("utf-8")
    r = client.post(
        "/api/v1/audit",
        files={"file": ("receipt.txt", receipt_txt, "text/plain")},
    )
    dup_data = r.json()
    dup_id = dup_data.get("expense_id")
    ok = (
        r.status_code == 200
        and dup_data.get("verdict", {}).get("status") == "NEEDS_HUMAN_REVIEW"
        and dup_data.get("verdict", {}).get("duplicate_found") is True
    )
    results.append(("POST /api/v1/audit (multipart dup)", ok, f"id={dup_id} verdict={dup_data.get('verdict', {}).get('status')}"))

    # 4. GET /api/v1/review-queue
    r = client.get("/api/v1/review-queue")
    q_data = r.json()
    matching = [item for item in q_data.get("items", []) if item.get("id") == dup_id]
    ok = (
        r.status_code == 200
        and len(matching) == 1
        and len(matching[0].get("audit_logs", [])) >= 3
    )
    results.append(("GET /api/v1/review-queue", ok, f"count={q_data.get('count')} matched_logs={len(matching[0].get('audit_logs', [])) if matching else 0}"))

    # 5. POST /api/v1/review-queue/{expense_id}/decide
    r = client.post(
        f"/api/v1/review-queue/{dup_id}/decide",
        json={"decision": "REJECTED", "reviewer_note": "Confirmed duplicate via API test."},
    )
    dec_data = r.json()
    updated = db.get_expense_by_id(int(dup_id)) if dup_id else None
    ok = (
        r.status_code == 200
        and dec_data.get("decision") == "REJECTED"
        and updated is not None
        and updated.get("audit_status") == "REJECTED"
    )
    results.append(("POST /api/v1/review-queue/{id}/decide", ok, f"id={dup_id} db_status={updated.get('audit_status') if updated else None}"))

    # 6. POST /api/v1/analyst-query
    r = client.post(
        "/api/v1/analyst-query",
        json={"question": "What is the total spend by category this month?"},
    )
    aq = r.json()
    ok = (
        r.status_code == 200
        and bool(aq.get("answer"))
        and aq.get("attempts", 0) >= 1
        and (aq.get("metrics") or {}).get("latency_ms", 0) > 0
    )
    results.append(("POST /api/v1/analyst-query", ok, f"attempts={aq.get('attempts')} rows={len(aq.get('rows', []))}"))

    # Clean up synthetic API test rows so evals/test_agent.py stays isolated
    _cleanup_api_eval_rows()

    for name, passed, detail in results:
        icon = "✅" if passed else "❌"
        print(f"  {icon} {name:42s} | {detail}")

    passed_n = sum(1 for _, ok, _ in results if ok)
    print("=" * 68)
    print(f"  API INTEGRATION RESULTS: {passed_n}/{len(results)} passed")
    print("=" * 68)
    return passed_n == len(results)


if __name__ == "__main__":
    ok = run_api_tests()
    sys.exit(0 if ok else 1)
