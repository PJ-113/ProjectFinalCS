<script setup>
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { Bell, BellDot, TriangleAlert, Info, Sparkles, Settings, TrendingUp, TrendingDown } from '@lucide/vue'
import { authState, fetchCurrentUser, isAdmin } from '../auth'
import {
  notificationState,
  watchSelectedProvince,
  fetchHomeProvinceStatus,
  buildRiskAlert,
  RISK_ALERT_NOTE,
  buildImprovingTrendMessage,
  buildStationSilenceMessage,
  buildLevelTransitionMessage,
  notificationHistory,
  fetchNotificationHistory,
  summarizeHistoryItem,
  historyTimeLabel,
  riskJump,
} from '../notifications'
import { useRouter } from 'vue-router'
import { provinceState, fetchProvinces, selectProvince } from '../provinces'
import { t, provinceName } from '../i18n'
// ใช้ไฟล์โลโก้เดียวกับไอคอน PWA/favicon ใน public/ ไม่ใช้ src/assets/logo-icon.svg ซึ่งเป็นโลโก้เก่า
const logoIcon = '/pwa-192x192.png'

// เปิด/ปิดปุ่ม login, register, ตั้งค่า และกระดิ่ง
const SHOW_EXTRA_FEATURES = true
// เปิด/ปิดลิงก์หน้าเปรียบเทียบ (/compare) สิทธิ์เข้าหน้าจริงเช็คที่ route guard ใน router/index.js
const SHOW_COMPARE = true
// เปิด/ปิดลิงก์หน้าแผนที่ (/map) ตอนนี้ปิดไว้ เพราะรวมเข้าไปในหน้าแรกแล้ว (DashboardMap.vue)
const SHOW_MAP = false

const notifOpen = ref(false)
const notifWrapperEl = ref(null)

function toggleNotif() {
  notifOpen.value = !notifOpen.value
  // ดึงประวัติตอนเปิด dropdown เท่านั้น ใช้จังหวัดเดียวกับที่กระดิ่งเฝ้าอยู่
  // (home_province ถ้าตั้งไว้ ไม่งั้นจังหวัดที่เลือกดูอยู่)
  if (notifOpen.value) fetchNotificationHistory(5, authState.user?.home_province || provinceState.selected)
}

// เลือกว่ากระดิ่งจะเฝ้าจังหวัดไหน ถ้าผู้ใช้ตั้ง home_province ไว้จะใช้ /api/notifications/status
// ไม่งั้นใช้ /api/forecast ของจังหวัดที่เลือกดูอยู่
function refreshNotificationWatch() {
  if (authState.user?.home_province) {
    fetchHomeProvinceStatus(authState.user.home_province)
  } else {
    watchSelectedProvince()
  }
}

// ปิด dropdown เมื่อคลิกนอกกล่อง
function handleOutsideClick(e) {
  if (notifOpen.value && notifWrapperEl.value && !notifWrapperEl.value.contains(e.target)) {
    notifOpen.value = false
  }
}

onMounted(() => {
  fetchProvinces() // โหลดรายชื่อจังหวัดไว้ให้หน้าอื่นใช้ (ไม่ขึ้นกับ SHOW_EXTRA_FEATURES)
  if (SHOW_EXTRA_FEATURES) {
    // รอ fetchCurrentUser() เสร็จก่อน แล้วค่อยดู authState.user?.home_province
    fetchCurrentUser().then(refreshNotificationWatch)
  }
  document.addEventListener('click', handleOutsideClick)
})
onUnmounted(() => {
  document.removeEventListener('click', handleOutsideClick)
})

// home_province เปลี่ยน ให้กระดิ่งเปลี่ยนจังหวัดตามโดยไม่ต้องรีเฟรชหน้า
watch(() => authState.user?.home_province, () => {
  if (SHOW_EXTRA_FEATURES) refreshNotificationWatch()
})

const router = useRouter()

