(() => {
  const form = document.getElementById('avatar-access-form');
  const panel = document.getElementById('avatar-access');
  const status = document.getElementById('avatar-access-status');
  const clear = document.getElementById('avatar-access-clear');
  panel.addEventListener('pointerdown', event => event.stopPropagation());
  window.avatarAccessReady = fetch('/auth/status', {cache: 'no-store'})
    .then(response => response.ok ? response.json() : {authenticated: false})
    .then(data => {
      const enabled = data.authenticated === true;
      document.body.classList.toggle('avatar-locked', !enabled);
      status.textContent = enabled ? '人像即時互動已啟用。' : '請登入以啟用人像互動。';
      clear.hidden = !enabled;
      return enabled;
    }).catch(() => { status.textContent = '無法確認人像互動狀態。'; return false; });
  form.addEventListener('submit', event => { event.preventDefault(); location.href = '/login'; });
  clear.addEventListener('click', async () => {
    try {
      const response = await fetch('/auth/logout', {method: 'POST'});
      if (response.ok) location.reload();
      else status.textContent = '無法停用，請稍後重試。';
    } catch { status.textContent = '連線失敗，請稍後再試。'; }
  });
})();
