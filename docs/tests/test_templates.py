import os
import shutil
import tempfile
from pathlib import Path

from django.conf import settings
from django.template import Context, Template
from django.template.loader import render_to_string
from django.test import RequestFactory, TestCase
from django_hosts.resolvers import reverse as reverse_with_host

from releases.models import Release

from ..models import Document, DocumentRelease
from ..templatetags.docs import (
    code_links,
    generate_scroll_to_text_fragment,
    get_all_doc_versions,
    has_toc_sections,
    is_dev_canonical,
)


class TemplateTagTests(TestCase):
    fixtures = ["doc_test_fixtures"]

    def test_get_all_doc_versions_empty(self):
        with self.assertNumQueries(1):
            self.assertEqual(get_all_doc_versions({}), ["dev"])

    def test_get_all_doc_versions(self):
        tmp_docs_build_root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp_docs_build_root)
        os.makedirs(
            tmp_docs_build_root
            / settings.DEFAULT_LANGUAGE_CODE
            / "1.8"
            / "_built"
            / "json"
        )
        os.makedirs(
            tmp_docs_build_root
            / settings.DEFAULT_LANGUAGE_CODE
            / "1.11"
            / "_built"
            / "json"
        )
        with self.settings(DOCS_BUILD_ROOT=tmp_docs_build_root):
            self.assertEqual(get_all_doc_versions({}), ["1.8", "1.11", "dev"])

    def test_pygments_template_tag(self):
        template = Template('''
{% load docs %}
{% pygment 'python' %}
def band_listing(request):
    """A view of all bands."""
    bands = models.Band.objects.all()
    return render(request, 'bands/band_listing.html', {'bands': bands})

{% endpygment %}
''')
        self.assertHTMLEqual(
            template.render(Context()),
            """
<div class="highlight"><pre>
<span></span>
<span class="k">def</span><span class="w"> </span>
<span class="nf">band_listing</span>
<span class="p">(</span><span class="n">request</span>
<span class="p">):</span>
<span class="w">    </span>
<span class="sd">&quot;&quot;&quot;A view of all bands.&quot;&quot;&quot;</span>
<span class="n">bands</span> <span class="o">=</span>
<span class="n">models</span><span class="o">.</span>
<span class="n">Band</span><span class="o">.</span>
<span class="n">objects</span><span class="o">.</span>
<span class="n">all</span><span class="p">()</span>
<span class="k">return</span> <span class="n">render</span>
<span class="p">(</span><span class="n">request</span>
<span class="p">,</span>
<span class="s1">&#39;bands/band_listing.html&#39;</span>
<span class="p">,</span> <span class="p">{</span>
<span class="s1">&#39;bands&#39;</span><span class="p">:</span>
<span class="n">bands</span><span class="p">})</span>
</pre></div>
            """,
        )

    def test_is_dev_canonical(self):
        cases = [
            ("internals", True),
            ("internals/contributing", True),
            ("internals/contributing/writing-code/unit-tests", True),
            # The contributing tutorial leads into internals/, so the dev docs
            # are canonical for it too. Refs #2166.
            ("intro/contributing", True),
            ("intro/tutorial01", False),
            ("intro/overview", False),
            ("ref/models/fields", False),
            ("", False),
            # Only whole path segments count, so a document whose name merely
            # starts with one of the prefixes is not included.
            ("internals-of-something", False),
            ("internalsomething", False),
            ("intro/contributing-extra", False),
        ]
        for docurl, expected in cases:
            with self.subTest(docurl=docurl):
                self.assertIs(is_dev_canonical(docurl), expected)

    def test_is_dev_canonical_template_filter(self):
        template = Template(
            "{% load docs %}"
            "{% if docurl|is_dev_canonical %}dev{% else %}release{% endif %}"
        )
        for docurl, expected in [
            ("intro/contributing", "dev"),
            ("internals/contributing", "dev"),
            ("intro/tutorial01", "release"),
        ]:
            with self.subTest(docurl=docurl):
                self.assertEqual(template.render(Context({"docurl": docurl})), expected)

    def test_fragment_template_tag(self):
        highlighted_text = (
            "<mark>testing</mark> frameworks   section of   Advanced <mark>testing"
            "</mark> topics  .\nWriting and running <mark>tests</mark>\n<mark>"
            "Testing</mark> tools\nAdvanced <mark>testing</mark>\n<mark>tests</mark> ¶"
        )
        template = Template(
            "{% load docs %}"
            "https://docs.djangoproject.com/en/5.1/topics/testing/"
            "{{ highlighted_text|fragment }}"
        )
        self.assertHTMLEqual(
            template.render(Context({"highlighted_text": highlighted_text})),
            "https://docs.djangoproject.com/en/5.1/topics/testing/"
            "#:~:text=testing%20frameworks%20section%20of%20Advanced%20testing"
            "%20topics.",
        )

    def test_generate_scroll_to_text_fragment(self):
        stacked_inline = """"<mark>StackedInline</mark>     [source]    ¶
        The admin interface has the ability to edit models"""
        text_choices = """<mark>TextChoices</mark>  ):
         FRESHMAN   =   &quot;FR&quot;  ,   _  (  &quot;Freshman&quot;  )
         SOPHOMORE   =   &quot;SO&quot;  ,   _  (  &quot;Sophomore&quot;  )
         JUNIOR"""
        nested_text_choices = (
            "<mark>TextChoices</mark>  (  &quot;Medal&quot;  ,   &quot;GOLD "
            "SILVER BRONZE&quot;  )\n\n       SPORT_CHOICES   =   [\n(  &quot;"
            "Martial Arts&quot;  ,   [(  &quot;judo\n"
        )
        cases = [
            (
                stacked_inline,
                "#:~:text=%22StackedInline%5Bsource%5D",
            ),
            (
                text_choices,
                "#:~:text=TextChoices%29%3A",
            ),
            (
                nested_text_choices,
                "#:~:text=TextChoices%28%22Medal%22%2C%20%22GOLD%20SILVER%20"
                "BRONZE%22%29",
            ),
            (
                """<mark>TextChoices</mark>  ,   IntegerChoices  , and   Choices
                are now available as a way to define    Field.choices   .
                <mark>TextChoices</mark> and   IntegerChoices""",
                "#:~:text=TextChoices%2C%20IntegerChoices%2C%20and%20Choices",
            ),
            (
                """<mark>TextChoices</mark>   or   IntegerChoices  ) instances.
                Any Django field
                Any function or method reference (e.g.   datetime.datetime.today  )
                (must""",
                "#:~:text=TextChoices%20or%20IntegerChoices%29%20instances.",
            ),
            (
                """<mark>database</mark> configuration in    <mark>DATABASES</mark>   :

                settings.py    ¶
                <mark>DATABASES</mark>   =   {
                &quot;default&quot;  :   {
                    &quot;ENGINE&quot;  :   &quot;django.db.backends.postgresql&quot;  ,
                    &quot;OPTIONS""",
                "#:~:text=database%20configuration%20in%20DATABASES%3A",
            ),
            (
                """
                <mark>Generic</mark> <mark>views</mark> ¶
                See   Built-in class-based <mark>views</mark> API  . """,
                "#:~:text=Generic%20views",
            ),
            # execute("UPDATE bar SET foo = 1 WHERE baz = %s", [self.baz])
            (
                "<mark>execute</mark>  (  &quot;UPDATE bar SET foo = 1 WHERE baz = "
                "  %s  &quot;  ,   [  self  .  baz  ]) \n"
                "         cursor  .  <mark>execute</mark>",
                "#:~:text=execute%28%22UPDATE%20bar%20SET%20foo%20%3D%201%20WHERE"
                "%20baz%20%3D%20%25s%22%2C%20%5Bself.baz%5D%29",
            ),
            # urlpatterns = [
            (
                "<mark>urlpatterns</mark>   =   [ \n     # some generic view\n",
                "#:~:text=urlpatterns%20%3D%20%5B",
            ),
            # model)._meta.fields]
            (
                "<mark>model</mark>  )  .  _<mark>meta</mark>  .  fields  ] \n"
                "              header   =   &quot;,&quot;  .  join  (  fields  )",
                "#:~:text=model%29._meta.fields%5D",
            ),
            # cursor.execute("SELECT foo FROM bar WHERE baz = '30%'")
            (
                "<mark>cursor</mark>  .  execute  (  &quot;SELECT foo FROM bar WHERE "
                "baz = &#39;30%&#39;&quot;  ) \n\n # Parameters passed",
                "#:~:text=cursor.execute%28%22SELECT%20foo%20FROM%20bar%20WHERE%20"
                "baz%20%3D%20%2730%25%27%22%29",
            ),
            # A full stop ending a sentence must not be joined to the next word.
            (
                "<mark>f</mark>-string <mark>expressions</mark> are evaluated before "
                "they reach   gettext  . This means\n  _(<mark>f</mark>&quot;Welcome",
                "#:~:text=f-string%20expressions%20are%20evaluated%20before%20they"
                "%20reach%20gettext.%20This%20means",
            ),
        ]
        for text, url_text_fragment in cases:
            with self.subTest(url_text_fragment=url_text_fragment):
                self.assertEqual(
                    generate_scroll_to_text_fragment(text),
                    url_text_fragment,
                )

    def test_code_links(self):
        python_objects = {
            "Layer": "django.contrib.gis.gdal.Layer",
            "Migration.initial": "django.db.migrations.Migration.initial",
            "db_for_write": "db_for_write",
        }
        for searched_python_objects, expected in [
            (None, {}),
            ("", {}),
            ("Layer initial db_for_write", {}),
            (
                "Layer initial <mark>db_for</mark>_write",
                {"db_for_write": {"full_path": "db_for_write", "module_path": None}},
            ),
            (
                "<mark>Layer</mark> <mark>initial</mark> <mark>db_for</mark>_write",
                {
                    "db_for_write": {"full_path": "db_for_write", "module_path": None},
                    "Layer": {
                        "full_path": "django.contrib.gis.gdal.Layer",
                        "module_path": "django.contrib.gis.gdal",
                    },
                    "Migration.initial": {
                        "full_path": "django.db.migrations.Migration.initial",
                        "module_path": "django.db.migrations",
                    },
                },
            ),
        ]:
            with self.subTest(searched_python_objects=searched_python_objects):
                self.assertEqual(
                    code_links(searched_python_objects, python_objects),
                    expected,
                )


