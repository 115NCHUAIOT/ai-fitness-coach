const panel = document.getElementById("fitness-panel");
const panelStatus = document.getElementById("fitness-panel-status");
const tabs = [...document.querySelectorAll("[data-panel-tab]")];
const views = [...document.querySelectorAll("[data-panel-view]")];
const mapFrame = document.getElementById("fitness-map-frame");
const activityFrame = document.getElementById("fitness-activity-frame");
const foodFrame = document.getElementById("fitness-food-frame");
const locationStatus = document.getElementById("fitness-location-status");
const locationRetry = document.getElementById("fitness-location-retry");
const agentEvents = document.getElementById("fitness-agent-events");
let activeIntents = [];
let activeView = "outdoors";

const INTENTS = {
  outdoors: /地圖|地图|附近|天氣|天气|路線|路线|慢跑|跑步|散步|步行|公廁|公厕|設施|设施|距離|距离|\bmap\b|\broute\b|\bweather\b|\bnearby\b/giu,
  activity: /步數|步数|心率|運動紀錄|运动记录|活動紀錄|活动记录|活動量|活动量|訓練|训练|GPS距離|GPS距离|\bsteps?\b|\bheart\s+rate\b|\bworkout\b|\bfitness\s+activity\b/giu,
  food: /食物|飲食|饮食|餐點|餐|吃了|吃過|吃过|熱量|热量|卡路里|\bkcal\b|\bfood\b|\bcalories?\b|\bmeal\b/giu,
  nutrition: /營養素?|营养素?|蛋白質|蛋白质|碳水|脂肪|菜單|菜单|\bnutrition\b|\bprotein\b|\bmacros?\b/giu,
  math: /數學|数学|方程式|方程|等式|等於|求解|公式|算式|加減乘除|乘法|除法|平方|立方|微分|積分|积分|根號|根号|平方根|LaTeX|\bmath\b|\bequation\b|\bformula\b|\bintegral\b|\bderivative\b/giu,
  agent: /工具呼叫|工具調用|工具调用|工具結果|工具结果|工具紀錄|工具记录|模型用量|\btoken(?:s)?\b|\bagent\b|\btool\s+call\b|\btool\s+result\b|\busage\b/giu,
};

function unquotedText(value) {
  return String(value || "").replace(/「[^」]*」|『[^』]*』|“[^”]*”|‘[^’]*’|"[^"]*"|'[^']*'/gu, " ");
}

