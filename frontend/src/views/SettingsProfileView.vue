<script setup>
import { computed, onUnmounted, ref, watch, watchEffect } from 'vue'
import { LocateFixed, Check, ChevronDown, ChevronLeft, TriangleAlert, Mail, Cake, MapPin } from '@lucide/vue'
import { authState, updateProfile } from '../auth'
import { provinceState } from '../provinces'
import ProvincePickerSheet from '../components/ProvincePickerSheet.vue'
import RiskGroupCards from '../components/RiskGroupCards.vue'
import { EMAIL_LOOKS_VALID, RISK_GROUP_INFO, wait } from '../authForm'
import { t, provinceName } from '../i18n'

const FAR_THRESHOLD_KM = 200
// ค้างแถบบันทึกสีเขียว "บันทึกแล้ว" ไว้ก่อนแถบเลื่อนหายไป
const SAVED_HOLD_MS = 1400

const email = ref('')
const riskGroup = ref('ทั่วไป')
const age = ref('')
const homeProvince = ref('')
const profileError = ref('')
const saveState = ref('idle') // idle | loading | success
const shaking = ref(false)
const geoLocating = ref(false)
const geoMessage = ref('')
const pickerOpen = ref(false)

function resetForm() {
  const u = authState.user
  if (!u) return
  email.value = u.email
  riskGroup.value = u.risk_group
  age.value = u.age ?? ''
  homeProvince.value = u.home_province || ''
}
watchEffect(resetForm)

const homeProvinceName = computed(
  () => provinceName(provinceState.list.find((p) => p.province_en === homeProvince.value)),
)
const emailOk = computed(() => EMAIL_LOOKS_VALID.test(email.value.trim()))
const avatarLetter = computed(() => (email.value || authState.user?.email || '?').charAt(0).toUpperCase())

// มีค่าที่ต่างจากที่บันทึกไว้ไหม: แถบบันทึกลอยขึ้นมาเฉพาะตอนนี้ แก้กลับเป็นค่าเดิมแถบก็หายเอง
const dirty = computed(() => {
  const u = authState.user
  if (!u) return false
  return email.value !== u.email
    || riskGroup.value !== u.risk_group
    || String(age.value ?? '') !== String(u.age ?? '')
    || homeProvince.value !== (u.home_province || '')
})
const saveBarOpen = computed(() => dirty.value || saveState.value !== 'idle')

// ชิปบนหัวการ์ดเด้งเมื่อค่าเปลี่ยน (key เปลี่ยน = เล่นแอนิเมชันใหม่)
const groupBump = ref(0)
const provinceBump = ref(0)
watch(riskGroup, () => { groupBump.value++ })
watch(homeProvince, () => { provinceBump.value++ })
// ช่องจังหวัดหลักกะพริบและหมุดตกลงมา เมื่อ "ใช้ตำแหน่งปัจจุบัน" เลือกจังหวัดให้
const provinceFlash = ref(0)

function shake() {
  shaking.value = false
  requestAnimationFrame(() => { shaking.value = true })
}

let saveSeq = 0
async function handleSaveProfile() {
  if (!dirty.value || saveState.value !== 'idle') return
  const seq = ++saveSeq
  profileError.value = ''
  saveState.value = 'loading'
  try {
    await updateProfile({
      email: email.value,
      risk_group: riskGroup.value,
      age: age.value ? Number(age.value) : null,
      home_province: homeProvince.value || null,
    })
    saveState.value = 'success'
    await wait(SAVED_HOLD_MS)
    if (seq === saveSeq) saveState.value = 'idle'
  } catch (e) {
    saveState.value = 'idle'
    profileError.value = e.message
    shake()
  }
}
function discardChanges() {
  profileError.value = ''
  resetForm()
}
onUnmounted(() => { saveSeq++ })

function haversineKm(lat1, lon1, lat2, lon2) {
  const R = 6371
  const dLat = (lat2 - lat1) * Math.PI / 180
  const dLon = (lon2 - lon1) * Math.PI / 180
  const a = Math.sin(dLat / 2) ** 2
    + Math.cos(lat1 * Math.PI / 180) * Math.cos(lat2 * Math.PI / 180) * Math.sin(dLon / 2) ** 2
  return R * 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a))
}

