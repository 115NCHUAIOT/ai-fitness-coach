// 驗證登入頁：全新瀏覽器（無憑證）→ 應看到登入表單 → 輸入帳密 → 進入 App
import { chromium, devices } from '@playwright/test';

const PASS = process.env.AMY_PASS;
if (!PASS) { console.error('缺少 AMY_PASS 環境變數（網站登入密碼）'); process.exit(1); }
const BASIC = 'Basic ' + Buffer.from('Shaun:' + PASS).toString('base64');
const browser = await chromium.launch({ args: ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream'] });
const ctx = await browser.newContext({ ...devices['iPhone 13'] });   // 刻意不帶 httpCredentials
const page = await ctx.newPage();
const marks = [];
page.on('pageerror', (e) => marks.push('JS 錯誤: ' + String(e).slice(0, 120)));

await page.goto('https://amy.hackmad.net/', { waitUntil: 'load', timeout: 90000 });
marks.push('1. 開首頁 → 網址: ' + page.url());
await page.screenshot({ path: '/tmp/login_page.png' });
marks.push('2. 標題: ' + (await page.locator('h1').first().textContent().catch(() => '(無)')));
marks.push('3. 有帳號欄: ' + ((await page.locator('input[name="username"]').count()) > 0));
marks.push('4. 有密碼欄: ' + ((await page.locator('input[name="password"]').count()) > 0));

// 先測錯密碼
await page.fill('input[name="username"]', 'Shaun');
await page.fill('input[name="password"]', 'wrong-pass');
await page.click('button[type="submit"]');
await page.waitForTimeout(2500);
marks.push('5. 錯密碼後網址: ' + page.url());
marks.push('6. 顯示錯誤訊息: ' + ((await page.locator('.err').count()) > 0));

// 再測正確密碼
await page.fill('input[name="username"]', 'Shaun');
await page.fill('input[name="password"]', PASS);
await page.click('button[type="submit"]');
await page.waitForTimeout(4000);
marks.push('7. 正確密碼後網址: ' + page.url());
const orb = await page.locator('#main-circle').count();
marks.push('8. 進入 App（找到圓球）: ' + (orb > 0));
await page.screenshot({ path: '/tmp/after_login.png' });

console.log(marks.join('\n'));
await browser.close();
