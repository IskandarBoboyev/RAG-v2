"""Lingvo sozlamalari. Qiymatlar har chaqiruvda muhitdan o'qiladi."""

from __future__ import annotations

import os
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]


def load_local_env() -> None:
    path = BACKEND_ROOT / ".env"
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


load_local_env()

COUNTRIES = (
    ("KZ", "Qozogʻiston"),
    ("KG", "Qirgʻiziston"),
    ("TJ", "Tojikiston"),
    ("TM", "Turkmaniston"),
    ("AF", "Afgʻoniston"),
)

CLASSIFICATIONS = ("ochiq", "xizmat_uchun", "maxfiy")
DEFAULT_CLASSIFICATION = "xizmat_uchun"

WATCH_EXTENSIONS = {
    ".mp3", ".wav", ".ogg", ".m4a", ".mp4", ".mkv", ".mov",
    ".pdf", ".docx", ".xlsx", ".txt", ".jpg", ".jpeg", ".png",
}

IGNORE_SUFFIXES = {".tmp", ".part", ".crdownload", ".download", ".swp"}


def _path(raw: str, default_under_backend: bool = True) -> Path:
    path = Path(raw)
    if not path.is_absolute() and default_under_backend:
        path = BACKEND_ROOT / path
    return path.resolve()


def inbox_root() -> Path:
    return _path(os.getenv("INBOX_ROOT_DIR", "./data/inbox"))


def poll_sec() -> int:
    try:
        return max(1, int(os.getenv("INBOX_POLL_SEC", "15")))
    except ValueError:
        return 15


def stable_sec() -> int:
    try:
        return max(0, int(os.getenv("INBOX_STABLE_SEC", "3")))
    except ValueError:
        return 3


def db_path() -> Path:
    return _path(os.getenv("LINGVO_DB", "./data/lingvo.db"))


def default_folder(country_code: str) -> str:
    return str(inbox_root() / country_code)