class TemplateTestCase(TestCase):
    def _assertOGTitleEqual(self, doc, expected):
        output = render_to_string(
            "docs/doc.html",
            {"doc": doc, "lang": settings.DEFAULT_LANGUAGE_CODE, "version": "5.0"},
            request=RequestFactory().get("/"),
        )
        self.assertInHTML(f'<meta property="og:title" content="{expected}" />', output)

    def test_opengraph_title(self):
        doc = Document.objects.create(
            release=DocumentRelease.objects.create(
                lang=settings.DEFAULT_LANGUAGE_CODE,
                release=Release.objects.create(version="5.0"),
            ),
        )
        doc.body = "test body"  # avoids trying to load the underlying physical file

        for title, expected in [
            ("test title", "test title"),
            ("test & title", "test &amp; title"),
            ('test "title"', "test &quot;title&quot;"),
            ("test <strong>title</strong>", "test title"),
        ]:
            doc.title = title
            with self.subTest(title=title):
                self._assertOGTitleEqual(doc, f"{expected} | Django documentation")

    def _render_dev_doc(self, docurl):
        release, _ = DocumentRelease.objects.get_or_create(
            lang=settings.DEFAULT_LANGUAGE_CODE, release=None
        )
        doc = Document.objects.create(release=release, path=docurl)
        doc.title = "Contributing"
        doc.body = "test body"  # avoids trying to load the underlying physical file
        return render_to_string(
            "docs/doc.html",
            {
                "doc": doc,
                "lang": settings.DEFAULT_LANGUAGE_CODE,
                "version": "dev",
                "canonical_version": "5.0",
                "docurl": docurl,
                "release": release,
            },
            request=RequestFactory().get("/"),
        )

    def test_dev_warning_skipped_for_contributing_docs(self):
        """
        The contributing tutorial is read by people working on Django itself,
        so it does not get the "development version" warning. Refs #2166.
        """
        for docurl, expected in [
            ("internals/contributing", False),
            ("intro/contributing", False),
            ("intro/tutorial01", True),
            ("ref/models/fields", True),
        ]:
            with self.subTest(docurl=docurl):
                output = self._render_dev_doc(docurl)
                self.assertIs('id="dev-warning"' in output, expected)

    def test_canonical_version_for_contributing_docs(self):
        for docurl, canonical_version in [
            ("internals/contributing", "dev"),
            ("intro/contributing", "dev"),
            ("intro/tutorial01", "5.0"),
        ]:
            with self.subTest(docurl=docurl):
                canonical_url = reverse_with_host(
                    "document-detail",
                    host="docs",
                    kwargs={
                        "lang": settings.DEFAULT_LANGUAGE_CODE,
                        "version": canonical_version,
                        "url": docurl,
                    },
                )
                self.assertInHTML(
                    f'<link rel="canonical" href="{canonical_url}">',
                    self._render_dev_doc(docurl),
                )