// ชื่อจังหวัดที่หัวกล่องกระดิ่ง (CHANGELOG 307) กระดิ่งเฝ้าจังหวัดหลักถ้าตั้งไว้ ไม่งั้นจังหวัดที่เปิดดู
// (เงื่อนไขเดียวกับ refreshNotificationWatch และ toggleNotif) ใส่ไว้เพราะคนที่เปิดดูจังหวัดอื่น
// อาจคิดว่าคำเตือนในกระดิ่งเป็นของจังหวัดที่เปิดดูอยู่
const bellProvinceName = computed(() => {
  const slug = authState.user?.home_province || provinceState.selected
  return provinceName(provinceState.list.find((p) => p.province_en === slug))
})

// ลิงก์ "ดูช่วงเสี่ยงอีก N ช่วง" ในคำเตือน: ไปกราฟรายชั่วโมงของจังหวัดที่กระดิ่งเฝ้าอยู่ (CHANGELOG 303)
// กระดิ่งเฝ้า home_province ซึ่งอาจไม่ใช่จังหวัดที่หน้าแรกเปิดอยู่ จึงสลับจังหวัดก่อน ไม่งั้นจะไปเจอกราฟจังหวัดอื่น
function goToLaterRisk() {
  notifOpen.value = false
  const watched = authState.user?.home_province || provinceState.selected
  if (watched !== provinceState.selected) selectProvince(watched)
  riskJump.pending = true
  if (router.currentRoute.value.path !== '/') router.push('/')
}

// คิด summary/timeLabel ครั้งเดียวต่อ item ไม่ต้องเรียกซ้ำหลายรอบใน template
const riskAlertText = computed(() =>
  notificationState.riskAlert ? buildRiskAlert(notificationState.riskAlert, notificationState.riskGroup) : null,
)

const avatarLetter = computed(() => (authState.user?.email || '?').charAt(0).toUpperCase())

const historyItems = computed(() =>
  notificationHistory.items.map((item) => ({
    ...item,
    timeLabel: historyTimeLabel(item),
    summary: summarizeHistoryItem(item),
  })),
)
</script>

