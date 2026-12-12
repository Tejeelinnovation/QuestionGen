"""Shared database URL loader for backup and restore scripts."""

from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def _read_env_var(env_path: Path, key: str) -> str:
    """Read a single variable from a .env file without mutating process env."""
    if not env_path.exists():
        return ""
    try:
        import environ

        env = environ.Env()
        env.read_env(str(env_path))
        return env.str(key, default="").strip()
    except Exception:
        pass

    with env_path.open("r", encoding="utf-8") as handle:
        for raw_line in handle:
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            if k.strip() == key:
                return v.strip().strip('"').strip("'")
    return ""


def get_unpooled_database_url() -> str:
    """Return unpooled DATABASE_URL from process environment or root .env."""
    raw_url = os.environ.get("DATABASE_URL", "").strip()
    if not raw_url:
        raw_url = _read_env_var(BASE_DIR / ".env", "DATABASE_URL")

    if not raw_url:
        raise RuntimeError(
            "DATABASE_URL is not set. Configure DATABASE_URL in environment variables or root .env."
        )

    # Neon bulk dump/restore operations use the direct (non-pooler) host.
    return raw_url.replace("-pooler.", ".")
