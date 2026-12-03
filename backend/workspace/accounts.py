import re
import secrets
import uuid
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.password_validation import validate_password
from django.db import transaction
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import ensure_csrf_cookie
from django_otp.plugins.otp_totp.models import TOTPDevice

from .api import api, audit, consume_quota, data, digest, is_guest, user_summary
from .definitions import InputError, text
from .models import Invite, PersonalEnvironment, User

USERNAME = re.compile(r"[a-z0-9][a-z0-9_.-]{2,62}[a-z0-9]")
TOTP = re.compile(r"\d{6}", re.ASCII)


def clean_username(value):
    username = text(value, "Username", 64).lower()
    if not USERNAME.fullmatch(username):
        raise InputError("Use a username of 4–64 characters: letters, digits, dots, underscores, or hyphens.")
    return username


def sign_in_session(request, user):
    login(request, user)
    request.session.pop("guest", None)
    request.session.pop("guest_theme", None)
    request.session["user_version"] = str(user.session_version)
    request.session.pop("mfa_until", None)


@ensure_csrf_cookie
@api("GET", access="public")
def session(request):
    user = request.user
    guest = is_guest(request)
    theme = request.session.get("guest_theme", User.Theme.LIGHT) if guest else User.Theme.LIGHT
    return JsonResponse({
        "user": user_summary(user) if user.is_authenticated else None,
        "guest": guest,
        "theme": user.theme if user.is_authenticated else theme,
        "production_enabled": bool(user.is_authenticated and user.role == User.Role.ADMIN and settings.PRODUCTION_ENABLED),
    })


@api("PATCH", guest=("PATCH",))
def preferences(request):
    theme = data(request).get("theme")
    if theme not in User.Theme.values:
        raise InputError("Choose Light or Dark mode.")
    if is_guest(request):
        request.session["guest_theme"] = theme
        return JsonResponse({"theme": theme})
    updated = User.objects.filter(
        pk=request.user.pk, is_active=True, session_version=request.user.session_version,
    ).update(theme=theme)
    if not updated:
        raise InputError("Sign in to continue.", 401)
    return JsonResponse({"theme": theme})


@api("POST", access="public")
def sign_in(request):
    payload = data(request)
    username = text(payload.get("username", ""), "Username", 64).lower()
    password = payload.get("password", "")
    if not isinstance(password, str) or not password or len(password) > 1024:
        raise InputError("Enter your username and password.")
    consume_quota("login-global", "all", 120, 60)
    consume_quota("login-user", username, 8, 60)
    user = authenticate(request, username=username, password=password)
    if not user:
        raise InputError("Username or password is incorrect, or the account is inactive.", 401)
    sign_in_session(request, user)
    return JsonResponse({"user": user_summary(user)})


@api("POST", access="public")
def enter_guest(request):
    if request.user.is_authenticated:
        raise InputError("You are already signed in.", 409)
    if not is_guest(request):
        theme = User.Theme.LIGHT
        if request.content_type == "application/json" and request.body:
            theme = data(request).get("theme", theme)
        if theme not in User.Theme.values:
            raise InputError("Choose Light or Dark mode.")
        consume_quota("guest-entry", "all", 120, 60)
        request.session.cycle_key()
        request.session["guest"] = True
        request.session["guest_theme"] = theme
    return JsonResponse({"ok": True})


@api("POST", guest=("POST",))
def sign_out(request):
    logout(request)
    return JsonResponse({"ok": True})


@api("POST", access="public")
def accept_invite(request):
    payload = data(request)
    token = text(payload.get("token", ""), "Setup token", 128)
    password = payload.get("password", "")
    if not isinstance(password, str) or not password or len(password) > 1024:
        raise InputError("Choose a password of at least 12 characters.")
    consume_quota("invite-global", "all", 60, 60)
    with transaction.atomic():
        lookup = Invite.objects.filter(digest=digest(token))
        user_id = lookup.values_list("user_id", flat=True).first()
        user = User.objects.select_for_update().filter(pk=user_id).first() if user_id else None
        invite = lookup.select_for_update().first() if user else None
        if not invite or invite.expires_at <= timezone.now():
            raise InputError("This setup link is expired or already used. Ask an Admin for a new one.", 404)
        validate_password(password, user)
        user.set_password(password)
        user.session_version = uuid.uuid4()
        user.is_active = True
        user.save(update_fields=["password", "session_version", "is_active"])
        invite.delete()
        audit(user, "account.activated")
    sign_in_session(request, user)
    return JsonResponse({"user": user_summary(user)})


def new_invite(user):
    token = secrets.token_urlsafe(32)
    Invite.objects.update_or_create(user=user, defaults={
        "digest": digest(token), "expires_at": timezone.now() + timedelta(hours=24),
    })
    return token


def lock_admin_accounts(request):
    users = {user.pk: user for user in User.objects.select_for_update().order_by("pk")}
    actor = users.get(request.user.pk)
    if not actor or not actor.is_active or actor.role != User.Role.ADMIN or actor.session_version != request.user.session_version:
        raise InputError("This action is available to Admins only.", 403)
    return users


