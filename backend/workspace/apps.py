from django.apps import AppConfig
from django.core.checks import Error, Tags, register
from django.core.exceptions import ImproperlyConfigured


@register(Tags.security)
def check_runner_configuration(app_configs, **kwargs):
    from .runner import approved_targets

    try:
        approved_targets()
    except ImproperlyConfigured as exc:
        return [Error(str(exc), id="workspace.E001")]
    return []


class WorkspaceConfig(AppConfig):
    name = "workspace"
