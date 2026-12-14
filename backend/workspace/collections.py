import re
import uuid
from urllib.parse import parse_qsl

from django.db import transaction
from django.db.models import Max
from django.http import JsonResponse

from .api import api, audit, consume_quota, data, is_guest
from .definitions import InputError, definition, object_body, sensitive_name, text, variables
from .models import Collection, Item, Target
from .postman import MAX_DEPTH, MAX_ITEMS, CollectionImport, read_export
from .runner import URL_SCHEME, approved_targets


def identifier(value, label):
    try:
        return uuid.UUID(str(value))
    except ValueError as exc:
        raise InputError(f"Choose a valid {label}.") from exc


def collection_summary(collection):
    return {
        "id": collection.pk, "name": collection.name, "description": collection.description,
        "variables": collection.variables, "updated_at": collection.updated_at.isoformat(),
    }


def guest_ticket_ids(reference):
    # A reference can contain an internal URL or free text. Expose only the IDs.
    if re.fullmatch(r"[0-9]+", reference):
        return reference
    ids = re.findall(r"\b[A-Za-z][A-Za-z0-9_]*-[0-9]+\b", reference)
    return ", ".join(dict.fromkeys(value.upper() for value in ids))


def item_summary(item, *, guest):
    summary = {
        "id": item.pk, "collection": item.collection_id, "parent": item.parent_id, "kind": item.kind,
        "name": item.name, "method": item.definition.get("method", ""), "revision": item.revision,
        "updated_at": item.updated_at, "position": item.position,
    }
    ticket = item.definition.get("ticket", "")
    if guest:
        ticket = guest_ticket_ids(ticket)
    if ticket:
        summary["ticket"] = ticket
    return summary


def item_detail(item):
    return {**item_summary(item, guest=False), "definition": item.definition}


def collection_or_error(collection_id, *, locked=False):
    queryset = Collection.objects.select_for_update() if locked else Collection.objects
    collection = queryset.filter(pk=collection_id).first()
    if not collection:
        raise InputError("This collection no longer exists.", 404)
    return collection


def guest_request_detail(item):
    summary = item_summary(item, guest=True)
    saved = definition(item.definition)
    path, _, query = saved["path"].partition("#")[0].partition("?")
    scheme = URL_SCHEME.match(path)
    if scheme or path.startswith("//"):
        prefix = scheme[0] if scheme else "//"
        authority, slash, suffix = path[len(prefix):].partition("/")
        path = prefix + authority.rsplit("@", 1)[-1] + slash + suffix
    if query and not any(sensitive_name(key) for key, _ in parse_qsl(query, keep_blank_values=True)):
        path += "?" + query
    saved["path"] = path
    saved["body"] = {"mode": saved["body"]["mode"], "raw": "", "fields": []}
    saved["notes"] = ""
    saved["ticket"] = summary.get("ticket", "")
    for name in ("headers", "params"):
        saved[name] = [row for row in saved[name] if row["enabled"] and row["key"] and not sensitive_name(row["key"])]
    return {**summary, "definition": saved}


@api("GET", "POST", guest=("GET",))
def collections(request):
    if request.method == "GET":
        summaries = [collection_summary(row) for row in Collection.objects.order_by("name", "id")]
        guest = is_guest(request)
        if guest:
            summaries = [{**row, "description": "", "variables": {}} for row in summaries]
        return JsonResponse({
            "collections": summaries,
            "items": [item_summary(item, guest=guest)
                      for item in Item.objects.order_by("position", "name", "id")],
        })
    payload = data(request)
    collection = Collection.objects.create(
        name=text(payload.get("name", ""), "Collection name", 150),
        description=text(payload.get("description", ""), "Description", 3000, required=False),
        variables=variables(payload.get("variables", {})),
    )
    return JsonResponse(collection_summary(collection), status=201)


@api("PATCH", "DELETE")
def change_collection(request, collection_id):
    payload = data(request)
    with transaction.atomic():
        collection = collection_or_error(collection_id, locked=True)
        if request.method == "DELETE":
            if payload.get("confirm") != collection.name:
                raise InputError("Type the collection name to confirm deletion.")
            collection.delete()
            return JsonResponse({"ok": True})
        if payload.get("updated_at") != collection.updated_at.isoformat():
            raise InputError("This collection changed. Refresh it before saving.", 409)
        collection.name = text(payload.get("name", collection.name), "Collection name", 150)
        collection.description = text(
            payload.get("description", collection.description), "Description", 3000, required=False,
        )
        collection.variables = variables(payload.get("variables", collection.variables))
        collection.save()
        return JsonResponse(collection_summary(collection))