function handleUseLocation() {
  geoMessage.value = ''
  if (!navigator.geolocation) {
    geoMessage.value = t('เบราว์เซอร์นี้ไม่รองรับการระบุตำแหน่ง — เลือกจังหวัดเองจากรายการได้เลย')
    return
  }
  geoLocating.value = true
  navigator.geolocation.getCurrentPosition(
    (pos) => {
      geoLocating.value = false
      const { latitude, longitude } = pos.coords
      let nearest = null
      for (const p of provinceState.list) {
        const d = haversineKm(latitude, longitude, p.lat, p.lon)
        if (!nearest || d < nearest.d) nearest = { p, d }
      }
      if (!nearest) {
        geoMessage.value = t('ยังโหลดรายชื่อจังหวัดไม่เสร็จ ลองใหม่อีกครั้ง')
        return
      }
      homeProvince.value = nearest.p.province_en
      provinceFlash.value++
      geoMessage.value = nearest.d > FAR_THRESHOLD_KM
        ? t('ตรวจพบตำแหน่งห่างจาก{name}ประมาณ {km} กม. (อาจอยู่นอกภาคอีสาน) ตรวจสอบให้แน่ใจก่อนกดบันทึก', { name: provinceName(nearest.p), km: Math.round(nearest.d) })
        : t('เลือก{name}ให้แล้ว (ใกล้ตำแหน่งปัจจุบันที่สุด) กด "บันทึก" เพื่อยืนยัน', { name: provinceName(nearest.p) })
    },
    (err) => {
      geoLocating.value = false
      geoMessage.value = err.code === err.PERMISSION_DENIED
        ? t('ไม่ได้รับอนุญาตให้เข้าถึงตำแหน่ง — เลือกจังหวัดเองจากรายการได้เลย')
        : t('ไม่สามารถระบุตำแหน่งได้ตอนนี้ ลองใหม่อีกครั้งหรือเลือกจังหวัดเอง')
    },
    { timeout: 10000 },
  )
}

</script>

