<script setup>
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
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
  bellPing,
  historyKind,
  groupHistoryItems,
  historySpanLabel,
} from '../notifications'
import { useRoute, useRouter } from 'vue-router'
import { provinceState, fetchProvinces, selectProvince } from '../provinces'
import { t, provinceName, localeState } from '../i18n'
// ใช้ไฟล์โลโก้เดียวกับไอคอน PWA/favicon ใน public/
const logoIcon = '/pwa-192x192.png'

// เปิด/ปิดปุ่ม login, register, ตั้งค่า และกระดิ่ง
const SHOW_EXTRA_FEATURES = true
// เปิด/ปิดลิงก์หน้าเปรียบเทียบ (/compare) สิทธิ์เข้าหน้าจริงเช็คที่ route guard ใน router/index.js
const SHOW_COMPARE = true

const notifOpen = ref(false)
const notifWrapperEl = ref(null)

function toggleNotif() {
  notifOpen.value = !notifOpen.value
  // เปิดกล่องแล้วกระดิ่งแกว่งหนึ่งครั้ง (ใช้การสั่นชุดเดียวกับตอนแบนเนอร์บินเข้ามา)
  if (notifOpen.value) bellPing.count++
  // ดึงประวัติตอนเปิด dropdown เท่านั้น ใช้จังหวัดเดียวกับที่กระดิ่งเฝ้าอยู่
  // (home_province ถ้าตั้งไว้ ไม่งั้นจังหวัดที่เลือกดูอยู่)
  // ดึงเผื่อไว้ HISTORY_FETCH_LIMIT รอบ เพราะรอบที่ซ้ำกันถูกรวม แล้วแสดงไม่เกิน HISTORY_SHOW_ENTRIES รายการ
  if (notifOpen.value) fetchNotificationHistory(HISTORY_FETCH_LIMIT, authState.user?.home_province || provinceState.selected)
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
const route = useRoute()

// เส้นใต้แท็บเมนูบนจอคอม: เส้นเดียวที่เลื่อนไปหาแท็บที่เลือกแบบเด้งนิดๆ แทนการกระโดด
// ชี้เมาส์แท็บอื่นมีเส้นจางไปรอ (ghost) หน้าที่ไม่มีแท็บ (เช่น ตั้งค่า) ซ่อนเส้น
// วัดตำแหน่งจากแท็บจริงที่มีคลาส active ของ router-link จึงไม่ต้องรู้ว่า path ไหนคู่กับแท็บไหน
const navEl = ref(null)
const navInd = ref({ left: 0, width: 0, show: false, animate: false })
const navGhost = ref({ left: 0, width: 0, show: false })
function placeNavIndicator() {
  const nav = navEl.value
  if (!nav) return
  const active = nav.querySelector('.nav-tab-active')
  if (!active) { navInd.value = { ...navInd.value, show: false }; return }
  navInd.value = { left: active.offsetLeft, width: active.offsetWidth, show: true, animate: navInd.value.show }
}
function onNavTabEnter(e) {
  const tab = e.currentTarget
  navGhost.value = { left: tab.offsetLeft, width: tab.offsetWidth, show: !tab.classList.contains('nav-tab-active') }
}
function onNavLeave() { navGhost.value = { ...navGhost.value, show: false } }
watch(() => route.path, () => nextTick(placeNavIndicator))
watch(() => localeState.locale, () => nextTick(placeNavIndicator))
watch(() => authState.user?.role, () => nextTick(placeNavIndicator))
let navResizeObs = null
onMounted(() => {
  nextTick(placeNavIndicator)
  // ฟอนต์โหลดเสร็จทีหลังทำให้ความกว้างแท็บเปลี่ยน วัดใหม่เมื่อขนาดเมนูเปลี่ยน
  if (navEl.value && 'ResizeObserver' in window) {
    navResizeObs = new ResizeObserver(() => placeNavIndicator())
    navResizeObs.observe(navEl.value)
  }
})
onUnmounted(() => navResizeObs?.disconnect())

// ชื่อจังหวัดที่หัวกล่องกระดิ่ง กระดิ่งเฝ้าจังหวัดหลักถ้าตั้งไว้ ไม่งั้นจังหวัดที่เปิดดู
// (เงื่อนไขเดียวกับ refreshNotificationWatch และ toggleNotif) ใส่ไว้เพราะคนที่เปิดดูจังหวัดอื่น
// อาจคิดว่าคำเตือนในกระดิ่งเป็นของจังหวัดที่เปิดดูอยู่
const bellProvinceName = computed(() => {
  const slug = authState.user?.home_province || provinceState.selected
  return provinceName(provinceState.list.find((p) => p.province_en === slug))
})

// ลิงก์ "ดูช่วงเสี่ยงอีก N ช่วง" ในคำเตือน: ไปกราฟรายชั่วโมงของจังหวัดที่กระดิ่งเฝ้าอยู่
// กระดิ่งเฝ้า home_province ซึ่งอาจไม่ใช่จังหวัดที่หน้าแรกเปิดอยู่ จึงสลับจังหวัดก่อน ไม่งั้นจะไปเจอกราฟจังหวัดอื่น
function goToLaterRisk() {
  notifOpen.value = false
  const watched = authState.user?.home_province || provinceState.selected
  if (watched !== provinceState.selected) selectProvince(watched)
  riskJump.pending = true
  if (router.currentRoute.value.path !== '/') router.push('/')
}

// คิด summary/timeLabel ครั้งเดียวต่อ item ไม่ต้องเรียกซ้ำหลายรอบใน template
// สั่นกระดิ่งเมื่อ bellPing.count เพิ่ม (แบนเนอร์เตือนฝุ่นบินเข้ามา) ตั้ง false ก่อนให้สั่นซ้ำได้ทุกครั้ง
const bellRinging = ref(false)
watch(() => bellPing.count, () => {
  bellRinging.value = false
  requestAnimationFrame(() => { bellRinging.value = true })
})

const riskAlertText = computed(() =>
  notificationState.riskAlert ? buildRiskAlert(notificationState.riskAlert, notificationState.riskGroup) : null,
)

const avatarLetter = computed(() => (authState.user?.email || '?').charAt(0).toUpperCase())

// ไอคอนวงกลมหน้ารายการประวัติ ตามประเภทจาก historyKind() (notifications.js)
const HISTORY_KIND_ICON = { risk: TriangleAlert, worse: TrendingUp, better: TrendingDown, trend: Sparkles, info: Info }

// เวลาเป็นบรรทัดเล็กเหนือข้อความ ใช้ historyTimeLabel ("พยากรณ์เมื่อ วันนี้ 13:00 น.") เหมือนหน้า /notifications
// ไม่ตัดคำว่า "พยากรณ์เมื่อ" ไม่งั้นอ่านแล้วเข้าใจว่าเป็นเวลาที่ฝุ่นสูง
// รอบที่ติดกันซึ่งบอกเรื่องเดียวกันรวมเป็นรายการเดียว เวลาเป็นช่วง "18:00–19:00 น." พร้อมชิปจำนวนรอบ
const HISTORY_FETCH_LIMIT = 20
const HISTORY_SHOW_ENTRIES = 5
const historyItems = computed(() => {
  const enriched = notificationHistory.items.map((item) => ({
    ...item,
    kind: historyKind(item),
    summary: summarizeHistoryItem(item),
  }))
  return groupHistoryItems(enriched).slice(0, HISTORY_SHOW_ENTRIES).map(({ key, items }) => ({
    ...items[0],
    key,
    rounds: items.length,
    timeLabel: items.length > 1 ? historySpanLabel(items, { withDay: true }) : historyTimeLabel(items[0]),
  }))
})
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
      <nav ref="navEl" class="app-header-nav desktop-only" :aria-label="t('เมนูหลัก')" @mouseleave="onNavLeave">
        <span
          class="nav-ghost"
          aria-hidden="true"
          :style="{ left: navGhost.left + 'px', width: navGhost.width + 'px', opacity: navGhost.show ? 1 : 0 }"
        ></span>
        <span
          class="nav-indicator"
          :class="{ 'nav-indicator-animate': navInd.animate }"
          aria-hidden="true"
          :style="{ left: navInd.left + 'px', width: navInd.width + 'px', opacity: navInd.show ? 1 : 0 }"
        ></span>
        <router-link to="/" class="nav-tab" exact-active-class="nav-tab-active" @mouseenter="onNavTabEnter">{{ t('พยากรณ์') }}</router-link>
        <router-link to="/history" class="nav-tab" active-class="nav-tab-active" @mouseenter="onNavTabEnter">{{ t('ข้อมูลย้อนหลัง') }}</router-link>
        <router-link to="/news" class="nav-tab" active-class="nav-tab-active" @mouseenter="onNavTabEnter">{{ t('ข่าว') }}</router-link>
        <router-link v-if="SHOW_COMPARE && isAdmin()" to="/compare" class="nav-tab" active-class="nav-tab-active" @mouseenter="onNavTabEnter">{{ t('เปรียบเทียบ') }}</router-link>
      </nav>
    </div>
    <div v-if="SHOW_EXTRA_FEATURES" class="app-header-auth">
      <div class="notif-wrapper" ref="notifWrapperEl">
        <button
          class="notif-bell"
          :class="{ 'notif-bell-alert': notificationState.highPollutionRisk, 'notif-bell-ring': bellRinging }"
          @click="toggleNotif"
          @animationend="bellRinging = false"
          :aria-label="t('การแจ้งเตือน')"
        >
          <component :is="notificationState.highPollutionRisk ? BellDot : Bell" :size="20" :stroke-width="2" aria-hidden="true" />
        </button>
        <div v-if="notifOpen" class="notif-backdrop" @click="notifOpen = false"></div>
        <span v-if="notifOpen" class="notif-tail" aria-hidden="true"></span>
        <div v-if="notifOpen" class="notif-dropdown" role="dialog" :aria-label="t('การแจ้งเตือน')">
          <div class="notif-grip" aria-hidden="true"></div>
          <div class="notif-dropdown-title">
            {{ t('การแจ้งเตือน') }}<span v-if="bellProvinceName" class="notif-title-province">{{ bellProvinceName }}</span>
          </div>
          <div v-if="notificationState.status === 'loading'" class="notif-empty">{{ t('กำลังโหลด...') }}</div>
          <template v-else>
            <!-- คำเตือนฝุ่นสูงข้อความเดียว ใช้ builder ตัวเดียวกับแบนเนอร์หน้าแรก -->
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
            <!-- ระดับฝุ่นเปลี่ยนในรอบล่าสุด ใช้ข้อความเดียวกับประวัติและ push -->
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

          <!-- ใช้คำว่า "ประวัติการแจ้งเตือน" ให้ชัดว่าไม่ใช่ข้อมูลปัจจุบัน -->
          <div class="notif-dropdown-title notif-history-title">{{ t('ประวัติการแจ้งเตือน') }}</div>
          <div v-if="notificationHistory.status === 'loading'" class="notif-empty">{{ t('กำลังโหลด...') }}</div>
          <div v-else-if="historyItems.length === 0" class="notif-empty">{{ t('ยังไม่มีประวัติการแจ้งเตือน') }}</div>
          <ul v-else class="notif-history-list">
            <li v-for="item in historyItems" :key="item.key" class="notif-history-item" :class="`notif-kind-${item.kind}`">
              <span class="notif-history-badge" aria-hidden="true">
                <component :is="HISTORY_KIND_ICON[item.kind]" :size="16" :stroke-width="2.2" />
              </span>
              <span class="notif-history-time">
                {{ item.timeLabel }}<span v-if="item.rounds > 1" class="notif-history-rounds">{{ t('{n} รอบ', { n: item.rounds }) }}</span>
              </span>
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
  position: relative;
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
  transition: color 0.15s ease;
}
.nav-tab:hover { color: var(--ink); }
.nav-tab-active {
  color: var(--ink);
  font-weight: 600;
}
/* เส้นใต้ทับเส้นคั่นล่างของ header พอดี (bottom: -1px) เส้นจริงสีฟ้า เส้นรอตอนชี้เมาส์สีเส้นคั่น */
.nav-indicator,
.nav-ghost {
  position: absolute;
  bottom: -1px;
  height: 3px;
  border-radius: 3px 3px 0 0;
  pointer-events: none;
}
.nav-indicator { background: var(--accent); transition: opacity 0.2s ease; }
.nav-indicator-animate {
  transition: left 0.4s cubic-bezier(0.34, 1.3, 0.64, 1), width 0.4s cubic-bezier(0.34, 1.3, 0.64, 1), opacity 0.2s ease;
}
.nav-ghost { background: var(--line); transition: left 0.25s ease, width 0.25s ease, opacity 0.2s ease; }
@media (prefers-reduced-motion: reduce) {
  .nav-indicator, .nav-indicator-animate, .nav-ghost { transition: none; }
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

/* สั่นกระดิ่งหนึ่งครั้งตอนแบนเนอร์เตือนฝุ่นบินเข้ามา (bellPing) จุดแดงเด้งพร้อมกัน */
.notif-bell-ring > svg { animation: notif-bell-ring 0.7s ease; transform-origin: 50% 10%; }
.notif-bell-ring.notif-bell-alert::after { animation: notif-dot-pop 0.6s cubic-bezier(0.34, 1.56, 0.64, 1); }
@keyframes notif-bell-ring {
  0%, 100% { transform: rotate(0); }
  20% { transform: rotate(-18deg); }
  40% { transform: rotate(14deg); }
  60% { transform: rotate(-8deg); }
  80% { transform: rotate(4deg); }
}
@keyframes notif-dot-pop {
  0% { transform: scale(1); }
  40% { transform: scale(1.9); }
  100% { transform: scale(1); }
}
@media (prefers-reduced-motion: reduce) {
  .notif-bell-ring > svg, .notif-bell-ring.notif-bell-alert::after { animation: none; }
}

.notif-backdrop { display: none; }
.notif-grip { display: none; }
.notif-tail { display: none; }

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
.notif-title-province { font-weight: 600; color: var(--muted); margin-left: 8px; }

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
  display: grid;
  grid-template-columns: 32px minmax(0, 1fr);
  column-gap: 10px;
  row-gap: 2px;
  align-items: start;
}
/* ไอคอนวงกลมคอลัมน์ซ้าย ยาวลงทุกแถวของรายการ เวลากับเนื้อหาเรียงลงในคอลัมน์ขวา */
.notif-history-badge {
  grid-column: 1; grid-row: 1 / span 7;
  width: 32px; height: 32px; border-radius: 50%;
  display: grid; place-items: center;
}
.notif-history-item > :not(.notif-history-badge) { grid-column: 2; }
.notif-kind-risk .notif-history-badge { background: var(--warn-bg); color: var(--warn-ink); }
.notif-kind-worse .notif-history-badge { background: color-mix(in srgb, var(--danger) 14%, transparent); color: var(--danger); }
.notif-kind-better .notif-history-badge,
.notif-kind-trend .notif-history-badge { background: var(--success-bg); color: var(--success-ink); }
.notif-kind-info .notif-history-badge { background: var(--info-bg); color: var(--info-ink); }

