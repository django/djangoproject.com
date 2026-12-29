import re
from html import unescape
from urllib.parse import quote

from django import template
from django.conf import settings
from django.template.defaultfilters import stringfilter
from django.utils.safestring import mark_safe
from django.utils.version import get_version_tuple
from pygments import highlight
from pygments.formatters.html import HtmlFormatter
from pygments.lexers import get_lexer_by_name

from ..forms import DocSearchForm
from ..models import DocumentRelease
from ..search import START_SEL, STOP_SEL
from ..utils import get_doc_path, get_doc_root, get_module_path

register = template.Library()


@register.inclusion_tag("search_form.html", takes_context=True)
def search_form(context):
    if "request" not in context:
        # Django's built-in error views (like django.views.defaults.server_error)
        # render templates without attaching a RequestContext — meaning the 'request'
        # variable is not present in the template context.
        return {
            "form": DocSearchForm(release=None),
            "version": "dev",
            "lang": settings.DEFAULT_LANGUAGE_CODE,
        }

    request = context["request"]
    lang = context.get("lang", settings.DEFAULT_LANGUAGE_CODE)
    active_category = context.get("active_category", "")

    if "version" in context:
        release = DocumentRelease.objects.select_related(
            "release"
        ).get_by_version_and_lang(context["version"], lang)
    else:
        release = DocumentRelease.objects.select_related("release").current()

    return {
        "form": DocSearchForm(request.GET, release=release),
        "version": release.version,
        "lang": lang,
        "active_category": active_category,
    }


@register.simple_tag(takes_context=True)
def get_all_doc_versions(context, url=None):
    """
    Get a list of all versions of this document to link to.

    Usage: {% get_all_doc_versions <url> as "varname" %}
    """
    lang = context.get("lang", settings.DEFAULT_LANGUAGE_CODE)
    versions = []

    # Look for each version of the docs.
    for release in DocumentRelease.objects.select_related("release").filter(lang=lang):
        version_root = get_doc_root(release.lang, release.version)
        if version_root.exists():
            doc_path = get_doc_path(version_root, url)
            if doc_path:
                versions.append(release.version)

    # Save the versions into the context
    versions = sorted(get_version_tuple(x) for x in versions if x != "dev")
    return [".".join([str(part) for part in x]) for x in versions] + ["dev"]


class PygmentsNode(template.Node):
    def __init__(self, lexer_name, nodelist):
        self.nodelist = nodelist
        self.lexer_name = lexer_name

    def render(self, context):
        content = self.nodelist.render(context)
        lexer_name = self.lexer_name.resolve(context)
        lexer = get_lexer_by_name(lexer_name)
        output = highlight(content, lexer, HtmlFormatter())
        return mark_safe(output)


@register.tag(name="pygment")
def do_pygments(parser, token):
    """
    Template tag that uses pygments to highlight code examples.

    Example usage:

        {% pygment 'python' %}
        def view_article(request, pk):
            return render(request, 'view_article.html', {
                'article_id': get_object_or_404(Article, pk=pk)
            })
        {% endpygment %}

    """
    tokens = token.split_contents()
    nodelist = parser.parse(("endpygment",))
    parser.delete_first_token()
    return PygmentsNode(parser.compile_filter(tokens[1]), nodelist)


@register.filter
@stringfilter
def has_toc_sections(toc):
    """
    Return True if a page's table of contents lists sections below the page
    title. Sphinx always lists the page title itself, so a page without
    sections has a table of contents with a single entry.
    """
    return len(re.findall(r"<li[\s>]", toc)) > 1


# Documents whose readers are working on Django itself rather than on a project
# built with a released version. "intro/contributing" is the tutorial that leads
# into internals/, so it belongs here even though it lives outside that
# directory.
DEV_CANONICAL_DOCS = ("internals", "intro/contributing")


@register.filter
@stringfilter
def is_dev_canonical(docurl):
    """
    Return whether the development docs are the canonical version of a document.

    Such documents do not get the "this document is for Django's development
    version" warning, since the development version is the one to read.
    """
    return any(
        docurl == prefix or docurl.startswith(f"{prefix}/")
        for prefix in DEV_CANONICAL_DOCS
    )


