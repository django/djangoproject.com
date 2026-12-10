import os
import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

from django.http import Http404
from django.test import SimpleTestCase, override_settings

from ..utils import (
    capture_sentry_exception,
    extract_inner_html,
    get_doc_path,
    get_doc_root_or_404,
    path_exists,
    sanitize_for_trigram,
)


class CaptureSentryExceptionTests(SimpleTestCase):
    def test_reports_and_returns_true_when_sentry_available(self):
        mock_sentry = MagicMock()
        error = ValueError("something broke")
        with patch("docs.utils.sentry_sdk", mock_sentry):
            result = capture_sentry_exception(error)
        mock_sentry.capture_exception.assert_called_once_with(error)
        mock_sentry.flush.assert_not_called()
        self.assertIs(result, True)

    def test_flush_blocks_until_sent(self):
        mock_sentry = MagicMock()
        error = ValueError("something broke")
        with patch("docs.utils.sentry_sdk", mock_sentry):
            result = capture_sentry_exception(error, flush=True)
        mock_sentry.capture_exception.assert_called_once_with(error)
        mock_sentry.flush.assert_called_once()
        self.assertIs(result, True)

    def test_no_op_and_returns_false_when_sentry_not_installed(self):
        error = ValueError("something broke")
        with patch("docs.utils.sentry_sdk", None):
            result = capture_sentry_exception(error)
        self.assertIs(result, False)


class TestUtils(SimpleTestCase):
    def test_get_doc_path(self):
        # non-existent file
        self.assertEqual(get_doc_path(Path("root"), "subpath.txt"), None)

        # existing file
        path, filename = __file__.rsplit(os.path.sep, 1)
        self.assertEqual(get_doc_path(Path(path), filename), None)

    def test_get_doc_path_name_too_long(self):
        # A path segment longer than the filesystem allows makes Path.exists()
        # raise OSError (ENAMETOOLONG) instead of returning False.
        path, _ = __file__.rsplit(os.path.sep, 1)
        self.assertIsNone(get_doc_path(Path(path), "a" * 300))

    def test_get_doc_root_or_404_name_too_long(self):
        with tempfile.TemporaryDirectory() as root:
            with override_settings(DOCS_BUILD_ROOT=Path(root)):
                with self.assertRaises(Http404):
                    get_doc_root_or_404("en", "1" * 300)

    def test_path_exists(self):
        self.assertIs(path_exists(Path(__file__)), True)
        self.assertIs(path_exists(Path("does-not-exist")), False)
        self.assertIs(path_exists(Path(__file__) / "child"), False)
        self.assertIs(path_exists(Path("a" * 300)), False)

    def test_sanitize_for_trigram(self):
        for query, sanitized_query in [
            ("simple search", "simple search"),
            ("Python Django -Flask", "Python Django"),
            ('Python "Django Framework" -Flask', "Python Django Framework"),
            ("Développement -'Framework Django' web", "Developpement web"),
            (
                "Γλώσσα προγραμματισμού Python -'Flask και Django'",
                "Γλωσσα προγραμματισμου Python",
            ),
            (
                "Pemrograman Python -'Flask dan Django' backend",
                "Pemrograman Python backend",
            ),
            (
                "Programmazione 'Python e Django' -Flask",
                "Programmazione Python e Django",
            ),
            ("Linguagem Python -'Django e Flask' web", "Linguagem Python web"),
            ("Desarrollo Python -'Django y Flask' rápido", "Desarrollo Python rapido"),
        ]:
            with self.subTest(query=query):
                self.assertEqual(sanitize_for_trigram(query), sanitized_query)

    def test_extract_inner_html(self):
        for html, expected_output in [
            ("<main><p>Hello</p></main>", "<p>Hello</p>"),
            (
                '<header>Test</header><main id="app" class="container">'
                "<h1>Title</h1></main>",
                "<h1>Title</h1>",
            ),
            ("<main>&amp; &lt; &gt; &#169;</main>", "& < > ©"),
            ("<main></main>", ""),
            ("<main>Hello world</main>", "Hello world"),
            ("<main><h1>Hi</h1>Text<p>Bye</p></main>", "<h1>Hi</h1>Text<p>Bye</p>"),
        ]:
            with self.subTest(html=html):
                self.assertEqual(extract_inner_html(html, tag="main"), expected_output)

    def test_extract_inner_html_multiple_same_tags_raises(self):
        with self.assertRaisesMessage(
            ValueError, "<main> occurs more than once in HTML."
        ):
            extract_inner_html(
                "<main>One main</main><main id='dupe'>Two main</main>", tag="main"
            )

    def test_extract_inner_html_multiple_same_tags_nested_raises(self):
        with self.assertRaisesMessage(
            ValueError, "Nested <main> tags are not allowed."
        ):
            extract_inner_html(
                "<main>One main<main id='dupe'>Two main</main></main>", tag="main"
            )

    def test_extract_inner_html_tag_not_found_raises(self):
        with self.assertRaisesMessage(ValueError, "<main> not found in HTML."):
            extract_inner_html("<p>Test</p>", tag="main")
