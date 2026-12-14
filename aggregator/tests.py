import datetime
from email.utils import parsedate_to_datetime
from operator import attrgetter
from xml.etree import ElementTree

import requests_mock
from django.conf import settings
from django.contrib.auth.models import Group, User
from django.core import mail
from django.core.management import call_command
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from django_push.subscriber.models import Subscription

from docs.models import DocumentRelease
from releases.models import Release

from . import feeds, models
from .forms import FeedModelForm


class AggregatorTests(TestCase):
    @requests_mock.mock()
    def setUp(self, mocker):
        mocker.register_uri("POST", settings.PUSH_HUB, status_code=202)
        # document release necessary to fetch main page
        release, _ = Release.objects.get_or_create(
            version="1.4",
        )
        DocumentRelease.objects.update_or_create(
            release=release,
            lang=settings.DEFAULT_LANGUAGE_CODE,
            defaults={"is_default": True},
        )

        # Set up users who will get emailed
        g, _ = Group.objects.get_or_create(
            name=settings.FEED_APPROVERS_GROUP_NAME,
        )
        self.user, _ = User.objects.get_or_create(
            username="Mr. Potato",
            email="mr@potato.com",
        )
        self.user.groups.add(g)

        self.feed_type, _ = models.FeedType.objects.get_or_create(
            name="Test Feed Type",
            slug="test-feed-type",
            can_self_add=True,
        )

        self.approved_feed, _ = models.Feed.objects.get_or_create(
            title="Approved",
            feed_url="foo.com/rss/",
            public_url="foo.com/",
            approval_status=models.APPROVED_FEED,
            feed_type=self.feed_type,
        )
        self.approved_feed_long_url, _ = models.Feed.objects.get_or_create(
            title="Approved long URL",
            feed_url="www.reddit.com/rss/",
            public_url="https://www.reddit.com/r/django/?param=" + "x" * 511,
            approval_status=models.APPROVED_FEED,
            feed_type=self.feed_type,
        )
        self.denied_feed, _ = models.Feed.objects.get_or_create(
            title="Denied",
            feed_url="bar.com/rss/",
            public_url="bar.com/",
            approval_status=models.DENIED_FEED,
            feed_type=self.feed_type,
        )
        self.pending_feed, _ = models.Feed.objects.get_or_create(
            title="Pending",
            feed_url="baz.com/rss/",
            public_url="baz.com/",
            approval_status=models.PENDING_FEED,
            feed_type=self.feed_type,
        )

        for feed in [
            self.approved_feed,
            self.approved_feed_long_url,
            self.denied_feed,
            self.pending_feed,
        ]:
            models.FeedItem.objects.get_or_create(
                feed=feed,
                title="%s Item" % feed.title,
                link=feed.public_url,
                date_modified=datetime.datetime.now(),
                guid=feed.title,
            )

    def test_community_index_number_of_queries(self):
        """Intended to prevent an n+1 issue on the community index view"""
        url = reverse("community-index")
        with self.assertNumQueries(9):
            self.client.get(url)

    def test_empty_feed_type_not_rendered(self):
        empty_type = models.FeedType.objects.create(name="Empty", slug="empty")
        models.Feed.objects.create(
            title="Empty blog",
            feed_url="empty.com/rss/",
            public_url="empty.com/",
            approval_status=models.APPROVED_FEED,
            feed_type=empty_type,
        )
        response = self.client.get(reverse("community-index"))
        self.assertNotContains(response, "Empty")

    def test_feed_list_only_approved_and_active(self):
        url = reverse(
            "community-feed-list", kwargs={"feed_type_slug": self.feed_type.slug}
        )
        response = self.client.get(url)
        for item in response.context["object_list"]:
            self.assertEqual(models.APPROVED_FEED, item.feed.approval_status)

    def test_feed_list_number_of_queries(self):
        url = reverse(
            "community-feed-list", kwargs={"feed_type_slug": self.feed_type.slug}
        )
        with self.assertNumQueries(9):
            self.client.get(url)

    def test_management_command_sends_no_email_with_no_pending_feeds(self):
        self.pending_feed.delete()
        call_command("send_pending_approval_email", verbosity=0)
        self.assertEqual(0, len(mail.outbox))

    def test_management_command_sends_email_with_pending_feeds(self):
        call_command("send_pending_approval_email", verbosity=0)

        self.assertEqual(1, len(mail.outbox))
        self.assertEqual(mail.outbox[0].to, [self.user.email])

    def test_feeditem_approved(self):
        self.assertQuerySetEqual(
            models.FeedItem.objects.approved(),
            ["Approved long URL Item", "Approved Item"],
            transform=attrgetter("title"),
        )

    def test_community_feed_has_only_approved(self):
        feed = feeds.CommunityAggregatorFeed()
        self.assertQuerySetEqual(
            feed.items(self.feed_type),
            ["Approved long URL Item", "Approved Item"],
            transform=attrgetter("title"),
        )

    def test_feedtype_items_has_only_approved(self):
        self.assertQuerySetEqual(
            self.feed_type.items(),
            ["Approved long URL Item", "Approved Item"],
            transform=attrgetter("title"),
        )

    def test_logged_in_user_can_delete_own_feed(self):
        user = User.objects.create_user(
            username="deleter",
            password="pass123",
        )

        feed = models.Feed.objects.create(
            title="My Feed",
            feed_url="https://example.com/rss/",
            public_url="https://example.com/",
            approval_status=models.PENDING_FEED,
            feed_type=self.feed_type,
            owner=user,
        )

        self.client.login(username="deleter", password="pass123")

        response = self.client.post(reverse("community-delete-feed", args=[feed.id]))

        self.assertEqual(response.status_code, 302)
        self.assertFalse(models.Feed.objects.filter(id=feed.id).exists())


