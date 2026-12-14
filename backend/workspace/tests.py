import json
import shlex
import socket
from unittest.mock import patch
from urllib.parse import urlsplit

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from django_otp.oath import TOTP
from django_otp.plugins.otp_totp.models import TOTPDevice

from .definitions import InputError, definition
from .models import AuditEvent, Collection, Item, PersonalEnvironment, Target, User
from .runner import prepare, resolve_origin

TEST_PASSWORD = "Workspace fixtures rock 2026!"
ROUTES = [
    {"environment": "staging", "origin": "https://staging.example.test", "networks": ["10.10.0.0/24"]},
    {"environment": "production", "origin": "https://production.example.test"},
]


@override_settings(APPROVED_TARGETS=ROUTES, PRODUCTION_ENABLED=True)
class WorkspaceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_user(username="test-admin", password=TEST_PASSWORD, role=User.Role.ADMIN)
        cls.editor = User.objects.create_user(username="test-editor", password=TEST_PASSWORD)
        cls.staging = Target.objects.create(service="inventory", environment="staging", origin=ROUTES[0]["origin"])
        cls.production = Target.objects.create(service="inventory", environment="production", origin=ROUTES[1]["origin"])
        cls.collection = Collection.objects.create(name="Catalog")

    def sign_in(self, user, client=None):
        client = client or self.client
        response = client.post("/api/login/", {"username": user.username, "password": TEST_PASSWORD}, content_type="application/json")
        self.assertEqual(response.status_code, 200)
        return client

    def write(self, path, payload, method="post", client=None):
        sender = getattr(client or self.client, method)
        return sender(f"/api/{path}/", payload, content_type="application/json")

    def test_authentication_and_csrf(self):
        client = Client(enforce_csrf_checks=True)
        self.assertEqual(client.get("/api/collections/").status_code, 401)
        self.assertEqual(self.write("login", {}, client=client).status_code, 403)
        self.assertEqual(client.get("/api/session/").status_code, 200)
        response = client.post("/api/login/", {"username": self.editor.username, "password": TEST_PASSWORD},
                               content_type="application/json", HTTP_X_CSRFTOKEN=client.cookies["elryan_csrf"].value)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(client.get("/api/collections/").status_code, 200)

    def test_theme_preference_is_private_and_persists_across_sessions(self):
        self.assertEqual(self.write("preferences", {"theme": "dark"}, "patch").status_code, 401)
        self.sign_in(self.editor)
        self.assertEqual(self.client.get("/api/session/").json()["theme"], "light")
        self.assertEqual(self.write("preferences", {"theme": "invalid"}, "patch").status_code, 400)
        self.assertEqual(self.write("preferences", {"theme": "dark"}, "patch").json(), {"theme": "dark"})
        self.assertEqual(self.write("logout", {}).status_code, 200)
        self.assertEqual(self.client.get("/api/session/").json()["theme"], "light")

        other = self.sign_in(self.admin, Client())
        self.assertEqual(other.get("/api/session/").json()["theme"], "light")
        again = self.sign_in(self.editor, Client())
        self.assertEqual(again.get("/api/session/").json()["theme"], "dark")
        self.assertEqual(self.write("preferences", {"theme": "light"}, "patch", again).status_code, 200)
        self.assertEqual(again.get("/api/session/").json()["theme"], "light")

    def test_guest_theme_is_saved_only_for_that_session(self):
        guest = Client()
        other = Client()
        self.assertEqual(self.write("guest", {"theme": "invalid"}, client=guest).status_code, 400)
        self.assertEqual(self.write("guest", {}, client=guest).status_code, 200)
        self.assertEqual(guest.get("/api/session/").json()["theme"], "light")
        self.assertEqual(self.write("guest", {"theme": "dark"}, client=other).status_code, 200)
        self.assertEqual(other.get("/api/session/").json()["theme"], "dark")
        self.assertEqual(self.write("preferences", {"theme": "light"}, "patch", other).status_code, 200)
        self.assertEqual(self.write("preferences", {"theme": "dark"}, "patch", guest).json(), {"theme": "dark"})
        self.assertEqual(guest.get("/api/session/").json()["theme"], "dark")
        self.assertEqual(other.get("/api/session/").json()["theme"], "light")
        self.sign_in(self.editor, guest)
        session = guest.get("/api/session/").json()
        self.assertFalse(session["guest"])
        self.assertEqual(session["theme"], "light")

    def test_guest_lists_all_collections_and_requests_with_only_shared_environments(self):
        admin = self.sign_in(self.admin, Client())
        editor = self.sign_in(self.editor, Client())
        guest = Client(enforce_csrf_checks=True)
        guest.get("/api/session/")
        self.assertEqual(guest.get("/api/collections/").status_code, 401)
        self.assertEqual(self.write("guest", {}, client=guest).status_code, 403)
        entered = guest.post("/api/guest/", HTTP_X_CSRFTOKEN=guest.cookies["elryan_csrf"].value)
        self.assertEqual(entered.status_code, 200)
        self.assertTrue(guest.get("/api/session/").json()["guest"])
        # The mutating requests below are authenticated as a Guest with a valid CSRF token.
        guest.defaults["HTTP_X_CSRFTOKEN"] = guest.cookies["elryan_csrf"].value

        folder = Item.objects.create(collection=self.collection, kind=Item.Kind.FOLDER, name="Catalog")
        listing = Item.objects.create(
            collection=self.collection, parent=folder, kind=Item.Kind.REQUEST,
            name="List stock", definition=definition({
                "path": "/stock", "body": {"mode": "none", "raw": "unused private draft"},
                "headers": [{"key": "X-Test", "value": "unused value", "enabled": False}],
            }),
        )
        reference = "https://internal.example.test/browse/abc-123?view=private (ABC-123, EL-3181)"
        change = Item.objects.create(
            collection=self.collection, kind=Item.Kind.REQUEST,
            name="Change stock", definition=definition({
                "path": "https://name:placeholder@staging.example.test/stock?token=credential",
                "method": "POST", "body": {"mode": "json", "raw": '{"password":"fixture"}'},
                "params": [{"key": "apiKey", "value": "fixture"}, {"key": "page", "value": "1"}],
                "notes": "Internal notes", "ticket": reference,
            }),
        )
        self.collection.variables = {"internal": "hidden"}
        self.collection.save()
        empty = Collection.objects.create(name="Empty collection", description="Private notes", variables={"internal": "hidden"})
        library = guest.get("/api/collections/").json()
        self.assertEqual({row["id"] for row in library["collections"]}, {str(self.collection.pk), str(empty.pk)})
        self.assertTrue(all(row["description"] == "" and row["variables"] == {} for row in library["collections"]))
        self.assertEqual({item["id"] for item in library["items"]}, {str(folder.pk), str(listing.pk), str(change.pk)})
        self.assertEqual({item["id"]: item["ticket"] for item in library["items"] if "ticket" in item},
                         {str(change.pk): "ABC-123, EL-3181"})
        for member in (admin, editor):
            items = member.get("/api/collections/").json()["items"]
            self.assertEqual({item["id"]: item["ticket"] for item in items if "ticket" in item},
                             {str(change.pk): reference})
        shown = guest.get(f"/api/items/{listing.pk}/")
        self.assertEqual(shown.status_code, 200)
        self.assertEqual(shown.json()["definition"]["body"]["raw"], "")
        self.assertEqual(shown.json()["definition"]["headers"], [])
        shown = guest.get(f"/api/items/{change.pk}/")
        self.assertEqual(shown.status_code, 200)
        self.assertNotIn("internal.example.test", shown.content.decode())
        public = shown.json()["definition"]
        self.assertEqual(public["method"], "POST")
        self.assertEqual(public["path"], "https://staging.example.test/stock")
        self.assertEqual(public["body"], {"mode": "json", "raw": "", "fields": []})
        self.assertEqual(public["params"], [{"key": "page", "value": "1", "enabled": True}])
        self.assertEqual(public["notes"], "")
        self.assertEqual(public["ticket"], "ABC-123, EL-3181")
        self.assertEqual(self.write(f"items/{change.pk}", {
            "revision": str(change.revision), "definition": {"ticket": "EL-9999"},
        }, "patch", guest).status_code, 403)
        change.refresh_from_db()
        self.assertEqual(change.definition["ticket"], reference)

        fields = {"name": "Staging", "variables": {"host": self.staging.origin}}
        self.assertEqual(self.write("personal-environments", {**fields, "shared": True}, client=editor).status_code, 403)
        shared = self.write("personal-environments", {**fields, "shared": True}, client=admin).json()
        self.assertEqual(shared["shared_base"], "host")
        own = self.write("personal-environments", {**fields, "name": "Editor private"}, client=editor).json()
        self.assertEqual(self.write("personal-environments", {
            "name": "Production", "variables": {"host": self.production.origin}, "shared": True,
        }, client=admin).status_code, 400)
        self.assertEqual({row["id"] for row in editor.get("/api/personal-environments/").json()["environments"]},
                         {own["id"], shared["id"]})
        self.assertEqual([row["id"] for row in guest.get("/api/personal-environments/").json()["environments"]], [shared["id"]])
        self.assertEqual(self.write(f"personal-environments/{shared['id']}", fields, "patch", editor).status_code, 404)
        updated = self.write(f"personal-environments/{shared['id']}", {
            **fields, "variables": {"host": self.staging.origin, "baseUrl": "https://new.example.test"}, "shared": True,
        }, "patch", admin)
        self.assertEqual(updated.json()["shared_base"], "host")
        for path in ["items", "collections", "import", "personal-environments", "personal-environments/import", "run/curl"]:
            with self.subTest(path=path):
                self.assertEqual(self.write(path, {}, client=guest).status_code, 403)
        self.assertEqual(self.write(f"personal-environments/{shared['id']}", {
            **fields, "shared": False,
        }, "patch", admin).status_code, 200)
        self.assertEqual(guest.get("/api/personal-environments/").json()["environments"], [])
        self.assertEqual(self.write("logout", {}, client=guest).status_code, 200)
        self.assertEqual(guest.get("/api/collections/").status_code, 401)

    def test_guest_runner_uses_the_saved_revision_and_shared_staging_url(self):
        item = Item.objects.create(
            collection=self.collection, kind=Item.Kind.REQUEST, name="List stock",
            definition=definition({"path": "/stock/{{locale}}"}),
        )
        blocked = Item.objects.create(
            collection=self.collection, kind=Item.Kind.REQUEST, name="Change stock",
            definition=definition({"method": "POST", "path": "/stock"}),
        )
        sensitive_query = Item.objects.create(
            collection=self.collection, kind=Item.Kind.REQUEST, name="Stock with credentials",
            definition=definition({"path": "/stock?{{queryKey}}=fixture"}),
        )
        profile = PersonalEnvironment.objects.create(
            owner=self.admin, name="Staging", shared_base="host",
            variables={"host": f"{self.staging.origin}/v1", "locale": "ar", "queryKey": "apiKey"},
        )
        guest = Client()
        self.assertEqual(self.write("guest", {}, client=guest).status_code, 200)
        payload = {"item": str(item.pk), "revision": str(item.revision), "personal_environment": str(profile.pk)}
        with (
            patch("workspace.environments.send", return_value={"status": 200}) as send,
            patch("workspace.runner.service_credentials") as credentials,
        ):
            self.assertEqual(self.write("run", {**payload, "definition": {"path": "/other"}}, client=guest).status_code, 400)
            self.assertEqual(self.write("run", {**payload, "revision": "stale"}, client=guest).status_code, 409)
            for request_item in (blocked, sensitive_query):
                with self.subTest(item=request_item.name):
                    self.assertEqual(self.write("run", {
                        **payload, "item": str(request_item.pk), "revision": str(request_item.revision),
                    }, client=guest).status_code, 403)
            send.assert_not_called()
            self.assertEqual(self.write("run", payload, client=guest).status_code, 200)
            prepared = send.call_args.args[0]
            self.assertEqual(prepared.url, f"{self.staging.origin}/v1/stock/ar")
            self.assertEqual(prepared.networks, ())
            self.assertEqual(prepared.credentials, {})
            credentials.assert_not_called()
            send.reset_mock()

            profile.variables["host"] = self.production.origin
            profile.save(update_fields=["variables"])
            self.assertEqual(self.write("run", payload, client=guest).status_code, 400)
            profile.shared_base = ""
            profile.save(update_fields=["shared_base"])
            self.assertEqual(self.write("run", payload, client=guest).status_code, 404)
            send.assert_not_called()

        editor = self.sign_in(self.editor, Client())
        changed = self.write(f"items/{item.pk}", {
            "revision": str(item.revision), "definition": {"path": "/other"},
        }, "patch", editor)
        self.assertEqual(changed.status_code, 200)
        shown = guest.get(f"/api/items/{item.pk}/")
        self.assertEqual(shown.status_code, 200)
        self.assertEqual(shown.json()["definition"]["path"], "/other")

    def test_editor_cannot_manage_users_or_production(self):
        self.sign_in(self.editor)
        targets = self.client.get("/api/targets/").json()
        self.assertEqual([target["environment"] for target in targets["targets"]], ["staging"])
        self.assertEqual(targets["approved"], [])
        self.assertEqual(self.client.get("/api/users/").status_code, 403)
        self.assertEqual(self.write(f"users/{self.admin.pk}", {}, "delete").status_code, 403)
        self.assertEqual(self.write(f"targets/{self.production.pk}", {}, "patch").status_code, 403)
        with patch("workspace.environments.send") as send:
            payload = {"environment": "production", "definition": {"path": "/catalog", "service": "inventory"}}
            self.assertEqual(self.write("run", payload).status_code, 403)
            self.assertEqual(self.write("run/preview", payload).status_code, 403)
            send.assert_not_called()

    def test_new_user_single_use_link_delete_and_restore_access_protection(self):
        self.sign_in(self.admin)
        response = self.write("users", {"username": "new-editor", "role": "editor", "name": "New Editor"})
        self.assertEqual(response.status_code, 201)
        payload = response.json()
        new_client = Client()
        setup = {"token": payload["invite"], "password": TEST_PASSWORD}
        self.assertEqual(self.write("activate", setup, client=new_client).status_code, 200)
        self.assertEqual(self.write("activate", setup, client=Client()).status_code, 404)
        self.assertEqual(new_client.get("/api/session/").json()["user"]["username"], "new-editor")
        user_id = payload["user"]["id"]
        self.assertEqual(self.write(f"users/{user_id}", {"confirm": "wrong"}, "delete").status_code, 400)
        self.assertEqual(self.write(f"users/{user_id}", {"confirm": "new-editor"}, "delete").status_code, 200)
        self.assertIsNone(new_client.get("/api/session/").json()["user"])
        self.assertFalse(User.objects.filter(pk=user_id).exists())
        self.assertEqual(AuditEvent.objects.get(action="user.deleted").actor, self.admin)
        self.assertTrue(Collection.objects.filter(pk=self.collection.pk).exists())
        self.assertEqual(self.write(f"users/{self.admin.pk}", {"role": "editor"}, "patch").status_code, 409)
        self.assertEqual(self.write(f"users/{self.admin.pk}", {"confirm": self.admin.username}, "delete").status_code, 409)

    def test_collection_changes_and_revision_conflict(self):
        self.sign_in(self.editor)
        collection = self.client.get("/api/collections/").json()["collections"][0]
        self.assertEqual(self.write(f"collections/{collection['id']}", {
            "name": "Catalog APIs", "updated_at": collection["updated_at"],
        }, "patch").status_code, 200)
        root = str(self.collection.pk)
        folder = self.write("items", {"kind": "folder", "name": "Products", "collection": root}).json()
        new = self.write("items", {"kind": "request", "name": "List", "parent": folder["id"], "collection": root}).json()
        updated = self.write(f"items/{new['id']}", {"revision": new["revision"], "definition": {"path": "/products"}}, "patch")
        self.assertEqual(updated.status_code, 200)
        duplicate = self.write(f"items/{new['id']}", {"revision": new["revision"], "name": "Outdated"}, "patch")
        self.assertEqual(duplicate.status_code, 409)
        child = self.write("items", {"kind": "folder", "name": "Variants", "parent": folder["id"], "collection": root}).json()
        self.assertEqual(self.write(f"items/{folder['id']}", {"parent": child["id"], "revision": folder["revision"]}, "patch").status_code, 400)
        self.assertEqual(self.write(f"items/{new['id']}", {"revision": updated.json()["revision"], "parent": None}, "patch").json()["parent"], None)

    def test_import_preview_preserves_structure_and_maps_service(self):
        self.sign_in(self.editor)
        export = {
            "info": {"name": "Shared imports", "schema": "https://schema.getpostman.com/json/collection/v2.1.0/collection.json"},
            "item": [{
                "name": "Inventory", "item": [{
                    "name": "Create", "request": {
                        "method": "POST", "url": "{{host}}/stock?tag=ready",
                        "header": [{"key": "Authorization", "value": "demonstration placeholder"}],
                        "body": {"mode": "raw", "raw": '{"name":"Desk","password":"remove"}', "options": {"raw": {"language": "json"}}},
                    }, "event": [{"listen": "test"}], "response": [{"name": "Example"}],
                }],
            }],
        }

        def upload(commit, mappings="{}"):
            file = SimpleUploadedFile("test.postman_collection.json", json.dumps(export).encode(), "application/json")
            return self.client.post("/api/import/", {"file": file, "commit": commit, "mappings": mappings})

        preview = upload("false")
        self.assertEqual(preview.json()["counts"], {"requests": 1, "folders": 1})
        self.assertEqual(preview.json()["sources"], {"{{host}}": 1})
        self.assertEqual(preview.json()["warnings"]["Postman script hooks left out"], 1)
        self.assertFalse(Item.objects.exists())
        self.assertEqual(upload("true", '{"{{host}}":"not-approved"}').status_code, 400)
        self.assertEqual(upload("true", '{"{{host}}":"inventory"}').status_code, 201)
        request = Item.objects.select_related("parent").get(kind=Item.Kind.REQUEST)
        self.assertEqual(request.parent.name, "Inventory")
        self.assertEqual(request.definition["path"], "/stock")
        self.assertEqual(request.definition["service"], "inventory")
        self.assertEqual(request.definition["params"][0]["value"], "ready")
        self.assertEqual(request.definition["headers"][0]["value"], "")
        self.assertEqual(json.loads(request.definition["body"]["raw"])["password"], "")

    def test_production_requires_mfa_and_a_matching_single_use_confirmation(self):
        self.sign_in(self.admin)
        payload = {"environment": "production", "definition": {"path": "/stock", "service": "inventory"}}
        self.assertEqual(self.write("run/preview", payload).status_code, 428)
        self.assertEqual(self.write("mfa", {"action": "setup", "password": TEST_PASSWORD}).status_code, 200)
        device = TOTPDevice.objects.get(user=self.admin)
        token = f"{TOTP(device.bin_key).token():06d}"
        self.assertEqual(self.write("mfa", {"action": "confirm", "token": token}).status_code, 200)
        self.assertEqual(self.write("run", payload).status_code, 409)
        preview = self.write("run/preview", payload)
        self.assertEqual(preview.status_code, 200)
        grant = preview.json()["confirmation"]
        with patch("workspace.environments.send", return_value={"status": 200, "elapsed_ms": 15}) as send:
            edited = {**payload, "definition": {**payload["definition"], "path": "/other"}, "confirmation": grant}
            self.assertEqual(self.write("run", edited).status_code, 409)
            send.assert_not_called()
            self.assertEqual(self.write("run", {**payload, "confirmation": grant}).status_code, 200)
            self.assertEqual(self.write("run", {**payload, "confirmation": grant}).status_code, 409)
            send.assert_called_once()
        self.assertEqual(AuditEvent.objects.get(action="production.run").detail["status"], 200)

    def test_runner_variables_headers_and_network_policy(self):
        self.staging.variables = {"id": "AB 001", "locale": "ar"}
        prepared = prepare(self.staging, definition({
            "path": "{{baseUrl}}/stock/{{id}}", "headers": [{"key": "X-Locale", "value": "{{locale}}"}],
            "params": [{"key": "page", "value": "2"}, {"key": "skipped", "value": "0", "enabled": False}],
        }), {"locale": "en"})
        self.assertEqual(prepared.url, "https://staging.example.test/stock/AB%20001?page=2")
        self.assertEqual(prepared.headers, [("X-Locale", "ar")])
        with patch("workspace.runner.socket.getaddrinfo", return_value=[
            (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", ("10.20.0.5", 443)),
        ]):
            with self.assertRaisesMessage(InputError, "approved network"):
                resolve_origin(urlsplit(self.staging.origin), prepared.networks, False)
        with self.assertRaisesMessage(InputError, "relative URL"):
            prepare(self.staging, definition({"path": "https://staging.example.test/stock"}), {})

    def test_personal_environment_import_only_previews_nonsecret_values(self):
        self.sign_in(self.editor)
        payload = {
            "name": "My QA",
            "_postman_variable_scope": "environment",
            "values": [
                {"key": "baseUrl", "value": "https://staging.example.test/rest/"},
                {"key": "store", "value": "ar"},
                {"key": "debug", "value": True},
                {"key": "inactive", "value": "skip", "enabled": False},
                {"key": "ApiToken", "value": "skip", "type": "secret"},
                {"key": "password", "value": "skip"},
            ],
        }
        export = SimpleUploadedFile("qa.postman_environment.json", json.dumps(payload).encode(), "application/json")
        response = self.client.post("/api/personal-environments/import/", {"file": export})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {
            "name": "My QA", "skipped": 3,
            "variables": {"baseUrl": "https://staging.example.test/rest/", "store": "ar", "debug": "true"},
        })
        self.assertFalse(PersonalEnvironment.objects.exists())

    def test_personal_environments_are_private_and_do_not_change_shared_requests(self):
        self.sign_in(self.editor)
        fields = {"name": "Inventory QA", "variables": {"baseUrl": f"{self.staging.origin}/rest", "locale": "ar"}}
        created = self.write("personal-environments", fields)
        self.assertEqual(created.status_code, 201)
        profile = created.json()["id"]
        self.assertEqual(self.write("personal-environments", {"name": "Empty environment"}).status_code, 201)

        settings = Target.objects.get(pk=self.staging.pk)
        settings.variables = {"locale": "en"}
        settings.save(update_fields=["variables"])
        self.collection.variables = {"locale": "fr"}
        self.collection.save(update_fields=["variables"])
        payload = {
            "environment": "staging",
            "collection": str(self.collection.pk),
            "definition": {"path": "{{baseUrl}}/stock/{{locale}}", "service": "inventory"},
        }
        with patch("workspace.environments.send", side_effect=lambda prepared: {"url": prepared.url}) as send:
            self.assertEqual(self.write("run", {**payload, "personal_environment": profile}).json()["url"],
                             "https://staging.example.test/rest/stock/ar")
            self.assertEqual(self.write("run", payload).json()["url"], "https://staging.example.test/stock/en")
            self.staging.delete()
            self.assertEqual(self.write("run", {**payload, "personal_environment": profile}).json()["url"],
                             "https://staging.example.test/rest/stock/ar")
            self.assertEqual(send.call_count, 3)

        admin = self.sign_in(self.admin, Client())
        self.assertEqual(admin.get("/api/personal-environments/").json()["environments"], [])
        self.assertEqual(self.write(f"personal-environments/{profile}", fields, "patch", admin).status_code, 404)
        self.assertEqual(self.write(f"personal-environments/{profile}", {}, "delete", admin).status_code, 404)
        self.assertEqual(self.write("run/curl", {**payload, "personal_environment": profile}, client=admin).status_code, 404)
        self.assertEqual(self.write(f"personal-environments/{profile}", {}, "delete").status_code, 200)

    @override_settings(APPROVED_TARGETS=[])
    def test_editor_can_run_public_https_without_a_configured_target(self):
        self.sign_in(self.editor)
        profile = PersonalEnvironment.objects.create(
            owner=self.editor, name="Public API", variables={"apiHost": "https://public.example.test/v1"},
        )
        payload = {
            "personal_environment": str(profile.pk),
            "definition": {"path": "{{apiHost}}/catalog", "method": "POST"},
        }
        url = "https://public.example.test/v1/catalog"
        with (
            patch("workspace.runner.socket.getaddrinfo", return_value=[
                (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", ("93.184.216.34", 443)),
            ]),
            patch("workspace.runner.transfer", return_value={"status": 200}) as transfer,
            patch("workspace.runner.service_credentials") as credentials,
        ):
            curl = self.write("run/curl", payload)
            self.assertEqual(curl.status_code, 200)
            self.assertIn(url, curl.json()["command"])
            transfer.assert_not_awaited()
            response = self.write("run", payload)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["status"], 200)
            transfer.assert_awaited_once()
            prepared, _, ip, *_ = transfer.await_args.args
            self.assertEqual(prepared.url, url)
            self.assertEqual(str(ip), "93.184.216.34")
            self.assertEqual(prepared.credentials, {})
            credentials.assert_not_called()

    @override_settings(APPROVED_TARGETS=[])
    def test_public_requests_require_https_and_public_dns(self):
        self.sign_in(self.editor)
        profile = PersonalEnvironment.objects.create(owner=self.editor, name="Public API")
        payload = {"personal_environment": str(profile.pk)}
        denied = self.write("run", {**payload, "definition": {"path": "http://public.example.test/catalog"}})
        self.assertEqual(denied.status_code, 403)
        self.assertIn("Use HTTPS", denied.json()["error"])
        for family, address in [(socket.AF_INET, "10.20.0.5"), (socket.AF_INET6, "64:ff9b::a14:5")]:
            with (
                self.subTest(address=address),
                patch("workspace.runner.socket.getaddrinfo", return_value=[
                    (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", ("93.184.216.34", 443)),
                    (family, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", (address, 443)),
                ]),
                patch("workspace.runner.transfer") as transfer,
            ):
                denied = self.write("run", {**payload, "definition": {"path": "https://public.example.test/catalog"}})
                self.assertEqual(denied.status_code, 403)
                self.assertIn("public IP addresses", denied.json()["error"])
                transfer.assert_not_awaited()

    def test_curl_preview_is_shell_quoted_and_never_sends_or_includes_managed_credentials(self):
        self.sign_in(self.editor)
        payload = {
            "environment": "staging",
            "definition": {
                "path": "/stock", "service": "inventory", "method": "POST",
                "params": [{"key": "store", "value": "A & B"}, {"key": "skip", "enabled": False}],
                "headers": [{"key": "X-Empty", "value": ""}, {"key": "X-Note", "value": "Owner's draft"}],
                "body": {"mode": "raw", "raw": "@draft\nElryan's example"},
            },
        }
        with (
            patch("workspace.environments.send") as send,
            patch("workspace.runner.service_credentials", return_value={"Authorization": "fixture-private-token"}),
        ):
            response = self.write("run/curl", payload)
            self.assertEqual(response.status_code, 200)
            send.assert_not_called()
        data = response.json()
        self.assertTrue(data["omits_credentials"])
        self.assertNotIn("fixture-private-token", data["command"])
        args = shlex.split(data["command"].replace(" \\\n  ", " "))
        self.assertEqual(args, [
            "curl", "--globoff", "--request", "POST", "--url", "https://staging.example.test/stock?store=A+%26+B",
            "--header", "X-Empty;", "--header", "X-Note: Owner's draft", "--header", "Content-Type: text/plain; charset=utf-8",
            "--data-raw", "@draft\nElryan's example",
        ])
        self.assertEqual(self.write("run/curl", {**payload, "environment": "production"}).status_code, 403)

    def test_personal_production_environment_requires_admin_mfa(self):
        self.sign_in(self.admin)
        fields = {"name": "Production inventory", "variables": {"baseUrl": self.production.origin}}
        profile = self.write("personal-environments", fields).json()["id"]
        payload = {
            "environment": "staging", "personal_environment": profile,
            "definition": {"path": "/stock", "service": "inventory"},
        }
        self.assertEqual(self.write("run/curl", payload).status_code, 428)
        self.assertEqual(self.write("run", payload).status_code, 428)
        self.assertEqual(self.write("run/preview", payload).status_code, 428)
        scoped = self.sign_in(self.editor, Client())
        editor_profile = self.write("personal-environments", fields, client=scoped).json()["id"]
        self.assertEqual(self.write("run/curl", {**payload, "personal_environment": editor_profile}, client=scoped).status_code, 403)
        with patch("workspace.environments.send") as send:
            for path in ["https://PRODUCTION.example.test./stock", f"{self.production.origin}:8443/stock"]:
                with self.subTest(path=path):
                    denied = self.write("run", {
                        **payload, "personal_environment": editor_profile, "definition": {"path": path},
                    }, client=scoped)
                    self.assertEqual(denied.status_code, 403)
            send.assert_not_called()

        self.write("mfa", {"action": "setup", "password": TEST_PASSWORD})
        device = TOTPDevice.objects.get(user=self.admin)
        self.write("mfa", {"action": "confirm", "token": f"{TOTP(device.bin_key).token():06d}"})
        with patch("workspace.environments.send", return_value={"status": 200, "elapsed_ms": 15}) as send:
            preview = self.write("run", {**payload, "review_if_production": True}).json()
            self.assertTrue(preview["review_required"])
            self.assertEqual(preview["url"], "https://production.example.test/stock")
            send.assert_not_called()
            confirmed = {**payload, "confirmation": preview["confirmation"]}
            self.assertEqual(self.write("run", confirmed).status_code, 200)
            send.assert_called_once()
            staging_fields = {**fields, "variables": {"baseUrl": self.staging.origin}}
            self.assertEqual(self.write(f"personal-environments/{profile}", staging_fields, "patch").status_code, 200)
            self.assertEqual(self.write("run", confirmed).status_code, 409)
            send.assert_called_once()
