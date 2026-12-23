<script setup>
import { computed, nextTick, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ChevronRight, Lock, LogOut, Bell, BellOff, User, MapPin, Info } from '@lucide/vue'
import { authState, logout } from '../auth'
import { provinceState } from '../provinces'
import { themeState, setTheme } from '../theme'
import { usePushStatus } from '../pushStatus'
import ProvincePickerSheet from '../components/ProvincePickerSheet.vue'
import { t, localeState, setLocale, provinceName } from '../i18n'
import { RISK_GROUP_INFO } from '../authForm'

// หน้าตั้งค่า เปิดได้โดยไม่ต้อง login เพราะคนที่ไม่ได้ login ก็ต้องเปลี่ยนธีมได้
// ส่วนบัญชี (ข้อมูลส่วนตัว เปลี่ยนรหัสผ่าน ออกจากระบบ) แสดงเฉพาะตอน login แล้ว
// หน้าย่อยอยู่ที่ /settings/profile (SettingsProfileView.vue) และ /settings/password (SettingsPasswordView.vue)
const router = useRouter()

const avatarLetter = computed(() => (authState.user?.email || '?').charAt(0).toUpperCase())
const homeProvinceName = computed(
  () => provinceName(provinceState.list.find((p) => p.province_en === authState.user?.home_province)),
)
const profileProvinceText = computed(() => homeProvinceName.value || t('ยังไม่ได้ตั้งจังหวัดหลัก'))

// ธีม: ภาพตัวอย่างหน้าจอเล็กๆ ของแต่ละแบบ ใช้สีจริงของธีมนั้น (ค่าเดียวกับ --ground/--card/--ink/--line ใน main.css)
// "ตามระบบ" เป็นภาพครึ่งสว่างครึ่งมืด
const LIGHT = { ground: '#f6f4ef', card: '#ffffff', ink: '#16181d', line: '#e6e1d6' }
const DARK = { ground: '#0e1013', card: '#171a1f', ink: '#f3f4f6', line: '#272b33' }
// ภาษา: เขียนชื่อแต่ละภาษาด้วยภาษานั้นเอง (ไม่แปล) คนที่อ่านอีกภาษาไม่ออกก็ยังหาเจอ
const LANGUAGE_OPTIONS = [
  { id: 'th', label: 'ไทย' },
  { id: 'en', label: 'English' },
]

const THEME_OPTIONS = [
  { id: 'light', label: 'สว่าง', halves: [LIGHT, LIGHT] },
  { id: 'dark', label: 'มืด', halves: [DARK, DARK] },
  { id: 'system', label: 'ตามระบบ', halves: [LIGHT, DARK] },
]

// Web Push: watchedProvince ใช้เป็นจังหวัดเริ่มต้นตอนกดเปิดครั้งแรกเท่านั้น (home_province ถ้าตั้งไว้ ไม่งั้นจังหวัดที่ดูอยู่)
// หลังเปิดแล้ว จังหวัดที่ได้รับแจ้งเตือนจริงคือ push.pushedProvince (ค่าในฐานข้อมูล) เปลี่ยนได้จากแถว
// "จังหวัดที่แจ้งเตือน" และไม่เปลี่ยนตามจังหวัดที่ดู
const watchedProvince = computed(() => authState.user?.home_province || provinceState.selected)
const push = usePushStatus(watchedProvince)
const pushedProvinceName = computed(
  () => provinceName(provinceState.list.find((p) => p.province_en === push.pushedProvince.value)),
)
// ถ้าจังหวัดที่แจ้งเตือนไม่ตรงกับจังหวัดหลักในบัญชี ให้บอกไว้ใต้แถว ผู้ใช้จะรู้ว่าตั้งไว้คนละจังหวัด
// เช่นเปิด push ตอนเป็น guest แล้วค่อยล็อกอิน หรือเลือกจังหวัดอื่นไว้เอง ไม่เปลี่ยนให้อัตโนมัติ แค่บอก
// guest หรือยังไม่ตั้งจังหวัดหลักไม่มีอะไรให้เทียบ ไม่ต้องแสดง
const pushDiffersFromHome = computed(() => {
  const home = authState.user?.home_province
  return Boolean(home && push.pushedProvince.value && push.pushedProvince.value !== home)
})
const pushPickerOpen = ref(false)
const pushOn = computed(() => push.status.value === 'subscribed')
const pushToggleable = computed(() => ['subscribed', 'subscribable', 'checking'].includes(push.status.value))
const pushSub = computed(() => {
  switch (push.status.value) {
    case 'subscribed':
      return t('เปิดอยู่')
    case 'subscribable':
      return t('รับแจ้งเตือนแม้ไม่ได้เปิดแอปอยู่')
    case 'ios-not-installed':
      return t('ติดตั้งแอปลงหน้าจอโฮมก่อน (iOS รองรับเฉพาะแอปที่ติดตั้งแล้ว)')
    case 'denied':
      return t('ถูกปิดไว้ — ไปเปิดในการตั้งค่าการแจ้งเตือนของอุปกรณ์')
    case 'unsupported':
      return t('อุปกรณ์/เบราว์เซอร์นี้ยังไม่รองรับ')
    default:
      return t('กำลังตรวจสอบ...')
  }
})

