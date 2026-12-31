"""Regression tests for the pinned app's cross-site iframe auth compatibility."""

import html
import json
import os
import struct
import uuid
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from urllib.parse import urlsplit

import httpx
from hanakura import CredentialStore, ModelRoot
from media_cookie import EmbeddedHanakuraServer, EmbeddedMediaCookie
from PIL import Image
from playwright.sync_api import sync_playwright

TEST_TOKEN = "synthetic-test-app-token"


class FakeCredentials(CredentialStore):
    def load(self):
        return None

    def save(self, credentials):
        raise AssertionError("Never exchange or save real OAuth credentials in this test")

    def clear(self):
        pass

    @property
    def description(self):
        return "Synthetic credential store"


class FakeTransport:
    def __init__(self):
        self.started = []
        self.opened = []
        self.ended = []

    def begin(self, callback_path):
        flow_id = uuid.uuid4().hex
        self.started.append(flow_id)
        return flow_id, "http://127.0.0.1:12345" + callback_path

    def open(self, flow_id, _url):
        # Never launch a browser or send the provider authorization URL.
        self.opened.append(flow_id)

    def callback(self, _flow_id):
        return None

    def end(self, flow_id):
        self.ended.append(flow_id)


@contextmanager
def embedded_app(tmp_path):
    models = tmp_path / "models"
    models.mkdir()
    content = json.dumps({"__metadata__": {}}).encode()
    (models / "fixture.safetensors").write_bytes(struct.pack("<Q", len(content)) + content)
    Image.new("RGB", (16, 12), (30, 160, 50)).save(models / "fixture.preview.png")
    transport = FakeTransport()
    app = EmbeddedHanakuraServer(
        data_dir=tmp_path / "data",
        model_roots=[
            ModelRoot(models, layout="comfyui", name="Synthetic", id="fixture:models", group="fixture")
        ],
        lock_model_roots=True,
        combined_view=True,
        host="127.0.0.1",
        port=0,
        access_token=TEST_TOKEN,
        open_browser=False,
        browser_transport=transport,
        credential_store=FakeCredentials(),
    )
    app.start(timeout=10)
    try:
        yield app, transport
    finally:
        app.stop()


def test_media_cookie_does_not_authorize_unrelated_api(tmp_path):
    with embedded_app(tmp_path) as (app, _):
        prefix = app.api_prefix + "/api/v1"
        base = f"http://127.0.0.1:{app.port}"
        headers = {"Authorization": f"Bearer {TEST_TOKEN}", "Sec-Fetch-Site": "same-origin"}
        with httpx.Client(base_url=base, trust_env=False) as client:
            issued = client.get(prefix + "/library/roots", headers=headers)
            assert issued.status_code == 200
            set_cookie = issued.headers.get_list("set-cookie")
            (media_cookie,) = [v for v in set_cookie if v.startswith("__Secure-hf-hanakura-")]
            assert all(
                flag in media_cookie for flag in ("Secure", "HttpOnly", "SameSite=None", "Partitioned")
            )
            assert f"Path={prefix}/;" in media_cookie
            cookie_header = media_cookie.split(";", 1)[0]
            client.cookies.clear()
            preview = prefix + "/library/roots/fixture%3Amodels/preview?path=fixture.preview.png"
            file_url = prefix + "/library/roots/fixture%3Amodels/file?path=fixture.safetensors"
            media_headers = {"Cookie": cookie_header, "Sec-Fetch-Site": "same-origin"}
            assert client.get(preview).status_code == 401
            image = client.get(preview, headers=media_headers)
            assert image.status_code == 200 and image.headers["Content-Type"] == "image/webp"
            assert image.headers["Cache-Control"] == "private, no-store"
            assert client.get(file_url, headers=media_headers).status_code == 200
            for unauthorized in [
                {**media_headers, "Sec-Fetch-Site": "cross-site"},
                {**media_headers, "Origin": "http://other.localhost"},
                {**media_headers, "Authorization": "Bearer invalid"},
                {**media_headers, "Cookie": cookie_header + "invalid"},
                {"Cookie": cookie_header},
            ]:
                assert client.get(preview, headers=unauthorized).status_code == 401
            assert client.get(prefix + "/library/roots", headers=media_headers).status_code == 401
            assert client.post(prefix + "/auth/civitai/start", headers=media_headers).status_code == 401
            assert client.post(preview, headers=media_headers).status_code == 401
            # A different-site authenticated GET can use its explicit bearer but must not set a cookie.
            assert (
                "set-cookie"
                not in client.get(
                    prefix + "/library/roots", headers={**headers, "Sec-Fetch-Site": "cross-site"}
                ).headers
            )
            denied_start = client.post(
                prefix + "/auth/civitai/start",
                headers={**headers, "Origin": "http://other.localhost"},
                json={},
            )
            assert denied_start.status_code == 403 and "set-cookie" not in denied_start.headers


def test_binding_rewrite_preserves_original_value_and_rejects_unknown_cookies():
    async def unused(*_):
        pass

    wrapper = EmbeddedMediaCookie(unused, prefix="/embed-test", port=12345, token=TEST_TOKEN)
    original = (
        "hanakura_oauth="
        + "a" * 43
        + "; HttpOnly; Max-Age=960; Path=/embed-test/api/v1/auth/civitai; SameSite=lax"
    ).encode()
    result = wrapper.partition_binding(original)
    assert result.startswith(b"hanakura_oauth=" + b"a" * 43)
    assert b"HttpOnly" in result and b"Max-Age=960" in result
    assert b"Path=/embed-test/api/v1/auth/civitai" in result
    assert b"SameSite=None" in result and b"Secure" in result and b"Partitioned" in result
    for other in [
        original.replace(b"hanakura_oauth=", b"hanakura_oauth_cb="),
        original.replace(b"HttpOnly; ", b""),
        original.replace(b"Max-Age=960", b"Max-Age=99999"),
        original.replace(b"/embed-test/api/v1/auth/civitai", b"/"),
        original + b"; Domain=127.0.0.1",
        original.replace(b"SameSite=lax", b"SameSite=Strict"),
    ]:
        assert wrapper.partition_binding(other) == other


