import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import vm from 'node:vm';

const sharedSource = (await readFile(new URL('../../dataWindow/runAssist.mjs', import.meta.url), 'utf8')).split('export function createRunTracker')[0].replaceAll('export function', 'function').replaceAll('export const', 'const');
const mainSource = await readFile(new URL('../src/main.js', import.meta.url), 'utf8');
const source = await readFile(new URL('../src/features/dataAgent/dataAgent.js', import.meta.url), 'utf8');

function createAgent(fetchImpl) {
  const listeners = new Map();
  const events = [], mapMessages = [];
  const elements = new Map();
  const element = () => ({
    contentWindow: {postMessage(message) { mapMessages.push(message); }},
    dataset: {}, children: [], hidden: false, textContent: '', value: '',
    addEventListener() {}, append() {}, replaceChildren() {},
    setAttribute() {}, focus() {}, click() {},
    classList: {add() {}, remove() {}, toggle() {}},
  });
  const document = {
    getElementById(id) {
      if (!elements.has(id)) elements.set(id, element());
      return elements.get(id);
    },
    querySelectorAll() { return []; },
  };
  const window = {
    addEventListener(name, handler) { listeners.set(name, handler); },
    dispatchEvent(event) { events.push(event); return true; },
    location: {origin: 'https://coach.example'},
    isSecureContext: true,
  };
  const context = vm.createContext({
    document, window, navigator: {geolocation: {getCurrentPosition(ok) { ok({coords: {latitude: 25, longitude: 121}}); }}}, fetch: fetchImpl,
    CustomEvent: class CustomEvent { constructor(type, options) { this.type = type; this.detail = options.detail; } },
    console, setTimeout() {}, clearTimeout,
  });
  vm.runInContext(sharedSource + '\nconst runAssist = {DEFAULT_RUN_PACE_MIN_PER_KM, parseRunDistance, parseRunDuration, parseRunPace, runDistanceForDuration, resolveRunDistance, isRunRouteRequest, showRunRoute};', context);
  vm.runInContext(source.replaceAll("import('/runAssist.mjs?v=route-duration-default-v1')", 'Promise.resolve(runAssist)'), context);
  const realtime = mainSource.slice(mainSource.indexOf('async function runOutdoorTool('), mainSource.indexOf('/**\n * Run the function the model called.'));
  vm.runInContext(`const currentBrowserLocation = async () => ({lat: 25, lon: 121});
    const outdoorToolSummary = (name, data) => data;
    ${realtime.replaceAll("import('/runAssist.mjs?v=route-duration-default-v1')", 'Promise.resolve(runAssist)')}`, context);
  return {window, listeners, elements, events, mapMessages, runOutdoorTool: context.runOutdoorTool};
}

test('DeepSeek key stays out of the local backend and is sent only to DeepSeek', async () => {
  const requests = [];
  const {window, listeners} = createAgent(async (url, options) => {
    requests.push([url, options]);
    return new Response(JSON.stringify({choices: [{message: {tool_calls: []}}]}), {
      status: 200, headers: {'content-type': 'application/json'},
    });
  });
  window.setDataAgentApiKey('user-secret-key');
  await listeners.get('fitness-conversation-text')({detail: {text: '你好', itemId: 'one'}});
  assert.equal(requests.length, 1);
  assert.equal(requests[0][0], 'https://api.deepseek.com/chat/completions');
  assert.equal(requests[0][1].headers.Authorization, 'Bearer user-secret-key');
  assert.equal(requests[0][1].body.includes('user-secret-key'), false);
  assert.equal(source.includes('localStorage'), false);
  assert.equal(source.includes('/api/v1/coach/data-intent'), false);
});

test('DeepSeek tool arguments are validated before any local action', async () => {
  const requests = [];
  const {window, listeners} = createAgent(async (url, options) => {
    requests.push([url, options]);
    return new Response(JSON.stringify({choices: [{message: {tool_calls: [
      {function: {name: 'plan_running_route', arguments: '{"distance_km":200}'}},
    ]}}]}), {status: 200, headers: {'content-type': 'application/json'}});
  });
  window.setDataAgentApiKey('user-secret-key');
  await listeners.get('fitness-conversation-text')({detail: {text: '幫我看看戶外活動', itemId: 'two'}});
  assert.equal(requests.length, 1);
  assert.equal(requests[0][0], 'https://api.deepseek.com/chat/completions');
});

const route = {target_km: 5, distance_km: 5.05, geojson: {type: 'LineString', coordinates: [[121, 25], [121.01, 25]]},
  facilities: {places: [{name: '沿路公廁', kind: 'wc', distance: 100}], source: 'fixture'}};
