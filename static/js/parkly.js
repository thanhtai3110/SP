function getCookie(name) {
  let cookieValue = null;
  if (document.cookie && document.cookie !== '') {
    const cookies = document.cookie.split(';');
    for (let i = 0; i < cookies.length; i++) {
      const cookie = cookies[i].trim();
      if (cookie.substring(0, name.length + 1) === (name + '=')) {
        cookieValue = decodeURIComponent(cookie.substring(name.length + 1));
        break;
      }
    }
  }
  return cookieValue;
}

async function apiFetch(url, options = {}) {
  const headers = {
    'Content-Type': 'application/json',
    'X-CSRFToken': getCookie('csrftoken') || '',
    ...(options.headers || {}),
  };
  const resp = await fetch(url, { ...options, headers, credentials: 'same-origin' });
  const text = await resp.text();
  let data = {};
  try {
    data = text ? JSON.parse(text) : {};
  } catch (e) {
    data = { detail: text };
  }
  if (!resp.ok) {
    const err = new Error(data.detail || `Lỗi (${resp.status})`);
    err.status = resp.status;
    err.data = data;
    throw err;
  }
  return data;
}

function formatVND(amount) {
  return new Intl.NumberFormat('vi-VN').format(Number(amount || 0)) + ' đ';
}

function formatDateTimeVN(isoStr) {
  if (!isoStr) return '-';
  return new Date(isoStr).toLocaleString('vi-VN', { timeZone: 'Asia/Ho_Chi_Minh' });
}

function showToast(msg, isError = false) {
  const el = document.getElementById('parkly-toast');
  if (!el) return;
  el.textContent = msg;
  el.className = `fixed bottom-5 right-5 z-50 px-5 py-3.5 rounded-2xl shadow-xl text-sm font-semibold text-white transition-all flex items-center gap-2 ${
    isError ? 'bg-rose-600' : 'bg-emerald-600'
  }`;
  el.classList.remove('hidden');
  clearTimeout(window.__parklyToastTimer);
  window.__parklyToastTimer = setTimeout(() => el.classList.add('hidden'), 4000);
}

function uiPrompt(title, placeholder = '', defaultValue = '') {
  return new Promise(resolve => {
    const modal = document.getElementById('parkly-dialog-modal');
    const titleEl = document.getElementById('pd-title');
    const msgEl = document.getElementById('pd-message');
    const inputEl = document.getElementById('pd-input');
    const okBtn = document.getElementById('pd-ok');
    const cancelBtn = document.getElementById('pd-cancel');

    titleEl.textContent = title;
    msgEl.classList.add('hidden');
    inputEl.classList.remove('hidden');
    inputEl.placeholder = placeholder;
    inputEl.value = defaultValue;
    modal.classList.remove('hidden');
    setTimeout(() => inputEl.focus(), 50);

    const cleanup = val => {
      modal.classList.add('hidden');
      okBtn.onclick = null;
      cancelBtn.onclick = null;
      inputEl.onkeydown = null;
      resolve(val);
    };
    okBtn.onclick = () => cleanup(inputEl.value.trim() || null);
    cancelBtn.onclick = () => cleanup(null);
    inputEl.onkeydown = e => {
      if (e.key === 'Enter') cleanup(inputEl.value.trim() || null);
      if (e.key === 'Escape') cleanup(null);
    };
  });
}

function uiConfirm(title, message) {
  return new Promise(resolve => {
    const modal = document.getElementById('parkly-dialog-modal');
    const titleEl = document.getElementById('pd-title');
    const msgEl = document.getElementById('pd-message');
    const inputEl = document.getElementById('pd-input');
    const okBtn = document.getElementById('pd-ok');
    const cancelBtn = document.getElementById('pd-cancel');

    titleEl.textContent = title;
    msgEl.textContent = message;
    msgEl.classList.remove('hidden');
    inputEl.classList.add('hidden');
    modal.classList.remove('hidden');

    const cleanup = val => {
      modal.classList.add('hidden');
      okBtn.onclick = null;
      cancelBtn.onclick = null;
      resolve(val);
    };
    okBtn.onclick = () => cleanup(true);
    cancelBtn.onclick = () => cleanup(false);
  });
}

async function logoutUser() {
  try {
    await apiFetch('/api/auth/logout/', { method: 'POST' });
    showToast('Đã đăng xuất thành công!');
    setTimeout(() => { window.location.href = '/'; }, 500);
  } catch (err) {
    showToast(err.message || 'Đăng xuất thất bại.', true);
  }
}
