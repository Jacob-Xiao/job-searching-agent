import django.db.models.deletion
import uuid
from django.db import migrations, models


class Migration(migrations.Migration):

    initial = True

    dependencies = [
    ]

    operations = [
        migrations.CreateModel(
            name='Source',
            fields=[
                ('key', models.SlugField(primary_key=True, serialize=False)),
                ('label', models.CharField(max_length=80)),
                ('reference', models.URLField()),
                ('mode', models.CharField(choices=[('store', '允许限时缓存'), ('temporary', '仅本次请求'), ('revoked', '禁止使用')], default='revoked', max_length=12)),
                ('policy_version', models.PositiveIntegerField(default=1)),
                ('expires_at', models.DateTimeField()),
                ('paused', models.BooleanField(default=False)),
                ('checked_at', models.DateTimeField(null=True)),
                ('last_error', models.CharField(blank=True, max_length=40)),
            ],
        ),
        migrations.CreateModel(
            name='SyncRun',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('started', models.DateTimeField(auto_now_add=True)),
                ('finished', models.DateTimeField(null=True)),
                ('version', models.PositiveIntegerField()),
                ('state', models.CharField(default='pending', max_length=24)),
                ('count', models.PositiveIntegerField(default=0)),
                ('source', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to='jobs.source')),
            ],
        ),
        migrations.CreateModel(
            name='Posting',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('external_id', models.CharField(max_length=96)),
                ('version', models.PositiveIntegerField()),
                ('title', models.CharField(max_length=200)),
                ('company', models.CharField(max_length=140)),
                ('city', models.CharField(blank=True, max_length=50)),
                ('remote', models.BooleanField()),
                ('skills', models.JSONField(default=list)),
                ('link', models.URLField(blank=True, max_length=600)),
                ('attribution_url', models.URLField(blank=True, max_length=600)),
                ('checked_at', models.DateTimeField()),
                ('valid_until', models.DateTimeField()),
                ('source', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to='jobs.source')),
            ],
            options={
                'indexes': [models.Index(fields=['source', 'valid_until'], name='current_by_source')],
                'constraints': [models.UniqueConstraint(fields=('source', 'external_id'), name='source_posting')],
            },
        ),
    ]
