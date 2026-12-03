import asyncio
import hashlib
import ipaddress
import json
import re
import shlex
import socket
import ssl
import time
from dataclasses import dataclass
from pathlib import Path
from threading import BoundedSemaphore
from urllib.parse import parse_qsl, quote, urlencode, urlsplit

import httpx
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

from .definitions import HEADER, MAX_BODY, InputError, blocked_header, safe_header_value, sensitive_name

PLACEHOLDER = re.compile(r"{{\s*([A-Za-z_][A-Za-z0-9_.-]{0,79})\s*}}")
HOST = re.compile(r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)+")
URL_SCHEME = re.compile(r"^https?://", re.IGNORECASE)
DEMO_ORIGIN = "http://mock-api:8050"
RFC1918 = [ipaddress.ip_network(value) for value in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")]
NAT64_WELL_KNOWN = ipaddress.ip_network("64:ff9b::/96")
MAX_RESPONSE = 1024 * 1024
RUN_SLOTS = BoundedSemaphore(3)


def approved_targets():
    routes = {}
    origins = {}
    if not isinstance(settings.APPROVED_TARGETS, list):
        raise ImproperlyConfigured("ELRYAN_APPROVED_TARGETS must be an array.")
    try:
        for row in settings.APPROVED_TARGETS:
            environment, origin = row["environment"], row["origin"]
            demo = settings.DEMO_ENABLED and environment == "staging" and origin == DEMO_ORIGIN
            parsed = urlsplit(origin)
            if not demo and (
                parsed.scheme != "https" or not HOST.fullmatch(parsed.hostname or "") or
                parsed.netloc != parsed.hostname + (f":{parsed.port}" if parsed.port and parsed.port != 443 else "") or
                parsed.path or parsed.query or parsed.fragment or any(char.isspace() for char in origin)
            ):
                raise ValueError
            if environment not in ("staging", "production") or environment != origins.setdefault(origin, environment):
                raise ValueError
            networks = tuple(ipaddress.ip_network(net) for net in row.get("networks", ()))
            if any(network.prefixlen == 0 for network in networks):
                raise ValueError
            routes[(environment, origin)] = (networks, demo)
    except (AttributeError, KeyError, TypeError, ValueError) as exc:
        raise ImproperlyConfigured("Configure distinct approved HTTPS origins and valid network CIDRs.") from exc
    return routes


def address_allowed(addr, networks, demo):
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped:
        return False
    if addr.is_loopback or addr.is_link_local or addr.is_multicast or addr.is_unspecified or addr.is_reserved:
        return False
    if demo:
        return any(addr in network for network in RFC1918)
    if networks:
        return any(addr in network for network in networks)
    if addr.version == 6 and (addr.is_site_local or addr in NAT64_WELL_KNOWN):
        return False
    return addr.is_global


def resolve_origin(parsed, networks, demo):
    try:
        addresses = socket.getaddrinfo(
            parsed.hostname, parsed.port or 443, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP,
        )
        ips = list(dict.fromkeys(ipaddress.ip_address(entry[4][0]) for entry in addresses))
    except (OSError, ValueError) as exc:
        raise InputError("The service name could not be resolved.", 502) from exc
    if not ips or not all(address_allowed(addr, networks, demo) for addr in ips):
        scope = "an approved network" if networks or demo else "public IP addresses"
        raise InputError(f"The service did not resolve to {scope}.", 403)
    return min(ips, key=lambda addr: addr.version)


def service_credentials(target):
    if not settings.RUNNER_CREDENTIALS_FILE or target.origin == DEMO_ORIGIN:
        return {}
    try:
        data = json.loads(Path(settings.RUNNER_CREDENTIALS_FILE).read_text())
        headers = data.get(target.environment, {}).get(target.origin, {})
        if not isinstance(headers, dict) or len(headers) > 15:
            raise ValueError
        for key, value in headers.items():
            if not HEADER.fullmatch(key) or blocked_header(key) or not isinstance(value, str) or not value or not safe_header_value(value):
                raise ValueError
        return headers
    except (AttributeError, OSError, ValueError) as exc:
        raise InputError("Service credentials are unavailable. Contact an administrator.", 503) from exc


@dataclass
class EnvironmentDestination:
    environment: str
    origin: str
    service: str
    variables: dict


def environment_destination(path, values):
    """Resolve the URL's authority before resolving any path or query variables."""
    base_path = ""
    use_absolute_url = bool(URL_SCHEME.match(path))
    if use_absolute_url:
        candidate = path
    else:
        placeholder = PLACEHOLDER.match(path)
        key = placeholder[1] if placeholder else "baseUrl"
        candidate = values.get(key)
        if key == "baseUrl" and candidate is None:
            candidate = next((value for name, value in values.items()
                              if name.lower().replace("_", "").replace("-", "") in ("baseurl", "apibaseurl")), None)
        if not candidate:
            raise InputError(f"Set {{{{{key}}}}} in this environment, or enter a full request URL.")
        if placeholder:
            path = path[placeholder.end():]
            if not path or path.startswith("?"):
                path = "/" + path
        candidate = candidate.strip()

    try:
        # Characters that urlsplit would otherwise silently remove are rejected.
        if not URL_SCHEME.match(candidate) or any(ord(char) < 32 or char in "\\#" for char in candidate):
            raise ValueError
        parsed = urlsplit(candidate)
        if not parsed.hostname or parsed.username is not None or any(char.isspace() for char in parsed.netloc):
            raise ValueError
        if not use_absolute_url and ("?" in candidate or parsed.path.startswith("//")):
            raise ValueError
        port = parsed.port
        if port == 0:
            raise ValueError
        hostname = parsed.hostname.encode("idna").decode("ascii").lower().removesuffix(".")
        if not hostname or "%" in hostname:
            raise ValueError
        host = f"[{hostname}]" if ":" in hostname else hostname
        default_port = 443 if parsed.scheme == "https" else 80
        origin = f"{parsed.scheme}://{host}" + (f":{port}" if port and port != default_port else "")
    except ValueError as exc:
        if use_absolute_url:
            raise InputError("Enter an HTTP(S) request URL without embedded credentials or a fragment.") from exc
        raise InputError("Enter an HTTP(S) environment URL without embedded credentials, a query, or a fragment.") from exc

    if use_absolute_url:
        path = (parsed.path or "/") + (f"?{parsed.query}" if parsed.query else "")
    else:
        base_path = parsed.path.rstrip("/")
    routes = approved_targets()
    for environment, approved_origin in routes:
        if origin == approved_origin:
            return EnvironmentDestination(environment, origin, hostname, values), path, base_path
    if any(environment == "production" and urlsplit(configured).hostname == hostname for environment, configured in routes):
        raise InputError("Use the configured Production URL for this host.", 403)
    if parsed.scheme != "https":
        raise InputError("Use HTTPS for public API requests.", 403)
    return EnvironmentDestination("staging", origin, hostname, values), path, base_path


@dataclass
class PreparedRun:
    target: object
    method: str
    url: str
    headers: list
    body: str
    credentials: dict
    networks: tuple
    demo: bool

    @property
    def fingerprint(self):
        return hashlib.sha256(json.dumps([
            self.target.environment, self.target.origin, self.method, self.url, self.headers, self.body, self.credentials,
        ], sort_keys=True).encode()).hexdigest()

    def preview(self):
        return {
            "method": self.method, "url": self.url, "headers": self.headers,
            "body": self.body, "credential_headers": list(self.credentials),
        }


def prepare(target, data, collection_variables, *, base_path="", guest=False):
    route = approved_targets().get((target.environment, target.origin))
    if route is None and not isinstance(target, EnvironmentDestination):
        raise InputError("This service is no longer approved.", 403)
    networks, demo = route or ((), False)
    if guest:
        networks = ()
    values = {**collection_variables, **target.variables}

    def substitute(value, *, encode=False):
        def replace(match):
            key = match[1]
            if key not in values:
                raise InputError(f"Set a value for {{{{{key}}}}} before sending.")
            content = values[key]
            return quote(content, safe="") if encode else content
        return PLACEHOLDER.sub(replace, value)

    path = data["path"].strip()
    if path.startswith("{{baseUrl}}"):
        path = path[len("{{baseUrl}}"):] or "/"
    if not path.startswith("/"):
        raise InputError("Use a relative URL like /api/products or a URL that starts with an environment variable.")
    path, _, query = path.partition("?")
    path = substitute(path, encode=True)
    if path.startswith("//") or "\\" in path or "#" in path or "#" in query or any(ord(char) < 32 for char in path + query):
        raise InputError("Use a relative path without fragments or control characters.")
    query_rows = [(substitute(key), substitute(value)) for key, value in parse_qsl(query, keep_blank_values=True)]
    query_rows += [
        (substitute(row["key"]), substitute(row["value"])) for row in data["params"] if row["enabled"] and row["key"]
    ]
    if guest and any(sensitive_name(key) and value for key, value in query_rows):
        raise InputError("Guest requests cannot send credentials in query parameters.", 403)
    url = str(httpx.URL(target.origin + base_path + path, params=query_rows))
    if len(url) > 12000:
        raise InputError("The resolved URL is too long.")

    credentials = service_credentials(target) if route is not None and not guest else {}
    managed = {name.lower() for name in credentials}
    headers = []
    for row in data["headers"]:
        if not row["enabled"] or not row["key"]:
            continue
        name, value = row["key"], substitute(row["value"])
        if name.lower() in managed or sensitive_name(name):
            continue
        if not safe_header_value(value):
            raise InputError(f"The value for {name} must be printable ASCII.")
        headers.append((name, value))

    body_data = data["body"]
    body, content_type = "", ""
    if body_data["mode"] in ("json", "raw"):
        body = substitute(body_data["raw"])
        if body_data["mode"] == "json":
            try:
                json.loads(body)
            except (ValueError, RecursionError) as exc:
                raise InputError("The request body is not valid JSON after resolving variables.") from exc
            content_type = "application/json"
        else:
            content_type = "text/plain; charset=utf-8"
    elif body_data["mode"] == "urlencoded":
        body = urlencode([
            (substitute(row["key"]), substitute(row["value"])) for row in body_data["fields"]
            if row["enabled"] and row["key"]
        ])
        content_type = "application/x-www-form-urlencoded"
    if len(body.encode()) > MAX_BODY or sum(len(name) + len(value) for name, value in headers) > 32 * 1024:
        raise InputError("The resolved request is too large.")
    if content_type and "content-type" not in managed and not any(key.lower() == "content-type" for key, _ in headers):
        headers.append(("Content-Type", content_type))
    return PreparedRun(target, data["method"], url, headers, body, credentials, networks, demo)


def curl_command(prepared):
    quote_arg = shlex.quote
    args = ["curl --globoff"]
    args.append("--head" if prepared.method == "HEAD" and not prepared.body else f"--request {prepared.method}")
    args.append(f"--url {quote_arg(prepared.url)}")
    for name, value in prepared.headers:
        header = f"{name}: {value}" if value else f"{name};"
        args.append(f"--header {quote_arg(header)}")
    separator = " \\\n  "
    if not prepared.body:
        return separator.join(args)
    if len(prepared.body.encode()) <= 96 * 1024:
        args.append(f"--data-raw {quote_arg(prepared.body)}")
        return separator.join(args)
    # A large body can exceed a shell's per-argument limit. Send chunks through stdin.
    chunks = (quote_arg(prepared.body[start:start + 16000]) for start in range(0, len(prepared.body), 16000))
    args.append("--data-binary @-")
    return separator.join(["printf '%s'", *chunks]) + " | \\\n" + separator.join(args)


def redact(content, credentials):
    for value in credentials.values():
        content = content.replace(value, "[redacted]")
        if value.lower().startswith(("bearer ", "basic ")):
            content = content.replace(value.split(" ", 1)[1], "[redacted]")
    return content


def send(prepared):
    if not RUN_SLOTS.acquire(blocking=False):
        raise InputError("The runner is busy. Please try again in a moment.", 429)
    try:
        return send_bounded(prepared)
    finally:
        RUN_SLOTS.release()


def send_bounded(prepared):
    start = time.monotonic()
    parsed = urlsplit(prepared.target.origin)
    ip = resolve_origin(parsed, prepared.networks, prepared.demo)
    try:
        tls = ssl.create_default_context()
        if settings.RUNNER_CA_FILE:
            tls.load_verify_locations(cafile=settings.RUNNER_CA_FILE)
    except OSError as exc:
        raise InputError("The server could not load the trusted CA bundle.", 503) from exc
    remaining = 15 - (time.monotonic() - start)
    if remaining <= 0:
        raise InputError("The service took too long to respond.", 504)
    try:
        return asyncio.run(transfer(prepared, parsed, ip, tls, start, remaining))
    except (TimeoutError, httpx.TimeoutException) as exc:
        raise InputError("The service took too long to respond.", 504) from exc
    except httpx.HTTPError as exc:
        raise InputError("Could not connect to the service or read its response.", 502) from exc


async def transfer(prepared, parsed, ip, tls, start, remaining):
    # Connect to the validated address rather than resolving the hostname a second time.
    url = httpx.URL(prepared.url).copy_with(host=str(ip))
    headers = [
        ("Host", parsed.netloc), ("Accept-Encoding", "identity"),
        *prepared.headers, *prepared.credentials.items(),
    ]
    async with asyncio.timeout(remaining), httpx.AsyncClient(
        verify=tls, trust_env=False, timeout=httpx.Timeout(5.0, connect=4.0),
    ) as client:
        request = client.build_request(prepared.method, url, headers=headers, content=prepared.body.encode())
        request.extensions["sni_hostname"] = parsed.hostname
        response = await client.send(request, stream=True, follow_redirects=False)
        content = bytearray()
        truncated = False
        if response.headers.get("Content-Encoding", "identity").lower() not in ("", "identity"):
            notice = "The service returned a compressed response despite requesting plain content."
        else:
            notice = ""
            async for chunk in response.aiter_raw():
                available = MAX_RESPONSE - len(content)
                content.extend(chunk[:available])
                if len(chunk) > available:
                    truncated = True
                    break
        encoding = response.encoding or "utf-8"
        try:
            body = content.decode(encoding, errors="replace")
        except (LookupError, UnicodeError):
            body = content.decode("utf-8", errors="replace")
        if truncated and prepared.credentials:
            # A secret echoed at the truncation boundary may have no complete match to redact.
            body = body[:-max(map(len, prepared.credentials.values()))]
        return {
            "status": response.status_code, "reason": redact(response.reason_phrase, prepared.credentials),
            "elapsed_ms": round((time.monotonic() - start) * 1000),
            "size": len(content), "body": redact(body, prepared.credentials), "truncated": truncated,
            "notice": notice,
            "headers": [
                [key, redact(value, prepared.credentials)] for key, value in response.headers.multi_items()
                if not sensitive_name(key)
            ],
        }
