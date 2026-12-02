import json
import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent
DEBUG = os.getenv("DJANGO_DEVELOPMENT") == "1"
SECRET_KEY = os.getenv("SECRET_KEY") or ("development-only-" * 4 if DEBUG else "")
if not DEBUG and len(SECRET_KEY) < 50:
    raise ImproperlyConfigured("Set a randomly generated SECRET_KEY of at least 50 characters.")
ALLOWED_HOSTS = ["localhost", "127.0.0.1", *os.getenv("APP_HOSTS", "").split(",")]
ALLOWED_HOSTS = [host.strip() for host in ALLOWED_HOSTS if host.strip()]
CSRF_TRUSTED_ORIGINS = [
    origin.strip() for origin in os.getenv("CSRF_TRUSTED_ORIGINS", "").split(",") if origin.strip()
]

INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.staticfiles",
    "django_otp",
    "django_otp.plugins.otp_totp",
    "workspace",
]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "workspace.middleware.ResponseHeaders",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
AUTH_USER_MODEL = "workspace.User"
ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
USE_TZ = True
TIME_ZONE = "UTC"
DATA_UPLOAD_MAX_MEMORY_SIZE = 32 * 1024 * 1024
FILE_UPLOAD_MAX_MEMORY_SIZE = 512 * 1024
CSRF_FAILURE_VIEW = "workspace.middleware.csrf_failure"

if os.getenv("DB_HOST"):
    DATABASES = {"default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.getenv("DB_NAME", "elryan"),
        "USER": os.getenv("DB_USER", "elryan_app"),
        "PASSWORD": os.environ["APP_DB_PASSWORD"],
        "HOST": os.environ["DB_HOST"],
        "PORT": os.getenv("DB_PORT", "5432"),
        "OPTIONS": {"sslmode": os.getenv("DB_SSLMODE", "prefer"), "connect_timeout": 5},
    }}
elif DEBUG:
    DATABASES = {"default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": os.getenv("SQLITE_PATH", BASE_DIR / "development.sqlite3"),
    }}
else:
    raise ImproperlyConfigured("Set DB_HOST to a PostgreSQL server.")

PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
]
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 12}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
SESSION_COOKIE_NAME = "elryan_session"
CSRF_COOKIE_NAME = "elryan_csrf"
SESSION_COOKIE_AGE = 8 * 60 * 60
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Strict"
SESSION_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SECURE = not DEBUG
SECURE_SSL_REDIRECT = not DEBUG
SECURE_REDIRECT_EXEMPT = [r"^healthz/$"]
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_HSTS_SECONDS = 31536000 if not DEBUG else 0
SECURE_REFERRER_POLICY = "no-referrer"
OTP_TOTP_ISSUER = "Elryan API Hub"

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
WEB_DIST = Path(os.getenv("WEB_DIST", BASE_DIR.parent / "web" / "dist"))
STATICFILES_DIRS = [("assets", WEB_DIST / "assets")] if (WEB_DIST / "assets").is_dir() else []
WHITENOISE_MAX_AGE = 3600
WHITENOISE_IMMUTABLE_FILE_TEST = r"^/static/assets/.+-[A-Za-z0-9_-]{8,}\.[^.]+$"

PRODUCTION_ENABLED = os.getenv("ELRYAN_PRODUCTION_ENABLED") == "1"
DEMO_ENABLED = DEBUG and os.getenv("ELRYAN_DEMO_ROUTE") == "1"
try:
    APPROVED_TARGETS = json.loads(os.getenv("ELRYAN_APPROVED_TARGETS", "[]"))
except ValueError as exc:
    raise ImproperlyConfigured("ELRYAN_APPROVED_TARGETS must be valid JSON.") from exc
if not isinstance(APPROVED_TARGETS, list):
    raise ImproperlyConfigured("ELRYAN_APPROVED_TARGETS must be an array.")
if DEMO_ENABLED:
    APPROVED_TARGETS.append({"environment": "staging", "origin": "http://mock-api:8050", "demo": True})
RUNNER_CREDENTIALS_FILE = os.getenv("ELRYAN_CREDENTIALS_FILE", "")
RUNNER_CA_FILE = os.getenv("ELRYAN_CA_FILE") or None
