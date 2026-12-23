export class ApiError extends Error {
  constructor(status) {
    super(`HTTP ${status}`);
    this.status = status;
  }
}

export const rateLimitMessage = '時間を置いてから、もう一度お試しください。';

export async function apiRequest(path, method = 'GET', body) {
  const options = { method, mode: 'same-origin', credentials: 'same-origin', redirect: 'error' };
  if (body !== undefined) {
    options.headers = { 'Content-Type': 'application/json' };
    options.body = JSON.stringify(body);
  }

  const response = await fetch(path, options);
  if (!response.ok) {
    throw new ApiError(response.status);
  }
  return response;
}
