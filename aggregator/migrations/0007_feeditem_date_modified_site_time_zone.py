import datetime
import zoneinfo

from django.conf import settings
from django.db import migrations

BATCH_SIZE = 1000


def shift_feed_dates(apps, convert):
    """
    Convert date_modified with convert() for items whose date came from the
    feed. Those dates are whole seconds. Items without a feed date used
    datetime.now(), which has microseconds and is already in the site's time
    zone, so they're left alone.
    """
    FeedItem = apps.get_model("aggregator", "FeedItem")
    items = []
    for item in FeedItem.objects.only("pk", "date_modified").iterator(
        chunk_size=BATCH_SIZE
    ):
        if item.date_modified.microsecond == 0:
            item.date_modified = convert(item.date_modified)
            items.append(item)
    FeedItem.objects.bulk_update(items, ["date_modified"], batch_size=BATCH_SIZE)


def utc_to_site_time(apps, schema_editor):
    site_tz = zoneinfo.ZoneInfo(settings.TIME_ZONE)
    shift_feed_dates(
        apps,
        lambda value: (
            value.replace(tzinfo=datetime.UTC).astimezone(site_tz).replace(tzinfo=None)
        ),
    )


def site_time_to_utc(apps, schema_editor):
    site_tz = zoneinfo.ZoneInfo(settings.TIME_ZONE)
    shift_feed_dates(
        apps,
        lambda value: (
            value.replace(tzinfo=site_tz).astimezone(datetime.UTC).replace(tzinfo=None)
        ),
    )


class Migration(migrations.Migration):
    dependencies = [
        ("aggregator", "0006_localdjangocommunity_plural"),
    ]

    operations = [
        migrations.RunPython(utc_to_site_time, site_time_to_utc, elidable=True),
    ]
