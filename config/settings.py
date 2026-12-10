"""
Django settings for the funky-lobsters project.

12-factor: every secret and every environment-specific value comes from an
environment variable. Locally these are read from a `.env` file (never committed;
copy `.env.example`). On Render they are set in the dashboard / render.yaml.
"""

import os
import sys
from pathlib import Path

import dj_database_url
from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent

# Load variables from a local .env file if there is one (local development only).
load_dotenv(BASE_DIR / ".env")

TESTING = len(sys.argv) > 1 and sys.argv[1] == "test"


def env_bool(name, default=False):
    return os.environ.get(name, str(default)).strip().lower() in ("1", "true", "yes", "on")


def env_list(name):
    return [item.strip() for item in os.environ.get(name, "").split(",") if item.strip()]


def env_seconds(name, default):
    """A number of seconds from an environment variable; the default if it's missing, not a number or negative."""
    try:
        value = float(os.environ.get(name) or default)
    except ValueError:
        return default
    return value if value >= 0 else default


# --- Core security settings ---------------------------------------------------

DEBUG = env_bool("DEBUG", default=False)

SECRET_KEY = os.environ.get("SECRET_KEY")
if not SECRET_KEY:
    if DEBUG or TESTING:
        SECRET_KEY = "django-insecure-local-development-only"
    else:
        raise ImproperlyConfigured("SECRET_KEY environment variable is not set.")

ALLOWED_HOSTS = env_list("ALLOWED_HOSTS") or ["localhost", "127.0.0.1"]
CSRF_TRUSTED_ORIGINS = env_list("CSRF_TRUSTED_ORIGINS")

# Render sets this automatically to the app's public hostname, e.g. funky-lobsters-staging.onrender.com
RENDER_EXTERNAL_HOSTNAME = os.environ.get("RENDER_EXTERNAL_HOSTNAME")
if RENDER_EXTERNAL_HOSTNAME:
    ALLOWED_HOSTS.append(RENDER_EXTERNAL_HOSTNAME)
    CSRF_TRUSTED_ORIGINS.append(f"https://{RENDER_EXTERNAL_HOSTNAME}")

if not DEBUG and not TESTING:
    # Render terminates HTTPS in front of the app and tells us via this header.
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    # HSTS (issue #120): tells browsers "only ever use https for this site" for the next hour.
    # Kept short on purpose: if https ever broke, browsers would only refuse plain http for an hour.
    # Not extended to subdomains and not on the browsers' preload list (both are hard to undo).
    SECURE_HSTS_SECONDS = 3600
    SECURE_HSTS_INCLUDE_SUBDOMAINS = False
    SECURE_HSTS_PRELOAD = False


# --- Applications ---------------------------------------------------------------

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "accounts",
    "core",
    "abtest",
    "jobs",
    "profiles",
    "recommendations",
    "tracker",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",  # serves static files in production
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "core.context_processors.nav",  # which menu item to highlight (#70)
                "core.context_processors.page_photo",  # the photo at the top of the page (#92)
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"


# --- Database ---------------------------------------------------------------------
# The app always uses Postgres via DATABASE_URL (Neon dev DB locally; staging and production each have their own Neon DB on Render).
# Tests use a throwaway SQLite database unless TEST_DATABASE_URL is set.

if TESTING:
    test_url = os.environ.get("TEST_DATABASE_URL")
    DATABASES = {
        "default": dj_database_url.parse(test_url)
        if test_url
        else {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}
    }
else:
    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        raise ImproperlyConfigured(
            "DATABASE_URL is not set. Copy .env.example to .env and paste your Neon "
            "dev connection string into it (see README.md)."
        )
    DATABASES = {
        "default": dj_database_url.parse(
            database_url, conn_max_age=600, conn_health_checks=True
        )
    }
    # Postgres only: give up connecting after 10 seconds (Neon can take a few seconds to wake up) instead of
    # waiting forever, so pages (and /health/) report a database problem instead of hanging until the web
    # server kills the request. Other databases (e.g. a local SQLite file) don't accept this option.
    if "postgresql" in DATABASES["default"]["ENGINE"]:
        DATABASES["default"].setdefault("OPTIONS", {})["connect_timeout"] = 10

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"


# --- Authentication ---------------------------------------------------------------

AUTH_USER_MODEL = "accounts.User"  # login is by email, see accounts/models.py

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LOGIN_URL = "login"

# Wrong-password limit (issue #120, accounts/login_limit.py): after LOGIN_FAILURE_LIMIT failed log ins for one email,
# or LOGIN_FAILURE_IP_LIMIT from one internet address, within the window, the log in page refuses further attempts
# until the window has passed. The per-address limit is high because many people share one address (Yale Wi-Fi).
LOGIN_FAILURE_LIMIT = 5
LOGIN_FAILURE_IP_LIMIT = 50
LOGIN_FAILURE_WINDOW_MINUTES = 15
# On Render the app sits behind Render's proxy, so the visitor's real address is in the X-Forwarded-For header
# (REMOTE_ADDR is the proxy's address, shared by everyone). Trusted only on Render; off locally and in tests.
LOGIN_TRUST_X_FORWARDED_FOR = env_bool("LOGIN_TRUST_X_FORWARDED_FOR", default=bool(RENDER_EXTERNAL_HOSTNAME))
LOGIN_REDIRECT_URL = "home"
LOGOUT_REDIRECT_URL = "home"


