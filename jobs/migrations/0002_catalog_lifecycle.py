import django.db.models.deletion
import uuid
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('jobs', '0001_initial'),
    ]

    operations = [
        migrations.CreateModel(
            name='Opportunity',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('identity', models.CharField(max_length=64, null=True, unique=True)),
                ('batch', models.PositiveIntegerField(default=1)),
                ('closed', models.BooleanField(default=False)),
            ],
        ),
        migrations.AddField(
            model_name='posting',
            name='content_hash',
            field=models.CharField(blank=True, max_length=64),
        ),
        migrations.AddField(
            model_name='posting',
            name='deadline',
            field=models.DateTimeField(null=True),
        ),
        migrations.AddField(
            model_name='posting',
            name='facts',
            field=models.JSONField(default=dict),
        ),
        migrations.AddField(
            model_name='posting',
            name='first_seen',
            field=models.DateTimeField(auto_now_add=True, null=True),
        ),
        migrations.AddField(
            model_name='posting',
            name='misses',
            field=models.PositiveSmallIntegerField(default=0),
        ),
        migrations.AddField(
            model_name='posting',
            name='observed',
            field=models.ForeignKey(null=True, on_delete=django.db.models.deletion.SET_NULL, to='jobs.syncrun'),
        ),
        migrations.AddField(
            model_name='posting',
            name='scope',
            field=models.CharField(blank=True, max_length=100),
        ),
        migrations.AddField(
            model_name='posting',
            name='separate',
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name='posting',
            name='status',
            field=models.CharField(default='open', max_length=16),
        ),
        migrations.AddField(
            model_name='syncrun',
            name='authoritative',
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name='syncrun',
            name='complete',
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name='syncrun',
            name='cursors',
            field=models.JSONField(default=list),
        ),
        migrations.AddField(
            model_name='syncrun',
            name='error',
            field=models.CharField(blank=True, max_length=60),
        ),
        migrations.AddField(
            model_name='syncrun',
            name='generation',
            field=models.PositiveIntegerField(default=0),
        ),
        migrations.AddField(
            model_name='syncrun',
            name='pages',
            field=models.PositiveIntegerField(default=0),
        ),
        migrations.AddField(
            model_name='syncrun',
            name='scope',
            field=models.CharField(blank=True, max_length=100),
        ),
        migrations.AddField(
            model_name='syncrun',
            name='snapshot',
            field=models.CharField(blank=True, max_length=128),
        ),
        migrations.CreateModel(
            name='MergeLog',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('previous', models.UUIDField(null=True)),
                ('target', models.UUIDField()),
                ('reason', models.CharField(max_length=64)),
                ('created', models.DateTimeField(auto_now_add=True)),
                ('posting', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to='jobs.posting')),
            ],
        ),
        migrations.AddField(
            model_name='posting',
            name='job',
            field=models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, related_name='members', to='jobs.opportunity'),
        ),
        migrations.CreateModel(
            name='Checkpoint',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('scope', models.CharField(max_length=100)),
                ('authoritative', models.BooleanField()),
                ('generation', models.PositiveIntegerField(default=0)),
                ('lease_until', models.DateTimeField(null=True)),
                ('latest', models.ForeignKey(null=True, on_delete=django.db.models.deletion.SET_NULL, to='jobs.syncrun')),
                ('source', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to='jobs.source')),
            ],
            options={
                'constraints': [models.UniqueConstraint(fields=('source', 'scope', 'authoritative'), name='checkpoint_scope')],
            },
        ),
    ]
