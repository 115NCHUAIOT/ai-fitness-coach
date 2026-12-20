import test from 'node:test';
import assert from 'node:assert/strict';
import { S2sRealtimeClient } from '../src/features/realtime/client.js';
import { blockchainTool, executeBlockchainTool } from '../src/features/blockchain/conversation.mjs';

const now = Date.parse('2026-11-24T12:00:00Z');
const valid = { schemaVersion: 1, generatedAt: '2026-11-24T11:59:00Z', publicEvents: 3, latestAnchor: { chainId: 1, txHash: '0x123', anchoredAt: '2026-11-24T11:58:00Z' }, privateData: 'SECRET' };
const fakeSdk = { tool: x => x, RealtimeAgent: class { constructor(options) { Object.assign(this, options); } } };
async function invoke(body, name = blockchainTool.name) {
  globalThis.OpenAIAgentsRealtime = fakeSdk;
  let requests = 0;
  const client = new S2sRealtimeClient({ transport: 'websocket', tools: [blockchainTool], executeTool: call => executeBlockchainTool(call, { url: 'https://example.invalid', now, fetchImpl: async () => { requests++; if (body instanceof Error) throw body; return { ok: true, json: async () => body }; } }) });
  const tool = client._buildAgent().tools.find(t => t.name === name);
  if (!tool) return { output: null, requests };
  const output = await tool.execute({}, null, { toolCall: { callId: '1' } });
  return { output, requests };
}

test('realtime conversation tool returns current public aggregate without raw identifiers', async () => {
  const { output, requests } = await invoke(valid);
  assert.equal(requests, 1);
  assert.match(output, /3 筆/);
  assert.match(output, /錨定/);
  assert.match(output, /無法確認.*個人/);
  assert.doesNotMatch(output, /SECRET|0x123/);
});
test('empty aggregate does not claim an anchor', async () => {
  const { output } = await invoke({ ...valid, publicEvents: 0, latestAnchor: null });
  assert.match(output, /0 筆/);
  assert.match(output, /沒有錨定/);
});
test('unavailable, stale, future, and malformed summaries have no invented count', async () => {
  for (const body of [new Error(), { ...valid, generatedAt: '2026-11-24T11:00:00Z' }, { ...valid, generatedAt: '2026-11-25T00:00:00Z' }, { ...valid, generatedAt: 'invalid' }, { ...valid, latestAnchor: { ...valid.latestAnchor, chainId: '1' } }, { ...valid, latestAnchor: { ...valid.latestAnchor, anchoredAt: 'bad' } }]) {
    const { output } = await invoke(body);
    assert.match(output, /無法取得/);
    assert.doesNotMatch(output, /3 筆|0x123|SECRET/);
  }
});
test('unrelated tool calls do not fetch public data', async () => {
  const { output, requests } = await invoke(valid, 'unrelated');
  assert.equal(output, null);
  assert.equal(requests, 0);
  assert.match(blockchainTool.description, /區塊鏈/);
});
