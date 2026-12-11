"""Optional Caddy integration: loopback-only, synthetic backend, no mail or AI."""
import base64
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib.util
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import unittest


ROOT = Path(__file__).resolve().parents[1]
CADDY = os.environ.get("CADDY_BIN") or shutil.which("caddy")
HOST = "postmark.synthetic.invalid"
PASSWORD = "synthetic-only-owner-password"
spec = importlib.util.spec_from_file_location("prepare_direct", ROOT / "scripts/prepare_direct_access.py")
setup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(setup)


class DirectPreparationTests(unittest.TestCase):
    def test_unsafe_hosts_are_rejected_before_creating_credentials(self):
        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory) / "access"
            for hostname in ("localhost", "127.0.0.1", "https://example.org", "a.local", "a.ts.net",
                             "UPPER.example.org", "a.example.org/path", "a.example.org\nunsafe"):
                with self.subTest(hostname=hostname), self.assertRaises(ValueError):
                    setup.prepare(hostname, destination, "unused")
                self.assertFalse(destination.exists())

    def test_wildcard_and_multicast_listeners_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory) / "access"
            for bind in ("0.0.0.0", "::", "224.0.0.1", "not-an-address"):
                with self.subTest(bind=bind), self.assertRaises(ValueError):
                    setup.prepare(HOST, destination, "unused", bind)
                self.assertFalse(destination.exists())

    @unittest.skipUnless(CADDY, "Set CADDY_BIN to run optional Caddy checks")
    def test_preparation_protects_credentials_and_refuses_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory) / "access"
            login = setup.prepare(HOST, destination, CADDY)
            password = login.read_text().split("Password: ")[1].strip()
            self.assertGreaterEqual(len(password), 43)
            self.assertNotIn(password, (destination / "access.env").read_text())
            self.assertIn("POSTMARK_ADMIN_HASH='$2", (destination / "access.env").read_text())
            self.assertIn("POSTMARK_BIND='127.0.0.1'", (destination / "access.env").read_text())
            if os.name != "nt":
                self.assertEqual(login.stat().st_mode & 0o777, 0o600)
                self.assertEqual(destination.stat().st_mode & 0o777, 0o700)
            before = login.read_text()
            with self.assertRaises(FileExistsError):
                setup.prepare(HOST, destination, CADDY)
            self.assertEqual(login.read_text(), before)


class SyntheticBackend(BaseHTTPRequestHandler):
    def do_GET(self):
        payload = json.dumps(dict(self.headers)).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    do_POST = do_GET

    def log_message(self, *args):
        pass


@unittest.skipUnless(CADDY, "Set CADDY_BIN to run optional Caddy checks")
class DirectGatewayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.directory.cleanup)
        work = Path(cls.directory.name)
        cls.backend = ThreadingHTTPServer(("127.0.0.1", 0), SyntheticBackend)
        threading.Thread(target=cls.backend.serve_forever, daemon=True).start()
        cls.addClassCleanup(cls.backend.server_close)
        cls.addClassCleanup(cls.backend.shutdown)
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            cls.port = probe.getsockname()[1]
        digest = subprocess.run([CADDY, "hash-password", "--algorithm", "bcrypt", "--bcrypt-cost", "12"],
                                input=PASSWORD + "\n", text=True, capture_output=True, check=True).stdout.strip()
        env = {**os.environ, "POSTMARK_HOST": HOST, "POSTMARK_ADMIN_HASH": digest,
               "POSTMARK_UPSTREAM": f"127.0.0.1:{cls.backend.server_port}",
               "XDG_DATA_HOME": str(work / "data"), "XDG_CONFIG_HOME": str(work / "config")}
        config = work / "Caddyfile"
        config.write_text("{\n admin off\n auto_https off\n}\n" +
                          f"http://:{cls.port} {{\n bind 127.0.0.1\n import {ROOT / 'deploy/direct-access/protected.caddy'}\n}}\n")
        subprocess.run([CADDY, "validate", "--config", str(config), "--adapter", "caddyfile"],
                       env=env, check=True, capture_output=True)
        cls.log = (work / "gateway.log").open("w+")
        cls.addClassCleanup(cls.log.close)
        cls.process = subprocess.Popen([CADDY, "run", "--config", str(config), "--adapter", "caddyfile"],
                                       env=env, stdout=cls.log, stderr=cls.log)
        cls.addClassCleanup(cls.stop_gateway)
        for _ in range(100):
            if cls.process.poll() is not None:
                cls.log.seek(0)
                raise RuntimeError(cls.log.read())
            try:
                with socket.create_connection(("127.0.0.1", cls.port), timeout=.2):
                    break
            except OSError:
                time.sleep(.05)
        else:
            raise RuntimeError("Synthetic gateway failed to start")

    @classmethod
    def stop_gateway(cls):
        cls.process.terminate()
        cls.process.wait(timeout=5)

    def request(self, method="GET", path="/", headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        connection.request(method, path, headers={"Host": HOST, **(headers or {})})
        response = connection.getresponse()
        result = response.status, dict(response.getheaders()), response.read()
        connection.close()
        return result

    def auth(self, password=PASSWORD):
        return {"Authorization": "Basic " + base64.b64encode(f"owner:{password}".encode()).decode()}

    def test_every_surface_requires_authentication(self):
        for path in ("/", "/settings", "/api/health", "/api/messages", "/docs", "/openapi.json",
                     "/manifest.webmanifest", "/assets/app.js"):
            with self.subTest(path=path):
                status, headers, _ = self.request(path=path)
                self.assertEqual(status, 401)
                self.assertIn("Basic", headers["Www-Authenticate"])
                self.assertEqual(headers["Cache-Control"], "no-store")

    def test_wrong_password_and_forged_tailscale_headers_do_not_authenticate(self):
        self.assertEqual(self.request(headers=self.auth("incorrect"))[0], 401)
        self.assertEqual(self.request(headers={"Tailscale-User-Login": "owner"})[0], 401)

    def test_authenticated_read_has_no_forwarded_credentials_or_remote_peer(self):
        status, _, body = self.request(headers={**self.auth(), "X-Forwarded-For": "203.0.113.1"})
        self.assertEqual(status, 200)
        headers = json.loads(body)
        self.assertEqual(headers["Host"], "127.0.0.1:8000")
        for name in ("Authorization", "X-Forwarded-For", "X-Forwarded-Proto"):
            self.assertNotIn(name, headers)

    def test_controls_require_same_origin_and_preserve_action_approval(self):
        for origin in (None, "https://attacker.invalid", "null", f"https://{HOST}.attacker.invalid"):
            headers = self.auth()
            if origin is not None:
                headers["Origin"] = origin
            self.assertEqual(self.request("POST", headers=headers)[0], 403)
        status, _, body = self.request("POST", headers={**self.auth(), "Origin": "https://" + HOST,
                                                       "X-Email-Agent-Action": "message-management"})
        self.assertEqual(status, 200)
        headers = json.loads(body)
        self.assertEqual(headers["Origin"], "http://127.0.0.1:8000")
        self.assertEqual(headers["X-Email-Agent-Action"], "message-management")

    def test_wrong_host_and_cross_site_are_denied(self):
        self.assertEqual(self.request(headers={**self.auth(), "Host": "attacker.invalid"})[0], 403)
        self.assertEqual(self.request(headers={**self.auth(), "Sec-Fetch-Site": "cross-site"})[0], 403)
