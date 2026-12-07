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
  const icon = isError
    ? '<span style="display:inline-flex;align-items:center;justify-content:center;width:28px;height:28px;border-radius:999px;background:rgba(255,255,255,0.22);font-weight:800;flex-shrink:0;">✕</span>'
    : '<span style="display:inline-flex;align-items:center;justify-content:center;width:28px;height:28px;border-radius:999px;background:rgba(255,255,255,0.22);font-weight:800;flex-shrink:0;">✓</span>';
  el.innerHTML = `${icon}<span>${String(msg).replace(/</g, '&lt;')}</span>`;
  el.style.cssText = `
    position: fixed;
    top: 50%;
    left: 50%;
    transform: translate(-50%, -50%);
    z-index: 9999;
    max-width: 440px;
    width: 90vw;
    padding: 16px 24px;
    border-radius: 18px;
    color: #ffffff;
    font-weight: 700;
    font-size: 16px;
    display: flex;
    align-items: center;
    justify-content: center;
    gap: 12px;
    text-align: center;
    cursor: pointer;
    box-shadow: 0 25px 50px -12px rgba(0, 0, 0, 0.38);
    background: ${isError ? '#e11d48' : '#059669'};
    border: 3px solid ${isError ? '#fda4af' : '#6ee7b7'};
  `;
  el.classList.remove('hidden');
  el.onclick = () => { el.style.display = 'none'; el.classList.add('hidden'); };
  clearTimeout(window.__parklyToastTimer);
  window.__parklyToastTimer = setTimeout(() => {
    el.style.display = 'none';
    el.classList.add('hidden');
  }, 3200);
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

function validateStrongPassword(pw) {
  if (!pw || pw.length < 8) return 'Mật khẩu phải có từ 8 ký tự trở lên.';
  if (!/[A-Z]/.test(pw)) return 'Mật khẩu phải có ít nhất 1 chữ cái in hoa (A–Z).';
  if (!/[a-z]/.test(pw)) return 'Mật khẩu phải có ít nhất 1 chữ cái in thường (a–z).';
  if (!/[0-9]/.test(pw)) return 'Mật khẩu phải có ít nhất 1 chữ số (0–9).';
  if (!/[!@#$%^&*()_\-+=]/.test(pw)) return 'Mật khẩu phải có ít nhất 1 ký tự đặc biệt (! @ # $ % ^ & * ( ) _ - + =).';
  return null;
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
