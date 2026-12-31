"""Hanakura's independent Hanafubuki adapter and lifetime owner."""

from __future__ import annotations

import logging
import secrets
import threading
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from hanafubuki_extension import REQUEST_FAILED, Handler, Host, RpcError, run_guest
from hanakura import HanakuraServer, ModelRoot
from host_auth import HostBrowserTransport, HostCredentialStore
from roots import model_roots, supported_groups

logger = logging.getLogger(__name__)


class HanakuraExtension(Handler):
    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.stop_event = threading.Event()
        self.changed = threading.Event()
        self.worker: threading.Thread | None = None
        self.roots: list[ModelRoot] = []
        self.groups: set[str] = set()
        self.settings: dict[str, Any] = {}
        self.server: HanakuraServer | None = None
        self.service_id: str | None = None

    def activate(self, host: Host, state: Any = None) -> None:
        host.events_subscribe({"topics": ["instance", "settings"]})
        self.stop_event.clear()
        self.refresh(host)
        self.worker = threading.Thread(target=self.watch, args=(host,), name="hanakura-roots", daemon=True)
        self.worker.start()

    def refresh(self, host: Host) -> None:
        """Read a complete snapshot before replacing any roots; errors leave the last snapshot intact."""
        try:
            settings = host.settings_get()["values"]
            instances = host.instances_list()["instances"]
            roots = model_roots(instances, settings)
            groups = supported_groups(instances)
            with self.lock:
                if self.stop_event.is_set():
                    return
                if self.server is not None:
                    self.server.replace_model_roots(roots)
                self.roots, self.settings, self.groups = roots, settings, groups
        except Exception:  # noqa: BLE001 - a failed snapshot must preserve the previous complete list
            logger.warning("Could not refresh Hanakura's model roots")

    def watch(self, host: Host) -> None:
        while not self.stop_event.is_set():
            # The periodic reconciliation also sees model folders created or removed outside Hanafubuki.
            self.changed.wait(10)
            self.changed.clear()
            if not self.stop_event.is_set():
                self.refresh(host)

    def notification(self, host: Host, method: str, params: Any) -> None:
        if method == "event" and params.get("topic") in {"instance", "settings"}:
            self.changed.set()

    def ensure_server(self, host: Host) -> None:
        if self.server is not None and self.server.running and self.service_id:
            return
        self.close_server(host)
        data = Path(host.storage_path()["path"]) / "hanakura"
        server = HanakuraServer(
            data_dir=data,
            model_roots=self.roots,
            lock_model_roots=True,
            combined_view=True,
            host="127.0.0.1",
            port=0,
            access_token=secrets.token_urlsafe(32),
            open_browser=False,
            browser_transport=HostBrowserTransport(host),
            credential_store=HostCredentialStore(host),
        )
        try:
            server.start(timeout=10)
            self.service_id = host.webview_register_service(server.port)
        except Exception as error:  # noqa: BLE001 - any startup failure must close the service
            server.stop()
            raise RpcError(REQUEST_FAILED, f"Could not start Hanakura ({type(error).__name__})") from None
        self.server = server

    def frame_call(self, host: Host, frame: str, method: str, params: Any, context: dict[str, Any]) -> Any:
        if frame != "hanakura" or method != "open":
            return super().frame_call(host, frame, method, params, context)
        group = context.get("instanceId")
        with self.lock:
            if self.stop_event.is_set():
                raise RpcError(REQUEST_FAILED, "Hanakura is stopping")
            if group is not None and group not in self.groups:
                raise RpcError(
                    REQUEST_FAILED, "This instance is no longer available or supported by Hanakura"
                )
            self.ensure_server(host)
            assert self.server is not None
            page = "library" if group is not None or self.settings.get("openLibraryFirst", True) else "browse"
            parsed = urlsplit(self.server.view_url(group, page))
            relative = urlunsplit(("", "", parsed.path, parsed.query, parsed.fragment))
            return {"serviceId": self.service_id, "relativePath": relative}

    def close_server(self, host: Host) -> None:
        service_id, self.service_id = self.service_id, None
        server, self.server = self.server, None
        try:
            if service_id is not None:
                host.webview_unregister_service(service_id)
        except RpcError:
            logger.warning("Could not unregister Hanakura's service")
        finally:
            if server is not None:
                server.stop()

    def deactivate(self, host: Host) -> None:
        self.stop_event.set()
        self.changed.set()
        if self.worker is not None:
            self.worker.join(timeout=5)
            self.worker = None
        with self.lock:
            self.close_server(host)

    def shutdown(self, host: Host) -> None:
        self.deactivate(host)


if __name__ == "__main__":
    run_guest(HanakuraExtension())
