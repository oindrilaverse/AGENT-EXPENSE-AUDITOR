# ExpenseAuditor — Agentic Compliance & SQL Analyst

> **Customer Deployment Brief (FDE Architecture)**  
> Autonomous expense compliance agent and guarded Text-to-SQL analyst engineered for **legacy Oracle Database 11g XE** (`oracledb==1.4.2` Thick mode + PL/SQL) with seamless portability to **Oracle Cloud Infrastructure (OCI) Autonomous Database** (Thin mode + Walletless TLS / mTLS).

---

## Live Deployment & Interactive API Docs

| Resource | Endpoint | Notes |
|---|---|---|
| **Live Swagger UI (`/docs`)** | https://agent-expense-auditor-xi.vercel.app/docs | Interactive FastAPI OpenAPI docs for testing `/api/v1/audit`, `/review-queue`, and `/analyst-query` |
| **Live Health Check** | https://agent-expense-auditor-xi.vercel.app/api/v1/health | Reports active Oracle mode (`local_11g` Thick / `oci_cloud` Thin), `DEMO_FALLBACK`, and Gemini readiness |
| **API Landing Index** | https://agent-expense-auditor-xi.vercel.app/ | Service metadata & route directory |
| **Evaluation Benchmark** | **[EVAL_RESULTS.md](EVAL_RESULTS.md)** | **20 / 20 (100.0%)** automated agent & guardrail pass rate |

### Architecture Highlights
- **Dual Oracle Connectivity (`db.py`):** Runs **Thick Mode** (`oracledb==1.4.2`) against legacy **Oracle 11g XE** and switches cleanly to **Thin Mode** (`DB_MODE=oci_cloud`) for OCI Autonomous Database (Walletless TLS or mTLS wallet), with `DEMO_FALLBACK=true` graceful degradation for cloud previews.
- **Hybrid Deterministic + Probabilistic Design:** Monthly category spend aggregation and thresholds (`OK` / `WARNING` / `EXCEEDED`) execute inside Oracle PL/SQL stored procedure `SP_EVALUATE_BUDGET`, while Gemini handles multimodal receipt extraction and multi-step `Reason → Act → Observe` compliance synthesis.
- **Automated Reliability Benchmark:** Validated at **20/20 (100.0%)** in [EVAL_RESULTS.md](EVAL_RESULTS.md) and **7/7** API integration checks in `evals/test_api.py`.

---

## 1. Executive Overview & Live Architecture

Enterprise finance teams waste significant engineering and ops bandwidth manually auditing receipts against monthly category limits, catching duplicate/split claims, and writing ad-hoc SQL for leadership. ExpenseAuditor wraps an existing Oracle relational schema with a **stateful ReAct (`Reason → Act → Observe`) compliance agent**, deterministic PL/SQL math, immutable `AUDIT_LOGS` observability, a Human-in-the-Loop (HITL) review queue, and a decoupled FastAPI + Streamlit interface.

```mermaid
flowchart TD
    subgraph Client ["Presentation & HITL Layer"]
        UI1["Streamlit Tab 1: Submit & Audit<br/>(Text / Manual / Image / PDF)"]
        UI2["Streamlit Tab 2: HITL Review Queue<br/>(Approve / Reject)"]
        UI3["Streamlit Tab 3: AI SQL Analyst"]
        API["FastAPI REST Service (api.py)<br/>/api/v1/audit · /review-queue · /analyst-query"]
    end

    subgraph Orchestration ["Agentic Orchestration & Guardrails (agent.py + schemas.py + telemetry.py)"]
        Vision["Multimodal Extractor<br/>(Gemini → ExtractedExpense)"]
        Loop["ReAct Compliance Loop<br/>(Reason → Act → Observe → AuditVerdict)"]
        Guard["Deterministic Policy Guardrails<br/>(Prompt Injection · Split-Txn · Risk>=60 → HITL)"]
        SQLGuard["Read-Only SQL Guardrail + Self-Heal<br/>(SELECT-only Regex + ORA- Retry)"]
        Telemetry["RunTelemetry<br/>(Latency ms · Tokens · Est. Cost)"]
    end

    subgraph Tools ["Oracle-Backed Toolset (tools.py)"]
        T1["check_duplicate_expense()"]
        T2["get_category_budget_status()"]
        T3["get_vendor_history()"]
        T4["execute_readonly_audit_sql()"]
        T5["log_agent_step()"]
    end

    subgraph OracleDB ["Data Layer (db.py: local_11g Thick | oci_cloud Thin)"]
        DB_EXP[("EXPENSES<br/>(Sequence + Trigger PK)")]
        DB_BUD[("BUDGET_RULES")]
        DB_LOG[("AUDIT_LOGS<br/>(Trace + Telemetry)")]
        PLSQL["PL/SQL Procedure:<br/>SP_EVALUATE_BUDGET"]
    end

    UI1 & API --> Vision --> Loop
    UI3 & API --> SQLGuard --> T4
    UI2 & API -->|"Human Decision"| DB_EXP & DB_LOG

    Loop <--> T1 & T2 & T3
    Loop --> Guard --> Telemetry
    Loop --> T5 --> DB_LOG
    T1 <--> DB_EXP
    T2 <--> PLSQL <--> DB_BUD & DB_EXP
    T3 <--> DB_EXP
    T4 <--> DB_EXP & DB_BUD
```

---

## 2. Legacy Oracle 11g Compatibility & Hybrid PL/SQL Design

