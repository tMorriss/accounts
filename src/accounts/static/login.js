import { apiRequest, rateLimitMessage } from './api.js';

const loginButton = document.querySelector('#login');
const status = document.querySelector('#login-status');

loginButton.addEventListener('click', async () => {
  loginButton.disabled = true;
  status.textContent = '';
  try {
    const options = await apiRequest('/api/authentication/options', 'POST');
    const { challenge_id, public_key } = await options.json();
    const publicKey = PublicKeyCredential.parseRequestOptionsFromJSON(public_key);
    const credential = await navigator.credentials.get({ publicKey });
    await apiRequest('/api/authentication/verify', 'POST', {
      challenge_id,
      assertion: credential.toJSON(),
    });
    location.replace('/');
  } catch (error) {
    status.textContent = error.status === 429
      ? rateLimitMessage
      : 'ログインできませんでした。もう一度お試しください。';
    loginButton.disabled = false;
  }
});

loginButton.disabled = false;
