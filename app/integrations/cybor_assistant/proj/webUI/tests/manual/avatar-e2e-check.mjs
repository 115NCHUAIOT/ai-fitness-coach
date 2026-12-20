// 端到端驗證：待機影片 → 說話（口型短片）→ 截圖
// 用假麥克風裝置讓瀏覽器能通過 mic 權限，真正跑一次「開場問候 → TTS → 口型」
import { chromium } from '@playwright/test';

const USER = 'Shaun';
const PASS = process.env.AMY_PASS;
if (!PASS) { console.error('缺少 AMY_PASS 環境變數（網站登入密碼）'); process.exit(1); }
const BASIC = 'Basic ' + Buffer.from('Shaun:' + PASS).toString('base64');
const URL = process.env.AMY_URL || 'https://amy.hackmad.net/';

const browser = await chromium.launch({
  args: [
    '--use-fake-ui-for-media-stream',
    '--use-fake-device-for-media-stream',
    '--autoplay-policy=no-user-gesture-required',
  ],
});
const ctx = await browser.newContext({
  extraHTTPHeaders: { Authorization: BASIC },
  permissions: ['microphone'],
  viewport: { width: 1280, height: 900 },
});
const page = await ctx.newPage();

const avatarCalls = [];
const errors = [];
page.on('response', async (r) => {
  const u = r.url();
  if (u.includes('/api/avatar/')) {
    avatarCalls.push({ url: u.replace(URL, ''), status: r.status(), next: r.headers()['x-avatar-next-frame'] || '' });
  }
});
page.on('pageerror', (e) => errors.push(String(e).slice(0, 160)));
page.on('console', (m) => {
  const t = m.text();
  if (/\[ws\]|avatar|lipsync|error/i.test(t)) console.log('  console:', t.slice(0, 160));
});
page.on('websocket', (ws) => console.log('  WS 開啟:', ws.url()));

await page.goto(URL, { waitUntil: 'load', timeout: 90000 });
await page.waitForTimeout(2500);

const cfg = await page.evaluate(async () => {
  const r = await fetch('api/config', { cache: 'no-store' });
  return r.json();
});
console.log('api/config avatar =', cfg.avatar, '| s2sUrl =', cfg.s2sUrl);

// 待機狀態
try {
  await page.waitForFunction(() => {
    const v = document.querySelector('#avatar-idle-video');
    return v && v.getAttribute('src') && v.readyState >= 2;
  }, { timeout: 45000 });
  const st = await page.locator('#avatar-status').textContent();
  console.log('待機影片就緒，狀態文字:', st);
} catch {
  console.log('待機影片未就緒（狀態文字:', await page.locator('#avatar-status').textContent().catch(() => 'n/a'), ')');
}
await page.screenshot({ path: '/tmp/amy_idle.png' });

// 開始對話（假麥克風）→ 觸發開場問候 → 後端 TTS → 口型
const clicked = await page.evaluate(() => {
  const el = document.querySelector('#main-circle');
  if (!el) return null;
  el.click();
  return '#main-circle';
});
console.log('已點擊:', clicked);

let played = false;
for (let i = 0; i < 40; i++) {
  const cls = await page.locator('#avatar-speech-video').getAttribute('class').catch(() => '');
  if (cls && cls.includes('playing')) { played = true; break; }
  await page.waitForTimeout(1500);
}
console.log('口型影片曾播放:', played);
await page.screenshot({ path: '/tmp/amy_speaking.png' });

console.log('avatar API 呼叫:', JSON.stringify(avatarCalls.slice(0, 8), null, 1));
console.log('JS 錯誤:', errors.length ? errors : '無');
console.log('最新狀態文字:', await page.locator('#avatar-status').textContent().catch(() => 'n/a'));

await browser.close();
