import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('jobs', '0004_saved_workspace'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='SearchSession',
            fields=[
                ('id', models.UUIDField(editable=False, primary_key=True, serialize=False)),
                ('browser', models.CharField(blank=True, max_length=64)),
                ('scope', models.CharField(max_length=12)),
                ('title', models.CharField(max_length=200)),
                ('name', models.CharField(blank=True, max_length=40)),
                ('spec', models.JSONField(null=True)),
                ('undo', models.JSONField(default=list)),
                ('revision', models.PositiveIntegerField()),
                ('stamp', models.CharField(max_length=32)),
                ('online', models.BooleanField()),
                ('created', models.DateTimeField(auto_now_add=True)),
                ('owner', models.ForeignKey(null=True, on_delete=django.db.models.deletion.CASCADE, to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'ordering': ('-created', '-id'),
                'indexes': [models.Index(fields=['owner', '-created'], name='sessions_by_member'), models.Index(fields=['browser', '-created'], name='sessions_by_browser')],
                'constraints': [models.CheckConstraint(condition=models.Q(models.Q(('browser', ''), ('owner__isnull', False)), models.Q(('owner__isnull', True), models.Q(('browser', ''), _negated=True)), _connector='OR'), name='session_one_owner')],
            },
        ),
    ]
