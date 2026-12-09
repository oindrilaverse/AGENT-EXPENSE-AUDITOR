-- =================================================================
-- ExpenseAuditor – Oracle 11g XE Schema Upgrade
-- Run as: expense_app/expense123@localhost:1521/xe
-- =================================================================

-- ── 1. Add new columns to EXPENSES (safely, skip if exists) ──────
BEGIN
  EXECUTE IMMEDIATE 'ALTER TABLE expenses ADD audit_status VARCHAR2(20) DEFAULT ''PENDING''';
EXCEPTION WHEN OTHERS THEN
  IF SQLCODE != -1430 THEN RAISE; END IF;  -- ORA-01430: column already exists
END;
/
BEGIN
  EXECUTE IMMEDIATE 'ALTER TABLE expenses ADD risk_score NUMBER(3)';
EXCEPTION WHEN OTHERS THEN
  IF SQLCODE != -1430 THEN RAISE; END IF;
END;
/
BEGIN
  EXECUTE IMMEDIATE 'ALTER TABLE expenses ADD agent_reasoning VARCHAR2(1000)';
EXCEPTION WHEN OTHERS THEN
  IF SQLCODE != -1430 THEN RAISE; END IF;
END;
/

-- ── 2. AUDIT_LOGS table ──────────────────────────────────────────
BEGIN EXECUTE IMMEDIATE 'DROP TABLE audit_logs CASCADE CONSTRAINTS'; EXCEPTION WHEN OTHERS THEN NULL; END;
/
BEGIN EXECUTE IMMEDIATE 'DROP SEQUENCE audit_logs_seq'; EXCEPTION WHEN OTHERS THEN NULL; END;
/

CREATE TABLE audit_logs (
  log_id             NUMBER         PRIMARY KEY,
  expense_id         NUMBER,
  step_name          VARCHAR2(100),
  tool_used          VARCHAR2(100),
  observation        VARCHAR2(2000),
  created_at         DATE DEFAULT SYSDATE,
  latency_ms         NUMBER(10, 2),
  input_tokens       NUMBER(10),
  output_tokens      NUMBER(10),
  estimated_cost_usd NUMBER(10, 6)
);

-- Ensure telemetry columns exist even when upgrading an older AUDIT_LOGS table
BEGIN
  EXECUTE IMMEDIATE 'ALTER TABLE audit_logs ADD latency_ms NUMBER(10, 2)';
EXCEPTION WHEN OTHERS THEN
  IF SQLCODE != -1430 THEN RAISE; END IF;
END;
/
BEGIN
  EXECUTE IMMEDIATE 'ALTER TABLE audit_logs ADD input_tokens NUMBER(10)';
EXCEPTION WHEN OTHERS THEN
  IF SQLCODE != -1430 THEN RAISE; END IF;
END;
/
BEGIN
  EXECUTE IMMEDIATE 'ALTER TABLE audit_logs ADD output_tokens NUMBER(10)';
EXCEPTION WHEN OTHERS THEN
  IF SQLCODE != -1430 THEN RAISE; END IF;
END;
/
BEGIN
  EXECUTE IMMEDIATE 'ALTER TABLE audit_logs ADD estimated_cost_usd NUMBER(10, 6)';
EXCEPTION WHEN OTHERS THEN
  IF SQLCODE != -1430 THEN RAISE; END IF;
END;
/

CREATE SEQUENCE audit_logs_seq START WITH 1 INCREMENT BY 1 NOCACHE;

CREATE OR REPLACE TRIGGER audit_logs_bir
  BEFORE INSERT ON audit_logs
  FOR EACH ROW
BEGIN
  IF :NEW.log_id IS NULL THEN
    SELECT audit_logs_seq.NEXTVAL INTO :NEW.log_id FROM dual;
  END IF;
END;
/

-- ── 3. SP_EVALUATE_BUDGET stored procedure ───────────────────────
CREATE OR REPLACE PROCEDURE SP_EVALUATE_BUDGET(
  p_category      IN  VARCHAR2,
  p_month_spend   OUT NUMBER,
  p_monthly_limit OUT NUMBER,
  p_remaining     OUT NUMBER,
  p_pct_used      OUT NUMBER,
  p_status        OUT VARCHAR2
) AS
BEGIN
  SELECT NVL(monthly_limit, 0)
    INTO p_monthly_limit
    FROM budget_rules
   WHERE category = p_category;

  SELECT NVL(SUM(amount), 0)
    INTO p_month_spend
    FROM expenses
   WHERE category = p_category
     AND TRUNC(expense_date, 'MM') = TRUNC(SYSDATE, 'MM')
     AND NVL(audit_status, 'PENDING') IN ('APPROVED', 'PENDING');

  p_remaining := p_monthly_limit - p_month_spend;

  IF p_monthly_limit > 0 THEN
    p_pct_used := ROUND((p_month_spend / p_monthly_limit) * 100, 1);
  ELSE
    p_pct_used := 0;
  END IF;

  IF    p_month_spend >= p_monthly_limit THEN p_status := 'EXCEEDED';
  ELSIF p_pct_used    >= 75              THEN p_status := 'WARNING';
  ELSE                                        p_status := 'OK';
  END IF;

EXCEPTION
  WHEN NO_DATA_FOUND THEN
    p_monthly_limit := 0;
    p_month_spend   := 0;
    p_remaining     := 0;
    p_pct_used      := 0;
    p_status        := 'NO_RULE';
END SP_EVALUATE_BUDGET;
/

-- ── 4. Verify ────────────────────────────────────────────────────
SELECT column_name, data_type, data_length
  FROM user_tab_columns
 WHERE table_name = 'EXPENSES'
 ORDER BY column_id;

SELECT table_name FROM user_tables ORDER BY 1;

SELECT object_name, object_type, status
  FROM user_objects
 WHERE object_type IN ('PROCEDURE','TRIGGER','SEQUENCE')
 ORDER BY object_type, object_name;
