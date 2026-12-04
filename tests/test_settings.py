"""Deploy settings, read in a fresh interpreter so each case sees its own environment."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def _settings(env: dict[str, str], code: str) -> subprocess.CompletedProcess:
    base = {k: v for k, v in os.environ.items() if k not in ("VERCEL", "VERCEL_URL")}
    base.pop("DJANGO_SECRET_KEY", None)
    return subprocess.run(
        [sys.executable, "-c", "import backend.settings as s\n" + code],
        cwd=REPO,
        capture_output=True,
        text=True,
        env={**base, "PYTHONPATH": str(REPO), **env},
    )


def test_vercel_without_a_secret_key_refuses_to_start():
    result = _settings({"VERCEL": "1"}, "")
    assert result.returncode != 0
    assert "DJANGO_SECRET_KEY" in result.stderr


def test_vercel_with_a_secret_key_starts_and_allows_its_own_url():
    env = {
        "VERCEL": "1",
        "DJANGO_SECRET_KEY": "k" * 50,
        "ALLOWED_HOSTS": "scheduler.example.org",
        "VERCEL_URL": "preview-abc.vercel.app",
    }
    result = _settings(env, "print(s.ALLOWED_HOSTS)")
    assert result.returncode == 0, result.stderr
    assert "scheduler.example.org" in result.stdout
    assert "preview-abc.vercel.app" in result.stdout


def test_backend_loggers_log_info_to_the_console():
    code = (
        "import logging.config\n"
        "logging.config.dictConfig(s.LOGGING)\n"
        "logging.getLogger('backend.sandboxes.cron').info('cron: purged 3 sandboxes')\n"
    )
    result = _settings({}, code)
    assert result.returncode == 0, result.stderr
    assert "cron: purged 3 sandboxes" in result.stdout + result.stderr


def test_no_static_file_middleware():
    result = _settings({}, "print(s.MIDDLEWARE)")
    assert result.returncode == 0, result.stderr
    assert "whitenoise" not in result.stdout.lower()
