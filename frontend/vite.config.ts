/// <reference types="vitest/config" />
import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    port: 5173,
    // The API runs on :8000 in development (127.0.0.1, not localhost: on Windows "localhost" tries IPv6
    // first and each refused attempt costs time); same-origin /api avoids CORS and keeps cookies SameSite=Strict.
    proxy: { '/api': process.env.API_PROXY_TARGET ?? 'http://127.0.0.1:8000' },
  },
  build: {
    // The main chunk is ~170 kB gzip (React, router, TanStack Query, zod); charts load lazily with the dashboard.
    chunkSizeWarningLimit: 600,
  },
  test: {
    environment: 'jsdom',
    setupFiles: ['./src/test/setup.ts'],
    css: false,
  },
})
