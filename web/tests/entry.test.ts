import { describe, expect, test } from "bun:test";
import type { ExtensionApi } from "@hanafubuki/extension-sdk";
import { backendJson, entryPath, entryUrl } from "../src/client";

describe("Hanakura entry", () => {
  test("global and scoped requests never silently fall back", () => {
    expect(entryPath(false, "ignored").scope).toBeNull();
    expect(entryPath(true, "中文 +&").path).toBe("/entry?instanceId=%E4%B8%AD%E6%96%87+%2B%26");
    expect(() => entryPath(true)).toThrow();
    expect(() => entryPath(true, "")).toThrow();
    expect(() => entryPath(true, "\u0000")).toThrow();
  });
  const global = "http://127.0.0.1:1234/embed-abcdefghijklmnopqrstuvwx/#/browse?token=test";
  const library = "http://127.0.0.1:1234/embed-abcdefghijklmnopqrstuvwx/#/library?token=test";
  const scoped = "http://127.0.0.1:1234/embed-abcdefghijklmnopqrstuvwx/?scope=test#/library?token=test";
  test("only exact loopback library/browse route and scope are accepted", () => {
    expect(entryUrl({ ready: false }, null)).toBeNull();
    expect(entryUrl({ ready: true, url: global }, null)).toBe(global);
    expect(entryUrl({ ready: true, url: library }, null)).toBe(library);
    expect(entryUrl({ ready: true, url: scoped }, "test")).toBe(scoped);
    for (const url of [
      global.replace("127.0.0.1", "localhost.evil.invalid"),
      global.replace("127.0.0.1", "user:pass@127.0.0.1"),
      global.replace("http:", "https:"), global.replace(":1234", ""),
      global.replace("/#", "/redirect#"), global.replace("token=", "x="),
      global.replace("/embed-abcdefghijklmnopqrstuvwx/", "/"), global.replace("embed-abcdefghijklmnopqrstuvwx", "embed-small"),
      global + "&token=two", global + "&scope=test",
      "http://127.0.0.1:1234/embed-abcdefghijklmnopqrstuvwx/?token=test#/browse", scoped,
    ]) expect(() => entryUrl({ ready: true, url }, null)).toThrow();
    expect(() => entryUrl({ ready: true, url: global }, "test")).toThrow();
    expect(() => entryUrl({ ready: true, url: scoped }, "different")).toThrow();
    expect(() => entryUrl({ ready: true, url: scoped.replace("scope=test", "scope=test&scope=test") }, "test")).toThrow();
    expect(() => entryUrl({ ready: true, url: scoped.replace("/library", "/browse") }, "test")).toThrow();
  });
  test("bearer sent only to supervised loopback with redirect disabled", async () => {
    let calls = 0;
    const api = {
      meta: { host: { bridgeToken: "mock" } },
      backend: {
        url: "http://127.0.0.1:4567",
        fetch: async (path: string, init: RequestInit) => {
          calls++;
          expect(path).toBe("/entry");
          expect(init.headers).toEqual({ Authorization: "Bearer mock" });
          expect(init.redirect).toBe("error");
          expect(init.cache).toBe("no-store");
          return Response.json({ ready: false });
        },
      },
    } as unknown as ExtensionApi;
    expect(await backendJson(api, "/entry", "GET")).toEqual({ ready: false });
    expect(calls).toBe(1);
    const external = { ...api, backend: { ...api.backend, url: "http://127.0.0.1.evil.invalid:4567" } };
    await expect(backendJson(external, "/entry", "GET")).rejects.toThrow();
    await expect(backendJson(api, "/else", "GET")).rejects.toThrow();
    expect(calls).toBe(1);
  });
});
