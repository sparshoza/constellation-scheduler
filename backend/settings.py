import os
from pathlib import Path

import dj_database_url
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent

# Variables already set in the environment win over .env.
load_dotenv(BASE_DIR / ".env", override=False)

DEFAULT_DATABASE_URL = "postgres://postgres:postgres@localhost:5434/scheduler"

ON_VERCEL = bool(os.environ.get("VERCEL"))
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "")
if not SECRET_KEY:
    if ON_VERCEL:
        raise RuntimeError("Set DJANGO_SECRET_KEY in the Vercel environment settings.")
    SECRET_KEY = "insecure-local-development-key"
DEBUG = os.environ.get("DEBUG", "").lower() in {"1", "true", "yes"}
ALLOWED_HOSTS = [h.strip() for h in os.environ.get("ALLOWED_HOSTS", "").split(",") if h.strip()]
if DEBUG or not ALLOWED_HOSTS:
    ALLOWED_HOSTS = ALLOWED_HOSTS or ["localhost", "127.0.0.1", "testserver"]
# Each Vercel deployment (previews included) is also served on its own generated host name.
if os.environ.get("VERCEL_URL"):
    ALLOWED_HOSTS.append(os.environ["VERCEL_URL"])

CRON_SECRET = os.environ.get("CRON_SECRET", "")

INSTALLED_APPS = [
    "django.contrib.contenttypes",
    "backend.fleet",
    "backend.sandboxes",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.common.CommonMiddleware",
]

ROOT_URLCONF = "backend.urls"
WSGI_APPLICATION = "backend.wsgi.application"

DATABASES = {
    "default": dj_database_url.config(default=DEFAULT_DATABASE_URL, conn_max_age=0),
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
USE_TZ = True
TIME_ZONE = "UTC"

# Vercel keeps what a function writes to stdout and stderr; the backend loggers report at INFO.
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"plain": {"format": "%(levelname)s %(name)s %(message)s"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "plain"}},
    "loggers": {"backend": {"handlers": ["console"], "level": "INFO"}},
}
