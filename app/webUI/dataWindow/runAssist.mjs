const SAMPLE_MS = 5000;
const MAX_ACCURACY_M = 8;
const EARTH_M = 6371008.8;

export function distanceMeters(a, b) {
  const r = Math.PI / 180;
  const dlat = (b[0] - a[0]) * r, dlon = (b[1] - a[1]) * r;
  const h = Math.sin(dlat / 2) ** 2 + Math.cos(a[0] * r) * Math.cos(b[0] * r) * Math.sin(dlon / 2) ** 2;
  return 2 * EARTH_M * Math.asin(Math.sqrt(Math.min(1, Math.max(0, h))));
}

export function parseRunDistance(text) {
  const match = String(text || '').match(/(\d+(?:\.\d+)?|[零一二兩两三四五六七八九十]+(?:點[零一二三四五六七八九])?|半)\s*(?:公里|千米|km\b)/iu);
  if (!match) return null;
  const part = match[1];
  if (/^\d/u.test(part)) return Number(part);
  if (part === '半') return 0.5;
  const digits = {零: 0, 一: 1, 二: 2, 兩: 2, 两: 2, 三: 3, 四: 4, 五: 5, 六: 6, 七: 7, 八: 8, 九: 9};
  const [integer, fraction] = part.split('點');
  let value;
  if (integer.includes('十')) {
    const [tens, ones] = integer.split('十');
    value = (tens ? digits[tens] : 1) * 10 + (ones ? digits[ones] : 0);
  } else value = digits[integer];
  if (fraction) value += (digits[fraction] ?? NaN) / 10;
  return Number.isFinite(value) ? value : null;
}

export function createRunTracker({geolocation, onUpdate, setIntervalFn = setInterval, clearIntervalFn = clearInterval, now = Date.now}) {
  let timer = null, generation = 0, pending = false, anchor = null, moving = false;
  let destination = null;
  function stop(reason = 'stopped') {
    generation++;
    if (timer !== null) clearIntervalFn(timer);
    timer = null;
    pending = false;
    onUpdate({state: reason});
  }
  function start(point) {
    if (!geolocation || !Array.isArray(point) || point.length !== 2 || !point.every(Number.isFinite) ||
        Math.abs(point[0]) > 85 || Math.abs(point[1]) > 180) throw new Error('目的地或定位功能無效。');
    if (timer !== null) stop();
    destination = point.slice(); anchor = null; moving = false; pending = false;
    const current = ++generation;
    onUpdate({state: 'waiting'});
    function sample() {
      if (current !== generation || pending) return;
      pending = true;
      geolocation.getCurrentPosition((fix) => {
        if (current !== generation) return;
        pending = false;
        const c = fix?.coords;
        if (!c || !Number.isFinite(c.latitude) || !Number.isFinite(c.longitude) ||
            Math.abs(c.latitude) > 85 || Math.abs(c.longitude) > 180 ||
            !Number.isFinite(c.accuracy) || c.accuracy <= 0 || !Number.isFinite(fix.timestamp) ||
            now() - fix.timestamp > 15000 || fix.timestamp - now() > 30000) {
          onUpdate({state: 'invalid'}); return;
        }
        if (c.accuracy > MAX_ACCURACY_M) {
          onUpdate({state: 'accuracy', accuracy: c.accuracy}); return;
        }
        const position = [c.latitude, c.longitude];
        if (!anchor) anchor = position;
        else if (!moving && distanceMeters(anchor, position) >= Math.max(10, c.accuracy)) moving = true;
        const remaining = distanceMeters(position, destination);
        const state = moving && remaining <= 20 ? 'arrived' : moving ? 'moving' : 'waiting';
        onUpdate({state, position, accuracy: c.accuracy, remaining});
        if (state === 'arrived') stop('arrived');
      }, (error) => {
        if (current !== generation) return;
        pending = false;
        if (error?.code === 1) stop('denied');
        else onUpdate({state: 'unavailable'});
      }, {enableHighAccuracy: true, maximumAge: 0, timeout: 4500});
    }
    timer = setIntervalFn(sample, SAMPLE_MS);
    sample();
  }
  return {start, stop, get active() { return timer !== null; }};
}

