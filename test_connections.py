"""
Quick connection test for both Oracle and Gemini API.
Run: python test_connections.py
"""
import sys
import oracledb
from google import genai
from dotenv import load_dotenv
import os

load_dotenv()

ORACLE_LIB = r"C:\oraclexe\app\oracle\product\11.2.0\server\bin"
ORACLE_DSN  = os.getenv("ORACLE_DSN",      "localhost:1521/xe")
ORACLE_USER = os.getenv("ORACLE_USER",     "expense_app")
ORACLE_PASS = os.getenv("ORACLE_PASSWORD", "expense123")
GEMINI_KEY  = os.getenv("GEMINI_API_KEY",  "")
GEMINI_MOD  = os.getenv("GEMINI_MODEL",    "gemini-2.0-flash")

errors = []

# ── 1. Oracle ──────────────────────────────────────────────
print("=" * 55)
print("TEST 1: Oracle DB connection (Thick mode / 11g)")
print("=" * 55)
try:
    oracledb.init_oracle_client(lib_dir=ORACLE_LIB)
    conn = oracledb.connect(user=ORACLE_USER, password=ORACLE_PASS, dsn=ORACLE_DSN)
    cur = conn.cursor()

    cur.execute("SELECT banner FROM v$version WHERE ROWNUM = 1")
    banner = cur.fetchone()[0]
    print("  Connected!  " + banner)

    cur.execute("SELECT table_name FROM user_tables ORDER BY 1")
    tables = [r[0] for r in cur.fetchall()]
    print("  Tables      " + str(tables))

    cur.execute("SELECT category, monthly_limit FROM budget_rules ORDER BY 1")
    rows = cur.fetchall()
    print("  Budget rules:")
    for cat, lim in rows:
        print("    " + str(cat).ljust(20) + "  $" + str(lim))

    cur.close()
    conn.close()
    print("  Oracle: PASS\n")
except Exception as e:
    print("  Oracle: FAIL  --  " + str(e))
    errors.append("Oracle")

# ── 2. Gemini API ──────────────────────────────────────────
print("=" * 55)
print("TEST 2: Gemini API")
print("=" * 55)
try:
    client = genai.Client(api_key=GEMINI_KEY)
    resp = client.models.generate_content(
        model=GEMINI_MOD,
        contents="Reply with exactly: Gemini connection OK"
    )
    print("  Response:  " + resp.text.strip())
    print("  Gemini: PASS\n")
except Exception as e:
    print("  Gemini: FAIL  --  " + str(e))
    errors.append("Gemini")

# ── Summary ────────────────────────────────────────────────
print("=" * 55)
if errors:
    print("FAILED: " + ", ".join(errors))
    sys.exit(1)
else:
    print("ALL TESTS PASSED - ExpenseAuditor is ready!")
print("=" * 55)
