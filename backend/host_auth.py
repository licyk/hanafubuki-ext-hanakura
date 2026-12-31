"""Adapt the extension's generic host facilities to Hanakura's embedding contracts."""

import logging

from hanafubuki_extension import Host
from hanakura import CredentialStore, OAuthCredentials

logger = logging.getLogger(__name__)


class HostCredentialStore(CredentialStore):
    def __init__(self, host: Host) -> None:
        self.host = host

    def load(self) -> OAuthCredentials | None:
        value = self.host.credentials_get("civitai", "oauth")
        if not value:
            return None
        try:
            return OAuthCredentials.model_validate_json(value)
        except ValueError:
            # Validation errors can quote the stored secret. Match Hanakura's credential stores.
            logger.warning("Ignoring unreadable OAuth credentials in the Hanafubuki credential store")
            return None

    def save(self, credentials: OAuthCredentials) -> None:
        self.host.credentials_set("civitai", "oauth", credentials.model_dump_json())

    def clear(self) -> None:
        self.host.credentials_delete("civitai", "oauth")

    @property
    def description(self) -> str:
        return "Hanafubuki system credential store"


class HostBrowserTransport:
    def __init__(self, host: Host) -> None:
        self.host = host

    def begin(self, callback_path: str | None) -> tuple[str, str | None]:
        result = self.host.auth_begin(loopback=callback_path is not None, callback_path=callback_path)
        return result["flowId"], result["redirectUri"]

    def open(self, flow_id: str, url: str) -> None:
        self.host.auth_open(flow_id, url)

    def callback(self, flow_id: str) -> str | None:
        return self.host.auth_callback(flow_id)["query"]

    def end(self, flow_id: str) -> None:
        self.host.auth_end(flow_id)
