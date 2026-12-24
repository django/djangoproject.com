# Contributing to djangoproject.com

Thank you for helping with the Django website!

This repository holds the code of [djangoproject.com](https://www.djangoproject.com/),
and of its [documentation](https://docs.djangoproject.com/) and
[dashboard](https://dashboard.djangoproject.com/) sites. It does not hold Django
itself. To contribute to Django, see
[Contributing to Django](https://docs.djangoproject.com/en/dev/internals/contributing/).

## Where to report what

- **A bug or an idea for the website**: open an
  [issue in this repository](https://github.com/django/djangoproject.com/issues).
- **A bug in Django or its documentation**: use
  [Django's ticket tracker](https://code.djangoproject.com/).
- **A security issue in the website**: do not open a public issue. Follow the
  [security policy](.github/SECURITY.md).
- **A translation error**: see
  [Translations](https://docs.djangoproject.com/en/stable/internals/contributing/localizing/#translations).
- **Help with using Django**: see
  [Getting help](https://docs.djangoproject.com/en/stable/faq/help/).

## Picking an issue

Look through the [open issues](https://github.com/django/djangoproject.com/issues)
and check that nobody is already working on the one you choose. Leave a comment to
say you would like to take it, and wait to be assigned before you start.

For a new feature or a large change, open an issue first, so that the approach can be
agreed before you write the code.

## Setting up

The README explains two ways to run the site on your computer:

- [from a virtual environment](README.rst#install-and-run-locally-from-a-virtual-environment)
- [with Docker](README.rst#running-locally-with-docker)

## Making a change

1. Fork the repository and create a branch from `main`.
2. Install the [git hooks](README.rst#git-hooks). They check and format your code at
   each commit.
3. Make your change. Keep it small and about one thing.
4. [Run the tests](README.rst#running-the-tests), and add or update tests when the
   behaviour changes.

## Opening a pull request

- Say what the change does and why, and link to the issue.
- Fill in the pull request template, including the AI Assistance Disclosure. If you used
  AI tools, name them and say what you used them for.
- Check that the automated checks pass.

Anyone can review a pull request, and reviews are welcome. A maintainer does the final
review and merges it. Maintainers are volunteers, so it can take a few weeks.

## Code of conduct

Everyone taking part is expected to follow the
[Django Code of Conduct](https://www.djangoproject.com/conduct/).
