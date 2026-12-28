{% load tz %}There was an additional hardening with new patch releases published on
{{ instance.when|utc|date:"N j, Y" }}. `Full description
<{{ instance.blogpost_link }}>`__

{% for patch in followup.release_patches.all %}* Django {{ patch.release.version }} :commit:`(patch) <{{ patch.commit_hash|default:"{PATCH-HASH}" }}>`
{% endfor %}
