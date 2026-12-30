from unittest import skipIf

import requests
from django.conf import settings
from django.core import mail
from django.http import HttpRequest
from django.test import Client, TestCase
from django.test.utils import override_settings

from djangoproject.tests import ReleaseMixin, patch_captcha
from fundraising.models import BannerSponsorshipRate, SponsorshipInquiry
from members.models import DIAMOND_MEMBERSHIP, SPONSORED_FELLOW_MEMBERSHIP

from .views import FoundationContactForm


def check_network_connection():
    try:
        requests.get("https://djangoproject.com")
    except requests.exceptions.ConnectionError:
        return False
    return True


has_network_connection = check_network_connection()


@override_settings(AKISMET_TESTING=True)
class ContactFormTests(ReleaseMixin, TestCase):
    def setUp(self):
        self.url = "/contact/foundation/"

    @override_settings(AKISMET_API_KEY="")  # Disable Akismet in tests
    def test_invalid_email(self):
        response = self.client.post(
            self.url,
            {
                "name": "A. Random Hacker",
                "email": "xxx",
                "message_subject": "Hello",
                "body": "Hello, World!",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertFormError(
            response.context["form"], "email", ["Enter a valid email address."]
        )

    @override_settings(AKISMET_API_KEY="")  # Disable Akismet in tests
    def test_without_akismet(self):
        with patch_captcha():
            response = self.client.post(
                self.url,
                {
                    "name": "A. Random Hacker",
                    "email": "a.random@example.com",
                    "message_subject": "Hello",
                    "body": "Hello, World!",
                    "captcha": "TESTING",
                },
            )
        self.assertRedirects(response, "/contact/sent/")
        self.assertEqual(mail.outbox[-1].subject, "[Contact form] Hello")
        self.assertEqual(mail.outbox[-1].reply_to, ["a.random@example.com"])

    @skipIf(not has_network_connection, "Requires a network connection")
    def test_empty_name(self):
        response = self.client.post(
            self.url,
            {
                "name": "",
                "email": "a.random@example.com",
                "message_subject": "Hello",
                "body": "Hello, World!",
            },
        )
        self.assertFormError(
            response.context["form"], "name", ["This field is required."]
        )

    @skipIf(not has_network_connection, "Requires a network connection")
    def test_akismet_detect_spam(self):
        response = self.client.post(
            self.url,
            {
                # according to akismet this should flag as spam
                "name": "viagra-test-123",
                "email": "a.random@example.com",
                "message_subject": "Hello",
                "body": "Hello, World!",
            },
        )
        self.assertContains(response, "Akismet thinks this message is spam")
        self.assertEqual(len(mail.outbox), 0)

    @skipIf(not has_network_connection, "Requires a network connection")
    def test_akismet_not_spam(self):
        with patch_captcha():
            response = self.client.post(
                self.url,
                {
                    "name": "administrator",
                    "email": "a.random@example.com",
                    "message_subject": "Hello",
                    "body": "Hello, World!",
                    "captcha": "TESTING",
                },
            )
        self.assertRedirects(response, "/contact/sent/")
        self.assertEqual(mail.outbox[-1].subject, "[Contact form] Hello")

    @skipIf(not has_network_connection, "Requires a network connection")
    def test_captcha_token_required(self):
        form = FoundationContactForm(
            data={
                "name": "administrator",
                "email": "a.random@example.com",
                "message_subject": "Hello",
                "body": "Hello, World!",
            },
            request=HttpRequest(),
        )
        self.assertFalse(form.is_valid())
        self.assertIn("captcha", form.errors)


class BannerSponsorshipTests(ReleaseMixin, TestCase):
    @override_settings(AKISMET_API_KEY="")  # Disable Akismet in tests
    def test_sponsor_banner_page(self):
        with patch_captcha():
            response = self.client.post(
                "/sponsor/banner/",
                {
                    "name": "A. Random Sponsor",
                    "email": "sponsor@example.com",
                    "message_subject": "monthly",
                    "body": "October, please.",
                    "captcha": "TESTING",
                },
            )
        self.assertRedirects(response, "/contact/sent/")
        msg = mail.outbox[-1]
        self.assertEqual(msg.subject, "[Banner sponsorship] One month: $10,000")
        self.assertEqual(
            msg.to,
            [
                settings.FUNDRAISING_DEFAULT_FROM_EMAIL,
                "treasurer@djangoproject.com",
                "dsf-board@googlegroups.com",
            ],
        )
        self.assertEqual(msg.reply_to, ["sponsor@example.com"])

    @override_settings(AKISMET_API_KEY="")
    def test_edited_banner_rates(self):
        BannerSponsorshipRate.objects.create(period="monthly", amount=12345)
        for weekly_amount in (4100, 4500):
            with self.subTest(weekly_amount=weekly_amount):
                BannerSponsorshipRate.objects.update_or_create(
                    period="weekly", defaults={"amount": weekly_amount}
                )
                overview = self.client.get("/sponsor/")
                banner = self.client.get("/sponsor/banner/")
                for price in (f"${weekly_amount:,}", "$12,345"):
                    self.assertContains(overview, price)
                    # Each price appears on the card and in the inquiry form.
                    self.assertContains(banner, price, count=2)
        with patch_captcha():
            response = self.client.post(
                "/sponsor/banner/",
                {
                    "name": "A. Random Sponsor",
                    "email": "sponsor@example.com",
                    "message_subject": "weekly",
                    "body": "Is next week available?",
                    "captcha": "TESTING",
                },
            )
        self.assertRedirects(response, "/contact/sent/")
        self.assertEqual(
            mail.outbox[-1].subject, "[Banner sponsorship] One week: $4,500"
        )

    # The radio buttons render in the order of the choices of the field.
    RADIO_IDS = {"monthly": "id_message_subject_0", "weekly": "id_message_subject_1"}

    def assertLevelChecked(self, response, level):
        self.assertContains(response, f'id="{self.RADIO_IDS[level]}" checked')
        for other, radio_id in self.RADIO_IDS.items():
            if other != level:
                self.assertNotContains(response, f'id="{radio_id}" checked')

    def test_level_query_parameter_selects_the_radio_button(self):
        for level in self.RADIO_IDS:
            with self.subTest(level=level):
                response = self.client.get("/sponsor/banner/", {"level": level})
                self.assertEqual(
                    response.context["form"].initial["message_subject"], level
                )
                self.assertLevelChecked(response, level)

    def test_unknown_level_falls_back_to_the_default(self):
        for level in ["yearly", "", "monthly; DROP TABLE"]:
            with self.subTest(level=level):
                response = self.client.get("/sponsor/banner/", {"level": level})
                self.assertNotIn("message_subject", response.context["form"].initial)
                self.assertLevelChecked(response, "monthly")

    def test_the_page_links_to_both_levels(self):
        response = self.client.get("/sponsor/banner/")
        self.assertContains(response, 'href="?level=monthly#contact"')
        self.assertContains(response, 'href="?level=weekly#contact"')
        self.assertLevelChecked(response, "monthly")


@override_settings(AKISMET_API_KEY="")
class PlanSponsorshipTests(ReleaseMixin, TestCase):
    def test_diamond_inquiry_with_csrf(self):
        client = Client(enforce_csrf_checks=True)
        url = "/sponsor/plans/diamond/"
        response = client.get(url)
        self.assertContains(response, '/sponsor/plans/diamond/#contact" method="post"')
        with patch_captcha():
            response = client.post(
                url,
                {
                    "csrfmiddlewaretoken": client.cookies["csrftoken"].value,
                    "name": "Diamond Test Sponsor",
                    "email": "diamond@example.com",
                    "body": "Please tell us about Diamond membership.",
                    "captcha": "TESTING",
                },
            )
        self.assertRedirects(response, "/sponsor/plans/diamond/sent/")
        self.assertEqual(len(mail.outbox), 1)
        message = mail.outbox[0]
        self.assertEqual(
            message.subject, "[Django sponsorship] Diamond: $100,000+ / year"
        )
        self.assertEqual(
            message.to,
            [
                settings.FUNDRAISING_DEFAULT_FROM_EMAIL,
                "treasurer@djangoproject.com",
                "dsf-board@googlegroups.com",
            ],
        )
        self.assertIn("Diamond Test Sponsor <diamond@example.com>", message.body)
        self.assertIn("Plan: Diamond ($100,000+ / year)", message.body)
        self.assertIn("/sponsor/plans/diamond/", message.body)
        self.assertIn("Please tell us about Diamond membership.", message.body)
        self.assertEqual(message.reply_to, ["diamond@example.com"])
        inquiry = SponsorshipInquiry.objects.get()
        self.assertEqual(inquiry.name, "Diamond Test Sponsor")
        self.assertEqual(inquiry.email, "diamond@example.com")
        self.assertEqual(inquiry.message, "Please tell us about Diamond membership.")
        self.assertEqual(inquiry.membership_level, DIAMOND_MEMBERSHIP)
        self.assertIsNone(inquiry.corporate_member)

    def test_inquiry_uses_plan_from_url(self):
        with patch_captcha():
            response = self.client.post(
                "/sponsor/plans/fellow/",
                {
                    "name": "A. Random Sponsor",
                    "email": "sponsor@example.com",
                    "body": "We would like to learn about sponsoring a Fellow.",
                    "message_subject": "Untrusted subject",
                    "captcha": "TESTING",
                },
            )
        self.assertRedirects(response, "/sponsor/plans/fellow/sent/")
        self.assertEqual(len(mail.outbox), 1)
        message = mail.outbox[0]
        self.assertEqual(
            message.subject, "[Django sponsorship] Sponsored Fellow: $200,000+ / year"
        )
        self.assertEqual(
            message.to,
            [
                settings.FUNDRAISING_DEFAULT_FROM_EMAIL,
                "treasurer@djangoproject.com",
                "dsf-board@googlegroups.com",
            ],
        )
        self.assertIn("Plan: Sponsored Fellow ($200,000+ / year)", message.body)
        self.assertIn("/sponsor/plans/fellow/", message.body)
        self.assertIn("We would like to learn about sponsoring a Fellow.", message.body)
        self.assertEqual(message.reply_to, ["sponsor@example.com"])
        self.assertEqual(
            SponsorshipInquiry.objects.get().membership_level,
            SPONSORED_FELLOW_MEMBERSHIP,
        )

    def test_inquiry_with_the_djangocon_add_on(self):
        name = "Every DjangoCon on Earth sponsorship"
        for slug, plan, total in (
            ("fellow", "Sponsored Fellow", "225,000"),
            ("diamond", "Diamond", "125,000"),
        ):
            with self.subTest(slug=slug), patch_captcha():
                mail.outbox.clear()
                self.client.post(
                    f"/sponsor/plans/{slug}/",
                    {
                        "name": "Sponsor",
                        "email": "sponsor@example.com",
                        "body": "Tell me more.",
                        "sponsorship": "plan-add-on",
                        "captcha": "TESTING",
                    },
                )
                message = mail.outbox[0]
                self.assertEqual(
                    message.subject,
                    f"[Django sponsorship] {plan} + {name}: ${total}+ / year",
                )
                self.assertIn(f"Add-on: {name} (+$25,000 / year)\n", message.body)
                self.assertIn(f"Total: ${total}+ / year\n", message.body)
                self.assertTrue(SponsorshipInquiry.objects.first().djangocon_add_on)

    def test_add_on_is_optional(self):
        with patch_captcha():
            self.client.post(
                "/sponsor/plans/diamond/",
                {
                    "name": "Sponsor",
                    "email": "sponsor@example.com",
                    "body": "Tell me more.",
                    "sponsorship": "plan",
                    "captcha": "TESTING",
                },
            )
        self.assertNotIn("Add-on", mail.outbox[0].body)
        self.assertFalse(SponsorshipInquiry.objects.get().djangocon_add_on)

    def test_add_on_is_ignored_for_plans_without_it(self):
        with patch_captcha():
            self.client.post(
                "/sponsor/plans/platinum/",
                {
                    "name": "Sponsor",
                    "email": "sponsor@example.com",
                    "body": "Tell me more.",
                    "sponsorship": "plan-add-on",
                    "captcha": "TESTING",
                },
            )
        self.assertNotIn("Add-on", mail.outbox[0].body)
        self.assertFalse(SponsorshipInquiry.objects.get().djangocon_add_on)

    def test_invalid_inquiry_preserves_message_and_shows_errors(self):
        with patch_captcha():
            response = self.client.post(
                "/sponsor/plans/gold/",
                {
                    "name": "Sponsor",
                    "email": "invalid",
                    "body": "Tell me more.",
                    "captcha": "TESTING",
                },
            )
        self.assertEqual(response.status_code, 200)
        self.assertFormError(
            response.context["form"], "email", ["Enter a valid email address."]
        )
        self.assertContains(response, "Tell me more.")
        self.assertContains(response, 'role="alert"')
        self.assertEqual(len(mail.outbox), 0)
        self.assertFalse(SponsorshipInquiry.objects.exists())

    def test_captcha_is_required(self):
        response = self.client.post(
            "/sponsor/plans/fellow/",
            {"name": "Sponsor", "email": "sponsor@example.com", "body": "Hello."},
        )
        self.assertFormError(
            response.context["form"], "captcha", ["This field is required."]
        )
        self.assertEqual(len(mail.outbox), 0)
