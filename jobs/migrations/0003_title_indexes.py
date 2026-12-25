"""PostgreSQL-specific functional indexes used by the M3 title candidate query."""

from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("jobs", "0002_catalog_lifecycle")]
    operations = [
        migrations.RunSQL(
            "CREATE EXTENSION IF NOT EXISTS pg_trgm", migrations.RunSQL.noop
        ),
        migrations.RunSQL(
            "CREATE INDEX jsa_title_trgm ON jobs_posting USING gin (upper(title::text) gin_trgm_ops)",
            "DROP INDEX jsa_title_trgm",
        ),
        migrations.RunSQL(
            "CREATE INDEX jsa_title_fts ON jobs_posting USING gin (to_tsvector('simple'::regconfig, coalesce(title, '')::text))",
            "DROP INDEX jsa_title_fts",
        ),
    ]
