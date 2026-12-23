// 登入後的實際 UI 快照（手機尺寸）——用來確認操作說明與現況一致
import { chromium, devices } from '@playwright/test';

const PASS = process.env.AMY_PASS;
if (!PASS) { console.error('缺少 AMY_PASS 環境變數（網站登入密碼）'); process.exit(1); }
const browser = await chromium.launch();
const ctx = await browser.newContext({ ...devices['iPhone 13'] });
const page = await ctx.newPage();
await page.goto('https://amy.hackmad.net/', { waitUntil: 'load', timeout: 90000 });
await page.waitForTimeout(1000);
await page.fill('input[name="username"]', 'Shaun');
await page.fill('input[name="password"]', PASS);
await page.click('button[type="submit"]');
await page.waitForTimeout(6000);
await page.screenshot({ path: '/tmp/amy_app_mobile.png' });

console.log('登入後 URL:', page.url());
console.log('標題:', await page.title());
const info = await page.evaluate(() => {
  const vis = (el) => !!(el && el.offsetParent !== null);
  const strip = document.querySelector('#avatar-strip');
  return {
    avatarName: document.querySelector('#avatar-name')?.textContent?.trim(),
    avatarStatus: document.querySelector('#avatar-status')?.textContent?.trim(),
    stripVisible: vis(strip),
    stripItems: strip ? Array.from(strip.children).map((c) => c.textContent.trim().slice(0, 12) || c.tagName) : [],
    buttons: Array.from(document.querySelectorAll('button')).filter(vis)
      .map((b) => (b.getAttribute('aria-label') || b.textContent.trim() || b.id).slice(0, 22)),
    selects: Array.from(document.querySelectorAll('select')).filter(vis).map((s) => s.id),
    chatVisible: vis(document.querySelector('#chat-panel')),
    gate: document.querySelector('#gate-value')?.textContent?.trim(),
  };
});
console.log(JSON.stringify(info, null, 1));
await browser.close();
