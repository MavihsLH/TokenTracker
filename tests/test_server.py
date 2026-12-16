"""Exercise the real loopback handler with empty, isolated provider roots."""
import tempfile
import threading
import unittest
from http.client import HTTPConnection
from pathlib import Path

from app import MAX_POST_BYTES, create_server


class ServerTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        server = create_server(port=0, codex_home=root / "codex",
                               gemini_home=root / "gemini", in_memory_state=True)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(server.shutdown)
        self.assertEqual(server.server_address[0], "127.0.0.1")
        self.port = server.server_port
        self.origin = f"http://127.0.0.1:{self.port}"

    def request(self, path, status, body=None, **headers):
        conn = HTTPConnection("127.0.0.1", self.port, timeout=4)
        self.addCleanup(conn.close)
        conn.request("GET" if body is None else "POST", path, body,
                     {"X-Tracker": "local", **headers})
        response = conn.getresponse()
        response.read()
        self.assertEqual(response.status, status, path)
        self.assertIsNone(response.getheader("Access-Control-Allow-Origin"))
        return response

    def test_assets_and_content(self):
        page = self.request("/", 200)
        self.assertIn("frame-ancestors 'none'", page.getheader("Content-Security-Policy"))
        self.assertEqual(page.getheader("X-Content-Type-Options"), "nosniff")
        for path in ("/pricing.json", "/ui/../app.py", "/api/v2/content/missing"):
            self.request(path, 404)
        for path in ("/api/v2/content/../../app.py", "/api/v2/content/%2e%2e%5cpricing.json"):
            self.request(path, 400)

    def test_request_guards(self):
        self.request("/", 403, Host="example.invalid")
        self.request("/api/v2/summary", 403, **{"X-Tracker": ""})
        for origin in ("", "null", "https://example.invalid"):
            self.request("/api/v2/refresh", 403, b"{}", Origin=origin)
        self.request("/api/v2/refresh", 413, b"", Origin=self.origin,
                     **{"Content-Length": str(MAX_POST_BYTES + 1)})

    def test_invalid_body(self):
        for body in (b"[]", b"{", b"[" * 10000 + b"]" * 10000):
            self.request("/api/v2/refresh", 400, body, Origin=self.origin)