function togglePush() {
  if (push.busy.value || push.status.value === 'checking') return
  pushToggledByUser = true
  if (pushOn.value) push.disable()
  else push.enable()
}

// เปิดการแจ้งเตือนสำเร็จจากการกดสวิตช์ (ไม่ใช่ตอนโหลดหน้าแล้วพบว่าเปิดอยู่): กระดิ่งในปุ่มสวิตช์สั่น
// และจุดเขียวกระเด็นออกรอบสวิตช์ ส่วนแถวจังหวัดที่แจ้งเตือนเลื่อนลงมาเองด้วย CSS
let pushToggledByUser = false
const pushCelebrate = ref(0)
watch(pushOn, (on) => {
  if (on && pushToggledByUser) pushCelebrate.value++
  pushToggledByUser = false
})
const BURST_DOTS = Array.from({ length: 10 }, (_, i) => {
  const a = (i / 10) * Math.PI * 2
  return { dx: `${(Math.cos(a) * 34).toFixed(1)}px`, dy: `${(Math.sin(a) * 34).toFixed(1)}px` }
})

// สลับภาษาแล้วหัวข้อในหน้าพลิกเข้ามาเป็นภาษาใหม่ (key เปลี่ยน = เล่นแอนิเมชันใหม่ ไม่เล่นตอนเปิดหน้า)
const langFlipKey = ref(0)
function pickLocale(id) {
  if (id === localeState.locale) return
  setLocale(id)
  langFlipKey.value++
}

// ออกจากระบบ: กดแล้วแถวกางลงมาถามยืนยันในตัว (ไม่ใช้ confirm() ของเบราว์เซอร์) กันเผลอกด
const logoutAsk = ref(false)
const logoutBusy = ref(false)
const logoutNoBtn = ref(null)
function askLogout() {
  logoutAsk.value = !logoutAsk.value
  if (logoutAsk.value) nextTick(() => logoutNoBtn.value?.focus({ preventScroll: true }))
}
async function handleLogout() {
  logoutBusy.value = true
  try {
    await logout()
    router.push('/')
  } finally {
    logoutBusy.value = false
  }
}
</script>

