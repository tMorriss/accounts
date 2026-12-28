import { ApiError, apiRequest, rateLimitMessage } from './api.js';

const form = document.querySelector('#add-passkey');
const fields = document.querySelector('#add-fields');
const displayName = document.querySelector('#display-name');
const list = document.querySelector('#passkey-list');
const rowTemplate = document.querySelector('#passkey-row');
const operationStatus = document.querySelector('#operation-status');
const listStatus = document.querySelector('#list-status');
const retryButton = document.querySelector('#retry-list');
const deleteDialog = document.querySelector('#delete-dialog');
const deleteDialogName = document.querySelector('#delete-dialog-name');
const dateFormat = new Intl.DateTimeFormat('ja-JP', { dateStyle: 'medium', timeStyle: 'short' });
let pendingDeletion = null;

function renderCredential(credential) {
  const row = rowTemplate.content.firstElementChild.cloneNode(true);
  const name = credential.display_name ?? '名前なし';
  row.querySelector('.passkey-name').textContent = name;
  row.querySelector('.authenticator-name').textContent = credential.authenticator_name ?? '不明な認証器';
  if (credential.authenticator_icon_dark?.startsWith('data:image/svg+xml;base64,')) {
    const icon = row.querySelector('.passkey-authenticator img');
    icon.src = credential.authenticator_icon_dark;
    icon.hidden = false;
  }
  row.querySelector('.created-at').textContent = dateFormat.format(credential.created_at * 1000);
  row.querySelector('.last-used-at').textContent = credential.last_used_at === null
    ? '未使用'
    : dateFormat.format(credential.last_used_at * 1000);
  const deleteButton = row.querySelector('button');
  deleteButton.setAttribute('aria-label', `${name}を削除`);
  deleteButton.addEventListener('click', () => {
    if (pendingDeletion !== null) {
      return;
    }
    pendingDeletion = credential.credential_id;
    deleteDialogName.textContent = name;
    deleteDialog.returnValue = '';
    deleteDialog.showModal();
  });
  return row;
}

async function loadCredentials() {
  list.replaceChildren();
  retryButton.hidden = true;
  listStatus.textContent = 'パスキーを読み込んでいます。';
  try {
    const response = await apiRequest('/api/credentials');
    const credentials = await response.json();
    list.replaceChildren(...credentials.map(renderCredential));
    listStatus.textContent = credentials.length === 0 ? '登録済みのパスキーはありません。' : '';
  } catch (error) {
    if (error.status === 401) {
      throw error;
    }
    listStatus.textContent = 'パスキーの一覧を取得できませんでした。';
    retryButton.hidden = false;
  }
}

async function addCredential() {
  const name = displayName.value;
  if (name !== '' && (!name.trim() || [...name].length > 100)) {
    operationStatus.textContent = '表示名は空白以外を含む100文字以内で入力してください。';
    return;
  }

  try {
    const options = await apiRequest('/api/credentials/options', 'POST');
    const { challenge_id, public_key } = await options.json();
    const publicKey = PublicKeyCredential.parseCreationOptionsFromJSON(public_key);
    const credential = await navigator.credentials.create({ publicKey });
    await apiRequest('/api/credentials/verify', 'POST', {
      challenge_id,
      attestation: credential.toJSON(),
      display_name: name || null,
    });
  } catch (error) {
    if (error.status === 401) {
      throw error;
    }
    operationStatus.textContent = error.status === 429
      ? rateLimitMessage
      : 'パスキーを登録できませんでした。もう一度お試しください。';
    return;
  }

  form.reset();
  operationStatus.textContent = 'パスキーを登録しました。';
  await loadCredentials();
}

async function deleteCredential(id) {
  try {
    await apiRequest(`/api/credentials/${encodeURIComponent(id)}`, 'DELETE');
  } catch (error) {
    if (error.status === 401) {
      throw error;
    }
    if (error.status === 409) {
      operationStatus.textContent = '最後のパスキーは削除できません。先に別のパスキーを登録してください。紛失時は管理CLIで復旧できます。';
    } else {
      operationStatus.textContent = 'パスキーを削除できませんでした。';
    }
    if (error.status === 404 || error.status === 409) {
      await loadCredentials();
    }
    return;
  }

  operationStatus.textContent = 'パスキーを削除しました。';
  await loadCredentials();
}

function setBusy(busy) {
  fields.disabled = busy;
  retryButton.disabled = busy;
  for (const button of list.querySelectorAll('button')) {
    button.disabled = busy;
  }
}

async function run(operation) {
  setBusy(true);
  operationStatus.textContent = '';
  try {
    await operation();
  } catch (error) {
    if (error instanceof ApiError && error.status === 401) {
      location.replace('/login');
      return;
    }
    throw error;
  }
  setBusy(false);
}

form.addEventListener('submit', (event) => {
  event.preventDefault();
  void run(addCredential);
});
deleteDialog.addEventListener('close', () => {
  const id = pendingDeletion;
  pendingDeletion = null;
  if (id !== null && deleteDialog.returnValue === 'delete') {
    void run(() => deleteCredential(id));
  }
});
retryButton.addEventListener('click', () => void run(loadCredentials));
void run(loadCredentials);
