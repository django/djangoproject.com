from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.core.files.storage import FileSystemStorage
from django.utils.module_loading import import_string


def _get_s3_storage_class():
    try:
        from storages.backends.s3 import S3Storage
    except ImportError:
        return None
    return S3Storage


def get_overwrite_storage():
    """
    Return the default storage backend configured to overwrite existing files.

    Used for files whose exact names must stay stable across uploads (release
    artifacts and offline documentation zips).
    """
    default_config = settings.STORAGES.get("default", {})
    backend = default_config.get(
        "BACKEND", "django.core.files.storage.FileSystemStorage"
    )
    options = dict(default_config.get("OPTIONS", {}))
    storage_class = import_string(backend)

    if issubclass(storage_class, FileSystemStorage):
        options["allow_overwrite"] = True
        return storage_class(**options)

    s3_storage_class = _get_s3_storage_class()
    if s3_storage_class is not None and issubclass(storage_class, s3_storage_class):
        options["file_overwrite"] = True
        return storage_class(**options)

    return storage_class(**options)


def save_overwriting(name, content):
    """
    Save `content` to `name` in default storage without a pre-save delete.

    Raises ImproperlyConfigured if the configured backend does not support
    overwriting existing files safely.
    """
    storage = get_overwrite_storage()
    s3_storage_class = _get_s3_storage_class()
    can_overwrite = isinstance(storage, FileSystemStorage) or (
        s3_storage_class is not None
        and isinstance(storage, s3_storage_class)
        and storage.file_overwrite
    )
    if not can_overwrite:
        raise ImproperlyConfigured(
            f"Storage backend {storage.__class__.__qualname__} does not support "
            "overwriting files safely."
        )
    return storage.save(name, content)