<template>
  <div class="settings-sub-page">
    <div class="wrap">
      <router-link to="/settings" class="back-link">
        <ChevronLeft :size="22" :stroke-width="2" aria-hidden="true" />
        {{ t('ตั้งค่า') }}
      </router-link>
      <h1>{{ t('ข้อมูลส่วนตัว') }}</h1>

      <!-- หัวการ์ด: สรุปค่าที่กำลังตั้ง เปลี่ยนตามฟอร์มทันที (ยังไม่บันทึกก็เห็นผล) -->
      <section class="profile-head" aria-live="polite">
        <span class="profile-avatar" aria-hidden="true">
          {{ avatarLetter }}
          <span class="profile-badge"><component :is="RISK_GROUP_INFO[riskGroup]?.icon" :size="13" :stroke-width="2.2" /></span>
        </span>
        <span class="profile-head-text">
          <span class="profile-email">{{ email || authState.user?.email }}</span>
          <span class="profile-chips">
            <span :key="'g' + groupBump" class="profile-chip" :class="{ bump: groupBump > 0 }">
              <component :is="RISK_GROUP_INFO[riskGroup]?.icon" :size="12" :stroke-width="2.2" aria-hidden="true" />{{ t('กลุ่ม{group}', { group: t(riskGroup) }) }}
            </span>
            <span :key="'p' + provinceBump" class="profile-chip" :class="{ bump: provinceBump > 0 }">
              <MapPin :size="12" :stroke-width="2.2" aria-hidden="true" />{{ homeProvinceName || t('ยังไม่ได้ตั้งจังหวัดหลัก') }}
            </span>
          </span>
        </span>
      </section>

      <form class="card form" :class="{ shake: shaking }" @submit.prevent="handleSaveProfile" @animationend="shaking = false">
        <label class="field">
          <span class="field-label">{{ t('อีเมล') }}</span>
          <span class="iw">
            <Mail class="lead-ic" :size="18" :stroke-width="2" aria-hidden="true" />
            <input v-model="email" type="email" required autocomplete="email" />
            <span class="tick" :class="{ on: emailOk }" aria-hidden="true"><Check :size="14" :stroke-width="3" /></span>
          </span>
        </label>

        <div class="field">
          <span class="field-label">{{ t('กลุ่มความเสี่ยง') }}</span>
          <RiskGroupCards v-model="riskGroup" :label="t('กลุ่มความเสี่ยง')" />
        </div>

        <label class="field">
          <span class="field-label">{{ t('อายุ') }}</span>
          <span class="iw">
            <Cake class="lead-ic" :size="18" :stroke-width="2" aria-hidden="true" />
            <input v-model="age" type="number" min="1" max="120" inputmode="numeric" />
          </span>
        </label>

        <div class="field">
          <span class="field-label" id="home-province-label">{{ t('จังหวัดหลัก') }}</span>
          <button
            :key="'f' + provinceFlash"
            type="button"
            class="field-btn"
            :class="{ flash: provinceFlash > 0 }"
            aria-haspopup="dialog"
            aria-labelledby="home-province-label"
            @click="pickerOpen = true"
          >
            <MapPin class="field-btn-ic" :size="18" :stroke-width="2" aria-hidden="true" />
            <span class="field-btn-text" :class="{ placeholder: !homeProvinceName }">{{ homeProvinceName || t('ไม่ระบุ') }}</span>
            <ChevronDown :size="20" :stroke-width="2" aria-hidden="true" />
          </button>
          <span class="hint">{{ t('กระดิ่งแจ้งเตือนจะเฝ้าจังหวัดนี้ แยกจากจังหวัดที่กำลังดูพยากรณ์') }}</span>
          <button type="button" class="pill-btn" :class="{ busy: geoLocating }" :disabled="geoLocating" @click="handleUseLocation">
            <span class="radar" aria-hidden="true"><LocateFixed :size="18" :stroke-width="2" /></span>
            {{ geoLocating ? t('กำลังค้นหา...') : t('ใช้ตำแหน่งปัจจุบัน') }}
          </button>
          <span v-if="geoMessage" class="hint">{{ geoMessage }}</span>
        </div>

        <div class="msg-slot" :class="{ on: profileError }">
          <div class="msg-slot-inner">
            <p v-if="profileError" class="msg msg-error" role="alert"><TriangleAlert :size="18" :stroke-width="2" aria-hidden="true" />{{ profileError }}</p>
          </div>
        </div>
      </form>
    </div>

    <!-- แถบบันทึก: ลอยขึ้นจากด้านล่างเมื่อมีการแก้ไข แทนปุ่มบันทึกที่ค้างไว้ตลอด -->
    <div class="save-bar" :class="{ open: saveBarOpen, saved: saveState === 'success' }" :inert="saveBarOpen ? null : true">
      <span class="save-bar-text" role="status" aria-live="polite">
        {{ saveState === 'success' ? t('บันทึกข้อมูลเรียบร้อยแล้ว') : t('มีการเปลี่ยนแปลงที่ยังไม่บันทึก') }}
      </span>
      <button v-if="saveState !== 'success'" type="button" class="save-bar-undo" :disabled="saveState === 'loading'" @click="discardChanges">{{ t('ยกเลิก') }}</button>
      <button type="button" class="save-bar-save" :disabled="saveState !== 'idle'" @click="handleSaveProfile">
        <span v-if="saveState === 'loading'" class="spin" aria-hidden="true"></span>
        <svg v-else-if="saveState === 'success'" class="save-check" viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M20 6 9 17l-5-5" /></svg>
        {{ saveState === 'loading' ? t('กำลังบันทึก...') : saveState === 'success' ? t('บันทึกแล้ว') : t('บันทึก') }}
      </button>
    </div>

    <ProvincePickerSheet
      :open="pickerOpen"
      :selected="homeProvince"
      allow-none
      @select="homeProvince = $event"
      @close="pickerOpen = false"
    />
  </div>
</template>

<style scoped>
/* สีมาจาก :root ใน main.css (ชุดเดียวกับหน้าอื่น) */
.settings-sub-page {
  min-height: 100vh;
  /* เผื่อที่ด้านล่างให้แถบบันทึกที่ลอยอยู่ไม่บังช่องสุดท้าย */
  padding: var(--app-top-offset) 16px calc(var(--app-bottom-offset) + 104px);
  background: var(--ground);
  color: var(--ink);
}

.wrap {
  max-width: 480px;
  margin: 0 auto;
  display: flex;
  flex-direction: column;
  gap: 16px;
}

h1 { font-size: 1.6rem; font-weight: 700; line-height: 1.3; margin: 0; }

.card {
  background: var(--card);
  border: 1px solid var(--line);
  border-radius: 24px;
  padding: 20px;
}

.back-link {
  align-self: flex-start;
  min-height: 44px;
  display: inline-flex;
  align-items: center;
  gap: 2px;
  margin: -8px 0 -8px -6px;
  padding-right: 8px;
  color: var(--muted);
  text-decoration: none;
  font-size: 0.95rem;
  font-weight: 600;
}
.back-link:hover { color: var(--ink); }

.form { display: flex; flex-direction: column; gap: 16px; }

.field { display: flex; flex-direction: column; gap: 8px; }
.field-label { font-size: 0.9rem; font-weight: 600; color: var(--ink); }
.hint { font-size: 0.8rem; color: var(--muted); line-height: 1.5; }

