import test from 'node:test';
import assert from 'node:assert/strict';
import {sessionInstructions, textPrompt} from '../src/features/conversation/prompts.js';

test('normal voice sessions and everyday messages do not acquire math instructions', () => {
  assert.ok(sessionInstructions('  自然說話。  ').startsWith('自然說話。\n\n'));
  assert.doesNotMatch(sessionInstructions('自然說話。'), /LaTeX|KaTeX/);
  assert.equal(textPrompt('你好，今天天氣如何？', false), '你好，今天天氣如何？');
});

test('explicit math requests can still ask the model for formula formatting', () => {
  assert.match(textPrompt('求解 x²=4', true), /LaTeX/);
  assert.match(textPrompt('求解 x²=4', true), /\$\$/);
});

 test('voice prompt plans bare targets without another question and states time conversion', () => {
   const prompt = sessionInstructions('');
   for (const term of ['5公里', '30分鐘', '大安森林公園', 'plan_running_route', '每公里6分鐘', '勿重問', '只有配速', '同一回合只規劃一次']) assert.ok(prompt.includes(term), term);
 });
