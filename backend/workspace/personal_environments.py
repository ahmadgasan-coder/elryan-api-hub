import json

from django.db import transaction
from django.http import JsonResponse

from .api import api, consume_quota, data
from .definitions import PERSONAL_VARIABLE_LIMIT, VARIABLE, InputError, sensitive_name, text, validate_json_text, variables
from .models import PersonalEnvironment

MAX_IMPORT_BYTES = 256 * 1024


def owned_environments(user):
    return PersonalEnvironment.objects.filter(owner=user)


def serialize(row):
    return {"id": row.pk, "name": row.name, "variables": row.variables}


def fields(payload):
    return {
        "name": text(payload.get("name", ""), "Environment name", 100),
        "variables": variables(payload.get("variables", {}), allow_base_url=True),
    }


@api("GET", "POST")
def personal_environments(request):
    if request.method == "GET":
        return JsonResponse({"environments": [serialize(row) for row in owned_environments(request.user).order_by("name", "id")]})
    row = PersonalEnvironment.objects.create(owner=request.user, **fields(data(request)))
    return JsonResponse(serialize(row), status=201)


@api("PATCH", "DELETE")
def change_environment(request, environment_id):
    with transaction.atomic():
        row = owned_environments(request.user).filter(pk=environment_id).select_for_update().first()
        if row is None:
            raise InputError("This personal environment is unavailable.", 404)
        if request.method == "DELETE":
            row.delete()
            return JsonResponse({"ok": True})
        for name, value in fields(data(request)).items():
            setattr(row, name, value)
        row.save()
    return JsonResponse(serialize(row))


@api("POST")
def import_environment(request):
    consume_quota("environment-import", request.user.pk, 12, 60)
    if request.content_type != "multipart/form-data":
        raise InputError("Upload a Postman environment JSON file.", 415)
    file = request.FILES.get("file")
    if not file or file.size > MAX_IMPORT_BYTES:
        raise InputError("Choose a Postman environment export up to 256 KiB.")
    try:
        document = json.load(file)
    except (ValueError, RecursionError) as exc:
        raise InputError("The selected file does not contain valid JSON.") from exc
    if (
        not isinstance(document, dict) or not isinstance(document.get("values"), list) or
        document.get("_postman_variable_scope", "environment") != "environment"
    ):
        raise InputError("Export this file from Postman as an environment JSON.")
    validate_json_text(document)

    values = {}
    skipped = 0
    for row in document["values"]:
        if not isinstance(row, dict) or row.get("enabled") is False or row.get("disabled"):
            skipped += 1
            continue
        key, value = row.get("key"), row.get("value")
        if not isinstance(key, str) or not VARIABLE.fullmatch(key) or sensitive_name(key) or row.get("type") in ("secret", "sensitive"):
            skipped += 1
            continue
        if not isinstance(value, (str, bool, int, float)):
            skipped += 1
            continue
        value = value if isinstance(value, str) else json.dumps(value)
        if len(value) > 4000 or (len(values) >= PERSONAL_VARIABLE_LIMIT and key not in values):
            skipped += 1
            continue
        values[key] = value

    name = document.get("name")
    return JsonResponse({
        "name": (name.strip()[:100] if isinstance(name, str) else "") or "Imported environment",
        "variables": values, "skipped": skipped,
    })