function isNegated(text, index) {
  const prefix = text.slice(Math.max(0, index - 14), index);
  return /(?:不要|不想|不需要|不用|不必|先不要|暫時不|暂时不|先別|先别|別|别|don't|do not|no)\s*(?:開啟|打開|打開|顯示|显示|展開|展开|查看|查詢|查询|詢問|询问|看|查|用|使用)?[^。！？.!?]{0,6}$/iu.test(prefix);
}

function classifyFitnessIntents(value) {
  const text = unquotedText(value);
  const firstMatch = new Map();
  for (const [intent, pattern] of Object.entries(INTENTS)) {
    pattern.lastIndex = 0;
    for (const match of text.matchAll(pattern)) {
      if (!isNegated(text, match.index)) {
        firstMatch.set(intent, Math.min(firstMatch.get(intent) ?? Infinity, match.index));
        break;
      }
    }
  }
  const mathExpression = /\b(?:solve|find)\s+[a-z]\s*\^|\b[a-z]\s*\^\s*\d+\s*=|\d+(?:\.\d+)?\s*[+\-*/]\s*\d+(?:\.\d+)?(?:\s*=)?|\\(?:frac|sqrt|int|sum|lim)\b/iu.exec(text);
  if (mathExpression) {
    firstMatch.set("math", Math.min(firstMatch.get("math") ?? Infinity, mathExpression.index));
  }
  return [...firstMatch.entries()].sort((a, b) => a[1] - b[1]).map(([intent]) => intent);
}

function frameUrl(frame, url) {
  if (frame && frame.getAttribute("src") !== url) frame.src = url;
}

function scrollFrameToHash(frame) {
  try {
    const view = frame.contentWindow;
    const id = view?.location.hash.slice(1);
    const target = id && frame.contentDocument?.getElementById(id);
    if (view && target) {
      view.scrollTo(0, target.getBoundingClientRect().top + view.scrollY);
    }
  } catch {
    // Cross-origin frames are deliberately left under their own control.
  }
}

mapFrame.addEventListener("load", () => scrollFrameToHash(mapFrame));
activityFrame.addEventListener("load", () => scrollFrameToHash(activityFrame));
foodFrame.addEventListener("load", () => {
  try {
    if (foodFrame.contentWindow.location.pathname === "/login") {
      document.getElementById("fitness-food-status").textContent = "登入已失效，請先重新登入主應用。";
    }
  } catch {
    document.getElementById("fitness-food-status").textContent = "食物頁已載入；狀態由食物服務顯示。";
  }
});

function setActiveView(intent) {
  if (!views.some((view) => view.dataset.panelView === intent)) return;
  activeView = intent;
  for (const view of views) view.hidden = view.dataset.panelView !== intent;
  for (const tab of tabs) {
    const selected = tab.dataset.panelTab === intent;
    tab.setAttribute("aria-selected", String(selected));
    tab.tabIndex = selected ? 0 : -1;
  }
  if (intent === "outdoors") {
    frameUrl(mapFrame, "/map.html?route-facilities-v3#map");
    panelStatus.textContent = "戶外地圖載入中；定位、天氣與路線狀態請看地圖內提示。";
  } else if (intent === "activity") {
    frameUrl(activityFrame, "/map.html?route-facilities-v3#gps-distance");
    panelStatus.textContent = "GPS 距離需由你在地圖內開始；此專案尚無步數感測器資料源。";
  } else if (intent === "food") {
    frameUrl(foodFrame, "/food/food.html");
    panelStatus.textContent = "DEMO：請先確認白名單；所有獲准訪客共用飲食與營養資料，請勿上傳敏感照片。";
  } else if (intent === "nutrition") {
    panelStatus.textContent = "載入本機營養摘要；菜單預覽需選擇用途與飲食型態。";
    void loadNutritionContext();
  } else if (intent === "math") {
    panelStatus.textContent = "數學回覆會在完成後以 LaTeX 顯示；原始碼可複製。";
  } else {
    panelStatus.textContent = agentEvents.children.length
      ? "顯示目前工作階段實際收到的工具事件。"
      : "目前工作階段尚無工具呼叫事件。";
  }
}

for (const tab of tabs) {
  tab.tabIndex = tab.dataset.panelTab === activeView ? 0 : -1;
  tab.addEventListener("click", () => setActiveView(tab.dataset.panelTab));
  tab.addEventListener("keydown", (event) => {
    if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
    event.preventDefault();
    const index = tabs.indexOf(tab);
    const direction = event.key === "ArrowRight" ? 1 : -1;
    const next = tabs[(index + direction + tabs.length) % tabs.length];
    next.focus();
    next.click();
  });
}

window.addEventListener("fitness-conversation-text", (event) => {
  window.fitnessLastIntentText = String(event.detail?.text || "");
  const intents = classifyFitnessIntents(event.detail?.text);
  activeIntents = intents;
  window.fitnessCurrentIntentPanels = [...intents];
  if (!intents.length) return;
  panel.open = true;
  setActiveView(intents[0]);
});

window.addEventListener("fitness-data-agent-view", (event) => {
  const intent = event.detail?.view;
  if (!views.some((view) => view.dataset.panelView === intent)) return;
  activeIntents = [intent];
  window.fitnessCurrentIntentPanels = [intent];
  panel.open = true;
  setActiveView(intent);
});

function latexExpressions(text) {
  const expressions = [];
  const pattern = /\\\[([\s\S]*?)\\\]|\\\(([\s\S]*?)\\\)|\$\$([\s\S]*?)\$\$|\$([^$\n]+)\$/gu;
  for (const match of String(text || "").matchAll(pattern)) {
    const formula = (match[1] ?? match[2] ?? match[3] ?? match[4] ?? "").trim();
    if (formula) expressions.push(formula);
  }
  if (expressions.length) return expressions;
  return String(text || "").split(/\r?\n/).map((line) => line.trim())
    .filter((line) => line.length > 1 && /[=^_\\]/u.test(line) && /^[\\A-Za-z0-9\s{}()[\].,+*/=^_\-]+$/u.test(line));
}

window.addEventListener("fitness-assistant-response", (event) => {
  if (!activeIntents.includes("math")) return;
  const text = String(event.detail?.text || "").trim();
  if (!text) return;
  const expressions = latexExpressions(text);
  const source = document.getElementById("fitness-math-source");
  const render = document.getElementById("fitness-math-render");
  const status = document.getElementById("fitness-math-status");
  source.value = expressions.join("\n\n") || text;
  render.replaceChildren();
  if (!expressions.length) {
    render.textContent = text;
    status.textContent = "已收到實際回覆，但沒有辨識到 LaTeX 公式；原文已保留。";
    return;
  }
  if (!window.katex?.renderToString) {
    render.textContent = "LaTeX renderer 尚未載入；原始碼仍可複製。";
    status.textContent = "本機 KaTeX 資產不可用。";
    return;
  }
  try {
    for (const expression of expressions) {
      const block = document.createElement("div");
      block.className = "math-expression";
      block.innerHTML = window.katex.renderToString(expression, {
        displayMode: true,
        throwOnError: true,
        trust: false,
      });
      render.append(block);
    }
    status.textContent = "已用本機 KaTeX 顯示實際回覆中的公式。";
  } catch {
    render.textContent = "公式格式無法渲染；原始碼仍可複製。";
    status.textContent = "LaTeX 格式錯誤或包含不支援的命令。";
  }
});

document.getElementById("fitness-math-copy").addEventListener("click", async () => {
  const source = document.getElementById("fitness-math-source").value;
  if (!source) return;
  try {
    await navigator.clipboard.writeText(source);
    document.getElementById("fitness-math-status").textContent = "LaTeX 原始碼已複製。";
  } catch {
    document.getElementById("fitness-math-status").textContent = "剪貼簿不可用，請手動選取原始碼。";
  }
});

function addAgentEvent(detail) {
  const item = document.createElement("li");
  const title = document.createElement("strong");
  const body = document.createElement("pre");
  const kind = detail?.kind || "event";
  title.textContent = kind === "call" ? `工具呼叫：${detail.name}`
    : kind === "result" ? `工具結果：${detail.name}` : "模型用量";
  let bodyText = "";
  try {
    bodyText = kind === "call" ? JSON.stringify(detail.arguments ?? {}, null, 2)
      : kind === "result" ? String(detail.output || "")
        : JSON.stringify(detail.usage ?? {}, null, 2);
  } catch {
    bodyText = "事件內容無法顯示。";
  }
  body.textContent = bodyText.slice(0, 3000) || (detail?.imageAttached ? "結果另附影像。" : "");
  item.append(title, body);
  agentEvents.append(item);
  while (agentEvents.children.length > 50) agentEvents.firstElementChild.remove();
  document.getElementById("fitness-agent-status").textContent = "工具追蹤只顯示本工作階段實際收到的事件。";
}

window.addEventListener("fitness-agent-event", (event) => addAgentEvent(event.detail || {}));

const STORE_OPTIONS = [["7-11", "7-ELEVEN"], ["family", "全家"], ["hilife", "萊爾富"], ["ok", "OK 超商"]];
const AVOID_OPTIONS = [
  ["shellfish", "甲殼類"], ["mango", "芒果"], ["peanut", "花生"], ["milk", "牛奶"],
  ["egg", "蛋"], ["tree_nut", "堅果"], ["sesame", "芝麻"], ["gluten", "含麩質穀物"],
  ["soy", "大豆"], ["fish", "魚類"], ["sulfite", "亞硫酸鹽"],
];

function addCheckboxes(container, name, options) {
  for (const [value, labelText] of options) {
    const label = document.createElement("label");
    const input = document.createElement("input");
    input.type = "checkbox";
    input.name = name;
    input.value = value;
    label.append(input, document.createTextNode(labelText));
    container.append(label);
  }
}

addCheckboxes(document.getElementById("nutrition-stores"), "nutrition-store", STORE_OPTIONS);
addCheckboxes(document.getElementById("nutrition-avoid"), "nutrition-avoid", AVOID_OPTIONS);

function localDate() {
  const now = new Date();
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
}

const nutritionDay = document.getElementById("nutrition-day");
nutritionDay.value = localDate();

async function requestNutrition(path, options = {}) {
  const response = await fetch(path, {
    credentials: "same-origin",
    ...options,
  });
  const body = await response.json().catch(() => null);
  if (response.status === 401) throw new Error("請先在主頁確認 email 白名單以啟用 DEMO 飲食／營養功能（不是信箱驗證）。");
  if (!response.ok) throw new Error(body?.detail || body?.error?.message || `HTTP ${response.status}`);
  return body;
}

function resultMeta() {
  const node = document.createElement("p");
  node.className = "nutrition-meta";
  node.textContent = `來源：營養 API · 更新：${new Date().toLocaleString()}`;
  return node;
}

function showNutritionState(message) {
  const container = document.getElementById("nutrition-results");
  container.replaceChildren();
  const state = document.createElement("p");
  state.textContent = message;
  container.append(state);
}

function appendPlan(container, plan, preferences, day) {
  const card = document.createElement("article");
  card.className = "nutrition-plan";
  const title = document.createElement("h3");
  title.textContent = plan.name || "菜單方案";
  const summary = document.createElement("p");
  const n = plan.nutrients || {};
  summary.textContent = `${plan.store_name || "通路未指定"} · 熱量 ${n.kcal ?? "未提供"} kcal · 蛋白質 ${n.protein_g ?? "未提供"} g · 碳水 ${n.carbs_g ?? "未提供"} g · 脂肪 ${n.fat_g ?? "未提供"} g · 價格 ${plan.price_twd ?? "未提供"}`;
  const quality = document.createElement("p");
  const assumptions = [];
  if (plan.targets?.assumed_distance) assumptions.push("距離使用服務預設值");
  if (plan.targets?.assumed_weight) assumptions.push("體重使用服務預設值");
  quality.textContent = `資料狀態：${plan.data_status || "未標示"}${assumptions.length ? ` · ${assumptions.join(" · ")}` : ""}`;
  const sources = document.createElement("ul");
  for (const product of plan.items || []) {
    const row = document.createElement("li");
    row.textContent = `${product.name} · ${product.source_url || "來源未提供"} · 查核日期 ${product.verified_on || "未提供"}`;
    const options = plan.substitutes?.[product.id];
    if (options?.length) {
      const hint = document.createElement("small");
      hint.className = "nutrition-substitute";
      hint.textContent = `可換成：${options.map((option) => option.name).join("、")}`;
      row.append(document.createElement("br"), hint);
    }
    sources.append(row);
  }
  const save = document.createElement("button");
  save.type = "button";
  save.textContent = "確認保存此菜單";
  save.addEventListener("click", async () => {
    save.disabled = true;
    try {
      await requestNutrition("/api/meal-plans", {
        method: "POST",
        headers: { "Content-Type": "application/json", "Idempotency-Key": crypto.randomUUID() },
        body: JSON.stringify({ ...preferences, day, recipe_id: plan.id, version: plan.version }),
      });
      save.textContent = "已保存";
      document.getElementById("fitness-panel-status").textContent = "菜單已保存到本機營養紀錄。";
    } catch (error) {
      save.disabled = false;
      document.getElementById("fitness-panel-status").textContent = `保存失敗：${error.message}`;
    }
  });
  const comparison = document.createElement("p");
  comparison.className = "nutrition-balance";
  planLines.push({ node: comparison, kcal: n.kcal });
  showPlanBalance(planLines[planLines.length - 1]);
  card.append(title, summary, comparison, quality, sources, save);
  container.append(card);
}

function renderPlans(data, preferences, day) {
  const container = document.getElementById("nutrition-results");
  container.replaceChildren(resultMeta());
  planLines = [];
  if (data.message) {
    const message = document.createElement("p");
    message.textContent = data.message;
    container.append(message);
  }
  if (!Array.isArray(data.plans) || !data.plans.length) {
    const empty = document.createElement("p");
    empty.textContent = "目前沒有符合條件的菜單；可調整條件後重試。";
    container.append(empty);
    return;
  }
  for (const plan of data.plans) appendPlan(container, plan, preferences, day);
}

function readNutritionPreferences() {
  const number = (id) => {
    const raw = document.getElementById(id).value;
    return raw === "" ? null : Number(raw);
  };
  return {
    occasion: document.getElementById("nutrition-occasion").value,
    diet: document.getElementById("nutrition-diet").value,
    distance_km: number("nutrition-distance"),
    weight_kg: number("nutrition-weight"),
    budget_twd: number("nutrition-budget"),
    stores: [...document.querySelectorAll('input[name="nutrition-store"]:checked')].map((input) => input.value),
    avoid: [...document.querySelectorAll('input[name="nutrition-avoid"]:checked')].map((input) => input.value),
  };
}

document.getElementById("nutrition-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const preferences = readNutritionPreferences();
  if (!preferences.occasion || !preferences.diet) {
    showNutritionState("請先選擇運動前／後與飲食型態。");
    return;
  }
  nutritionContextVersion++; // 較慢回來的飲食摘要不可以蓋掉菜單預覽
  showNutritionState("正在產生菜單預覽…");
  try {
    const data = await requestNutrition("/api/meal-plans/preview", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(preferences),
    });
    renderPlans(data, preferences, nutritionDay.value || localDate());
  } catch (error) {
    showNutritionState(`菜單預覽失敗：${error.message}`);
  }
});

