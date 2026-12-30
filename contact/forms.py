import logging

import django
from django import forms
from django.conf import settings
from django.contrib.sites.models import Site
from django.core.mail import EmailMessage
from django.urls import reverse
from django.utils.encoding import force_bytes
from django.utils.translation import gettext_lazy as _
from django_contact_form.forms import ContactForm
from django_recaptcha.fields import ReCaptchaField
from django_recaptcha.widgets import ReCaptchaV3
from pykismet3 import Akismet, AkismetServerError

from fundraising.sponsor_programs import get_banner_levels

logger = logging.getLogger(__name__)


class BaseContactForm(ContactForm):
    message_subject = forms.CharField(
        max_length=100,
        widget=forms.TextInput(attrs={"class": "required"}),
        label=_("Message subject"),
    )
    email = forms.EmailField(
        widget=forms.EmailInput(attrs={"class": "required", "autocomplete": "email"}),
        label=_("E-mail"),
    )
    name = forms.CharField(
        widget=forms.TextInput(attrs={"class": "required", "autocomplete": "name"}),
        label=_("Name"),
    )
    body = forms.CharField(
        widget=forms.Textarea(attrs={"class": "required"}),
        label=_("Your message"),
    )
    captcha = ReCaptchaField(widget=ReCaptchaV3)

    def subject(self):
        # Strip all linebreaks from the subject string.
        subject = "".join(self.cleaned_data["message_subject"].splitlines())
        return "[Contact form] " + subject

    def message(self):
        return "From: {name} <{email}>\n\n{body}".format(**self.cleaned_data)

    def save(self, fail_silently=False):
        """Send with the sender as Reply-To."""
        message = self.get_message_dict()
        EmailMessage(
            subject=message["subject"],
            body=message["message"],
            from_email=message["from_email"],
            to=message["recipient_list"],
            reply_to=[self.cleaned_data["email"]],
        ).send(fail_silently=fail_silently)

    def clean_body(self):
        """
        Check spam against Akismet.

        Backported from django-contact-form pre-1.0; 1.0 dropped built-in
        Akismet support.
        """
        if "body" in self.cleaned_data and getattr(settings, "AKISMET_API_KEY", None):
            try:
                akismet_api = Akismet(
                    api_key=settings.AKISMET_API_KEY,
                    blog_url="http://%s/" % Site.objects.get_current().domain,
                    user_agent="Django {}.{}.{}".format(*django.VERSION),
                )

                akismet_data = {
                    "user_ip": self.request.META.get("REMOTE_ADDR", ""),
                    "user_agent": self.request.headers.get("user-agent", ""),
                    "referrer": self.request.headers.get("referer", ""),
                    "comment_content": force_bytes(self.cleaned_data["body"]),
                    "comment_author": self.cleaned_data.get("name", ""),
                    "comment_author_email": self.cleaned_data.get("email", ""),
                    "comment_type": "contact-form",
                }
                if getattr(settings, "AKISMET_TESTING", None):
                    # Adding test argument to the request in order to
                    # tell akismet that they should ignore the request
                    # so that test runs affect the heuristics
                    akismet_data["is_test"] = 1
                if akismet_api.check(akismet_data):
                    raise forms.ValidationError("Akismet thinks this message is spam")
            except AkismetServerError:
                logger.error("Akismet server error")
        return self.cleaned_data["body"]


class FoundationContactForm(BaseContactForm):
    recipient_list = ["dsf-board@googlegroups.com"]


class BannerSponsorshipForm(FoundationContactForm):
    """
    The foundation contact form with the subject replaced by a choice of
    sponsorship level, for the banner sponsorship page.
    """

    recipient_list = [
        settings.FUNDRAISING_DEFAULT_FROM_EMAIL,
        "treasurer@djangoproject.com",
        "dsf-board@googlegroups.com",
    ]
    message_subject = forms.ChoiceField(
        widget=forms.RadioSelect, label=_("Sponsorship level"), initial="monthly"
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.levels = get_banner_levels()
        self.fields["message_subject"].choices = [
            (level["slug"], f"{level['name']}: ${level['amount']:,}")
            for level in self.levels
        ] + [("other", _("Something else"))]
        self.fields["body"].widget.attrs["placeholder"] = _(
            "I'm with Acme. We'd like to sponsor the banner for the month of "
            "October. Is it available?"
        )

    def subject(self):
        choices = dict(self.fields["message_subject"].choices)
        return f"[Banner sponsorship] {choices[self.cleaned_data['message_subject']]}"


class PlanSponsorshipForm(FoundationContactForm):
    """A short inquiry with the annual plan determined by its landing page."""

    recipient_list = BannerSponsorshipForm.recipient_list

    def __init__(self, *args, plan, **kwargs):
        super().__init__(*args, **kwargs)
        self.plan = plan
        self.fields.pop("message_subject")
        if add_on := plan.get("add_on"):
            self.fields["sponsorship"] = forms.ChoiceField(
                required=False,
                widget=forms.RadioSelect,
                label=_("Sponsorship"),
                initial="plan",
                choices=[
                    ("plan", f"{plan['name']}: ${plan['price']}+"),
                    (
                        "plan-add-on",
                        f"{plan['name']} + {add_on['name']}: ${self.total_price}+",
                    ),
                ],
            )
        self.fields["body"].widget.attrs["placeholder"] = _(
            "Tell us about your organization and what you'd like to know about "
            "sponsoring Django."
        )

    @property
    def total_price(self):
        """The plan and its add-on together, formatted like the plan prices."""
        prices = [self.plan["price"], self.plan["add_on"]["price"]]
        return f"{sum(int(price.replace(',', '')) for price in prices):,}"

    @property
    def wants_add_on(self):
        return self.cleaned_data.get("sponsorship") == "plan-add-on"

    def subject(self):
        name, price = self.plan["name"], self.plan["price"]
        if self.wants_add_on:
            name = f"{name} + {self.plan['add_on']['name']}"
            price = self.total_price
        return f"[Django sponsorship] {name}: ${price}+ / year"

    def message(self):
        """
        Name the plan in the body as well as the subject.

        Subjects get truncated, rewritten on reply and dropped when a thread is
        forwarded, and the plan is the one thing whoever picks this up needs.
        """
        plan_url = self.request.build_absolute_uri(
            reverse("sponsor_plan", kwargs={"slug": self.plan["slug"]})
        )
        add_on = ""
        if self.wants_add_on:
            add_on = (
                "Add-on: {name} (+${price} / year)\nTotal: ${total}+ / year\n"
            ).format(total=self.total_price, **self.plan["add_on"])
        return (
            "From: {name} <{email}>\n"
            "Plan: {plan} (${price}+ / year)\n"
            "{add_on}"
            "Page: {plan_url}\n\n"
            "{body}"
        ).format(
            plan=self.plan["name"],
            price=self.plan["price"],
            add_on=add_on,
            plan_url=plan_url,
            **self.cleaned_data,
        )
