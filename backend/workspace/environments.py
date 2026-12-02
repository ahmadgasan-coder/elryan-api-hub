import secrets
from datetime import timedelta

from django.conf import settings
from django.core import signing
from django.core.validators import validate_slug
from django.db import IntegrityError, transaction
from django.http import JsonResponse
from django.utils import timezone

from .api import api, audit, consume_quota, data, digest
from .collections import collection_or_error, identifier
from .definitions import InputError, definition, text, variables
from .models import AuditEvent, Confirmation, Target, User
from .personal_environments import owned_environments
from .runner import approved_targets, curl_command, environment_destination, prepare, send

CONFIRMATION_SALT = "elryan-production-request-v1"
CONFIRMATION_SECONDS = 60


def target_summary(target):
    return {
        "id": target.pk, "service": target.service, "environment": target.environment,
        "origin": target.origin, "variables": target.variables,
    }


@api("GET", "POST")
def targets(request):
    admin = request.user.role == User.Role.ADMIN
    if request.method == "GET":
        rows = Target.objects.order_by("environment", "service")
        if not admin:
            rows = rows.filter(environment="staging")
        routes = approved_targets()
        return JsonResponse({
            "targets": [
                target_summary(row) for row in rows if admin or (row.environment, row.origin) in routes
            ],
            "approved": [{"environment": env, "origin": origin} for env, origin in sorted(routes)] if admin else [],
            "production_enabled": admin and settings.PRODUCTION_ENABLED,
        })
    if not admin:
        raise InputError("This action is available to Admins only.", 403)
    payload = data(request)
    environment, origin, service, values = target_fields(payload)
    try:
        target = Target.objects.create(environment=environment, origin=origin, service=service, variables=values)
    except IntegrityError as exc:
        raise InputError("A service with that name already exists in this environment.", 409) from exc
    audit(request.user, "target.created", service=service, environment=environment)
    return JsonResponse(target_summary(target), status=201)


def target_fields(payload):
    environment = text(payload.get("environment", ""), "Environment", 12)
    origin = text(payload.get("origin", ""), "Approved origin", 300)
    service = text(payload.get("service", ""), "Service name", 50).lower()
    validate_slug(service)
    if (environment, origin) not in approved_targets():
        raise InputError("Choose a destination approved for this environment.")
    return environment, origin, service, variables(payload.get("variables", {}))


@api("PATCH", "DELETE", access="admin")
def change_target(request, target_id):
    payload = data(request)
    try:
        with transaction.atomic():
            target = Target.objects.select_for_update().filter(pk=target_id).first()
            if not target:
                raise InputError("This service target no longer exists.", 404)
            if request.method == "DELETE":
                if payload.get("confirm") != target.service:
                    raise InputError("Type the service name to confirm removal.")
                audit(request.user, "target.deleted", service=target.service, environment=target.environment)
                target.delete()
                return JsonResponse({"ok": True})
            target.environment, target.origin, target.service, target.variables = target_fields(payload)
            target.save()
            audit(request.user, "target.updated", service=target.service, environment=target.environment)
    except IntegrityError as exc:
        raise InputError("A service with that name already exists in this environment.", 409) from exc
    return JsonResponse(target_summary(target))


def prepare_request(request, payload):
    request_data = definition(payload.get("definition"))
    values = collection_or_error(identifier(payload["collection"], "collection")).variables if payload.get("collection") else {}
    base_path = ""
    personal = "personal_environment" in payload
    if personal:
        profile = owned_environments(request.user).filter(
            pk=identifier(payload["personal_environment"], "personal environment"),
        ).first()
        if not profile:
            raise InputError("This environment is unavailable. Choose another one.", 404)
        target, path, base_path = environment_destination(request_data["path"], {**values, **profile.variables})
        request_data["path"] = path
        env = target.environment
    else:
        # Keep existing API clients working while the workspace uses personal environments.
        env = payload.get("environment")
    if env == "production":
        if request.user.role != User.Role.ADMIN or not settings.PRODUCTION_ENABLED:
            raise InputError("Production is available to authorized Admins only.", 403)
        if request.session.get("mfa_until", 0) <= timezone.now().timestamp():
            raise InputError("Verify your authenticator before using the Production destination.", 428)
    elif env != "staging":
        raise InputError("Choose an environment.")
    if not personal:
        target = Target.objects.filter(environment=env, service=request_data["service"]).first()
    if not target:
        raise InputError("Choose a service configured for the selected environment.")
    return prepare(target, request_data, values, base_path=base_path)