let nutritionContextVersion = 0;
async function loadNutritionContext() {
  const version = ++nutritionContextVersion;
  const day = nutritionDay.value || localDate();
  try {
    const data = await requestNutrition(`/api/nutrition/context?day=${encodeURIComponent(day)}`);
    if (version !== nutritionContextVersion) return;
    const container = document.getElementById("nutrition-results");
    container.replaceChildren(resultMeta());
    const summary = document.createElement("p");
    summary.textContent = data.missing_records
      ? `${day} 尚無已確認的飲食紀錄。`
      : `${day} · ${data.meals} 餐 · 熱量 ${data.kcal ?? "未提供"} kcal · 蛋白質 ${data.protein_g ?? "未提供"} g · 碳水 ${data.carbs_g ?? "未提供"} g · 脂肪 ${data.fat_g ?? "未提供"} g`;
    container.append(summary);
  } catch (error) {
    if (version === nutritionContextVersion) showNutritionState(`飲食摘要載入失敗：${error.message}`);
  }
}

document.getElementById("nutrition-context").addEventListener("click", () => void loadNutritionContext());
document.getElementById("nutrition-history").addEventListener("click", async () => {
  showNutritionState("正在載入已保存菜單…");
  try {
    const history = await requestNutrition("/api/meal-plans?offset=0");
    const container = document.getElementById("nutrition-results");
    container.replaceChildren(resultMeta());
    if (!history.length) {
      showNutritionState("目前尚無已保存菜單。");
      return;
    }
    for (const entry of history) {
      const card = document.createElement("article");
      card.className = "nutrition-plan";
      const title = document.createElement("h3");
      title.textContent = `${entry.day} · ${entry.plan?.name || "已保存菜單"}`;
      const details = document.createElement("p");
      details.textContent = `${entry.plan?.store_name || "通路未指定"} · ${entry.plan?.data_status || "資料狀態未標示"}`;
      card.append(title, details);
      container.append(card);
    }
  } catch (error) {
    showNutritionState(`菜單歷史載入失敗：${error.message}`);
  }
});

