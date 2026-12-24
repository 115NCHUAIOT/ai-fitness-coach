import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';

const TAB_NAMES = ['outdoors', 'activity', 'food', 'nutrition', 'math', 'agent'];

function makeElement(id = '', dataset = {}) {
  const listeners = new Map();
  const attributes = {};
  const el = {
    id, dataset, attributes, listeners, children: [], hidden: false, open: false,
    value: '', textContent: '', innerHTML: '', disabled: false, tabIndex: 0,
    addEventListener(type, handler) {
      if (!listeners.has(type)) listeners.set(type, []);
      listeners.get(type).push(handler);
    },
    click() {
      for (const handler of listeners.get('click') || []) handler({});
    },
    async trigger(type, event = {}) {
      const results = (listeners.get(type) || []).map((handler) => handler({ preventDefault() {}, ...event }));
      await Promise.all(results);
    },
    setAttribute(name, value) { attributes[name] = String(value); },
    getAttribute(name) { return attributes[name] ?? null; },
    append(...items) { this.children.push(...items); },
    appendChild(item) { this.children.push(item); return item; },
    replaceChildren(...items) { this.children = [...items]; },
    focus() { this.focused = true; },
    classList: { add() {}, remove() {}, toggle() {} },
  };
  Object.defineProperty(el, 'src', {
    get() { return attributes.src || ''; },
    set(value) { attributes.src = String(value); },
  });
  Object.defineProperty(el, 'firstElementChild', { get() { return this.children[0] || null; } });
  return el;
}

function textOf(node) {
  return [node.textContent || '', ...(node.children || []).map(textOf)].join(' ');
}

function setup(fetchResponse = async () => ({ ok: true, status: 200, json: async () => ({}) })) {
  const windowHandlers = new Map();
  const created = [];
  const nodes = {};
  const tabs = TAB_NAMES.map((name) => makeElement(`tab-${name}`, { panelTab: name }));
  const views = TAB_NAMES.map((name) => makeElement(`fitness-view-${name}`, { panelView: name }));
  for (const view of views) view.hidden = view.dataset.panelView !== 'outdoors';
  const ids = [
    'fitness-panel', 'fitness-panel-status', 'fitness-map-frame', 'fitness-activity-frame', 'fitness-food-frame', 'fitness-outdoor-result',
    'fitness-food-status', 'fitness-math-source', 'fitness-math-render', 'fitness-math-status', 'fitness-math-copy',
    'fitness-agent-events', 'fitness-agent-status', 'fitness-location-status', 'fitness-location-retry',
    'nutrition-stores', 'nutrition-avoid', 'nutrition-day', 'nutrition-form', 'nutrition-results',
    'nutrition-occasion', 'nutrition-diet', 'nutrition-distance', 'nutrition-weight', 'nutrition-budget',
    'nutrition-context', 'nutrition-history',
    'energy-form', 'energy-run', 'energy-mode', 'energy-daily', 'energy-daily-field', 'energy-profile',
    'energy-height', 'energy-age', 'energy-sex', 'energy-activity', 'energy-result',
  ];
  for (const id of ids) nodes[id] = makeElement(id);
  nodes['fitness-panel'].open = false;
  nodes['fitness-outdoor-result'].hidden = true;
  nodes['fitness-math-copy'].textContent = '複製';
  nodes['nutrition-day'].value = '2026-12-20';
  const locationCalls = [];
  const geolocation = { getCurrentPosition: (...args) => locationCalls.push(args) };
  const navigator = {
    geolocation,
    clipboard: { writeText: async (text) => { navigator.copied = text; } },
  };
  const document = {
    getElementById: (id) => nodes[id],
    querySelector: (selector) => selector === '[data-panel-tab="outdoors"]'
      ? tabs.find((tab) => tab.dataset.panelTab === 'outdoors')
      : null,
    querySelectorAll(selector) {
      if (selector === '[data-panel-tab]') return tabs;
      if (selector === '[data-panel-view]') return views;
      if (selector === 'input[name="nutrition-store"]:checked') return created.filter((el) => el.name === 'nutrition-store' && el.checked);
      if (selector === 'input[name="nutrition-avoid"]:checked') return created.filter((el) => el.name === 'nutrition-avoid' && el.checked);
      return [];
    },
    createElement: (tag) => { const el = makeElement(tag); el.tagName = tag.toUpperCase(); created.push(el); return el; },
    createTextNode: (text) => ({ textContent: String(text), children: [] }),
  };
  const window = {
    isSecureContext: true,
    location: {origin: 'http://testserver'},
    katex: { renderToString: (tex) => `<span class="katex">rendered:${tex}</span>` },
    addEventListener: (name, handler) => {
      const previous = windowHandlers.get(name);
      windowHandlers.set(name, previous ? (event) => { previous(event); handler(event); } : handler);
    },
    dispatchEvent: (event) => windowHandlers.get(event.type)?.(event),
  };
  const fetchCalls = [];
  const fetch = async (url, options = {}) => {
    fetchCalls.push({ url, options });
    return fetchResponse(url, options);
  };
  class TestCustomEvent {
    constructor(type, options = {}) { this.type = type; this.detail = options.detail; }
  }
  const crypto = { randomUUID: () => 'test-idempotency-key' };
  vm.runInNewContext(readFileSync(new URL('./fitnessPanel.js', import.meta.url), 'utf8'), {
    document, window, navigator, fetch, crypto, Date, URL, CustomEvent: TestCustomEvent,
  });
  vm.runInNewContext(readFileSync(new URL('./outdoorResult.js', import.meta.url), 'utf8'), {
    document, window, navigator, Date, CustomEvent: TestCustomEvent,
  });
  return {
    nodes, tabs, views, windowHandlers, locationCalls, navigator, fetchCalls,
    emit(name, detail) { windowHandlers.get(name)?.({ detail }); },
  };
}

