from .common import *  # noqa

DOMAIN_NAME = os.getenv("DOMAIN_NAME", "djangoproject.com")

if not os.getenv("DJANGO_DB_NAME"):
    raise ValueError("You must set DJANGO_DB_NAME in deployed environments.")

ALLOWED_HOSTS = [
    f"www.{DOMAIN_NAME}",
    DOMAIN_NAME,
    f"docs.{DOMAIN_NAME}",
    f"dashboard.{DOMAIN_NAME}",
] + SECRETS.get("allowed_hosts", [])

LOCALE_MIDDLEWARE_EXCLUDED_HOSTS = [f"docs.{DOMAIN_NAME}"]

DEBUG = os.getenv("DJANGO_DEBUG", "false").lower() == "true"
THUMBNAIL_DEBUG = DEBUG

CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.redis.RedisCache",
        "LOCATION": SECRETS.get("cache_default_url", "redis://localhost:6379"),
    },
    # We use a separate cache for docs so we can purge it when docs are rebuilt
    "docs-pages": {
        "BACKEND": "django.core.cache.backends.redis.RedisCache",
        "LOCATION": SECRETS.get("cache_docs_url", "redis://localhost:6379/2"),
    },
}

CSRF_COOKIE_SECURE = True

LOGGING["handlers"]["syslog"] = {
    "formatter": "full",
    "level": "DEBUG",
    "class": "logging.handlers.SysLogHandler",
    "address": "/dev/log",
    "facility": "local4",
}
LOGGING["loggers"]["django.request"]["handlers"].append("syslog")

MEDIA_ROOT = DATA_DIR / "media"

MIDDLEWARE = (
    ["django.middleware.cache.UpdateCacheMiddleware"]
    + MIDDLEWARE
    + ["django.middleware.cache.FetchFromCacheMiddleware"]
)

SESSION_COOKIE_SECURE = True

AWS_STORAGE_BUCKET_NAME = (
    (SECRETS.get("aws_storage_bucket_name") or "").strip()
    or (os.getenv("AWS_STORAGE_BUCKET_NAME") or "").strip()
    or None
)
AWS_S3_REGION_NAME = (
    (SECRETS.get("aws_s3_region_name") or "").strip()
    or (os.getenv("AWS_S3_REGION_NAME") or "").strip()
    or None
)

if AWS_STORAGE_BUCKET_NAME:
    _custom_domain = (
        (SECRETS.get("aws_s3_custom_domain") or "").strip()
        or (os.getenv("AWS_S3_CUSTOM_DOMAIN") or "").strip()
        or f"media.{DOMAIN_NAME}"
    ).rstrip("/")
    if "://" in _custom_domain or "/" in _custom_domain:
        raise ValueError(
            "AWS_S3_CUSTOM_DOMAIN must be a hostname without a scheme or path."
        )
    # Mirror key S3 options as top-level AWS_* settings because
    # sorl-thumbnail==12.11.0 instantiates THUMBNAIL_STORAGE and deserialized
    # cached images via zero-arg S3Storage(), ignoring STORAGES[...]["OPTIONS"].
    # AWS_S3_FILE_OVERWRITE is intentionally left unset (defaults to True) so
    # @2x thumbnails overwrite cleanly while STORAGES["default"] sets False.
    AWS_S3_CUSTOM_DOMAIN = _custom_domain
    AWS_QUERYSTRING_AUTH = False
    MEDIA_URL = f"https://{AWS_S3_CUSTOM_DOMAIN}/"
    _s3_options = {
        "bucket_name": AWS_STORAGE_BUCKET_NAME,
        "custom_domain": AWS_S3_CUSTOM_DOMAIN,
        "querystring_auth": AWS_QUERYSTRING_AUTH,
        "file_overwrite": False,
    }
    if AWS_S3_REGION_NAME:
        _s3_options["region_name"] = AWS_S3_REGION_NAME
    _default_storage = {
        "BACKEND": "storages.backends.s3.S3Storage",
        "OPTIONS": _s3_options,
    }
else:
    MEDIA_URL = f"https://media.{DOMAIN_NAME}/"
    _default_storage = {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
    }

STORAGES = {
    "default": _default_storage,
    "staticfiles": {
        "BACKEND": "django.contrib.staticfiles.storage.ManifestStaticFilesStorage",
    },
}

THUMBNAIL_STORAGE = STORAGES["default"]["BACKEND"]

STATIC_ROOT = DATA_DIR / "static"

STATIC_URL = f"https://static.{DOMAIN_NAME}/"

# Docs settings
DOCS_BUILD_ROOT = DATA_DIR / "data" / "docbuilds"

# django-hosts settings

HOST_SCHEME = "https"

PARENT_HOST = DOMAIN_NAME

# django-push settings

PUSH_SSL_CALLBACK = True

# Log errors to Sentry instead of email, if available.
if "sentry_dsn" in SECRETS and not DEBUG:
    import sentry_sdk
    from sentry_sdk.integrations.django import DjangoIntegration
    from sentry_sdk.integrations.redis import RedisIntegration

    sentry_sdk.init(
        dsn=SECRETS["sentry_dsn"],
        integrations=[
            DjangoIntegration(transaction_style="function_name"),
            RedisIntegration(),
        ],
        traces_sample_rate=0.1,
        profiles_sample_rate=1.0,
    )

# RECAPTCHA KEYS
# Defaults will trigger 'django_recaptcha.recaptcha_test_key_error' system check
if "recaptcha_public_key" in SECRETS:
    RECAPTCHA_PUBLIC_KEY = SECRETS.get("recaptcha_public_key")
    RECAPTCHA_PRIVATE_KEY = SECRETS.get("recaptcha_private_key")

# Release artifacts are uploaded via the admin and are about 10Mb each
# The nginx configuration still restricts the upload size on most pages.
DATA_UPLOAD_MAX_MEMORY_SIZE = 50 * 1024 * 1024  # 50 Mb
