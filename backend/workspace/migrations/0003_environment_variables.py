from django.db import migrations


def copy_environment_variables(apps, schema_editor):
    environment = apps.get_model("workspace", "PersonalEnvironment")
    database = schema_editor.connection.alias
    for row in environment.objects.using(database).select_related("target").iterator():
        if row.target:
            row.variables = {
                **row.target.variables, **row.variables, "baseUrl": row.target.origin + row.base_path,
            }
        elif row.base_path:
            row.variables = {**row.variables, "baseUrl": row.base_path}
        else:
            continue
        row.save(using=database, update_fields=["variables"])


class Migration(migrations.Migration):
    dependencies = [("workspace", "0002_personalenvironment")]

    operations = [
        migrations.RunPython(copy_environment_variables, reverse_code=migrations.RunPython.noop),
        migrations.RemoveField(model_name="personalenvironment", name="target"),
        migrations.RemoveField(model_name="personalenvironment", name="base_path"),
    ]