// 熱量收支：數字由後端計算，這裡只負責輸入、顯示和菜單對照。身體資料不寫入任何儲存空間。
const energyInput = (id) => document.getElementById(id);
const energyResult = energyInput("energy-result");
const kcalText = (value) => Math.abs(value).toLocaleString("en-US");
let planLines = [];
let remainingKcal = null;
let energyVersion = 0;
let runEdited = false;

function showPlanBalance({ node, kcal }) {
  node.hidden = remainingKcal === null || !Number.isFinite(kcal);
  if (node.hidden) {
    node.textContent = "";
    return;
  }
  const left = Math.round(remainingKcal - kcal);
  node.textContent = left >= 0 ? `吃完後還剩約 ${kcalText(left)} 大卡 · 符合熱量收支` : `超出約 ${kcalText(left)} 大卡`;
}

function clearEnergyBalance() {
  energyVersion++;
  remainingKcal = null;
  energyResult.textContent = "";
  for (const line of planLines) showPlanBalance(line);
}

function readEnergyRequest() {
  const read = (id, label, min, max, integer) => {
    const raw = String(energyInput(id).value).trim();
    const value = Number(raw);
    if (!raw || !Number.isFinite(value) || value < min || value > max || (integer && !Number.isInteger(value))) {
      throw new Error(`${label}請填 ${min} 到 ${max}${integer ? " 的整數" : ""}。`);
    }
    return value;
  };
  if (!String(energyInput("energy-run").value).trim()) throw new Error("請先規劃路線，或自己填這次跑步消耗。");
  const body = { day: nutritionDay.value || localDate(), run_kcal: read("energy-run", "跑步消耗", 0, 5000, true) };
  if (energyInput("energy-mode").value !== "profile") {
    body.daily_kcal = read("energy-daily", "每日消耗", 800, 6000, true);
    return body;
  }
  body.weight_kg = read("nutrition-weight", "體重", 30, 200);
  body.height_cm = read("energy-height", "身高", 120, 230);
  body.age = read("energy-age", "年齡", 18, 100, true);
  body.sex = energyInput("energy-sex").value;
  if (!body.sex) throw new Error("請選擇性別。");
  body.activity = energyInput("energy-activity").value || "low";
  return body;
}

