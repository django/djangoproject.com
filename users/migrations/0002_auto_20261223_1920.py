from django.db import migrations


class Migration(migrations.Migration):

    atomic = False

    dependencies = [
        ("auth", "0012_alter_user_first_name_max_length"),
        ("users", "0001_initial"),
    ]

    operations = [
        migrations.RunSQL(
            sql='CREATE INDEX CONCURRENTLY IF NOT EXISTS "users_userproxy_upper_email_idx" ON "auth_user" (UPPER("email"));',
            reverse_sql='DROP INDEX CONCURRENTLY IF EXISTS "users_userproxy_upper_email_idx";',
        ),
    ]
