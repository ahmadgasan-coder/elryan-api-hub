from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("workspace", "0005_guest_workspace")]

    operations = [
        migrations.RemoveField(model_name="item", name="guest_visible"),
    ]
