// 從「用戶端」端到端驗證 CyborAgent：用 Chromium 的假麥克風餵一段中文語音，
// 看前端有沒有把音訊送出、後端有沒有回覆，並收集 console 錯誤。
import { chromium } from '@playwright/test';

const PASS = process.env.TUTOR_PASS;
if (!PASS) { console.error('缺少 TUTOR_PASS'); process.exit(1); }
const WAV = process.env.FAKE_WAV || '/tmp/amy_xiaoqing_reply.wav';

const browser = await chromium.launch({
  args: [
    '--use-fake-device-for-media-stream',
    '--use-fake-ui-for-media-stream',
    `--use-file-for-fake-audio-capture=${WAV}`,
  ],
});
const ctx = await browser.newContext({
  permissions: ['microphone'],
  ignoreHTTPSErrors: true,
  httpCredentials: { username: 'Shaun', password: PASS },
});
const page = await ctx.newPage();
const logs = [];
page.on('console', (m) => logs.push(`[${m.type()}] ${m.text()}`.slice(0, 200)));
page.on('pageerror', (e) => logs.push(`[pageerror] ${String(e).slice(0, 200)}`));
page.on('websocket', (ws) => logs.push(`[ws] ${ws.url()}`));

await page.goto(process.env.TUTOR_URL || 'https://cybor.hackmad.net/', { waitUntil: 'load', timeout: 90000 });
await page.waitForTimeout(2500);
console.log('按鈕:', JSON.stringify(await page.evaluate(() =>
  Array.from(document.querySelectorAll('button')).map((b) => `${b.id}#${b.textContent.trim().slice(0, 14)}`))));
console.log('頁面摘要:', (await page.evaluate(() => document.body.innerText.replace(/\s+/g, ' ').slice(0, 220))));

const dump = () => page.evaluate(() => {
  const pick = (sel) => document.querySelector(sel)?.textContent?.trim().slice(0, 150) || '';
  return {
    state: pick('#state') || pick('#status') || pick('.state'),
    mic: document.querySelector('#mic')?.className || '',
    logs: Array.from(document.querySelectorAll('#log > *, .log > *, .msg'))
      .slice(-4).map((n) => n.textContent.trim().replace(/\s+/g, ' ').slice(0, 100)),
  };
});

const mic = page.locator('#mic');
if (await mic.count()) {
  await mic.click();
  console.log('已點「開始聆聽」（假麥克風開始播中文語音）');
  for (const wait of [6000, 6000, 8000, 8000, 8000]) {
    await page.waitForTimeout(wait);
    console.log(`  → ${JSON.stringify(await dump())}`);
  }
} else {
  console.log('找不到 #mic 按鈕');
}
await page.screenshot({ path: '/tmp/tutor_client_check.png' });
console.log('--- console ---');
console.log(logs.slice(-30).join('\n'));
await browser.close();
