const RUN_ROUTE_INSTRUCTIONS = '使用者提供可解析的跑步距離、時間或目的地（含單獨的「5公里」「30分鐘」「大安森林公園」，以及回答你上一個問題的短答）時，立即使用 plan_running_route，勿問要不要跑，勿重問已提供的目標。同一回合只規劃一次並沿用已取得的路線結果。只有時間而未提供配速時，以每公里6分鐘換算，結果須說明此假設。否定、取消、歷史、引用、歧義或只有配速的訊息不得觸發路線工具。';

/** Keep general voice sessions free of task-specific formatting instructions.
 * @param {string} instructions @returns {string} */
export function sessionInstructions(instructions) {
  return [String(instructions || '').trim(), RUN_ROUTE_INSTRUCTIONS].filter(Boolean).join('\n\n');
}

/** Ask for structured math only when the user actually requests it.
 * @param {string} text @param {boolean} isMath @returns {string} */
export function textPrompt(text, isMath) {
  return isMath ? `${text}\n\n數學公式請以 KaTeX 可解析的 LaTeX 包在 $$...$$ 中。` : text;
}
