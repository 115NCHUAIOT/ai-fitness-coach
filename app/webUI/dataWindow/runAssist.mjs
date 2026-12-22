const SAMPLE_MS = 5000;
const MAX_ACCURACY_M = 8;
const EARTH_M = 6371008.8;
export const DEFAULT_RUN_PACE_MIN_PER_KM = 6;

export function distanceMeters(a, b) {
  const r = Math.PI / 180;
  const dlat = (b[0] - a[0]) * r, dlon = (b[1] - a[1]) * r;
  const h = Math.sin(dlat / 2) ** 2 + Math.cos(a[0] * r) * Math.cos(b[0] * r) * Math.sin(dlon / 2) ** 2;
  return 2 * EARTH_M * Math.asin(Math.sqrt(Math.min(1, Math.max(0, h))));
}

// Keep conversation and realtime tools on the same explicit-distance contract.
export function parseRunDistance(text) {
  let target = String(text || '').normalize('NFKC').trim();
  const corrections = [...target.matchAll(/改成|改為|改为|更正為|更正为|換成|换成|changed?\s+to/giu)];
  if (corrections.length) {
    const last = corrections.at(-1);
    target = target.slice(last.index + last[0].length);
  }
  // Reject alternatives/ranges even when only the final number carries a unit.
  if (/[\d零〇一二兩两三四五六七八九十半](?:\s*(?:公里|千米|km))?\s*(?:或(?:是)?|到|至|~|～|–|—|-|、|\bor\b|\band\b|\bto\b)\s*[+\-−]?[\d零〇一二兩两三四五六七八九十半]/iu.test(target)) return null;
  const paceMatches = runPaceMatches(target);
  const matches = [...target.matchAll(/(?<![\dA-Za-z.+\-−])([+\-−]?(?:[\d.]+|[零〇一二兩两三四五六七八九十百千點点半]+))\s*(?:公里|千米|km\b)/giu)].filter(match => !paceMatches.some(pace => match.index >= pace.index && match.index < pace.index + pace[0].length));
  if (matches.length !== 1) return null;
  const match = matches[0];
  if (match.index >= 2 && target[match.index - 1] === ',' && /\d/u.test(target[match.index - 2])) return null;
  const part = match[1];
  const digits = {零: 0, 〇: 0, 一: 1, 二: 2, 兩: 2, 两: 2, 三: 3, 四: 4, 五: 5, 六: 6, 七: 7, 八: 8, 九: 9};
  let value;
  if (/^\d+(?:\.\d+)?$/u.test(part)) value = Number(part);
  else if (part === '半') value = 0.5;
  else {
    const [integer, fraction, extra] = part.split(/[點点]/u);
    if (extra !== undefined || (fraction !== undefined && !/^[零〇一二三四五六七八九]+$/u.test(fraction))) return null;
    if (/^[一二兩两三四五六七八九]?十[一二三四五六七八九]?$/u.test(integer)) {
      const [tens, ones] = integer.split('十');
      value = (tens ? digits[tens] : 1) * 10 + (ones ? digits[ones] : 0);
    } else value = digits[integer];
    if (fraction) value += Number('0.' + [...fraction].map(digit => digits[digit]).join(''));
  }
  return Number.isFinite(value) && value >= 0.5 && value <= 21.1 ? value : null;
}

function parseRunNumber(part) {
  if (/^[0-9]+(?:[.][0-9]+)?$/u.test(part)) return Number(part);
  if (part === '半') return 0.5;
  const digits = {零: 0, 〇: 0, 一: 1, 二: 2, 兩: 2, 两: 2, 三: 3, 四: 4, 五: 5, 六: 6, 七: 7, 八: 8, 九: 9};
  const [integer, fraction, extra] = part.split(/[點点]/u);
  if (extra !== undefined || (fraction !== undefined && !/^[零〇一二三四五六七八九]+$/u.test(fraction))) return null;
  let value = digits[integer];
  if (/^[一二兩两三四五六七八九]?十[一二兩两三四五六七八九]?$/u.test(integer)) {
    const [tens, ones] = integer.split('十');
    value = (tens ? digits[tens] : 1) * 10 + (ones ? digits[ones] : 0);
  }
  if (fraction) value += Number('0.' + [...fraction].map(digit => digits[digit]).join(''));
  return Number.isFinite(value) ? value : null;
}

