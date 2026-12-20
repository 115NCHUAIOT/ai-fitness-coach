/** Keep general voice sessions free of task-specific formatting instructions.
 * @param {string} instructions @returns {string} */
export function sessionInstructions(instructions) {
  return String(instructions || '').trim();
}

/** Ask for structured math only when the user actually requests it.
 * @param {string} text @param {boolean} isMath @returns {string} */
export function textPrompt(text, isMath) {
  return isMath ? `${text}\n\n數學公式請以 KaTeX 可解析的 LaTeX 包在 $$...$$ 中。` : text;
}