const flush = () => new Promise((resolve) => setImmediate(resolve));

test('intent routing opens the matching map, activity, and food views', () => {
  const ui = setup();
  ui.emit('fitness-conversation-text', { text: '附近適合慢跑的路線' });
  assert.equal(ui.nodes['fitness-panel'].open, true);
  assert.equal(ui.views.find((view) => view.dataset.panelView === 'outdoors').hidden, false);
  assert.equal(ui.nodes['fitness-map-frame'].src, '/map.html?route-facilities-v3#map');

  ui.emit('fitness-conversation-text', { text: '今天走了幾步，活動紀錄在哪裡' });
  assert.equal(ui.views.find((view) => view.dataset.panelView === 'activity').hidden, false);
  assert.equal(ui.nodes['fitness-activity-frame'].src, '/map.html?route-facilities-v3#gps-distance');
  assert.match(ui.nodes['fitness-panel-status'].textContent, /步數感測器/);

  ui.emit('fitness-conversation-text', { text: '幫我估算這餐的熱量' });
  assert.equal(ui.views.find((view) => view.dataset.panelView === 'food').hidden, false);
  assert.equal(ui.nodes['fitness-food-frame'].src, '/food/food.html');
});

test('negated or quoted keywords do not open a panel, and ordinary chat does not switch it', () => {
  const ui = setup();
  ui.emit('fitness-conversation-text', { text: '不要開地圖' });
  assert.equal(ui.nodes['fitness-panel'].open, false);
  ui.emit('fitness-conversation-text', { text: '「地圖」這個字怎麼念？' });
  assert.equal(ui.nodes['fitness-panel'].open, false);
  ui.emit('fitness-conversation-text', { text: '你好，今天心情不錯' });
  assert.equal(ui.nodes['fitness-panel'].open, false);
});

