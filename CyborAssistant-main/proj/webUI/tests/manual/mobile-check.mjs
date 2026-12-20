// 手機模擬 + 真實中文語音當麥克風輸入，量測完整延遲並確認有回應
import { chromium, devices } from '@playwright/test';

const PASS = process.env.AMY_PASS;
if (!PASS) { console.error('缺少 AMY_PASS 環境變數（網站登入密碼）'); process.exit(1); }
const BASIC = 'Basic ' + Buffer.from('Shaun:' + PASS).toString('base64');
const AUDIO = process.env.FAKE_MIC || '/tmp/test_zh_24k.wav';
const BYPASS = process.env.BYPASS === '1';

const args = [
  '--use-fake-ui-for-media-stream',
  '--use-fake-device-for-media-stream',
  `--use-file-for-fake-audio-capture=${AUDIO}`,
];
if (BYPASS) args.push('--autoplay-policy=no-user-gesture-required');

const browser = await chromium.launch({ args });
const ctx = await browser.newContext({
  ...devices['iPhone 13'],
  extraHTTPHeaders: { Authorization: BASIC },
  permissions: ['microphone'],
});
const page = await ctx.newPage();
const t0 = Date.now();
const marks = [];
const mark = (label) => marks.push(`${((Date.now() - t0) / 1000).toFixed(1)}s  ${label}`);

page.on('console', (m) => {
  const t = m.text();
  if (/blocked|audio|avatar|error|NotAllowed/i.test(t)) mark(`console: ${t.slice(0, 110)}`);
});
page.on('pageerror', (e) => mark(`JS 錯誤: ${String(e).slice(0, 130)}`));
page.on('websocket', (ws) => mark(`WS 開啟 ${ws.url().slice(0, 60)}`));

await page.goto('https://amy.hackmad.net/', { waitUntil: 'load', timeout: 90000 });
mark('頁面載入完成');
await page.waitForTimeout(2500);

// 記錄播放事件
await page.evaluate(() => {
  const v = document.querySelector('#avatar-speech-video');
  window.__ev = { play: 0, playing: 0, ended: 0, maxTime: 0, audioCtx: 0 };
  v.addEventListener('play', () => window.__ev.play++);
  v.addEventListener('playing', () => window.__ev.playing++);
  v.addEventListener('ended', () => window.__ev.ended++);
  setInterval(() => { if (v.currentTime > window.__ev.maxTime) window.__ev.maxTime = v.currentTime; }, 100);
  const AC = window.AudioContext || window.webkitAudioContext;
  if (AC) { const c = new AC(); window.__ev.audioCtxState = c.state; }
});

await page.locator('#main-circle').tap();
mark('點擊圓球（tap）');

for (let i = 0; i < 40; i++) {
  await page.waitForTimeout(1000);
  const status = await page.locator('#avatar-status').textContent();
  if (i % 5 === 0) mark(`狀態: ${status}`);
  const ev = await page.evaluate(() => window.__ev);
  if (ev.ended > 0 && i > 12) break;
}

const ev = await page.evaluate(() => window.__ev);
mark(`speech video 事件 ${JSON.stringify(ev)}`);
mark(`最終狀態: ${await page.locator('#avatar-status').textContent()}`);
mark(`對話氣泡數: ${await page.locator('.chat .bubble, .chat-message, [class*="bubble"]').count()}`);
await page.screenshot({ path: '/tmp/mobile_shot.png' });

console.log(`\n=== 手機模擬測試 (BYPASS=${BYPASS ? 1 : 0}, 麥克風檔=${AUDIO}) ===`);
console.log(marks.join('\n'));
await browser.close();
