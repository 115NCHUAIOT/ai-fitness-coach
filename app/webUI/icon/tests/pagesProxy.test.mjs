import assert from "node:assert/strict";
import { test } from "node:test";

import { onRequest } from "../../../../functions/[[path]].js";

async function withFetch(handler, run) {
  const original = globalThis.fetch;
  globalThis.fetch = handler;
  try {
    return await run();
  } finally {
    globalThis.fetch = original;
  }
}

test("proxies API requests to the configured origin with session and page Origin", async () => {
  await withFetch(async (request) => {
    assert.equal(request.url, "https://api.demo.hackmad.net/api/v1/me?view=compact");
    assert.equal(request.headers.get("cookie"), "auth_session=test-session");
    assert.equal(request.headers.get("origin"), "https://demo.hackmad.net");
    return new Response('{"ok":true}', {
      status: 200,
      headers: {
        "Content-Type": "application/json",
        "Set-Cookie": "auth_session=test-session; Domain=.demo.hackmad.net; HttpOnly; Secure; SameSite=Strict",
      },
    });
  }, async () => {
    const response = await onRequest({
      request: new Request("https://demo.hackmad.net/api/v1/me?view=compact", {
        headers: {
          Cookie: "auth_session=test-session",
          Origin: "https://demo.hackmad.net",
        },
      }),
      env: { API_ORIGIN: "https://api.demo.hackmad.net" },
      next: async () => new Response("unexpected static fallback", { status: 500 }),
    });
    assert.equal(response.status, 200);
    assert.equal(response.headers.get("cache-control"), "private, no-store");
    assert.match(response.headers.get("set-cookie"), /Domain=\.demo\.hackmad\.net/);
    assert.deepEqual(await response.json(), { ok: true });
  });
});

test("proxies one-time login requests without changing method or body", async () => {
  await withFetch(async (request) => {
    assert.equal(request.url, "https://api.demo.hackmad.net/auth/verify");
    assert.equal(request.method, "POST");
    assert.equal(request.headers.get("origin"), "https://demo.hackmad.net");
    assert.deepEqual(await request.json(), { email: "test@gmail.com", code: "12345678" });
    return new Response("<html>login</html>", { headers: { "Content-Type": "text/html" } });
  }, async () => {
    const response = await onRequest({
      request: new Request("https://demo.hackmad.net/auth/verify", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Origin: "https://demo.hackmad.net",
        },
        body: JSON.stringify({ email: "test@gmail.com", code: "12345678" }),
      }),
      env: { API_ORIGIN: "https://api.demo.hackmad.net" },
      next: async () => new Response("unexpected static fallback", { status: 500 }),
    });
    assert.equal(response.status, 200);
    assert.equal(response.headers.get("cache-control"), "private, no-store");
    assert.match(await response.text(), /login/);
  });
});

test("static assets fall through to Pages and are not sent to the API", async () => {
  await withFetch(async () => {
    throw new Error("unexpected API request");
  }, async () => {
    const response = await onRequest({
      request: new Request("https://demo.hackmad.net/src/main.js"),
      env: {},
      next: async () => new Response("static asset"),
    });
    assert.equal(response.status, 200);
    assert.equal(await response.text(), "static asset");
  });
});

test("dynamic routes fail closed if API_ORIGIN is missing or unsafe", async () => {
  for (const env of [{}, { API_ORIGIN: "http://api.example.com" }]) {
    const response = await onRequest({
      request: new Request("https://demo.hackmad.net/api/config"),
      env,
      next: async () => new Response("unexpected static fallback", { status: 500 }),
    });
    assert.equal(response.status, 503);
    assert.equal(response.headers.get("cache-control"), "no-store");
  }
});
