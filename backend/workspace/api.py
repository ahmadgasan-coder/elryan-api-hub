import hashlib
import time
from functools import wraps

from django.contrib.auth import logout
from django.core.exceptions import RequestDataTooBig, ValidationError
from django.db import transaction
from django.http import JsonResponse

from .definitions import InputError, object_body
from .models import AuditEvent, RateBucket, User


def problem(message, status):
    return JsonResponse({"error": message}, status=status)


def session_user(request):
    user = request.user
    if user.is_authenticated and request.session.get("user_version") != str(user.session_version):
        logout(request)
        return request.user
    return user


def is_guest(request):
    return not request.user.is_authenticated and request.session.get("guest") is True


def require_current_admin(user, message):
    if not User.objects.select_for_update().filter(
        pk=user.pk, role=User.Role.ADMIN, is_active=True, session_version=user.session_version,
    ).exists():
        raise InputError(message, 403)


def api(*methods, access="member", guest=()):
    def decorator(view):
        @wraps(view)
        def handle(request, *args, **kwargs):
            if request.method not in methods:
                response = problem("Method not allowed.", 405)
                response["Allow"] = ", ".join(methods)
                return response
            user = session_user(request)
            if access != "public" and not user.is_authenticated:
                if not is_guest(request):
                    return problem("Sign in to continue.", 401)
                if access == "admin" or request.method not in guest:
                    return problem("This action is unavailable to Guests.", 403)
            if access == "admin" and user.role != User.Role.ADMIN:
                return problem("This action is available to Admins only.", 403)
            try:
                return view(request, *args, **kwargs)
            except InputError as exc:
                return problem(str(exc), exc.status)
            except RequestDataTooBig:
                return problem("The upload or request exceeds the size limit.", 413)
            except ValidationError as exc:
                return problem(" ".join(exc.messages), 400)
        return handle
    return decorator


def data(request):
    if request.content_type != "application/json":
        raise InputError("Use JSON for this request.", 415)
    return object_body(request.body)


def user_summary(user):
    return {
        "id": user.id, "username": user.username, "name": user.get_full_name() or user.username,
        "first_name": user.first_name, "role": user.role, "active": user.is_active,
        "pending": not user.has_usable_password(),
    }


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def audit(actor, action, **detail):
    AuditEvent.objects.create(actor=actor, action=action, detail=detail)


@transaction.atomic
def consume_quota(purpose, identity, limit, seconds):
    key, window = digest(f"{purpose}:{identity}"), int(time.time()) // seconds * seconds
    bucket, _ = RateBucket.objects.select_for_update().get_or_create(key=key, defaults={"window": window})
    if bucket.window != window:
        bucket.window, bucket.count = window, 0
    if bucket.count >= limit:
        raise InputError("Too many attempts. Wait a moment and try again.", 429)
    bucket.count += 1
    bucket.save(update_fields=["count", "window"])