@contextmanager
def parent_site(url):
    class Parent(BaseHTTPRequestHandler):
        def do_GET(self):
            page = (
                '<!DOCTYPE html><html><body><iframe title="Hanakura" '
                f'src="{html.escape(url)}" style="width:1100px;height:850px" '
                'sandbox="allow-scripts allow-same-origin allow-forms allow-downloads allow-popups"></iframe>'
                "</body></html>"
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(page)))
            self.end_headers()
            self.wfile.write(page)

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Parent)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://tauri.localhost:{server.server_port}/"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


START = """async token => {
    const base=location.pathname+'api/v1/auth/civitai';
    const headers={Authorization:'Bearer '+token,'content-type':'application/json'};
    const start=await fetch(base+'/start',{method:'POST',headers,body:JSON.stringify({flow:'browser'})});
    const data=await start.json(); const id=data.session_id??data.sessionId;
    return {start:start.status,opened:data.opened_by_host??data.openedByHost,id,
      session:(await fetch(base+'/sessions/'+id,{headers})).status};
}"""
POLL_AND_CANCEL = """async ({id,token}) => {
    const base=location.pathname+'api/v1/auth/civitai';
    const headers={Authorization:'Bearer '+token,'content-type':'application/json'};
    return {session:(await fetch(base+'/sessions/'+id,{headers})).status,
      cancel:(await fetch(base+'/sessions/'+id+'/cancel',{method:'POST',headers})).status};
}"""


def test_real_cross_site_iframe_media_and_mock_hosted_oauth(tmp_path):
    # The same app under two origins; all external browser routes are refused.
    # Playwright CI uses bundled Chromium; Windows can set HANAKURA_TEST_BROWSER to Edge.
    with embedded_app(tmp_path) as (app, transport), parent_site(app.view_url("fixture")) as parent:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(
                executable_path=os.environ.get("HANAKURA_TEST_BROWSER"),
                headless=True,
                args=[
                    "--no-proxy-server",
                    "--host-resolver-rules=MAP tauri.localhost 127.0.0.1, MAP other.localhost 127.0.0.1",
                    "--test-third-party-cookie-phaseout",
                ],
            )
            try:
                context = browser.new_context(viewport={"width": 1200, "height": 1000})

                def restrict(route):
                    destination = urlsplit(route.request.url)
                    if destination.hostname in {"tauri.localhost", "other.localhost", "127.0.0.1"}:
                        route.continue_()
                    else:
                        route.abort()

                context.route("**/*", restrict)
                page = context.new_page()
                page.goto(parent)
                frame = page.frame_locator("iframe")
                frame.get_by_role("button", name="models Synthetic").click(timeout=15000)
                preview = frame.locator('img[src*="/preview?"]').first
                preview.wait_for(timeout=15000)
                target = page.frames[-1]
                target.wait_for_function(
                    "document.querySelector('img[src*=\"/preview?\"]')?.naturalWidth === 16", timeout=10000
                )
                assert not target.evaluate("document.cookie.includes('hanakura_token')")
                with page.expect_response(lambda r: "/preview?" in r.url) as response:
                    image = target.evaluate(
                        """async ()=>{
                            const el=document.createElement('img');
                            const existing=document.querySelector('img[src*=\"/preview?\"]');
                            el.src=existing.src+'&size=0';document.body.appendChild(el);
                            await new Promise(r=>{if(el.complete)return r();el.onload=r;el.onerror=r});
                            return el.naturalWidth;
                        }"""
                    )
                assert response.value.status == 200 and image == 16
                started = target.evaluate(START, TEST_TOKEN)
                session_id = started.pop("id")
                assert started == {"start": 200, "opened": True, "session": 200}
                (binding,) = [c for c in context.cookies() if c["name"] == "hanakura_oauth"]
                assert binding["httpOnly"] and binding["secure"] and binding["sameSite"] == "None"
                assert binding["partitionKey"] == "http://tauri.localhost"
                # Even a valid media cookie cannot supply OAuth bearer authorization.
                assert (
                    target.evaluate(
                        """async id=>(await fetch(location.pathname+'api/v1/auth/civitai/sessions/'+id)).status""",
                        session_id,
                    )
                    == 401
                )
                # The other top-level site's partition cannot read or cancel the initiating session,
                # even if it has the synthetic app bearer and session ID.
                second = context.new_page()
                second.goto(parent.replace("tauri.localhost", "other.localhost"))
                second.frame_locator("iframe").get_by_role("button", name="models Synthetic").wait_for(
                    timeout=15000
                )
                other = second.frames[-1]
                params = {"id": session_id, "token": TEST_TOKEN}
                assert other.evaluate(POLL_AND_CANCEL, params) == {"session": 404, "cancel": 404}
                assert target.evaluate(POLL_AND_CANCEL, params) == {"session": 200, "cancel": 200}
                context.close()
            finally:
                browser.close()
        assert len(transport.started) == len(transport.opened) == 1
    assert transport.ended == transport.started
