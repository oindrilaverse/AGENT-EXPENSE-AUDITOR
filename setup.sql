-- =============================================================
-- ExpenseAuditor  –  Oracle 11g XE schema setup
-- Uses sequence + trigger pattern (IDENTITY columns need 12c+)
-- Run once as expense_app user.
-- =============================================================

-- Clean up if re-running
BEGIN EXECUTE IMMEDIATE 'DROP TABLE expenses CASCADE CONSTRAINTS'; EXCEPTION WHEN OTHERS THEN NULL; END;
/
BEGIN EXECUTE IMMEDIATE 'DROP TABLE budget_rules CASCADE CONSTRAINTS'; EXCEPTION WHEN OTHERS THEN NULL; END;
/
BEGIN EXECUTE IMMEDIATE 'DROP SEQUENCE expenses_seq'; EXCEPTION WHEN OTHERS THEN NULL; END;
/

-- 1) EXPENSES table
CREATE TABLE expenses (
    id            NUMBER         PRIMARY KEY,
    vendor        VARCHAR2(200)  NOT NULL,
    category      VARCHAR2(100)  NOT NULL,
    amount        NUMBER(12,2)   NOT NULL,
    expense_date  DATE           NOT NULL,
    receipt_hash  VARCHAR2(64)   NOT NULL,          -- SHA-256 of raw text
    status        VARCHAR2(30)   DEFAULT 'APPROVED' -- APPROVED | DUPLICATE | OVER_BUDGET
);

-- Auto-increment sequence
CREATE SEQUENCE expenses_seq START WITH 1 INCREMENT BY 1 NOCACHE;

-- Before-insert trigger to populate id
CREATE OR REPLACE TRIGGER expenses_bir
  BEFORE INSERT ON expenses
  FOR EACH ROW
BEGIN
  IF :NEW.id IS NULL THEN
    SELECT expenses_seq.NEXTVAL INTO :NEW.id FROM dual;
  END IF;
END;
/

-- Index for fast duplicate look-ups
CREATE INDEX idx_expenses_hash ON expenses (receipt_hash);

-- Index for monthly budget aggregation
CREATE INDEX idx_expenses_cat_date ON expenses (category, expense_date);


-- 2) BUDGET_RULES table
CREATE TABLE budget_rules (
    category       VARCHAR2(100) PRIMARY KEY,
    monthly_limit  NUMBER(12,2) NOT NULL
);


-- 3) Seed four sample budget categories
INSERT INTO budget_rules VALUES ('Travel',          5000.00);
INSERT INTO budget_rules VALUES ('Office Supplies', 1500.00);
INSERT INTO budget_rules VALUES ('Meals',           2000.00);
INSERT INTO budget_rules VALUES ('Software',        3000.00);

COMMIT;