<template>
  <!-- header แบบแถบเต็มความกว้าง ติดขอบบน มีเส้นคั่นล่าง ไม่ลอยทับเนื้อหา
       ซ้ายเป็นโลโก้ ชื่อแอป และเมนู (หน้าปัจจุบันมีขีดเส้นใต้) ขวาเป็นกระดิ่งกับปุ่มตั้งค่า
       บนมือถือเหลือแค่โลโก้กับกระดิ่ง เมนูไปอยู่ที่ BottomTabBar.vue -->
  <header class="app-header" :class="{ 'app-header-open': notifOpen }">
    <div class="app-header-left">
      <router-link to="/" class="brand">
        <img :src="logoIcon" alt="" class="brand-logo" aria-hidden="true" />
        <span class="brand-name">DustCast24</span>
      </router-link>
      <nav class="app-header-nav desktop-only" :aria-label="t('เมนูหลัก')">
        <router-link to="/" class="nav-tab" exact-active-class="nav-tab-active">{{ t('พยากรณ์') }}</router-link>
        <router-link to="/history" class="nav-tab" active-class="nav-tab-active">{{ t('ข้อมูลย้อนหลัง') }}</router-link>
        <router-link to="/news" class="nav-tab" active-class="nav-tab-active">{{ t('ข่าว') }}</router-link>
        <router-link v-if="SHOW_COMPARE && isAdmin()" to="/compare" class="nav-tab" active-class="nav-tab-active">{{ t('เปรียบเทียบ') }}</router-link>
        <router-link v-if="SHOW_MAP" to="/map" class="nav-tab" active-class="nav-tab-active">Maps</router-link>
      </nav>
    </div>
    <div v-if="SHOW_EXTRA_FEATURES" class="app-header-auth">
      <div class="notif-wrapper" ref="notifWrapperEl">
        <button
          class="notif-bell"
          :class="{ 'notif-bell-alert': notificationState.highPollutionRisk }"
          @click="toggleNotif"
          :aria-label="t('การแจ้งเตือน')"
        >
          <component :is="notificationState.highPollutionRisk ? BellDot : Bell" :size="20" :stroke-width="2" aria-hidden="true" />
        </button>
        <div v-if="notifOpen" class="notif-backdrop" @click="notifOpen = false"></div>
        <div v-if="notifOpen" class="notif-dropdown" role="dialog" :aria-label="t('การแจ้งเตือน')">
          <div class="notif-grip" aria-hidden="true"></div>
          <div class="notif-dropdown-title">
            {{ t('การแจ้งเตือน') }}<span v-if="bellProvinceName" class="notif-title-province"> · {{ bellProvinceName }}</span>
          </div>
          <div v-if="notificationState.status === 'loading'" class="notif-empty">{{ t('กำลังโหลด...') }}</div>
          <template v-else>
            <!-- คำเตือนฝุ่นสูงข้อความเดียว แทนกล่อง "ใกล้ถึงช่วงเสี่ยง" กับ "ช่วงนี้ฝุ่นสูง" ที่เคยแยกกัน
                 ใช้ builder ตัวเดียวกับแบนเนอร์หน้าแรก กล่องเดิมส่ง notificationState (camelCase) เข้า builder ที่อ่าน
                 snake_case เลยขึ้น undefined/{time} ตอนรวมก็แก้ไปด้วย -->
            <div v-if="riskAlertText" class="notif-item notif-item-alert">
              <TriangleAlert :size="22" :stroke-width="2" aria-hidden="true" />
              <span class="notif-alert-body">
                <strong>{{ riskAlertText.title }}</strong>
                <span>{{ riskAlertText.sub }}</span>
                <button v-if="riskAlertText.laterCount" type="button" class="risk-later-link" @click="goToLaterRisk">
                  {{ t('ดูช่วงเสี่ยงอีก {n} ช่วง', { n: riskAlertText.laterCount }) }} ›
                </button>
                <span class="notif-alert-note">{{ t(RISK_ALERT_NOTE) }}</span>
              </span>
            </div>
            <!-- ระดับฝุ่นเปลี่ยนในรอบล่าสุด เดิมมีแค่ในประวัติกับ Web Push ส่วนนี้เลยขึ้น "ปกติ"
                 ทั้งที่ push เพิ่งบอกว่าอากาศแย่ลง ใช้ข้อความเดียวกับประวัติและ push -->
            <div
              v-if="notificationState.transition"
              class="notif-item"
              :class="notificationState.transition.direction === 'worse' ? 'notif-item-alert' : 'notif-item-good'"
            >
              <component
                :is="notificationState.transition.direction === 'worse' ? TrendingUp : TrendingDown"
                :size="22" :stroke-width="2" aria-hidden="true"
              />
              <span>{{ buildLevelTransitionMessage(notificationState.transition) }}</span>
            </div>
            <div v-if="notificationState.fallbackHorizons.length > 0" class="notif-item notif-item-info">
              <Info :size="22" :stroke-width="2" aria-hidden="true" />
              <span>{{ t('ข้อมูลบางช่วงไม่ครบ ใช้ค่าพยากรณ์ชั่วคราว (ความเชื่อมั่นต่ำ)') }}</span>
            </div>
            <!-- สถานีเงียบนานผิดปกติ มีเฉพาะตอนเฝ้า home_province ผ่าน fetchHomeProvinceStatus() -->
            <div v-if="notificationState.dataStale" class="notif-item notif-item-info">
              <Info :size="22" :stroke-width="2" aria-hidden="true" />
              <span>{{ buildStationSilenceMessage(notificationState.staleHours) }}</span>
            </div>
            <!-- แนวโน้มฝุ่นจะดีขึ้น (ข่าวดี) วางไว้ท้ายสุด เพราะเรื่องความเสี่ยงกับคุณภาพข้อมูลสำคัญกว่า -->
            <div v-if="notificationState.trendDirection === 'down'" class="notif-item"
                 :class="notificationState.trendAtRisk ? 'notif-item-info' : 'notif-item-good'">
              <Sparkles :size="22" :stroke-width="2" aria-hidden="true" />
              <span>{{ buildImprovingTrendMessage(notificationState.trendPeriod, notificationState.trendDay, notificationState.trendAtRisk) }}</span>
            </div>
            <div
              v-if="!riskAlertText && !notificationState.transition
                && !notificationState.dataStale && notificationState.trendDirection !== 'down'
                && notificationState.fallbackHorizons.length === 0"
              class="notif-empty"
            >
              {{ t('ไม่มีการแจ้งเตือนในขณะนี้ คุณภาพอากาศอยู่ในเกณฑ์ปกติ') }}
            </div>
          </template>

          <!-- เดิม "ประวัติล่าสุด" ผู้ใช้อ่านแล้วนึกว่าเป็นข้อมูลปัจจุบัน แล้วเวลาไม่ตรงกับคำเตือนด้านบน (CHANGELOG 303) -->
          <div class="notif-dropdown-title notif-history-title">{{ t('ประวัติการแจ้งเตือน') }}</div>
          <div v-if="notificationHistory.status === 'loading'" class="notif-empty">{{ t('กำลังโหลด...') }}</div>
          <div v-else-if="historyItems.length === 0" class="notif-empty">{{ t('ยังไม่มีประวัติการแจ้งเตือน') }}</div>
          <ul v-else class="notif-history-list">
            <li v-for="item in historyItems" :key="item.recorded_at_th" class="notif-history-item">
              <span class="notif-history-time">{{ item.timeLabel }}</span>
              <span class="notif-history-text">{{ item.summary.headline }}</span>
              <span v-if="item.summary.ranges.length" class="notif-history-ranges">
                <span v-for="(r, i) in item.summary.ranges" :key="i" class="notif-history-chip">{{ r }}</span>
              </span>
              <span v-if="item.summary.note" class="notif-history-note">{{ item.summary.note }}</span>
              <span v-if="item.summary.transitionNote" class="notif-history-note">{{ item.summary.transitionNote }}</span>
              <span v-if="item.summary.goodNews" class="notif-history-note" :class="{ 'notif-history-note-good': !item.summary.goodNewsAtRisk }">{{ item.summary.goodNews }}</span>
            </li>
          </ul>

          <router-link to="/notifications" class="notif-dropdown-link" @click="notifOpen = false">{{ t('ดูทั้งหมด →') }}</router-link>
        </div>
      </div>
      <span class="header-divider desktop-only" aria-hidden="true"></span>
      <router-link v-if="!authState.user && authState.status !== 'loading'" to="/login" class="header-link desktop-only">
        {{ t('เข้าสู่ระบบ') }}
      </router-link>
      <!-- ปุ่มตั้งค่า: ล็อกอินแล้วเป็นวงกลมตัวอักษรแรกของอีเมล ยังไม่ล็อกอินเป็นไอคอนเฟือง -->
      <router-link to="/settings" class="settings-pill desktop-only" active-class="settings-pill-active">
        <span v-if="authState.user" class="settings-avatar" aria-hidden="true">{{ avatarLetter }}</span>
        <Settings v-else :size="18" :stroke-width="2" class="settings-gear" aria-hidden="true" />
        <span>{{ t('ตั้งค่า') }}</span>
      </router-link>
    </div>
  </header>