const response = data => new Response(JSON.stringify(data), {status: 200});

for (const [text, distance] of [
  ['規劃跑步 5km 路線，要有公廁和便利商店', 5],
  ['幫我規劃跑步 3 km 路線，要有公廁和便利商店', 3],
  ['我想跑2公里，規劃路線', 2],
  ['跑到附近公園，2公里', 2],
  ['規劃跑五點五公里路線', 5.5],
  ['我想跑五公里，沿路要有公廁和便利商店', 5],
  ['跑步路線 3 公里改成 5 公里', 5],
  ['plan a running route 3 km changed to 5 km', 5],
]) {
  test(`route bypasses selector and renders route/facilities: ${text}`, async () => {
    const requests = [];
    const ui = createAgent(async (url, options) => { requests.push([url, options]); return response({data: route}); });
    await ui.listeners.get('fitness-conversation-text')({detail: {text}});
    assert.equal(requests.length, 1);
    assert.equal(requests[0][0], '/api/v1/coach/run-plans/preview');
    assert.equal(requests[0][1].method, 'POST');
    assert.equal(JSON.parse(requests[0][1].body).distance_km, distance);
    assert.deepEqual(JSON.parse(JSON.stringify(ui.mapMessages[0].route)), route);
    assert.ok(ui.events.some(event => event.detail.kind === 'find_nearby_facilities' && event.detail.data.places[0].name === '沿路公廁'));
  });
}

for (const text of ['規劃跑步路線', '規劃跑步 3 公里或 5 公里路線', '規劃跑步 3 或 5 km 路線', '規劃跑步 200 公里路線', '規劃跑步 -3 km 路線']) {
  test(`route asks for a single supported distance: ${text}`, async () => {
    const requests = [];
    const ui = createAgent(async url => { requests.push(url); return response({}); });
    await ui.listeners.get('fitness-conversation-text')({detail: {text}});
    assert.deepEqual(requests, []);
    assert.ok(ui.events.some(event => event.type === 'fitness-data-guidance' && /多少公里/.test(event.detail.text)));
    ui.window.fitnessLastIntentText = text;
    await assert.rejects(ui.runOutdoorTool('plan_running_route', {distance_km: 3}), /明確公里數/);
    assert.deepEqual(requests, []);
  });
}

test('distance reply and later correction keep route context without a selector key', async () => {
  const distances = [];
  const ui = createAgent(async (url, options) => { distances.push(JSON.parse(options.body).distance_km); return response(route); });
  const say = text => ui.listeners.get('fitness-conversation-text')({detail: {text}});
  await say('幫我規劃跑步路線');
  await say('三公里');
  await say('改成五公里');
  assert.deepEqual(distances, [3, 5]);
});

test('route context accepts a natural distance answer without asking again', async () => {
  const distances = [];
  const ui = createAgent(async (_url, options) => {
    distances.push(JSON.parse(options.body).distance_km);
    return response({data: route});
  });
  const say = text => ui.listeners.get('fitness-conversation-text')({detail: {text}});
  await say('幫我規劃跑步路線');
  await say('我想跑2公里');
  assert.deepEqual(distances, [2]);
});

test('a previously stated pace converts a 30-minute route request', async () => {
  const distances = [];
  const ui = createAgent(async (_url, options) => {
    distances.push(JSON.parse(options.body).distance_km);
    return response({data: route});
  });
  const say = text => ui.listeners.get('fitness-conversation-text')({detail: {text}});
  await say('我的配速是每公里6分鐘');
  await say('我想跑30分鐘，規劃路線');
  assert.deepEqual(distances, [5]);
});

test('a timed route without a pace uses the explicit default and plans immediately', async () => {
  const distances = [];
  const ui = createAgent(async (_url, options) => {
    distances.push(JSON.parse(options.body).distance_km);
    return response({data: route});
  });
  const say = text => ui.listeners.get('fitness-conversation-text')({detail: {text}});
  await say('我想跑30分鐘');
  assert.deepEqual(distances, [5]);
  const guidance = ui.events.filter(event => event.type === 'fitness-data-guidance').map(event => event.detail.text).join('\n');
  assert.match(guidance, /預設配速.*6.*分鐘/);
  assert.doesNotMatch(guidance, /請告訴我.*配速/);
});

