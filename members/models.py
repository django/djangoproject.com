from collections import defaultdict
from enum import StrEnum

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core import signing
from django.core.mail import send_mail
from django.db import models, transaction
from django.db.models import Count, Index, OuterRef, QuerySet, Subquery
from django.db.models.functions import Upper
from django.db.models.signals import post_save
from django.dispatch import receiver
from django.template.loader import render_to_string
from django.utils.safestring import mark_safe
from django.utils.timezone import now as timezone_now
from django.utils.translation import gettext_lazy as _
from django.views.generic.dates import timezone_today
from django_hosts import reverse
from sorl.thumbnail import ImageField

from djangoproject.thumbnails import LogoThumbnailMixin
from users.models import UserProxy

User = get_user_model()


BRONZE_MEMBERSHIP = 1
SILVER_MEMBERSHIP = 2
GOLD_MEMBERSHIP = 3
PLATINUM_MEMBERSHIP = 4
DIAMOND_MEMBERSHIP = 5
SPONSORED_FELLOW_MEMBERSHIP = 6

CORPORATE_MEMBERSHIP_AMOUNTS = {
    "sponsored_fellow": 200000,
    "diamond": 100000,
    "platinum": 30000,
    "gold": 13750,
    "silver": 5500,
    "bronze": 2200,
}

MEMBERSHIP_LEVELS = (
    (BRONZE_MEMBERSHIP, _("Bronze")),
    (SILVER_MEMBERSHIP, _("Silver")),
    (GOLD_MEMBERSHIP, _("Gold")),
    (PLATINUM_MEMBERSHIP, _("Platinum")),
    (DIAMOND_MEMBERSHIP, _("Diamond")),
    (SPONSORED_FELLOW_MEMBERSHIP, _("Sponsored Fellow")),
)

MEMBERSHIP_TO_KEY = {k: v.lower().replace(" ", "_") for k, v in MEMBERSHIP_LEVELS}


class IndividualMemberAccountInviteSendMailStatus(StrEnum):
    SENT = "SENT"
    FAILED = "FAILED"
    SKIPPED = "SKIPPED"


class IndividualMemberQuerySet(QuerySet):
    def annotate_upper_email(self):
        return self.annotate(upper_email=Upper("email"))

    def annotate_case_insensitive_email_match_count(self):
        return self.annotate(
            case_insensitive_email_match_count=Subquery(
                IndividualMember.objects.annotate_upper_email()
                .filter(upper_email=OuterRef("upper_email"))
                .values("upper_email")
                .annotate(case_insensitive_email_match_count=Count("id"))
                .values("case_insensitive_email_match_count")[:1]
            ),
        )

    def exclude_case_insensitive_duplicate_emails(self):
        return (
            self.annotate_upper_email()
            .annotate_case_insensitive_email_match_count()
            .filter(case_insensitive_email_match_count=1)
        )


class IndividualMember(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
    )
    name = models.CharField(max_length=250)
    email = models.EmailField(unique=True)
    member_since = models.DateField(default=timezone_today)
    member_until = models.DateField(null=True, blank=True, db_index=True)
    reason_for_leaving = models.TextField(
        blank=True,
        help_text=mark_safe(
            _(
                "⚠️ This reason is publicly displayed on the website. "
                "<strong>Do not include confidential details.</strong>"
            )
        ),
    )
    account_invite_mail_sent_at = models.DateTimeField(
        blank=True,
        null=True,
        db_index=True,
    )

    objects = IndividualMemberQuerySet.as_manager()

    class Meta:
        ordering = ["name"]
        indexes = [
            Index(Upper("email"), name="ind_member_upper_email_idx"),
        ]
        permissions = [
            (
                "send_account_invite_mail",
                _("Can send account invite mail to an individual member"),
            ),
        ]

    @classmethod
    def match_and_set_users_by_case_insensitive_unique_email(cls):
        updated_count = 0
        queryset = (
            cls.objects.filter(user_id__isnull=True)
            .exclude_case_insensitive_duplicate_emails()
            .annotate_upper_email()
        )
        # Wait for other active transactions to prevent race conditions.
        queryset = queryset.select_for_update(nowait=False)
        users_queryset = (
            UserProxy.objects.exclude_case_insensitive_duplicate_emails()
            .annotate_upper_email()
            .filter(
                upper_email__in=queryset.values_list("upper_email", flat=True),
            )
        )
        for user in users_queryset.iterator():
            with transaction.atomic():
                updated_count += cls.objects.filter(email__iexact=user.email).update(
                    user=user
                )
        return updated_count

    @classmethod
    def send_account_invite_mails_bulk(cls, queryset, select_for_update_nowait=False):
        results = {}
        # Wait for other active transactions to prevent race conditions.
        # Raises a `django.db.DatabaseError` if `nowait` is `True` and the lock
        # cannot be obtained.
        queryset = queryset.select_for_update(nowait=select_for_update_nowait)
        for individual_member in queryset.iterator():
            status = individual_member.send_account_invite_mail()
            if status not in results:
                results[status] = 1
            else:
                results[status] += 1
        return results

    def __str__(self):
        return self.name

    @property
    def is_active(self):
        return self.member_until is None

    def send_account_invite_mail(self):
        if self.user_id or self.account_invite_mail_sent_at:
            return IndividualMemberAccountInviteSendMailStatus.SKIPPED
        mail_subject = "Django Individual Membership - Account Setup"
        mail_content = render_to_string(
            "members/email/account_invite.txt",
            {
                "name": self.name,
            },
        )
        # Prevent concurrent duplicate sends on a best-effort basis;
        # `select_for_update` at the call site prevents race conditions,
        # and this savepoint supports isolating failures from the outer
        # transaction. Delivery is still at-least-once; if `send_mail` succeeds
        # but saving the timestamp fails, a retry may send the email again.
        # This relatively small risk is acceptable for this non-critical
        # operation. DSF data consistency takes priority.
        with transaction.atomic():
            sent = send_mail(
                mail_subject,
                mail_content,
                settings.INDIVIDUAL_MEMBER_ACCOUNT_INVITE_DEFAULT_FROM_EMAIL,
                [self.email],
            )
            if sent:
                self.account_invite_mail_sent_at = timezone_now()
                self.save()
                return IndividualMemberAccountInviteSendMailStatus.SENT
        return IndividualMemberAccountInviteSendMailStatus.FAILED  # pragma: no cover


