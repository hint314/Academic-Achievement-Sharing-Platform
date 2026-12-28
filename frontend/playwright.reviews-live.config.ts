import { defineConfig } from '@playwright/test'

export default defineConfig({
  testDir: './review-live',
  reporter: process.env.PLAYWRIGHT_JUNIT_OUTPUT_FILE ? [['list'], ['junit']] : 'list',
  workers: 1, retries: 0, timeout: 60000,
  outputDir: 'test-results/review-live-run',
  use: { baseURL: 'http://127.0.0.1:5198', channel: process.env.AASP_BROWSER || 'msedge' },
  webServer: {
    command: 'node node_modules/vite/bin/vite.js --host 127.0.0.1 --port 5198 --strictPort',
    env: { AASP_API_TARGET: 'http://127.0.0.1:8198' }, port: 5198, reuseExistingServer: false,
  },
})
