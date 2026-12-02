import json
import re

METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS")
MAX_BODY = 256 * 1024
VARIABLE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.-]{0,79}$")
HEADER = re.compile(r"^[!#$%&'*+.^_`|~0-9A-Za-z-]+$")
INVALID_TEXT = re.compile("[\x00\ud800-\udfff]")
FORBIDDEN_HEADERS = {
    "accept-encoding", "connection", "content-length", "expect", "forwarded", "host",
    "keep-alive", "origin", "referer", "te", "trailer", "transfer-encoding", "upgrade",
    "x-original-url", "x-rewrite-url", "x-http-method-override", "x-method-override",
}


class InputError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def text(value, label, limit, required=True):
    if not isinstance(value, str):
        raise InputError(f"{label} must be text.")
    value = value.strip()
    if required and not value:
        raise InputError(f"{label} is required.")
    if len(value) > limit:
        raise InputError(f"{label} must be at most {limit} characters.")
    return value


def sensitive_name(name):
    value = re.sub(r"[^a-z0-9]", "", name.lower())
    return any(piece in value for piece in (
        "authorization", "cookie", "password", "passwd", "apikey", "secret", "credential",
        "accesstoken", "refreshtoken", "clienttoken", "paymenttoken", "bearertoken", "sessionid",
        "privatekey", "cardnumber", "creditcard", "cardsecuritycode",
    )) or value in {"token", "tokenid", "xauthtoken", "auth", "cvv", "cvc", "pin"}


def blocked_header(name):
    value = name.lower()
    return value in FORBIDDEN_HEADERS or value.startswith(("proxy-", "x-forwarded-", "sec-"))


def safe_header_value(value):
    return all(32 <= ord(char) <= 126 or char == "\t" for char in value)


def pairs(value, label):
    if not isinstance(value, list) or len(value) > 150:
        raise InputError(f"{label} must contain at most 150 rows.")
    rows = []
    for row in value:
        if not isinstance(row, dict) or not isinstance(row.get("value", ""), str):
            raise InputError(f"Invalid {label.lower()} row.")
        key = text(row.get("key", ""), label, 250, required=False)
        content = row.get("value", "")
        if len(content) > 16000:
            raise InputError(f"A {label.lower()} value is too long.")
        rows.append({"key": key, "value": content, "enabled": row.get("enabled") is not False})
    return rows


# A migrated environment can contain 150 personal variables, 150 old service defaults, and baseUrl.
PERSONAL_VARIABLE_LIMIT = 301


def variables(value, *, allow_base_url=False):
    limit = PERSONAL_VARIABLE_LIMIT if allow_base_url else 150
    if not isinstance(value, dict) or len(value) > limit:
        raise InputError(f"Variables must be an object with at most {limit} entries.")
    checked = {}
    for key, content in value.items():
        if not VARIABLE.fullmatch(key):
            raise InputError("Use variable names like baseUrl or store_code.")
        if not allow_base_url and key.lower() == "baseurl":
            raise InputError("Set baseUrl in your personal environment.")
        if sensitive_name(key):
            raise InputError("Put credentials in the server's secret configuration.")
        if not isinstance(content, str) or len(content) > 4000:
            raise InputError("Variable values must be strings of at most 4000 characters.")
        checked[key] = content
    return checked


def definition(value):
    if not isinstance(value, dict):
        raise InputError("Invalid request definition.")
    method = text(value.get("method", "GET"), "Method", 16).upper()
    if method not in METHODS:
        raise InputError("Choose a supported HTTP method.")
    body = value.get("body", {})
    if not isinstance(body, dict):
        raise InputError("Invalid request body.")
    mode = body.get("mode", "none")
    if mode not in ("none", "json", "raw", "urlencoded"):
        raise InputError("Choose a supported body format.")
    raw = body.get("raw", "")
    if not isinstance(raw, str) or len(raw.encode()) > MAX_BODY:
        raise InputError("The request body is too large (maximum 256 KiB).")
    headers = pairs(value.get("headers", []), "Headers")
    for row in headers:
        if row["key"] and (not HEADER.fullmatch(row["key"]) or blocked_header(row["key"])):
            raise InputError(f"Header {row['key']} cannot be set here.")
        if row["value"] and not safe_header_value(row["value"]):
            raise InputError("Use printable ASCII characters in header values.")
        if sensitive_name(row["key"]) and row["value"]:
            raise InputError("Use a configured service credential instead of saving an auth header.")
    return {
        "method": method,
        "path": text(value.get("path", ""), "URL or path", 8000, required=False),
        "service": text(value.get("service", ""), "Service", 50, required=False),
        "params": pairs(value.get("params", []), "Query parameters"),
        "headers": headers,
        "body": {"mode": mode, "raw": raw, "fields": pairs(body.get("fields", []), "Form fields")},
        "ticket": text(value.get("ticket", ""), "Ticket", 400, required=False),
        "notes": text(value.get("notes", ""), "Notes", 3000, required=False),
    }


def object_body(raw):
    try:
        data = json.loads(raw, parse_constant=lambda _: None)
        if not isinstance(data, dict):
            raise ValueError("Not an object")
        validate_json_text(data)
        return data
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise InputError("Expected a valid JSON object.") from exc


def validate_json_text(data):
    pending = [data]
    while pending:
        value = pending.pop()
        if isinstance(value, dict):
            pending.extend(value.keys())
            pending.extend(value.values())
        elif isinstance(value, list):
            pending.extend(value)
        elif isinstance(value, str) and INVALID_TEXT.search(value):
            raise InputError("The JSON file contains invalid Unicode or null characters.")