.notif-history-time {
  font-size: 0.75rem;
  color: var(--muted);
  font-weight: 600;
}

.notif-history-rounds {
  display: inline-block;
  margin-left: 6px;
  padding: 0 7px;
  border-radius: 999px;
  background: var(--track);
  color: var(--muted);
  font-size: 0.68rem;
  font-weight: 700;
  line-height: 1.6;
  vertical-align: 1px;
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

/* เปิดกล่อง: กล่องขยายออกจากมุมกระดิ่ง แล้วของข้างในไล่ขึ้นมาทีละชิ้น (บนมือถือกล่องเลื่อนขึ้นจากขอบล่างแทน ดู media 720px)
   ประวัติโหลดทีหลัง รายการจึงไล่ขึ้นมาเองตอนถูกใส่เข้ามา */
.notif-dropdown { transform-origin: calc(100% - 20px) -10px; animation: notif-pop 0.3s cubic-bezier(0.2, 0.9, 0.3, 1.15); }
.notif-dropdown > *, .notif-history-item { animation: notif-rise 0.36s cubic-bezier(0.2, 0.8, 0.2, 1) both; }
.notif-dropdown > :nth-child(1) { animation-delay: 80ms; }
.notif-dropdown > :nth-child(2) { animation-delay: 120ms; }
.notif-dropdown > :nth-child(3) { animation-delay: 160ms; }
.notif-dropdown > :nth-child(4) { animation-delay: 200ms; }
.notif-dropdown > :nth-child(5) { animation-delay: 240ms; }
.notif-dropdown > :nth-child(6) { animation-delay: 280ms; }
.notif-dropdown > :nth-child(7) { animation-delay: 320ms; }
.notif-dropdown > :nth-child(8) { animation-delay: 360ms; }
.notif-dropdown > :nth-child(9) { animation-delay: 400ms; }
.notif-dropdown > :nth-child(10) { animation-delay: 440ms; }
.notif-history-item:nth-child(1) { animation-delay: 200ms; }
.notif-history-item:nth-child(2) { animation-delay: 250ms; }
.notif-history-item:nth-child(3) { animation-delay: 300ms; }
.notif-history-item:nth-child(4) { animation-delay: 350ms; }
.notif-history-item:nth-child(5) { animation-delay: 400ms; }
.notif-history-item:nth-child(6) { animation-delay: 450ms; }
@keyframes notif-pop {
  from { opacity: 0; transform: scale(0.85) translateY(-6px); }
  to { opacity: 1; transform: none; }
}
@keyframes notif-rise {
  from { opacity: 0; transform: translateY(8px); }
  to { opacity: 1; transform: none; }
}
@keyframes notif-fade-in {
  from { opacity: 0; }
  to { opacity: 1; }
}
@media (prefers-reduced-motion: reduce) {
  .notif-dropdown, .notif-dropdown > *, .notif-history-item, .notif-backdrop, .notif-tail { animation: none; }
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

  /* dropdown แจ้งเตือนเป็นกล่องลอยใต้กระดิ่ง กว้างเกือบเต็มจอ ขยายออกจากตำแหน่งกระดิ่ง มีหางชี้กลับไปที่กระดิ่ง
     พื้นหลังมืด และยก header ขึ้นเหนือ tab bar ตอนเปิด
     กระดิ่งกว้าง 44px ชิดขวาที่ padding 8px: กึ่งกลางกระดิ่งอยู่ห่างขอบขวาจอ 30px กล่องเว้นขอบ 8px จุดเริ่มขยายจึงอยู่ที่ 100% - 22px */
  .app-header-open { z-index: 250; }
  /* กระดิ่งอยู่เหนือพื้นมืด เห็นชัดว่ากล่องมาจากปุ่มนี้ และกดอีกครั้งเพื่อปิดได้ */
  .app-header-open .notif-bell { position: relative; z-index: 3; background: var(--card); }
  .notif-backdrop {
    display: block;
    position: fixed;
    inset: 0;
    background: rgba(15, 18, 22, 0.5);
    z-index: 1;
    animation: notif-fade-in 0.25s ease;
  }
  .notif-dropdown {
    position: fixed;
    top: calc(var(--app-header-h) + env(safe-area-inset-top, 0px) + 6px);
    left: max(8px, env(safe-area-inset-left, 0px));
    right: max(8px, env(safe-area-inset-right, 0px));
    bottom: auto;
    width: auto;
    max-width: none;
    max-height: calc(100dvh - var(--app-header-h) - env(safe-area-inset-top, 0px) - var(--app-bottom-offset) - 12px);
    overflow-y: auto;
    overscroll-behavior: contain;
    border-radius: 20px;
    padding: 14px 16px 12px;
    box-shadow: 0 14px 40px rgba(0, 0, 0, 0.28);
    font-size: 0.95rem;
    z-index: 2;
    transform-origin: calc(100% - 22px) -8px;
  }
  .notif-tail {
    display: block;
    position: fixed;
    top: calc(var(--app-header-h) + env(safe-area-inset-top, 0px) - 1px);
    right: calc(max(8px, env(safe-area-inset-right, 0px)) + 15px);
    width: 14px;
    height: 14px;
    background: var(--card);
    border-left: 1px solid var(--line);
    border-top: 1px solid var(--line);
    border-radius: 3px 0 0 0;
    transform: rotate(45deg);
    z-index: 3;
    animation: notif-fade-in 0.2s ease 0.08s both;
  }
  .notif-dropdown-title { font-size: 1.15rem; }
  /* ทั้งกล่องเลื่อนได้อยู่แล้ว ไม่ให้รายการประวัติมีแถบเลื่อนซ้อนข้างใน */
  .notif-history-list { max-height: none; overflow: visible; }
  .notif-history-chip { font-size: 0.75rem; padding: 3px 9px; }
  .notif-dropdown-link { display: inline-block; padding: 12px 0 0; font-size: 0.95rem; }
}
</style>
