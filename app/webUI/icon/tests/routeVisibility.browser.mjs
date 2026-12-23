// Offline browser regression: production panel, renderer, iframe, Leaflet and route consumers.
// Run: node tests/routeVisibility.browser.mjs (from app/webUI/icon).
import {chromium, expect} from '@playwright/test';
import {readFile} from 'node:fs/promises';
import {fileURLToPath} from 'node:url';
import path from 'node:path';
const web = fileURLToPath(new URL('../../', import.meta.url));
const origin = 'http://127.0.0.1:18765';
const main = await readFile(path.join(web, 'icon/src/main.js'), 'utf8');
const realtime = main.slice(main.indexOf('async function runOutdoorTool('), main.indexOf('/**\n * Run the function the model called.'));
const fixture = {target_km: 5, distance_km: 5.05, source: 'fixture',
  geojson: {type: 'LineString', coordinates: [[121,25],[121.002,25.002],[121.004,25],[121,25]]},
  facilities: {source: 'fixture', places: Array.from({length:12}, (_, i) => ({
    point: [25.001,121.001+i*.0001], name: `Fixture WC ${i}`, kind:'wc', distance:10+i,
  }))}};
const browser = await chromium.launch();
try {
 const context = await browser.newContext({viewport:{width:390,height:844}, isMobile:true, hasTouch:true,
   geolocation:{latitude:25,longitude:121},permissions:['geolocation']});
 const previews = [], errors = [];
 await context.route('**/*', async route => {
   const url = new URL(route.request().url()), p = url.pathname;
   if (url.origin !== origin) return route.abort();
   if (p === '/api/v1/areas') {
     // Reproduce delayed map initialization: route messages must be retried until ready.
     await new Promise(resolve => setTimeout(resolve, 1800));
     return route.fulfill({json:{data:{items:[],tile_url:'data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7'}}});
   }
   if (p === '/api/v1/coach/run-plans/preview') {
     if (route.request().method() !== 'POST') throw Error('Expected preview POST');
     previews.push(route.request().postDataJSON());
     return route.fulfill({json:{data:fixture}});
   }
   if (p.startsWith('/api/')) return route.fulfill({status:503,json:{error:{message:'fixture unavailable'}}});
   if (p === '/src/main.js') return route.fulfill({contentType:'text/javascript',body:`
     const currentBrowserLocation = async () => ({lat:25,lon:121});
     const outdoorToolSummary = (name,data) => data;
     ${realtime}
     window.fixtureRealtime = runOutdoorTool;`});
   if (p === '/src/features/avatar/avatarAccess.js') return route.fulfill({body:''});
   let asset;
   if (p === '/') asset = 'icon/public/index.html';
   else if (p === '/map.html') asset = 'openStreet/index.html';
   else if (p.startsWith('/map-assets/')) asset = 'openStreet/'+p.slice(12);
   else if (['/runAssist.mjs','/fitnessPanel.js','/outdoorResult.js','/styles/fitnessPanel.css'].includes(p)) asset = 'dataWindow/'+path.basename(p);
   else asset = (p.startsWith('/src/') ? 'icon' : 'icon/public')+p;
   const mime = {'.js':'text/javascript','.mjs':'text/javascript','.html':'text/html','.css':'text/css','.svg':'image/svg+xml'};
   try { return route.fulfill({body:await readFile(path.join(web,asset)),contentType:mime[path.extname(asset)]||'application/octet-stream'}); }
   catch { return route.fulfill({status:404,body:'asset unavailable'}); }
 });
 const page = await context.newPage();
 page.on('pageerror', error => errors.push(String(error)));
 await page.goto(origin);
 await page.evaluate(() => {window.guidance=[];window.addEventListener('fitness-data-guidance', e => window.guidance.push(e.detail.text));});
 for (const question of ['', '想跑幾公里？', '想去哪？']) {
   for (const text of ['5公里','30分鐘','大安森林公園']) {
     const before = previews.length;
     await page.evaluate(async ({text,question}) => {
       window.guidance=[];
       if (question) window.dispatchEvent(new CustomEvent('fitness-assistant-response',{detail:{text:question}}));
       window.dispatchEvent(new CustomEvent('fitness-conversation-text',{detail:{text,itemId:crypto.randomUUID()}}));
       await window.fixtureRealtime('plan_running_route',{});
     },{text,question});
     const frame = page.frameLocator('#fitness-map-frame');
     await expect(frame.locator('.running-route')).toBeVisible();
     await expect(page.locator('#fitness-outdoor-result li')).toHaveCount(12);
     // A delayed facilities append must also preserve visibility after final layout.
     await page.evaluate(facilities => window.dispatchEvent(new CustomEvent('fitness-domain-result', {
       detail:{view:'outdoors',kind:'find_nearby_facilities',data:facilities,append:true},
     })), fixture.facilities);
     await expect(page.locator('#fitness-outdoor-result li')).toHaveCount(24);
     await page.waitForFunction(() => {
       const panel = document.getElementById('fitness-panel'), frame = document.getElementById('fitness-map-frame');
       const p=panel.getBoundingClientRect(), f=frame.getBoundingClientRect(), h=panel.querySelector('summary').getBoundingClientRect();
       const line=frame.contentDocument?.querySelector('.running-route');
       if (!line) return false;
       const r=line.getBoundingClientRect();
       // Assert actual SVG path bounds in both iframe viewport and panel viewport.
       return r.width > 10 && r.height > 10 && r.top >= 0 && r.bottom <= frame.clientHeight
         && f.top+r.top >= h.bottom && f.top+r.bottom <= p.bottom && f.top+r.bottom <= innerHeight;
     });
     if (previews.length !== before+1) throw Error(`Duplicate POST: ${text}`);
     expect(previews.at(-1)).toEqual({lat:25,lon:121,...(text === '大安森林公園' ? {destination:text}:{distance_km:5})});
     if (text === '30分鐘') expect(await page.evaluate(() => window.guidance.join('\n'))).toMatch(/預設配速.*6/);
     console.log(`390x844 visible route after 24 facilities; one POST: ${question} ${text}`);
   }
 }
 const before=previews.length;
 for (const text of ['不要5公里','昨天跑5公里','「跑5公里」','跑5公里或30分鐘','6分鐘/公里','大安森林公園或臺中公園']) {
   await page.evaluate(async text => {
     window.dispatchEvent(new CustomEvent('fitness-conversation-text',{detail:{text,itemId:crypto.randomUUID()}}));
     try {await window.fixtureRealtime('plan_running_route',{distance_km:5});} catch {}
   },text);
 }
 expect(previews.length).toBe(before);
 expect(errors).toEqual([]);
 await page.screenshot({path:'/home/sev/.hermes/cache/scratch/fitness-route-390x844.png'});
 console.log('Negative cases passed; no page errors.');
 await context.close();
} finally { await browser.close(); }