test('multiple intents remain switchable and the first mentioned view is selected', () => {
  const ui = setup();
  ui.emit('fitness-conversation-text', { text: '附近公園在哪裡？順便估算這餐熱量。' });
  assert.equal(ui.views.find((view) => view.dataset.panelView === 'outdoors').hidden, false);
  const foodTab = ui.tabs.find((tab) => tab.dataset.panelTab === 'food');
  foodTab.trigger('click');
  assert.equal(foodTab.getAttribute('aria-selected'), 'true');
  assert.equal(ui.views.find((view) => view.dataset.panelView === 'food').hidden, false);
  assert.equal(ui.nodes['fitness-food-frame'].src, '/food/food.html');
});

test('math intent fills copyable source and renders only the received LaTeX locally', () => {
  const ui = setup();
  ui.emit('fitness-conversation-text', { text: '求解 x^2-5x+6=0' });
  ui.emit('fitness-assistant-response', { text: '答案是 $$x=2,\\quad x=3$$' });
  assert.equal(ui.views.find((view) => view.dataset.panelView === 'math').hidden, false);
  assert.equal(ui.nodes['fitness-math-source'].value, 'x=2,\\quad x=3');
  assert.match(ui.nodes['fitness-math-render'].children[0].innerHTML, /rendered:x=2/);
});

test('Agent panel uses actual tool events and usage payloads', () => {
  const ui = setup();
  ui.tabs.find((tab) => tab.dataset.panelTab === 'agent').trigger('click');
  ui.emit('fitness-agent-event', { kind: 'call', name: 'web_search', arguments: { query: 'route' } });
  ui.emit('fitness-agent-event', { kind: 'result', name: 'web_search', output: 'result text' });
  ui.emit('fitness-agent-event', { kind: 'usage', usage: { input_tokens: 12, output_tokens: 4, total_tokens: 16 } });
  assert.equal(ui.nodes['fitness-agent-events'].children.length, 3);
  assert.match(textOf(ui.nodes['fitness-agent-events']), /result text/);
  assert.match(textOf(ui.nodes['fitness-agent-events']), /input_tokens/);
});

test('real outdoor tool results fill the dedicated map result card', () => {
  const ui = setup();
  ui.emit('fitness-conversation-text', { text: '附近慢跑路線，目標 3 公里' });
  ui.emit('fitness-domain-result', {
    view: 'outdoors',
    kind: 'plan_running_route',
    data: {
      target_km: 3,
      distance_km: 3.12,
      layout: 'circuit',
      candidate_count: 2,
      source: 'Valhalla / OpenStreetMap',
      weather: { source: 'Open-Meteo', condition: '晴時多雲', temperature_c: 24, valid_at: '2026-12-20T01:00:00Z' },
    },
  });
  assert.equal(ui.nodes['fitness-panel'].open, true);
  assert.equal(ui.nodes['fitness-outdoor-result'].hidden, false);
  assert.match(textOf(ui.nodes['fitness-outdoor-result']), /3\.12 km/);
  assert.match(textOf(ui.nodes['fitness-outdoor-result']), /Open-Meteo/);
});

test('a domain result cannot auto-open a negated or quoted outdoor intent', () => {
  const ui = setup();
  ui.emit('fitness-conversation-text', { text: '不要查附近地圖；只解釋「天氣」這個詞。' });
  ui.emit('fitness-domain-result', {
    view: 'outdoors',
    kind: 'get_current_weather',
    data: { condition: '晴', temperature_c: 24, precipitation_mm: 0, source: 'fixture', valid_at: '2026-12-20' },
  });
  assert.equal(ui.nodes['fitness-panel'].open, false);
  assert.equal(ui.nodes['fitness-outdoor-result'].hidden, true);
});

