import './assets/main.css'
import './assets/auth-theme.css'

import { createApp } from 'vue'
import App from './App.vue'
import router from './router'
import { initTheme } from './theme'
import { initLocale } from './i18n'

initTheme()
initLocale()

// reload หน้าเองเมื่อ service worker ตัวใหม่เข้ามาคุมหน้า
// sw.js มี skipWaiting() กับ clientsClaim() อยู่แล้ว แต่ถ้าไม่ reload แท็บที่เปิดค้างไว้จะยังรัน JS ตัวเก่า
// ไฟล์ไม่ตรงกับที่ build ใหม่ หน้าเลยค้างหรือข้อมูลไม่ขึ้น ใส่ไว้จะได้ไม่ต้องเข้า DevTools ไป unregister เองทุกครั้ง
if ('serviceWorker' in navigator) {
  navigator.serviceWorker.addEventListener('controllerchange', () => {
    window.location.reload()
  })
}

const app = createApp(App)

app.use(router)

app.mount('#app')
