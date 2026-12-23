import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';

const source = readFileSync(new URL('./src/pages/food.js', import.meta.url), 'utf8').replace(/^import .*\n/, '');
const flush = () => new Promise(resolve => setImmediate(resolve));
test('food refresh preserves selected image and re-locks after denial; ignores foreign messages', async () => {
  const nodes = new Map();
  const handlers = new Map();
  const node = id => {
    if (!nodes.has(id)) nodes.set(id, {textContent: '', value: '', classList: {add() {}, remove() {}},
      addEventListener(name, fn) { handlers.set(`${id}:${name}`, fn); }});
    return nodes.get(id);
  };
  let allowed = false;
  let reads = 0;
  const api = {getMe: async () => { reads++; if (!allowed) throw Object.assign(new Error('unauthorized'), {status: 401}); return {display_name: '共用 DEMO'}; },
    listFoodReference: async () => [], listMeals: async () => ({items: []})};
  const window = {location: {href: 'http://testserver/food/food.html', pathname: '/food/food.html', origin: 'http://testserver'},
    parent: {}, addEventListener(name, fn) { handlers.set(name, fn); }};
  class MockURL extends URL { static createObjectURL() { return 'blob:selected'; } }
  const context = vm.createContext({api, window, URL: MockURL, document: {getElementById: node}, clearTimeout});
  vm.runInContext(source, context);
  await flush();
  assert.match(node('global-alert').textContent, /白名單/);
  const file = {size: 100, type: 'image/jpeg', name: 'selected.jpg'};
  handlers.get('food-file-input:change')({target: {files: [file]}});
  assert.equal(node('btn-upload-analyze').disabled, true);
  allowed = true;
  const refresh = {origin: window.location.origin, source: window.parent, data: {type: 'demo-access-refresh'}};
  handlers.get('message')({...refresh, origin: 'http://foreign'});
  await flush();
  assert.equal(reads, 1);
  handlers.get('message')(refresh);
  await flush();
  assert.equal(node('btn-upload-analyze').disabled, false);
  assert.equal(vm.runInContext('state.selectedBlob', context), file);
  assert.equal(node('selected-preview').src, 'blob:selected');
  allowed = false;
  handlers.get('message')(refresh);
  await flush();
  assert.equal(node('btn-upload-analyze').disabled, true);
  assert.equal(vm.runInContext('state.selectedBlob', context), file);
});


for (const [pathname, expected] of [['/food/food.html', /白名單/], ['/food.html', /請先登入/]]) {
test(`food API 401 explains the correct auth flow at ${pathname}`, async () => {
  const apiSource = readFileSync(new URL('./src/api/food.js', import.meta.url), 'utf8').replaceAll('export ', '');
  const context = vm.createContext({window: {location: {pathname}}, fetch: async () => ({ok: false, status: 401, text: async () => ''})});
  vm.runInContext(apiSource, context);
  await assert.rejects(vm.runInContext('getMe()', context), expected);
  await assert.rejects(vm.runInContext('uploadBytesToSignedUrl({upload_url: "/signed"}, {}, "image/jpeg")', context), expected);
});
}