input {
  width: 100%;
  min-height: 52px;
  padding: 0 44px;
  border: 1.5px solid var(--line);
  border-radius: 14px;
  background: var(--card);
  color: var(--ink);
  font-family: inherit;
  font-size: 1rem; /* ตัวอักษรอย่างน้อย 16px กัน iOS ซูมเข้าตอนแตะช่องพิมพ์ */
}
input:focus-visible,
.field-btn:focus-visible,
.pill-btn:focus-visible,
.back-link:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}

.field-btn {
  min-height: 52px;
  padding: 0 16px 0 14px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  border: 1.5px solid var(--line);
  border-radius: 14px;
  background: var(--card);
  color: var(--ink);
  font-family: inherit;
  font-size: 1rem;
  text-align: left;
  cursor: pointer;
}
.field-btn .placeholder { color: var(--muted); }

.pill-btn {
  align-self: flex-start;
  min-height: 44px;
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding: 0 16px;
  border: 1.5px solid var(--line);
  border-radius: 22px;
  background: transparent;
  color: var(--ink);
  font-family: inherit;
  font-size: 0.9rem;
  font-weight: 600;
  cursor: pointer;
}
.pill-btn:disabled { opacity: 0.6; cursor: default; }

.msg {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  margin: 0;
  padding: 12px 14px;
  border-radius: 14px;
  font-size: 0.9rem;
  line-height: 1.5;
}
.msg > svg { flex-shrink: 0; margin-top: 2px; }
.msg-success { background: var(--success-bg); color: var(--success-ink); }
.msg-error { background: var(--warn-bg); color: var(--danger); border: 1px solid var(--danger-line); }

/* หัวการ์ดโปรไฟล์ */
.profile-head {
  display: flex; align-items: center; gap: 14px; padding: 16px;
  background: var(--card); border: 1px solid var(--line); border-radius: 24px;
}
.profile-avatar {
  position: relative; flex-shrink: 0; width: 56px; height: 56px; border-radius: 50%;
  display: grid; place-items: center; background: var(--ink); color: var(--card);
  font-family: var(--font-display); font-weight: 600; font-size: 1.35rem;
}
.profile-badge {
  position: absolute; right: -4px; bottom: -4px; width: 24px; height: 24px; border-radius: 50%;
  display: grid; place-items: center; background: var(--card); color: var(--ink); box-shadow: 0 0 0 2px var(--line);
}
.profile-head-text { display: flex; flex-direction: column; gap: 6px; min-width: 0; }
.profile-email { font-weight: 700; font-size: 0.98rem; overflow-wrap: anywhere; }
.profile-chips { display: flex; flex-wrap: wrap; gap: 6px; }
.profile-chip {
  display: inline-flex; align-items: center; gap: 4px; padding: 2px 9px; border-radius: 999px;
  background: var(--track); color: var(--muted); font-size: 0.75rem; font-weight: 600;
}
.profile-chip.bump { animation: profile-bump 0.45s cubic-bezier(0.34, 1.56, 0.64, 1); }
@keyframes profile-bump { 40% { transform: scale(1.15); } }

/* ช่องกรอกมีไอคอนนำหน้า (เด้งเป็นสีฟ้าตอนแตะ) แบบเดียวกับหน้าสมัครสมาชิก */
.iw { position: relative; display: block; }
.lead-ic {
  position: absolute; left: 14px; top: 50%; transform: translateY(-50%); color: var(--muted); pointer-events: none;
  transition: color 0.2s ease, transform 0.3s cubic-bezier(0.34, 1.56, 0.64, 1);
}
.iw:focus-within .lead-ic { color: var(--accent); transform: translateY(-50%) scale(1.15); }
.tick {
  position: absolute; right: 14px; top: 50%; width: 24px; height: 24px; border-radius: 50%;
  display: grid; place-items: center; background: var(--success-bg); color: var(--success-ink);
  transform: translateY(-50%) scale(0); transition: transform 0.35s cubic-bezier(0.34, 1.56, 0.64, 1); pointer-events: none;
}
.tick.on { transform: translateY(-50%) scale(1); }
.field-btn-ic { color: var(--muted); flex-shrink: 0; }
.field-btn-text { flex: 1; min-width: 0; margin-left: 4px; }
/* "ใช้ตำแหน่งปัจจุบัน" เลือกจังหวัดให้: ช่องกะพริบสีฟ้า หมุดตกลงมา */
.field-btn.flash { animation: field-flash 1s ease; }
.field-btn.flash .field-btn-ic { color: var(--accent); animation: pin-drop 0.6s cubic-bezier(0.34, 1.56, 0.64, 1); }
@keyframes field-flash {
  0% { background: color-mix(in srgb, var(--accent) 22%, var(--card)); border-color: var(--accent); }
  100% { background: var(--card); }
}
@keyframes pin-drop { 0% { transform: translateY(-10px); opacity: 0; } 60% { transform: translateY(2px); opacity: 1; } }
/* วงเรดาร์รอบไอคอนระหว่างค้นหาตำแหน่ง */
.radar { position: relative; display: inline-grid; place-items: center; }
.radar::before, .radar::after {
  content: ""; position: absolute; inset: 0; border-radius: 50%; border: 2px solid var(--accent); opacity: 0;
}
.pill-btn.busy .radar::before { animation: radar 1.2s ease-out infinite; }
.pill-btn.busy .radar::after { animation: radar 1.2s ease-out 0.6s infinite; }
@keyframes radar { from { transform: scale(0.6); opacity: 0.9; } to { transform: scale(2.2); opacity: 0; } }

