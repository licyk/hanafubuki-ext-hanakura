import json
import socket
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from hanafubuki_sdk import HostClient
from hanakura import OAuthCredentials
from host_auth import CIVITAI_OAUTH_KEY, HostBrowserTransport, HostCredentialStore
from main import EntryError, HanakuraExtension
from roots import model_roots
from snapshot import project_instances


def instance(root, id, type, state="ready"):
    core = root / id
    (core / "models").mkdir(parents=True, exist_ok=True)
    (core / "embeddings").mkdir(exist_ok=True)
    return {
        "instance": {"id": id, "name": id, "componentPaths": {"core": {"path": str(core)}}},
        "install": {"type": type, "lifecycle": {"state": state}},
        "availability": {"state": "available"},
    }


class MockBridge:
    """The actual v2 SDK communicates with a synthetic local bridge, never a user host."""

    token = "fake-host-test-token"

    def __init__(self, path, instances):
        self.path, self.instances = path, instances
        self.settings = {}
        self.secrets = {}
        self.failed = False
        self.last_callback_path = None
        self.last_opened = None
        self.ended = []
        self.calls = []

    def dispatch(self, method, params):
        self.calls.append(method)
        if method == "extensions.settings.get":
            return self.settings
        if method == "instances.list":
            if self.failed:
                raise RuntimeError("test transient failure")
            return self.instances
        if method == "credentials.get":
            return {"value": self.secrets.get(params["key"])}
        if method == "credentials.set":
            self.secrets[params["key"]] = params["value"]
            return {"ok": True}
        if method == "credentials.delete":
            self.secrets.pop(params["key"], None)
            return {"ok": True}
        if method == "auth.begin":
            callback_path = params.get("callbackPath")
            self.last_callback_path = callback_path
            return {
                "id": "flow",
                "redirectUri": "http://127.0.0.1:12345" + callback_path if params["loopback"] else None,
            }
        if method == "auth.open":
            self.last_opened = params["url"]
            return {"ok": True}
        if method == "auth.callback":
            assert params["id"] == "flow"
            return {"query": "code=x&state=y"}
        if method == "auth.end":
            self.ended.append(params["id"])
            return {"ok": True}
        raise ValueError("unexpected host method")

    @contextmanager
    def client(self):
        bridge = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                assert self.path == "/v1/call"
                assert self.headers["Authorization"] == f"Bearer {bridge.token}"
                envelope = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                assert envelope["extensionId"] == "io.github.licyk.hanakura"
                try:
                    data = {"result": bridge.dispatch(envelope["method"], envelope["payload"])}
                    status = 200
                except RuntimeError:
                    status, data = 503, {"error": "test transient failure"}
                raw = json.dumps(data).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def log_message(self, *_):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield HostClient(
                "io.github.licyk.hanakura",
                0,
                str(self.path),
                f"http://127.0.0.1:{server.server_port}",
                self.token,
            )
        finally:
            server.shutdown()
            thread.join(timeout=3)
            server.server_close()


def wait_for(predicate):
    for _ in range(160):
        if predicate():
            return
        time.sleep(0.03)
    assert predicate()


def test_supported_roots_from_v2_snapshot(tmp_path):
    data = project_instances(
        [
            instance(tmp_path, "one", "builtin:comfyui"),
            instance(tmp_path, "two", "builtin:sd-webui"),
            instance(tmp_path, "bad", "builtin:fooocus"),
            instance(tmp_path, "install", "builtin:comfyui", state="installing"),
        ]
    )
    roots = model_roots(data, {})
    assert [(r.group, r.id, r.kind) for r in roots] == [
        ("one", "one:models", None),
        ("two", "two:models", None),
        ("two", "two:embeddings", "embedding"),
    ]
    assert [r.group for r in model_roots(data, {"trackComfyUI": False})] == ["two", "two"]
    assert model_roots(data, {"autoTrack": False}) == []
    with pytest.raises(TypeError):
        project_instances(None)


