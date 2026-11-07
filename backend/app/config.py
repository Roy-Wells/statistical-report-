from __future__ import annotations

import os
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.getenv("DATA_DIR", BASE_DIR / "data")).resolve()
UPLOAD_DIR = DATA_DIR / "uploads"
EXPORT_DIR = DATA_DIR / "exports"
PAYROLL_DIR = DATA_DIR / "payroll"
PAYROLL_TEMPLATE_DIR = PAYROLL_DIR / "templates"
PAYROLL_CURRENT_DIR = PAYROLL_DIR / "current"
PAYROLL_TEMP_DIR = PAYROLL_DIR / "temporary-results"
FEEDBACK_DIR = DATA_DIR / "feedback-attachments"
DB_PATH = DATA_DIR / "platform.db"
APP_SECRET = os.getenv(
    "APP_SECRET", "local-development-secret-change-before-production-2026"
)
FRONTEND_ORIGINS = [
    item.strip()
    for item in os.getenv(
        "FRONTEND_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000"
    ).split(",")
    if item.strip()
]
TOKEN_EXPIRE_HOURS = 12
MAX_UPLOAD_BYTES = 200 * 1024 * 1024
TIMEZONE = "Asia/Shanghai"


def ensure_directories() -> None:
    for directory in (
        DATA_DIR,
        UPLOAD_DIR,
        EXPORT_DIR,
        PAYROLL_DIR,
        PAYROLL_TEMPLATE_DIR,
        PAYROLL_CURRENT_DIR,
        PAYROLL_TEMP_DIR,
        FEEDBACK_DIR,
    ):
        directory.mkdir(parents=True, exist_ok=True)
