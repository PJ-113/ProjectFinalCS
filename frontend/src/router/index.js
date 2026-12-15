import { createRouter, createWebHistory } from 'vue-router'
import DashboardMap from '../views/DashboardMap.vue'
import { authState, fetchCurrentUser, isLoggedIn, isAdmin } from '../auth'

const router = createRouter({
  history: createWebHistory(import.meta.env.BASE_URL),
  routes: [
    {
      // รวม Dashboard (ForecastView เดิม) กับแผนที่ (MapView เดิม) เป็นหน้าเดียวแล้ว
      // คือ DashboardMap.vue ซึ่งเป็นหน้าแรก (/) แทน ForecastView
      path: '/',
      name: 'forecast',
      component: DashboardMap,
    },
    {
      // ค่าฝุ่นที่วัดได้จริงย้อนหลัง 7/30/90 วัน (CHANGELOG 308) ไม่ต้อง login
      path: '/history',
      name: 'history',
      component: () => import('../views/HistoryView.vue'),
    },
    {
      // หัวข้อข่าวฝุ่นในภาคอีสานจาก Google News (CHANGELOG 326) ไม่ต้อง login
      path: '/news',
      name: 'news',
      component: () => import('../views/NewsView.vue'),
    },
    {
      path: '/compare',
      name: 'compare',
      component: () => import('../views/CompareView.vue'),
      meta: { requiresAdmin: true },
    },
    {
      // หน้าแผนที่เดิม ไม่อยู่ในเมนูแล้วหลังรวมเข้าหน้าแรก เก็บ route กับไฟล์ไว้เผื่อย้อนกลับ
      path: '/map',
      name: 'map',
      component: () => import('../views/MapView.vue'),
    },
    {
      // หน้า Dashboard เดิม (ก่อนรวมกับแผนที่) ไม่อยู่ในเมนูแล้ว เก็บ route กับไฟล์ไว้เผื่อย้อนกลับ
      path: '/dashboard-old',
      name: 'dashboard-old',
      component: () => import('../views/ForecastView.vue'),
    },
    {
      path: '/notifications',
      name: 'notifications',
      component: () => import('../views/NotificationsView.vue'),
    },
    {
      path: '/login',
      name: 'login',
      component: () => import('../views/LoginView.vue'),
      meta: { guestOnly: true },
    },
    {
      path: '/register',
      name: 'register',
      component: () => import('../views/RegisterView.vue'),
      meta: { guestOnly: true },
    },
    {
      // หน้าตั้งค่า (แทนหน้าโปรไฟล์เดิม) ไม่ต้อง login คนที่ไม่ได้ login ก็เปลี่ยนธีมได้
      path: '/settings',
      name: 'settings',
      component: () => import('../views/SettingsView.vue'),
    },
    {
      path: '/settings/profile',
      name: 'settings-profile',
      component: () => import('../views/SettingsProfileView.vue'),
      meta: { requiresAuth: true },
    },
    {
      path: '/settings/password',
      name: 'settings-password',
      component: () => import('../views/SettingsPasswordView.vue'),
      meta: { requiresAuth: true },
    },
    {
      // หน้าเกี่ยวกับ (CHANGELOG 305) ไม่ต้อง login
      path: '/settings/about',
      name: 'settings-about',
      component: () => import('../views/SettingsAboutView.vue'),
    },
    {
      // ลิงก์/bookmark เก่าของหน้าโปรไฟล์
      path: '/profile',
      redirect: '/settings/profile',
    },
  ],
})

router.beforeEach(async (to) => {
  // route ที่มี requiresAuth/guestOnly/requiresAdmin ต้องเรียก fetchCurrentUser() และรอผลก่อนตัดสิน
  // (มี promise แคชอยู่แล้ว เรียกซ้ำได้ไม่เปลือง)
  if (to.meta.requiresAuth || to.meta.guestOnly || to.meta.requiresAdmin) {
    await fetchCurrentUser()
  }
  if (to.meta.requiresAuth && !isLoggedIn()) {
    return { path: '/login', query: { redirect: to.fullPath } }
  }
  if (to.meta.guestOnly && isLoggedIn()) {
    return { path: '/settings' }
  }
  // ไม่ใช่ admin แต่เข้าหน้า requiresAdmin ส่งกลับหน้าแรกเงียบๆ ไม่ไปหน้า /login
  if (to.meta.requiresAdmin && !isAdmin()) {
    return { path: '/' }
  }
  return true
})

export default router
