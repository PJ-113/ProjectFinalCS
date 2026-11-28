import { onMounted, ref, toValue } from 'vue'
import { subscribeToPush, unsubscribeFromPush, getExistingPushSubscription } from './notifications'
import { t } from './i18n'

// สถานะ Web Push ใช้ร่วมกันระหว่าง PushPrompt.vue (การ์ดในหน้าแจ้งเตือน) กับสวิตช์ในหน้าตั้งค่า (SettingsView.vue)
// รวมไว้ที่เดียวจะได้ไม่ต้องเขียนเช็ค iOS/permission/subscription ซ้ำสองที่
// status: 'checking' | 'unsupported' | 'denied' | 'ios-not-installed' | 'subscribable' | 'subscribed'
// pushedProvince: จังหวัดที่ subscription ของเครื่องนี้ตั้งไว้จริงในตาราง push_subscriptions (ถามจาก /api/push/status)
// ไม่ใช่จังหวัดที่กำลังดูอยู่ เพราะ push ไม่ได้เปลี่ยนตามจังหวัดที่ดู

async function fetchServerProvince(endpoint) {
  const res = await fetch('/api/push/status', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ endpoint }),
  })
  if (!res.ok) throw new Error(`Server error (${res.status})`)
  return res.json() // { subscribed, province }
}

function isStandalone() {
  // iOS Safari ต้องติดตั้งเป็นแอปก่อนถึงจะรับ push ได้ (เช็คแบบเดียวกับ InstallPrompt.vue)
  return window.matchMedia('(display-mode: standalone)').matches || window.navigator.standalone === true
}

function isIOS() {
  return /iphone|ipad|ipod/i.test(navigator.userAgent)
}

export function usePushStatus(province) {
  const status = ref('checking')
  const busy = ref(false)
  const errorMsg = ref('')
  const pushedProvince = ref(null)

  async function refreshStatus() {
    // เช็คว่าเป็น iOS ที่ยังไม่ติดตั้งก่อนเช็คว่ามี API ไหม เพราะ iOS Safari ที่ไม่ได้เปิดจากไอคอนหน้าจอโฮม
    // จะไม่มี Notification/PushManager ใน window เลย ถ้าเช็ค unsupported ก่อนจะไม่ได้บอกให้ติดตั้งแอปก่อน
    if (isIOS() && !isStandalone()) {
      status.value = 'ios-not-installed'
      return
    }
    if (!('Notification' in window) || !('serviceWorker' in navigator) || !('PushManager' in window)) {
      status.value = 'unsupported'
      return
    }
    if (Notification.permission === 'denied') {
      status.value = 'denied'
      return
    }
    const existing = await getExistingPushSubscription().catch(() => null)
    if (!existing) {
      pushedProvince.value = null
      status.value = 'subscribable'
      return
    }
    try {
      const server = await fetchServerProvince(existing.endpoint)
      // เบราว์เซอร์ยังมี subscription แต่ server ไม่มีแถวแล้ว (เช่นถูกลบตอนส่งแล้วได้ 404/410)
      // ถือว่ายังไม่ได้เปิด กดเปิดใหม่จะสร้างแถวกลับมาเอง
      pushedProvince.value = server.subscribed ? server.province : null
      status.value = server.subscribed ? 'subscribed' : 'subscribable'
    } catch {
      // ถาม server ไม่ได้ (offline ฯลฯ) ยังถือว่าเปิดอยู่ตามเบราว์เซอร์ แค่ไม่รู้ว่าจังหวัดไหน
      pushedProvince.value = null
      status.value = 'subscribed'
    }
  }

  async function enable() {
    errorMsg.value = ''
    busy.value = true
    try {
      const permission = await Notification.requestPermission()
      if (permission !== 'granted') {
        status.value = permission === 'denied' ? 'denied' : 'subscribable'
        return
      }
      const p = toValue(province)
      await subscribeToPush(p)
      pushedProvince.value = p
      status.value = 'subscribed'
    } catch {
      errorMsg.value = t('เปิดการแจ้งเตือนไม่สำเร็จ ลองใหม่อีกครั้ง')
    } finally {
      busy.value = false
    }
  }

  async function disable() {
    errorMsg.value = ''
    busy.value = true
    try {
      await unsubscribeFromPush()
      pushedProvince.value = null
      status.value = 'subscribable'
    } catch {
      errorMsg.value = t('ปิดการแจ้งเตือนไม่สำเร็จ ลองใหม่อีกครั้ง')
    } finally {
      busy.value = false
    }
  }

  // เปลี่ยนจังหวัดที่แจ้งเตือน ใช้ subscription เดิมของเบราว์เซอร์ (subscribeToPush ไม่สร้างใหม่ถ้ามีอยู่แล้ว)
  // แล้ว POST /api/push/subscribe ซึ่งเขียนทับแถวเดิมด้วยจังหวัดใหม่และล้าง dedup ไม่ต้องขอ permission ใหม่
  async function changeProvince(newProvince) {
    if (!newProvince || newProvince === pushedProvince.value) return
    errorMsg.value = ''
    busy.value = true
    try {
      await subscribeToPush(newProvince)
      pushedProvince.value = newProvince
    } catch {
      errorMsg.value = t('เปลี่ยนจังหวัดไม่สำเร็จ ลองใหม่อีกครั้ง')
    } finally {
      busy.value = false
    }
  }

  onMounted(refreshStatus)

  return { status, busy, errorMsg, pushedProvince, enable, disable, changeProvince, refreshStatus }
}
