// 驗證前端修好的兩件事：角色聲音有沒有套用、陪伴工具有沒有重置成關閉
import { chromium } from '@playwright/test';

const PASS = process.env.AMY_PASS;
if (!PASS) { console.error('缺少 AMY_PASS'); process.exit(1); }
const browser = await chromium.launch();
const ctx = await browser.newContext({ viewport: { width: 420, height: 860 }, ignoreHTTPSErrors: true });
const page = await ctx.newPage();
await page.goto('https://amy.hackmad.net/', { waitUntil: 'load', timeout: 90000 });
await page.waitForTimeout(1200);
if (await page.locator('input[name="username"]').count()) {
  await page.fill('input[name="username"]', 'Shaun');
  await page.fill('input[name="password"]', PASS);
  await page.click('button[type="submit"]');
  await page.waitForTimeout(5000);
}
const read = () => page.evaluate(() => {
  const voice = document.querySelector('#voice');
  return {
    character: localStorage.getItem('s2s.character'),
    voiceStored: localStorage.getItem('s2s.ws.voice'),
    instructions: (localStorage.getItem('s2s.ws.instructions') || '').slice(0, 40),
    toolsV2: localStorage.getItem('s2s.ws.tools.v2'),
    toolsOld: localStorage.getItem('s2s.ws.tools'),
    voiceSelect: voice ? voice.value : '(no #voice)',
    options: voice ? Array.from(voice.options).map((o) => o.value).slice(0, 8) : [],
  };
});
console.log('載入後:', JSON.stringify(await read(), null, 1));
// 切到另一個角色，看聲音有沒有跟著換
const chips = page.locator('.avatar-chip');
if (await chips.count() > 1) {
  await chips.nth(1).click();
  await page.waitForTimeout(1500);
  console.log('切到第二個角色後:', JSON.stringify(await read(), null, 1));
}
await browser.close();