ATOM_FEED = """<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <title>Example blog</title>
  <entry>
    <title>Updated in UTC</title>
    <id>https://example.com/utc/</id>
    <link href="https://example.com/utc/"/>
    <updated>2014-09-28T21:53:00Z</updated>
  </entry>
  <entry>
    <title>Published in Paris</title>
    <id>https://example.com/paris/</id>
    <link href="https://example.com/paris/"/>
    <published>2025-07-01T10:00:00+02:00</published>
  </entry>
</feed>
"""


WINTER_ATOM_FEED = """<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <title>Example blog</title>
  <entry>
    <title>Updated in UTC in winter</title>
    <id>https://example.com/utc-winter/</id>
    <link href="https://example.com/utc-winter/"/>
    <updated>2025-01-15T21:53:00Z</updated>
  </entry>
  <entry>
    <title>Published in Paris in winter</title>
    <id>https://example.com/paris-winter/</id>
    <link href="https://example.com/paris-winter/"/>
    <published>2025-01-15T10:00:00+01:00</published>
  </entry>
</feed>
"""


class FeedItemDateTests(TestCase):
    def setUp(self):
        feed = models.Feed.objects.create(
            title="Example blog",
            feed_url="https://example.com/feed/",
            public_url="https://example.com/",
            approval_status=models.APPROVED_FEED,
            feed_type=models.FeedType.objects.create(name="Blogs", slug="blogs"),
        )
        self.subscription, _ = Subscription.objects.update_or_create(
            hub=settings.PUSH_HUB, topic=feed.feed_url, defaults={"secret": ""}
        )

    def get_pub_dates(self, atom_feed):
        self.client.post(
            reverse("subscriber_callback", args=[self.subscription.pk]),
            atom_feed,
            content_type="application/atom+xml",
        )
        response = self.client.get(reverse("aggregator-firehose-feed"))
        return {
            item.findtext("guid"): parsedate_to_datetime(item.findtext("pubDate"))
            for item in ElementTree.fromstring(response.content).iter("item")
        }

    def test_feed_pubdate_matches_source_entry_time(self):
        # Summer dates: America/Chicago is on daylight saving time (UTC-5).
        self.assertEqual(
            self.get_pub_dates(ATOM_FEED),
            {
                "https://example.com/utc/": datetime.datetime(
                    2014, 9, 28, 21, 53, tzinfo=datetime.UTC
                ),
                "https://example.com/paris/": datetime.datetime(
                    2025, 7, 1, 8, 0, tzinfo=datetime.UTC
                ),
            },
        )

    def test_feed_pubdate_matches_source_entry_time_in_winter(self):
        # Winter dates: America/Chicago is on standard time (UTC-6).
        self.assertEqual(
            self.get_pub_dates(WINTER_ATOM_FEED),
            {
                "https://example.com/utc-winter/": datetime.datetime(
                    2025, 1, 15, 21, 53, tzinfo=datetime.UTC
                ),
                "https://example.com/paris-winter/": datetime.datetime(
                    2025, 1, 15, 9, 0, tzinfo=datetime.UTC
                ),
            },
        )


class TestForms(SimpleTestCase):
    def test_rejects_stackoverflow_questions(self):
        form = FeedModelForm(
            {
                "title": "Asynchronous processing of file upload in Django",
                "feed_url": "http://stackoverflow.com/questions/11752148/",
                "public_url": "http://stackoverflow.com/questions/11752148/",
            }
        )
        self.assertEqual(
            form.errors,
            {
                "feed_url": [
                    "Stack Overflow questions tagged with 'django' will appear "
                    "here automatically."
                ]
            },
        )