energyInput("energy-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  clearEnergyBalance();
  const version = energyVersion;
  try {
    const body = readEnergyRequest();
    energyResult.textContent = "計算中…";
    const data = await requestNutrition("/api/nutrition/energy-balance", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    if (version !== energyVersion) return;
    const note = data.daily_estimated ? " 每日消耗是用公式估算的。" : "";
    if (data.intake_kcal === null) {
      energyResult.textContent = `這天還沒有已確認的飲食紀錄，無法計算。${note}`;
      return;
    }
    remainingKcal = data.remaining_kcal;
    energyResult.textContent = `每日消耗 ${kcalText(data.daily_kcal)} ＋ 跑步 ${kcalText(data.run_kcal)} － 已確認攝取 ${kcalText(data.intake_kcal)} ＝ ` +
      `${remainingKcal >= 0 ? "還可以吃" : "已超出"}約 ${kcalText(remainingKcal)} 大卡（估計值）。${note}`;
    for (const line of planLines) showPlanBalance(line);
  } catch (error) {
    if (version === energyVersion) energyResult.textContent = error.message;
  }
});

function syncEnergyMode() {
  const profile = energyInput("energy-mode").value === "profile";
  energyInput("energy-profile").hidden = !profile;
  energyInput("energy-daily-field").hidden = profile;
}
energyInput("energy-mode").addEventListener("change", () => { syncEnergyMode(); clearEnergyBalance(); });
for (const id of ["energy-run", "energy-daily", "energy-height", "energy-age", "energy-sex", "energy-activity", "nutrition-weight"]) {
  energyInput(id).addEventListener("input", () => {
    if (id === "energy-run") runEdited = true;
    clearEnergyBalance();
  });
}
nutritionDay.addEventListener("change", clearEnergyBalance);

