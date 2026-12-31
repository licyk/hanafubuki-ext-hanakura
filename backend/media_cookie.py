"""Partitioned browser media authentication and hosted OAuth binding for an embed.

The app's native SameSite=Strict cookie cannot authenticate <img>, video or
download requests inside the host's cross-site iframe. Never relax that cookie
or make protected media public. Issue a separate, ephemeral, partitioned
credential only after a same-origin request proves the existing app bearer.
The credential authorizes only the same-origin browser's read-only media
routes, never API actions, settings, listing, mutation or Host Bridge calls.

For hosted OAuth only, adapt the app-generated binding cookie on the exact
authenticated start response. Preserve its value, scope, expiry and HttpOnly;
the app still performs its original session, binding and state checks.
"""

from __future__ import annotations

import hmac
import re
import secrets
from http.cookies import CookieError, SimpleCookie

from hanakura import HanakuraServer
from starlette.types import ASGIApp, Receive, Scope, Send

MEDIA_PATH = re.compile(r"library/roots/[^/]+/(?:preview|file)\Z")
OAUTH_BINDING_NAME = "hanakura_oauth"
OAUTH_BINDING_VALUE = re.compile(r"[A-Za-z0-9_-]{43}\Z")


class EmbeddedMediaCookie:
    def __init__(self, app: ASGIApp, *, prefix: str, port: int, token: str):
        self.app = app
        self.api_path = prefix + "/api/v1/"
        self.auth_path = self.api_path + "auth/civitai"
        self.host = f"127.0.0.1:{port}".encode()
        self.origin = b"http://" + self.host
        self.bearer = f"Bearer {token}".encode()
        self.cookie_name = "__Secure-hf-hanakura-" + secrets.token_hex(8)
        self.cookie_secret = secrets.token_urlsafe(32)
        # Unique deployment path isolates loopback cookies from unrelated
        # localhost services (cookie scoping does not distinguish ports).
        self.cookie = (
            f"{self.cookie_name}={self.cookie_secret}; Path={self.api_path}; "
            "HttpOnly; Secure; SameSite=None; Partitioned"
        ).encode()

    def valid_cookie(self, headers: dict[bytes, bytes]) -> bool:
        try:
            values: SimpleCookie = SimpleCookie()
            values.load(headers.get(b"cookie", b"").decode("latin-1"))
            item = values.get(self.cookie_name)
            return bool(item and hmac.compare_digest(item.value.encode(), self.cookie_secret.encode()))
        except (CookieError, UnicodeError):
            return False

    def partition_binding(self, raw: bytes) -> bytes:
        """Adapt only the pinned app's expected binding cookie; unknown formats stay unchanged."""
        try:
            cookies: SimpleCookie = SimpleCookie()
            cookies.load(raw.decode("latin-1"))
            if set(cookies) != {OAUTH_BINDING_NAME}:
                return raw
            binding = cookies[OAUTH_BINDING_NAME]
            if not (
                OAUTH_BINDING_VALUE.fullmatch(binding.value)
                and binding["path"] == self.auth_path
                and binding["max-age"] == "960"
                and binding["httponly"]
                and not binding["domain"]
                and binding["samesite"].lower() == "lax"
            ):
                return raw
            binding["secure"] = True
            binding["samesite"] = "None"
            return binding.OutputString().encode("latin-1") + b"; Partitioned"
        except (CookieError, UnicodeError):
            return raw

    async def __call__(self, scope: Scope, receive: Receive, send: Send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = dict(scope.get("headers", []))
        path = scope.get("path", "")
        same_origin = (
            headers.get(b"host") == self.host
            and headers.get(b"sec-fetch-site") == b"same-origin"
            and headers.get(b"origin", self.origin) == self.origin
        )
        in_api = path.startswith(self.api_path)
        cookie_present = self.valid_cookie(headers)
        authorization = headers.get(b"authorization")
        authenticated_browser = (
            same_origin and authorization is not None and hmac.compare_digest(authorization, self.bearer)
        )
        hosted_auth_start = (
            authenticated_browser
            and scope["method"] == "POST"
            and path == self.auth_path + "/start"
            and headers.get(b"origin") == self.origin
        )
        issue_cookie = in_api and authenticated_browser and not cookie_present
        # Preserve explicitly supplied (including invalid) credentials and all
        # of the app's original authorization and path checks.
        media = (
            in_api
            and scope["method"] in ("GET", "HEAD")
            and MEDIA_PATH.fullmatch(path[len(self.api_path) :]) is not None
        )
        cookie_auth = same_origin and media and cookie_present and authorization is None
        if cookie_auth:
            scope = {**scope, "headers": [*scope["headers"], (b"authorization", self.bearer)]}

        async def send_with_cookie(message):
            if message["type"] == "http.response.start":
                extra = list(message.get("headers", []))
                if issue_cookie and 200 <= message["status"] < 300:
                    extra.append((b"set-cookie", self.cookie))
                if hosted_auth_start and 200 <= message["status"] < 300:
                    extra = [
                        (k, self.partition_binding(v) if k.lower() == b"set-cookie" else v) for k, v in extra
                    ]
                if cookie_auth:
                    # Do not let a successful credentialed response become a
                    # public/shared cache entry via the extra cookie path.
                    extra = [(k, v) for k, v in extra if k.lower() != b"cache-control"]
                    extra.append((b"cache-control", b"private, no-store"))
                extra = [(k, v) for k, v in extra if k.lower() != b"referrer-policy"]
                extra.append((b"referrer-policy", b"no-referrer"))
                message = {**message, "headers": extra}
            await send(message)

        await self.app(scope, receive, send_with_cookie)


class EmbeddedHanakuraServer(HanakuraServer):
    """Pinned app 0.1.11's embedding hook; no edits to independent Hanakura."""

    def __init__(self, *, access_token: str, **kwargs):
        self._media_access_token = access_token
        super().__init__(
            access_token=access_token, api_prefix="/embed-" + secrets.token_urlsafe(18), **kwargs
        )

    def _make_app(self, services, port):
        app = super()._make_app(services, port)
        return EmbeddedMediaCookie(app, prefix=self.api_prefix, port=port, token=self._media_access_token)