test('realtime uses shared Chinese/corrected distance and renders returned facilities', async () => {
  const requests = [];
  const ui = createAgent(async (url, options) => { requests.push([url, JSON.parse(options.body)]); return response(route); });
  ui.window.fitnessLastIntentText = '規劃跑步三公里路線，改成五公里';
  await ui.runOutdoorTool('plan_running_route', {distance_km: 3});
  assert.equal(requests[0][0], '/api/v1/coach/run-plans/preview');
  assert.equal(requests[0][1].distance_km, 5);
  assert.equal(ui.mapMessages[0].route.facilities.places[0].name, '沿路公廁');
});

test('realtime converts a timed request with pace remembered in the current page', async () => {
  const requests = [];
  const ui = createAgent(async (url, options) => { requests.push([url, JSON.parse(options.body)]); return response(route); });
  ui.window.fitnessLastIntentText = '我想跑30分鐘，規劃路線';
  ui.window.fitnessRunPaceMinPerKm = 6;
  await ui.runOutdoorTool('plan_running_route', {distance_km: 3});
  assert.equal(requests[0][1].distance_km, 5);
});

for (const width of [390, 700, 701, 1280]) {
  test(`route reveal respects phone breakpoint at ${width}px`, () => {
    const frames = [];
    const panel = {open: true, scrollTop: 0, getBoundingClientRect: () => ({top: 220}),
      querySelector: () => ({getBoundingClientRect: () => ({height: 52})})};
    const map = {getClientRects: () => [{}], getBoundingClientRect: () => ({top: 928})};
    const context = vm.createContext({window: {
      matchMedia: query => { assert.equal(query, '(max-width: 700px)'); return {matches: width <= 700}; },
      requestAnimationFrame: callback => frames.push(callback),
    }, document: {getElementById: id => id === 'fitness-panel' ? panel : map}});
    vm.runInContext(sharedSource + '\nrevealRunRoute();', context);
    assert.equal(panel.scrollTop, 0, 'wait for result layout');
    frames.forEach(callback => callback());
    assert.equal(panel.scrollTop, width <= 700 ? 648 : 0);
    panel.open = false;
    panel.scrollTop = 0;
    vm.runInContext('revealRunRoute()', context);
    frames.forEach(callback => callback());
    assert.equal(panel.scrollTop, 0, 'do not scroll a dismissed panel');
  });
}

test('route message renders included facilities and clears stale markers without fetching', async () => {
  const outdoors = await readFile(new URL('../../openStreet/src/pages/outdoors.js', import.meta.url), 'utf8');
  const calls = [];
  let receive;
  const parent = {};
  const context = vm.createContext({tileURL: 'fixture', window: {
    parent, location: {origin: 'https://coach.example'},
    addEventListener: (name, callback) => { receive = callback; },
  }, drawMap: route => calls.push(['route', route]),
  showRouteFacilities: (places, source) => calls.push(['facilities', places, source])});
  vm.runInContext(outdoors.slice(outdoors.indexOf('// Only the same-origin coach frame')), context);
  const message = {origin: 'https://coach.example', source: parent, data: {type: 'fitness-run-route', route}};
  receive({...message, origin: 'https://other.example'});
  receive({...message, source: {}});
  receive({...message, data: {type: 'fitness-run-route', route: {geojson: {type: 'Point'}}}});
  assert.equal(calls.length, 0);
  receive(message);
  assert.deepEqual(calls[1], ['facilities', route.facilities.places, 'fixture']);
  receive({...message, data: {type: 'fitness-run-route', route: {...route, facilities: null}}});
  assert.equal(calls[3][1].length, 0);
});

test('only successful outdoor route results schedule a mobile reveal', async () => {
  const source = await readFile(new URL('../../dataWindow/runAssist.mjs', import.meta.url), 'utf8');
  const listeners = new Map();
  const frames = [];
  const context = vm.createContext({document: {getElementById: () => null}, window: {
    addEventListener: (name, callback) => listeners.set(name, callback),
    matchMedia: () => ({matches: true}), requestAnimationFrame: callback => frames.push(callback),
  }});
  vm.runInContext(source.replaceAll('export function', 'function').replaceAll('export const', 'const'), context);
  const receive = detail => listeners.get('fitness-domain-result')({detail});
  receive({view: 'outdoors', kind: 'find_nearby_facilities', data: route.facilities});
  receive({view: 'outdoors', kind: 'plan_running_route', error: 'fixture failure'});
  receive({view: 'outdoors', kind: 'plan_running_route'});
  receive({view: 'food', kind: 'plan_running_route', data: route});
  assert.equal(frames.length, 0);
  receive({view: 'outdoors', kind: 'plan_running_route', data: route});
  assert.equal(frames.length, 1);
});

