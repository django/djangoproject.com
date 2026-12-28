from datetime import timedelta

from django import template

from releases.utils import (
    get_main_version,
    get_next_feature_version,
    get_next_patch_version,
)

register = template.Library()


@register.filter
def next_version(release):
    return get_main_version(get_next_patch_version(release.version))


@register.filter
def next_feature_version(release):
    return get_next_feature_version(release.version)


@register.filter
def format_version_tuple(version_tuple):
    version_tuple = [str(v) for v in version_tuple]
    # The status is always the second to last component, whether or not the
    # version has a minor one. See DEP 20.
    version_tuple[-2] = f'"{version_tuple[-2]}"'
    version_tuple = ", ".join(version_tuple)
    return f"({version_tuple})"


@register.filter
def next_version_tuple(release):
    return get_next_patch_version(release.version)


@register.filter
def next_release_date(value):
    return value + timedelta(days=30)


@register.filter
def cves_for_release(checklist, release):
    return checklist.cves_for_release(release)


@register.filter
def enumerate_items(items, item_formatter=None):
    if item_formatter is not None:
        items = [item_formatter(item) for item in items]
    if not items:
        return ""
    *rest, last = items
    if not rest:
        return last

    last_joiner = ", and " if len(rest) > 1 else " and "  # Oxford comma
    return last_joiner.join((", ".join(rest), last))


@register.filter
def enumerate_cves(cves, field="cve_year_number"):
    # Use `dict.fromkeys()` to preserve order while removing duplicates.
    return enumerate_items(dict.fromkeys(getattr(cve, field) for cve in cves))


@register.filter
def format_release_for_cve(affected_range):
    return (
        f"{affected_range.first_affected_version} before "
        f"{affected_range.release.version}"
    )


@register.filter
def format_releases_for_cves(affected_ranges):
    # Pre-releases are left out by the query building the ranges.
    return enumerate_items(affected_ranges, item_formatter=format_release_for_cve)


@register.filter
def format_version_for_blogpost(version):
    return (
        f"[Django {version}](https://docs.djangoproject.com/en/dev/releases/{version}/)"
    )


@register.filter
def format_versions_for_blogpost(versions):
    return enumerate_items(versions, item_formatter=format_version_for_blogpost)


@register.filter
def rst_backticks(text):
    return text.replace("`", "``")


@register.filter
def rst_underline_for_headline(headline, headline_char="="):
    headline_underline = headline_char * len(headline)
    return f"{headline}\n{headline_underline}"


@register.filter
def stub_release_notes_title(version):
    title = f"Django {version} release notes"
    title_underline = "=" * len(title)
    return f"{title_underline}\n{title}\n{title_underline}"


@register.filter
def followups_for_release(instance, release):
    return instance.followups_for_release(release)
