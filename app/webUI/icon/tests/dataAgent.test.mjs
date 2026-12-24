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
  let dispatchedConversation;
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
    removeEventListener(name, handler) { if (listeners.get(name) === handler) listeners.delete(name); },
    dispatchEvent(event) { events.push(event); if (event.type === 'fitness-conversation-text') dispatchedConversation = listeners.get(event.type)?.(event); return true; },
    location: {origin: 'https://coach.example'},
    isSecureContext: true,
  };
  const context = vm.createContext({
    document, window, navigator: {geolocation: {getCurrentPosition(ok) { ok({coords: {latitude: 25, longitude: 121}}); }}}, fetch: fetchImpl,
    CustomEvent: class CustomEvent { constructor(type, options) { this.type = type; this.detail = options.detail; } },
    console, setTimeout() {}, clearTimeout, setInterval() { return 1; }, clearInterval() {},
  });
  vm.runInContext(sharedSource + '\nconst runAssist = {DEFAULT_RUN_PACE_MIN_PER_KM, parseRunDistance, parseRunDuration, parseRunPace, runDistanceForDuration, resolveRunDistance, parseRunDestination, planRunOnce, isRunRouteRequest, isDirectRunPlanRequest, showRunRoute};', context);
  vm.runInContext(source.replaceAll("import('/runAssist.mjs?v=route-direct-v4')", 'Promise.resolve(runAssist)'), context);
  const realtime = mainSource.slice(mainSource.indexOf('async function runOutdoorTool('), mainSource.indexOf('/**\n * Run the function the model called.'));
  vm.runInContext(`const currentBrowserLocation = async () => ({lat: 25, lon: 121});
    const outdoorToolSummary = (name, data) => data;
    ${realtime.replaceAll("import('/runAssist.mjs?v=route-direct-v4')", 'Promise.resolve(runAssist)')}`, context);
  let transcriptHandler;
  context.c = {addEventListener(_name, handler) { transcriptHandler = handler; }};
  context.chat = {onTranscript() {}};
  vm.runInContext(mainSource.slice(mainSource.indexOf('  c.addEventListener("transcript"'), mainSource.indexOf('  c.addEventListener("user-turn-started"')), context);
  const finalTranscript = async detail => { transcriptHandler({detail}); await dispatchedConversation; };
  return {window, listeners, elements, events, mapMessages, finalTranscript, runOutdoorTool: context.runOutdoorTool};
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

for (const [text, distance] of [['跑五公里', 5], ['跑30分鐘', 5]]) {
  test(`running plus one target plans without another request phrase: ${text}`, async () => {
    const requests = [];
    const ui = createAgent(async (url, options) => { requests.push([url, JSON.parse(options.body)]); return response({data: route}); });
    await ui.listeners.get('fitness-conversation-text')({detail: {text, itemId: 'one-target'}});
    assert.equal(requests.length, 1);
    assert.equal(requests[0][0], '/api/v1/coach/run-plans/preview');
    assert.equal(requests[0][1].distance_km, distance);
    assert.equal(ui.mapMessages.length, 1);
  });
}

for (const [text, target] of [
  ['5公里', {distance_km: 5}],
  ['30分鐘', {distance_km: 5}],
  ['目的地是：大安森林公園', {destination: '大安森林公園'}],
]) {
  test(`a bare route target plans without a prior confirmation: ${text}`, async () => {
    const requests = [];
    const ui = createAgent(async (url, options) => { requests.push([url, JSON.parse(options.body)]); return response({data: route}); });
    await ui.listeners.get('fitness-conversation-text')({detail: {text, itemId: 'bare-target'}});
    assert.deepEqual(requests, [['/api/v1/coach/run-plans/preview', {lat: 25, lon: 121, ...target}]]);
    assert.equal(ui.mapMessages.length, 1);
  });
}

