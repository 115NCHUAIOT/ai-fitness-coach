import assert from 'node:assert/strict';
import test from 'node:test';
import { ChatView } from '../src/features/chat/chat.js';

test('final response text is shown when no transcript event arrived', () => {
  const displayed = [];
  const view = {
    _asstByResp: new Map(),
    onAssistantActivity() {},
    onTranscript(event) { displayed.push(event); },
  };
  ChatView.prototype.onResponseFinished.call(view, {
    responseId: 'response-1', status: 'completed', transcript: '你好', audible: false,
  });
  assert.deepEqual(displayed, [{ role: 'assistant', text: '你好', partial: false, responseId: 'response-1' }]);
});

test('final response does not duplicate an existing transcript', () => {
  const view = {
    _asstByResp: new Map([['response-1', { hist: {} }]]),
    onAssistantActivity() {},
    onTranscript() { throw new Error('duplicate transcript'); },
  };
  ChatView.prototype.onResponseFinished.call(view, {
    responseId: 'response-1', status: 'completed', transcript: '你好',
  });
  assert.equal(view._asstByResp.size, 0);
});
