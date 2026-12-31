import type { ExtensionApi } from "@hanafubuki/extension-sdk";

/** Authentication is only sent to the supervised loopback backend. */
export function loopback(input: string): URL {
  const url = new URL(input);
  if (url.protocol !== "http:" || url.hostname !== "127.0.0.1" || !url.port || url.username || url.password)
    throw Error("Not a loopback service");
  return url;
}

export async function backendJson(api: ExtensionApi, path: string, method: "GET" | "POST", signal?: AbortSignal): Promise<unknown> {
  const base = loopback(api.backend.url ?? "");
  if (base.pathname !== "/" || base.search || base.hash || !/^\/(entry|reconcile)(\?|$)/.test(path))
    throw Error("Invalid service request");
  const token = api.meta.host?.bridgeToken;
  if (!token) throw Error("Missing host authentication");
  const response = await api.backend.fetch(path, {
    method, headers: { Authorization: "Bearer " + token }, redirect: "error", cache: "no-store", signal,
  });
  if (!response.ok) throw Error("Service unavailable");
  return response.json();
}

/** Accept only the known local app, a fragment credential and exact scope. */
export function entryUrl(response: unknown, scope: string | null): string | null {
  if (!response || typeof response !== "object" || !("ready" in response)) throw Error("Invalid entry");
  if (response.ready === false) return null;
  if (response.ready !== true || !("url" in response) || typeof response.url !== "string") throw Error("Invalid entry");
  const url = loopback(response.url);
  if (!/^\/embed-[A-Za-z0-9_-]{24}\/$/.test(url.pathname)) throw Error("Invalid Hanakura path");
  const query = [...url.searchParams.keys()];
  if (scope === null ? query.length !== 0 : query.length !== 1 || query[0] !== "scope" || url.searchParams.get("scope") !== scope)
    throw Error("Invalid Hanakura scope");
  const [route, raw = ""] = url.hash.slice(1).split("?", 2);
  const fragment = new URLSearchParams(raw);
  if (
    fragment.getAll("token").length !== 1 || !fragment.get("token") || [...fragment.keys()].length !== 1 ||
    (scope === null ? !["/browse", "/library"].includes(route) : route !== "/library")
  ) throw Error("Invalid Hanakura route");
  return url.href;
}

export function entryPath(scoped: boolean, instanceId?: string): { scope: string | null; path: string } {
  if (scoped && (typeof instanceId !== "string" || !instanceId || instanceId.length > 512 || /[\x00-\x1f\x7f]/.test(instanceId)))
    throw Error("Missing instance scope");
  const scope = scoped ? instanceId! : null;
  return { scope, path: scope === null ? "/entry" : "/entry?" + new URLSearchParams({ instanceId: scope }) };
}