test('assistant route questions arm bare distance and destination answers', async () => {
  const targets = [];
  const ui = createAgent(async (_url, options) => { targets.push(JSON.parse(options.body)); return response({data: route}); });
  ui.listeners.get('fitness-assistant-response')({detail: {text: '你想跑幾公里？要不要開始跑？'}});
  await ui.listeners.get('fitness-conversation-text')({detail: {text: '五公里', itemId: 'assistant-distance'}});
  ui.listeners.get('fitness-assistant-response')({detail: {text: '目的地想去哪裡？'}});
  await ui.listeners.get('fitness-conversation-text')({detail: {text: '大安森林公園', itemId: 'assistant-destination'}});
  assert.deepEqual(targets, [
    {lat: 25, lon: 121, distance_km: 5},
    {lat: 25, lon: 121, destination: '大安森林公園'},
  ]);
});

for (const text of ['規劃跑步路線', '我想跑步', '規劃跑步 3 公里或 5 公里路線', '規劃跑步 3 或 5 km 路線', '規劃跑步 200 公里路線', '規劃跑步 -3 km 路線']) {
  test(`route asks for a single supported distance: ${text}`, async () => {
    const requests = [];
    const ui = createAgent(async url => { requests.push(url); return response({}); });
    await ui.listeners.get('fitness-conversation-text')({detail: {text}});
    assert.deepEqual(requests, []);
    assert.ok(ui.events.some(event => event.type === 'fitness-data-guidance' && /多少公里/.test(event.detail.text)));
    ui.window.fitnessLastIntentText = text;
    await assert.rejects(ui.runOutdoorTool('plan_running_route', {}), /明確公里數/);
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
  await ui.runOutdoorTool('plan_running_route', {});
  assert.equal(requests[0][0], '/api/v1/coach/run-plans/preview');
  assert.equal(requests[0][1].distance_km, 5);
  assert.equal(ui.mapMessages[0].route.facilities.places[0].name, '沿路公廁');
});

test('realtime converts a timed request with pace remembered in the current page', async () => {
  const requests = [];
  const ui = createAgent(async (url, options) => { requests.push([url, JSON.parse(options.body)]); return response(route); });
  ui.window.fitnessLastIntentText = '我想跑30分鐘，規劃路線';
  ui.window.fitnessRunPaceMinPerKm = 6;
  await ui.runOutdoorTool('plan_running_route', {});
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
    while (frames.length) frames.shift()();
    assert.equal(panel.scrollTop, width <= 700 ? 648 : 0);
    panel.open = false;
    panel.scrollTop = 0;
    vm.runInContext('revealRunRoute()', context);
    while (frames.length) frames.shift()();
    assert.equal(panel.scrollTop, 0, 'do not scroll a dismissed panel');
  });
}

test('route message renders included facilities and clears stale markers without fetching', async () => {
  const outdoors = await readFile(new URL('../../openStreet/src/pages/outdoors.js', import.meta.url), 'utf8');
  const calls = [];
  const acknowledgements = [];
  const predicted = [];
  let receive;
  const parent = {postMessage: (data, origin) => acknowledgements.push({data, origin})};
  const context = vm.createContext({tileURL: 'fixture', predictions: {show: (next, key) => predicted.push(key)}, window: {
    parent, location: {origin: 'https://coach.example'},
    addEventListener: (name, callback) => { receive = callback; },
  }, drawMap: route => calls.push(['route', route]),
  showRouteFacilities: (places, source) => calls.push(['facilities', places, source])});
  vm.runInContext(outdoors.slice(outdoors.indexOf('// Only the same-origin coach frame')), context);
  const message = {origin: 'https://coach.example', source: parent, data: {type: 'fitness-run-route', routeKey: 'route-test', route}};
  receive({...message, origin: 'https://other.example'});
  receive({...message, source: {}});
  receive({...message, data: {type: 'fitness-run-route', route: {geojson: {type: 'Point'}}}});
  assert.equal(calls.length, 0);
  receive(message);
  assert.deepEqual(calls[1], ['facilities', route.facilities.places, 'fixture']);
  assert.equal(acknowledgements[0].data.type, 'fitness-run-route-ack');
  assert.equal(acknowledgements[0].data.routeKey, 'route-test');
  assert.equal(acknowledgements[0].origin, 'https://coach.example');
  receive({...message, data: {type: 'fitness-run-route', routeKey: 'route-test-2', route: {...route, facilities: null}}});
  assert.equal(calls[3][1].length, 0);
  assert.equal(acknowledgements.length, 2);
  assert.deepEqual(predicted, ['route-test', 'route-test-2']);
});

