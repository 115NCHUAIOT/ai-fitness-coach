import { fetchBlockchainPublicSummary } from './public-summary.mjs';

export const blockchainInstructions = '當使用者詢問區塊鏈公開摘要、上鏈或錨定狀態時，先呼叫 blockchain_public_summary，並以繁體中文如實轉述工具結果。不可推論個人資料是否上傳或上鏈，不可編造資料或揭露識別資訊。其他話題照常回答。';

export const blockchainTool = {
  type: 'function',
  name: 'blockchain_public_summary',
  description: '使用者詢問區塊鏈公開摘要、上鏈或錨定狀態時呼叫。每次都要查詢，並以繁體中文如實轉述結果；不可推論個人的資料是否上傳或確認，不可編造數字、錨定或透露識別資料。與此無關的對話不要呼叫。',
  parameters: { type: 'object', properties: {}, required: [] },
};

const unavailable = '目前無法取得有效且即時的區塊鏈公開摘要，因此無法確認公開事件數或錨定狀態，也無法確認個人資料是否上傳或上鏈。';

export async function executeBlockchainTool(call, { url, fetchImpl, now = Date.now() } = {}) {
  if (call.name !== blockchainTool.name) return null;
  const { summary } = await fetchBlockchainPublicSummary({ url, fetchImpl, now });
  if (!summary) return { output: unavailable };
  const anchor = summary.latestAnchor;
  const anchorText = anchor ? '摘要顯示已有錨定紀錄。' : '摘要顯示目前沒有錨定紀錄。';
  return { output: `公開摘要顯示共有 ${summary.publicEvents} 筆公開事件。${anchorText}這是整體摘要，無法確認任何個人資料是否上傳或上鏈。` };
}