# --- Internationalization ---------------------------------------------------------

LANGUAGE_CODE = "en-us"
TIME_ZONE = "America/New_York"
USE_I18N = True
USE_TZ = True


# --- Static files (CSS, JavaScript, images) ------------------------------------
# Collected into staticfiles/ at build time and served by WhiteNoise.

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"]
# Locally and in tests, serve static files straight from the app folders (no collectstatic needed).
WHITENOISE_AUTOREFRESH = DEBUG or TESTING
WHITENOISE_USE_FINDERS = DEBUG or TESTING
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {
        "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"
        if (DEBUG or TESTING)
        else "whitenoise.storage.CompressedManifestStaticFilesStorage"
    },
}


# --- Logging: everything goes to stdout (12-factor) ----------------------------

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "simple": {"format": "{levelname} {asctime} {name}: {message}", "style": "{"},
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "stream": "ext://sys.stdout",
            "formatter": "simple",
        },
    },
    "root": {"handlers": ["console"], "level": os.environ.get("LOG_LEVEL", "INFO")},
}


# --- Email (password reset, issue #118) --------------------------------------------
# Any SMTP provider works (Resend, Postmark, Brevo...); everything comes from environment variables.
# Without EMAIL_HOST: locally (DEBUG) the email is printed in the terminal so you can click the link; on
# Render (no DEBUG) it is dropped, never written to the logs (a reset link there would let anyone with log
# access take over the account), and a warning is printed at startup. Tests always use Django's in-memory
# test outbox, never a real server.
# Render's free plan blocks the usual SMTP ports 25, 465 and 587: use the provider's alternative port
# (Resend: 2587, Brevo and Postmark: 2525). See README, "Email (password reset)".
EMAIL_HOST = os.environ.get("EMAIL_HOST", "").strip()
if EMAIL_HOST:
    EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
    EMAIL_PORT = int(os.environ.get("EMAIL_PORT") or 587)
    EMAIL_HOST_USER = os.environ.get("EMAIL_HOST_USER", "")
    EMAIL_HOST_PASSWORD = os.environ.get("EMAIL_HOST_PASSWORD", "")
    EMAIL_USE_TLS = env_bool("EMAIL_USE_TLS", default=True)
    EMAIL_TIMEOUT = 10  # seconds; a blocked or slow mail server can't freeze the page
elif DEBUG or TESTING:
    EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
else:
    EMAIL_BACKEND = "django.core.mail.backends.dummy.EmailBackend"
    # Logging isn't set up yet while settings load, so print straight to the server log (stderr).
    print("WARNING: EMAIL_HOST not set: password reset emails are NOT being sent (see README).", file=sys.stderr)
DEFAULT_FROM_EMAIL = os.environ.get("DEFAULT_FROM_EMAIL") or "Prospect <no-reply@example.com>"


# --- AI (OpenRouter) ---------------------------------------------------------------
# Called only from the server (recommendations/ai.py). The key lives in an environment variable,
# never in git. Without a key the recommendations page shows a friendly "try again later" message.
# `manage.py seed` also loads the real startups in jobs/data/startups.csv and imports their jobs (issues #34, #67).
# Render runs seed on every start, so staging and production stay up to date without anyone running it by hand.
# Always off in tests, so tests never reach the real job boards.
SEED_IMPORTS_REAL_JOBS = env_bool("SEED_IMPORTS_REAL_JOBS", default=True) and not TESTING
# Total time limit, in seconds, for that import plus the logo colours while the app starts (issue #69): a slow job
# board can never keep a sleeping site from waking up. Companies left over get their turn on the next start or in the
# daily "Refresh startups" GitHub Action. 0 skips all network work at start-up (the grader accounts still load).
SEED_IMPORT_SECONDS = env_seconds("SEED_IMPORT_SECONDS", default=30)
# The 10 fake demo companies (jobs/demo_data.py) are only for a laptop with no internet: off unless SEED_DEMO_DATA=true.
# Staging and production show real startups only (issue #90; migration jobs/0011 removed the ones already there).
SEED_DEMO_DATA = env_bool("SEED_DEMO_DATA", default=False)

OPENROUTER_API_KEY = os.environ.get("OPENROUTER_API_KEY", "")
if TESTING:
    OPENROUTER_API_KEY = ""  # safety net: tests can never reach the real AI, even with a key in .env
OPENROUTER_MODEL = os.environ.get("OPENROUTER_MODEL") or "openai/gpt-4o-mini"
OPENROUTER_TIMEOUT_SECONDS = int(os.environ.get("OPENROUTER_TIMEOUT_SECONDS") or 25)
# Startup scout (issue #108): let the AI read startups' own careers pages (jobs/page_reader.py). Off = job boards only.
SCOUT_READS_CAREERS_PAGES = env_bool("SCOUT_READS_CAREERS_PAGES", default=True)
