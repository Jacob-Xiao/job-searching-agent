from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('jobs', '0005_searchsession'),
    ]

    operations = [
        migrations.AddField(
            model_name='searchsession',
            name='web_at',
            field=models.DateTimeField(null=True),
        ),
        migrations.AddField(
            model_name='searchsession',
            name='web_snapshot',
            field=models.JSONField(null=True),
        ),
    ]
