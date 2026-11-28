import { fileURLToPath, URL } from 'node:url'

import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import { VitePWA } from 'vite-plugin-pwa'

// https://vite.dev/config/
export default defineConfig({
  plugins: [
    vue(),
    VitePWA({
      // ใช้ injectManifest แทน generateSW เดิม เพราะต้องมี service worker ของเราเอง (src/sw.js)
      // ที่รับ event push/notificationclick ได้ ซึ่ง generateSW ไม่ให้เขียนเอง
      // (ลอง dry-run แล้ว รายการ precache ออกมาเหมือนเดิมทุกไฟล์)
      strategies: 'injectManifest',
      srcDir: 'src',
      filename: 'sw.js',
      injectManifest: {
        // ไฟล์ใหญ่ (เช่น JSON ขอบเขตจังหวัดอีสาน) เกินค่าเริ่มต้น 2MB ของ injectManifest
        // ถ้าไม่ขยายไว้ build จะพังแบบไม่บอก
        maximumFileSizeToCacheInBytes: 5 * 1024 * 1024,
      },
      registerType: 'autoUpdate',
      includeAssets: ['favicon.ico'],
      manifest: {
        name: 'DustCast24 - พยากรณ์ PM2.5 ภาคอีสาน',
        short_name: 'DustCast24',
        description: 'พยากรณ์ PM2.5 ล่วงหน้า 24 ชั่วโมง 20 จังหวัดภาคอีสาน ด้วย Dynamic Routing (LightGBM/XGBoost)',
        lang: 'th',
        start_url: '/',
        display: 'standalone',
        background_color: '#c9d9e6',
        theme_color: '#6b7f96',
        icons: [
          { src: 'pwa-192x192.png', sizes: '192x192', type: 'image/png' },
          { src: 'pwa-512x512.png', sizes: '512x512', type: 'image/png' },
          { src: 'pwa-512x512.png', sizes: '512x512', type: 'image/png', purpose: 'maskable' },
        ],
      },
      // ไม่มี key `workbox` แล้ว (ใช้ได้กับ generateSW อย่างเดียว) การ cache tile ของ OSM
      // และการไม่ทำ navigateFallback กับ /api ที่เคยอยู่ตรงนี้ ย้ายไปเขียนเองใน src/sw.js
      // เคยเปิด devOptions.enabled ไว้ทดสอบ sw.js ผ่าน `npm run dev` แต่ไม่เคยได้ใช้
      // เพราะทดสอบ Web Push ผ่าน `npm run build` แล้วให้ Flask เสิร์ฟทั้งหมด พอเปิดไว้กลับทำให้
      // ServiceWorker registration พังในโหมด dev เลยเอาออก
    }),
  ],
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url)),
    },
  },
  server: {
    proxy: {
      '/api': 'http://localhost:5000',
    },
  },
})