class Team(models.Model):
    name = models.CharField(max_length=250)
    slug = models.SlugField()
    description = models.TextField(help_text=_("HTML, without surrounding <p> tags."))
    members = models.ManyToManyField(IndividualMember)

    def __str__(self):
        return self.name


class CorporateMemberManager(models.Manager):
    def for_public_display(self):
        objs = (
            self.get_queryset()
            .filter(
                invoice__expiration_date__gte=timezone_today(),
            )
            .annotate(donated_amount=models.Sum("invoice__amount"))
        )
        return objs.order_by("-donated_amount", "display_name")

    def by_membership_level(self):
        members_by_type = defaultdict(list)
        members = self.for_public_display()
        for member in members:
            key = MEMBERSHIP_TO_KEY[member.membership_level]
            members_by_type[key].append(member)
        return members_by_type


class CorporateMember(LogoThumbnailMixin, models.Model):
    display_name = models.CharField(max_length=250)
    billing_name = models.CharField(
        max_length=250,
        blank=True,
        help_text=_("If different from display name."),
    )
    logo = ImageField(upload_to="corporate-members", null=True, blank=True)
    description = models.TextField(blank=True)
    url = models.URLField(verbose_name="URL")
    contact_name = models.CharField(max_length=250)
    contact_email = models.EmailField()
    billing_email = models.EmailField(
        blank=True,
        help_text=_("If different from contact email."),
    )
    membership_level = models.IntegerField(choices=MEMBERSHIP_LEVELS)
    address = models.TextField(blank=True)
    django_usage = models.TextField(blank=True, help_text=_("Not displayed publicly."))
    notes = models.TextField(blank=True, help_text=_("Not displayed publicly."))
    inactive = models.BooleanField(default=False, help_text=_("No longer renewing."))

    objects = CorporateMemberManager()

    class Meta:
        ordering = ["display_name"]

    def __str__(self):
        return self.display_name

    def _is_invoiced(self):
        invoices = self.invoice_set.all()
        return bool(invoices) and all(
            invoice.sent_date is not None for invoice in invoices
        )

    _is_invoiced.boolean = True
    is_invoiced = property(_is_invoiced)

    def _is_paid(self):
        invoices = self.invoice_set.all()
        return bool(invoices) and all(
            invoice.paid_date is not None for invoice in invoices
        )

    _is_paid.boolean = True
    is_paid = property(_is_paid)

    def get_expiry_date(self):
        expiry_date = None
        for invoice in self.invoice_set.all():
            if expiry_date is None:
                expiry_date = invoice.expiration_date
            elif invoice.expiration_date and invoice.expiration_date > expiry_date:
                expiry_date = invoice.expiration_date
        return expiry_date

    def get_renewal_link(self):
        return reverse(
            "members:corporate-members-renew", kwargs={"token": signing.dumps(self.pk)}
        )


@receiver(post_save, sender=CorporateMember)
def create_thumbnail_on_save(sender, **kwargs):
    return kwargs["instance"].thumbnail


class Invoice(models.Model):
    sent_date = models.DateField(blank=True, null=True)
    amount = models.IntegerField(help_text=_("In integer dollars"))
    paid_date = models.DateField(blank=True, null=True)
    expiration_date = models.DateField(blank=True, null=True)
    member = models.ForeignKey(CorporateMember, on_delete=models.CASCADE)
