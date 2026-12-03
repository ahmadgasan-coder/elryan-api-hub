import json

from django.db import transaction
from django.db.models import Q
from django.http import JsonResponse

from .api import api, consume_quota, data, require_current_admin
from .definitions import PERSONAL_VARIABLE_LIMIT, VARIABLE, InputError, sensitive_name, text, validate_json_text, variables
from .models import PersonalEnvironment, Target, User
from .runner import URL_SCHEME, environment_destination

MAX_IMPORT_BYTES = 256 * 1024


def owned_environments(user):
    return PersonalEnvironment.objects.filter(owner=user)


def shared_environments():
    return PersonalEnvironment.objects.filter(owner__is_active=True, owner__role=User.Role.ADMIN).exclude(shared_base="")


def available_environments(user):
    if not user.is_authenticated:
        return shared_environments()
    return PersonalEnvironment.objects.filter(
        Q(owner=user) | Q(pk__in=shared_environments().values("pk")),
    )


def serialize(row, user):
    return {
        "id": row.pk, "name": row.name, "variables": row.variables,
        "shared_base": row.shared_base, "owned": row.owner_id == user.pk,
    }


def shared_destination(shared_base, values):
    target, _, _ = environment_destination(f"{{{{{shared_base}}}}}", values)
    if target.environment != Target.Environment.STAGING:
        raise InputError("Only Staging environments can be shared.")
    return target


def infer_shared_base(values, current_base):
    if current_base in values:
        return current_base
    urls = {key for key, value in values.items() if URL_SCHEME.match(value.strip())}
    if "baseUrl" in urls:
        return "baseUrl"
    for preferred in ("baseurl", "apibaseurl", "url", "host"):
        matches = [key for key in urls if key.lower().replace("_", "").replace("-", "") == preferred]
        if len(matches) == 1:
            return matches[0]
        if matches:
            break
    if len(urls) == 1:
        return urls.pop()
    raise InputError("Set baseUrl to your Staging API URL before sharing this environment.")


def fields(payload, current_base=""):
    values = variables(payload.get("variables", {}), allow_base_url=True)
    if "shared" in payload:
        sharing = payload["shared"]
        if not isinstance(sharing, bool):
            raise InputError("Choose whether to share this environment.")
        shared_base = infer_shared_base(values, current_base) if sharing else ""
    else:
        shared_base = text(payload.get("shared_base", current_base), "Shared URL variable", 80, required=False)
    if shared_base:
        if shared_base not in values:
            raise InputError("Choose a URL variable from this environment to share it.")
        shared_destination(shared_base, values)
    return {
        "name": text(payload.get("name", ""), "Environment name", 100),
        "variables": values, "shared_base": shared_base,
    }


@api("GET", "POST", guest=("GET",))
def personal_environments(request):
    if request.method == "GET":
        rows = available_environments(request.user).order_by("name", "id")
        return JsonResponse({"environments": [serialize(row, request.user) for row in rows]})
    payload = data(request)
    with transaction.atomic():
        if "shared" in payload or "shared_base" in payload:
            require_current_admin(request.user, "Only Admins can share environments.")
        row = PersonalEnvironment.objects.create(owner=request.user, **fields(payload))
    return JsonResponse(serialize(row, request.user), status=201)


@api("PATCH", "DELETE")
def change_environment(request, environment_id):
    payload = data(request) if request.method == "PATCH" else {}
    with transaction.atomic():
        if "shared" in payload or "shared_base" in payload:
            require_current_admin(request.user, "Only Admins can share environments.")
        row = owned_environments(request.user).filter(pk=environment_id).select_for_update().first()
        if row is None:
            raise InputError("This personal environment is unavailable.", 404)
        if request.method == "DELETE":
            row.delete()
            return JsonResponse({"ok": True})
        for name, value in fields(payload, row.shared_base).items():
            setattr(row, name, value)
        row.save()
    return JsonResponse(serialize(row, request.user))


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