for (const [pace, distance] of [
  ['每公里6分鐘', 5],
  ['每公里6分30秒', 4.62],
  ['6:30/km', 4.62],
  ['每公里7分鐘，改成每公里6分30秒', 4.62],
  ['6分鐘/公里，改成6:30/km', 4.62],
]) {
  test(`an explicit pace overrides the timed-route default: ${pace}`, async () => {
    const distances = [];
    const ui = createAgent(async (url, options) => {
      assert.equal(url, '/api/v1/coach/run-plans/preview');
      distances.push(JSON.parse(options.body).distance_km);
      return response(route);
    });
    const say = text => ui.listeners.get('fitness-conversation-text')({detail: {text}});
    await say(`我想跑30分鐘，${pace}，規劃路線`);
    assert.deepEqual(distances, [distance]);
  });
}

for (const cancellation of ['取消跑步路線', '取消', '不要跑了']) {
  test(`cancelling a planned timed route prevents later pace from planning: ${cancellation}`, async () => {
    const requests = [];
    const ui = createAgent(async (url, options) => {
      requests.push([url, JSON.parse(options.body)]);
      return url === '/api/v1/coach/run-plans/preview' ? response({data: route})
        : response({choices: [{message: {tool_calls: []}}]});
    });
    ui.window.setDataAgentApiKey('fixture');
    const say = text => ui.listeners.get('fitness-conversation-text')({detail: {text}});
    await say('我想跑30分鐘，規劃路線');
    assert.deepEqual(requests.filter(([url]) => url === '/api/v1/coach/run-plans/preview').map(([, body]) => body.distance_km), [5]);
    await say(cancellation);
    assert.equal(ui.window.fitnessRunRouteContext, false);
    await say('6分鐘');
    await say('每公里6分鐘');
    assert.equal(requests.filter(([url]) => url === '/api/v1/coach/run-plans/preview').length, 1);
    assert.equal(ui.mapMessages.length, 1);
  });
}

test('repeated timed route requests plan directly with the default pace', async () => {
  const distances = [];
  const ui = createAgent(async (url, options) => {
    assert.equal(url, '/api/v1/coach/run-plans/preview');
    distances.push(JSON.parse(options.body).distance_km);
    return response(route);
  });
  const say = text => ui.listeners.get('fitness-conversation-text')({detail: {text}});
  await say('我想跑30分鐘，規劃路線');
  await say('我想跑30分鐘，規劃路線');
  await say('我想跑30分鐘');
  await say('30分鐘');
  assert.deepEqual(distances, [5, 5, 5, 5]);
  const guidance = ui.events.filter(event => event.type === 'fitness-data-guidance').map(event => event.detail.text);
  assert.equal(guidance.filter(text => /預設配速/.test(text)).length, 4);
  assert.equal(guidance.some(text => /請告訴我.*配速/.test(text)), false);
});

test('ambiguous or invalid current pace uses the default instead of a remembered pace', async () => {
  for (const pace of ['每公里6分鐘或每公里7分鐘', '每公里6分75秒', '每公里6分鐘，改成']) {
    const requests = [];
    const ui = createAgent(async (url, options) => { requests.push([url, JSON.parse(options.body)]); return response({data: route}); });
    ui.window.fitnessRunPaceMinPerKm = 7;
    await ui.listeners.get('fitness-conversation-text')({detail: {text: `我想跑30分鐘，規劃路線，${pace}`}});
    assert.equal(requests[0][0], '/api/v1/coach/run-plans/preview', pace);
    assert.equal(requests[0][1].distance_km, 5, pace);
  }
});

test('selector cannot revive a cancelled route from a later pace reply', async () => {
  const requests = [];
  const ui = createAgent(async url => {
    requests.push(url);
    return url === '/api/v1/coach/run-plans/preview' ? response({data: route})
      : response({choices: [{message: {tool_calls: [
        {function: {name: 'plan_running_route', arguments: '{"distance_km":5}'}},
      ]}}]});
  });
  ui.window.setDataAgentApiKey('fixture');
  const say = text => ui.listeners.get('fitness-conversation-text')({detail: {text}});
  await say('我想跑30分鐘，規劃路線');
  assert.deepEqual(requests, ['/api/v1/coach/run-plans/preview']);
  await say('取消');
  await say('每公里6分鐘');
  await say('6分鐘');
  assert.equal(requests.filter(url => url === '/api/v1/coach/run-plans/preview').length, 1);
  assert.equal(ui.window.fitnessRunRouteContext, false);
  assert.equal(ui.mapMessages.length, 1);
});
