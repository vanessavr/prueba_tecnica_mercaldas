import os
from dotenv import load_dotenv

load_dotenv()

# ── ADK session config ──────────────────────────────────────────────────────
APP_NAME   = os.getenv("APP_NAME",    "copiloto_mercaldas")
USER_ID    = os.getenv("USER_ID",     "user_local")
SESSION_ID = os.getenv("SESSION_ID",  "session_001")

# ── Modelo LLM ──────────────────────────────────────────────────────────────
DEFAULT_MODEL = os.getenv("DEFAULT_MODEL", "gemini-2.5-flash")

# ── Google Cloud ─────────────────────────────────────────────────────────────
PROJECT_ID = os.getenv("PROJECT_ID", "")
LOCATION   = os.getenv("LOCATION",   "us-central1")

# ── Archivo de entrada (Excel de inventario Mercaldas) ───────────────────────
# Ruta local al Excel. Si está vacío, el callback busca el primer .xlsx en el
# directorio raíz del proyecto automáticamente.
INPUT_FILE_PATH = os.getenv("INPUT_FILE_PATH", "")

# ── Carpeta de salida para el Excel de resultados ────────────────────────────
OUTPUT_FOLDER = os.getenv("OUTPUT_FOLDER", "outputs")
