import json
from collections import Counter
from urllib.parse import parse_qsl

from django.db import transaction

from .definitions import (
    HEADER, MAX_BODY, METHODS, VARIABLE, InputError, blocked_header, definition, sensitive_name, validate_json_text,
)
from .models import Collection, Item

SCHEMAS = {
    "https://schema.getpostman.com/json/collection/v2.1.0/collection.json",
    "https://schema.getpostman.com/json/collection/v2.0.0/collection.json",
}
MAX_FILE = 24 * 1024 * 1024
MAX_DEPTH = 18
MAX_ITEMS = 3000


def description(value):
    if isinstance(value, dict):
        value = value.get("content")
    return value[:3000] if isinstance(value, str) else ""


def read_export(file):
    if not file:
        raise InputError("Choose a Postman collection JSON file.")
    if file.size > MAX_FILE:
        raise InputError("Choose a collection under 24 MiB.", 413)
    try:
        data = json.load(file)
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise InputError("The selected file does not contain valid JSON.") from exc
    if not isinstance(data, dict) or not isinstance(data.get("info"), dict):
        raise InputError("The selected file is not a Postman collection.")
    schema = data["info"].get("schema")
    if not isinstance(schema, str) or schema not in SCHEMAS:
        raise InputError("Export the collection from Postman as Collection v2.1 or v2.0.")
    validate_json_text(data)
    return data


def imported_route(path):
    if not path:
        return None
    if path.startswith("/") and not path.startswith("//"):
        return "(Relative paths)", path
    scheme, separator, address = path.partition("://")
    if not separator:
        address = path
    host, separator_path, relative = address.partition("/")
    if not host:
        return None
    origin = f"{scheme}://{host}" if separator else host
    return origin, "/" + relative if separator_path else "/"


