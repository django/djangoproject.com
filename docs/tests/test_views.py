import json
import tempfile
from datetime import date, timedelta
from http import HTTPStatus
from operator import attrgetter
from pathlib import Path

from django.conf import settings
from django.contrib.sites.models import Site
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings
from django.urls import reverse, set_urlconf
from django.utils.translation import activate, gettext as _
from django_hosts.resolvers import reverse as reverse_with_host

from djangoproject.urls import www as www_urls
from releases.models import Release

from ..models import Document, DocumentRelease
from ..search import DocumentationCategory
from ..sitemaps import DocsSitemap
from ..views import search_results


class RedirectsTests(SimpleTestCase):
    @classmethod
    def tearDownClass(cls):
        # cleanup URLconfs changed by django-hosts
        set_urlconf(None)
        super().tearDownClass()

    def test_team_url(self):
        # This URL is linked from the docs.
        self.assertEqual(
            "/foundation/teams/", reverse("members:teams", urlconf=www_urls)
        )

    def test_internals_team(self):
        response = self.client.get(
            "/en/dev/internals/team/",
            headers={"host": "docs.djangoproject.localhost:8000"},
        )
        self.assertRedirects(
            response,
            "https://www.djangoproject.com/foundation/teams/",
            status_code=HTTPStatus.MOVED_PERMANENTLY,
            fetch_redirect_response=False,
        )


