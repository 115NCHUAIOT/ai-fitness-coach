import assert from "node:assert/strict";
import { test } from "node:test";

import { onRequest } from "../../../../functions/[[path]].js";

test("forwards the Access assertion upstream without reflecting it", async () => {
  await withFetch(async (request) => {
    assert.equal(request.headers.get("Cf-Access-Jwt-Assertion"), "synthetic-assertion");
    return new Response("ok", { headers: { "Cf-Access-Jwt-Assertion": "synthetic-assertion" } });
  }, async () => {
    const response = await onRequest({
      request: new Request("https://demo.hackmad.net/api/config", {
        headers: { "Cf-Access-Jwt-Assertion": "synthetic-assertion" },
      }),
      env: { API_ORIGIN: "https://cyb.hackmad.net" },
      next: async () => { throw new Error("unexpected static fallback"); },
    });
    assert.equal(response.headers.get("Cf-Access-Jwt-Assertion"), null);
  });
});

async function withFetch(handler, run) {
  const original = globalThis.fetch;
  globalThis.fetch = handler;
  try {
    return await run();
  } finally {
    globalThis.fetch = original;
  }
}

test("proxies API requests with the Access identity assertion and page Origin", async () => {
  await withFetch(async (request) => {
    assert.equal(request.url, "https://cyb.hackmad.net/api/v1/me?view=compact");
    assert.equal(request.headers.get("Cf-Access-Jwt-Assertion"), "synthetic-assertion");
    assert.equal(request.headers.get("origin"), "https://demo.hackmad.net");
    return new Response('{"ok":true}', {
      status: 200,
      headers: {
        "Content-Type": "application/json",
      },
    });
  }, async () => {
    const response = await onRequest({
      request: new Request("https://demo.hackmad.net/api/v1/me?view=compact", {
        headers: {
          "Cf-Access-Jwt-Assertion": "synthetic-assertion",
          Origin: "https://demo.hackmad.net",
        },
      }),
      env: { API_ORIGIN: "https://cyb.hackmad.net" },
      next: async () => new Response("unexpected static fallback", { status: 500 }),
    });
    assert.equal(response.status, 200);
    assert.equal(response.headers.get("cache-control"), "private, no-store");
    assert.equal(response.headers.get("set-cookie"), null);
    assert.deepEqual(await response.json(), { ok: true });
  });
});

test("proxies Access status requests without changing the identity assertion", async () => {
  await withFetch(async (request) => {
    assert.equal(request.url, "https://cyb.hackmad.net/auth/status");
    assert.equal(request.method, "GET");
    assert.equal(request.headers.get("origin"), "https://demo.hackmad.net");
    assert.equal(request.headers.get("Cf-Access-Jwt-Assertion"), "synthetic-assertion");
    return new Response('{"authenticated":true,"avatarAllowed":false}', {
      headers: { "Content-Type": "application/json" },
    });
  }, async () => {
    const response = await onRequest({
      request: new Request("https://demo.hackmad.net/auth/status", {
        headers: {
          "Cf-Access-Jwt-Assertion": "synthetic-assertion",
          Origin: "https://demo.hackmad.net",
        },
      }),
      env: { API_ORIGIN: "https://cyb.hackmad.net" },
      next: async () => new Response("unexpected static fallback", { status: 500 }),
    });
    assert.equal(response.status, 200);
    assert.equal(response.headers.get("cache-control"), "private, no-store");
    assert.deepEqual(await response.json(), { authenticated: true, avatarAllowed: false });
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
  for (const env of [{}, { API_ORIGIN: "http://api.example.com" }, { API_ORIGIN: "https://evil.example" }, { API_ORIGIN: "https://cyb.hackmad.net:8443" }]) {
    const response = await onRequest({
      request: new Request("https://demo.hackmad.net/api/config"),
      env,
      next: async () => new Response("unexpected static fallback", { status: 500 }),
    });
    assert.equal(response.status, 503);
    assert.equal(response.headers.get("cache-control"), "no-store");
  }
});

test("keeps same-origin redirects local and rejects external destinations", async () => {
  for (const [location, status, expected] of [
    ["https://cyb.hackmad.net/api/v1/me?view=compact", 302, "/api/v1/me?view=compact"],
    ["https://cyb.hackmad.net//other.example/path?q=1#part", 302, "/.//other.example/path?q=1#part"],
    ["/auth/status?next=home", 302, "/auth/status?next=home"],
    ["//other.example/path", 502, null],
    ["https://other.example/path", 502, null],
  ]) {
    await withFetch(async (_request, options) => {
      assert.equal(options.redirect, "manual");
      return new Response(null, { status: 302, headers: { Location: location } });
    }, async () => {
      const response = await onRequest({
        request: new Request("https://demo.hackmad.net/api/test"),
        env: { API_ORIGIN: "https://cyb.hackmad.net" },
        next: async () => { throw new Error("unexpected static fallback"); },
      });
      assert.equal(response.status, status);
      assert.equal(response.headers.get("location"), expected);
    });
  }
});