class TocJumpLinkTests(TestCase):
    toc_with_sections = (
        '<ul>\n<li><a class="reference internal" href="#">Models</a><ul>\n'
        '<li><a class="reference internal" href="#fields">Fields</a></li>\n'
        '<li><a class="reference internal" href="#meta-options">Meta options</a>'
        "</li>\n</ul>\n</li>\n</ul>\n"
    )
    toc_without_sections = (
        '<ul>\n<li><a class="reference internal" href="#">'
        "How to delete a Django application</a></li>\n</ul>\n"
    )

    @classmethod
    def setUpTestData(cls):
        DocumentRelease.objects.create(
            lang=settings.DEFAULT_LANGUAGE_CODE,
            release=Release.objects.create(version="5.0"),
        )

    def _render_doc_template(self, template_name, toc=toc_with_sections):
        return render_to_string(
            template_name,
            {
                "doc": {
                    "title": "Models",
                    "body": "<p>Body</p>",
                    "toc": toc,
                },
                "lang": settings.DEFAULT_LANGUAGE_CODE,
                "version": "5.0",
            },
            request=RequestFactory().get("/"),
        )

    def test_toc_jump_link(self):
        output = self._render_doc_template("docs/doc.html")
        self.assertInHTML('<h3 id="toc-header">Contents</h3>', output)
        self.assertInHTML(
            '<a href="#toc-header" class="toc-link">'
            '<i class="icon icon-chevron-down"></i> Contents</a>',
            output,
        )

    def test_toc_jump_link_absent_without_sections(self):
        for toc in [self.toc_without_sections, ""]:
            with self.subTest(toc=toc):
                output = self._render_doc_template("docs/doc.html", toc=toc)
                self.assertNotIn('href="#toc-header"', output)

    def test_toc_jump_link_absent_without_toc(self):
        for template_name in [
            "docs/index.html",
            "docs/genindex.html",
            "docs/py-modindex.html",
            "docs/search_results.html",
        ]:
            with self.subTest(template_name=template_name):
                output = self._render_doc_template(template_name)
                self.assertNotIn("#toc-header", output)

    def test_has_toc_sections(self):
        tests = [
            (self.toc_with_sections, True),
            (self.toc_without_sections, False),
            ("", False),
            (None, False),
        ]
        for toc, expected in tests:
            with self.subTest(toc=toc):
                self.assertIs(has_toc_sections(toc), expected)


class TemplateTagTestCase(TestCase):
    def test_search_form_renders_without_request_in_template(self):
        """
        Ensures the tag doesn't crash when rendered inside a template that
        lacks a 'request' variable e.g. during Django's built-in error views.
        """
        template = Template("{% load docs %}{% search_form %}")
        rendered = template.render(Context({}))
        self.assertIn(
            '<search class="search form-input" aria-labelledby="docs-search-label">',
            rendered,
        )
        docs_search_url = reverse_with_host(
            "document-search",
            host="docs",
            kwargs={"lang": settings.DEFAULT_LANGUAGE_CODE, "version": "dev"},
        )
        self.assertIn(f'<form action="{docs_search_url}">', rendered)
