"""Adapt the v2 Host Bridge to Hanakura's credential and browser transport contracts."""

import logging
import threading

from hanafubuki_sdk import HostClient
from hanakura import CredentialStore, OAuthCredentials

logger = logging.getLogger(__name__)
CIVITAI_OAUTH_KEY = "civitai/oauth"


class HostCredentialStore(CredentialStore):
    def __init__(self, host: HostClient) -> None:
        self.host = host

    def load(self) -> OAuthCredentials | None:
        value = self.host.credentials_get(CIVITAI_OAUTH_KEY)
        if not value:
            return None
        try:
            return OAuthCredentials.model_validate_json(value)
        except ValueError:
            # Validation errors can quote the stored secret. Match Hanakura's credential stores.
            logger.warning("Ignoring unreadable OAuth credentials in the Hanafubuki credential store")
            return None

    def save(self, credentials: OAuthCredentials) -> None:
        self.host.credentials_set(CIVITAI_OAUTH_KEY, credentials.model_dump_json())

    def clear(self) -> None:
        self.host.credentials_delete(CIVITAI_OAUTH_KEY)

    @property
    def description(self) -> str:
        return "Hanafubuki system credential store"


class HostBrowserTransport:
    def __init__(self, host: HostClient) -> None:
        self.host = host
        self.flows: set[str] = set()
        self.lock = threading.RLock()

    def begin(self, callback_path: str | None) -> tuple[str, str | None]:
        with self.lock:
            result = self.host.auth_begin(loopback=callback_path is not None, callback_path=callback_path)
            flow_id = result["id"]
            self.flows.add(flow_id)
            return flow_id, result["redirectUri"]

    def _require_flow(self, flow_id: str) -> None:
        if flow_id not in self.flows:
            raise ValueError("Unknown Hanakura browser login flow")

    def open(self, flow_id: str, url: str) -> None:
        with self.lock:
            self._require_flow(flow_id)
            self.host.auth_open(url)

    def callback(self, flow_id: str) -> str | None:
        with self.lock:
            self._require_flow(flow_id)
            return self.host.auth_callback(flow_id)

    def end(self, flow_id: str) -> None:
        with self.lock:
            if flow_id in self.flows:
                self.host.auth_end(flow_id)
                self.flows.discard(flow_id)

    def close(self) -> None:
        with self.lock:
            for flow_id in tuple(self.flows):
                try:
                    self.end(flow_id)
                except Exception:  # noqa: BLE001 - attempt every flow even when one fails
                    logger.warning("Could not close Hanakura browser login flow")
