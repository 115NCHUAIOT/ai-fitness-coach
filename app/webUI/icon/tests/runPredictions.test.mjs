import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import vm from 'node:vm';
import { createRunPredictions, parsePace, parseWeight, pickHours } from '../../openStreet/src/modules/runPredictions.js';

function element(tag = 'div') {
  return {
    tag, children: [], textContent: '', hidden: true, value: '', style: {}, listeners: {}, attributes: {},
    append(...items) { this.children.push(...items); },
    replaceChildren(...items) { this.children = [...items]; },
    setAttribute(name, value) { this.attributes[name] = value; },
    addEventListener(type, handler) { this.listeners[type] = handler; },
  };
}
const textOf = (node) => [node.textContent, ...node.children.map(textOf)].join(' ');
const find = (node, tag) => node.tag === tag ? node : node.children.map((child) => find(child, tag)).find(Boolean);

const hours = Array.from({ length: 8 }, (_, i) => ({
  at: `2026-07-01T${14 + i}:00:00+08:00`, temperature_c: 30 - i, rain_pct: 10, precipitation_mm: 0, warnings: [],
}));
const data = (extra = {}) => ({
  calories: { kcal: 136, flat_kcal: 133, climb_kcal: 3 },
  duration: { seconds: 740, climb_s: 20, finish_at: '2026-07-01T18:12:20+08:00' },
  difficulty: { level: '輕鬆', criteria: { distance: '輕鬆', ascent: '輕鬆', temperature: '中等' }, missing: [] },
  hydration: { total_ml: 400, before_ml: 200, during_ml: 0, after_ml: 200 },
  best_start: { day: '今天', best_at: hours[4].at, hours },
  inputs: { weight_kg: 60, pace_min_per_km: 6, departure_at: hours[4].at },
  assumed_weight: true, assumed_pace: true, weather_source: 'Open-Meteo', ...extra,
});
const route = (extra = {}) => ({
  distance_km: 2, geojson: { coordinates: [[120.67, 24.12], [120.68, 24.13]] },
  terrain: { ascent_m: 12 }, facilities: { shops: 2 }, ...extra,
});
const reply = (body) => ({ ok: true, json: async () => ({ data: body }) });

function setup(respond = async () => reply(data())) {
  const nodes = { root: element(), weight: element(), pace: element(), weightError: element(), paceError: element() };
  const calls = [], results = [];
  const predictions = createRunPredictions({
    ...nodes, departure: () => '', delay: 1, document: { createElement: element },
    fetch: async (url, options) => { calls.push({ url, body: JSON.parse(options.body), signal: options.signal }); return respond(calls.length); },
    onResult: (result) => results.push(result),
  });
  return { ...nodes, predictions, calls, results, text: () => textOf(nodes.root) };
}

test('inputs accept minutes:seconds and reject out-of-range values', () => {
  assert.equal(parsePace('6:30').value, 6.5);
  assert.equal(parsePace('').value, null);
  assert.ok(parsePace('2:59').error && parsePace('6:75').error && parsePace('abc').error);
  assert.ok(parseWeight('29').error);
  assert.equal(parseWeight('72.5').value, 72.5);
});

test('sends the first route point as lat/lon and shows all five cards', async () => {
  const ui = setup();
  await ui.predictions.show(route());
  assert.deepEqual(ui.calls[0].body, { lat: 24.12, lon: 120.67, distance_km: 2, ascent_m: 12,
    weight_kg: null, pace_min_per_km: null, departure_at: null });
  for (const part of ['約 136 大卡', '約 12 分 20 秒', '18:12', '約 400 毫升', '口渴再喝', '沿線便利商店：2 家', '今天 18:00', '預設值']) {
    assert.match(ui.text(), new RegExp(part));
  }
  assert.deepEqual(ui.results, [{ kcal: 136, distance_km: 2 }]);
});

test('missing ascent, weather and facilities are reported, never zero', async () => {
  const ui = setup(async () => reply(data({
    calories: { kcal: 133, flat_kcal: 133, climb_kcal: null },
    duration: { seconds: 720, climb_s: null, finish_at: '2026-07-01T18:12:00+08:00' },
    difficulty: { level: '輕鬆', criteria: { distance: '輕鬆', ascent: null, temperature: null }, missing: ['ascent', 'temperature'] },
    hydration: null, best_start: null, weather_source: null,
  })));
  await ui.predictions.show(route({ terrain: null, facilities: { shops: null } }));
  assert.equal(ui.calls[0].body.ascent_m, null);
  for (const part of ['未計入爬升', '爬升、氣溫資料不足', '天氣資料不足', '沿線便利商店：資料不足']) {
    assert.match(ui.text(), new RegExp(part));
  }
  assert.doesNotMatch(ui.text(), /便利商店：0/);
});

test('no suitable hour is stated and millimetres are not shown as percent', async () => {
  const wet = hours.map((hour) => ({ ...hour, rain_pct: null, precipitation_mm: 2, warnings: ['雷雨'] }));
  const ui = setup(async () => reply(data({ best_start: { day: '今天', best_at: null, hours: wet } })));
  await ui.predictions.show(route());
  assert.match(ui.text(), /這段時間不建議戶外跑步/);
  assert.match(ui.text(), /雨量（毫米）/);
  assert.doesNotMatch(ui.text(), /降雨機率/);
});

