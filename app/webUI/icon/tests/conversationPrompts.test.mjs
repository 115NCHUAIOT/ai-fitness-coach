import test from 'node:test';
import assert from 'node:assert/strict';
import {sessionInstructions, textPrompt} from '../src/features/conversation/prompts.js';

test('normal voice sessions and everyday messages do not acquire math instructions', () => {
  assert.equal(sessionInstructions('  自然說話。  '), '自然說話。');
  assert.equal(textPrompt('你好，今天天氣如何？', false), '你好，今天天氣如何？');
});

test('explicit math requests can still ask the model for formula formatting', () => {
  assert.match(textPrompt('求解 x²=4', true), /LaTeX/);
  assert.match(textPrompt('求解 x²=4', true), /\$\$/);
});
