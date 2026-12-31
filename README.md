# Hanakura for Hanafubuki

An independent Hanafubuki extension for the Hanakura model library. The home tile opens all tracked model folders as a persistent global WebUI tab, also available in the WebUI tab chooser. Model Management in Resources opens only that instance's local model library, embedded in the manager without separate service controls. Switching management sections can resume the same view within the host's cache limits. Closing the global service returns to its origin. The settings page controls automatic tracking, tracking per supported type and the initial home view. Turning off tracking forgets directory registrations only; an available instance opens an empty scoped library until tracking is enabled again.

- Supported instances: built-in ComfyUI and Stable Diffusion WebUI. Uses the resolved core component's models directory and, for Stable Diffusion WebUI, its adjacent embeddings directory.
- The extension reconciles the complete host snapshot on instance/settings events plus a periodic check. Removing a record removes its tracking entry only, never its models. A transient host RPC failure retains the previous snapshot.
- One embedded Hanakura server is started on demand, with an ephemeral loopback port and access token. Hanafubuki owns the service grant and native view. Per-instance views are a navigation scope, not a separate user account or a security boundary.
- Civitai browser and device login use Hanafubuki's browser transport and extension-specific system credential store. Hanakura retains its provider-specific PKCE, state checks and token exchange/refresh. No secret is logged.
- Hanakura owns its own data, download and library settings. The adapter does not implement these operations again.
- Custom WebUI installation types and nonstandard CLI model paths are not inferred from arbitrary files; only the declared built-in layouts are supported.

## Compatibility

Version 0.1.2 requires Hanafubuki 0.4.80 or newer (below 0.5) and bundles the dependency pin Hanakura 0.1.11. Upgrade Hanafubuki before installing or updating this extension.

## Development

Use Python 3.11. Install requirements, the matching Hanafubuki SDK and pytest/ruff; run the check workflow or the same commands locally. The source UI imports the runtime-bundled frame SDK. Tag releases are built and published by CI, including latest.json.
