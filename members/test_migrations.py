from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase

from .models import IndividualMember

User = get_user_model()


class IndividualMemberTests(TestCase):
    # Once the related changes are deployed and the database has been
    # migrated, we might consider removing these tests. If you remove this
    # TestCase, please remember to mark the corresponding migration code so that
    # it's excluded from the coverage rates (pragma: no cover).

    def test_migration_members_0012_link_individual_members_to_users_by_case_insensitive_unique_email(
        self,
    ):
        stdout = StringIO()
        stderr = StringIO()

        call_command(
            "migrate",
            "members",
            "0011",
            no_input=True,
            stdout=stdout,
            stderr=stderr,
        )

        members_count = 4
        user_pk_to_member_email_mapping = {}
        for i in range(members_count):
            username = f"user{i}"
            user_email = f"{username}@example.com"
            member_email = f"{username.title()}@Example.com"
            user = User.objects.create_user(
                username=username,
                email=user_email,
                password="password",
            )
            user_pk_to_member_email_mapping[user.pk] = member_email
            IndividualMember.objects.create(
                name=f"User {i}",
                email=member_email,
            )
        self.assertEqual(
            IndividualMember.objects.filter(
                user_id__isnull=True,
                email__in=user_pk_to_member_email_mapping.values(),
            ).count(),
            members_count,
        )

        call_command(
            "migrate",
            "members",
            "0012",
            no_input=True,
            stdout=stdout,
            stderr=stderr,
        )

        individual_member_queryset = IndividualMember.objects.filter(
            user_id__in=user_pk_to_member_email_mapping.keys(),
        )
        self.assertEqual(
            individual_member_queryset.count(),
            members_count,
        )
        for individual_member in individual_member_queryset.iterator():
            self.assertEqual(
                individual_member.email,
                user_pk_to_member_email_mapping[individual_member.user_id],
            )

    def test_migration_members_0012_link_individual_members_to_users_by_case_insensitive_unique_email_filters_out_duplicates(
        self,
    ):
        stdout = StringIO()
        stderr = StringIO()

        call_command(
            "migrate",
            "members",
            "0011",
            no_input=True,
            stdout=stdout,
            stderr=stderr,
        )

        # Case-insensitively duplicate user emails must be filtered out.
        user_1 = User.objects.create_user(
            username="user_1",
            email="user1@example.com",
        )
        User.objects.create_user(
            username="user_1_duplicate_1",
            email=user_1.email.title(),
        )
        individual_member_1 = IndividualMember.objects.create(
            name=f"Individual Member 1",
            email=user_1.email,
        )
        # Case-insensitively duplicate individual member emails must be filtered out.
        user_2 = User.objects.create_user(
            username="user2",
            email="user2@example.com",
        )
        individual_member_2 = IndividualMember.objects.create(
            name=f"Individual Member 2",
            email=user_2.email,
        )
        individual_member_2_duplicate_1 = IndividualMember.objects.create(
            name=f"Individual Member 2 - Duplicate 1",
            email=user_2.email.title(),
        )

        call_command(
            "migrate",
            "members",
            "0012",
            no_input=True,
            stdout=stdout,
            stderr=stderr,
        )

        individual_member_pks = [
            individual_member_1.pk,
            individual_member_2.pk,
            individual_member_2_duplicate_1.pk,
        ]

        self.assertEqual(
            IndividualMember.objects.filter(
                pk__in=individual_member_pks,
                user_id__isnull=True,
            ).count(),
            len(individual_member_pks),
        )
