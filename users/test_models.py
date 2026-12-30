from django.test import TestCase

from users.models import UserProxy


class UserProxyTests(TestCase):
    def test_exclude_case_insensitive_duplicate_emails(self):
        user_1 = UserProxy.objects.create(
            username="user_1",
            email="user1@example.com",
        )
        user_2 = UserProxy.objects.create(
            username="user_2",
            email="user2@example.com",
        )
        user_2_duplicate_1 = UserProxy.objects.create(
            username="user_2_duplicate_1",
            email="User2@example.com",
        )
        user_3 = UserProxy.objects.create(
            username="user_3",
            email="user3@example.com",
        )
        user_3_duplicate_1 = UserProxy.objects.create(
            username="user_3_duplicate_1",
            email="User3@example.com",
        )
        user_3_duplicate_2 = UserProxy.objects.create(
            username="user_3_duplicate_2",
            email="user3@Example.com",
        )
        user_4 = UserProxy.objects.create(
            username="user_4",
            email="user4@example.com",
        )

        users_count = UserProxy.objects.count()
        self.assertEqual(users_count, 7)
        users_with_case_insensitively_unique_emails_queryset = (
            UserProxy.objects.exclude_case_insensitive_duplicate_emails()
        )
        users_with_case_insensitively_unique_emails_count = (
            users_with_case_insensitively_unique_emails_queryset.count()
        )
        self.assertEqual(users_with_case_insensitively_unique_emails_count, 2)
        case_insensitively_unique_emails = list(
            users_with_case_insensitively_unique_emails_queryset.values_list(
                "email",
                flat=True,
            ),
        )
        self.assertIn(user_1.email, case_insensitively_unique_emails)
        self.assertNotIn(user_2.email, case_insensitively_unique_emails)
        self.assertNotIn(user_2_duplicate_1.email, case_insensitively_unique_emails)
        self.assertNotIn(user_3.email, case_insensitively_unique_emails)
        self.assertNotIn(user_3_duplicate_1.email, case_insensitively_unique_emails)
        self.assertNotIn(user_3_duplicate_2.email, case_insensitively_unique_emails)
        self.assertIn(user_4.email, case_insensitively_unique_emails)
