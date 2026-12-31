# Hanakura for Hanafubuki

Hanakura 0.1.11 embedded as an independent native Vue extension for Hanafubuki 0.5.0+. The home tile opens the global model library or browse page; **Resources → Model Management** opens the selected instance's scoped local model library. The settings page controls automatic tracking, tracking per supported type and the initial home view. Turning off tracking forgets directory registrations only; an available instance opens an empty scoped library until tracking is enabled again.

- Supported: built-in ComfyUI and Stable Diffusion WebUI. Uses the resolved core component's models directory and, for Stable Diffusion WebUI, its adjacent embeddings directory.
- The backend reconciles the complete v2 Host Bridge snapshot on instance/settings events, with a two-second fallback for missing events and external changes. Removing a record never deletes models. A transient bridge failure retains the previous snapshot.
- One Hanakura server starts on demand using its own ephemeral loopback port and independent access token. Native Vue pages embed the normal application, with the token in the URL fragment. The adapter's token-bearing entry endpoint requires the host bridge bearer token. Per-instance views are a navigation scope, not a separate user account or security boundary.
- Civitai browser and device login use the v2 Host Bridge browser transport and extension-specific system credential store (key `civitai/oauth`). Hanakura retains its provider-specific PKCE, state checks and token exchange/refresh. Existing legacy credential namespace is not rewritten or deleted; a new login may be required after the breaking migration. No secret is logged. Other provider configuration remains owned by Hanakura.
- Hanakura owns its own data, download and library settings. The adapter does not implement these operations again. Custom instance types and nonstandard CLI model paths are not inferred from arbitrary files.

## Compatibility

0.2.0 is a breaking extension API v2 migration. Upgrade Hanafubuki to 0.5.0+ before installing. The host manages Standalone Python and private dependency installation; the extension does not create a virtual environment. Host v2 pages replace legacy native service WebView tabs; any cross-page persistence depends on the actual host's v2 page/cache support.

## Development and release

Use Python 3.11+, Node 22+ and Bun. Install requirements and the matching `hanafubuki-extension==0.5.0` SDK for test execution only. The runtime SDK is provided by Hanafubuki. In `web/`, `npm ci`, `bun run test`, `bun run build`, and `bun run test:bundle`. Then execute ruff check/format, pytest, and `python scripts/package.py --out <empty-directory>`. The ZIP contains the v2 manifest, compiled frontend and backend files only. Pushing a matching stable version tag runs validation and publishes the tested ZIP and SHA256-backed `latest.json` via GitHub CI; manual dispatch is a dry run.

## 中文

本扩展将 Hanakura 的模型管理和下载界面嵌入 Hanafubuki 0.5.0 及以上版本。首页可访问全局模型库和浏览页；实例管理的「资源 → 模型管理」仅打开当前实例的模型库。允许分别开关 ComfyUI、Stable Diffusion WebUI 模型目录追踪，删除实例或关闭追踪仅移除注册记录，不删除模型文件。Civitai 登录复用宿主 v2 浏览器认证及系统凭据库；旧 v1 凭据不迁移、不删除，如有需要重新登录。其他平台的账号与下载配置仍由 Hanakura 管理。扩展所需依赖由宿主 Python 管理，不创建虚拟环境。