</template>

<style scoped>
.app-header {
  position: fixed;
  top: 0;
  left: 0;
  right: 0;
  z-index: 100;
  /* ตอนติดตั้งเป็นแอปบน iOS เนื้อหาจะเริ่มใต้ status bar ดันลงด้วย safe-area */
  padding: env(safe-area-inset-top, 0px) max(32px, env(safe-area-inset-right, 0px)) 0 max(32px, env(safe-area-inset-left, 0px));
  height: calc(var(--app-header-h) + env(safe-area-inset-top, 0px));
  box-sizing: border-box;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  background: var(--card);
  border-bottom: 1px solid var(--line);
  color: var(--ink);
  font-size: 0.95rem;
}

.app-header-left {
  display: flex;
  align-items: center;
  gap: 32px;
  min-width: 0;
  height: 100%;
}

.brand {
  display: flex;
  align-items: center;
  gap: 10px;
  text-decoration: none;
  color: var(--ink);
  flex-shrink: 0;
}
.brand-logo {
  width: 32px;
  height: 32px;
  border-radius: 8px;
  flex-shrink: 0;
}
.brand-name {
  font-family: var(--font-display);
  font-weight: 600;
  font-size: 1.125rem;
  letter-spacing: -0.01em;
}

.app-header-nav {
  display: flex;
  align-items: stretch;
  gap: 8px;
  height: 100%;
}
.nav-tab {
  display: flex;
  align-items: center;
  padding: 0 12px;
  color: var(--muted);
  text-decoration: none;
  font-weight: 500;
  border-bottom: 2px solid transparent;
  /* ให้เส้นใต้ทับเส้นคั่นล่างของ header พอดี */
  margin-bottom: -1px;
  transition: color 0.15s ease, border-color 0.15s ease;
}
.nav-tab:hover { color: var(--ink); }
.nav-tab-active {
  color: var(--ink);
  font-weight: 600;
  border-bottom-color: var(--accent);
}