@api("GET", "POST", access="admin")
def users(request):
    if request.method == "GET":
        return JsonResponse({"users": [user_summary(user) for user in User.objects.order_by("username")]})
    payload = data(request)
    username = clean_username(payload.get("username", ""))
    name = text(payload.get("name", ""), "Name", 150, required=False)
    role = payload.get("role")
    if role not in User.Role.values:
        raise InputError("Choose Admin or Editor.")
    with transaction.atomic():
        lock_admin_accounts(request)
        if User.objects.filter(username=username).exists():
            raise InputError("That username is already in use.", 409)
        user = User.objects.create_user(username=username, first_name=name, role=role, is_active=False)
        token = new_invite(user)
        audit(request.user, "user.created", user_id=user.pk, role=role)
    return JsonResponse({"user": user_summary(user), "invite": token}, status=201)


@api("PATCH", "DELETE", access="admin")
def user_detail(request, user_id):
    payload = data(request)
    with transaction.atomic():
        users = lock_admin_accounts(request)
        user = users.get(user_id)
        if not user:
            raise InputError("That user no longer exists.", 404)
        if request.method == "DELETE":
            if payload.get("confirm") != user.username:
                raise InputError("Type the username to confirm permanent deletion.")
            role, active = "", False
        else:
            role, active = payload.get("role", user.role), payload.get("active", user.is_active)
            if role not in User.Role.values or not isinstance(active, bool):
                raise InputError("Choose a valid role and account status.")
            if active and not user.has_usable_password():
                raise InputError("This user must finish account setup first.")
        if user.role == User.Role.ADMIN and user.is_active and (role != User.Role.ADMIN or not active):
            if not any(other.pk != user.pk and other.role == User.Role.ADMIN and other.is_active for other in users.values()):
                raise InputError("Keep at least one active Admin in the workspace.", 409)
        if request.method == "DELETE":
            audit(request.user, "user.deleted", user_id=user.pk)
            user.delete()
            return JsonResponse({"ok": True})
        if (user.role, user.is_active) != (role, active):
            user.role, user.is_active, user.session_version = role, active, uuid.uuid4()
            user.save(update_fields=["role", "is_active", "session_version"])
            if role != User.Role.ADMIN or not active:
                PersonalEnvironment.objects.filter(owner=user).exclude(shared_base="").update(shared_base="")
            Invite.objects.filter(user=user).delete()
            audit(request.user, "user.updated", user_id=user.pk, role=role, active=active)
    return JsonResponse({"user": user_summary(user)})


@api("POST", access="admin")
def reissue_invite(request, user_id):
    with transaction.atomic():
        users = lock_admin_accounts(request)
        user = users.get(user_id)
        if not user or user.has_usable_password():
            raise InputError("Only accounts that have not finished setup can get a new link.", 409)
        token = new_invite(user)
        audit(request.user, "user.invite_reissued", user_id=user.pk)
    return JsonResponse({"invite": token})


@api("GET", "POST", access="admin")
def mfa(request):
    if request.method == "GET":
        return JsonResponse({
            "configured": TOTPDevice.objects.filter(user=request.user, confirmed=True).exists(),
            "verified": request.session.get("mfa_until", 0) > timezone.now().timestamp(),
        })
    payload = data(request)
    action = payload.get("action")
    if action == "setup":
        consume_quota("mfa-setup", request.user.pk, 8, 60)
        password = payload.get("password")
        if not isinstance(password, str) or len(password) > 1024 or not request.user.check_password(password):
            raise InputError("Enter your current password to set up MFA.", 403)
        with transaction.atomic():
            User.objects.select_for_update().get(pk=request.user.pk)
            if TOTPDevice.objects.filter(user=request.user, confirmed=True).exists():
                raise InputError("MFA is already configured. Contact DevOps if you lost your authenticator.", 409)
            TOTPDevice.objects.filter(user=request.user, confirmed=False).delete()
            device = TOTPDevice.objects.create(user=request.user, name="Authenticator", confirmed=False)
        return JsonResponse({"url": device.config_url})
    if action not in ("confirm", "verify"):
        raise InputError("Choose a valid MFA action.")
    token = payload.get("token")
    if not isinstance(token, str) or not TOTP.fullmatch(token):
        raise InputError("Enter the six-digit code from your authenticator.")
    with transaction.atomic():
        device = TOTPDevice.objects.select_for_update().filter(user=request.user, confirmed=action == "verify").first()
        success = bool(device and device.verify_token(token))
        if success and action == "confirm":
            device.confirmed = True
            device.save(update_fields=["confirmed"])
            audit(request.user, "mfa.enrolled")
    if not success:
        raise InputError("That code was invalid, already used, or tried too often. Wait for the next code.", 403)
    request.session["mfa_until"] = timezone.now().timestamp() + 300
    return JsonResponse({"configured": True, "verified": True})
