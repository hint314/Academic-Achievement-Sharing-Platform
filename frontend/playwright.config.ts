import { defineConfig } from '@playwright/test'

export default defineConfig({
  testDir: './tests',
  reporter: process.env.PLAYWRIGHT_JUNIT_OUTPUT_FILE ? [['list'], ['junit']] : 'list',
  workers: 1,
  use: { baseURL: process.env.AASP_E2E_BASE_URL || 'http://127.0.0.1:5173', channel: process.env.AASP_BROWSER || 'msedge', headless: true },
})
