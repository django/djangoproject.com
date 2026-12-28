{% load checklist_extras %}
In accordance with [our security release policy](https://docs.djangoproject.com/en/dev/internals/security/),
the Django team is issuing releases for
{{ versions|format_versions_for_blogpost|safe|wordwrap:79 }}.
These releases address the security issues detailed below. We encourage all
users of Django to upgrade as soon as possible.
{% for cve in cves %}
## {{ cve.headline_for_blogpost|safe }}

{{ cve.blogdescription|safe|default:cve.description }}
{% if cve.reporters %}
Thanks to {{ cve.reporters_display }} for the report.
{% endif %}
{% endfor %}
{% for followup in instance.followups %}
## {{ followup.headline_for_blogpost|safe }}

{{ followup.blogdescription|safe }}
{% if followup.reporters %}
Thanks to {{ followup.reporters_display }} for the report.
{% endif %}
{% endfor %}

## Affected supported versions
{% for branch in instance.affected_branches %}
* Django {{ branch }}{% endfor %}

## Resolution

Patches to resolve the issue have been applied to Django's
{{ instance.affected_branches|enumerate_items }} branches.
The patches may be obtained from the following changesets.
{% for cve in cves %}
### {{ cve.headline_for_blogpost|safe }}
{% for branch, hash in cve.hashes_by_branch %}
* On the [{{ branch }} branch](https://github.com/django/django/commit/{{ hash }}){% endfor %}
{% endfor %}
{% for followup in instance.followups %}
### {{ followup.headline_for_blogpost|safe }}
{% for branch, hash in followup.hashes_by_branch %}
* On the [{{ branch }} branch](https://github.com/django/django/commit/{{ hash }}){% endfor %}
{% endfor %}

## The following releases have been issued
{% for version in versions %}
* Django {{ version }} ([tarball](https://www.djangoproject.com/download/{{ version }}/tarball/) | [checksums](https://www.djangoproject.com/download/{{ version }}/checksum/)){% endfor %}

{% include "checklists/_releaser_info.md" %}

## General notes regarding security reporting

As always, we ask that potential security issues be reported via private email
to `security@djangoproject.com`, and not via Django's Trac instance, nor via
the Django Forum. Please see
[our security policies](https://www.djangoproject.com/security/) for further
information.
