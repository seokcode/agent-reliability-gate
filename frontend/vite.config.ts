import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'
import { VitePWA } from 'vite-plugin-pwa'

// PWA: 매니페스트 + 서비스 워커(Workbox generateSW).
//  - 앱 껍데기(HTML/JS/CSS/아이콘)는 precache -> 오프라인에서도 화면이 열린다.
//  - /data/*.json (비교 결과)은 NetworkFirst -> 네트워크가 되면 최신, 안 되면 마지막으로 받은 결과.
// 개발 서버(npm run dev)에서는 서비스 워커를 끈다. PWA 확인은 `npm run build && npm run preview` 로 한다.
export default defineConfig({
  plugins: [
    react(),
    VitePWA({
      registerType: 'prompt', // 새 버전이 있으면 화면에서 알리고 사용자가 새로고침한다
      includeAssets: ['favicon.svg', 'apple-touch-icon.png'],
      manifest: {
        name: 'ARG · Agent Reliability Gate',
        short_name: 'ARG',
        description: '모델·프롬프트를 바꾸기 전/후(base/head)의 품질·비용·지연 변화를 보여 주는 비교 화면 (report-only)',
        lang: 'ko',
        start_url: '/',
        scope: '/',
        display: 'standalone',
        background_color: '#182238',
        theme_color: '#182238',
        icons: [
          { src: 'pwa-192.png', sizes: '192x192', type: 'image/png' },
          { src: 'pwa-512.png', sizes: '512x512', type: 'image/png' },
          { src: 'pwa-maskable-512.png', sizes: '512x512', type: 'image/png', purpose: 'maskable' },
        ],
      },
      workbox: {
        globPatterns: ['**/*.{js,css,html,svg,png,webmanifest}'],
        navigateFallback: '/index.html',
        navigateFallbackDenylist: [/^\/v1\//, /^\/metrics/, /^\/healthz/, /^\/readyz/], // API 경로는 서비스 워커가 가로채지 않는다
        runtimeCaching: [
          {
            urlPattern: ({ url }) => url.pathname.startsWith('/data/'),
            handler: 'NetworkFirst',
            options: {
              cacheName: 'arg-data',
              networkTimeoutSeconds: 3,
              expiration: { maxEntries: 50, maxAgeSeconds: 60 * 60 * 24 * 30 },
              cacheableResponse: { statuses: [200] },
            },
          },
        ],
      },
      devOptions: { enabled: false },
    }),
  ],
  test: {
    environment: 'jsdom',
    globals: true,
    setupFiles: ['./src/test-setup.ts'],
  },
})