<template>
  <div class="settings-page">
    <div class="wrap">
      <h1 :key="'h' + langFlipKey" :class="{ 'lang-flip': langFlipKey > 0 }">{{ t('ตั้งค่า') }}</h1>

      <!-- บัญชี -->
      <div class="section">
        <div class="section-head">
          <h2 :key="langFlipKey" class="group-label" :class="{ 'lang-flip': langFlipKey > 0 }">{{ t('บัญชี') }}</h2>
          <p :key="langFlipKey" class="section-desc" :class="{ 'lang-flip': langFlipKey > 0 }">{{ t('ข้อมูลส่วนตัว จังหวัดหลัก และรหัสผ่าน') }}</p>
        </div>
        <section v-if="authState.user" class="group">
          <router-link to="/settings/profile" class="row row-profile">
            <span class="avatar" aria-hidden="true">
              {{ avatarLetter }}
              <span v-if="RISK_GROUP_INFO[authState.user.risk_group]" class="avatar-badge">
                <component :is="RISK_GROUP_INFO[authState.user.risk_group].icon" :size="11" :stroke-width="2.4" />
              </span>
            </span>
            <span class="row-text">
              <span class="row-title">{{ t('ข้อมูลส่วนตัว') }}</span>
              <span class="row-sub">{{ authState.user.email }}</span>
              <span class="profile-chips">
                <span v-if="authState.user.risk_group" class="profile-chip">
                  <component :is="RISK_GROUP_INFO[authState.user.risk_group]?.icon" :size="12" :stroke-width="2.2" aria-hidden="true" />{{ t('กลุ่ม{group}', { group: t(authState.user.risk_group) }) }}
                </span>
                <span class="profile-chip"><MapPin :size="12" :stroke-width="2.2" aria-hidden="true" />{{ profileProvinceText }}</span>
              </span>
            </span>
            <ChevronRight :size="20" :stroke-width="2" class="row-chevron" aria-hidden="true" />
          </router-link>
          <router-link to="/settings/password" class="row">
            <span class="row-icon-box" aria-hidden="true"><Lock :size="20" :stroke-width="2" class="row-icon" /></span>
            <span class="row-text"><span class="row-title">{{ t('เปลี่ยนรหัสผ่าน') }}</span></span>
            <ChevronRight :size="20" :stroke-width="2" class="row-chevron" aria-hidden="true" />
          </router-link>
        </section>
        <section v-else class="group guest-card">
        <div class="guest-head">
          <span class="avatar avatar-guest" aria-hidden="true"><User :size="24" :stroke-width="2" /></span>
          <span class="row-text">
            <span class="row-title">{{ t('ยังไม่ได้เข้าสู่ระบบ') }}</span>
            <span class="row-sub">{{ t('เข้าสู่ระบบเพื่อตั้งจังหวัดหลักและกลุ่มเสี่ยง ให้การแจ้งเตือนตรงกับคุณ') }}</span>
          </span>
        </div>
        <div class="guest-actions">
          <router-link to="/login" class="pill pill-primary">{{ t('เข้าสู่ระบบ') }}</router-link>
          <router-link to="/register" class="pill pill-outline">{{ t('สมัครสมาชิก') }}</router-link>
        </div>
        </section>
      </div>

      <!-- ธีม -->
      <div class="section">
        <div class="section-head">
          <h2 :key="langFlipKey" class="group-label" :class="{ 'lang-flip': langFlipKey > 0 }" id="theme-label">{{ t('ธีม') }}</h2>
          <p :key="langFlipKey" class="section-desc" :class="{ 'lang-flip': langFlipKey > 0 }">{{ t('"ตามระบบ" จะสลับสว่าง/มืดตามที่ตั้งไว้ในเครื่อง') }}</p>
        </div>
      <section class="group theme-group" role="radiogroup" aria-labelledby="theme-label">
        <button
          v-for="opt in THEME_OPTIONS"
          :key="opt.id"
          type="button"
          role="radio"
          class="theme-option"
          :class="{ active: themeState.preference === opt.id }"
          :aria-checked="themeState.preference === opt.id"
          @click="setTheme(opt.id)"
        >
          <span class="theme-preview" aria-hidden="true">
            <span
              v-for="(h, i) in opt.halves"
              :key="i"
              class="theme-half"
              :style="{ background: h.ground }"
            >
              <span class="theme-bar" :style="{ background: h.ink }"></span>
              <span class="theme-card" :style="{ background: h.card, borderColor: h.line }"></span>
              <span class="theme-card" :style="{ background: h.card, borderColor: h.line }"></span>
            </span>
          </span>
          <span class="theme-label">{{ t(opt.label) }}</span>
        </button>
      </section>
      </div>

      <!-- ภาษา -->
      <div class="section">
        <div class="section-head">
          <h2 :key="langFlipKey" class="group-label" :class="{ 'lang-flip': langFlipKey > 0 }" id="lang-label">{{ t('ภาษา') }}</h2>
          <p :key="langFlipKey" class="section-desc" :class="{ 'lang-flip': langFlipKey > 0 }">{{ t('สรุปรายวันและข้อความแจ้งเตือนจากระบบยังเป็นภาษาไทย') }}</p>
        </div>
        <section class="group lang-group" role="radiogroup" aria-labelledby="lang-label">
          <span class="lang-pill" :style="{ '--idx': LANGUAGE_OPTIONS.findIndex((o) => o.id === localeState.locale) }" aria-hidden="true"></span>
          <button
            v-for="opt in LANGUAGE_OPTIONS"
            :key="opt.id"
            type="button"
            role="radio"
            class="lang-option"
            :class="{ active: localeState.locale === opt.id }"
            :aria-checked="localeState.locale === opt.id"
            :lang="opt.id"
            @click="pickLocale(opt.id)"
          >{{ opt.label }}</button>
        </section>
      </div>

      <!-- การแจ้งเตือน -->
      <div class="section">
        <div class="section-head">
          <h2 :key="langFlipKey" class="group-label" :class="{ 'lang-flip': langFlipKey > 0 }">{{ t('การแจ้งเตือน') }}</h2>
          <p :key="langFlipKey" class="section-desc" :class="{ 'lang-flip': langFlipKey > 0 }">{{ t('แจ้งเตือนคุณภาพอากาศแม้ไม่ได้เปิดแอปอยู่') }}</p>
        </div>
        <div class="section-body">
      <section class="group">
        <div class="row row-static">
          <span class="row-icon-box" aria-hidden="true"><component :is="pushToggleable ? Bell : BellOff" :size="20" :stroke-width="2" class="row-icon" /></span>
          <span class="row-text">
            <span class="row-title" id="push-label">{{ t('รับการแจ้งเตือน') }}</span>
            <span class="row-sub">{{ pushSub }}</span>
          </span>
          <button
            v-if="pushToggleable"
            type="button"
            role="switch"
            class="switch"
            :class="{ on: pushOn }"
            :aria-checked="pushOn"
            aria-labelledby="push-label"
            :disabled="push.busy.value || push.status.value === 'checking'"
            @click="togglePush"
          >
            <span class="switch-knob">
              <Bell :key="pushCelebrate" :size="14" :stroke-width="2.4" :class="{ 'knob-bell-ring': pushCelebrate > 0 }" aria-hidden="true" />
            </span>
            <span v-if="pushCelebrate > 0" :key="'b' + pushCelebrate" class="switch-burst" aria-hidden="true">
              <i v-for="(d, i) in BURST_DOTS" :key="i" :style="{ '--dx': d.dx, '--dy': d.dy }"></i>
            </span>
          </button>
        </div>
        <div class="push-province-slot" :class="{ open: pushOn }" :inert="pushOn ? null : true">
        <div class="push-province-inner">
        <button
          type="button"
          class="row"
          aria-haspopup="dialog"
          :disabled="push.busy.value || !pushOn"
          @click="pushPickerOpen = true"
        >
          <span class="row-icon-box" aria-hidden="true"><MapPin :size="20" :stroke-width="2" class="row-icon" /></span>
          <span class="row-text">
            <span class="row-title">{{ t('จังหวัดที่แจ้งเตือน') }}</span>
            <span v-if="pushDiffersFromHome" class="row-sub">
              {{ t('ต่างจากจังหวัดหลัก ({name})', { name: homeProvinceName }) }}
            </span>
          </span>
          <span class="row-value">{{ pushedProvinceName || '—' }}</span>
          <ChevronRight :size="20" :stroke-width="2" class="row-chevron" aria-hidden="true" />
        </button>
        </div>
        </div>
      </section>
      <p v-if="push.errorMsg.value" class="push-error" role="alert">{{ push.errorMsg.value }}</p>
        </div>
      </div>

      <!-- ข้อมูล: หน้าเกี่ยวกับ แสดงทั้งตอน login และไม่ได้ login -->
      <div class="section">
        <div class="section-head">
          <h2 :key="langFlipKey" class="group-label" :class="{ 'lang-flip': langFlipKey > 0 }">{{ t('ข้อมูล') }}</h2>
          <p :key="langFlipKey" class="section-desc" :class="{ 'lang-flip': langFlipKey > 0 }">{{ t('วิธีพยากรณ์ แหล่งข้อมูล และวิธีอ่านหน้าจอ') }}</p>
        </div>
        <section class="group">
          <router-link to="/settings/about" class="row">
            <span class="row-icon-box" aria-hidden="true"><Info :size="20" :stroke-width="2" class="row-icon" /></span>
            <span class="row-text">
              <span class="row-title">{{ t('เกี่ยวกับ DustCast24') }}</span>
              <span class="row-sub">{{ t('วิธีพยากรณ์ แหล่งข้อมูล และวิธีอ่านหน้าจอ') }}</span>
            </span>
            <ChevronRight :size="20" :stroke-width="2" class="row-chevron" aria-hidden="true" />
          </router-link>
        </section>
      </div>

      <!-- ออกจากระบบ: แยกเป็นการ์ดไว้ล่างสุด จะได้ไม่เผลอกด -->
      <div v-if="authState.user" class="section section-logout">
        <div class="section-head" aria-hidden="true"></div>
      <section class="group logout-group" :class="{ ask: logoutAsk }">
        <button type="button" class="row row-danger" :aria-expanded="logoutAsk" aria-controls="logout-confirm" @click="askLogout">
          <LogOut :size="20" :stroke-width="2" aria-hidden="true" class="logout-icon" />
          <span class="row-title">{{ t('ออกจากระบบ') }}</span>
        </button>
        <div id="logout-confirm" class="logout-confirm" :inert="logoutAsk ? null : true">
          <div class="logout-confirm-inner">
            <p>{{ t('ออกจากระบบบัญชี {email} ใช่ไหม การแจ้งเตือนบนเครื่องนี้จะกลับไปใช้แบบผู้ใช้ทั่วไป', { email: authState.user.email }) }}</p>
            <div class="logout-btns">
              <button ref="logoutNoBtn" type="button" class="logout-no" @click="logoutAsk = false">{{ t('ยกเลิก') }}</button>
              <button type="button" class="logout-yes" :disabled="logoutBusy" @click="handleLogout">{{ t('ออกจากระบบ') }}</button>
            </div>
          </div>
        </div>
      </section>
      </div>

      <p class="footer">{{ t('DustCast24 พยากรณ์ PM2.5 ภาคอีสาน') }}</p>
    </div>

    <ProvincePickerSheet
      :open="pushPickerOpen"
      :selected="push.pushedProvince.value || ''"
      @select="push.changeProvince"
      @close="pushPickerOpen = false"
    />
  </div>
