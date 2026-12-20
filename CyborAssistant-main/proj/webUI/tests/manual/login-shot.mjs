// 登入頁外觀截圖（手機尺寸）：正常狀態 + 錯誤狀態
import { chromium, devices } from '@playwright/test';

const browser = await chromium.launch();
const ctx = await browser.newContext({ ...devices['iPhone 13'] });
const page = await ctx.newPage();
await page.goto('https://amy.hackmad.net/', { waitUntil: 'load', timeout: 90000 });
await page.waitForTimeout(1200);
await page.screenshot({ path: '/tmp/login_now.png' });
console.log('頁面標題:', await page.title());
console.log('表單內的元素:', await page.evaluate(() =>
  Array.from(document.querySelectorAll('form > *')).map((el) => el.tagName + (el.id ? '#' + el.id : '')).join(' ')));
console.log('是否還有 h1:', (await page.locator('h1').count()) > 0);

// 錯誤狀態
await page.fill('input[name="username"]', 'Shaun');
await page.fill('input[name="password"]', 'x');
await page.click('button[type="submit"]');
await page.waitForTimeout(2000);
await page.screenshot({ path: '/tmp/login_err.png' });
console.log('錯誤訊息:', await page.locator('.err').textContent().catch(() => '(無)'));
await browser.close();
