import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

from .host_config import csrf_origins, pg_options


def required(name):
    if value := os.environ.get(name):
        return value
    raise ImproperlyConfigured(f"Missing required setting: {name}")


SECRET_KEY = required("DJANGO_SECRET_KEY")
DEBUG = False
ALLOWED_HOSTS = os.environ.get("DJANGO_ALLOWED_HOSTS", "127.0.0.1,localhost").split(",")
CSRF_TRUSTED_ORIGINS = csrf_origins(os.environ)
ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
INSTALLED_APPS = [
    "django.contrib.admin.apps.SimpleAdminConfig",
    "django.contrib.auth",
    "django.contrib.messages",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.staticfiles",
    "rest_framework",
    "django_celery_beat",
    "accounts",
    "samples",
    "observations",
    "collection",
]
MIDDLEWARE = [
    "config.errors.BoundaryErrors",
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "accounts.session_generation.GenerationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
]
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ]
        },
    }
]
STATIC_URL = "/static/"
SPA_DIST = os.environ.get("AQ_SPA_DIST", "")
STATIC_ROOT = Path(os.environ.get("AQ_STATIC_ROOT", "/app/staticfiles"))
WHITENOISE_AUTOREFRESH = False
WHITENOISE_USE_FINDERS = False
DATABASES = {
    "default": {
        "ENGINE": "config.registered_pg",
        "NAME": required("POSTGRES_DB"),
        "USER": required("POSTGRES_USER"),
        "PASSWORD": required("POSTGRES_PASSWORD"),
        "HOST": os.environ.get("POSTGRES_HOST", "db"),
        "PORT": os.environ.get("POSTGRES_PORT", "5432"),
        "OPTIONS": pg_options(os.environ),
    }
}
USE_TZ = True
TIME_ZONE = "UTC"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": f"django.contrib.auth.password_validation.{validator}"}
    for validator in (
        "UserAttributeSimilarityValidator",
        "MinimumLengthValidator",
        "CommonPasswordValidator",
        "NumericPasswordValidator",
    )
]
SESSION_COOKIE_AGE = 8 * 60 * 60
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = os.environ.get("COOKIE_SECURE", "0") == "1"
CSRF_FAILURE_VIEW = "accounts.views.csrf_failure"
DATA_UPLOAD_MAX_MEMORY_SIZE = 16 * 1024
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["accounts.api.CsrfSessionAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["accounts.parsers.BoundedJSONParser"],
    "EXCEPTION_HANDLER": "accounts.api.handle_exception",
}
CELERY_BROKER_URL = os.environ.get("CELERY_BROKER_URL", "redis://redis:6379/0")
CELERY_TASK_DEFAULT_QUEUE = "s01.fixture"
CELERY_ACCEPT_CONTENT = ["json"]
CELERY_TASK_SERIALIZER = "json"
CELERY_TASK_ALWAYS_EAGER = False
CELERY_WORKER_PREFETCH_MULTIPLIER = 1
CELERY_TASK_IGNORE_RESULT = True
CELERY_RESULT_BACKEND = None
CELERY_BEAT_SCHEDULER = "config.scheduler:ObservedScheduler"
OPERATIONS_WORKER = os.environ.get("AQ_WORKER_NODE", "worker@local")
OPERATIONS_SAMPLE_SECONDS = 10
OPERATIONS_TTL_SECONDS = 30
CELERY_BROKER_CONNECTION_RETRY_ON_STARTUP = True
CELERY_TASK_PUBLISH_RETRY = False
CELERY_BROKER_CONNECTION_TIMEOUT = int(os.environ.get("REDIS_CONNECT_TIMEOUT", 1))
CELERY_BROKER_POOL_ACQUIRE_TIMEOUT = 1
CELERY_BROKER_TRANSPORT_OPTIONS = {
    "socket_connect_timeout": CELERY_BROKER_CONNECTION_TIMEOUT,
    "socket_timeout": 1,
    "max_retries": 0,
    "retry_on_timeout": False,
}

# Restricted to the validated web-only F instance. Actual execution has its own gate.
S08_FIXTURE_SCHEDULE = (
    os.environ.get("AQ_HOST_OFFLINE") == "1" and os.environ.get("AQ_S08_FIXTURE_SCHEDULE") == "1"
)
S03_FIXTURE_HTTP = os.environ.get("S03_FIXTURE_HTTP") == "1"

# A test namespace can only reach the fixed internal origin. Real jobs have a separate gate.
CNEMC_FIXTURE_HTTP = os.environ.get("CNEMC_FIXTURE_HTTP") == "1"
CNEMC_MODE = os.environ.get("CNEMC_MODE", "off")
if CNEMC_MODE not in {"off", "periodic"}:
    raise ImproperlyConfigured("Invalid CNEMC_MODE: expected off or periodic")

S02_STAGE_DIR = os.environ.get("S02_STAGE_DIR", "/run/s02-history")
S02_STAGE_REQUIRE_VOLATILE = os.environ.get("AQ_HOST_OFFLINE") == "1"
CELERY_TASK_ROUTES = {
    "collection.execute_run": {"queue": "s03.collection"},
    "collection.reconcile_due": {"queue": "s03.collection"},
    "observations.import_history": {"queue": "s02.history"},
    "observations.expire_stages": {"queue": "s02.history"},
    "observations.expire_research": {"queue": "s02.history"},
}

# Expire private export metadata independently of observation retention.
CELERY_BEAT_SCHEDULE = {
    "v4.expired-import-stages": {
        "task": "observations.expire_stages",
        "schedule": 60.0,
        "options": {"queue": "s02.history"},
    },
    "s05.expired-private-metadata": {
        "task": "observations.expire_research",
        "schedule": 60.0,
        "options": {"queue": "s02.history"},
    },
}
