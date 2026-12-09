"""
Centralised configuration – reads every secret from .env once.
"""
import os
from pathlib import Path
from dotenv import load_dotenv

# Load .env from the project root
load_dotenv(Path(__file__).resolve().parent / ".env")

# ── Oracle Database Mode (local_11g | oci_cloud) ─────────────
DB_MODE             = os.getenv("DB_MODE", "local_11g").strip().lower()
ORACLE_DSN          = os.getenv("ORACLE_DSN",      "localhost:1521/xe")
ORACLE_USER         = os.getenv("ORACLE_USER",     "expense_app")
ORACLE_PASSWORD     = os.getenv("ORACLE_PASSWORD", "expense123")
ORACLE_LIB_DIR      = os.getenv("ORACLE_LIB_DIR",
                                 r"C:\oraclexe\app\oracle\product\11.2.0\server\bin")
OCI_WALLET_DIR      = os.getenv("OCI_WALLET_DIR", "").strip()
OCI_WALLET_PASSWORD = os.getenv("OCI_WALLET_PASSWORD", "").strip()
DEMO_FALLBACK       = os.getenv("DEMO_FALLBACK", "false").strip().lower() in (
    "1", "true", "yes", "on"
)

# ── Google Gemini ────────────────────────────────────────────
GEMINI_API_KEY   = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL     = os.getenv("GEMINI_MODEL",     "gemini-3.1-flash-lite")
# Comma-separated fallback models tried automatically on 503/429
GEMINI_FALLBACKS = [
    m.strip()
    for m in os.getenv("GEMINI_FALLBACKS", "gemini-3.5-flash-lite,gemini-3.6-flash").split(",")
    if m.strip()
]