if (typeof document !== 'undefined') {
  const $ = (id) => document.getElementById(id);
  const section = $('run-assist');
  if (section) {
    const form = $('run-assist-form'), input = $('run-assist-distance'), status = $('run-assist-status');
    const summary = $('run-assist-summary'), list = $('run-assist-places'), stopButton = $('run-assist-stop');
    const map = $('fitness-map-frame');
    let awaitingDistance = false, selected = null, requestId = 0;
    const tellMap = (payload) => {
      try { map.contentWindow?.postMessage(payload, window.location.origin); } catch { /* frame unavailable */ }
    };
    const tracker = createRunTracker({geolocation: navigator.geolocation, onUpdate(update) {
      stopButton.hidden = !tracker.active && !['waiting', 'moving', 'accuracy', 'invalid', 'unavailable'].includes(update.state);
      const precision = Number.isFinite(update.accuracy) ? `定位誤差約 ${Math.round(update.accuracy)} 公尺。` : '';
      const remain = Number.isFinite(update.remaining) ? `距目的地直線約 ${Math.round(update.remaining)} 公尺。` : '';
      const messages = {
        waiting: `等待移動。${precision}${remain}`,
        moving: `移動定位中，每約五秒更新。${precision}${remain}`,
        accuracy: `${precision}尚未達 8 公尺，等待更精準定位。`,
        invalid: '定位資料無效或逾時，等待下次更新。',
        unavailable: '暫時無法取得定位，將繼續重試。',
        denied: '定位未獲允許，已停止追蹤。',
        stopped: '已停止定位。',
        arrived: '已接近目的地（20 公尺內），定位已停止。',
      };
      status.textContent = messages[update.state] || '';
      if (update.position) tellMap({type: 'fitness-run-position', position: update.position, accuracy: update.accuracy});
      if (['arrived', 'stopped', 'denied'].includes(update.state)) stopButton.hidden = true;
    }});
    $('run-assist-open').addEventListener('click', () => { section.hidden = false; awaitingDistance = true; input.focus(); });
    stopButton.addEventListener('click', () => tracker.stop());
    window.addEventListener('pagehide', () => { if (tracker.active) tracker.stop(); });
    map.addEventListener('load', () => { if (selected) tellMap({type: 'fitness-run-destination', place: selected}); });
    window.addEventListener('fitness-conversation-text', (event) => {
      const text = String(event.detail?.text || '');
      if (/(?:不要|不想|不用|不去|別|先不).{0,5}(?:跑步|慢跑|跑)/u.test(text)) return;
      const intent = /慢跑|跑步|出門跑|出门跑|去跑|跑\s*(?:\d|[一二兩两三四五六七八九十半])/u.test(text);
      const km = parseRunDistance(text);
      if (!intent && !(awaitingDistance && km !== null)) return;
      section.hidden = false; $('fitness-panel').open = true;
      document.querySelector('[data-panel-tab="outdoors"]').click();
      if (km === null) { awaitingDistance = true; status.textContent = '打算跑多遠？請輸入公里數。'; return; }
      if (km < 0.5 || km > 21.1) { awaitingDistance = true; status.textContent = '請輸入 0.5 至 21.1 公里。'; return; }
      input.value = String(km); awaitingDistance = false; form.requestSubmit();
    });
    form.addEventListener('submit', (event) => {
      event.preventDefault();
      const km = Number(input.value);
      if (!Number.isFinite(km) || km < 0.5 || km > 21.1) { status.textContent = '請輸入 0.5 至 21.1 公里。'; return; }
      if (!window.isSecureContext || !navigator.geolocation) { status.textContent = '請使用 HTTPS 並允許定位。'; return; }
      const id = ++requestId;
      awaitingDistance = false;
      if (tracker.active) tracker.stop();
      selected = null; stopButton.hidden = true; list.replaceChildren(); summary.textContent = '';
      status.textContent = '正在取得目前位置與天氣、附近設施…';
      navigator.geolocation.getCurrentPosition(async (fix) => {
        if (id !== requestId) return;
        const {latitude, longitude, accuracy} = fix.coords;
        if (!Number.isFinite(latitude) || !Number.isFinite(longitude) || !Number.isFinite(accuracy) || accuracy <= 0) {
          status.textContent = '定位資料無效，請重新定位。'; return;
        }
        try {
          const response = await fetch('/api/v1/coach/running-facilities', {method: 'POST', credentials: 'same-origin',
            headers: {'Content-Type': 'application/json'}, body: JSON.stringify({lat: latitude, lon: longitude, distance_km: km})});
          const data = await response.json().catch(() => null);
          if (id !== requestId) return;
          if (!response.ok) throw new Error(data?.detail || data?.error?.message || `HTTP ${response.status}`);
          const weather = data.weather;
          const weatherText = weather ? `目前天氣：${weather.condition}，${weather.temperature_c} °C，降水 ${weather.precipitation_mm} mm（${weather.source}，${weather.valid_at}）。` : (data.weather_error || '天氣資料未提供。');
          const facilityText = data.places === null ? (data.facilities_error || '設施資料未提供。') :
            `半徑 ${data.radius_m} 公尺，共 ${data.counts?.total ?? 0} 處：公廁 ${data.counts?.toilets ?? 0}，便利商店 ${data.counts?.shops ?? 0}。`;
          summary.textContent = `${weatherText} ${facilityText} ${data.source || ''}`;
          status.textContent = `目前定位誤差約 ${Math.round(accuracy)} 公尺。請選擇設施作為目的地；開放狀況以現場為準。`;
          for (const [index, place] of (data.places || []).entries()) {
            const li = document.createElement('li'), button = document.createElement('button');
            const type = place.kind === 'wc' ? '公廁' : '便利商店';
            button.type = 'button';
            button.textContent = `${index + 1}. ${place.name || type} · ${type} · 直線約 ${Math.round(place.distance)} 公尺`;
            button.addEventListener('click', () => {
              selected = place; tellMap({type: 'fitness-run-destination', place});
              try { tracker.start(place.point); } catch (error) { status.textContent = error.message; }
            });
            li.append(button); list.append(li);
          }
        } catch (error) { if (id === requestId) status.textContent = `查詢失敗：${error.message}`; }
      }, (error) => { if (id === requestId) status.textContent = error.code === 1 ? '定位未獲允許，請先允許定位。' : '無法取得定位，請稍後再試。'; },
      {enableHighAccuracy: true, maximumAge: 0, timeout: 15000});
    });
  }
}