export function parseRunDuration(text) {
  const value = String(text || '').normalize('NFKC').trim();
  const paceMatches = runPaceMatches(value);
  if (/半[ \t]*(?:小時|小时)/u.test(value)) return 30;
  if (/[0-9零〇一二兩两三四五六七八九十點点半]+[ \t]*(?:或|到|至|~|～|–|—|-)[ \t]*[0-9零〇一二兩两三四五六七八九十點点半]+[ \t]*(?:分鐘|分钟|mins?|minutes?)/iu.test(value)) return null;
  const matches = [...value.matchAll(/(?<![0-9A-Za-z.,+\-−])([+\-−]?(?:[0-9]+(?:[.][0-9]+)?|[零〇一二兩两三四五六七八九十點点半]+))[ \t]*(分鐘|分钟|mins?|minutes?)(?![A-Za-z])/giu)]
    .filter(match => {
      if (paceMatches.some(pace => match.index >= pace.index && match.index < pace.index + pace[0].length)) return false;
      const before = value.slice(0, match.index);
      const after = value.slice(match.index + match[0].length);
      return !/^[ \t]*(?:\/|每)[ \t]*(?:公里|千米|km)/iu.test(after)
        && !/(?:每|per)[ \t]*(?:公里|千米|km)[ \t]*$/iu.test(before);
    });
  if (matches.length !== 1) return null;
  const duration = parseRunNumber(matches[0][1]);
  return duration !== null && duration > 0 && duration <= 720 ? duration : null;
}

// Retain match positions so pace units cannot also become distance or duration.
function runPaceMatches(value) {
  const number = '[+−-]?(?:[0-9]+(?:[.][0-9]+)?|[零〇一二兩两三四五六七八九十點点半]+)';
  const amount = `(${number})[ \\t]*(?:分鐘|分钟|分)(?:[ \\t]*(${number})[ \\t]*秒)?`;
  const km = '(?:公里|千米|km)(?![A-Za-z])';
  const patterns = [
    new RegExp(`(?<![0-9A-Za-z.:+−-])(?<![0-9],)${amount}[ \\t]*(?:/|每)[ \\t]*${km}`, 'giu'),
    new RegExp(`(?:每|/)[ \\t]*${km}[ \\t]*(?:大約|約)?[ \\t]*${amount}`, 'giu'),
    new RegExp(`(?<![0-9A-Za-z.:+−-])(?<![0-9],)([0-9]+):([0-9]+)[ \\t]*(?:/|每)[ \\t]*${km}`, 'giu'),
  ];
  return patterns.flatMap(pattern => [...value.matchAll(pattern)]).sort((a, b) => a.index - b.index);
}

export function parseRunPace(text, allowBare = false) {
  let value = String(text || '').normalize('NFKC').trim();
  const corrections = [...value.matchAll(/改成|改為|改为|更正為|更正为|換成|换成|changed?\s+to/giu)];
  if (corrections.length) {
    const last = corrections.at(-1);
    value = value.slice(last.index + last[0].length).trim();
  }
  const matches = runPaceMatches(value);
  if (matches.length > 1) return null;
  let pace = null;
  if (matches.length === 1) {
    const minutes = parseRunNumber(matches[0][1]);
    const seconds = matches[0][2] === undefined ? 0 : parseRunNumber(matches[0][2]);
    if (minutes === null || seconds === null || seconds < 0 || seconds >= 60) return null;
    pace = minutes + seconds / 60;
  } else if (allowBare) {
    const bare = /^(?:配速[ \t]*)?([0-9]+(?:[.][0-9]+)?|[零〇一二兩两三四五六七八九十點点半]+)[ \t]*(?:分鐘|分钟|分|mins?)?[。.!！]?$/iu.exec(value);
    if (bare) pace = parseRunNumber(bare[1]);
  }
  return pace !== null && pace > 0 && pace <= 30 ? pace : null;
}

export function runDistanceForDuration(durationMinutes, paceMinutesPerKm) {
  if (!Number.isFinite(durationMinutes) || !Number.isFinite(paceMinutesPerKm)
      || durationMinutes <= 0 || paceMinutesPerKm <= 0) return null;
  const distance = Math.round((durationMinutes / paceMinutesPerKm) * 100) / 100;
  return distance >= 0.5 && distance <= 21.1 ? distance : null;
}

