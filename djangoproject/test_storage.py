import copy
import importlib.util
import os
import sys
from unittest.mock import patch

from django.contrib import admin
from django.core.exceptions import ImproperlyConfigured
from django.core.files.base import ContentFile
from django.core.files.storage import (
    FileSystemStorage,
    InMemoryStorage,
    default_storage,
)
from django.test import SimpleTestCase, TestCase, override_settings
from django.utils.functional import empty
from sorl.thumbnail import default as thumbnail_default
from sorl.thumbnail.images import deserialize_image_file, get_or_create_storage
from storages.backends.s3 import S3Storage

from blog.models import ImageUpload
from djangoproject.settings import common as common_settings
from djangoproject.storage import get_overwrite_storage, save_overwriting
from djangoproject.testing import FakeS3Session
from fundraising.models import DjangoHero
from fundraising.tests.utils import ImageFileFactory
from releases.models import Release, get_storage


def _load_prod_settings(env, secrets=None):
    """Load djangoproject.settings.prod with isolated env and SECRETS."""
    prod_path = os.path.join(os.path.dirname(__file__), "settings", "prod.py")
    module_name = "djangoproject.settings._prod_under_test"
    spec = importlib.util.spec_from_file_location(module_name, prod_path)
    module = importlib.util.module_from_spec(spec)
    module.__package__ = "djangoproject.settings"

    env_vars = {"DJANGO_DB_NAME": "djangoproject", **env}
    original_logging = copy.deepcopy(common_settings.LOGGING)
    original_secrets = common_settings.SECRETS
    try:
        common_settings.LOGGING = copy.deepcopy(original_logging)
        common_settings.SECRETS = dict(secrets or {"secret_key": "test"})
        with patch.dict(os.environ, env_vars, clear=True):
            sys.modules[module_name] = module
            spec.loader.exec_module(module)
        return module
    finally:
        sys.modules.pop(module_name, None)
        common_settings.LOGGING = original_logging
        common_settings.SECRETS = original_secrets


