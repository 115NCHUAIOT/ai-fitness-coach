import assert from "node:assert/strict";
import test from "node:test";

import { fetchBlockchainPublicSummary } from "../src/features/blockchain/public-summary.mjs";

const origin = "https://example.invalid";
const endpoint = origin + "/api/v1/integration/public-summary";
const latestAnchor = { chainId: 1, txHash: "0x123", anchoredAt: "2026-11-19T00:00:00Z" };
const summary = {
  schemaVersion: 1,
  generatedAt: "2026-11-19T00:01:00Z",
  publicEvents: 3,
  latestAnchor,
};
const unavailable = { status: "unavailable", summary: null };
const mockJson = (body) => async () => ({ ok: true, json: async () => body });

test("loads the summary with a credential-free GET and retains only public fields", async () => {
  const requests = [];
  const result = await fetchBlockchainPublicSummary({
    url: origin,
    now: Date.parse("2026-11-19T00:02:00Z"),
    fetchImpl: async (url, options) => {
      requests.push({ url, options });
      return mockJson({
        ...summary,
        userId: "private",
        latestAnchor: { ...latestAnchor, deviceId: "private" },
      })();
    },
  });

  assert.equal(requests.length, 1);
  const [{ url, options }] = requests;
  assert.equal(url, endpoint);
  assert.equal(options.method, "GET");
  assert.equal(options.credentials, "omit");
  assert.equal(options.cache, "no-store");
  assert.equal(options.redirect, "error");
  assert.equal(options.referrerPolicy, "no-referrer");
  assert.deepEqual(options.headers, { Accept: "application/json" });
  assert.equal(options.body, undefined);
  assert.deepEqual(result, { status: "available", summary });
});

test("accepts the full endpoint URL and a zero count with no anchor", async () => {
  const empty = { ...summary, publicEvents: 0, latestAnchor: null };
  const result = await fetchBlockchainPublicSummary({ url: endpoint, now: Date.parse("2026-11-19T00:02:00Z"), fetchImpl: mockJson(empty) });
  assert.deepEqual(result, { status: "available", summary: empty });
});

test("makes no request for missing or unsupported URLs", async () => {
  const fetchImpl = test.mock.fn();
  for (const url of [undefined, "", origin + "/private", endpoint + "?q=1",
    endpoint + "#anchor", "https://user:pass@example.invalid", "http://example.invalid", "file:///tmp/summary"]) {
    assert.deepEqual(await fetchBlockchainPublicSummary({ url, fetchImpl }), unavailable);
  }
  assert.equal(fetchImpl.mock.callCount(), 0);
});

test("reports fetch, HTTP, and JSON errors as unavailable", async () => {
  for (const fetchImpl of [
    async () => { throw new TypeError("Network error"); },
    async () => ({ ok: false, status: 503 }),
    async () => ({ ok: true, json: async () => { throw new SyntaxError(); } }),
  ]) {
    assert.deepEqual(await fetchBlockchainPublicSummary({ url: endpoint, now: Date.parse("2026-11-19T00:02:00Z"), fetchImpl }), unavailable);
  }
});

test("rejects malformed summary and anchor fields", async () => {
  for (const body of [
    null,
    { ...summary, schemaVersion: 2 },
    { ...summary, generatedAt: 123 },
    { ...summary, publicEvents: [] },
    { ...summary, publicEvents: "3" },
    { ...summary, publicEvents: -1 },
    { ...summary, publicEvents: 1.5 },
    { ...summary, latestAnchor: undefined },
    { ...summary, latestAnchor: [] },
    { ...summary, latestAnchor: { ...latestAnchor, chainId: {} } },
    { ...summary, latestAnchor: { ...latestAnchor, chainId: "1" } },
    { ...summary, latestAnchor: { ...latestAnchor, txHash: 123 } },
    { ...summary, latestAnchor: { ...latestAnchor, anchoredAt: null } },
  ]) {
    assert.deepEqual(
      await fetchBlockchainPublicSummary({ url: endpoint, now: Date.parse("2026-11-19T00:02:00Z"), fetchImpl: mockJson(body) }),
      unavailable,
    );
  }
});

test('unconfigured summary never fetches', async () => {
  let requests = 0;
  const result = await fetchBlockchainPublicSummary({ url: '', fetchImpl: async () => { requests++; } });
  assert.deepEqual(result, unavailable);
  assert.equal(requests, 0);
});

test('rejects stale, future and malformed timestamps', async () => {
  const now = Date.parse('2026-11-19T00:02:00Z');
  for (const generatedAt of ['2026-11-18T23:00:00Z', '2026-11-20T00:00:00Z', 'bad']) {
    assert.deepEqual(await fetchBlockchainPublicSummary({ url: endpoint, now, fetchImpl: mockJson({ ...summary, generatedAt }) }), unavailable);
  }
});