class SearchFormTestCase(TestCase):
    fixtures = ["doc_test_fixtures"]

    @classmethod
    def setUpTestData(cls):
        # We need to create an extra Site because docs have SITE_ID=2
        Site.objects.create(name="Django test", domain="example2.com")
        cls.release = Release.objects.create(version="5.1")
        cls.doc_release = DocumentRelease.objects.create(release=cls.release)
        cls.active_filter = '<a aria-current="page">'

        for category in DocumentationCategory:
            Document.objects.create(
                **{
                    "metadata": {
                        "body": "Generic Views",
                        "breadcrumbs": [
                            {"path": category.value, "title": str(category.label)},
                        ],
                        "parents": category.value,
                        "slug": "generic-views",
                        "title": "Generic views",
                        "toc": (
                            '<ul>\n<li><a class="reference internal" href="#">'
                            "Generic views</a></li>\n</ul>\n"
                        ),
                    },
                    "path": f"{category.value}/generic-views",
                    "release": cls.doc_release,
                    "title": "Generic views",
                }
            )

    @classmethod
    def tearDownClass(cls):
        # cleanup URLconfs changed by django-hosts
        set_urlconf(None)
        super().tearDownClass()

    def test_empty_get(self):
        response = self.client.get(
            "/en/dev/search/", headers={"host": "docs.djangoproject.localhost:8000"}
        )
        self.assertEqual(response.status_code, 200)
        # No header item is active.
        self.assertNotContains(response, '<li class="active">')
        # The search result page does not have the Documentation banner.
        self.assertNotContains(response, '<div class="copy-banner">')

    def test_search_paginator_last_page(self):
        request = RequestFactory().get("/en/5.1/search/?q=generic&page=last")
        response = search_results(request, "en", 5.1, per_page=2, orphans=1)
        self.assertContains(response, "5 results for <em>generic</em>", html=True)
        self.assertContains(response, "Page 2 of 2", html=True)
        # If orphans are not considered, there would be just two results here.
        self.assertContains(response, '<h2 class="result-title">', count=3)

    def test_search_paginator_includes_pks_only(self):
        response = self.client.get(
            "/en/5.1/search/?q=generic",
            headers={"host": "docs.djangoproject.localhost:8000"},
        )
        self.assertTrue(response.context["page"].object_list)
        self.assertQuerySetEqual(
            response.context["page_results"],
            response.context["page"].object_list,
            transform=attrgetter("pk"),
        )

    def test_search_type_filter_all(self):
        response = self.client.get(
            "/en/5.1/search/?q=generic",
            headers={"host": "docs.djangoproject.localhost:8000"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "5 results for <em>generic</em>", html=True)
        self.assertContains(response, self.active_filter, count=1)
        self.assertContains(response, f"{self.active_filter}All</a>", html=True)

    def test_search_type_filter_by_doc_types(self):
        for category in DocumentationCategory:
            with self.subTest(category=category):
                response = self.client.get(
                    f"/en/5.1/search/?q=generic&category={category.value}",
                    headers={"host": "docs.djangoproject.localhost:8000"},
                )
                self.assertEqual(response.status_code, 200)
                self.assertContains(
                    response,
                    "1 result for <em>generic</em>",
                    html=True,
                )
                self.assertContains(response, self.active_filter, count=1)
                self.assertContains(
                    response, f"{self.active_filter}{category.label}</a>", html=True
                )
                self.assertContains(response, '<a href="?q=generic">All</a>', html=True)

    def test_search_category_filter_invalid_doc_categories(self):
        response = self.client.get(
            "/en/5.1/search/?q=generic&category=invalid-so-ignored",
            headers={"host": "docs.djangoproject.localhost:8000"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "5 results for <em>generic</em>", html=True)
        self.assertContains(response, self.active_filter, count=1)
        self.assertContains(response, f"{self.active_filter}All</a>", html=True)

    def test_search_category_filter_no_results(self):
        response = self.client.get(
            "/en/5.1/search/?q=potato&category=ref",
            headers={"host": "docs.djangoproject.localhost:8000"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.active_filter, count=1)
        self.assertContains(
            response, f"{self.active_filter}API Reference</a>", html=True
        )
        self.assertContains(response, "0 results for <em>potato</em>", html=True)
        self.assertContains(
            response,
            'Please try searching <a href="?q=potato">all results</a>.',
            html=True,
        )

    def test_search_website_category_french(self):
        DocumentRelease.objects.create(release=self.release, lang="fr")
        response = self.client.get(
            "/fr/5.1/search/?q=potato&category=website",
            headers={"host": "docs.djangoproject.localhost:8000"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.active_filter, count=1)
        activate("fr")
        self.assertContains(
            response, f"{self.active_filter}{_('Django Website')}</a>", html=True
        )
        self.assertContains(
            response,
            _("The website content can only be searched in English."),
            html=True,
        )

    def test_search_category_filter_preserved(self):
        response = self.client.get(
            "/en/5.1/search/?q=potato&category=ref",
            headers={"host": "docs.djangoproject.localhost:8000"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response, '<input type="hidden" name="category" value="ref">'
        )
        self.assertContains(
            response, f"{self.active_filter}API Reference</a>", html=True
        )
        response = self.client.post(
            "/en/5.1/search/?q=potato&category=ref",
            headers={"host": "docs.djangoproject.localhost:8000"},
            data={"category": "ref", "q": "fish"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response, '<input type="hidden" name="category" value="ref">'
        )
        self.assertContains(
            response, f"{self.active_filter}API Reference</a>", html=True
        )

    def test_code_links(self):
        queryset_data = {
            "metadata": {
                "body": (
                    "QuerySet API Reference QuerySet select_related selects related"
                    " things select_for_update selects things for update."
                ),
                "python_objects": {
                    "QuerySet": "django.db.models.query.QuerySet",
                    "QuerySet.select_related": (
                        "django.db.models.query.QuerySet.select_related"
                    ),
                    "QuerySet.select_for_update": (
                        "django.db.models.query.QuerySet.select_for_update"
                    ),
                },
                "python_objects_search": ("QuerySet select_related select_for_update"),
                "breadcrumbs": [{"path": "refs", "title": "API Reference"}],
                "parents": "API Reference",
                "slug": "query",
                "title": "QuerySet API Reference",
                "toc": (
                    '<ul>\n<li><a class="reference internal" href="#">QuerySet API'
                    " Reference</a></li>\n</ul>\n"
                ),
            },
            "path": "refs/query",
            "release": self.doc_release,
            "title": "QuerySet",
        }
        empty_page_data = {
            "metadata": {
                "body": "Empty page",
                "breadcrumbs": [{"path": "refs", "title": "API Reference"}],
                "parents": "API Reference",
                "slug": "empty",
                "title": "Empty page",
                "toc": (
                    '<ul>\n<li><a class="reference internal" href="#">Empty page'
                    "</a></li>\n</ul>\n"
                ),
            },
            "path": "refs/empty",
            "release": self.doc_release,
            "title": "Empty page",
        }
        Document.objects.bulk_create(
            [Document(**queryset_data), Document(**empty_page_data)]
        )
        base_url = reverse_with_host(
            "document-detail",
            host="docs",
            kwargs={
                "lang": settings.DEFAULT_LANGUAGE_CODE,
                "version": "5.1",
                "url": "refs/query",
            },
        )
        for query, expected_code_links in [
            (
                "queryset",
                f'<ul class="code-links"><li><a href="{base_url}#django.db.models.query'
                '.QuerySet"><div><code>QuerySet</code><div class="meta">django.db.'
                "models.query</div></div></a></li></ul>",
            ),
            (
                "select",
                f'<ul class="code-links"><li><a href="{base_url}#django.db.models.query'
                '.QuerySet.select_for_update"><div><code>QuerySet.select_for_update'
                '</code><div class="meta">django.db.models.query</div></div></a></li>'
                f'<li><a href="{base_url}#django.db.models.query.QuerySet.'
                'select_related"><div><code>QuerySet.select_related</code><div '
                'class="meta">django.db.models.query</div></div></a></li></ul>',
            ),
        ]:
            with self.subTest(query=query):
                response = self.client.get(
                    f"/en/5.1/search/?q={query}",
                    headers={"host": "docs.djangoproject.localhost:8000"},
                )
                self.assertEqual(response.status_code, 200)
                self.assertContains(
                    response,
                    f"1 result for <em>{query}</em>",
                    html=True,
                )
                self.assertContains(response, expected_code_links, html=True)


class SitemapTests(TestCase):
    fixtures = ["doc_test_fixtures"]

    @classmethod
    def tearDownClass(cls):
        # cleanup URLconfs changed by django-hosts
        set_urlconf(None)
        super().tearDownClass()

    def test_sitemap_index(self):
        response = self.client.get(
            "/sitemap.xml", headers={"host": "docs.djangoproject.localhost:8000"}
        )
        self.assertContains(response, "<sitemap>", count=2)
        en_sitemap_url = reverse_with_host(
            "document-sitemap",
            host="docs",
            kwargs={"section": settings.DEFAULT_LANGUAGE_CODE},
        )
        self.assertContains(response, f"<loc>{en_sitemap_url}</loc>")

    def test_sitemap(self):
        doc_release = DocumentRelease.objects.create()
        document = Document.objects.create(
            release=doc_release,
            metadata={"parents": DocumentationCategory.TOPICS},
        )
        Document.objects.create(
            release=doc_release,
            metadata={"parents": DocumentationCategory.WEBSITE},
            path="example",
        )
        missing_category = Document.objects.create(
            release=doc_release,
            path="missing-category",
            metadata={},
        )
        null_category = Document.objects.create(
            release=doc_release,
            path="null-category",
            metadata={"parents": None},
        )
        # Source pages are excluded even when their category is missing.
        Document.objects.create(
            release=doc_release,
            path="_modules/django/db/models/query",
            metadata={},
        )
        sitemap = DocsSitemap(settings.DEFAULT_LANGUAGE_CODE)
        self.assertCountEqual(
            [url["location"] for url in sitemap.get_urls()],
            [
                document.get_absolute_url(),
                missing_category.get_absolute_url(),
                null_category.get_absolute_url(),
            ],
        )

    def test_sitemap_404(self):
        response = self.client.get(
            "/sitemap-xx.xml", headers={"host": "docs.djangoproject.localhost:8000"}
        )
        self.assertEqual(response.status_code, 404)
        self.assertEqual(
            response.context["exception"], "No sitemap available for section: 'xx'"
        )


class SecurityTxtTests(TestCase):
    """Tests for the security.txt file."""

    def test_security_txt(self):
        """The security.txt file should be reachable at the expected URL."""
        response = self.client.get("/.well-known/security.txt")
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertEqual(response["Content-Type"], "text/plain")
        self.assertIn("Expires:", response.content.decode())


class OutdatedVersionBannerTests(TestCase):
    """The unsupported-version banner links to the same stable page."""

    @classmethod
    def setUpTestData(cls):
        today = date.today()
        stable = Release.objects.create(
            version="5.2",
            date=today - timedelta(days=5),
            eol_date=today + timedelta(days=365),
        )
        old = Release.objects.create(
            version="1.8",
            date=today - timedelta(days=30),
            eol_date=today - timedelta(days=1),
        )
        supported_old = Release.objects.create(
            version="4.2",
            date=today - timedelta(days=20),
            eol_date=today + timedelta(days=100),
        )
        preview = Release.objects.create(version="6.0", date=None)
        DocumentRelease.objects.create(release=stable, is_default=True)
        DocumentRelease.objects.create(release=old)
        DocumentRelease.objects.create(release=supported_old)
        DocumentRelease.objects.create(release=preview)
        DocumentRelease.objects.create()
        DocumentRelease.objects.create(lang="fr", release=old)
        DocumentRelease.objects.create(lang="fr", release=stable)

    def setUp(self):
        super().setUp()
        self.docs_root = tempfile.TemporaryDirectory()
        self.addCleanup(self.docs_root.cleanup)
        settings_override = override_settings(DOCS_BUILD_ROOT=Path(self.docs_root.name))
        settings_override.enable()
        self.addCleanup(settings_override.disable)

    def tearDown(self):
        # django-hosts switches the URLconf for the docs host.
        set_urlconf(None)
        super().tearDown()

    def build_docs(self, lang, version, *paths):
        docroot = Path(self.docs_root.name) / lang / version / "_built" / "json"
        docroot.mkdir(parents=True, exist_ok=True)
        (docroot / "globalcontext.json").write_text(
            json.dumps({"rellinks": []}), encoding="utf-8"
        )
        (docroot / "last_build").touch()
        for path in paths:
            filename = "index.fjson" if path == "" else f"{path}.fjson"
            target = docroot / filename
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(
                json.dumps(
                    {
                        "title": "Example",
                        "body": "<p>Example</p>",
                        "toc": "",
                        "parents": [],
                    }
                ),
                encoding="utf-8",
            )

    def get_doc(self, path):
        return self.client.get(
            path, headers={"host": "docs.djangoproject.localhost:8000"}
        )

    def test_unsupported_links_to_same_stable_page(self):
        self.build_docs("en", "1.8", "intro/tutorial01")
        self.build_docs("en", "5.2", "intro/tutorial01")

        response = self.get_doc("/en/1.8/intro/tutorial01/")

        self.assertContains(response, 'id="outdated-warning"')
        self.assertContains(
            response,
            "This document is for an insecure version of Django that is no longer "
            "supported.",
        )
        self.assertContains(
            response,
            "A newer version of this page is available in the Django 5.2 "
            "documentation.",
        )
        stable_url = reverse_with_host(
            "document-detail",
            host="docs",
            kwargs={"lang": "en", "version": "5.2", "url": "intro/tutorial01"},
        )
        self.assertContains(response, f'href="{stable_url}"')

    def test_unsupported_omits_link_when_stable_page_is_missing(self):
        self.build_docs("en", "1.8", "releases/1.8")
        self.build_docs("en", "5.2", "")

        response = self.get_doc("/en/1.8/releases/1.8/")

        self.assertContains(response, 'id="outdated-warning"')
        self.assertNotContains(response, "A newer version of this page is available")
        warning = response.content.split(b'id="outdated-warning"', 1)[1].split(
            b"</div>", 1
        )[0]
        self.assertNotIn(b"href=", warning)

    def test_unsupported_index_links_to_stable_index(self):
        self.build_docs("en", "1.8", "")
        self.build_docs("en", "5.2", "")

        response = self.get_doc("/en/1.8/")

        stable_url = reverse_with_host(
            "document-index",
            host="docs",
            kwargs={"lang": "en", "version": "5.2"},
        )
        self.assertContains(response, "Django 5.2 documentation.")
        self.assertContains(response, f'href="{stable_url}"')

    def test_supported_older_version_has_no_outdated_banner(self):
        self.build_docs("en", "4.2", "intro/tutorial01")
        self.build_docs("en", "5.2", "intro/tutorial01")

        response = self.get_doc("/en/4.2/intro/tutorial01/")

        self.assertNotContains(response, 'id="outdated-warning"')
        self.assertNotContains(response, "A newer version of this page is available")

    def test_current_stable_has_no_outdated_banner(self):
        self.build_docs("en", "5.2", "intro/tutorial01")

        response = self.get_doc("/en/5.2/intro/tutorial01/")

        self.assertNotContains(response, 'id="outdated-warning"')
        self.assertNotContains(response, "A newer version of this page is available")

    def test_dev_has_no_outdated_banner(self):
        self.build_docs("en", "dev", "intro/tutorial01")

        response = self.get_doc("/en/dev/intro/tutorial01/")

        self.assertContains(response, 'id="dev-warning"')
        self.assertNotContains(response, 'id="outdated-warning"')
        self.assertNotContains(response, "A newer version of this page is available")

    def test_preview_has_no_outdated_banner(self):
        self.build_docs("en", "6.0", "intro/tutorial01")

        response = self.get_doc("/en/6.0/intro/tutorial01/")

        self.assertContains(response, 'id="dev-warning"')
        self.assertContains(response, "preview release of Django")
        self.assertNotContains(response, 'id="outdated-warning"')

    def test_translated_page_links_to_the_same_language(self):
        self.build_docs("fr", "1.8", "intro/tutorial01")
        self.build_docs("fr", "5.2", "intro/tutorial01")

        response = self.get_doc("/fr/1.8/intro/tutorial01/")

        stable_url = reverse_with_host(
            "document-detail",
            host="docs",
            kwargs={"lang": "fr", "version": "5.2", "url": "intro/tutorial01"},
        )
        self.assertContains(response, f'href="{stable_url}"')
