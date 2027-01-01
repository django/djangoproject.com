import io
import sys
import tempfile
import zipfile
from pathlib import Path
from subprocess import CalledProcessError
from unittest.mock import ANY, MagicMock, patch

from django.core.exceptions import ImproperlyConfigured
from django.core.files.base import ContentFile
from django.core.files.storage import InMemoryStorage
from django.core.management import CommandError, call_command
from django.test import TestCase, override_settings
from storages.backends.s3 import S3Storage

from djangoproject.testing import FakeS3Session

from ..management.commands.build_doc_release import Command
from ..management.commands.update_docs import Command as UpdateDocsCommand
from ..models import DocumentRelease


class HtmlBuilderNameTests(TestCase):
    def setUp(self):
        self.command = Command()

    def test_returns_djangohtml_when_registered_by_checkout(self):
        with tempfile.TemporaryDirectory() as tmp:
            source_dir = Path(tmp)
            ext_dir = source_dir / "_ext"
            ext_dir.mkdir()
            (ext_dir / "djangodocs.py").write_text('BUILDER = "djangohtml"\n')
            self.assertEqual(self.command._html_builder_name(source_dir), "djangohtml")

    def test_returns_html_when_djangohtml_not_registered(self):
        with tempfile.TemporaryDirectory() as tmp:
            source_dir = Path(tmp)
            ext_dir = source_dir / "_ext"
            ext_dir.mkdir()
            (ext_dir / "djangodocs.py").write_text("# nothing special here\n")
            self.assertEqual(self.command._html_builder_name(source_dir), "html")


class EnsureBuilderExtensionTests(TestCase):
    def setUp(self):
        self.command = Command()

    def test_appends_extensions_when_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            conf_path = Path(tmp) / "conf.py"
            conf_path.write_text("extensions = ['sphinx.ext.autodoc']\n")
            self.command._add_custom_extension(conf_path)
            content = conf_path.read_text()
            self.assertIn(
                'extensions.append("python_objects_json_html_builder")', content
            )

    def test_idempotent_on_subsequent_runs(self):
        with tempfile.TemporaryDirectory() as tmp:
            conf_path = Path(tmp) / "conf.py"
            conf_path.write_text("extensions = ['sphinx.ext.autodoc']\n")
            self.command._add_custom_extension(conf_path)
            first_content = conf_path.read_text()
            self.command._add_custom_extension(conf_path)
            second_content = conf_path.read_text()
            self.assertEqual(first_content, second_content)
            self.assertEqual(
                second_content.count(
                    'extensions.append("python_objects_json_html_builder")'
                ),
                1,
            )


class BuildDocReleaseSphinxErrorTests(TestCase):
    def setUp(self):
        DocumentRelease.objects.create(lang="en", release=None)

    def test_sphinx_error_raises_command_error_and_reports_to_sentry(self):
        with tempfile.TemporaryDirectory() as tmp:
            docs_dir = Path(tmp) / "sources" / "dev" / "docs"
            docs_dir.mkdir(parents=True)
            (docs_dir / "conf.py").write_text('extensions = ["unknown_extension"]\n')
            with (
                override_settings(DOCS_BUILD_ROOT=Path(tmp)),
                patch.object(Command, "_html_builder_name", return_value="html"),
                patch(
                    "docs.management.commands.build_doc_release."
                    "capture_sentry_exception"
                ) as mock_capture,
            ):
                with self.assertRaisesMessage(
                    CommandError, "sphinx-build returned an error"
                ) as caught:
                    call_command(
                        "build_doc_release", "dev", "--language", "en", verbosity=0
                    )
                self.assertIn(
                    "Could not import extension unknown_extension",
                    str(caught.exception),
                )

        mock_capture.assert_called_once_with(ANY, flush=True)
        reported = mock_capture.call_args.args[0]
        self.assertIsInstance(reported, CommandError)
        self.assertIsInstance(reported.__cause__, CalledProcessError)

    def test_missing_checkout_theme_only_fails_html_build(self):
        with tempfile.TemporaryDirectory() as tmp:
            docs_dir = Path(tmp) / "sources" / "dev" / "docs"
            (docs_dir / "_ext").mkdir(parents=True)
            (docs_dir / "_ext" / "djangodocs.py").write_text("")
            (docs_dir / "conf.py").write_text(
                'extensions = []\nhtml_theme = "nonexistent_theme"\n'
            )
            (docs_dir / "index.rst").write_text("Index\n=====\n")
            # build_doc_release runs the json builder first, then the html
            # builder for the offline zip. Only the json build is forced to
            # Sphinx's basic theme, so a missing checkout theme should break
            # the html build alone, after the json output has been written.
            with override_settings(DOCS_BUILD_ROOT=Path(tmp)):
                with self.assertRaisesMessage(CommandError, "builder html") as caught:
                    call_command(
                        "build_doc_release", "dev", "--language", "en", verbosity=0
                    )
            self.assertIn("nonexistent_theme", str(caught.exception))
            json_page = Path(tmp) / "en" / "dev" / "_build" / "json" / "index.fjson"
            self.assertIs(json_page.exists(), True)