class ProdSettingsStorageTests(SimpleTestCase):
    def test_defaults_to_filesystem_storage_without_bucket(self):
        prod = _load_prod_settings({})
        self.assertEqual(
            prod.STORAGES["default"],
            {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        )
        self.assertEqual(
            prod.THUMBNAIL_STORAGE,
            "django.core.files.storage.FileSystemStorage",
        )
        self.assertEqual(prod.MEDIA_URL, "https://media.djangoproject.com/")
        self.assertIsNone(prod.AWS_STORAGE_BUCKET_NAME)

    def test_empty_or_whitespace_bucket_uses_filesystem_storage(self):
        for value in ("", "   "):
            with self.subTest(value=value):
                prod = _load_prod_settings({"AWS_STORAGE_BUCKET_NAME": value})
                self.assertEqual(
                    prod.STORAGES["default"]["BACKEND"],
                    "django.core.files.storage.FileSystemStorage",
                )
                self.assertEqual(
                    prod.THUMBNAIL_STORAGE,
                    "django.core.files.storage.FileSystemStorage",
                )
                self.assertIsNone(prod.AWS_STORAGE_BUCKET_NAME)

    def test_s3_enabled_via_env_without_aws_keys(self):
        prod = _load_prod_settings(
            {
                "AWS_STORAGE_BUCKET_NAME": "  django-media-prod  ",
                "AWS_S3_REGION_NAME": "  us-east-1  ",
            }
        )
        self.assertEqual(
            prod.STORAGES["default"],
            {
                "BACKEND": "storages.backends.s3.S3Storage",
                "OPTIONS": {
                    "bucket_name": "django-media-prod",
                    "region_name": "us-east-1",
                    "custom_domain": "media.djangoproject.com",
                    "querystring_auth": False,
                    "file_overwrite": False,
                },
            },
        )
        self.assertEqual(prod.AWS_STORAGE_BUCKET_NAME, "django-media-prod")
        self.assertEqual(prod.AWS_S3_REGION_NAME, "us-east-1")
        self.assertEqual(prod.AWS_S3_CUSTOM_DOMAIN, "media.djangoproject.com")
        self.assertIs(prod.AWS_QUERYSTRING_AUTH, False)
        self.assertFalse(hasattr(prod, "AWS_S3_FILE_OVERWRITE"))
        self.assertEqual(prod.THUMBNAIL_STORAGE, "storages.backends.s3.S3Storage")
        self.assertEqual(prod.MEDIA_URL, "https://media.djangoproject.com/")

    def test_s3_enabled_via_secrets_only_no_env_vars(self):
        prod = _load_prod_settings(
            {},
            secrets={
                "secret_key": "test",
                "aws_storage_bucket_name": "secrets-only-bucket",
                "aws_s3_region_name": "eu-central-1",
                "aws_s3_custom_domain": "  media.secrets.example/  ",
            },
        )
        self.assertEqual(prod.AWS_STORAGE_BUCKET_NAME, "secrets-only-bucket")
        self.assertEqual(prod.AWS_S3_REGION_NAME, "eu-central-1")
        self.assertEqual(prod.AWS_S3_CUSTOM_DOMAIN, "media.secrets.example")
        self.assertIs(prod.AWS_QUERYSTRING_AUTH, False)
        self.assertEqual(prod.THUMBNAIL_STORAGE, "storages.backends.s3.S3Storage")
        self.assertEqual(prod.MEDIA_URL, "https://media.secrets.example/")
        self.assertEqual(
            prod.STORAGES["default"]["OPTIONS"],
            {
                "bucket_name": "secrets-only-bucket",
                "region_name": "eu-central-1",
                "custom_domain": "media.secrets.example",
                "querystring_auth": False,
                "file_overwrite": False,
            },
        )

    def test_secrets_precedence_and_whitespace_secret_falls_through(self):
        prod = _load_prod_settings(
            {
                "AWS_STORAGE_BUCKET_NAME": "env-bucket",
                "AWS_S3_REGION_NAME": "eu-west-1",
            },
            secrets={
                "secret_key": "test",
                "aws_storage_bucket_name": "   ",
                "aws_s3_region_name": "us-west-2",
                "aws_s3_custom_domain": "cdn.example.org",
            },
        )
        self.assertEqual(prod.AWS_STORAGE_BUCKET_NAME, "env-bucket")
        self.assertEqual(prod.AWS_S3_REGION_NAME, "us-west-2")
        self.assertEqual(prod.AWS_S3_CUSTOM_DOMAIN, "cdn.example.org")
        self.assertEqual(prod.MEDIA_URL, "https://cdn.example.org/")

    def test_custom_domain_via_env_and_validation(self):
        prod = _load_prod_settings(
            {
                "AWS_STORAGE_BUCKET_NAME": "django-media-prod",
                "AWS_S3_CUSTOM_DOMAIN": "  cdn.env.example/  ",
            }
        )
        self.assertEqual(prod.AWS_S3_CUSTOM_DOMAIN, "cdn.env.example")
        self.assertEqual(prod.MEDIA_URL, "https://cdn.env.example/")

        for bad_domain in (
            "https://media.example.org",
            "http://media.example.org/",
            "media.example.org/subpath",
        ):
            with self.subTest(bad_domain=bad_domain):
                with self.assertRaises(ValueError):
                    _load_prod_settings(
                        {
                            "AWS_STORAGE_BUCKET_NAME": "django-media-prod",
                            "AWS_S3_CUSTOM_DOMAIN": bad_domain,
                        }
                    )

    def test_domain_name_updates_default_domain_and_omits_unset_region(self):
        prod = _load_prod_settings(
            {
                "DOMAIN_NAME": "staging.djangoproject.com",
                "AWS_STORAGE_BUCKET_NAME": "django-media-staging",
                "AWS_S3_REGION_NAME": "   ",
            }
        )
        self.assertIsNone(prod.AWS_S3_REGION_NAME)
        self.assertNotIn("region_name", prod.STORAGES["default"]["OPTIONS"])
        self.assertEqual(prod.AWS_S3_CUSTOM_DOMAIN, "media.staging.djangoproject.com")
        self.assertEqual(prod.MEDIA_URL, "https://media.staging.djangoproject.com/")


class OverwriteStorageTests(SimpleTestCase):
    def test_default_returns_filesystem_storage_with_allow_overwrite(self):
        storage = get_storage()
        self.assertIsInstance(storage, FileSystemStorage)
        self.assertEqual(
            storage.get_available_name("releases/test.tar.gz"), "releases/test.tar.gz"
        )

    @override_settings(
        STORAGES={
            "default": {
                "BACKEND": "storages.backends.s3.S3Storage",
                "OPTIONS": {
                    "bucket_name": "test-bucket",
                    "region_name": "us-east-1",
                    "custom_domain": "media.example.com",
                    "querystring_auth": False,
                    "file_overwrite": False,
                },
            }
        }
    )
    def test_s3_returns_s3_storage_with_file_overwrite(self):
        storage = get_storage()
        self.assertIsInstance(storage, S3Storage)
        self.assertIs(storage.file_overwrite, True)
        self.assertEqual(storage.bucket_name, "test-bucket")
        self.assertEqual(storage.region_name, "us-east-1")
        self.assertEqual(storage.custom_domain, "media.example.com")
        self.assertIs(storage.querystring_auth, False)

    @override_settings(
        STORAGES={
            "default": {
                "BACKEND": "django.core.files.storage.InMemoryStorage",
            }
        }
    )
    def test_other_storage_backend_returns_instance_and_rejects_unsafe_overwrite(self):
        storage = get_overwrite_storage()
        self.assertIsInstance(storage, InMemoryStorage)
        with self.assertRaises(ImproperlyConfigured):
            save_overwriting("docs/django-docs-dev-en.zip", ContentFile(b"zip"))


class MockedS3OperationsTests(TestCase):
    def setUp(self):
        super().setUp()
        self.store = {}
        self.fake_session = FakeS3Session(self.store)
        session_patcher = patch.object(
            S3Storage, "_create_session", return_value=self.fake_session
        )
        session_patcher.start()
        self.addCleanup(session_patcher.stop)

        # Ensure sorl-thumbnail picks up overridden settings cleanly.
        self.addCleanup(self._reset_thumbnail_storage)
        self._reset_thumbnail_storage()

    def _reset_thumbnail_storage(self):
        thumbnail_default.storage._wrapped = empty
        get_or_create_storage.cache_clear()

    def _s3_settings(self, **extra):
        return {
            "AWS_STORAGE_BUCKET_NAME": "test-media-bucket",
            "AWS_S3_REGION_NAME": "us-east-1",
            "AWS_S3_CUSTOM_DOMAIN": "media.djangoproject.com",
            "AWS_QUERYSTRING_AUTH": False,
            "THUMBNAIL_STORAGE": "storages.backends.s3.S3Storage",
            "STORAGES": {
                "default": {
                    "BACKEND": "storages.backends.s3.S3Storage",
                    "OPTIONS": {
                        "bucket_name": "test-media-bucket",
                        "region_name": "us-east-1",
                        "custom_domain": "media.djangoproject.com",
                        "querystring_auth": False,
                        "file_overwrite": False,
                    },
                },
                "staticfiles": {
                    "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage",
                },
            },
            **extra,
        }

    def test_s3_default_storage_does_not_overwrite_existing_files(self):
        with override_settings(**self._s3_settings()):
            first = default_storage.save("uploads/logo.png", ContentFile(b"first"))
            second = default_storage.save("uploads/logo.png", ContentFile(b"second"))

            self.assertEqual(first, "uploads/logo.png")
            self.assertNotEqual(second, first)
            self.assertTrue(default_storage.exists(first))
            self.assertTrue(default_storage.exists(second))
            with default_storage.open(first, "rb") as fp:
                self.assertEqual(fp.read(), b"first")
            with default_storage.open(second, "rb") as fp:
                self.assertEqual(fp.read(), b"second")
            self.assertEqual(
                default_storage.url(first),
                "https://media.djangoproject.com/uploads/logo.png",
            )
            default_storage.delete(first)
            self.assertFalse(default_storage.exists(first))

    def test_release_upload_overwrite_and_clear_on_s3(self):
        form_class = admin.site.get_model_admin(Release).get_form(request=None)
        with override_settings(**self._s3_settings()):
            storage = get_storage()
            for field_name in ("tarball", "wheel", "checksum"):
                field = Release._meta.get_field(field_name)
                self.addCleanup(setattr, field, "storage", field.storage)
                field.storage = storage

            initial_files = {
                "tarball": ContentFile(b"tar-v1", name="django-5.2.tar.gz"),
                "wheel": ContentFile(b"whl-v1", name="django-5.2-py3-none-any.whl"),
                "checksum": ContentFile(b"sig-v1", name="checksum.txt"),
            }
            form = form_class(data={"version": "5.2"}, files=initial_files)
            self.assertTrue(form.is_valid(), form.errors.as_json())
            release = form.save()

            expected_keys = {
                "tarball": "releases/5.2/django-5.2.tar.gz",
                "wheel": "releases/5.2/django-5.2-py3-none-any.whl",
                "checksum": "pgp/Django-5.2.checksum.txt",
            }
            for attr, key in expected_keys.items():
                self.assertEqual(getattr(release, attr).name, key)
                self.assertIn(("test-media-bucket", key), self.store)
                self.assertEqual(
                    getattr(release, attr).url,
                    f"https://media.djangoproject.com/{key}",
                )

            updated_files = {
                "tarball": ContentFile(b"tar-v2", name="django-5.2.tar.gz"),
                "wheel": ContentFile(b"whl-v2", name="django-5.2-py3-none-any.whl"),
                "checksum": ContentFile(b"sig-v2", name="checksum.txt"),
            }
            form = form_class(
                instance=release, data={"version": "5.2"}, files=updated_files
            )
            self.assertTrue(form.is_valid(), form.errors.as_json())
            release = form.save()

            self.assertEqual(
                {key for _, key in self.store}, set(expected_keys.values())
            )
            for attr, expected_bytes in (
                ("tarball", b"tar-v2"),
                ("wheel", b"whl-v2"),
                ("checksum", b"sig-v2"),
            ):
                key = expected_keys[attr]
                self.assertEqual(
                    self.store[("test-media-bucket", key)][0], expected_bytes
                )

            clear_data = {
                "version": "5.2",
                **{f"{attr}-clear": True for attr in expected_keys},
            }
            form = form_class(instance=release, data=clear_data)
            self.assertTrue(form.is_valid(), form.errors.as_json())
            release = form.save()

            for attr, key in expected_keys.items():
                self.assertFalse(getattr(release, attr))
                self.assertNotIn(("test-media-bucket", key), self.store)

    def test_image_upload_full_url_and_admin_thumbnail_on_s3(self):
        with (
            override_settings(**self._s3_settings()),
            patch.object(
                S3Storage,
                "path",
                side_effect=AssertionError("S3Storage.path must not be called"),
            ),
        ):
            upload = ImageUpload(title="test", alt_text="Blog image")
            upload.image.storage = default_storage
            upload.image.save("blog.png", ImageFileFactory("blog.png"), save=False)
            self.assertEqual(
                upload.full_url,
                f"https://media.djangoproject.com/{upload.image.name}",
            )

            html = admin.site.get_model_admin(ImageUpload).thumbnail(upload)
            self.assertIn('<img src="https://media.djangoproject.com/cache/', html)
            self.assertIn('alt="Blog image"', html)
            self.assertNotIn("?", html)

            s3_keys = {key for _, key in self.store}
            cache_keys = [k for k in s3_keys if k.startswith("cache/")]
            self.assertEqual(len(cache_keys), 2)
            self.assertTrue(any("@2x." in k for k in cache_keys))

    def test_sorl_thumbnail_works_with_s3_storage_without_path(self):
        with (
            override_settings(**self._s3_settings()),
            patch.object(
                S3Storage,
                "path",
                side_effect=AssertionError("S3Storage.path must not be called"),
            ),
        ):
            hero = DjangoHero(approved=True, is_visible=True)
            hero.logo.storage = default_storage
            hero.logo.save("hero.png", ImageFileFactory("hero.png"), save=False)

            thumbnail = hero.thumbnail
            self.assertIsNotNone(thumbnail)
            self.assertEqual(thumbnail.x, 170)
            self.assertEqual(thumbnail.y, 170)
            self.assertTrue(thumbnail.exists())
            self.assertTrue(
                thumbnail.url.startswith("https://media.djangoproject.com/cache/")
            )
            self.assertNotIn("?", thumbnail.url)

            # Both standard and @2x retina thumbnails should be written to S3.
            s3_keys = {key for _, key in self.store}
            self.assertIn(thumbnail.name, s3_keys)
            stem, ext = os.path.splitext(thumbnail.name)
            self.assertIn(f"{stem}@2x{ext}", s3_keys)

            # Cached deserialization calls S3Storage() with no args and must
            # still pick up the bucket and custom domain from Django settings.
            deserialized = deserialize_image_file(thumbnail.serialize())
            self.assertIsInstance(deserialized.storage, S3Storage)
            self.assertEqual(deserialized.storage.bucket_name, "test-media-bucket")
            self.assertEqual(
                deserialized.storage.custom_domain, "media.djangoproject.com"
            )
            self.assertIs(deserialized.storage.querystring_auth, False)
            self.assertEqual(deserialized.url, thumbnail.url)
