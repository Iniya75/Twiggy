import { defineConfig, devices } from '@playwright/test';
const externalBaseURL = process.env.PLAYWRIGHT_BASE_URL;
export default defineConfig({
  testDir: './e2e',
  timeout: 60_000,
  use: { baseURL: externalBaseURL || 'http://127.0.0.1:5176', trace: 'retain-on-failure', screenshot: 'only-on-failure', ...(process.env.PLAYWRIGHT_BROWSER_EXECUTABLE ? { launchOptions: { executablePath: process.env.PLAYWRIGHT_BROWSER_EXECUTABLE } } : {}) },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
  webServer: externalBaseURL ? undefined : [
    { command: 'python -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8022', url: 'http://127.0.0.1:8022/health', reuseExistingServer: false, timeout: 30_000, env: { PYTHONPATH: 'backend', MYSQL_HOST: '', ORDER_SIMULATOR_ENABLED: 'false' } },
    { command: 'npm run dev -- --host 127.0.0.1 --port 5176 --strictPort', url: 'http://127.0.0.1:5176', reuseExistingServer: false, timeout: 30_000, env: { BACKEND_PROXY_TARGET: 'http://127.0.0.1:8022' } },
  ],
});
