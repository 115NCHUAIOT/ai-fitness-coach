// 驗證人像選擇列：頭像數、點選切換、拖曳（滑動）切換
import { chromium, devices } from '@playwright/test';

const PASS = process.env.AMY_PASS;
if (!PASS) { console.error('缺少 AMY_PASS 環境變數（網站登入密碼）'); process.exit(1); }
const BASIC = 'Basic ' + Buffer.from('Shaun:' + PASS).toString('base64');
const browser = await chromium.launch({ args: ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream'] });
const ctx = await browser.newContext({
  ...devices['iPhone 13'],
  extraHTTPHeaders: { Authorization: BASIC },
  permissions: ['microphone'],
});
const page = await ctx.newPage();
const log = [];
page.on('pageerror', (e) => log.push('JS 錯誤: ' + String(e).slice(0, 140)));
page.on('console', (m) => { if (/error/i.test(m.text())) log.push('console: ' + m.text().slice(0, 120)); });

await page.goto('https://amy.hackmad.net/', { waitUntil: 'load', timeout: 90000 });
await page.waitForTimeout(3500);

const chips = await page.locator('.avatar-chip').count();
const names = await page.locator('.avatar-chip span').allTextContents();
log.push(`1. 選擇列頭像數: ${chips} → ${names.join(' / ')}`);
log.push(`2. 目前選取: ${await page.locator('.avatar-chip.active span').textContent().catch(() => '(無)')}`);
log.push(`3. 大圖: ${await page.locator('#avatar-image').getAttribute('src')}`);

// 點選第 4 個（小雪）
await page.locator('.avatar-chip').nth(2).tap();
await page.waitForTimeout(3000);
log.push(`4. 點第3個後 → 選取: ${await page.locator('.avatar-chip.active span').textContent()}`);
log.push(`   大圖: ${await page.locator('#avatar-image').getAttribute('src')}`);
log.push(`   待機影片: ${(await page.locator('#avatar-idle-video').getAttribute('src') || '').slice(0, 60)}`);
await page.screenshot({ path: '/tmp/strip_tap.png' });

// 模擬左右滑動：把選擇列捲到第 2 個位置
await page.evaluate(() => {
  const strip = document.querySelector('#avatar-strip');
  const chip = strip.querySelectorAll('.avatar-chip')[1];
  strip.scrollTo({ left: chip.offsetLeft - strip.clientWidth / 2 + chip.offsetWidth / 2, behavior: 'smooth' });
});
await page.waitForTimeout(2500);
log.push(`5. 滑動後 → 選取: ${await page.locator('.avatar-chip.active span').textContent()}`);
log.push(`   大圖: ${await page.locator('#avatar-image').getAttribute('src')}`);
log.push(`   待機影片: ${(await page.locator('#avatar-idle-video').getAttribute('src') || '').slice(0, 60)}`);
await page.screenshot({ path: '/tmp/strip_swipe.png' });

console.log(log.join('\n'));
await browser.close();