test('at most eight consecutive hours including the best one', () => {
  const day = Array.from({ length: 17 }, (_, i) => ({ at: i }));
  for (const best of [0, 8, 16]) {
    const picked = pickHours(day, best);
    assert.equal(picked.length, 8);
    assert.ok(picked.some((hour) => hour.at === best));
  }
});

test('the same routeKey is computed once', async () => {
  const ui = setup();
  await ui.predictions.show(route(), 'a');
  await ui.predictions.show(route(), 'a');
  assert.equal(ui.calls.length, 1);
  await ui.predictions.show(route(), 'b');
  assert.equal(ui.calls.length, 2);
});

test('an older response cannot overwrite a newer one', async () => {
  let release;
  const ui = setup((n) => n === 1 ? new Promise((resolve) => { release = resolve; })
    : reply(data({ calories: { kcal: 200, flat_kcal: 200, climb_kcal: 0 } })));
  const first = ui.predictions.show(route(), 'a');
  await ui.predictions.show(route(), 'b');
  release(reply(data()));
  await first;
  assert.equal(ui.calls[0].signal.aborted, true);
  assert.match(ui.text(), /約 200 大卡/);
  assert.doesNotMatch(ui.text(), /約 136 大卡/);
});

test('failure offers retry without throwing; invalid input is not sent', async () => {
  const ui = setup(async (n) => { if (n === 1) throw new Error('offline'); return reply(data()); });
  await ui.predictions.show(route());
  assert.match(ui.text(), /預測暫時無法使用/);
  find(ui.root, 'button').listeners.click();
  await new Promise((resolve) => setImmediate(resolve));
  assert.match(ui.text(), /約 136 大卡/);
  ui.weight.value = '10';
  ui.predictions.refresh();
  await new Promise((resolve) => setTimeout(resolve, 20));
  assert.equal(ui.calls.length, 2);
  assert.match(ui.weightError.textContent, /30 到 200/);
  ui.predictions.clear();
  assert.equal(ui.root.hidden, true);
});

// 用 outdoors.js 實際的「接收主頁路線」與「規劃按鈕」兩段程式，接上真的預測模組。
async function planningPage() {
  const source = await readFile(new URL('../../openStreet/src/pages/outdoors.js', import.meta.url), 'utf8');
  const jump = element('button');
  const nodes = { root: element(), weight: element(), pace: element(), weightError: element(), paceError: element() };
  const calls = [], plans = [];
  const predictions = createRunPredictions({
    ...nodes, jump, departure: () => '', delay: 1, document: { createElement: element },
    fetch: async (url) => { calls.push(url); return reply(data()); },
  });
  const controls = {};
  const $ = (id) => controls[id] ??= { textContent: '', value: '', valueAsNumber: 3, disabled: false, checkValidity: () => true };
  const window = { location: { origin: 'https://coach.test' }, parent: { postMessage() {} },
    addEventListener(type, handler) { this.receive = handler; } };
  const context = vm.createContext({ $, predictions, window, AbortController, Date, Number, JSON, Array, Math,
    tileURL: 'tiles', originPoint: [24.12, 120.67], locationSource: 'map_pin', locationTime: null, selected: null,
    tracker: { tracking: false }, time: { value: '' }, publishContext() {}, drawMap() {}, showRouteFacilities() {},
    planRoute: (body, { signal }) => new Promise((resolve, reject) => {
      plans.push(reject);
      signal.addEventListener('abort', () => reject(new Error('aborted')));
    }),
  });
  vm.runInContext(source.slice(source.indexOf('let planRequest = null;'), source.indexOf('function showError')), context);
  vm.runInContext(source.slice(source.indexOf('// Only the same-origin coach frame')), context);
  window.receive({ origin: window.location.origin, source: window.parent, data: { type: 'fitness-run-route', routeKey: 'home-1',
    route: { ...route(), geojson: { type: 'LineString', coordinates: route().geojson.coordinates } } } });
  await new Promise((resolve) => setImmediate(resolve));
  const unchanged = () => {
    assert.equal(nodes.root.hidden, false);
    assert.equal(jump.hidden, false);
    assert.match(textOf(nodes.root), /約 136 大卡/);
    assert.equal(calls.length, 1);
  };
  return { $, plans, jump, predictions, unchanged };
}

test('cancelling a plan in progress keeps the route sent by the coach and its prediction', async () => {
  for (const change of ['plan-km', 'plan-preference']) {
    const page = await planningPage();
    page.unchanged();
    const pending = page.$('plan-run').onclick();
    page.unchanged();
    const control = page.$(change);
    (control.oninput ?? control.onchange)();
    await pending;
    page.unchanged();
  }
});

test('a failed plan keeps the old prediction; clearing removes the jump button', async () => {
  const page = await planningPage();
  const pending = page.$('plan-run').onclick();
  page.plans[0](new Error('規劃失敗。'));
  await pending;
  assert.match(page.$('plan-status').textContent, /規劃失敗/);
  page.unchanged();
  page.predictions.clear();
  assert.equal(page.jump.hidden, true);
});