class CollectionImport:
    def __init__(self, data):
        info = data["info"]
        self.collection = Collection(
            name=self.display_name(info.get("name"), "Imported collection"),
            description=description(info.get("description")),
        )
        self.items = []
        self.counts = Counter()
        self.warnings = Counter()
        self.sources = Counter()
        self.collection.variables = self.variables(data.get("variable", []))
        self.extras(data)
        self.tree = self.walk(data.get("item"), None, 0)

    @staticmethod
    def display_name(value, fallback):
        return value.strip()[:150] if isinstance(value, str) and value.strip() else fallback

    def extras(self, node):
        if isinstance(node.get("event"), list):
            self.warnings["Postman script hooks left out"] += len(node["event"])
        if isinstance(node.get("response"), list):
            self.warnings["Saved response examples left out"] += len(node["response"])
        auth = node.get("auth")
        if isinstance(auth, dict) and auth.get("type") != "noauth":
            self.warnings["Postman auth settings left out"] += 1

    def variables(self, rows):
        result = {}
        if not isinstance(rows, list):
            return result
        for row in rows[:150]:
            if not isinstance(row, dict) or row.get("disabled"):
                continue
            key = row.get("key", row.get("id", ""))
            if not isinstance(key, str) or not VARIABLE.fullmatch(key) or key.lower() == "baseurl":
                continue
            if sensitive_name(key) or row.get("type") == "secret":
                self.warnings["Credential fields cleared"] += 1
                continue
            value = row.get("value")
            if isinstance(value, (str, int, float, bool)):
                result[key] = str(value)[:4000]
        return result

    def rows(self, rows, *, header=False):
        result = []
        if not isinstance(rows, list):
            return result
        for row in rows[:150]:
            if not isinstance(row, dict):
                continue
            key = row.get("key")
            if not isinstance(key, str):
                continue
            key = key.strip()[:250]
            if header and (not HEADER.fullmatch(key) or blocked_header(key)):
                self.warnings["Managed or invalid headers left out"] += 1
                continue
            value = row.get("value")
            value = "" if value is None else str(value)[:16000]
            if key and sensitive_name(key) and value:
                self.warnings["Credential fields cleared"] += 1
                value = ""
                row = {**row, "disabled": True}
            if header:
                value = "".join(char for char in value if 32 <= ord(char) <= 126 or char == "\t")
            result.append({"key": key, "value": value, "enabled": not row.get("disabled")})
        return result

    def url(self, value):
        structured = value if isinstance(value, dict) else {}
        raw = structured.get("raw", "") if structured else value
        if not isinstance(raw, str):
            raw = ""
        if not raw and structured.get("host"):
            host = structured["host"]
            path = structured.get("path", [])
            host = ".".join(map(str, host)) if isinstance(host, list) else str(host)
            path = "/".join(map(str, path)) if isinstance(path, list) else str(path)
            scheme = structured.get("protocol")
            raw = f"{scheme}://{host}/{path}" if scheme else f"{host}/{path}"
        raw, _, _fragment = raw.partition("#")
        path, _, query = raw.partition("?")
        prefix, separator, address = path.partition("://")
        if separator and "@" in address.split("/", 1)[0]:
            path = prefix + separator + address.split("/", 1)[0].rsplit("@", 1)[1]
            if "/" in address:
                path += "/" + address.split("/", 1)[1]
            self.warnings["URL credentials cleared"] += 1
        query_rows = structured.get("query")
        if not isinstance(query_rows, list):
            query_rows = [{"key": key, "value": value} for key, value in parse_qsl(query, keep_blank_values=True)]
        path_variables = structured.get("variable")
        for variable in path_variables if isinstance(path_variables, list) else ():
            if isinstance(variable, dict) and isinstance(variable.get("key"), str):
                name = variable["key"]
                path = "/".join(
                    "{{" + name + "}}" if segment == ":" + name else segment for segment in path.split("/")
                )
                self.warnings["Path variables require environment values"] += 1
        if path.startswith("{{") and not path.startswith("{{baseUrl}}/"):
            self.warnings["URL variables need matching environment values"] += 1
        route = imported_route(path)
        if route:
            self.sources[route[0]] += 1
        return path[:8000], self.rows(query_rows)

    def sanitize_json(self, value):
        if isinstance(value, list):
            return [self.sanitize_json(child) for child in value]
        if isinstance(value, dict):
            cleaned = {}
            for key, child in value.items():
                if sensitive_name(key) and child not in ("", None):
                    self.warnings["Credential fields cleared"] += 1
                    cleaned[key] = ""
                else:
                    cleaned[key] = self.sanitize_json(child)
            return cleaned
        return value

    def body(self, source):
        if not isinstance(source, dict) or source.get("disabled"):
            return {"mode": "none"}
        mode = source.get("mode")
        if mode == "urlencoded":
            return {"mode": "urlencoded", "fields": self.rows(source.get("urlencoded"))}
        if mode == "raw":
            raw = source.get("raw")
            if not isinstance(raw, str) or len(raw.encode()) > MAX_BODY:
                self.warnings["Oversize or invalid bodies left out"] += 1
                return {"mode": "none"}
            options = source.get("options") or {}
            raw_options = options.get("raw") or {} if isinstance(options, dict) else {}
            is_json = isinstance(raw_options, dict) and raw_options.get("language") == "json"
            if is_json or raw.lstrip().startswith(("{", "[")):
                before = self.warnings["Credential fields cleared"]
                try:
                    cleaned = self.sanitize_json(json.loads(raw))
                except (ValueError, RecursionError):
                    cleaned = None
                if self.warnings["Credential fields cleared"] > before:
                    raw = json.dumps(cleaned, indent=2, ensure_ascii=False)
                    if len(raw.encode()) > MAX_BODY:
                        self.warnings["Oversize or invalid bodies left out"] += 1
                        return {"mode": "none"}
            return {"mode": "json" if is_json else "raw", "raw": raw}
        if mode:
            self.warnings["Unsupported body formats left out"] += 1
        return {"mode": "none"}

    def request(self, node):
        if isinstance(node, str):
            node = {"url": node}
        if not isinstance(node, dict):
            raise InputError("A request entry in the collection is invalid.")
        self.extras(node)
        path, query = self.url(node.get("url"))
        method = str(node.get("method", "GET")).upper()
        if method not in METHODS:
            raise InputError("The collection contains an unsupported HTTP method.")
        return definition({
            "path": path, "params": query, "method": method, "headers": self.rows(node.get("header"), header=True),
            "body": self.body(node.get("body")), "notes": description(node.get("description")),
        })

    def walk(self, nodes, parent, depth):
        if depth > MAX_DEPTH or not isinstance(nodes, list):
            raise InputError("The collection tree is invalid or contains more than 18 nested levels.")
        tree = []
        for position, node in enumerate(nodes):
            if len(self.items) >= MAX_ITEMS:
                raise InputError("Collections may contain up to 3,000 folders and requests.")
            if not isinstance(node, dict):
                raise InputError("An item in the collection is invalid.")
            folder = "item" in node
            name = self.display_name(node.get("name"), "Untitled folder" if folder else "Untitled request")
            item = Item(
                name=name, collection=self.collection, parent=parent, position=position,
                kind=Item.Kind.FOLDER if folder else Item.Kind.REQUEST,
                definition={} if folder else self.request(node.get("request")),
            )
            self.extras(node)
            self.items.append(item)
            self.counts["folders" if folder else "requests"] += 1
            branch = {"name": name, "kind": item.kind}
            if folder:
                branch["children"] = self.walk(node["item"], item, depth + 1)
            else:
                branch["method"] = item.definition["method"]
            tree.append(branch)
        return tree

    def preview(self):
        return {
            "name": self.collection.name, "counts": dict(self.counts), "tree": self.tree,
            "warnings": {key: count for key, count in self.warnings.items() if count}, "sources": dict(self.sources),
        }

    @transaction.atomic
    def save(self, mappings):
        for item in self.items:
            if item.kind == Item.Kind.REQUEST:
                route = imported_route(item.definition["path"])
                if route and route[0] in mappings:
                    item.definition.update({"service": mappings[route[0]], "path": route[1]})
        self.collection.save()
        Item.objects.bulk_create(self.items, batch_size=250)
        return self.collection
