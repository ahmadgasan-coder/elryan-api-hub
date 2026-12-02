import { defineConfig } from '@playwright/test'

export default defineConfig({
  testDir: './tests',
  workers: 1,
  use: {
    baseURL: process.env.ENDPOINTS_URL ?? 'http://127.0.0.1:8095',
    actionTimeout: 7000,
    trace: 'retain-on-failure',
  },
})