def parent_for(collection, parent_value, item=None):
    if parent_value is None:
        return None
    parent = Item.objects.filter(
        collection=collection, pk=identifier(parent_value, "parent folder"), kind=Item.Kind.FOLDER,
    ).first()
    if not parent:
        raise InputError("Choose an existing folder in the same collection.")
    parents = Item.objects.filter(collection=collection).values_list("id", "parent_id")
    chain = dict(parents)
    depth = 0
    current = parent.pk
    while current is not None:
        if item and current == item.pk:
            raise InputError("A folder cannot be moved inside itself.")
        depth += 1
        current = chain[current]
    if item and item.kind == Item.Kind.FOLDER:
        descendants = {item.pk}
        while descendants:
            descendants = {child for child, ancestor in chain.items() if ancestor in descendants}
            if descendants:
                depth += 1
    if depth > MAX_DEPTH:
        raise InputError("The collection cannot contain more than 18 nested levels.")
    return parent


def next_position(collection, parent):
    current = Item.objects.filter(collection=collection, parent=parent).aggregate(largest=Max("position"))["largest"]
    return current + 1 if current is not None else 0


@api("POST")
def create_item(request):
    payload = data(request)
    kind = payload.get("kind")
    if kind not in Item.Kind.values:
        raise InputError("Choose a folder or a request.")
    collection_id = identifier(payload.get("collection"), "collection")
    with transaction.atomic():
        collection = collection_or_error(collection_id, locked=True)
        if collection.items.count() >= MAX_ITEMS:
            raise InputError("A collection can hold up to 3,000 folders and requests.")
        parent = parent_for(collection, payload.get("parent"))
        item = Item.objects.create(
            collection=collection, parent=parent, position=next_position(collection, parent), kind=kind,
            name=text(payload.get("name", ""), "Name", 150),
            definition=definition(payload.get("definition", {})) if kind == Item.Kind.REQUEST else {},
        )
    return JsonResponse(item_detail(item), status=201)


@api("GET", "PATCH", "DELETE", guest=("GET",))
def change_item(request, item_id):
    item = Item.objects.filter(pk=item_id).first()
    if not item:
        raise InputError("This item was removed from the collection.", 404)
    if request.method == "GET":
        if is_guest(request) and item.kind == Item.Kind.REQUEST:
            return JsonResponse(guest_request_detail(item))
        return JsonResponse(item_detail(item))
    payload = data(request)
    with transaction.atomic():
        collection = collection_or_error(item.collection_id, locked=True)
        item = collection.items.filter(pk=item_id).first()
        if not item:
            raise InputError("This item was removed from the collection.", 404)
        if str(item.revision) != payload.get("revision"):
            raise InputError("Someone else changed this item. Reload it before trying again.", 409)
        if request.method == "DELETE":
            if payload.get("confirm") != item.name:
                raise InputError("Type the item name to confirm deletion.")
            item.delete()
            return JsonResponse({"ok": True})
        if "parent" in payload:
            parent = parent_for(collection, payload["parent"], item)
            if item.parent_id != (parent.pk if parent else None):
                item.position = next_position(collection, parent)
                item.parent = parent
        item.name = text(payload.get("name", item.name), "Name", 150)
        if item.kind == Item.Kind.REQUEST and "definition" in payload:
            item.definition = definition(payload["definition"])
        item.revision = uuid.uuid4()
        item.save()
    return JsonResponse(item_detail(item))


@api("POST")
def import_collection(request):
    consume_quota("import", request.user.pk, 12, 60)
    if request.content_type != "multipart/form-data":
        raise InputError("Upload the collection as a JSON file.", 415)
    imported = CollectionImport(read_export(request.FILES.get("file")))
    if request.POST.get("commit") != "true":
        return JsonResponse(imported.preview())
    mappings = object_body(request.POST.get("mappings", "{}"))
    routes = approved_targets()
    allowed = {
        target.service for target in Target.objects.filter(environment="staging")
        if (target.environment, target.origin) in routes
    }
    if any(source not in imported.sources or not isinstance(service, str) or service not in allowed
           for source, service in mappings.items()):
        raise InputError("Map each URL only to a service approved for Staging.")
    collection = imported.save(mappings)
    audit(request.user, "collection.imported", collection_id=str(collection.pk), **imported.counts)
    return JsonResponse({"collection": collection_summary(collection), **imported.preview()}, status=201)
