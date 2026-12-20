(() => {
  const form = document.getElementById('avatar-access-form');
  const panel = document.getElementById('avatar-access');
  const email = document.getElementById('avatar-access-email');
  const status = document.getElementById('avatar-access-status');
  const clear = document.getElementById('avatar-access-clear');
  panel.addEventListener('pointerdown', event => event.stopPropagation());
  window.avatarAccessReady = fetch('/auth/status', {cache: 'no-store'})
    .then(response => response.ok ? response.json() : {authenticated: false})
    .then(data => {
      const enabled = data.authenticated === true;
      document.body.classList.toggle('avatar-locked', !enabled);
      status.textContent = enabled ? '人像即時互動已啟用。' : '輸入白名單 Gmail 後啟用人像互動。';
      clear.hidden = !enabled;
      return enabled;
    }).catch(() => { status.textContent = '無法確認人像互動狀態。'; return false; });
  form.addEventListener('submit', async event => {
    event.preventDefault();
    status.textContent = '正在確認 Gmail…';
    try {
      const response = await fetch('/auth/login', {method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({email: email.value})});
      if (!response.ok) {
        status.textContent = response.status === 403 ? '此 Gmail 不在白名單中。' : '無法啟用，請檢查白名單設定。';
        return;
      }
      const check = await fetch('/auth/status', {cache: 'no-store'});
      if (!check.ok || !(await check.json()).authenticated) {
        status.textContent = '瀏覽器未保存授權，請檢查 cookie 設定。'; return;
      }
      location.reload();
    } catch { status.textContent = '連線失敗，請稍後再試。'; }
  });
  clear.addEventListener('click', async () => {
    try {
      const response = await fetch('/auth/logout', {method: 'POST'});
      if (response.ok) location.reload();
      else status.textContent = '無法停用，請稍後重試。';
    } catch { status.textContent = '連線失敗，請稍後再試。'; }
  });
})();