def test_reconcile_and_real_webview_service(tmp_path):
    one = instance(tmp_path, "one", "builtin:comfyui")
    two = instance(tmp_path, "two", "builtin:sd-webui")
    bridge = MockBridge(tmp_path / "data", [one, two])
    with bridge.client() as host:
        plugin = HanakuraExtension(host)
        plugin.start()
        try:
            first = plugin.entry()
            assert first["ready"] is True
            path = urlsplit(first["url"])
            token = parse_qs(path.fragment.split("?")[1])["token"][0]
            bridge.settings = {"openLibraryFirst": False}
            assert plugin.refresh()
            global_browse = plugin.entry()
            assert urlsplit(global_browse["url"]).fragment.startswith("/browse?")
            assert not urlsplit(global_browse["url"]).query
            with ThreadPoolExecutor(max_workers=2) as pool:
                scopes = list(pool.map(lambda _: plugin.entry("two"), range(2)))
            scope = scopes[0]
            assert scopes[0] == scopes[1]
            assert urlsplit(scope["url"]).fragment.startswith("/library?")
            assert parse_qs(urlsplit(scope["url"]).query)["scope"] == ["two"]
            assert urlsplit(first["url"]).netloc == urlsplit(scope["url"]).netloc
            base = f"http://{path.netloc}{path.path}"
            with httpx.Client(
                base_url=base, headers={"Authorization": f"Bearer {token}"}, trust_env=False
            ) as client:
                assert len(client.get("/api/v1/library/roots").json()) == 3
                assert len(client.get("/api/v1/library/roots", params={"group": "two"}).json()) == 2
                bridge.instances = [one]
                bridge.failed = True
                assert not plugin.refresh()
                assert len(client.get("/api/v1/library/roots").json()) == 3
                bridge.failed = False
                # Periodic fallback handles missing host UI events, including removals.
                wait_for(lambda: len(client.get("/api/v1/library/roots").json()) == 1)
                assert client.get("/api/v1/library/roots", params={"group": "two"}).json() == []
                assert Path(two["instance"]["componentPaths"]["core"]["path"]).is_dir()
                with pytest.raises(EntryError):
                    plugin.entry("two")
                bridge.settings = {"trackComfyUI": False}
                plugin.changed.set()
                wait_for(lambda: client.get("/api/v1/library/roots").json() == [])
                empty = plugin.entry("one")
                assert parse_qs(urlsplit(empty["url"]).query)["scope"] == ["one"]
                assert client.get("/api/v1/library/roots", params={"group": "one"}).json() == []
                bridge.settings = {"autoTrack": False}
                plugin.changed.set()
                wait_for(lambda: plugin.settings.get("autoTrack") is False)
                assert client.get("/api/v1/library/roots").json() == []
                assert Path(one["instance"]["componentPaths"]["core"]["path"]).is_dir()
            assert plugin.server is not None
        finally:
            plugin.stop()
        assert plugin.server is None and plugin.worker is None
        with pytest.raises(EntryError):
            plugin.entry()


def test_loopback_entry_server_does_not_reverse_resolve(tmp_path, monkeypatch):
    def fail_lookup(*_args, **_kwargs):
        pytest.fail("Binding the literal loopback address must not resolve its name")

    monkeypatch.setattr(socket, "getfqdn", fail_lookup)
    host = HostClient("io.github.licyk.hanakura", 0, str(tmp_path), "http://127.0.0.1:1", "fixture")
    plugin = HanakuraExtension(host)
    service = plugin.create_server()
    thread = Thread(target=service.serve_forever, daemon=True)
    thread.start()
    try:
        assert service.server_address == ("127.0.0.1", service.server_port)
        assert service.server_name == "127.0.0.1" and 0 < service.server_port <= 65535
        with httpx.Client(base_url=f"http://127.0.0.1:{service.server_port}", trust_env=False) as client:
            assert client.get("/health").json() == {"ok": True, "extensionId": "io.github.licyk.hanakura"}
            assert client.get("/entry").status_code == 401
            assert (
                client.get(
                    "/entry", headers={"Authorization": "Bearer fixture", "Origin": "https://bad.example"}
                ).status_code
                == 401
            )
    finally:
        service.shutdown()
        service.server_close()
        thread.join(timeout=3)