@register.filter(name="fragment")
@stringfilter
def generate_scroll_to_text_fragment(highlighted_text):
    """
    Given the highlighted text generated from Document.objects.search()
    constructs a scroll to text fragment.

    This will not work when:
    *  the highlighted test starts from a partial word, e.g it starts from
       test_environment rather than DiscoverRunner.setup_test_environment().
    *  it is trying to highlight a Python code snippet and the spacing logic
       has fallen down e.g. test = 5 not test=5 but test(a=5) not test(a = 5).
    """
    first_non_empty_line = next(
        (
            stripped
            for line in highlighted_text.split("\n")
            if (stripped := line.strip())
        ),
        "",
    )
    # Remove highlight tags and unwanted symbols.
    line_without_highlight = re.sub(
        rf"{START_SEL}|{STOP_SEL}|¶", "", first_non_empty_line
    )
    line_without_highlight = unescape(line_without_highlight)
    # Remove excess spacing.
    single_spaced = re.sub(r"\s+", " ", line_without_highlight).strip()
    # Pygments splits string literals into several tokens (e.g. the "%s"
    # placeholder in "WHERE baz = %s"), which adds spacing that is not in the
    # rendered page. Remove the spacing just inside a pair of double quotes.
    single_spaced = re.sub(r'"\s*([^"]*?)\s*"', r'"\1"', single_spaced)
    # Attribute access is also split into separate tokens, so "self . baz" needs
    # to become "self.baz". A dot which is followed by a capitalised word ends a
    # sentence in prose, e.g. "reach gettext . This means", so it is left alone.
    single_spaced = re.sub(r"(?<=[\w)\]]) \. (?![A-Z][a-z])(?=\w)", ".", single_spaced)
    # Handle punctuation spacing.
    single_spaced = re.sub(r"\s([.,;:!?)\]])", r"\1", single_spaced)
    # An opening bracket only binds to the preceding token when it is a call or a
    # subscript, e.g. "foo (x)" is "foo(x)" but ", [self.baz]" keeps its space.
    single_spaced = re.sub(r"(?<=[\w)\]])\s([(\[])", r"\1", single_spaced)
    # Due to Python code such as timezone.now(), remove the space after a bracket.
    single_spaced = re.sub(r"([(\[])\s", r"\1", single_spaced)
    return f"#:~:text={quote(single_spaced)}"


@register.simple_tag
def code_links(searched_python_objects, python_objects):
    """
    Processes a highlighted search result (from a `SearchHeadline` annotation)
    to extract Python object references and map them to their full paths.

    Args:
        searched_python_objects (str):
            A string from a `SearchHeadline` queryset annotation, containing
            highlighted Python object names wrapped with `START_SEL` and `STOP_SEL`.
            Example:
                "QuerySet {START_SEL}select_related{STOP_SEL} prefetch_related"

        python_objects (dict):
            A dictionary mapping object short names to their full path. This is
            generated from PythonObjectsJSONHTMLBuilder.
            Example:
                {
                    "QuerySet": "django.db.models.query.QuerySet",
                    "QuerySet.select_related": (
                        "django.db.models.query.QuerySet.select_related"
                    ),
                    "QuerySet.prefetch_related": (
                        "django.db.models.query.QuerySet.prefetch_related"
                    ),
                }

    Returns:
        dict: A sorted dictionary where:
            - Keys are matched Python object short names.
            - Values are dictionaries containing:
                - `"full_path"` (str): The full path of the object.
                - `"module_path"` (str): The module path derived from the object name.
            Example:
                {
                    "QuerySet.select_related": {
                        "full_path": "django.db.models.query.QuerySet.select_related",
                        "module_path": "django.db.models.query",
                    }
                }
    """
    if not searched_python_objects or START_SEL not in searched_python_objects:
        return {}
    python_objects_matched_short_names = [
        word.replace(START_SEL, "").replace(STOP_SEL, "")
        for word in searched_python_objects.split(" ")
        if START_SEL in word
    ]
    matched_reference = {}
    # Map "select_related" to "QuerySet.select_related" in code_references.
    reference_map = {key.split(".")[-1]: key for key in python_objects.keys()}
    for short_name in python_objects_matched_short_names:
        if full_path := python_objects.get(short_name):
            matched_reference[short_name] = {
                "full_path": full_path,
                "module_path": get_module_path(short_name, full_path),
            }
        elif name := reference_map.get(short_name):
            matched_reference[name] = {
                "full_path": python_objects[name],
                "module_path": get_module_path(name, python_objects[name]),
            }
    return dict(sorted(matched_reference.items()))
