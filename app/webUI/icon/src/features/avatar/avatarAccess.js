(() => {
  const panel = document.getElementById('avatar-access');
  const status = document.getElementById('avatar-access-status');
  const change = document.getElementById('avatar-access-change');
  const dialog = document.getElementById('avatar-email-dialog');
  const form = document.getElementById('avatar-email-form');
  const emailInput = document.getElementById('avatar-email-input');
  const result = document.getElementById('avatar-email-result');
  const skip = document.getElementById('avatar-email-skip');
  panel.addEventListener('pointerdown', event => event.stopPropagation());
  let settleInitial;
  window.avatarAccessReady = new Promise(resolve => { settleInitial = resolve; });

  async function checkWhitelist(email) {
    result.textContent = '正在確認白名單…';
    form.querySelectorAll('button').forEach(button => { button.disabled = true; });
    let allowed = false;
    let demoAllowed = false;
    try {
      const response = await fetch('/auth/avatar-status', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        cache: 'no-store',
        body: JSON.stringify({email}),
      });
      const data = response.ok ? await response.json() : {};
      allowed = data.avatarAllowed === true;
      demoAllowed = data.demoAllowed === true;
      result.textContent = allowed ? 'email 在白名單內，人像互動已啟用。' : '不在白名單內；可繼續語音回覆，但不啟用人像。';
    } catch {
      result.textContent = '目前無法確認白名單；可繼續語音回覆，人像維持停用。';
    } finally {
      emailInput.value = '';
      form.querySelectorAll('button').forEach(button => { button.disabled = false; });
      status.textContent = allowed ? '人像即時互動已啟用。' : '白名單未確認；語音回覆仍可使用。';
      status.textContent += demoAllowed ? ' 飲食／營養 DEMO 已啟用（共用資料）。' : ' 飲食／營養 DEMO 未啟用。';
      document.body.classList.toggle('avatar-locked', !allowed);
      dialog.close();
      window.avatarAccessReady = Promise.resolve(allowed);
      settleInitial?.(allowed);
      settleInitial = null;
      window.dispatchEvent(new CustomEvent('avatar-access-changed', {detail: {avatarAllowed: allowed, demoAllowed}}));
    }
  }

  form.addEventListener('submit', event => {
    event.preventDefault();
    void checkWhitelist(emailInput.value.trim().toLowerCase());
  });
  skip.addEventListener('click', () => { void checkWhitelist(''); });
  change.addEventListener('click', () => {
    result.textContent = '';
    if (!dialog.open) dialog.showModal();
    emailInput.focus();
  });
  dialog.addEventListener('cancel', event => {
    event.preventDefault();
    void checkWhitelist('');
  });
  dialog.showModal();
})();
