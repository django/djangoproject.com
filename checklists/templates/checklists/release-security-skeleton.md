{% load checklist_extras tz %}
{% with cves=instance.cves followups=instance.followups versions=instance.versions cves_length=instance.cves|length followups_length=instance.followups|length %}
{% with patch_count=cves_length|add:followups_length %}
# Django Security Release: {{ versions|enumerate_items }} ({{ when|utc|date:"N j, Y, P" }} UTC)

## 14 days before

- [ ] Create issues in https://github.com/django/django-security/issues/
    - Add labels for affected versions
    - Add label for severity
    - e.g. https://github.com/django/django-security/issues/362

- [ ] Prepare fixes targeting `main`, get reviews, include release notes

- [ ] Submit CVE IDs Request for all issues
{% if "MITRE" in instance.cnas %}
    - Go to https://cveform.mitre.org
    - Select a request type: `Report Vulnerability/Request CVE ID`
    - Enter your e-mail address: `security@djangoproject.com`
    - Enter a PGP Key (to encrypt): _blank_
    - Number of vulnerabilities reported or IDs requested (1-10) info: `{{ cves_length }}`
    - I have verified that this vulnerability is not in a CNA-covered product: `Yes`
    - I have verified that the vulnerability has not already been assigned a CVE ID: `Yes`
    {% for cve in cves %}{% with affected_ranges=cve.affected_ranges %}
    - For issue **{{ cve.summary|safe }}**:
        - Vulnerability type info (Other): `{{ cve.cve_type }}`
        {% if cve.other_type %}
        - Other vulnerability type info: `{{ cve.other_type }}`
        {% endif %}
        - Vendor of the product(s) info: `djangoproject`
        - Affected product(s)/code base (SPLIT in product and version (X before Y) in rows!):
          ```{% for affected_range in affected_ranges %}
          [row 1] Django
          [row 2] {{ affected_range|format_release_for_cve }}
          {% if not forloop.last %}---------- Click [+] Add ----------{% endif %}
          {% endfor %}```
        - Has vendor confirmed or acknowledged the vulnerability? `Yes`
        - Attack type info: `{{ cve.attack_type }}`
        - Impact info (Other): `{{ cve.impact }}`
        - Affected component(s): _blank_
        - Attack vector(s): _blank_
        - Suggested description of the vulnerability for use in the CVE info:
          ```
          {{ cve.cve_description }}
          ```
        - Discoverer(s)/Credits info: `{{ cve.reporter }}`
        - Reference(s) info:
          ```
          https://groups.google.com/g/django-announce
          https://docs.djangoproject.com/en/dev/releases/security/
          ```
    {% endwith %}{% endfor %}
{% else %}
    - Send an email to `cna@djangoproject.com` requesting the CVEs

    - If you have CNA credentials, reserve CVE IDs as follows:

        - Enable venv with [RedHat's cvelib](https://github.com/RedHatProductSecurity/cvelib) installed

        - Export credentials without storing them in the shell history!
            - ` export CVE_USER=<user-email>@djangoproject.com CVE_ORG=DSF CVE_API_KEY=<user-api-key>`

        - `cve --interactive reserve {{ cves_length }}`
{% endif %}

## 10 days before

- [ ] Prepare patches targeting {{ instance.affected_branches|enumerate_items }}
    - `git format-patch HEAD~{{ patch_count }}`
    - e.g. https://github.com/django/django-security/pull/375

{% for cve in cves %}
- [ ] Send patch for **{{ cve.cve_year_number }}** to the reporter ({{ cve.reporters_display }}) for verification:
    - Subject: `Patch for {{ cve.cve_year_number }}`
    - Attach patch(es) and send to the reporter with the following body:
<details>
<summary>Open for message body</summary>
```
{% include "checklists/release-security-reporter-verification.txt" %}
```
</details>
{% endfor %}

## One Week before

- [ ] Send prenotification email
    - Reference: https://github.com/django/django-security/wiki/Security-prenotification-email-template
    - Subject: `Notice of upcoming Django security releases ({{ versions|enumerate_items }})`
    - Create a new text file `prenotification-email.txt` with content similar to this:
<details>
<summary>Open for message body</summary>
```
{% include "checklists/release-security-prenotification.md" %}
```
</details>
- GPG sign that new file:
    - `gpg --clearsign --digest-algo SHA256 prenotification-email.txt`
    - Send an email with body using the signed content to a given list of special users:
        - Attach patches.
        - USE BCC!: https://github.com/django/django-security/wiki/Security-Release-Prenotification-Email-List

- [ ] Post announcement in mailing list (without details in django-announce):
```
Django versions {{ versions|enumerate_items }} will be released on
{{ instance.when|utc|date:"l, F j" }} around {{ instance.when|utc|date:"H:i" }} UTC.
{% if cves_length == 1 %}
They will fix one security defect with severity "{{ cves.0.severity }}".
{% elif cves_length > 1 %}
They will fix {{ cves_length }} security defects with severities: {{ cves|enumerate_cves:"severity" }}.
{% endif %}
{% if followups %}
They will {% if cves %}also {% endif %}include {% if followups|length == 1 %}a follow-up fix for a previously disclosed security issue{% else %}follow-up fixes for {{ followups|length }} previously disclosed security issues{% endif %}.
{% endif %}
For details of severity levels, see:
https://docs.djangoproject.com/en/dev/internals/security/#security-issue-severity-levels
```

- [ ] Land the stub release notes and release date updates in {{ instance.affected_branches|enumerate_items }}

## Release Day

- [ ] Update patches for `main` and stable branches

- [ ] Empty push to private GH so actions are (re)run

- [ ] Regenerate patches against latest revno in each security branch
    - `git format-patch HEAD~{{ patch_count }}`

### Phase 0: apply patches and build binaries -- DO NOT PUSH NOR PUBLISH ANYTHING YET

#### For `main`
{% include 'checklists/_apply_security_patch.md' with release="main" %}
{% for release in instance.affected_releases %}
#### For {{ release.version }}{% if release.is_pre_release %} (at pre-release {{ release.get_status_display }} status)
{% include 'checklists/_apply_security_patch.md' %}
{% else %}
{% include 'checklists/_apply_security_patch.md' %}{% include 'checklists/_build_release_binaries.md' %}{% endif %}
{% endfor %}

### Phase 1: publish artifacts -- ONLY 15 MINUTES BEFORE RELEASE TIME
{% for release in instance.affected_releases %}{% if not release.is_pre_release %}
#### For {{ release.version }}
{% include 'checklists/_make_release_public.md' %}{% endif %}{% endfor %}

### Phase 2: update release notes and the security archive
{% include "checklists/_stub_release_notes.md" with release=instance.latest_release %}
{% include "checklists/_update_security_archive.md" %}

### Final tasks -- PUSH EVERYTHING TO BRANCHES

{% include 'checklists/_write_blogpost.md' %}
{% include "checklists/_push_changes_and_announce.md" %}
{% if "MITRE" in instance.cnas %}
- [ ] Notify `mitre.org` about the CVE publication
{% for cve in cves %}
{% include "checklists/_cve_publication.md" %}
{% endfor %}
{% else %}
- [ ] Request publication of the CVE ID(s) via email to `cna@djangoproject.com` for all issues.

    - If you have CNA credentials, publish each CVE as follows:

        - Enable venv with [RedHat's cvelib](https://github.com/RedHatProductSecurity/cvelib) installed

        - Export credentials without storing them in the shell history!
            - ` export CVE_USER=<user-email>@djangoproject.com CVE_ORG=DSF CVE_API_KEY=<user-api-key>`

        - Store each CVE record in a `.json` file and run:
        {% for cve in cves %}
            - Get CVE Record from {% url "checklists:cve_json_record" cve %}
            - `cve publish {{ cve }} --cve-json-file {{ cve }}.json`{% endfor %}
{% endif %}
{% for followup in followups %}{% with cve=followup.securityissue %}
- [ ] Update the published CVE record for {{ cve.cve_year_number }}.
  - In the admin, download the [updated CVE JSON]({% url "checklists:cve_json_record" cve %}).
  - Check the affected ranges and patch links. Manually update the fixed version numbers in the plain-text and HTML descriptions.
  - `cve publish {{ cve }} --cve-json-file {{ cve }}.json`
{% endwith %}{% endfor %}
- [ ] Send email to the OSS Security mailing list notifying about the release
    - To: `oss-security@lists.openwall.com`
    - Cc: `security@djangoproject.com`
    - Subject: `Django {{ cves|enumerate_cves }}`
    - Body with blogpost link and content, and CVE data (PASTE blogpost content!!!):
```
* Announce: {{ instance.blogpost_link }}
{% for cve in cves %}
* CVE JSON Record for {{ cve }}: {% if cve.cna == "DSF" %}https://www.cve.org/CVERecord?id={{ cve }}
{% else %}{{ cve.cve_json|safe }}{% endif %}{% endfor %}
```

- [ ] Close open report(s) in HackerOne if applicable
    - Go to https://hackerone.com/bugs?organization_inbox_handle=django_inbox
    - Select the relevant report and close it as `Resolved` with message:
```
This issue was fixed and released on {{ instance.when|utc|date:"N j, Y" }}.

{{ instance.blogpost_title }}

Details are available on the Django project weblog:
{{ instance.blogpost_link }}
```

- [ ] Disclose report(s) in HackerOne if applicable
    - Remove the report from the "Pending bounty" queue
    - Click "Set award" → select "No award (ineligible)" and add the comment:
```
Django does not offer monetary rewards for security reports.
```

- [ ] Close PRs in security repo linking hashes
  {% regroup instance.hashes_by_versions|dictsortreversed:"branch" by branch as items %}
  {% for item in items %}
#### For {{ item.grouper }}
```{% for i in item.list %}
* Fix for {{ i.cve }} merged in https://github.com/django/django/commit/{{ i.hash }}.{% endfor %}
```
  {% endfor %}

- [ ] Close issues in security repo linking hashes
    - e.g. https://github.com/django/django-security/issues/376
  {% regroup instance.hashes_by_versions|dictsort:"cve" by cve as items %}
  {% for item in items %}
#### For {{ item.grouper }}
```
Fixed:{% for i in item.list|dictsortreversed:'branch' %}
* On the [{{ i.branch }} branch](https://github.com/django/django/commit/{{ i.hash }}){% endfor %}
```
  {% endfor %}

- [ ] Remove branches{% endwith %}{% endwith %}
