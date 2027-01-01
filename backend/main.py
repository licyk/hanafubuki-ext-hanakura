"""Hanakura's independent v2 adapter and lifetime owner."""

from __future__ import annotations

import hmac
import json
import logging
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from socketserver import TCPServer
from typing import Any
from urllib.parse import parse_qs, urlsplit, urlunsplit

from hanafubuki_sdk import ExtensionApp, HostClient
from hanakura import HanakuraServer, ModelRoot
from host_auth import HostBrowserTransport, HostCredentialStore
from media_cookie import EmbeddedHanakuraServer
from roots import model_roots, supported_groups
from snapshot import project_instances
from websockets.sync.client import connect

logger = logging.getLogger(__name__)
HOST_ORIGINS = {"http://tauri.localhost", "https://tauri.localhost", "tauri://localhost"}


class LoopbackHTTPServer(ThreadingHTTPServer):
    """The literal IPv4 bind address must never trigger a reverse DNS lookup."""

    def server_bind(self) -> None:
        # HTTPServer.server_bind calls socket.getfqdn even for 127.0.0.1;
        # Darwin's resolver can block there. Keep the actual socket binding
        # and HTTP metadata without asking any resolver to name the address.
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


class EntryError(Exception):
    """A redacted, user-facing entry failure."""


