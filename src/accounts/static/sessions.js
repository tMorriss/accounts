import { apiRequest } from './api.js';

const controls = document.querySelector('#session-controls');
const list = document.querySelector('#session-list');
const rowTemplate = document.querySelector('#session-row');
const operationStatus = document.querySelector('#operation-status');
const listStatus = document.querySelector('#list-status');
const retryButton = document.querySelector('#retry-list');
const dialog = document.querySelector('#revoke-dialog');
const dialogTitle = document.querySelector('#revoke-title');
const dialogDescription = document.querySelector('#revoke-description');
const dateFormat = new Intl.DateTimeFormat('ja-JP', {
  dateStyle: 'medium',
  timeStyle: 'medium',
  timeZone: 'UTC',
});
let pendingRevocation = null;
let expirationTimer;
let serverClockOffset = 0;

function confirmRevocation(operation, title, description) {
  pendingRevocation = operation;
  dialogTitle.textContent = title;
  dialogDescription.textContent = description;
  dialog.returnValue = '';
  dialog.showModal();
}

function renderSession(session) {
  const row = rowTemplate.content.firstElementChild.cloneNode(true);
  for (const [selector, timestamp] of [
    ['.created-at', session.created_at],
    ['.expires-at', session.expires_at],
  ]) {
    const time = row.querySelector(selector);
    const date = new Date(timestamp * 1000);
    time.dateTime = date.toISOString();
    time.textContent = dateFormat.format(date);
  }
  for (const field of row.querySelectorAll('[data-field]')) {
    field.textContent = session[field.dataset.field]?.trim() ? session[field.dataset.field] : '未取得';
  }
  row.querySelector('button').addEventListener('click', () => {
    confirmRevocation(
      () => revokeSession(session.session_handle),
      'このセッションを失効しますか？',
      `発行日時は ${dateFormat.format(session.created_at * 1000)}（UTC）です。このブラウザーのセッションを失効するとログイン画面に戻ります。`,
    );
  });
  return row;
}

function removeExpiredRows() {
  clearTimeout(expirationTimer);
  if (!list.childElementCount) {
    return;
  }

  const now = Date.now() + serverClockOffset;
  let nextExpiration = Infinity;
  for (const row of [...list.children]) {
    const expiresAt = Date.parse(row.querySelector('.expires-at').dateTime);
    if (expiresAt <= now) {
      row.remove();
    } else {
      nextExpiration = Math.min(nextExpiration, expiresAt);
    }
  }

  if (list.childElementCount) {
    expirationTimer = setTimeout(removeExpiredRows, Math.min(nextExpiration - now, 2_147_483_647));
  } else {
    listStatus.textContent = '有効なセッションはありません。';
  }
}

async function loadSessions() {
  clearTimeout(expirationTimer);
  list.replaceChildren();
  retryButton.hidden = true;
  listStatus.textContent = 'セッションを読み込んでいます。';
  try {
    const response = await apiRequest('/api/sessions');
    const responseTime = Date.parse(response.headers.get('Date'));
    serverClockOffset = Number.isNaN(responseTime) ? 0 : responseTime - Date.now();
    const sessions = await response.json();
    list.replaceChildren(...sessions.map(renderSession));
    listStatus.textContent = sessions.length ? '' : '有効なセッションはありません。';
    removeExpiredRows();
  } catch (error) {
    if (error.status === 401) {
      throw error;
    }
    listStatus.textContent = 'セッションの一覧を取得できませんでした。';
    retryButton.hidden = false;
  }
}

async function revokeSession(handle) {
  try {
    await apiRequest(`/api/sessions/${encodeURIComponent(handle)}`, 'DELETE');
    operationStatus.textContent = 'セッションを失効しました。';
  } catch (error) {
    if (error.status !== 404) {
      throw error;
    }
    operationStatus.textContent = '対象のセッションは見つかりませんでした。';
  }
  await loadSessions();
}

async function signOut(path, method) {
  await apiRequest(path, method);
  location.replace('/login');
}

async function run(operation, errorMessage) {
  controls.disabled = true;
  operationStatus.textContent = '';
  try {
    await operation();
  } catch (error) {
    if (error.status === 401) {
      location.replace('/login');
      return;
    }
    operationStatus.textContent = errorMessage;
  }
  controls.disabled = false;
}

document.querySelector('#logout').addEventListener('click', () => {
  void run(() => signOut('/api/logout', 'POST'), 'ログアウトできませんでした。');
});
document.querySelector('#revoke-all').addEventListener('click', () => {
  confirmRevocation(
    () => signOut('/api/sessions', 'DELETE'),
    'すべてのセッションを失効しますか？',
    'このブラウザーを含むすべての端末からログアウトします。',
  );
});
dialog.addEventListener('close', () => {
  const operation = pendingRevocation;
  pendingRevocation = null;
  if (dialog.returnValue === 'revoke') {
    void run(operation, 'セッションを失効できませんでした。');
  }
});
retryButton.addEventListener('click', () => void run(loadSessions));
document.addEventListener('visibilitychange', removeExpiredRows);
window.addEventListener('pageshow', (event) => {
  if (event.persisted) {
    void run(loadSessions);
  }
});
void run(loadSessions);