/* ข้อความผิดพลาดเลื่อนลงมา (ชดเชย gap ของฟอร์มตอนว่างด้วย margin ติดลบ) และการ์ดสั่นเมื่อบันทึกไม่ผ่าน */
.msg-slot { display: grid; grid-template-rows: 0fr; margin-top: -16px; transition: grid-template-rows 0.3s ease, margin-top 0.3s ease; }
.msg-slot.on { grid-template-rows: 1fr; margin-top: 0; }
.msg-slot-inner { overflow: hidden; min-height: 0; }
.form.shake { animation: shake 0.45s cubic-bezier(0.36, 0.07, 0.19, 0.97); }
@keyframes shake {
  10%, 90% { transform: translateX(-1px); }
  20%, 80% { transform: translateX(3px); }
  30%, 50%, 70% { transform: translateX(-6px); }
  40%, 60% { transform: translateX(6px); }
}

/* แถบบันทึกลอยด้านล่าง (เหนือแถบเมนูล่างบนมือถือ) */
.save-bar {
  position: fixed; left: 50%; bottom: calc(var(--app-bottom-offset) + 16px); z-index: 130; /* เหนือการ์ดชวนติดตั้งแอป (z 120) */
  width: min(480px, calc(100% - 32px)); box-sizing: border-box;
  display: flex; align-items: center; gap: 8px; padding: 10px 10px 10px 16px; border-radius: 20px;
  background: var(--ink); color: var(--card); box-shadow: 0 10px 28px rgba(0, 0, 0, 0.22);
  transform: translate(-50%, calc(100% + 40px)); transition: transform 0.4s cubic-bezier(0.34, 1.3, 0.64, 1), background 0.3s ease;
}
.save-bar.open { transform: translate(-50%, 0); }
.save-bar.saved { background: #15803d; color: #fff; }
.save-bar-text { flex: 1; min-width: 0; font-size: 0.88rem; }
.save-bar button {
  flex-shrink: 0; min-height: 40px; display: inline-flex; align-items: center; gap: 6px;
  padding: 0 16px; border: 0; border-radius: 999px; font-family: inherit; font-size: 0.9rem; font-weight: 600; cursor: pointer;
}
.save-bar-undo { background: transparent; color: inherit; opacity: 0.85; }
.save-bar-save { background: var(--card); color: var(--ink); }
.save-bar.saved .save-bar-save { background: rgba(255, 255, 255, 0.2); color: #fff; }
.save-bar button:disabled { cursor: default; }
.save-bar button:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.spin {
  width: 16px; height: 16px; border-radius: 50%;
  border: 2.5px solid color-mix(in srgb, currentColor 30%, transparent); border-top-color: currentColor;
  animation: spin 0.7s linear infinite;
}
@keyframes spin { to { transform: rotate(360deg); } }
.save-check path { stroke-dasharray: 24; stroke-dashoffset: 24; animation: draw 0.4s ease forwards; }
@keyframes draw { to { stroke-dashoffset: 0; } }

@media (prefers-reduced-motion: reduce) {
  .lead-ic, .tick, .msg-slot, .save-bar { transition: none; }
  .profile-chip.bump, .field-btn.flash, .field-btn.flash .field-btn-ic, .form.shake,
  .pill-btn.busy .radar::before, .pill-btn.busy .radar::after { animation: none; }
  .save-check path { animation: none; stroke-dashoffset: 0; }
  .spin { animation-duration: 1.6s; }
}
</style>
