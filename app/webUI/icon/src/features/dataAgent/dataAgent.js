(() => {
  const status = document.getElementById('data-agent-status');
  const seen = new Map();
  const history = [];
  let latest = 0;
  let routeContext = false;
  let pendingDurationMinutes = null;
  let deepSeekApiKey = "";
  window.fitnessRunRouteContext = false;
  window.addEventListener('fitness-assistant-response', event => {
    const text = String(event.detail?.text || '');
    const mentionsRunning = /跑|慢跑|路線|路线|公里|距離|距离|時間|时间|目的地|地點|地点|地址|去哪|多遠|多远|多久/iu.test(text);
    const requestsInput = /要不要|是否|多少|多遠|多远|多久|幾|几|哪裡|哪里|去哪|目的地|請問|请问|告訴我|告诉我|提供|嗎[？?]?|吗[？?]?|[？?]/iu.test(text);
    if (mentionsRunning && requestsInput) {
      routeContext = true;
      window.fitnessRunRouteContext = true;
    } else {
      routeContext = false;
      window.fitnessRunRouteContext = false;
    }
  });
  const deepSeekTools = [
    ["get_current_weather", "使用者要求查詢目前位置的天氣。"],
    ["find_nearby_facilities", "使用者要求查詢目前位置附近的公廁或便利商店等設施。"],
    ["show_running_assistant", "使用者想要出門跑步或規劃慢跑，開啟跑步距離與目的地引導。"],
    ["show_food", "使用者希望查看食物分析或飲食紀錄。"],
    ["show_nutrition", "使用者希望查看營養摘要或營養菜單。"],
    ["plan_running_route", "只要使用者提到跑步距離、時間或目的地，就立即規劃；若只有時間且沒有配速，按預設每公里6分鐘換算並告知。不可再詢問要不要跑或重問已提供的目標。"],
    ["select_running_destination", "使用者明確選擇跑步設施清單中第幾個目的地時使用，索引從一開始。"],
    ["calculate_food", "使用者要求估算明確食物的熱量或營養時使用；只擷取訊息中出現的食物名稱及以公克表示的重量。"],
  ].map(([name, description]) => ({
    type: "function",
    function: {
      name,
      description,
      parameters: {
        type: "object",
        properties: name === "plan_running_route" ? {
          distance_km: {type: "number", description: "使用者明確表示的公里數"},
        } : name === "select_running_destination" ? {
          index: {type: "integer", description: "使用者明確表示的清單序號，從 1 開始"},
        } : name === "calculate_food" ? {
          food: {type: "string", description: "使用者訊息中出現的食物名稱"},
          grams: {type: "number", description: "使用者明確表示的重量，單位公克；未提供則省略"},
        } : {},
        additionalProperties: false,
      },
    },
  }));

  window.setDataAgentApiKey = value => { deepSeekApiKey = String(value || "").trim(); };

  function validArguments(name, args) {
    const allowed = name === "plan_running_route" ? ["distance_km"]
      : name === "select_running_destination" ? ["index"]
        : name === "calculate_food" ? ["food", "grams"] : [];
    if (!args || typeof args !== "object" || Array.isArray(args)
        || Object.keys(args).some(key => !allowed.includes(key))) return false;
    if (name === "plan_running_route") return typeof args.distance_km === "number" && args.distance_km >= 0.5 && args.distance_km <= 21.1;
    if (name === "select_running_destination") return Number.isInteger(args.index) && args.index >= 1 && args.index <= 500;
    if (name === "calculate_food") return typeof args.food === "string" && args.food.length >= 1 && args.food.length <= 64
      && (args.grams === undefined || (typeof args.grams === "number" && args.grams > 0 && args.grams <= 10000));
    return Object.keys(args).length === 0;
  }

  async function selectTools(text, previous) {
    if (!deepSeekApiKey) throw new Error("請先在設定輸入自己的 DeepSeek API key，才能使用資料助理。");
    const historyText = previous.length
      ? `先前訊息（僅供上下文參考）：\n${previous.join("\n")}\n\n本次使用者訊息（以此為優先）：\n`
      : "";
    const response = await fetch("https://api.deepseek.com/chat/completions", {
      method: "POST",
      headers: {"Content-Type": "application/json", "Authorization": `Bearer ${deepSeekApiKey}`},
      body: JSON.stringify({
        model: "deepseek-flash",
        thinking: {type: "disabled"},
        temperature: 0,
        max_tokens: 300,
        messages: [{role: "system", content: "你是資料視窗的工具選擇器，不是聊天回覆者。僅在使用者明確要求時呼叫提供的工具。無關的一般對話、被否定的要求、引用詞彙都不要呼叫工具。不要猜測位置、距離、天氣、飲食或查詢結果；不要執行任何資料寫入。可參考先前訊息的上下文，但最後一則使用者訊息與其中的食物、距離和更正永遠優先；不得沿用另一種食物的重量。可同時選擇多個適用工具；只回傳工具呼叫或空回覆。"},
          {role: "user", content: historyText + text}],
        tools: deepSeekTools,
        tool_choice: "auto",
      }),
    });
    if (!response.ok) throw new Error("DeepSeek 無法使用，請確認 API key、額度與網路連線。");
    const data = await response.json();
    const calls = data?.choices?.[0]?.message?.tool_calls;
    if (calls != null && !Array.isArray(calls)) throw new Error("DeepSeek 回傳格式無效。");
    const tools = [];
    const tool_arguments = {};
    for (const call of (calls || []).slice(0, 8)) {
      const name = call?.function?.name;
      if (!deepSeekTools.some(tool => tool.function.name === name) || tools.includes(name)) continue;
      let args;
      try { args = JSON.parse(call.function.arguments || "{}"); } catch { continue; }
      if (!validArguments(name, args)) continue;
      tools.push(name);
      if (Object.keys(args).length) tool_arguments[name] = args;
    }
    return {tools, tool_arguments};
  }

  function location() {
    if (!window.isSecureContext || !navigator.geolocation) return Promise.reject(new Error('請使用 HTTPS 並允許定位。'));
    return new Promise((resolve, reject) => navigator.geolocation.getCurrentPosition(
      fix => resolve({lat: fix.coords.latitude, lon: fix.coords.longitude}),
      error => reject(new Error(error.code === 1 ? '請允許定位後再查詢。' : '目前無法取得定位。')),
      {enableHighAccuracy: true, maximumAge: 10000, timeout: 15000},
    ));
  }

  const view = (name) => window.dispatchEvent(new CustomEvent('fitness-data-agent-view', {detail: {view: name}}));
  const guidance = (text, generation) => {
    if (generation === latest) window.dispatchEvent(new CustomEvent('fitness-data-guidance', {detail: {text}}));
  };
  async function outdoors(name, append, generation, distanceKm, destination, turn) {
    try {
      if (name === 'plan_running_route') {
        const {planRunOnce} = await import('/runAssist.mjs?v=route-direct-v4');
        const data = await planRunOnce(turn, {...(destination ? {destination} : {}), ...(distanceKm !== null ? {distance_km: distanceKm} : {})}, location, () => generation === latest);
        guidance(`已規劃 ${data.distance_km} 公里路線與沿路設施，詳情在資料窗。`, generation);
        return;
      }
      const point = await location();
      if (generation !== latest) return;
      const path = name === 'get_current_weather' ? '/api/v1/weather/current' : '/api/v1/facilities/nearby';
      const body = point;
      const response = await fetch(path, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
      const result = await response.json();
      if (!response.ok) throw new Error(result?.error?.message || result?.detail || '查詢失敗。');
      if (generation !== latest) return;
      const data = result.data ?? result;
      window.dispatchEvent(new CustomEvent('fitness-domain-result', {detail: {view: 'outdoors', kind: name, data, append}}));
      if (name === 'get_current_weather') guidance(`目前天氣：${data.condition}，氣溫 ${data.temperature_c} 度，降水 ${data.precipitation_mm} 毫米。資料來源 ${data.source}。`, generation);
      if (name === 'find_nearby_facilities') guidance(`附近查得 ${Array.isArray(data.places) ? data.places.length : '數量未知'} 處設施，詳列於資料窗。`, generation);
    } catch (error) {
      if (generation !== latest) return;
      window.dispatchEvent(new CustomEvent('fitness-domain-result', {detail: {view: 'outdoors', kind: name, error: error.message, append}}));
    }
  }

  async function foodEstimate(args, text, previous, generation) {
    view('food');
    const box = document.getElementById('fitness-food-estimate');
    box.hidden = false;
    const food = String(args?.food || '').trim();
    const messages = [...previous, text];
    if (!food || !messages.some(message => message.toLowerCase().includes(food.toLowerCase()))) {
      box.textContent = '請說明想查詢哪種食物。'; return;
    }
    const mentionedNow = text.toLowerCase().includes(food.toLowerCase());
    const weightReply = /^(?:(?:更正(?:為|成)?|改(?:為|成)?|重量(?:是|為)?|份量(?:是|為)?|大約|大概|約|是|我吃了|我吃|我吃的是|應該是|应该是|要|換成|换成|共|有|再算|那就|那|嗯|好|為|为|，|,|\s))*\d+(?:\.\d+)?\s*(?:公克|克|g)\s*(?:左右|吧|就好|。|，|！|!|\s)*$/iu.test(text);
    if (!mentionedNow && !weightReply) {
      box.textContent = '請確認要計算的食物名稱與重量。'; return;
    }
    const priorFood = [...previous].reverse().find(message => message.toLowerCase().includes(food.toLowerCase()));
    const weightMessages = mentionedNow ? [text] : [text, priorFood || ''];
    const matches = weightMessages.map(message => [...message.matchAll(/(\d+(?:\.\d+)?)\s*(?:公克|克|g\b)/giu)].at(-1));
    const match = matches.find(Boolean);
    if (!match || !Number.isFinite(Number(match[1])) || Number(match[1]) <= 0 || Number(match[1]) > 10000) {
      box.textContent = `請提供「${food}」的重量（公克），才能依資料表估算。`;
      guidance(`請問${food}的重量是多少公克？`, generation); return;
    }
    box.textContent = '正在查詢食物資料…';
    const response = await fetch('/api/v1/coach/food-estimate', {method: 'POST',
      headers: {'Content-Type': 'application/json'}, body: JSON.stringify({food, grams: Number(match[1])})});
    const data = await response.json();
    if (generation !== latest) return;
    if (!response.ok) throw new Error(data.detail || '食物資料查詢失敗。');
    if (data.status !== 'ok') {
      box.textContent = data.status === 'ambiguous' ? `有多筆食物資料，請指定：${data.candidates.join('、')}。` : `資料庫沒有找到「${food}」，無法估算。`;
      return;
    }
    const n = data.nutrients;
    const show = value => value == null ? '未提供' : value;
    const message = `${data.food} ${data.grams} 公克：熱量 ${show(n.kcal)} 大卡、蛋白質 ${show(n.protein_g)} 公克、碳水 ${show(n.carbs_g)} 公克、脂肪 ${show(n.fat_g)} 公克。來源：${data.source}（${data.source_version}）；依重量換算，僅供參考。`;
    box.textContent = message;
    guidance(message, generation);
  }

  window.addEventListener('fitness-conversation-text', async event => {
    const text = String(event.detail?.text || '').trim();
    if (!text) return;
    const itemId = event.detail?.itemId;
    if (itemId && seen.has(itemId)) return;
    if (itemId) {
      seen.set(itemId, true);
      if (seen.size > 200) seen.delete(seen.keys().next().value);
    }
    const existingTurn = window.fitnessRunTurn;
    const turn = existingTurn?.text === text && existingTurn.awaitingTranscript
      ? Object.assign(existingTurn, {itemId, awaitingTranscript: false}) : {text, itemId};
    window.fitnessRunTurn = turn;
    window.fitnessLastIntentText = text;
    const generation = ++latest;
    const previous = history.slice(-4);
    history.push(text);
    if (history.length > 4) history.shift();
    status.textContent = '資料助理處理中…';
    try {
      const {DEFAULT_RUN_PACE_MIN_PER_KM, parseRunDistance, parseRunDestination, isRunRouteRequest, isDirectRunPlanRequest, parseRunDuration, parseRunPace, runDistanceForDuration} = await import('/runAssist.mjs?v=route-direct-v4');
      if (generation !== latest) return;
      // Cancel before interpreting pace replies or consulting the tool selector.
      if (/(?:不要|不想|不用|取消|別|别).{0,8}(?:跑|路線|路线)|^(?:取消|算了)[。.!！]?$|\b(?:cancel|don't|do not)\b/iu.test(text)) {
        pendingDurationMinutes = null;
        routeContext = false;
        window.fitnessRunRouteContext = false;
        status.textContent = '';
        return;
      }
      const destination = parseRunDestination(text, routeContext);
      const explicit = parseRunDistance(text);
      const repeatedDuration = pendingDurationMinutes !== null && parseRunDuration(text) === pendingDurationMinutes;
      const mentionedPace = parseRunPace(text, pendingDurationMinutes !== null && !repeatedDuration);
      // A bare answer to the pace question must not replace the run duration.
      const barePaceReply = pendingDurationMinutes !== null && mentionedPace !== null && parseRunPace(text) === null;
      const duration = barePaceReply ? null : parseRunDuration(text);
      if (mentionedPace !== null) window.fitnessRunPaceMinPerKm = mentionedPace;
      const previousPace = [...previous].reverse().map(message => parseRunPace(message)).find(pace => pace !== null);
      const sessionPace = Number(window.fitnessRunPaceMinPerKm);
      const hasPaceUnits = /(?:每|\/)[ \t]*(?:公里|千米|km)|配速/iu.test(text);
      const knownPace = mentionedPace ?? (hasPaceUnits ? null
        : Number.isFinite(sessionPace) && sessionPace > 0 ? sessionPace : previousPace ?? null);
      const paceReply = pendingDurationMinutes !== null && mentionedPace !== null;
      const localRoute = isRunRouteRequest(text, routeContext) || isDirectRunPlanRequest(text, routeContext) || destination !== null || paceReply;
      if (!localRoute) pendingDurationMinutes = null;
      routeContext = localRoute;
      window.fitnessRunRouteContext = localRoute;
      const durationForPlan = duration ?? (paceReply ? pendingDurationMinutes : null);
      const defaultPaceApplied = durationForPlan !== null && explicit === null && knownPace === null;
      const pace = knownPace ?? (defaultPaceApplied ? DEFAULT_RUN_PACE_MIN_PER_KM : null);
      const derivedDistance = durationForPlan !== null && pace !== null
        ? runDistanceForDuration(durationForPlan, pace) : null;
      const routeDistance = explicit ?? derivedDistance;
      let result;
      try {
        result = localRoute ? {tools: ['plan_running_route']} : await selectTools(text, previous);
      } catch (error) {
        if (error instanceof TypeError && generation === latest) {
          throw new Error("無法直接連線 DeepSeek；請確認網路或瀏覽器是否允許跨網域請求。");
        }
        throw error;
      }
      if (generation !== latest) return;
      const tools = Array.isArray(result.tools) ? result.tools : [];
      const args = result.tool_arguments || {};
      status.textContent = tools.length ? '資料助理已選擇相關資料。' : '';
      let hasOutdoor = false;
      for (const tool of tools) {
        if (generation !== latest) return;
        if (tool === 'get_current_weather' || tool === 'find_nearby_facilities') {
          view('outdoors');
          await outdoors(tool, hasOutdoor, generation);
          hasOutdoor = true;
        } else if (tool === 'plan_running_route') {
          if (!localRoute) continue;
          view('outdoors');
          if (routeDistance === null && destination === null) {
            if (!tools.includes('select_running_destination')) {
              document.getElementById('run-assist').hidden = false;
              routeContext = true;
              window.fitnessRunRouteContext = true;
              if (durationForPlan !== null && pace === null) {
                const alreadyAsked = pendingDurationMinutes !== null;
                pendingDurationMinutes = durationForPlan;
                status.textContent = '需要你的跑步配速，才能把時間換算成路線距離。';
                if (!alreadyAsked) guidance(`你想跑 ${durationForPlan} 分鐘。請告訴我平常跑步配速（每公里大約幾分鐘，例如「6 分鐘／公里」）；我只需要問這一次。`, generation);
              } else if (durationForPlan !== null && pace !== null) {
                pendingDurationMinutes = null;
                const estimate = Math.round((durationForPlan / pace) * 100) / 100;
                status.textContent = '依目前配速推算的距離超出可規劃範圍。';
                guidance(`${durationForPlan} 分鐘按每公里 ${pace} 分鐘估算約 ${estimate} 公里，路線目前支援 0.5 至 21.1 公里；請改提供目標公里數或配速。`, generation);
              } else {
                pendingDurationMinutes = null;
                status.textContent = '請明確提供距離、跑步時間或目的地。';
                guidance('請問這次想跑多少公里？也可以提供跑步時間或目的地；只有時間時預設每公里 6 分鐘換算。', generation);
              }
            }
          } else {
            pendingDurationMinutes = null;
            await outdoors(tool, hasOutdoor, generation, routeDistance, destination, turn);
            if (defaultPaceApplied) guidance(`未提供配速，先按預設配速（每公里 ${DEFAULT_RUN_PACE_MIN_PER_KM} 分鐘）估算：${durationForPlan} 分鐘約 ${routeDistance} 公里，並直接規劃路線。`, generation);
            hasOutdoor = true;
          }
        } else if (tool === 'calculate_food') {
          await foodEstimate(args[tool], text, previous, generation);
        } else if (tool === 'select_running_destination') {
          const match = text.match(/第\s*(\d+|[一二兩三四五六七八九十])\s*(?:個|个|項|项|家|間|间)/u);
          const numbers = {一:1, 二:2, 兩:2, 三:3, 四:4, 五:5, 六:6, 七:7, 八:8, 九:9, 十:10};
          const index = match ? (numbers[match[1]] ?? Number(match[1])) : 0;
          const buttons = document.querySelectorAll('#run-assist-places button');
          if (index && index === args[tool]?.index && buttons[index - 1]) {
            view('outdoors'); buttons[index - 1].click();
            guidance(`已選擇第 ${index} 個目的地，開始等待定位與移動。`, generation);
          } else status.textContent = '請先查詢附近設施，並明確指定清單中的序號。';
        } else if (tool === 'show_running_assistant') {
          view('outdoors');
          if (document.getElementById('run-assist').hidden) document.getElementById('run-assist-open').click();
          const {parseRunDistance} = await import('/runAssist.mjs?v=route-direct-v4');
          if (parseRunDistance(text) === null) guidance('請問這次想跑多少公里？請提供明確距離。', generation);
        } else if (tool === 'show_food') view('food');
        else if (tool === 'show_nutrition') view('nutrition');
      }
    } catch (error) {
      if (generation === latest) status.textContent = error.message || '資料助理暫時無法使用。';
    }
  });
})();