- **Thick-Mode Driver Pinning (`oracledb==1.4.2`):** Python 3.14 + `python-oracledb` v2+ Thin mode raises `DPY-3010` against Oracle 11g, and newer Thick mode requires Instant Client 19c+. Pinning `oracledb==1.4.2` with local `oci.dll` (`local_11g` mode) gives reliable pooled connectivity against Oracle 11g XE without breaking modern Python tooling.
- **Dual Database Mode (`DB_MODE`):**
  - `DB_MODE=local_11g` (default): initializes Thick mode via `ORACLE_LIB_DIR` against `localhost:1521/xe`.
  - `DB_MODE=oci_cloud`: skips `init_oracle_client()` to run pure **Thin mode** with Walletless TLS (`ORACLE_DSN`) or `OCI_WALLET_DIR` / `OCI_WALLET_PASSWORD` for OCI Autonomous Database.
- **11g SQL Idioms:** Uses `SEQUENCE` + `BEFORE INSERT` triggers (`expenses_seq` / `audit_logs_seq`) instead of 12c+ `IDENTITY` columns, and `ROWNUM` subqueries instead of `FETCH FIRST N ROWS ONLY`.
- **Hybrid Deterministic + Probabilistic Math:** Monthly spend aggregation and threshold classification (`OK` / `WARNING >= 75%` / `EXCEEDED`) run inside Oracle PL/SQL stored procedure `SP_EVALUATE_BUDGET`, eliminating LLM arithmetic errors.

---

## 3. Security & Deterministic Guardrails

1. **Pre-Audit Primary Key Reservation:** `db.next_expense_id()` reserves the sequence ID *before* the ReAct loop runs so `check_duplicate_expense` and `get_vendor_history` inspect only prior claims (zero self-duplicate false positives) while `AUDIT_LOGS` still captures real-time steps under the final `expense_id`.
2. **Prompt Injection Defense:** Receipt vendor names, notes, and line items are fenced inside `<untrusted_receipt_data>` tags; adversarial override phrases trigger a deterministic risk escalation (`risk_score >= 85` → `NEEDS_HUMAN_REVIEW`).
3. **Split-Transaction Structuring Detection:** `get_vendor_history()` tracks 3-day vendor claim frequency and spend (`recent_3d_count >= 2` → `split_transaction_suspected`), flagging multiple smaller claims structured under single-receipt limits.
4. **Read-Only SQL Guardrail & `ORA-` Self-Healing:** `execute_readonly_audit_sql()` enforces `SELECT`-only statements with word-boundary regex blocking (`DROP`, `DELETE`, `UPDATE`, `INSERT`, `ALTER`, `TRUNCATE`, `MERGE`, `GRANT`, `REVOKE`, `EXECUTE`) while safely allowing columns like `created_at`. On Oracle syntax errors (`ORA-*`), it returns actionable feedback so the NL Analyst retries up to 3 times.

---

## 4. Benchmark Results (`20/20 Passed — 100.0%`)

Full automated evaluation report: **[EVAL_RESULTS.md](EVAL_RESULTS.md)**

| Suite | Scope | Result |
|---|---|---|
| `python evals/test_agent.py` | Compliant auto-approvals, exact & ±5% near-duplicates, single & cumulative `SP_EVALUATE_BUDGET` breaches, 3-day split-transaction structuring, prompt injection, destructive SQL injection guards, deliberate `ORA-00933` self-healing recovery, and `AUDIT_LOGS` telemetry persistence | **20 / 20 (100.0%)** |
| `python evals/test_api.py` | FastAPI `TestClient` end-to-end coverage across `/`, `/api/v1/health`, `/api/v1/audit` (JSON & multipart), `/api/v1/review-queue`, `/decide`, and `/api/v1/analyst-query` | **7 / 7 (100.0%)** |

---

## 5. Local Quickstart (Streamlit + FastAPI)

### Prerequisites
- Oracle Database 11g XE running with `expense_app` user (`setup.sql` + `sql/upgrade_11g.sql` executed)
- Python 3.10+ (verified on Python 3.14)

### Setup & Run
```bash
git clone https://github.com/oindrilaverse/AGENT-EXPENSE-AUDITOR.git
cd AGENT-EXPENSE-AUDITOR
cp .env.example .env
# Edit .env with your GEMINI_API_KEY and Oracle credentials

pip install -r requirements.txt
python test_connections.py
```

**Option A — Launch Streamlit UI (3 Tabs + Run Metrics):**
```bash
streamlit run app.py
```

**Option B — Launch FastAPI REST Service + Swagger `/docs`:**
```bash
uvicorn api:app --reload --port 8000
# Open http://localhost:8000/docs
```

**Run Evaluation & API Integration Suites:**
```bash
python evals/test_agent.py
python evals/test_api.py
```

---

## 6. Cloud Deployment Guide (OCI Autonomous DB + Vercel + Streamlit Cloud)

1. **Provision OCI Always Free Autonomous Database (ATP/AJD):**
   - Create an `expense_app` user and run `setup.sql` + `sql/upgrade_11g.sql`.
   - Use **TLS (Walletless)** connection string directly in `ORACLE_DSN`, or extract an **Instance Wallet** (never commit wallet files; `.gitignore` excludes `wallet/`, `*.sso`, `*.pem`, `*.p12`).
2. **Switch to Cloud Thin Mode (`DB_MODE=oci_cloud`):**
   - Set `DB_MODE=oci_cloud`, `ORACLE_DSN=<oci_tls_dsn>`, `ORACLE_USER`, `ORACLE_PASSWORD`, and optional `DEMO_FALLBACK=true`.
   - `db.py` automatically skips `init_oracle_client()` and connects via pure `oracledb` Thin mode.
3. **Deploy:**
   - **Vercel (FastAPI):** Uses `pyproject.toml` (`[tool.vercel] entrypoint = "api:app"`) + `vercel.json` (`fluid: true`).
   - **Streamlit Community Cloud:** Point to `app.py` and add keys to **App Settings → Secrets**.
