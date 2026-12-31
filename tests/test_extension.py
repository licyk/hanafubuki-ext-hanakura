import json
import time
import tomllib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from hanafubuki_extension import REQUEST_FAILED, RpcError
from hanakura import OAuthCredentials
from host_auth import HostBrowserTransport, HostCredentialStore
from main import HanakuraExtension
from roots import SUPPORTED, model_roots


def instance(root, id, type, state="ready"):
    core = root / id
    (core / "models").mkdir(parents=True, exist_ok=True)
    (core / "embeddings").mkdir(exist_ok=True)
    return {
        "id": id,
        "name": id,
        "type": type,
        "lifecycle": {"state": state},
        "availability": {"state": "available"},
        "components": {"core": {"path": str(core), "external": False}},
    }


class Host:
    def __init__(self, path, instances):
        self.path, self.instances = path, instances
        self.settings = {}
        self.subscribed = []
        self.services = {}
        self.registered = 0
        self.secrets = {}
        self.failed = False
        self.last_callback_path = None
        self.last_opened = None
        self.ended = []

    def events_subscribe(self, params):
        self.subscribed = params["topics"]

    def settings_get(self):
        return {"values": self.settings}

    def instances_list(self):
        if self.failed:
            raise RpcError(REQUEST_FAILED, "test transient failure")
        return {"instances": self.instances}

    def storage_path(self):
        return {"path": str(self.path)}

    def webview_register_service(self, port):
        self.registered += 1
        self.services["service"] = port
        return "service"

    def webview_unregister_service(self, id):
        self.services.pop(id)

    def credentials_get(self, account, key):
        return self.secrets.get((account, key))

    def credentials_set(self, account, key, value):
        self.secrets[(account, key)] = value

    def credentials_delete(self, account, key):
        self.secrets.pop((account, key), None)

    def auth_begin(self, *, loopback, callback_path):
        self.last_callback_path = callback_path
        return {
            "flowId": "flow",
            "redirectUri": "http://127.0.0.1:12345" + callback_path if loopback else None,
        }

    def auth_open(self, id, url):
        self.last_opened = url

    def auth_callback(self, id):
        return {"query": "code=x&state=y"}

    def auth_end(self, id):
        self.ended.append(id)


def wait_for(predicate):
    for _ in range(100):
        if predicate():
            return
        time.sleep(0.02)
    assert predicate()


def test_supported_roots_match_manifest(tmp_path):
    manifest = tomllib.loads(Path("hanafubuki-extension.toml").read_text(encoding="utf-8"))
    for ui in manifest["contributes"]["ui"]:
        assert set(ui["types"]) == set(SUPPORTED)
    page = next(ui for ui in manifest["contributes"]["ui"] if ui["slot"] == "pages")
    panel = next(ui for ui in manifest["contributes"]["ui"] if ui["kind"] == "schema")
    assert panel["slot"] == "management.sections"  # overview is read-only in the host
    assert page["home"] is True
    assert page["homeDescription"].keys() == {"en", "zh"}
    assert page["serviceBack"] == "origin"
    assert page.get("titleBar", True) is True
    assert page["webuiTab"] is True
    assert panel["group"] == "resources"
    assert panel["management"] == {
        "serviceAction": "open",
        "serviceControls": "none",
        "serviceCache": "section",
    }
    help_text = manifest["contributes"]["settingsOverview"]["help"]
    assert help_text.keys() == {"en", "zh"}
    assert all("ComfyUI" in value and "Stable Diffusion WebUI" in value for value in help_text.values())
    schema = json.loads(Path(panel["source"]).read_text(encoding="utf-8"))
    assert schema["title"]["text"] == {"en": "Model Management", "zh": "模型管理"}
    block = schema["blocks"][0]
    assert block["kind"] == "actions" and block["actions"][0]["open"] == {"instancePage": page["id"]}
    data = [
        instance(tmp_path, "one", "builtin:comfyui"),
        instance(tmp_path, "two", "builtin:sd-webui"),
        instance(tmp_path, "bad", "builtin:fooocus"),
        instance(tmp_path, "install", "builtin:comfyui", state="installing"),
    ]
    roots = model_roots(data, {})
    assert [(r.group, r.id, r.kind) for r in roots] == [
        ("one", "one:models", None),
        ("two", "two:models", None),
        ("two", "two:embeddings", "embedding"),
    ]
    assert [r.group for r in model_roots(data, {"trackComfyUI": False})] == ["two", "two"]
    assert model_roots(data, {"autoTrack": False}) == []