.app-header-auth {
  display: flex;
  align-items: center;
  gap: 8px;
}

.header-divider {
  width: 1px;
  height: 24px;
  background: var(--line);
  margin: 0 4px;
}

.header-link {
  color: var(--muted);
  text-decoration: none;
  font-weight: 500;
  padding: 8px 6px;
}
.header-link:hover { color: var(--ink); }

.settings-pill {
  display: flex;
  align-items: center;
  gap: 8px;
  min-height: 40px;
  padding: 4px 14px 4px 4px;
  border: 1px solid var(--line);
  border-radius: 999px;
  color: var(--ink);
  text-decoration: none;
  font-weight: 500;
  font-size: 0.9rem;
  transition: background 0.15s ease, border-color 0.15s ease;
}
.settings-pill:hover { background: var(--track); }
.settings-pill-active { border-color: var(--accent); }
.settings-avatar {
  width: 30px;
  height: 30px;
  border-radius: 50%;
  background: var(--ink);
  color: var(--card);
  display: flex;
  align-items: center;
  justify-content: center;
  font-family: var(--font-display);
  font-weight: 600;
  font-size: 0.8rem;
}
.settings-gear {
  width: 30px;
  margin-left: 2px;
  color: var(--muted);
}

.notif-wrapper {
  position: relative;
  display: flex;
  align-items: center;
}

.notif-bell {
  position: relative;
  display: flex;
  align-items: center;
  justify-content: center;
  width: 40px;
  height: 40px;
  border: none;
  background: transparent;
  color: var(--ink);
  border-radius: 50%;
  cursor: pointer;
  transition: background 0.15s ease;
}
.notif-bell:hover { background: var(--track); }

.brand:focus-visible,
.nav-tab:focus-visible,
.header-link:focus-visible,
.settings-pill:focus-visible,
.notif-bell:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
  border-radius: 8px;
}
.settings-pill:focus-visible,
.notif-bell:focus-visible { border-radius: 999px; }

/* จุดแจ้งเตือนบนกระดิ่ง ขอบสีเดียวกับพื้น header จะได้แยกจากไอคอนชัด */
.notif-bell-alert::after {
  content: '';
  position: absolute;
  top: 8px;
  right: 9px;
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--danger);
  border: 2px solid var(--card);
  animation: notif-pulse-dot 2s ease-in-out infinite;
}

@keyframes notif-pulse-dot {
  0%, 100% { opacity: 1; }
  50% { opacity: 0.6; }
}
@media (prefers-reduced-motion: reduce) {
  .notif-bell-alert::after { animation: none; }
}

.notif-backdrop { display: none; }
.notif-grip { display: none; }

.notif-dropdown {
  position: absolute;
  top: calc(100% + 10px);
  right: 0;
  width: 340px;
  max-width: min(340px, 90vw);
  padding: 16px;
  border-radius: 20px;
  display: flex;
  flex-direction: column;
  gap: 10px;
  background: var(--card);
  border: 1px solid var(--line);
  color: var(--ink);
  text-align: left;
  font-size: 0.9rem;
  box-shadow: 0 10px 40px rgba(0, 0, 0, 0.18);
}

.notif-dropdown-title {
  font-weight: 700;
  font-size: 1rem;
  color: var(--ink);
}
.notif-title-province { font-weight: 600; color: var(--muted); }

.notif-empty {
  color: var(--muted);
  line-height: 1.5;
}