// 只接受地圖 iframe 送來的本次跑步熱量；使用者改過就不再覆蓋。
window.addEventListener("message", (event) => {
  if (event.origin !== window.location.origin || !mapFrame.contentWindow || event.source !== mapFrame.contentWindow) return;
  const { type, kcal } = event.data || {};
  if (type !== "fitness-run-prediction" || !Number.isFinite(kcal) || kcal < 0 || kcal > 5000 || runEdited) return;
  const next = String(Math.round(kcal));
  if (energyInput("energy-run").value === next) return;
  energyInput("energy-run").value = next;
  clearEnergyBalance();
});

// Ask once on page load; the browser controls permission and retains the choice.
function requestLocation() {
  if (!window.isSecureContext || !navigator.geolocation) {
    locationStatus.textContent = "定位需使用 HTTPS";
    locationRetry.hidden = true;
    return;
  }
  locationStatus.textContent = "正在要求定位";
  locationRetry.hidden = true;
  navigator.geolocation.getCurrentPosition(
    (position) => {
      const { latitude, longitude } = position.coords;
      if (Number.isFinite(latitude) && Number.isFinite(longitude)) {
        window.fitnessLocation = { lat: latitude, lon: longitude };
        window.dispatchEvent(new CustomEvent("fitness-location-updated", { detail: window.fitnessLocation }));
      }
      locationStatus.textContent = "定位成功";
    },
    (error) => {
      locationStatus.textContent = error.code === 1 ? "定位未獲允許，請檢查瀏覽器設定" : "定位失敗，請重試";
      locationRetry.hidden = false;
    },
    { enableHighAccuracy: true, timeout: 15000, maximumAge: 60000 },
  );
}
locationRetry.addEventListener("click", requestLocation);
requestLocation();

function refreshDemoAccess() {
  nutritionContextVersion++;
  clearEnergyBalance();
  planLines = [];
  foodFrame.contentWindow?.postMessage({type: 'demo-access-refresh'}, window.location.origin);
  document.getElementById('nutrition-results').replaceChildren();
  if (activeView === 'nutrition') void loadNutritionContext();
}
window.addEventListener('avatar-access-changed', refreshDemoAccess);
window.addEventListener('message', event => {
  if (event.origin !== window.location.origin || event.source !== foodFrame.contentWindow) return;
  if (event.data?.type === 'demo-access-revoked') refreshDemoAccess();
  if (event.data?.type === 'demo-access-request') document.getElementById('avatar-access-change').click();
});