test('nutrition preview uses the API contract and saves a user-confirmed plan', async () => {
  const preview = {
    message: '依商品標示整理。',
    plans: [{
      id: 'product-a', version: 'a'.repeat(64), name: '測試餐', store_name: '全家',
      data_status: 'verified', price_twd: 80,
      nutrients: { kcal: 300, protein_g: 15, carbs_g: 40, fat_g: 8 },
      targets: { assumed_distance: true, assumed_weight: true },
      items: [{ name: '商品A', source_url: 'https://example.test/item', verified_on: '2026-12-01' }],
    }],
  };
  const ui = setup(async (url, options = {}) => {
    if (String(url).startsWith('/api/nutrition/context')) {
      return { ok: true, status: 200, json: async () => ({ day: '2026-12-20', missing_records: true, meals: 0 }) };
    }
    if (url === '/api/meal-plans/preview') return { ok: true, status: 200, json: async () => preview };
    if (url === '/api/meal-plans' && options.method === 'POST') return { ok: true, status: 200, json: async () => ({ id: 'saved-plan' }) };
    return { ok: false, status: 404, json: async () => ({ detail: 'not found' }) };
  });
  ui.emit('fitness-conversation-text', { text: '幫我規劃運動後營養菜單' });
  await flush();
  ui.nodes['nutrition-occasion'].value = 'after_run';
  ui.nodes['nutrition-diet'].value = 'omnivore';
  await ui.nodes['nutrition-form'].trigger('submit');
  const resultText = textOf(ui.nodes['nutrition-results']);
  assert.match(resultText, /測試餐/);
  assert.match(resultText, /使用服務預設值/);
  const card = ui.nodes['nutrition-results'].children.find((child) => child.className === 'nutrition-plan');
  const saveButton = card.children.find((child) => child.textContent === '確認保存此菜單');
  await saveButton.trigger('click');
  const saveCall = ui.fetchCalls.find((call) => call.url === '/api/meal-plans' && call.options.method === 'POST');
  assert.ok(saveCall);
  assert.equal(saveCall.options.headers['Idempotency-Key'], 'test-idempotency-key');
  assert.equal(JSON.parse(saveCall.options.body).recipe_id, 'product-a');
});

test('requests location on load and allows a retry after denial', () => {
  const ui = setup();
  assert.equal(ui.locationCalls.length, 1);
  assert.equal(ui.nodes['fitness-location-status'].textContent, '正在要求定位');
  ui.locationCalls[0][1]({ code: 1 });
  assert.equal(ui.nodes['fitness-location-retry'].hidden, false);
  assert.match(ui.nodes['fitness-location-status'].textContent, /瀏覽器設定/);
  ui.nodes['fitness-location-retry'].trigger('click');
  assert.equal(ui.locationCalls.length, 2);
  ui.locationCalls[1][0]({ coords: { latitude: 25.0, longitude: 121.5 } });
  assert.equal(ui.nodes['fitness-location-status'].textContent, '定位成功');
  assert.equal(ui.nodes['fitness-location-retry'].hidden, true);
});


test('allowlist changes refresh the existing food frame and active nutrition; 401 explains allowlist', async () => {
  let allowed = false;
  const app = setup(async () => ({ok: allowed, status: allowed ? 200 : 401,
    json: async () => allowed ? {missing_records: true} : {detail: 'Authentication required'}}));
  const messages = [];
  app.nodes['fitness-food-frame'].contentWindow = {postMessage: (...args) => messages.push(args)};
  app.tabs.find(tab => tab.dataset.panelTab === 'food').click();
  const src = app.nodes['fitness-food-frame'].src;
  app.tabs.find(tab => tab.dataset.panelTab === 'nutrition').click();
  await flush();
  assert.match(textOf(app.nodes['nutrition-results']), /白名單/);
  allowed = true;
  app.emit('avatar-access-changed', {demoAllowed: true});
  await flush();
  assert.equal(messages[0][0].type, 'demo-access-refresh');
  assert.equal(messages[0][1], 'http://testserver');
  assert.equal(app.nodes['fitness-food-frame'].src, src);
  assert.match(textOf(app.nodes['nutrition-results']), /尚無已確認/);
  allowed = false;
  app.emit('avatar-access-changed', {demoAllowed: false});
  await flush();
  assert.match(textOf(app.nodes['nutrition-results']), /白名單/);
});

const reply = (body, status = 200) => ({ ok: status === 200, status, json: async () => body });
const balance = (extra = {}) => ({ daily_kcal: 1750, daily_estimated: false, run_kcal: 136, intake_kcal: 1450, remaining_kcal: 436, ...extra });

