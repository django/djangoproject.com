from django.contrib.auth.models import User, UserManager
from django.db.models import Count, OuterRef, QuerySet, Subquery
from django.db.models.functions import Upper


class UserProxyQuerySet(QuerySet):
    def annotate_upper_email(self):
        return self.annotate(upper_email=Upper("email"))

    def annotate_case_insensitive_email_match_count(self):
        return self.annotate(
            case_insensitive_email_match_count=Subquery(
                UserProxy.objects.annotate_upper_email()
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


class UserProxyManager(UserManager.from_queryset(UserProxyQuerySet)):
    pass


class UserProxy(User):

    objects = UserProxyManager()

    class Meta:
        proxy = True