class BuildReleaseSubprocessInvocationTests(TestCase):
    def test_invokes_child_via_module_flag_not_sys_argv(self):
        release = DocumentRelease.objects.create(lang="en", release=None)
        command = UpdateDocsCommand()
        command.verbosity = 2

        with patch("docs.management.commands.update_docs.subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(returncode=0)
            command._build_release_in_subprocess(release)

        mock_run.assert_called_once_with(
            [
                sys.executable,
                "-m",
                "django",
                "build_doc_release",
                "dev",
                "--language",
                "en",
                "--verbosity",
                "2",
            ]
        )


class UpdateDocsResilienceTests(TestCase):
    def test_one_release_failure_does_not_abort_remaining_releases(self):
        failing_release = DocumentRelease.objects.create(lang="en", release=None)
        other_release = DocumentRelease.objects.create(lang="fr", release=None)
        error = RuntimeError("boom")
        attempted = []

        def fake_build_doc_release(release, force=False, interactive=False):
            attempted.append(release)
            if release == failing_release:
                raise error

        command = UpdateDocsCommand()

        with (
            patch.object(
                UpdateDocsCommand,
                "_get_doc_releases",
                return_value=[failing_release, other_release],
            ),
            patch.object(
                UpdateDocsCommand,
                "build_doc_release",
                side_effect=fake_build_doc_release,
            ),
            patch(
                "docs.management.commands.update_docs.capture_sentry_exception"
            ) as mock_capture,
        ):
            command.handle(
                force=False, interactive=False, purge_cache=False, verbosity=0
            )

        self.assertEqual(attempted, [failing_release, other_release])
        mock_capture.assert_called_once_with(error, flush=True)


class BuildDocReleaseZipStorageTests(TestCase):
    def setUp(self):
        self.release = DocumentRelease.objects.create(lang="en", release=None)

    def _prepare_html_build(self, docs_root):
        source_dir = docs_root / "sources" / "dev" / "docs"
        (source_dir / "_ext").mkdir(parents=True, exist_ok=True)
        (source_dir / "_ext" / "djangodocs.py").write_text("")
        (source_dir / "conf.py").write_text("extensions = []\n")

    def _run_build(self, docs_root, content="<h1>Hello</h1>", **extra_settings):
        def fake_sphinx_run(command, **kwargs):
            if command[command.index("--builder") + 1] == "html":
                html_dir = Path(command[-1])
                (html_dir / "index.html").write_text(content)
                ref_dir = html_dir / "ref"
                ref_dir.mkdir(exist_ok=True)
                (ref_dir / "models.html").write_text(f"<p>{content}</p>")
                doctrees_dir = html_dir / ".doctrees"
                doctrees_dir.mkdir(exist_ok=True)
                (doctrees_dir / "index.doctree").write_text("ignored")
                nested_doctrees_dir = ref_dir / ".doctrees"
                nested_doctrees_dir.mkdir(exist_ok=True)
                (nested_doctrees_dir / "models.doctree").write_text("ignored")
            return MagicMock(stderr="")

        with (
            override_settings(DOCS_BUILD_ROOT=docs_root, **extra_settings),
            patch(
                "docs.management.commands.build_doc_release.subprocess.run",
                side_effect=fake_sphinx_run,
            ),
            patch("docs.management.commands.build_doc_release.subprocess.check_call"),
            patch(
                "docs.management.commands.build_doc_release.gen_decoded_documents",
                return_value=[],
            ),
            patch.object(Command, "_setup_stable_symlink"),
            patch.object(DocumentRelease, "sync_to_db"),
        ):
            call_command("build_doc_release", "dev", "--language", "en", verbosity=0)

    def test_saves_and_overwrites_zip_in_filesystem_storage(self):
        with (
            tempfile.TemporaryDirectory() as docs_tmp,
            tempfile.TemporaryDirectory() as media_tmp,
        ):
            docs_root = Path(docs_tmp)
            media_root = Path(media_tmp)
            self._prepare_html_build(docs_root)
            self._run_build(docs_root, content="<h1>First</h1>", MEDIA_ROOT=media_root)

            zip_path = media_root / "docs" / "django-docs-dev-en.zip"
            self.assertTrue(zip_path.exists())
            with zipfile.ZipFile(zip_path) as zf:
                self.assertEqual(
                    sorted(zf.namelist()), ["index.html", "ref/models.html"]
                )
                self.assertEqual(zf.read("index.html"), b"<h1>First</h1>")
                self.assertEqual(zf.read("ref/models.html"), b"<p><h1>First</h1></p>")

            self._run_build(docs_root, content="<h1>Second</h1>", MEDIA_ROOT=media_root)

            self.assertEqual(list((media_root / "docs").iterdir()), [zip_path])
            with zipfile.ZipFile(zip_path) as zf:
                self.assertEqual(zf.read("index.html"), b"<h1>Second</h1>")
                self.assertEqual(zf.read("ref/models.html"), b"<p><h1>Second</h1></p>")

    def test_saves_and_overwrites_zip_in_s3_storage(self):
        store = {}
        fake_session = FakeS3Session(store)
        s3_storages = {
            "default": {
                "BACKEND": "storages.backends.s3.S3Storage",
                "OPTIONS": {
                    "bucket_name": "docs-bucket",
                    "region_name": "us-east-1",
                    "file_overwrite": False,
                },
            }
        }
        with (
            tempfile.TemporaryDirectory() as docs_tmp,
            tempfile.TemporaryDirectory() as media_tmp,
            patch.object(S3Storage, "_create_session", return_value=fake_session),
        ):
            docs_root = Path(docs_tmp)
            media_root = Path(media_tmp)
            self._prepare_html_build(docs_root)
            self._run_build(
                docs_root,
                content="<h1>First</h1>",
                MEDIA_ROOT=media_root,
                STORAGES=s3_storages,
            )

            # Zip must go to S3, not local MEDIA_ROOT.
            self.assertFalse((media_root / "docs").exists())
            key = ("docs-bucket", "docs/django-docs-dev-en.zip")
            self.assertEqual(list(store.keys()), [key])
            data, meta = store[key]
            self.assertEqual(meta["ContentType"], "application/zip")
            with zipfile.ZipFile(io.BytesIO(data)) as zf:
                self.assertEqual(
                    sorted(zf.namelist()), ["index.html", "ref/models.html"]
                )
                self.assertEqual(zf.read("index.html"), b"<h1>First</h1>")
                self.assertEqual(zf.read("ref/models.html"), b"<p><h1>First</h1></p>")

            self._run_build(
                docs_root,
                content="<h1>Second</h1>",
                MEDIA_ROOT=media_root,
                STORAGES=s3_storages,
            )

            self.assertEqual(list(store.keys()), [key])
            data, meta = store[key]
            self.assertEqual(meta["ContentType"], "application/zip")
            with zipfile.ZipFile(io.BytesIO(data)) as zf:
                self.assertEqual(zf.read("index.html"), b"<h1>Second</h1>")
                self.assertEqual(zf.read("ref/models.html"), b"<p><h1>Second</h1></p>")

    def test_rejects_unsupported_storage_without_deleting_existing_zip(self):
        memory_storage = InMemoryStorage()
        memory_storage.save("docs/django-docs-dev-en.zip", ContentFile(b"existing"))
        storages_cfg = {
            "default": {
                "BACKEND": "django.core.files.storage.InMemoryStorage",
            }
        }
        with (
            tempfile.TemporaryDirectory() as docs_tmp,
            patch(
                "djangoproject.storage.get_overwrite_storage",
                return_value=memory_storage,
            ),
            patch(
                "docs.management.commands.build_doc_release.capture_sentry_exception"
            ),
        ):
            docs_root = Path(docs_tmp)
            self._prepare_html_build(docs_root)
            with self.assertRaises(ImproperlyConfigured):
                self._run_build(
                    docs_root, content="<h1>New</h1>", STORAGES=storages_cfg
                )

            self.assertTrue(memory_storage.exists("docs/django-docs-dev-en.zip"))
            with memory_storage.open("docs/django-docs-dev-en.zip", "rb") as fp:
                self.assertEqual(fp.read(), b"existing")
