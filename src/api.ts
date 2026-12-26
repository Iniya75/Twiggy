import axios from 'axios';

export const api = axios.create();

api.interceptors.request.use(config => {
  const token = localStorage.getItem('tg_token');
  if (token) config.headers.Authorization = `Bearer ${token}`;
  return config;
});

api.interceptors.response.use(response => response, error => {
  const url = error.config?.url || '';
  const token = localStorage.getItem('tg_token');
  if (
    error.response?.status === 401 &&
    !url.includes('/api/auth/login') &&
    !url.includes('/api/auth/signup') &&
    (!token || error.config?.headers?.Authorization === `Bearer ${token}`)
  ) {
    localStorage.removeItem('tg_token');
    localStorage.removeItem('tg_user');
    window.dispatchEvent(new Event('tg:auth-expired'));
  }
  return Promise.reject(error);
});
