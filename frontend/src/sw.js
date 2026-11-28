// service worker ที่เขียนเอง (โหมด injectManifest ดู vite.config.js) แทน generateSW เดิม
// ต้องเขียนเองเพราะ generateSW ไม่ให้เพิ่ม event listener (push/notificationclick)
// อะไรที่ workbox: {...} เคยทำให้ใน generateSW ต้องมาเขียนเองที่นี่ทั้งหมด

import { precacheAndRoute, createHandlerBoundToURL } from 'workbox-precaching'
import { registerRoute, NavigationRoute } from 'workbox-routing'
import { CacheFirst } from 'workbox-strategies'
import { ExpirationPlugin } from 'workbox-expiration'
import { CacheableResponsePlugin } from 'workbox-cacheable-response'
import { clientsClaim } from 'workbox-core'

// generateSW เดิมให้ registerType: 'autoUpdate' (เปิดใช้ service worker ตัวใหม่ทันที) มาเอง
// ตอนนี้ต้องสั่งเองสองบรรทัดนี้
self.skipWaiting()
clientsClaim()

// vite-plugin-pwa จะแทนที่ self.__WB_MANIFEST ด้วยรายการไฟล์ precache ตอน build
precacheAndRoute(self.__WB_MANIFEST)

// /api/* ต้องได้ข้อมูลสดเสมอ ไม่ cache ปล่อยให้ไปที่ network ทุกครั้ง
// service worker ดูแลแค่ไฟล์ static (JS/CSS/HTML) (เดิมคือ navigateFallbackDenylist)
registerRoute(
  new NavigationRoute(createHandlerBoundToURL('/index.html'), {
    denylist: [/^\/api\//],
  })
)

// tile แผนที่จาก OpenStreetMap ไม่ค่อยเปลี่ยน cache นานได้ ต่างจาก /api/* ข้างบน
// ช่วยลด request ซ้ำและใช้แบบ offline ได้บางส่วน
registerRoute(
  /^https:\/\/[abc]\.tile\.openstreetmap\.org\/.*/i,
  new CacheFirst({
    cacheName: 'osm-tiles-cache',
    plugins: [
      new ExpirationPlugin({ maxEntries: 200, maxAgeSeconds: 30 * 24 * 60 * 60 }),
      new CacheableResponsePlugin({ statuses: [0, 200] }),
    ],
  })
)

// ===== Web Push =====
// payload มาจาก send_push() ใน app.py เป็น JSON {title, body, tag, url}
// ข้อความตรงกับ builder ใน frontend/src/notifications.js
self.addEventListener('push', (event) => {
  const data = event.data ? event.data.json() : {}
  event.waitUntil(
    self.registration.showNotification(data.title || 'พยากรณ์ PM2.5', {
      body: data.body || '',
      icon: '/pwa-192x192.png',
      badge: '/pwa-192x192.png',
      tag: data.tag, // ชื่อเงื่อนไข (threshold/transition/imminent/trend/silence) กันแจ้งเตือนซ้อนถ้าเผลอส่งซ้ำ
      // tag เดียวกันจะทับอันเก่า แต่ถ้าไม่ใส่ renotify และอันเก่ายังค้างในศูนย์แจ้งเตือน มันจะแทนที่เงียบๆ ไม่มีเสียงไม่เด้ง
      // เช่น "ดี->ปานกลาง" ยังค้างอยู่ แล้วแย่ลงอีกขั้น ผู้ใช้จะไม่รู้ตัว
      // renotify ใช้ได้เฉพาะตอนมี tag (ไม่งั้น showNotification จะ throw) เลยใส่เฉพาะตอนมี tag
      ...(data.tag ? { renotify: true } : {}),
      data: { url: data.url || '/notifications' },
    })
  )
})

// กดแจ้งเตือนแล้วไปที่แท็บที่เปิดอยู่ถ้ามี ไม่งั้นเปิดแท็บใหม่ไปที่หน้า /notifications
self.addEventListener('notificationclick', (event) => {
  event.notification.close()
  const url = event.notification.data?.url || '/notifications'
  event.waitUntil(
    self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then((clientList) => {
      for (const client of clientList) {
        if (client.url.includes(self.location.origin) && 'focus' in client) {
          return client.navigate(url).then(() => client.focus())
        }
      }
      return self.clients.openWindow(url)
    })
  )
})
