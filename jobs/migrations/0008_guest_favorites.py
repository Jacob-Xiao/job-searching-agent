import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('jobs', '0007_webfavorite'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name='webfavorite',
            name='browser',
            field=models.CharField(blank=True, max_length=64),
        ),
        migrations.AlterField(
            model_name='webfavorite',
            name='owner',
            field=models.ForeignKey(null=True, on_delete=django.db.models.deletion.CASCADE, to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddConstraint(
            model_name='webfavorite',
            constraint=models.UniqueConstraint(condition=models.Q(('owner__isnull', True)), fields=('browser', 'url'), name='web_favorite_browser_url'),
        ),
        migrations.AddConstraint(
            model_name='webfavorite',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('browser', ''), ('owner__isnull', False)), models.Q(('owner__isnull', True), models.Q(('browser', ''), _negated=True)), _connector='OR'), name='web_favorite_one_owner'),
        ),
    ]
