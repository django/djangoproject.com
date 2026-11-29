import decimal
import json
import os
import random
from datetime import date, datetime
from operator import attrgetter
from unittest import skipUnless
from unittest.mock import patch

import stripe
from django.conf import settings
from django.core import mail
from django.template.defaultfilters import date as date_filter
from django.test import TestCase
from django.urls import reverse
from django_hosts.resolvers import reverse as django_hosts_reverse

from djangoproject.tests import ReleaseMixin, patch_captcha
from members.models import CorporateMember, Invoice

from ..models import DjangoHero, Donation, Payment
from .utils import ImageFileFactory, TemporaryMediaRootMixin


class TestIndex(ReleaseMixin, TestCase):
    def test_redirect(self):
        response = self.client.get(reverse("fundraising:index"))
        self.assertEqual(response.status_code, 200)

    def test_corporate_callout(self):
        response = self.client.get(reverse("fundraising:index"))
        self.assertContains(response, 'id="corporate-sponsorship-heading"')
        self.assertContains(response, 'href="#corporate-sponsorship-heading"')
        for name in ["sponsor", "sponsor_prospectus_plans"]:
            with self.subTest(name=name):
                self.assertContains(response, 'href="%s"' % django_hosts_reverse(name))


class TestSponsor(ReleaseMixin, TestCase):
    def test_sponsor_page(self):
        response = self.client.get(reverse("sponsor"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Your business runs on Django.")
        self.assertContains(response, 'id="corporate-membership-tiers"')
        self.assertContains(response, "$200,000")
        self.assertContains(response, "$10,000")
        self.assertContains(response, "$3,000")
        for slug in ("fellow", "diamond", "platinum", "gold", "silver", "bronze"):
            url = reverse("sponsor_plan", kwargs={"slug": slug})
            self.assertContains(response, url)
            with self.subTest(slug=slug):
                detail = self.client.get(url)
                self.assertEqual(detail.status_code, 200)
                self.assertContains(detail, 'href="#contact"')
                self.assertContains(detail, reverse("sponsor_prospectus_plans"))

    def test_only_current_sponsors_of_this_plan_are_shown(self):
        for name, level, expiration in [
            ("Current Gold Sponsor", 3, date(2099, 1, 1)),
            ("Expired Gold Sponsor", 3, date(2000, 1, 1)),
            ("Current Silver Sponsor", 2, date(2099, 1, 1)),
        ]:
            member = CorporateMember.objects.create(
                display_name=name, membership_level=level, url="https://example.com"
            )
            Invoice.objects.create(
                member=member, amount=13750, expiration_date=expiration
            )
        response = self.client.get(reverse("sponsor_plan", kwargs={"slug": "gold"}))
        self.assertContains(response, "Current Gold Sponsor")
        self.assertNotContains(response, "Expired Gold Sponsor")
        self.assertNotContains(response, "Current Silver Sponsor")
        self.assertContains(response, 'id="plan-sponsors-heading"')
        # The tier has sponsors, so the summary box does not invite a first one.
        self.assertContains(response, "Your annual investment")
        self.assertNotContains(response, "Be our first Gold sponsor")

    def test_empty_plan_invites_the_first_sponsor(self):
        # Nothing to fall back to either, so the invitation stands alone.
        response = self.client.get(reverse("sponsor_plan", kwargs={"slug": "bronze"}))
        self.assertContains(response, "Be our first Bronze sponsor")
        self.assertNotContains(response, 'class="plan-sponsors"')
        self.assertNotContains(response, "Meet our")

    def test_empty_plan_falls_back_to_the_next_tier_with_sponsors(self):
        member = CorporateMember.objects.create(
            display_name="Current Platinum Sponsor",
            membership_level=4,
            url="https://example.com",
        )
        Invoice.objects.create(
            member=member, amount=30000, expiration_date=date(2099, 1, 1)
        )
        # Nothing at Fellow or Diamond, so both borrow the Platinum sponsors.
        for slug in ("fellow", "diamond"):
            with self.subTest(slug=slug):
                response = self.client.get(
                    reverse("sponsor_plan", kwargs={"slug": slug})
                )
                self.assertContains(response, "Current Platinum Sponsor")
                self.assertContains(response, "Meet our Platinum sponsors")
                self.assertNotContains(response, "Meet our Diamond sponsors")
        response = self.client.get(reverse("sponsor_plan", kwargs={"slug": "fellow"}))
        self.assertContains(response, "Be our first Fellowship sponsor")

    def test_plan_inquiry_confirmation(self):
        response = self.client.get(
            reverse("sponsor_plan_sent", kwargs={"slug": "fellow"})
        )
        self.assertContains(
            response, "Thank you for your interest in Sponsored Fellow sponsorship."
        )
        self.assertContains(
            response, reverse("sponsor_plan", kwargs={"slug": "fellow"})
        )

    def test_unknown_plan_confirmation(self):
        response = self.client.get(
            reverse("sponsor_plan_sent", kwargs={"slug": "unknown"})
        )
        self.assertEqual(response.status_code, 404)

    def test_unknown_plan(self):
        response = self.client.get(reverse("sponsor_plan", kwargs={"slug": "unknown"}))
        self.assertEqual(response.status_code, 404)

    def test_prospectus(self):
        response = self.client.get(reverse("sponsor_prospectus_plans"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "How Investing in Django Makes a Difference")
        self.assertContains(response, 'id="dsf-social-media-reach"')


class TestCampaign(ReleaseMixin, TemporaryMediaRootMixin, TestCase):
    def setUp(self):
        self.index_url = reverse("fundraising:index")

    def test_corporate_member_without_logo(self):
        member = CorporateMember.objects.create(
            display_name="Test Member", membership_level=1, logo=None
        )
        Invoice.objects.create(amount=100, expiration_date=date.today(), member=member)
        response = self.client.get(self.index_url)

        self.assertContains(
            response,
            '<img src="/s/img/fundraising-heart.svg" alt="Pixelated heart logo">',
            html=True,
        )

    def test_corporate_member_with_logo(self):
        member = CorporateMember.objects.create(
            display_name="Test Member",
            membership_level=1,
            logo=ImageFileFactory("logo.png"),
        )
        Invoice.objects.create(amount=100, expiration_date=date.today(), member=member)
        response = self.client.get(self.index_url)

        self.assertContains(
            response,
            """<img
                src="/m/cache/9b/e7/9be7b86ebc112b001cad84f900bf0bf7.png"
                srcset="/m/cache/9b/e7/9be7b86ebc112b001cad84f900bf0bf7@2x.png 2x"
                width="170"
                height="170"
                loading="lazy"
                alt="Logo of company Test Member"
            >""",
            html=True,
        )

    def test_corporate_member_with_non_square_logo(self):
        logo = ImageFileFactory("wide.png", width=10)
        member = CorporateMember.objects.create(
            display_name="Test Member", membership_level=1, logo=logo
        )
        Invoice.objects.create(amount=100, expiration_date=date.today(), member=member)
        response = self.client.get(self.index_url)

        self.assertContains(
            response,
            """<img
                src="/m/cache/3a/ea/3aeaccc1f60ee53bf3317aae87c1c6a0.png"
                srcset="/m/cache/3a/ea/3aeaccc1f60ee53bf3317aae87c1c6a0@2x.png 2x"
                width="170"
                height="17"
                loading="lazy"
                alt="Logo of company Test Member"
            >""",
            html=True,
        )

    def test_corporate_member_with_svg_logo(self):
        logo = ImageFileFactory("wide.svg", width=10)
        member = CorporateMember.objects.create(
            display_name="Test Member", membership_level=1, logo=logo
        )
        Invoice.objects.create(amount=100, expiration_date=date.today(), member=member)
        response = self.client.get(self.index_url)

        self.assertContains(
            response,
            """<img
                src="/m/corporate-members/wide.svg"
                loading="lazy"
                alt="Logo of company Test Member"
            >""",
            html=True,
        )

    def test_corporate_member_with_no_thumbnail_logo_available(self):
        logo = ImageFileFactory("no_thumbnail.png", width=10)
        member = CorporateMember.objects.create(
            display_name="Test Member", membership_level=1, logo=logo
        )
        Invoice.objects.create(amount=100, expiration_date=date.today(), member=member)
        with patch("djangoproject.thumbnails.get_thumbnail", side_effect=OSError):
            response = self.client.get(self.index_url)

        self.assertContains(
            response,
            """<img
                src="/m/corporate-members/no_thumbnail.png"
                loading="lazy"
                alt="Logo of company Test Member"
            >""",
            html=True,
        )

    def test_anonymous_donor(self):
        hero = DjangoHero.objects.create(
            is_visible=True, approved=True, hero_type="individual"
        )
        donation = hero.donation_set.create(subscription_amount="5")
        donation.payment_set.create(amount="5")
        response = self.client.get(self.index_url)
        self.assertContains(response, "Anonymous Hero")

    def test_anonymous_donor_with_logo(self):
        hero = DjangoHero.objects.create(
            is_visible=True,
            approved=True,
            hero_type="individual",
            logo=ImageFileFactory("anonymous.png"),
        )
        donation = hero.donation_set.create(subscription_amount="5")
        donation.payment_set.create(amount="5")
        response = self.client.get(self.index_url)
        self.assertContains(response, "Anonymous Hero")

    def test_submitting_donation_form_invalid_amount(self):
        url = reverse("fundraising:donation-session")
        response = self.client.post(
            url,
            {
                "amount": "superbad",
                "interval": "onetime",
            },
        )
        content = json.loads(response.content.decode())
        self.assertEqual(200, response.status_code)
        self.assertFalse(content["success"])

    @patch("stripe.checkout.Session.create")
    def test_submitting_donation_form_valid(self, session_create):
        session_create.return_value = {"id": "TEST_ID"}
        with patch_captcha():
            response = self.client.post(
                reverse("fundraising:donation-session"),
                {
                    "amount": 100,
                    "interval": "onetime",
                    "captcha": "TESTING",
                },
            )
        content = json.loads(response.content.decode())
        self.assertEqual(response.status_code, 200)
        self.assertTrue(content["success"])
        self.assertEqual(content["sessionId"], "TEST_ID")

    @patch("stripe.Customer.retrieve")
    def test_cancel_donation(self, retrieve_customer):
        donor = DjangoHero.objects.create()
        donation = Donation.objects.create(
            donor=donor,
            stripe_subscription_id="12345",
            stripe_customer_id="54321",
        )
        url = reverse("fundraising:cancel-donation", kwargs={"hero": donor.id})
        response = self.client.post(url, {"donation": donation.id})
        self.assertRedirects(
            response, reverse("fundraising:manage-donations", kwargs={"hero": donor.id})
        )
        retrieve_customer.assert_called_once_with("54321", expand=["subscriptions"])
        donation = Donation.objects.get(id=donation.id)
        self.assertEqual("", donation.stripe_subscription_id)

    @patch("stripe.Customer.retrieve")
    def test_cancel_already_cancelled_donation(self, retrieve_customer):
        donor = DjangoHero.objects.create()
        donation = Donation.objects.create(donor=donor, stripe_subscription_id="")
        url = reverse("fundraising:cancel-donation", kwargs={"hero": donor.id})
        response = self.client.post(url, {"donation": donation.id})
        self.assertEqual(response.status_code, 404)
        self.assertFalse(retrieve_customer.called)


@skipUnless(
    os.environ.get("STRIPE_INTEGRATION"),
    "Set STRIPE_INTEGRATION=1 to run live Stripe integration tests "
    "(requires a valid test ``stripe_secret_key`` and network access).",
)
class TestCheckoutSessionLive(TestCase):
    """
    Real end-to-end checkout against the Stripe test (sandbox) API.

    Skipped by default so the suite stays offline and key-free. Each of the
    site's donation options is exercised with a random amount, which mirrors
    what the donation form submits. On failure the assertion shows the exact
    Stripe error the view received, making it easy to reproduce a frontend
    checkout failure.

    Run with: ``STRIPE_INTEGRATION=1 manage.py test fundraising -k Live``
    """

    def test_each_donation_option_with_random_amount(self):
        for interval in settings.PRODUCTS:
            with self.subTest(interval=interval):
                amount = random.randint(1, 100)
                with patch_captcha():
                    response = self.client.post(
                        reverse("fundraising:donation-session"),
                        {
                            "amount": amount,
                            "interval": interval,
                            "captcha": "TESTING",
                        },
                    )
                content = json.loads(response.content.decode())
                self.assertEqual(response.status_code, 200)
                if not content["success"]:
                    self.fail(
                        f"Stripe rejected the '{interval}' checkout "
                        f"(amount {amount}): {content['error']}"
                    )
                self.assertTrue(content["sessionId"])


class TestUpdateCard(ReleaseMixin, TestCase):
    def setUp(self):
        self.url = reverse("fundraising:update-card")

    @patch("stripe.Customer.modify")
    def test_update_card(self, modify_customer):
        hero = DjangoHero.objects.create(stripe_customer_id="cus_owner")
        donation = Donation.objects.create(donor=hero, stripe_customer_id="cus_owner")
        response = self.client.post(
            self.url,
            {
                "hero": hero.pk,
                "donation_id": donation.id,
                "stripe_token": "tok_test",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(json.loads(response.content.decode())["success"])
        modify_customer.assert_called_once_with("cus_owner", source="tok_test")

    @patch("stripe.Customer.modify")
    def test_update_card_of_another_hero_not_found(self, modify_customer):
        owner = DjangoHero.objects.create(stripe_customer_id="cus_owner")
        other = DjangoHero.objects.create(stripe_customer_id="cus_other")
        donation = Donation.objects.create(donor=owner, stripe_customer_id="cus_owner")
        response = self.client.post(
            self.url,
            {
                "hero": other.pk,
                "donation_id": donation.id,
                "stripe_token": "tok_attacker",
            },
        )
        self.assertEqual(response.status_code, 404)
        self.assertFalse(modify_customer.called)

    @patch("stripe.Customer.modify")
    def test_update_card_without_hero_not_found(self, modify_customer):
        hero = DjangoHero.objects.create(stripe_customer_id="cus_owner")
        donation = Donation.objects.create(donor=hero, stripe_customer_id="cus_owner")
        response = self.client.post(
            self.url,
            {"donation_id": donation.id, "stripe_token": "tok_attacker"},
        )
        self.assertEqual(response.status_code, 404)
        self.assertFalse(modify_customer.called)

    @patch("stripe.Customer.modify")
    def test_update_card_without_donation_id_not_found(self, modify_customer):
        hero = DjangoHero.objects.create(stripe_customer_id="cus_owner")
        Donation.objects.create(donor=hero, stripe_customer_id="cus_owner")
        response = self.client.post(
            self.url,
            {"hero": hero.pk, "stripe_token": "tok_test"},
        )
        self.assertEqual(response.status_code, 404)
        self.assertFalse(modify_customer.called)

    @patch("stripe.Customer.modify")
    def test_update_card_without_stripe_token_not_found(self, modify_customer):
        # A missing token is rejected before any hero/donation lookup, so the
        # response is a 404 even when hero and donation_id are bogus.
        response = self.client.post(
            self.url,
            {"hero": "nope", "donation_id": "nope"},
        )
        self.assertEqual(response.status_code, 404)
        self.assertFalse(modify_customer.called)


class TestThankYou(ReleaseMixin, TestCase):
    def setUp(self):
        self.url = reverse("fundraising:thank-you")

    def test_template(self):
        response = self.client.get(self.url)
        self.assertTemplateUsed(response, "fundraising/thank-you.html")


class TestManageDonations(ReleaseMixin, TestCase):
    past_donations_header = "<h2>Your past donations</h2>"

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.hero = DjangoHero.objects.create()
        cls.donation1 = cls.hero.donation_set.create(
            interval="onetime",
            subscription_amount=5,
        )
        cls.payment1 = cls.donation1.payment_set.create(
            amount="5",
            stripe_charge_id="c1",
            date=datetime(2023, 1, 1),
        )
        cls.donation2 = cls.hero.donation_set.create(
            interval="yearly",
            subscription_amount=10,
        )
        cls.payment2 = cls.donation2.payment_set.create(
            amount="10",
            stripe_charge_id="c2",
            date=datetime(2024, 1, 1),
        )
        cls.url = reverse("fundraising:manage-donations", kwargs={"hero": cls.hero.id})

    @staticmethod
    def _format_donation_date(value):
        return date_filter(value, "DATETIME_FORMAT")

    def test_past_donations(self):
        response = self.client.get(self.url)
        self.assertCountEqual(
            response.context["past_payments"], [self.payment1, self.payment2]
        )
        self.assertContains(response, self.past_donations_header)
        self.assertContains(
            response,
            "<li>$10.00 on %s (Yearly donation)</li>"
            % self._format_donation_date(self.payment1.date),
            html=True,
        )
        self.assertContains(
            response,
            "$5.00 on %s (One-time donation)"
            % self._format_donation_date(self.payment2.date),
            html=True,
        )

    def test_no_past_donations(self):
        hero = DjangoHero.objects.create()
        url = reverse("fundraising:manage-donations", kwargs={"hero": hero.id})
        response = self.client.get(url)
        self.assertNotContains(response, self.past_donations_header)

    def test_past_donations_sorted(self):
        url = reverse("fundraising:manage-donations", kwargs={"hero": self.hero.id})
        response = self.client.get(url)
        self.assertQuerySetEqual(
            response.context["past_payments"],
            ["c2", "c1"],
            transform=attrgetter("stripe_charge_id"),
        )


def _stripe_signature_header(data):
    """
    Compute the `stripe-signature` header for the given data dict.
    """
    timestamp = int(datetime.now().timestamp())
    payload = f"{timestamp}.{json.dumps(data)}"
    signature = stripe.WebhookSignature._compute_signature(
        payload, settings.STRIPE_ENDPOINT_SECRET
    )
    return f"t={timestamp},v1={signature}"


class WebhookTestMixin:
    def stripe_data(self, filename):
        file_path = settings.BASE_DIR / f"fundraising/test_data/{filename}.json"
        with file_path.open() as f:
            return json.load(f)

    def post_event(self, data):
        return self.client.post(
            reverse("fundraising:receive-webhook"),
            data=json.dumps(data),
            content_type="application/json",
            headers={
                "stripe-signature": _stripe_signature_header(data),
            },
        )


class TestWebhooks(WebhookTestMixin, ReleaseMixin, TestCase):
    def setUp(self):
        self.hero = DjangoHero.objects.create(email="hero@djangoproject.com")
        self.donation = Donation.objects.create(
            donor=self.hero,
            interval="monthly",
            stripe_customer_id="cus_3MXPY5pvYMWTBf",
            stripe_subscription_id="sub_3MXPaZGXvVZSrS",
        )

    def test_record_payment(self):
        response = self.post_event(self.stripe_data("invoice_succeeded"))
        self.assertEqual(response.status_code, 201)
        self.assertEqual(self.donation.payment_set.count(), 1)
        payment = self.donation.payment_set.first()
        self.assertEqual(payment.amount, 10)

    def test_subscription_cancelled(self):
        self.post_event(self.stripe_data("subscription_cancelled"))
        donation = Donation.objects.get(id=self.donation.id)
        self.assertEqual(donation.stripe_subscription_id, "")
        self.assertEqual(len(mail.outbox), 1)
        expected_url = django_hosts_reverse("fundraising:index")
        self.assertTrue(expected_url in mail.outbox[0].body)

    def test_payment_failed(self):
        self.post_event(self.stripe_data("payment_failed"))
        self.assertEqual(len(mail.outbox), 1)
        expected_url = django_hosts_reverse(
            "fundraising:manage-donations", kwargs={"hero": self.hero.id}
        )
        self.assertTrue(expected_url in mail.outbox[0].body)

    def test_empty_object(self):
        response = self.post_event(self.stripe_data("empty_payment"))
        self.assertEqual(response.status_code, 422)

    def test_zero_invoice_amount(self):
        """Zero payment amounts don't need to be created."""
        response = self.post_event(self.stripe_data("zero_invoice_amount"))
        self.assertEqual(response.status_code, 201)
        self.assertEqual(self.donation.payment_set.count(), 0)

    def test_missing_signature_header(self):
        response = self.client.post(
            reverse("fundraising:receive-webhook"),
            data=json.dumps({}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 422)

    def test_invalid_json(self):
        response = self.client.post(
            reverse("fundraising:receive-webhook"),
            data="<invalid>",
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 422)

    def test_invalid_signature(self):
        response = self.client.post(
            reverse("fundraising:receive-webhook"),
            data=json.dumps({}),
            content_type="application/json",
            headers={"stripe-signature": "<invalid>"},
        )
        self.assertEqual(response.status_code, 422)

    def test_unknown_event_type(self):
        data = self.stripe_data("zero_invoice_amount")
        data["type"] = "unknown"
        response = self.post_event(data)
        self.assertEqual(response.status_code, 422)

    def test_record_payment_already_recorded(self):
        """A retried invoice webhook doesn't record the payment twice."""
        data = self.stripe_data("invoice_succeeded")
        self.post_event(data)
        response = self.post_event(data)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.donation.payment_set.count(), 1)

    def test_record_payment_unknown_subscription(self):
        data = self.stripe_data("invoice_succeeded")
        data["data"]["object"]["subscription"] = "sub_unknown"
        response = self.post_event(data)
        self.assertEqual(response.status_code, 404)
        self.assertEqual(Payment.objects.count(), 0)


@patch("stripe.PaymentIntent.retrieve")
@patch("stripe.Subscription.retrieve")
@patch("stripe.Customer.retrieve")
class TestCheckoutSessionCompletedWebhook(WebhookTestMixin, ReleaseMixin, TestCase):
    """
    Tests for the checkout.session.completed webhook, which records a new
    donation once the donor completes the Stripe Checkout page.
    """

    def mock_stripe(
        self,
        retrieve_customer,
        retrieve_subscription,
        retrieve_payment_intent,
        customer_id,
        interval="month",
        interval_count=1,
    ):
        retrieve_customer.return_value = stripe.Customer.construct_from(
            {"id": customer_id, "email": "new-hero@djangoproject.com"}, "sk_test"
        )
        retrieve_subscription.return_value = stripe.Subscription.construct_from(
            {
                "id": "sub_1QfQclCpcd8gLsYQrecurring",
                "items": {
                    "object": "list",
                    "data": [
                        {
                            "price": {
                                "recurring": {
                                    "interval": interval,
                                    "interval_count": interval_count,
                                }
                            }
                        }
                    ],
                },
            },
            "sk_test",
        )
        retrieve_payment_intent.return_value = stripe.PaymentIntent.construct_from(
            {"id": "pi_3QfQbkCpcd8gLsYQ0oneTime", "latest_charge": "ch_oneTime"},
            "sk_test",
        )

    def test_one_time_donation(self, *mocks):
        self.mock_stripe(*mocks, customer_id="cus_RYnewDonor0001")
        response = self.post_event(
            self.stripe_data("checkout_session_completed_payment")
        )
        self.assertEqual(response.status_code, 204)
        hero = DjangoHero.objects.get(stripe_customer_id="cus_RYnewDonor0001")
        self.assertEqual(hero.email, "new-hero@djangoproject.com")
        donation = hero.donation_set.get()
        self.assertEqual(donation.interval, "onetime")
        self.assertEqual(donation.subscription_amount, decimal.Decimal("50.00"))
        self.assertEqual(donation.receipt_email, "new-hero@djangoproject.com")
        self.assertEqual(donation.stripe_subscription_id, "")
        payment = donation.payment_set.get()
        self.assertEqual(payment.amount, decimal.Decimal("50.00"))
        self.assertEqual(payment.stripe_charge_id, "ch_oneTime")
        retrieve_customer, retrieve_subscription, retrieve_payment_intent = mocks
        retrieve_subscription.assert_not_called()
        retrieve_payment_intent.assert_called_once_with("pi_3QfQbkCpcd8gLsYQ0oneTime")
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["new-hero@djangoproject.com"])

    def test_recurring_donation(self, *mocks):
        for interval, interval_count, expected in [
            ("month", 1, "monthly"),
            ("month", 3, "quarterly"),
            ("year", 1, "yearly"),
        ]:
            with self.subTest(interval=interval, interval_count=interval_count):
                Donation.objects.filter(
                    stripe_customer_id="cus_RYnewDonor0002"
                ).delete()
                mail.outbox = []
                self.mock_stripe(
                    *mocks,
                    customer_id="cus_RYnewDonor0002",
                    interval=interval,
                    interval_count=interval_count,
                )
                response = self.post_event(
                    self.stripe_data("checkout_session_completed_subscription")
                )
                self.assertEqual(response.status_code, 204)
                donation = Donation.objects.get(stripe_customer_id="cus_RYnewDonor0002")
                self.assertEqual(donation.interval, expected)
                self.assertEqual(donation.subscription_amount, decimal.Decimal("25.00"))
                self.assertEqual(
                    donation.stripe_subscription_id, "sub_1QfQclCpcd8gLsYQrecurring"
                )
                # The payment is recorded by the invoice.payment_succeeded webhook.
                self.assertEqual(donation.payment_set.count(), 0)
                self.assertEqual(len(mail.outbox), 1)
        retrieve_payment_intent = mocks[2]
        retrieve_payment_intent.assert_not_called()

    def test_existing_hero(self, *mocks):
        """A returning donor's DjangoHero is reused, not duplicated."""
        self.mock_stripe(*mocks, customer_id="cus_RYnewDonor0001")
        hero = DjangoHero.objects.create(
            email="hero-before@djangoproject.com",
            stripe_customer_id="cus_RYnewDonor0001",
        )
        response = self.post_event(
            self.stripe_data("checkout_session_completed_payment")
        )
        self.assertEqual(response.status_code, 204)
        self.assertEqual(
            DjangoHero.objects.filter(stripe_customer_id="cus_RYnewDonor0001").count(),
            1,
        )
        self.assertEqual(hero.donation_set.count(), 1)