def test_entry_http_auth_scope_cors_and_reconcile(tmp_path):
    one = instance(tmp_path, "one", "builtin:comfyui")
    bridge = MockBridge(tmp_path / "data", [one])
    with bridge.client() as host:
        plugin = HanakuraExtension(host)
        plugin.start()
        service = plugin.create_server()
        thread = Thread(target=service.serve_forever, daemon=True)
        thread.start()
        try:
            with httpx.Client(base_url=f"http://127.0.0.1:{service.server_port}", trust_env=False) as client:
                assert client.get("/health").json()["ok"]
                assert client.get("/entry").status_code == 401
                assert client.post("/reconcile").status_code == 401
                client.headers["Authorization"] = f"Bearer {bridge.token}"
                assert client.get("/entry", headers={"Origin": "https://bad.example"}).status_code == 401
                good = client.get("/entry?instanceId=one", headers={"Origin": "http://tauri.localhost"})
                assert good.status_code == 200 and good.headers["Cache-Control"] == "no-store"
                assert good.headers["Access-Control-Allow-Origin"] == "http://tauri.localhost"
                assert parse_qs(urlsplit(good.json()["url"]).query)["scope"] == ["one"]
                for query in ["instanceId=", "instanceId=one&instanceId=bad", "unknown=one"]:
                    assert client.get(f"/entry?{query}").status_code == 400
                assert client.get("/entry?instanceId=bad").status_code == 409
                bridge.instances = []
                assert client.post("/reconcile").json() == {"ok": True}
                assert client.get("/entry?instanceId=one").status_code == 409
                bridge.failed = True
                assert client.post("/reconcile").status_code == 503
        finally:
            service.shutdown()
            service.server_close()
            thread.join(timeout=3)
            plugin.stop()


def test_auth_transport_and_keychain_adapter(tmp_path):
    bridge = MockBridge(tmp_path, [])
    with bridge.client() as host:
        browser = HostBrowserTransport(host)
        store = HostCredentialStore(host)
        flow, redirect = browser.begin("/civitai/callback")
        assert redirect.endswith("/civitai/callback")
        browser.open(flow, "https://auth.civitai.com")
        assert browser.callback(flow) == "code=x&state=y"
        browser.end(flow)
        with pytest.raises(ValueError):
            browser.open(flow, "https://auth.civitai.com")
        assert bridge.ended == ["flow"] and bridge.last_callback_path == "/civitai/callback"
        flow, redirect = browser.begin(None)
        assert redirect is None  # device flow
        browser.close()
        assert bridge.ended == ["flow", "flow"]
        assert store.load() is None
        store.save(OAuthCredentials(access_token="fake"))
        assert store.load().access_token == "fake"
        assert json.loads(bridge.secrets[CIVITAI_OAUTH_KEY])["access_token"] == "fake"
        store.clear()
        assert store.load() is None


def test_unreadable_keychain_credentials_are_ignored_without_disclosure(tmp_path, caplog):
    bridge = MockBridge(tmp_path, [])
    with bridge.client() as host:
        store = HostCredentialStore(host)
        secrets = [
            '{"refresh_token":"private-refresh-token"}',
            '{"access_token":"private-access-token","scope":"bad"}',
            "malformed-private-credential",
        ]
        for raw in secrets:
            bridge.secrets[CIVITAI_OAUTH_KEY] = raw
            assert store.load() is None
            assert bridge.secrets[CIVITAI_OAUTH_KEY] == raw
    assert caplog.text.count("Ignoring unreadable OAuth credentials") == len(secrets)
    for value in ("private-refresh-token", "private-access-token", "malformed-private-credential"):
        assert value not in caplog.text


def test_bridge_events_trigger_reconcile(tmp_path):
    from threading import Event

    from websockets.sync.server import serve

    connected = Event()
    notify = Event()
    sent = Event()
    disconnected = Event()

    def handler(connection):
        assert connection.request.path == "/v1/events"
        assert connection.request.headers["Authorization"] == "Bearer mock-event-token"
        connected.set()
        if notify.wait(3):
            connection.send(json.dumps({"topic": "instance", "source": "host", "payload": {}}))
            sent.set()
        disconnected.wait(4)

    with serve(handler, "127.0.0.1", 0) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        host = HostClient(
            "io.github.licyk.hanakura",
            0,
            str(tmp_path),
            f"http://127.0.0.1:{server.socket.getsockname()[1]}",
            "mock-event-token",
        )
        plugin = HanakuraExtension(host)
        listener = Thread(target=plugin.listen, daemon=True)
        listener.start()
        try:
            assert connected.wait(3)
            assert plugin.changed.wait(3)  # initial connected snapshot
            plugin.changed.clear()
            notify.set()
            assert sent.wait(3)
            assert plugin.changed.wait(3)  # authenticated event causes immediate refresh
        finally:
            plugin.stop_event.set()
            disconnected.set()
            listener.join(timeout=3)
            server.shutdown()
            thread.join(timeout=3)
        assert not listener.is_alive()