/* กล่องไอคอน + ข้อความ ใช้สี warn/info */
.notif-item {
  display: flex;
  gap: 12px;
  padding: 14px 16px;
  border-radius: 16px;
  border: 1px solid;
  line-height: 1.55;
  font-size: 0.9rem;
}
.notif-item > svg { flex-shrink: 0; margin-top: 1px; }
.notif-alert-body { display: flex; flex-direction: column; gap: 2px; }
.notif-alert-note { font-size: 0.78rem; opacity: 0.8; margin-top: 2px; }

.notif-item-alert {
  background: var(--warn-bg);
  border-color: var(--warn-line);
  color: var(--warn-ink);
}

.notif-item-info {
  background: var(--info-bg);
  border-color: var(--info-line);
  color: var(--info-ink);
}

.notif-item-good {
  background: var(--success-bg);
  border-color: color-mix(in srgb, var(--success-ink) 35%, transparent);
  color: var(--success-ink);
}

.notif-history-title {
  margin-top: 6px;
  padding-top: 14px;
  border-top: 1px solid var(--line);
}

.notif-history-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 12px;
  max-height: 220px;
  overflow-y: auto;
}

.notif-history-item {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.notif-history-time {
  font-size: 0.75rem;
  color: var(--muted);
  font-weight: 600;
}

.notif-history-text {
  line-height: 1.45;
  color: var(--ink);
}

.notif-history-ranges {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  margin-top: 4px;
}

.notif-history-chip {
  background: var(--info-bg);
  color: var(--info-ink);
  font-size: 0.72rem;
  font-weight: 600;
  padding: 3px 9px;
  border-radius: 999px;
  white-space: nowrap;
}

.notif-history-note {
  font-size: 0.75rem;
  color: var(--muted);
}

.notif-history-note-good {
  color: var(--success-ink);
}

.notif-dropdown-link {
  align-self: flex-end;
  color: var(--accent);
  text-decoration: none;
  font-weight: 600;
  font-size: 0.85rem;
  margin-top: 2px;
}

.notif-dropdown-link:hover {
  text-decoration: underline;
}

/* ต้องอยู่หลังกฎหลักของ .notif-dropdown/.notif-backdrop/.notif-grip ไม่งั้น media query นี้ทับไม่ได้ */
/* มือถือ (≤720px): เหลือแค่โลโก้กับกระดิ่งแถวเดียว ลิงก์อื่นอยู่ใน BottomTabBar.vue */
@media (max-width: 720px) {
  .desktop-only { display: none !important; }
  .app-header {
    padding-left: max(16px, env(safe-area-inset-left, 0px));
    padding-right: max(8px, env(safe-area-inset-right, 0px));
  }
  .brand-logo { width: 28px; height: 28px; border-radius: 7px; }
  .brand-name { font-size: 1.0625rem; }
  .notif-bell { width: 44px; height: 44px; }
  .app-header-auth { gap: 0; }
  .notif-bell-alert::after { top: 10px; right: 11px; }

  /* dropdown แจ้งเตือนกลายเป็น bottom sheet เต็มความกว้างพร้อมพื้นหลังมืด และยก header ขึ้นเหนือ tab bar ตอนเปิด */
  .app-header-open { z-index: 250; }
  .notif-backdrop {
    display: block;
    position: fixed;
    inset: 0;
    background: rgba(15, 18, 22, 0.5);
    z-index: 1;
  }
  .notif-dropdown {
    position: fixed;
    top: auto;
    left: 0;
    right: 0;
    bottom: 0;
    width: auto;
    max-width: none;
    max-height: 78vh;
    overflow-y: auto;
    border-radius: 24px 24px 0 0;
    padding: 8px 16px calc(28px + env(safe-area-inset-bottom, 0px));
    box-shadow: 0 -10px 40px rgba(0, 0, 0, 0.25);
    font-size: 0.95rem;
    z-index: 2;
  }
  .notif-grip {
    display: block;
    width: 40px;
    height: 4px;
    border-radius: 2px;
    background: var(--line);
    margin: 4px auto 8px;
  }
  .notif-dropdown-title { font-size: 1.15rem; }
  .notif-history-list { max-height: 40vh; }
  .notif-history-chip { font-size: 0.75rem; padding: 3px 9px; }
  .notif-dropdown-link { display: inline-block; padding: 12px 0 0; font-size: 0.95rem; }
}
</style>