function energySetup(result = balance()) {
  const plans = [{ id: 'a', name: 'A', nutrients: { kcal: 291 } }, { id: 'b', name: 'B', nutrients: { kcal: 600 } }];
  const ui = setup(async (url) => url.includes('energy-balance') ? reply(result)
    : url.includes('preview') ? reply({ plans }) : reply({ missing_records: true }));
  ui.nodes['energy-run'].value = '136';
  ui.nodes['energy-daily'].value = '1750';
  ui.nodes['energy-mode'].value = 'direct';
  ui.nodes['nutrition-occasion'].value = 'after_run';
  ui.nodes['nutrition-diet'].value = 'omnivore';
  ui.cards = () => ui.nodes['nutrition-results'].children.filter((node) => node.className === 'nutrition-plan');
  ui.lines = () => ui.cards().map((card) => card.children.find((node) => node.className === 'nutrition-balance'));
  return ui;
}

test('energy balance is shown and menus are annotated without reordering', async () => {
  const ui = energySetup();
  await ui.nodes['nutrition-form'].trigger('submit');
  assert.deepEqual(ui.lines().map((line) => line.hidden), [true, true]);
  await ui.nodes['energy-form'].trigger('submit');
  assert.match(ui.nodes['energy-result'].textContent, /1,750 ＋ 跑步 136 － 已確認攝取 1,450 ＝ 還可以吃約 436 大卡/);
  assert.deepEqual(ui.cards().map((card) => card.children[0].textContent), ['A', 'B']);
  assert.match(ui.lines()[0].textContent, /還剩約 145 大卡 · 符合熱量收支/);
  assert.match(ui.lines()[1].textContent, /超出約 164 大卡/);
  await ui.nodes['nutrition-day'].trigger('change');
  assert.equal(ui.nodes['energy-result'].textContent, '');
  assert.deepEqual(ui.lines().map((line) => line.hidden), [true, true]);
});

test('no confirmed meals is not treated as zero intake', async () => {
  const ui = energySetup(balance({ intake_kcal: null, remaining_kcal: null }));
  await ui.nodes['nutrition-form'].trigger('submit');
  await ui.nodes['energy-form'].trigger('submit');
  assert.match(ui.nodes['energy-result'].textContent, /還沒有已確認的飲食紀錄，無法計算/);
  assert.deepEqual(ui.lines().map((line) => line.hidden), [true, true]);
});

test('a negative balance states the excess without diet advice', async () => {
  const ui = energySetup(balance({ remaining_kcal: -200, daily_estimated: true }));
  await ui.nodes['energy-form'].trigger('submit');
  assert.match(ui.nodes['energy-result'].textContent, /已超出約 200 大卡/);
  assert.match(ui.nodes['energy-result'].textContent, /公式估算/);
  assert.doesNotMatch(ui.nodes['energy-result'].textContent, /斷食|少吃|多跑/);
});

test('predicted calories are accepted only from the map frame and never override a manual value', () => {
  const ui = energySetup();
  const frame = {};
  ui.nodes['fitness-map-frame'].contentWindow = frame;
  ui.nodes['energy-run'].value = '';
  const send = (source, origin, kcal) => ui.windowHandlers.get('message')({ source, origin, data: { type: 'fitness-run-prediction', kcal } });
  send({}, 'http://testserver', 500);
  send(frame, 'https://evil.example', 500);
  send(frame, 'http://testserver', 6000);
  send(frame, 'http://testserver', '500');
  assert.equal(ui.nodes['energy-run'].value, '');
  send(frame, 'http://testserver', 136);
  assert.equal(ui.nodes['energy-run'].value, '136');
  ui.nodes['energy-run'].value = '300';
  ui.nodes['energy-run'].trigger('input');
  send(frame, 'http://testserver', 136);
  assert.equal(ui.nodes['energy-run'].value, '300');
});