test('route remains visible after facilities are appended below the map', async () => {
  const source = await readFile(new URL('../../dataWindow/runAssist.mjs', import.meta.url), 'utf8');
  const listeners = new Map();
  const frames = [];
  const panelTop = 100;
  const panel = {open: true, scrollTop: 0,
    getBoundingClientRect: () => ({top: panelTop, bottom: 570}),
    querySelector: () => ({getBoundingClientRect: () => ({height: 52})})};
  let mapContentTop = 1200;
  const map = {getClientRects: () => [{}], getBoundingClientRect: () => ({
    top: panelTop + mapContentTop - panel.scrollTop,
    bottom: panelTop + mapContentTop - panel.scrollTop + 360,
  })};
  const context = vm.createContext({document: {
    getElementById: id => id === 'fitness-panel' ? panel : id === 'fitness-map-frame' ? map : null,
  }, window: {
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
  while (frames.length) frames.shift()();
  assert.ok(map.getBoundingClientRect().bottom <= panel.getBoundingClientRect().bottom);

  mapContentTop += 650; // the appended facility list pushes the map below the fold
  receive({view: 'outdoors', kind: 'find_nearby_facilities', data: route.facilities, append: true});
  assert.equal(frames.length, 1);
  while (frames.length) frames.shift()();
  assert.ok(map.getBoundingClientRect().top >= panelTop + 60);
  assert.ok(map.getBoundingClientRect().bottom <= panel.getBoundingClientRect().bottom);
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
    await say('6分鐘/公里');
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
  await say('6分鐘/公里');
  assert.equal(requests.filter(url => url === '/api/v1/coach/run-plans/preview').length, 1);
  assert.equal(ui.window.fitnessRunRouteContext, false);
  assert.equal(ui.mapMessages.length, 1);
});

for (const [text, target] of [['五公里', {distance_km: 5}], ['三十分鐘', {distance_km: 5}], ['臺中公園', {destination: '臺中公園'}]]) {
  test(`final spoken follow-up plans exactly once across transcript and Realtime: ${text}`, async () => {
    const requests = [];
    const ui = createAgent(async (url, options) => { requests.push([url, JSON.parse(options.body)]); return response({data: route}); });
    const say = ui.listeners.get('fitness-conversation-text');
    await say({detail: {text: '幫我規劃跑步路線', itemId: 'context'}});
    const event = {detail: {text, itemId: 'spoken-final'}};
    const pending = ui.finalTranscript({role: 'user', partial: false, ...event.detail});
    ui.window.fitnessLastIntentText = text;
    await Promise.all([pending, ui.runOutdoorTool('plan_running_route', {})]);
    await ui.finalTranscript({role: 'user', partial: false, ...event.detail});
    assert.equal(requests.length, 1);
    assert.equal(requests[0][0], '/api/v1/coach/run-plans/preview');
    assert.deepEqual(requests[0][1], {lat: 25, lon: 121, ...target});
    assert.equal(ui.mapMessages.length, 1);
    assert.ok(ui.events.some(e => e.detail.kind === 'find_nearby_facilities'));
  });
}

for (const text of ['昨天跑步路線五公里', '我喜歡跑步五公里路線', '昨天跑到臺中公園', '臺中公園或大安森林公園', '不要規劃跑步五公里路線']) {
  test(`casual or historical transcript cannot plan: ${text}`, async () => {
    const requests = [];
    const ui = createAgent(async url => { requests.push(url); return response({choices: [{message: {tool_calls: []}}]}); });
    await ui.listeners.get('fitness-conversation-text')({detail: {text, itemId: 'casual'}});
    await assert.rejects(ui.runOutdoorTool('plan_running_route', {distance_km: 5}));
    assert.equal(requests.filter(url => url === '/api/v1/coach/run-plans/preview').length, 0);
  });
}

for (const [text, expected] of [
  ['規劃跑步路線到大安森林公園', {destination: '大安森林公園'}],
  ['跑到公園，改成臺中車站', {destination: '臺中車站'}],
  ['跑到大安森林公園，5公里', {destination: '大安森林公園', distance_km: 5}],
  ['跑到大安森林公園五公里', {destination: '大安森林公園', distance_km: 5}],
  ['跑到大安森林公園，30分鐘', {destination: '大安森林公園', distance_km: 5}],
]) {
  test(`destination and optional distance survive both consumers: ${text}`, async () => {
    const requests = [];
    const ui = createAgent(async (_url, options) => { requests.push(JSON.parse(options.body)); return response(route); });
    const pending = ui.listeners.get('fitness-conversation-text')({detail: {text, itemId: 'combined'}});
    await Promise.all([pending, ui.runOutdoorTool('plan_running_route', expected)]);
    assert.deepEqual(requests, [{lat: 25, lon: 121, ...expected}]);
    assert.equal(ui.mapMessages.length, 1);
  });
}

test('spoken Realtime tool race preserves all targets parsed from the current turn', async () => {
  const requests = [];
  const ui = createAgent(async (_url, options) => { requests.push(JSON.parse(options.body)); return response(route); });
  const transcript = ui.finalTranscript({role: 'user', partial: false, text: '跑到大安森林公園，5公里', itemId: 'race'});
  const realtime = ui.runOutdoorTool('plan_running_route', {distance_km: 3});
  await Promise.all([transcript, realtime]);
  assert.deepEqual(requests, [{lat: 25, lon: 121, destination: '大安森林公園', distance_km: 5}]);
  assert.equal(ui.mapMessages.length, 1);
});

test('destination label follow-up immediately plans within route context', async () => {
  const bodies = [];
  const ui = createAgent(async (_url, options) => { bodies.push(JSON.parse(options.body)); return response(route); });
  const say = text => ui.listeners.get('fitness-conversation-text')({detail: {text}});
  await say('規劃跑步路線');
  await say('目的地是：大安森林公園');
  assert.deepEqual(bodies, [{lat: 25, lon: 121, destination: '大安森林公園'}]);
});

for (const [args, target] of [
  [{distance_km: 3}, {distance_km: 3}],
  [{destination: '大安森林公園'}, {destination: '大安森林公園'}],
  [{duration_minutes: 30}, {distance_km: 5}],
  [{duration_minutes: 30, destination: '大安森林公園'}, {distance_km: 5, destination: '大安森林公園'}],
  [{duration_minutes: 30, distance_km: 4, destination: '大安森林公園'}, {distance_km: 4, destination: '大安森林公園'}],
]) {
  test(`realtime honors explicit targets over stale transcript: ${JSON.stringify(args)}`, async () => {
    const bodies = [];
    const ui = createAgent(async (_url, options) => { bodies.push(JSON.parse(options.body)); return response(route); });
    ui.window.fitnessLastIntentText = '跑到舊公園，兩公里';
    await Promise.all([ui.runOutdoorTool('plan_running_route', args), ui.runOutdoorTool('plan_running_route', args)]);
    assert.deepEqual(bodies, [{lat: 25, lon: 121, ...target}]);
    assert.equal(ui.mapMessages.length, 1);
  });
}

test('realtime rejects malformed explicit targets without falling back to transcript', async () => {
  const ui = createAgent(async () => { assert.fail('must not fetch'); });
  ui.window.fitnessLastIntentText = '規劃跑步五公里路線';
  for (const args of [{distance_km: '5'}, {distance_km: 200}, {destination: ' '}, {duration_minutes: -1}, {duration_minutes: '30'}]) {
    await assert.rejects(ui.runOutdoorTool('plan_running_route', args));
  }
});

test('realtime schema allows any nonempty combination of route targets', () => {
  const start = mainSource.indexOf('  plan_running_route: {');
  const end = mainSource.indexOf('\n};', start);
  const schema = vm.runInNewContext('({' + mainSource.slice(start, end) + '}).plan_running_route.parameters');
  assert.deepEqual(Array.from(schema.required), []);
  assert.deepEqual(Array.from(schema.anyOf, clause => Array.from(clause.required)), [['distance_km'], ['duration_minutes'], ['destination']]);
  assert.equal(schema.properties.destination.type, 'string');
  assert.equal(schema.properties.duration_minutes.type, 'number');
});


test('explicit tool target works in active route context before transcript is available', async () => {
  const bodies = [];
  const ui = createAgent(async (_url, options) => { bodies.push(JSON.parse(options.body)); return response(route); });
  ui.window.fitnessRunRouteContext = true;
  await ui.runOutdoorTool('plan_running_route', {duration_minutes: 30});
  assert.deepEqual(bodies, [{lat: 25, lon: 121, distance_km: 5}]);
});

for (const question of ['', '想跑幾公里？', '要跑多久？', '想去哪？']) {
  for (const text of ['5公里', '30分鐘', '大安森林公園']) {
    test(`one shared preview for bare reply ${question} / ${text}`, async () => {
      const requests = [];
      const ui = createAgent(async (url, options) => { requests.push([url, JSON.parse(options.body)]); return response(route); });
      if (question) ui.listeners.get('fitness-assistant-response')({detail: {text: question}});
      await Promise.all([
        ui.finalTranscript({role: 'user', partial: false, text, itemId: 'bare'}),
        ui.runOutdoorTool('plan_running_route', {}),
      ]);
      assert.deepEqual(requests, [['/api/v1/coach/run-plans/preview', {lat: 25, lon: 121,
        ...(text === '大安森林公園' ? {destination: text} : {distance_km: 5})}]]);
      assert.equal(ui.events.filter(e => e.detail.kind === 'plan_running_route').length, 1);
      assert.equal(ui.events.filter(e => e.detail.kind === 'find_nearby_facilities').length, 1);
      if (text === '30分鐘') assert.ok(ui.events.some(e => /預設配速.*6/.test(e.detail.text)));
    });
  }
}

for (const text of ['「跑5公里」', '他說跑30分鐘', '不要5公里', '昨天大安森林公園', '跑5公里或30分鐘', '大安森林公園或臺中公園', '6分鐘/公里', '好', '謝謝']) {
  test(`neither consumer plans a non-target reply: ${text}`, async () => {
    const requests = [];
    const ui = createAgent(async url => { requests.push(url); return response({choices:[{message:{tool_calls:[]}}]}); });
    ui.listeners.get('fitness-assistant-response')({detail:{text:'想跑幾公里或去哪？'}});
    await ui.finalTranscript({role:'user', partial:false, text, itemId:'negative'});
    await assert.rejects(ui.runOutdoorTool('plan_running_route',{distance_km:5}));
    assert.equal(requests.filter(url => url === '/api/v1/coach/run-plans/preview').length, 0);
  });
}

test('Realtime starts first and the matching final transcript reuses its pending preview', async () => {
  let release;
  const requests = [];
  const ui = createAgent(async (url, options) => {
    requests.push([url, JSON.parse(options.body)]);
    await new Promise(resolve => {release = resolve;});
    return response(route);
  });
  ui.window.fitnessLastIntentText = '5公里';
  const tool = ui.runOutdoorTool('plan_running_route', {});
  while (!release) await new Promise(resolve => setImmediate(resolve));
  const transcript = ui.finalTranscript({role:'user',partial:false,text:'5公里',itemId:'late-final'});
  release();
  await Promise.all([tool, transcript]);
  assert.equal(requests.length, 1);
  assert.equal(ui.events.filter(e => e.detail.kind === 'plan_running_route').length, 1);
});
