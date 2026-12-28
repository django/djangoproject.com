{% load checklist_extras %}
- [ ] Switch to the branch and update it:
    - `git checkout {% if release != "main" %}{{ release.stable_branch }}{% else %}main{% endif %} && git pull -v`
{% for cve in instance|cves_for_release:release %}
- [ ] Apply patch for **{{ cve }}**
    - `git am path/to/patch/for/{{ release }}/000{{ forloop.counter }}-{{ cve }}.patch`
        - `git am --abort` to the rescue if there are issues
{% if release != "main" %}
    - [ ] **Amend** the commit message to add prefix, backport hash, and record resulting hash:
        - `git commit --amend && git show`
        - `{{ release.commit_prefix }}`
        - `Backport of {{ cve.commit_hash_main|default:"{HASH-FROM-MAIN}" }} from main.`
{% endif %}
    - [ ] **SAVE** resulting hash in the [security issue instance]({% url 'admin:'|add:app_label|add:'_securityissue_change' cve.id %})
          *{% if release != "main" %}(scroll down to inlines){% else %}(use the `Commit hash main` field){% endif %}*
{% endfor %}
{% for followup in instance|followups_for_release:release %}
{% with cve=followup.securityissue %}
- [ ] Apply the follow-up patch for **{{ cve }}**
    - `git am path/to/patch/for/{{ release }}/<follow-up-patch-filename>.patch`
       - `git am --abort` to the rescue if there are issues
{% if release != "main" %}
    - [ ] **Amend** the commit message to add the prefix and backport hash, then record the resulting hash
      - `git commit --amend && git show`
      - `{{ release.commit_prefix }}`
      - `Backport of {{ followup.commit_hash_main|default:"{HASH-FROM-MAIN}" }} from main.`
{% endif %}
    - [ ] **SAVE** the resulting hash {% if release != "main" %}on the `{{ release.version }}` patch row in the [security issue]({% url 'admin:'|add:app_label|add:'_securityissue_change' cve.id %}). Set its `Followup` field to this follow-up.{% else %} in the `Commit hash main` field on the [follow-up]({% url 'admin:'|add:app_label|add:'_securityissuefollowup_change' followup.id %}).{% endif %}
{% endwith %}
{% endfor %}