</template>

<style scoped>
/* สีมาจาก :root ใน main.css (ชุดเดียวกับหน้าแจ้งเตือนและหน้าย่อยของตั้งค่า) */
.settings-page {
  min-height: 100vh;
  padding: var(--app-top-offset) 16px calc(var(--app-bottom-offset) + 24px);
  background: var(--ground);
  color: var(--ink);
}
.wrap {
  max-width: 480px;
  margin: 0 auto;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
h1 { font-size: 1.6rem; font-weight: 700; line-height: 1.3; margin: 0 0 4px; }

.group-label {
  margin: 10px 0 0 8px;
  font-size: 0.8rem;
  font-weight: 600;
  color: var(--muted);
}
.group {
  background: var(--card);
  border: 1px solid var(--line);
  border-radius: 24px;
  overflow: hidden;
}

/* แถวรายการ */
.row {
  width: 100%;
  box-sizing: border-box;
  min-height: 56px;
  padding: 10px 16px;
  display: flex;
  align-items: center;
  gap: 12px;
  border: 0;
  background: transparent;
  color: var(--ink);
  font-family: inherit;
  text-align: left;
  text-decoration: none;
  cursor: pointer;
}
.row + .row { border-top: 1px solid var(--line); }
.row:not(.row-static):hover { background: var(--track); }
.row-static { cursor: default; min-height: 64px; }
.row-profile { min-height: 68px; }
/* แถวข้อมูลส่วนตัว: ป้ายไอคอนกลุ่มเสี่ยงที่มุมวงตัวอักษร และชิปกลุ่มกับจังหวัดหลักใต้อีเมล */
.avatar { position: relative; }
.row-profile .avatar { width: 44px; height: 44px; font-size: 1.05rem; }
.avatar-badge {
  position: absolute; right: -3px; bottom: -3px; width: 20px; height: 20px; border-radius: 50%;
  display: grid; place-items: center; background: var(--card); color: var(--ink); box-shadow: 0 0 0 2px var(--line);
}
.profile-chips { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 4px; }
.profile-chip {
  display: inline-flex; align-items: center; gap: 4px; padding: 2px 9px; border-radius: 999px;
  background: var(--track); color: var(--muted); font-size: 0.74rem; font-weight: 600;
}
.row-icon { flex-shrink: 0; }
/* ไอคอนหน้าแถวอยู่ในกล่องมุมมน ชี้เมาส์หรือแตะแล้วกล่องเป็นสีฟ้า ลูกศรขวาขยับไปข้างหน้า กดแล้วแถวยุบนิดหนึ่ง */
.row-icon-box {
  flex-shrink: 0; width: 34px; height: 34px; border-radius: 10px; display: grid; place-items: center;
  background: var(--track); color: var(--ink); transition: background 0.2s ease, color 0.2s ease;
}
.row:not(.row-static) { transition: background 0.2s ease, transform 0.12s ease; }
.row:not(.row-static):not(:disabled):active { transform: scale(0.985); }
.row:not(.row-static):not(:disabled):hover .row-icon-box,
.row:not(.row-static):focus-visible .row-icon-box { background: var(--accent); color: #fff; }
.row-chevron { transition: transform 0.25s cubic-bezier(0.34, 1.56, 0.64, 1); }
.row:not(:disabled):hover .row-chevron,
.row:focus-visible .row-chevron { transform: translateX(4px); }
.row-chevron { flex-shrink: 0; color: var(--muted); }
:root[data-theme="dark"] .row:not(.row-static):not(:disabled):hover .row-icon-box { color: #0e1013; }
.row-text { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 2px; }
.row-title { font-size: 0.95rem; font-weight: 500; }
.row-sub { font-size: 0.8rem; color: var(--muted); line-height: 1.45; overflow-wrap: anywhere; }
.row-value { flex-shrink: 0; font-size: 0.9rem; color: var(--muted); }
.row:disabled { opacity: 0.6; cursor: default; }
.row-danger { color: var(--danger); }
.row-danger .row-title { font-weight: 600; }

.avatar {
  width: 36px;
  height: 36px;
  flex-shrink: 0;
  border-radius: 50%;
  background: var(--ink);
  color: var(--card);
  display: flex;
  align-items: center;
  justify-content: center;
  font-family: var(--font-display);
  font-weight: 600;
  font-size: 0.95rem;
}

/* ยังไม่ login */
.guest-card { padding: 20px; display: flex; flex-direction: column; gap: 14px; }
.guest-head { display: flex; align-items: center; gap: 14px; }
.avatar-guest { width: 52px; height: 52px; background: var(--track); color: var(--muted); }
.guest-actions { display: flex; gap: 8px; }
.pill {
  flex: 1;
  min-height: 48px;
  box-sizing: border-box;
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: 24px;
  border: 1.5px solid transparent;
  text-decoration: none;
  font-size: 0.95rem;
  font-weight: 600;
}
.pill-primary { background: var(--ink); color: var(--card); border-color: var(--ink); }
.pill-outline { color: var(--ink); border-color: var(--line); }

/* ธีม */
.theme-group {
  padding: 12px;
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 10px;
}
.theme-option {
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--muted);
  font-family: inherit;
  cursor: pointer;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
}
.theme-preview {
  width: 100%;
  height: 76px;
  box-sizing: border-box;
  display: flex;
  overflow: hidden;
  border-radius: 14px;
  border: 1.5px solid var(--line);
}
.theme-option.active .theme-preview { border: 2.5px solid var(--accent); }
.theme-half { flex: 1; display: flex; flex-direction: column; gap: 4px; padding: 6px; }
.theme-bar { height: 6px; width: 60%; border-radius: 3px; }
.theme-card { height: 14px; border-radius: 4px; border: 1px solid; }
.theme-label { font-size: 0.875rem; font-weight: 500; }
.theme-option.active .theme-label { color: var(--ink); font-weight: 700; }

/* ภาษา: ปุ่มแบ่ง 2 ช่อง (หน้าตาเหมือน .segmented ในหน้าข้อมูลส่วนตัว) */
.lang-group {
  position: relative;
  display: flex;
  gap: 4px;
  padding: 4px;
  background: var(--track);
  border-color: transparent;
}
.lang-option {
  flex: 1;
  min-height: 44px;
  border: 0;
  border-radius: 20px;
  background: transparent;
  color: var(--muted);
  font-family: inherit;
  font-size: 0.95rem;
  font-weight: 600;
  cursor: pointer;
}
.lang-option { position: relative; transition: color 0.25s ease; }
.lang-option.active { color: var(--card); }
/* แคปซูลทึบใต้ภาษาที่เลือก เลื่อนไปหาปุ่มใหม่แทนการเปลี่ยนสีทันที */
.lang-pill {
  position: absolute; top: 4px; bottom: 4px; left: 4px; width: calc((100% - 12px) / 2);
  border-radius: 20px; background: var(--ink);
  transform: translateX(calc(var(--idx, 0) * (100% + 4px)));
  transition: transform 0.4s cubic-bezier(0.34, 1.3, 0.64, 1);
}
.lang-flip { animation: lang-flip-in 0.45s cubic-bezier(0.2, 0.8, 0.2, 1); transform-origin: 50% 0; }
@keyframes lang-flip-in { from { opacity: 0; transform: perspective(400px) rotateX(70deg); } }

/* สวิตช์ */
.switch {
  width: 52px;
  height: 32px;
  flex-shrink: 0;
  padding: 3px;
  box-sizing: border-box;
  border: 0;
  border-radius: 16px;
  background: var(--track);
  display: flex;
  justify-content: flex-start;
  cursor: pointer;
  transition: background 0.2s ease;
}
.switch { position: relative; }
.switch.on { background: #16a34a; justify-content: flex-end; }
:root[data-theme="dark"] .switch.on { background: #22c55e; }
.switch:disabled { opacity: 0.6; cursor: default; }
.switch-knob {
  width: 26px;
  height: 26px;
  border-radius: 50%;
  background: #ffffff;
  box-shadow: 0 1px 3px rgba(0, 0, 0, 0.25);
  display: grid;
  place-items: center;
  color: #9ca3af;
  transition: color 0.3s ease;
}
.switch.on .switch-knob { color: #16a34a; }
.knob-bell-ring { transform-origin: 50% 10%; animation: knob-bell-ring 0.7s ease 0.1s; }
@keyframes knob-bell-ring {
  15% { transform: rotate(18deg); } 30% { transform: rotate(-16deg); } 45% { transform: rotate(12deg); }
  60% { transform: rotate(-8deg); } 75% { transform: rotate(4deg); }
}
.switch-burst { position: absolute; top: 50%; left: 50%; pointer-events: none; }
.switch-burst i {
  position: absolute; width: 6px; height: 6px; margin: -3px; border-radius: 50%; background: #16a34a;
  animation: switch-burst 0.7s ease-out forwards;
}
@keyframes switch-burst { to { transform: translate(var(--dx), var(--dy)) scale(0.3); opacity: 0; } }
/* แถวจังหวัดที่แจ้งเตือนเลื่อนลง/หุบตามสวิตช์ (อยู่ใน DOM ตลอด ตอนหุบใช้ inert) */
.push-province-slot { display: grid; grid-template-rows: 0fr; transition: grid-template-rows 0.35s cubic-bezier(0.2, 0.8, 0.2, 1); }
.push-province-slot.open { grid-template-rows: 1fr; }
.push-province-inner { overflow: hidden; min-height: 0; }
.push-province-slot.open .push-province-inner { border-top: 1px solid var(--line); }
/* ออกจากระบบ: กล่องยืนยันกางลงมาใต้แถว */
.logout-confirm { display: grid; grid-template-rows: 0fr; transition: grid-template-rows 0.35s cubic-bezier(0.2, 0.8, 0.2, 1); }
.logout-group.ask .logout-confirm { grid-template-rows: 1fr; }
.logout-confirm-inner { overflow: hidden; min-height: 0; }
.logout-confirm p { margin: 0; padding: 0 16px 10px; font-size: 0.85rem; color: var(--muted); line-height: 1.5; }
.logout-btns { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; padding: 0 16px 14px; }
.logout-btns button {
  min-height: 44px; border-radius: 999px; font-family: inherit; font-size: 0.92rem; font-weight: 600; cursor: pointer;
  border: 1.5px solid var(--line); background: transparent; color: var(--ink);
}
.logout-btns .logout-yes { background: #b42318; border-color: #b42318; color: #fff; }
.logout-btns button:disabled { opacity: 0.6; cursor: default; }
.logout-btns button:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.logout-icon { transition: transform 0.3s ease; }
.logout-group.ask .logout-icon { transform: translateX(3px); }
@media (prefers-reduced-motion: reduce) {
  .row-icon-box, .row:not(.row-static), .row-chevron, .lang-option, .lang-pill, .switch-knob,
  .push-province-slot, .logout-confirm, .logout-icon { transition: none; }
  .lang-flip, .knob-bell-ring, .switch-burst i { animation: none; }
  .switch-burst { display: none; }
}

.push-error { margin: 0 0 0 8px; font-size: 0.8rem; color: var(--danger); }

/* แต่ละกลุ่ม: มือถือให้หัวข้ออยู่เหนือการ์ด จอกว้างให้หัวข้อกับคำอธิบายอยู่ซ้าย การ์ดอยู่ขวา (ดู media query ข้างล่าง) */
.section { display: flex; flex-direction: column; gap: 10px; }
.section-body { display: flex; flex-direction: column; gap: 10px; min-width: 0; }
.section-desc { display: none; margin: 4px 0 0; font-size: 0.85rem; color: var(--muted); line-height: 1.5; }
.section-logout { margin-top: 14px; }
.section-logout .section-head { display: none; }

.footer { margin: 8px 0 0; text-align: center; font-size: 0.75rem; color: var(--muted); }

/* จอใหญ่: แบ่งเป็น 2 คอลัมน์ ไม่อัดอยู่กลางจอ */
@media (min-width: 900px) {
  .wrap { max-width: 880px; gap: 0; }
  h1 { font-size: 1.9rem; margin-bottom: 16px; }
  .section {
    display: grid;
    grid-template-columns: 240px minmax(0, 1fr);
    gap: 40px;
    padding: 28px 0;
    /* เส้นคั่นกลุ่มเข้มกว่า --line (ซึ่งจางเกินบนพื้น --ground) ผสมจาก --ink จึงใช้ได้ทั้งธีมสว่างและมืด */
    border-top: 1px solid color-mix(in srgb, var(--ink) 20%, var(--ground));
  }
  .section > .group,
  .section-body { min-width: 0; }
  .section-head { padding-top: 4px; }
  .group-label { margin: 0; font-size: 1rem; color: var(--ink); }
  .section-desc { display: block; }
  .section-logout { margin-top: 0; }
  .section-logout .section-head { display: block; }
  .theme-group { padding: 16px; gap: 16px; }
  .theme-preview { height: 104px; }
  .footer { margin-top: 24px; }
}

.row:focus-visible,
.pill:focus-visible,
.theme-option:focus-visible,
.lang-option:focus-visible,
.switch:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}
.row:focus-visible { outline-offset: -2px; }
</style>
