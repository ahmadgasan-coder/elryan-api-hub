from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("workspace", "0004_user_theme")]

    operations = [
        migrations.AddField(
            model_name="item",
            name="guest_visible",
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name="personalenvironment",
            name="shared_base",
            field=models.CharField(blank=True, default="", max_length=80),
        ),
    ]