def test_reconcile_and_real_webview_service(tmp_path):
    one = instance(tmp_path, "one", "builtin:comfyui")
    two = instance(tmp_path, "two", "builtin:sd-webui")
    host = Host(tmp_path / "data", [one, two])
    plugin = HanakuraExtension()
    plugin.activate(host)
    try:
        assert host.subscribed == ["instance", "settings"]
        first = plugin.frame_call(host, "hanakura", "open", {}, {})
        path = urlsplit(first["relativePath"])
        token = parse_qs(path.fragment.split("?")[1])["token"][0]
        host.settings = {"openLibraryFirst": False}
        plugin.refresh(host)
        global_browse = plugin.frame_call(host, "hanakura", "open", {"instanceId": "two"}, {})
        assert urlsplit(global_browse["relativePath"]).fragment.startswith("/browse?")
        assert not urlsplit(global_browse["relativePath"]).query
        with ThreadPoolExecutor(max_workers=2) as pool:
            scopes = list(
                pool.map(
                    lambda _: plugin.frame_call(
                        host, "hanakura", "open", {"instanceId": "one"}, {"instanceId": "two"}
                    ),
                    range(2),
                )
            )
        scope = scopes[0]
        assert scopes[0] == scopes[1]
        assert host.registered == 1
        assert urlsplit(scope["relativePath"]).fragment.startswith("/library?")
        assert parse_qs(urlsplit(scope["relativePath"]).query)["scope"] == ["two"]
        assert first["serviceId"] == scope["serviceId"]
        base = f"http://127.0.0.1:{host.services['service']}"
        with httpx.Client(
            base_url=base, headers={"Authorization": f"Bearer {token}"}, trust_env=False
        ) as client:
            assert len(client.get("/api/v1/library/roots").json()) == 3
            assert len(client.get("/api/v1/library/roots", params={"group": "two"}).json()) == 2
            host.instances = [one]
            host.failed = True
            plugin.refresh(host)
            assert len(client.get("/api/v1/library/roots").json()) == 3
            host.failed = False
            plugin.notification(host, "event", {"topic": "instance"})
            wait_for(lambda: len(client.get("/api/v1/library/roots").json()) == 1)
            assert client.get("/api/v1/library/roots", params={"group": "two"}).json() == []
            assert Path(two["components"]["core"]["path"]).is_dir()
            with pytest.raises(RpcError):
                plugin.frame_call(host, "hanakura", "open", {}, {"instanceId": "two"})
            host.settings = {"trackComfyUI": False}
            plugin.notification(host, "event", {"topic": "settings"})
            wait_for(lambda: client.get("/api/v1/library/roots").json() == [])
            empty = plugin.frame_call(host, "hanakura", "open", {}, {"instanceId": "one"})
            assert parse_qs(urlsplit(empty["relativePath"]).query)["scope"] == ["one"]
            assert client.get("/api/v1/library/roots", params={"group": "one"}).json() == []
            host.settings = {"autoTrack": False}
            plugin.notification(host, "event", {"topic": "settings"})
            wait_for(lambda: plugin.settings.get("autoTrack") is False)
            assert client.get("/api/v1/library/roots").json() == []
            assert Path(one["components"]["core"]["path"]).is_dir()
        assert plugin.server is not None
    finally:
        plugin.deactivate(host)
    assert not host.services and plugin.server is None
    with pytest.raises(RpcError):
        plugin.frame_call(host, "hanakura", "open", {}, {})


def test_auth_transport_and_keychain_adapter(tmp_path):
    host = Host(tmp_path, [])
    browser = HostBrowserTransport(host)
    store = HostCredentialStore(host)
    flow, redirect = browser.begin("/civitai/callback")
    assert redirect.endswith("/civitai/callback")
    browser.open(flow, "https://auth.civitai.com")
    assert browser.callback(flow) == "code=x&state=y"
    browser.end(flow)
    assert host.ended == ["flow"] and host.last_callback_path == "/civitai/callback"
    assert store.load() is None
    store.save(OAuthCredentials(access_token="fake"))
    assert store.load().access_token == "fake"
    assert json.loads(host.secrets[("civitai", "oauth")])["access_token"] == "fake"
    store.clear()
    assert store.load() is None


def test_unreadable_keychain_credentials_are_ignored_without_disclosure(tmp_path, caplog):
    host = Host(tmp_path, [])
    store = HostCredentialStore(host)
    secrets = [
        '{"refresh_token":"private-refresh-token"}',
        '{"access_token":"private-access-token","scope":"bad"}',
        "malformed-private-credential",
    ]
    for raw in secrets:
        host.secrets[("civitai", "oauth")] = raw
        assert store.load() is None
        assert host.secrets[("civitai", "oauth")] == raw

    assert caplog.text.count("Ignoring unreadable OAuth credentials") == len(secrets)
    for value in ("private-refresh-token", "private-access-token", "malformed-private-credential"):
        assert value not in caplog.text
