import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import vm from 'node:vm';

const source = await readFile(new URL('../src/features/avatar/avatarAccess.js', import.meta.url), 'utf8');

function harness(data) {
  const listeners = new Map();
  const events = [];
  const buttons = [{disabled: false}, {disabled: false}];
  const make = extra => ({addEventListener(name, fn) { listeners.set(`${extra.id}:${name}`, fn); }, ...extra});
  const panel = make({id: 'avatar-access'});
  const status = {textContent: ''};
  const dialog = make({id: 'avatar-email-dialog', open: false, showModal() { this.open = true; }, close() { this.open = false; }});
  const form = make({id: 'avatar-email-form', querySelectorAll: () => buttons});
  const emailInput = {value: '', focus() {}};
  const result = {textContent: ''};
  const skip = make({id: 'avatar-email-skip'});
  const change = make({id: 'avatar-access-change'});
  let locked;
  const document = {
    getElementById(id) {
      return ({'avatar-access': panel, 'avatar-access-status': status, 'avatar-access-change': change,
        'avatar-email-dialog': dialog, 'avatar-email-form': form, 'avatar-email-input': emailInput,
        'avatar-email-result': result, 'avatar-email-skip': skip})[id];
    },
    body: {classList: {toggle: (_name, value) => { locked = value; }}},
  };
  const window = {dispatchEvent: event => { events.push(event); }};
  const fetch = async (url, options) => ({ok: true, json: async () => data, url, options});
  vm.runInNewContext(source, {document, window, fetch, CustomEvent: class CustomEvent { constructor(type, init) { this.type = type; this.detail = init.detail; } }});
  return {listeners, events, status, dialog, emailInput, result, window, get locked() { return locked; }};
}

test('prompts for email and enables avatar for an allowlisted address', async () => {
  const app = harness({avatarAllowed: true, demoAllowed: true});
  assert.equal(app.dialog.open, true);
  app.emailInput.value = 'ALLOWED@example.com';
  app.listeners.get('avatar-email-form:submit')({preventDefault() {}});
  assert.equal(await app.window.avatarAccessReady, true);
  assert.equal(app.locked, false);
  assert.match(app.status.textContent, /已啟用/);
  assert.equal(app.emailInput.value, '');
  assert.equal(app.events[0].type, 'avatar-access-changed');
  assert.equal(app.events[0].detail.demoAllowed, true);
});

test('non-whitelisted email leaves voice available and avatar locked', async () => {
  const app = harness({avatarAllowed: false});
  app.emailInput.value = 'visitor@example.com';
  app.listeners.get('avatar-email-form:submit')({preventDefault() {}});
  assert.equal(await app.window.avatarAccessReady, false);
  assert.equal(app.locked, true);
  assert.match(app.status.textContent, /語音回覆仍可使用/);
});
