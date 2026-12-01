import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

API_KEY = os.environ.get("API_KEY", "")
ESTADO_DIR = Path(os.environ.get("ESTADO_DIR", "estado"))
CAIXA_DIR = ESTADO_DIR / "caixa"
MAX_EMAIL_MB = int(os.environ.get("MAX_EMAIL_MB") or 25)