@api("POST")
def preview_run(request):
    payload = data(request)
    consume_quota("production-preview", request.user.pk, 20, 60)
    prepared = prepare_request(request, payload)
    if prepared.target.environment != Target.Environment.PRODUCTION:
        raise InputError("Only Production requests need confirmation.")
    return JsonResponse(production_preview(request, prepared))


def production_preview(request, prepared):
    token = signing.dumps({
        "nonce": secrets.token_urlsafe(24), "user": request.user.pk,
        "session": digest(request.session.session_key), "fingerprint": prepared.fingerprint,
    }, salt=CONFIRMATION_SALT)
    Confirmation.objects.filter(user=request.user, expires_at__lte=timezone.now()).delete()
    Confirmation.objects.create(
        digest=digest(token), user=request.user,
        expires_at=timezone.now() + timedelta(seconds=CONFIRMATION_SECONDS),
    )
    return {"confirmation": token, **prepared.preview()}


@api("POST")
def preview_curl(request):
    consume_quota("curl-preview", request.user.pk, 60, 60)
    prepared = prepare_request(request, data(request))
    return JsonResponse({
        "command": curl_command(prepared),
        "omits_credentials": bool(prepared.credentials),
    })


def consume_confirmation(request, token, fingerprint):
    if not isinstance(token, str) or len(token) > 1024:
        raise InputError("Review and confirm the Production request first.", 409)
    try:
        grant = signing.loads(token, salt=CONFIRMATION_SALT, max_age=CONFIRMATION_SECONDS)
    except signing.BadSignature as exc:
        raise InputError("This confirmation expired. Review the request again.", 409) from exc
    if grant["fingerprint"] != fingerprint or grant["user"] != request.user.pk or grant["session"] != digest(request.session.session_key):
        raise InputError("The request or session changed. Review it again before sending.", 409)
    # The command must be a single DELETE, so two workers cannot consume one confirmation.
    with transaction.atomic():
        deleted, _ = Confirmation.objects.filter(
            digest=digest(token), user=request.user, expires_at__gt=timezone.now(),
        ).delete()
    if not deleted:
        raise InputError("This confirmation has expired or was already used.", 409)


@api("POST")
def run(request):
    payload = data(request)
    consume_quota("run", request.user.pk, 30, 60)
    prepared = prepare_request(request, payload)
    if prepared.target.environment == "staging":
        if payload.get("confirmation") is not None:
            raise InputError("The request destination changed. Review and send it again.", 409)
        return JsonResponse(send(prepared))
    if payload.get("review_if_production") is True and payload.get("confirmation") is None:
        return JsonResponse({"review_required": True, **production_preview(request, prepared)})
    consume_confirmation(request, payload.get("confirmation"), prepared.fingerprint)
    event = AuditEvent.objects.create(
        actor=request.user, action="production.run",
        detail={"outcome": "started", "method": prepared.method, "service": prepared.target.service},
    )
    try:
        response = send(prepared)
    except InputError as exc:
        event.detail.update({"outcome": "error", "status": exc.status})
        event.save(update_fields=["detail"])
        raise
    event.detail.update({"outcome": "response", "status": response["status"], "elapsed_ms": response["elapsed_ms"]})
    event.save(update_fields=["detail"])
    return JsonResponse(response)


@api("GET", access="admin")
def events(request):
    rows = AuditEvent.objects.select_related("actor").order_by("-created_at")[:100]
    return JsonResponse({"events": [
        {
            "id": row.pk, "actor": row.actor.username if row.actor else "Deleted user",
            "action": row.action, "detail": row.detail, "created_at": row.created_at,
        }
        for row in rows
    ]})