class HanakuraExtension(ExtensionApp):
    def __init__(self, host: HostClient | None = None) -> None:
        super().__init__(host)
        self.lock = threading.RLock()
        self.refresh_lock = threading.Lock()
        self.stop_event = threading.Event()
        self.changed = threading.Event()
        self.worker: threading.Thread | None = None
        self.listener: threading.Thread | None = None
        self.roots: list[ModelRoot] = []
        self.groups: set[str] = set()
        self.settings: dict[str, Any] = {}
        self.server: HanakuraServer | None = None
        self.browser: HostBrowserTransport | None = None

    def start(self) -> None:
        self.stop_event.clear()
        self.refresh()
        self.worker = threading.Thread(target=self.watch, name="hanakura-roots", daemon=True)
        self.worker.start()
        self.listener = threading.Thread(target=self.listen, name="hanakura-events", daemon=True)
        self.listener.start()

    def refresh(self) -> bool:
        """Read a complete snapshot before replacing any roots; errors preserve last good state."""
        with self.refresh_lock:
            try:
                settings = self.host.get_settings()
                if not isinstance(settings, dict):
                    raise TypeError("Invalid settings snapshot")
                instances = project_instances(self.host.instances_list())
                roots = model_roots(instances, settings)
                groups = supported_groups(instances)
                with self.lock:
                    if self.stop_event.is_set():
                        return False
                    if self.server is not None and roots != self.roots:
                        self.server.replace_model_roots(roots)
                    self.roots, self.settings, self.groups = roots, settings, groups
            except Exception:  # noqa: BLE001 - a failed snapshot must preserve the previous complete list
                logger.warning("Could not refresh Hanakura's model roots")
                return False
        return True

    def watch(self) -> None:
        while not self.stop_event.is_set():
            # Host 0.5.0 may omit UI instance/settings events; polling also detects external folders.
            self.changed.wait(2)
            self.changed.clear()
            if not self.stop_event.is_set():
                self.refresh()

    def listen(self) -> None:
        parsed = urlsplit(self.host.host_url)
        if parsed.scheme != "http" or parsed.hostname != "127.0.0.1" or not self.host.host_token:
            return
        url = urlunsplit(("ws", parsed.netloc, "/v1/events", "", ""))
        while not self.stop_event.is_set():
            try:
                with connect(
                    url,
                    additional_headers={"Authorization": f"Bearer {self.host.host_token}"},
                    open_timeout=2,
                    close_timeout=1,
                    proxy=None,
                ) as client:
                    self.changed.set()
                    while not self.stop_event.is_set():
                        try:
                            event = json.loads(client.recv(timeout=1))
                        except TimeoutError:
                            continue
                        if event.get("topic") in {"instance", "settings"}:
                            self.changed.set()
            except Exception:  # noqa: BLE001 - reconnect; periodic snapshots remain active
                self.stop_event.wait(2)

    def ensure_server(self) -> None:
        if self.server is not None and self.server.running:
            return
        self.close_server()
        browser = HostBrowserTransport(self.host)
        server = EmbeddedHanakuraServer(
            data_dir=Path(self.host.data_dir) / "hanakura",
            model_roots=self.roots,
            lock_model_roots=True,
            combined_view=True,
            host="127.0.0.1",
            port=0,
            access_token=secrets.token_urlsafe(32),
            open_browser=False,
            browser_transport=browser,
            credential_store=HostCredentialStore(self.host),
        )
        try:
            server.start(timeout=10)
        except Exception as error:  # noqa: BLE001 - any startup failure must close the service
            server.stop()
            browser.close()
            raise EntryError(f"Could not start Hanakura ({type(error).__name__})") from None
        self.server, self.browser = server, browser

    def entry(self, group: str | None = None) -> dict[str, Any]:
        self.refresh()
        with self.lock:
            if self.stop_event.is_set():
                raise EntryError("Hanakura is stopping")
            if group is not None and group not in self.groups:
                raise EntryError("This instance is no longer available or supported by Hanakura")
            self.ensure_server()
            assert self.server is not None
            page = "library" if group is not None or self.settings.get("openLibraryFirst", True) else "browse"
            url = self.server.view_url(group, page)
            parsed = urlsplit(url)
            if parsed.scheme != "http" or parsed.hostname != "127.0.0.1" or parsed.port != self.server.port:
                raise EntryError("Invalid Hanakura service address")
            return {"ready": True, "url": url}

    def close_server(self) -> None:
        server, self.server = self.server, None
        browser, self.browser = self.browser, None
        try:
            if server is not None:
                server.stop()
        finally:
            if browser is not None:
                browser.close()

    def stop(self) -> None:
        self.stop_event.set()
        self.changed.set()
        for thread in (self.worker, self.listener):
            if thread is not None:
                thread.join(timeout=3)
        self.worker = self.listener = None
        with self.lock:
            self.close_server()

    def create_server(self, port: int | None = None) -> ThreadingHTTPServer:
        """Protect token-bearing entry URLs and parse GET query parameters (SDK v2.0 omits both)."""
        app = self

        class Handler(BaseHTTPRequestHandler):
            def reply(self, status: int, data: Any) -> None:
                raw = json.dumps(data).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                origin = self.headers.get("Origin")
                if origin in HOST_ORIGINS:
                    self.send_header("Access-Control-Allow-Origin", origin)
                    self.send_header("Vary", "Origin")
                self.send_header(
                    "Access-Control-Allow-Headers",
                    "Authorization, Content-Type, X-Hanafubuki-Extension-Token",
                )
                self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def allowed(self) -> bool:
                return (
                    bool(app.host.host_token)
                    and hmac.compare_digest(
                        self.headers.get("Authorization", "").encode(),
                        f"Bearer {app.host.host_token}".encode(),
                    )
                    and self.headers.get("Origin") in {None, *HOST_ORIGINS}
                )

            def do_OPTIONS(self) -> None:
                status = 200 if self.headers.get("Origin") in HOST_ORIGINS else 403
                self.reply(status, {"ok": status == 200})

            def do_GET(self) -> None:
                parsed = urlsplit(self.path)
                if parsed.path == "/health" and not parsed.query:
                    self.reply(200, {"ok": True, "extensionId": app.host.ext_id})
                    return
                if not self.allowed():
                    self.reply(401, {"error": "Unauthorized"})
                    return
                if parsed.path != "/entry":
                    self.reply(404, {"error": "Unknown route"})
                    return
                try:
                    params = parse_qs(parsed.query, keep_blank_values=True, max_num_fields=1)
                    if set(params) - {"instanceId"} or (
                        "instanceId" in params and not params["instanceId"][0]
                    ):
                        raise ValueError("Invalid instance scope")
                    self.reply(200, app.entry(params.get("instanceId", [None])[0]))
                except ValueError:
                    self.reply(400, {"error": "Invalid instance scope"})
                except EntryError as error:
                    self.reply(409, {"error": str(error)})
                except Exception:  # noqa: BLE001 - do not expose service URL or credential details
                    self.reply(500, {"error": "Could not open Hanakura"})

            def do_POST(self) -> None:
                if not self.allowed():
                    self.reply(401, {"error": "Unauthorized"})
                    return
                if self.path != "/reconcile":
                    self.reply(404, {"error": "Unknown route"})
                    return
                ok = app.refresh()
                self.reply(200 if ok else 503, {"ok": ok})

            def log_message(self, format: str, *args: Any) -> None:
                pass

        return LoopbackHTTPServer(("127.0.0.1", self.host.port if port is None else port), Handler)

    def run(self, port: int | None = None) -> None:
        try:
            self.start()
            super().run(port)
        finally:
            self.stop()


if __name__ == "__main__":
    HanakuraExtension().run()
