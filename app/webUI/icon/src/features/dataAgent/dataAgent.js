(() => {
  const status = document.getElementById('data-agent-status');
  const seen = new Map();
  const history = [];
  let latest = 0;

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
  async function outdoors(name, append, generation, distanceKm) {
    try {
      const point = await location();
      if (generation !== latest) return;
      const path = name === 'get_current_weather' ? '/api/v1/weather/current' :
        name === 'plan_running_route' ? '/api/v1/coach/run-plans/preview' : '/api/v1/facilities/nearby';
      const body = name === 'plan_running_route' ? {...point, distance_km: distanceKm} : point;
      const response = await fetch(path, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
      const result = await response.json();
      if (!response.ok) throw new Error(result?.error?.message || result?.detail || '查詢失敗。');
      if (generation !== latest) return;
      const data = result.data ?? result;
      window.dispatchEvent(new CustomEvent('fitness-domain-result', {detail: {view: 'outdoors', kind: name, data, append}}));
      if (name === 'plan_running_route' && data.geojson) {
        const frame = document.getElementById('fitness-map-frame');
        const sendRoute = () => { if (generation === latest) frame.contentWindow?.postMessage({type: 'fitness-run-route', route: data}, window.location.origin); };
        sendRoute();
        setTimeout(sendRoute, 1000);
        setTimeout(sendRoute, 3000);
      }
      if (name === 'get_current_weather') guidance(`目前天氣：${data.condition}，氣溫 ${data.temperature_c} 度，降水 ${data.precipitation_mm} 毫米。資料來源 ${data.source}。`, generation);
      if (name === 'find_nearby_facilities') guidance(`附近查得 ${Array.isArray(data.places) ? data.places.length : '數量未知'} 處設施，詳列於資料窗。`, generation);
      if (name === 'plan_running_route') guidance(`已規劃目標 ${data.target_km} 公里路線，路線長度 ${data.distance_km} 公里；詳情與資料來源在資料窗。`, generation);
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
    const generation = ++latest;
    const previous = history.slice(-4);
    history.push(text);
    if (history.length > 4) history.shift();
    status.textContent = '資料助理處理中…';
    try {
      const request = () => fetch('/api/v1/coach/data-intent', {method: 'POST',
        headers: {'Content-Type': 'application/json'}, body: JSON.stringify({text, history: previous})});
      let response = await request();
      if (response.status >= 500 && generation === latest) {
        status.textContent = '資料助理連線異常，正在重試…';
        response = await request();
      }
      const result = await response.json();
      if (generation !== latest) return;
      if (!response.ok) throw new Error(result.detail || '資料助理暫時無法使用。');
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
          view('outdoors');
          const {parseRunDistance} = await import('/runAssist.mjs');
          const explicit = parseRunDistance(text);
          if (explicit === null || Math.abs(explicit - Number(args[tool]?.distance_km)) > 0.001) {
            if (!tools.includes('select_running_destination')) {
              if (document.getElementById('run-assist').hidden) document.getElementById('run-assist-open').click();
              status.textContent = '請明確提供本次跑步距離。';
              guidance('請問這次想跑多少公里？請提供明確距離。', generation);
            }
          } else {
            await outdoors(tool, hasOutdoor, generation, explicit);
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
          const {parseRunDistance} = await import('/runAssist.mjs');
          if (parseRunDistance(text) === null) guidance('請問這次想跑多少公里？請提供明確距離。', generation);
        } else if (tool === 'show_food') view('food');
        else if (tool === 'show_nutrition') view('nutrition');
      }
    } catch (error) {
      if (generation === latest) status.textContent = error.message || '資料助理暫時無法使用。';
    }
  });
})();
