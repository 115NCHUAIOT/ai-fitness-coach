import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';

function setup() {
  const handlers = {};
  const panel = { open: false };
  const frame = { src: '', getAttribute: () => frame.src, addEventListener: (n, f) => handlers['frame:' + n] = f };
  const map = { hidden: true, querySelector: () => frame };
  const toggle = { attrs: { 'aria-expanded': 'false' }, addEventListener: (n, f) => handlers['map:' + n] = f,
    getAttribute: n => toggle.attrs[n], setAttribute: (n, v) => toggle.attrs[n] = v };
  const message = { value: '', addEventListener: (n, f) => handlers['message:' + n] = f };
  const locationStatus = { textContent: '' };
  const locationRetry = { hidden: false, addEventListener: (n, f) => handlers['location:' + n] = f };
  const calls = [];
  const navigator = { geolocation: { getCurrentPosition: (...args) => calls.push(args) } };
  const links = { 'fitness-location-status': locationStatus, 'fitness-location-retry': locationRetry, 'fitness-food': {}, 'fitness-nutrition': {}, 'fitness-map-toggle': toggle,
    'fitness-map': map, 'text-message': message };
  const document = { getElementById: id => links[id], querySelector: () => panel };
  const window = { isSecureContext: true, location: { href: 'https://192.168.1.2:8001/' }, addEventListener: (n, f) => handlers[n] = f };
  vm.runInNewContext(readFileSync(new URL('./fitnessPanel.js', import.meta.url), 'utf8'), { document, window, navigator, URL });
  return { handlers, panel, frame, map, toggle, message, links, locationStatus, locationRetry, calls };
}

test('completed messages open the relevant data and ordinary conversation closes it', () => {
  const ui = setup();
  assert.equal(ui.panel.open, false);
  ui.handlers['fitness-conversation-text']({ detail: { text: '附近適合慢跑的地圖' } });
  assert.equal(ui.panel.open, true);
  assert.equal(ui.map.hidden, false);
  assert.equal(ui.frame.src, '/map.html#map');
  ui.handlers['fitness-conversation-text']({ detail: { text: '食物的熱量和營養' } });
  assert.equal(ui.panel.open, true);
  assert.equal(ui.map.hidden, true);
  ui.handlers['fitness-conversation-text']({ detail: { text: '你好' } });
  assert.equal(ui.panel.open, false);
});

test('the embedded map scrolls into view without scrolling the coach page', () => {
  const ui = setup();
  const calls = [];
  ui.frame.contentWindow = { location: { hash: '#map' }, scrollY: 50, scrollTo: (...args) => calls.push(args) };
  ui.frame.contentDocument = { getElementById: () => ({ getBoundingClientRect: () => ({ top: 200 }) }) };
  ui.handlers['frame:load']();
  assert.deepEqual(calls, [[0, 250]]);
});

test('map loads on demand and its expanded state follows the control', () => {
  const ui = setup();
  assert.equal(ui.frame.src, '');
  ui.handlers['map:click']();
  assert.equal(ui.map.hidden, false);
  assert.equal(ui.frame.src, '/map.html#map');
  assert.equal(ui.toggle.attrs['aria-expanded'], 'true');
  ui.handlers['map:click']();
  assert.equal(ui.map.hidden, true);
  assert.equal(ui.toggle.attrs['aria-expanded'], 'false');
  assert.equal(ui.links['fitness-food'].href, 'https://192.168.1.2:8002/food.html');
});


test('requests location on load and allows a retry after denial', () => {
  const ui = setup();
  assert.equal(ui.calls.length, 1);
  assert.equal(ui.locationStatus.textContent, '正在要求定位');
  ui.calls[0][1]({ code: 1 });
  assert.equal(ui.locationRetry.hidden, false);
  assert.match(ui.locationStatus.textContent, /瀏覽器設定/);
  ui.handlers['location:click']();
  assert.equal(ui.calls.length, 2);
  ui.calls[1][0]({});
  assert.equal(ui.locationStatus.textContent, '定位成功');
  assert.equal(ui.locationRetry.hidden, true);
});
