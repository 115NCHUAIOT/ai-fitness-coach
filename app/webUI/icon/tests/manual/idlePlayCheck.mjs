// 驗證待機影片（LivePortrait 版）在真實瀏覽器裡有載入且真的在播
import { chromium, devices } from '@playwright/test';

const PASS = process.env.AMY_PASS;
if (!PASS) { console.error('缺少 AMY_PASS'); process.exit(1); }
const browser = await chromium.launch();
const ctx = await browser.newContext({ ...devices['iPhone 13'] });
const page = await ctx.newPage();
await page.goto('https://amy.hackmad.net/', { waitUntil: 'load', timeout: 90000 });
await page.waitForTimeout(1000);
await page.fill('input[name="username"]', 'Shaun');
await page.fill('input[name="password"]', PASS);
await page.click('button[type="submit"]');
await page.waitForTimeout(4000);

const read = () => page.evaluate(() => {
  const v = document.querySelector('#avatar-idle-video');
  return {
    src: new URL(v.currentSrc || v.src, location.href).pathname + '?' + new URL(v.currentSrc || v.src, location.href).searchParams,
    readyState: v.readyState,
    paused: v.paused,
    t: v.currentTime.toFixed(2),
    w: v.videoWidth, h: v.videoHeight,
    name: document.querySelector('#avatar-name')?.textContent?.trim(),
    status: document.querySelector('#avatar-status')?.textContent?.trim(),
  };
});
const a = await read();
await page.waitForTimeout(2500);
const b = await read();
console.log('待機影片:', JSON.stringify(a));
console.log('2.5 秒後 currentTime:', a.t, '→', b.t, Number(b.t) > Number(a.t) ? '✅ 有在播' : '❌ 沒在播');
console.log('角色:', b.name, '| 狀態:', b.status);
await page.screenshot({ path: '/tmp/amy_liveportrait_idle.png' });
await browser.close();
