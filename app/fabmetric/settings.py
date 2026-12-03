import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
# Secrets and local settings (DB login, Gemini key and model) live in app/.env, never in code.
load_dotenv(BASE_DIR / ".env")

SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY") or "dev-only-not-secret"
DEBUG = (os.environ.get("DJANGO_DEBUG") or "1") == "1"
ALLOWED_HOSTS = ["*"]

INSTALLED_APPS = ["django.contrib.staticfiles", "console"]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
]
ROOT_URLCONF = "fabmetric.urls"
TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates",
    "APP_DIRS": True,
    "OPTIONS": {"context_processors": ["django.template.context_processors.request"]},
}]
WSGI_APPLICATION = "fabmetric.wsgi.application"
DATABASES = {}
STATIC_URL = "static/"

# agent.live_backend: PostgreSQL + Gemini agent (see app/agent/).
# console.mock_backend: canned demo data, no database or API key needed.
FABMETRIC_BACKEND = os.environ.get("FABMETRIC_BACKEND") or "agent.live_backend"
