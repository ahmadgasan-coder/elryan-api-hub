"""Small in-memory catalog used only by the explicit local demo profile."""
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit


class Catalog(BaseHTTPRequestHandler):
    def handle_api(self):
        path = urlsplit(self.path).path
        if path == "/health":
            status, payload = 200, {"status": "healthy", "environment": "staging", "source": "demo"}
        elif path == "/api/products" and self.command == "GET":
            status, payload = 200, {
                "total": 2, "environment": "staging",
                "items": [
                    {"id": 101, "name": "Everyday headphones", "in_stock": True},
                    {"id": 102, "name": "Travel speaker", "in_stock": True},
                ],
            }
        elif path == "/api/products" and self.command == "POST":
            size = int(self.headers.get("Content-Length", "0"))
            try:
                product = json.loads(self.rfile.read(min(size, 256 * 1024))) if size else {}
                if not isinstance(product, dict):
                    raise ValueError
                status, payload = 201, {"id": 103, "product": product, "environment": "staging"}
            except ValueError:
                status, payload = 400, {"error": "Send a JSON object."}
        else:
            status, payload = 404, {"error": "Demo endpoint not found."}
        data = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = do_HEAD = do_OPTIONS = handle_api


ThreadingHTTPServer(("0.0.0.0", 8050), Catalog).serve_forever()