export function resolveRunDistance(text, paceMinutesPerKm = null) {
  const distance = parseRunDistance(text);
  if (distance !== null) return distance;
  const duration = parseRunDuration(text);
  const hasPaceUnits = /(?:每|\/)[ \t]*(?:公里|千米|km)|配速/iu.test(String(text || '').normalize('NFKC'));
  const defaultOrKnownPace = hasPaceUnits
    ? DEFAULT_RUN_PACE_MIN_PER_KM
    : paceMinutesPerKm ?? DEFAULT_RUN_PACE_MIN_PER_KM;
  const pace = parseRunPace(text) ?? defaultOrKnownPace;
  return duration !== null && pace !== null ? runDistanceForDuration(duration, pace) : null;
}

export function isRunRouteRequest(text, continuing = false) {
  const value = String(text || '').trim();
  if (/(?:不要|不想|不用|取消|別|别).{0,8}(?:跑|路線|路线)|\b(?:cancel|don't|do not)\b/iu.test(value)) return false;
  const running = /跑|慢跑|\brun(?:ning)?\b|\bjog(?:ging)?\b/iu.test(value);
  if (running && /路線|路线|規劃|规划|沿路|沿途|\broute\b/iu.test(value)) return true;
  const hasTarget = parseRunDistance(value) !== null || parseRunDuration(value) !== null;
  const requested = /我想|我要|想要|幫我|帮我|請|请|規劃|规划|計畫|计划|跑到|跑去/iu.test(value);
  if (running && hasTarget && requested) return true;
  const followUp = /^(?:(?:改成|改為|改为|更正為|更正为|換成|换成|我想(?:要)?|我要|我打算|我就|我|那就|好|嗯|跑)[ \t]*[，,、]?[ \t]*)*(?:跑[ \t]*)?[\-+−0-9.零〇一二兩两三四五六七八九十百千點点半:： \t]+(?:公里|千米|km|分鐘|分钟|min(?:utes?)?)(?:[。.!！]|吧)?$/iu.test(value);
  return continuing && followUp;
}

export function isDirectRunPlanRequest(text, continuing = false) {
  return isRunRouteRequest(text, continuing)
    && (parseRunDistance(text) !== null || parseRunDuration(text) !== null);
}

let routeRevision = 0;
export function showRunRoute(route, isCurrent = () => true) {
  if (!isCurrent() || !route || route.error) return;
  const revision = ++routeRevision;
  window.dispatchEvent(new CustomEvent('fitness-data-agent-view', {detail: {view: 'outdoors'}}));
  window.dispatchEvent(new CustomEvent('fitness-domain-result', {
    detail: {view: 'outdoors', kind: 'plan_running_route', data: route},
  }));
  if (route.facilities) window.dispatchEvent(new CustomEvent('fitness-domain-result', {
    detail: {view: 'outdoors', kind: 'find_nearby_facilities', data: route.facilities, append: true},
  }));
  const map = document.getElementById('fitness-map-frame');
  const post = () => {
    if (revision !== routeRevision || !isCurrent()) return;
    try { map?.contentWindow?.postMessage({type: 'fitness-run-route', route}, window.location.origin); }
    catch { /* Retry after the frame becomes available. */ }
  };
  map?.addEventListener('load', post, {once: true});
  post();
  setTimeout(post, 300);
  setTimeout(post, 1000);
}

export function revealRunRoute() {
  if (!window.matchMedia('(max-width: 700px)').matches) return;
  // Wait for the route summary and appended facilities to finish laying out.
  window.requestAnimationFrame(() => {
    const panel = document.getElementById('fitness-panel');
    const map = document.getElementById('fitness-map-frame');
    if (!panel?.open || !map?.getClientRects().length) return;
    const heading = panel.querySelector('summary');
    panel.scrollTop += map.getBoundingClientRect().top - panel.getBoundingClientRect().top
      - (heading?.getBoundingClientRect().height || 0) - 8;
  });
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
  window.addEventListener('fitness-domain-result', (event) => {
    if (event.detail?.view === 'outdoors' && event.detail.kind === 'plan_running_route' && event.detail.data && !event.detail.error) {
      revealRunRoute();
    }
  });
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
      const routeContext = /** @type {Window & {fitnessRunRouteContext?: boolean}} */ (window).fitnessRunRouteContext;
      if (isRunRouteRequest(text) || (routeContext && isRunRouteRequest(text, true))) return;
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
