<script setup>
import { computed, nextTick, onUnmounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ChevronLeft, TriangleAlert } from '@lucide/vue'
import { changePassword } from '../auth'
import { t } from '../i18n'
import AuthPasswordInput from '../components/AuthPasswordInput.vue'
import AuthSubmitButton from '../components/AuthSubmitButton.vue'
import { SUCCESS_HOLD_MS, wait } from '../authForm'

// หน้าย่อยของ /settings: เปลี่ยนรหัสผ่าน
// ใช้ช่องรหัสผ่านและปุ่มชุดเดียวกับหน้าเข้าสู่ระบบ/สมัครสมาชิก
// สำเร็จแล้วแสดงแผงยืนยันค้างไว้ DONE_HOLD_MS แล้วพากลับหน้าตั้งค่าเอง
const PASSWORD_MIN_LENGTH = 8
const DONE_HOLD_MS = 2600

const router = useRouter()
const currentPassword = ref('')
const newPassword = ref('')
const confirmNewPassword = ref('')
const errorMessage = ref('')
const status = ref('idle') // 'idle' | 'loading' | 'success'
const shaking = ref(false)
const done = ref(false)
const backBtn = ref(null)
let leaveTimer = null

// ช่องยืนยันเลื่อนออกมาเมื่อรหัสใหม่ยาวพอ ซ่อนอยู่ก็ยังเก็บค่าที่พิมพ์ไว้
const confirmOpen = computed(() => newPassword.value.length >= PASSWORD_MIN_LENGTH)

// สั่นการ์ดเมื่อผิด: ถอด class ก่อนแล้วใส่ใหม่ในเฟรมถัดไป ให้ผิดซ้ำก็ยังสั่นทุกครั้ง
function shake() {
  shaking.value = false
  requestAnimationFrame(() => { shaking.value = true })
}

function fail(message) {
  status.value = 'idle'
  errorMessage.value = message
  shake()
}

function backToSettings() {
  clearTimeout(leaveTimer)
  router.push('/settings')
}

async function handleChangePassword() {
  errorMessage.value = ''
  if (newPassword.value.length < PASSWORD_MIN_LENGTH) {
    fail(t('รหัสผ่านใหม่ต้องมีอย่างน้อย 8 ตัวอักษร'))
    return
  }
  if (newPassword.value !== confirmNewPassword.value) {
    fail(t('รหัสผ่านใหม่ไม่ตรงกัน'))
    return
  }
  status.value = 'loading'
  try {
    await changePassword({
      current_password: currentPassword.value,
      new_password: newPassword.value,
    })
  } catch (e) {
    fail(e.message)
    return
  }
  status.value = 'success'
  currentPassword.value = ''
  newPassword.value = ''
  confirmNewPassword.value = ''
  await wait(SUCCESS_HOLD_MS)
  done.value = true
  await nextTick()
  backBtn.value?.focus()
  leaveTimer = setTimeout(backToSettings, DONE_HOLD_MS)
}

onUnmounted(() => clearTimeout(leaveTimer))
</script>

<template>
  <div class="settings-sub-page">
    <div class="wrap">
      <router-link to="/settings" class="back-link">
        <ChevronLeft :size="22" :stroke-width="2" aria-hidden="true" />
        {{ t('ตั้งค่า') }}
      </router-link>
      <h1>{{ t('เปลี่ยนรหัสผ่าน') }}</h1>

      <div class="swap" :class="{ fin: done }">
        <form
          class="card form"
          :class="{ shake: shaking }"
          :inert="done"
          @submit.prevent="handleChangePassword"
          @animationend="shaking = false"
        >
          <label class="field">
            <span class="field-label">{{ t('รหัสผ่านปัจจุบัน') }}</span>
            <AuthPasswordInput v-model="currentPassword" required autocomplete="current-password" />
          </label>
          <label class="field">
            <span class="field-label">{{ t('รหัสผ่านใหม่') }}</span>
            <AuthPasswordInput v-model="newPassword" required :minlength="PASSWORD_MIN_LENGTH" autocomplete="new-password" />
            <span class="hint">{{ t('อย่างน้อย 8 ตัวอักษร') }}</span>
          </label>
          <div class="reveal" :class="{ on: confirmOpen }" :inert="!confirmOpen">
            <div class="reveal-inner">
              <label class="field">
                <span class="field-label">{{ t('ยืนยันรหัสผ่านใหม่') }}</span>
                <AuthPasswordInput v-model="confirmNewPassword" required autocomplete="new-password" />
              </label>
            </div>
          </div>

          <div class="msg-slot" :class="{ on: errorMessage }">
            <div class="msg-slot-inner">
              <p v-if="errorMessage" class="msg msg-error" role="alert">
                <TriangleAlert :size="18" :stroke-width="2" aria-hidden="true" />{{ errorMessage }}
              </p>
            </div>
          </div>

          <AuthSubmitButton
            :state="status"
            :label="t('เปลี่ยนรหัสผ่าน')"
            :busy-label="t('กำลังเปลี่ยน...')"
            :done-label="t('เปลี่ยนรหัสผ่านแล้ว')"
          />
        </form>

        <section v-if="done" class="card done" role="status" :style="{ '--hold': `${DONE_HOLD_MS}ms` }">
          <span class="big-check" aria-hidden="true">
            <svg viewBox="0 0 24 24" width="38" height="38" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round">
              <path d="M20 6 9 17l-5-5" />
            </svg>
          </span>
          <h2>{{ t('เปลี่ยนรหัสผ่านเรียบร้อยแล้ว') }}</h2>
          <p>{{ t('ครั้งหน้าใช้รหัสใหม่เข้าสู่ระบบ') }}</p>
          <div class="leave-bar" role="progressbar" :aria-label="t('กำลังพากลับหน้าตั้งค่า')"><span></span></div>
          <button ref="backBtn" type="button" class="ghost-btn" @click="backToSettings">{{ t('กลับไปหน้าตั้งค่า') }}</button>
        </section>
      </div>
    </div>
  </div>
</template>

<style scoped>
/* สีมาจาก :root ใน main.css หน้าตาชุดเดียวกับ SettingsProfileView.vue */
.settings-sub-page {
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
  gap: 16px;
}
h1 { font-size: 1.6rem; font-weight: 700; line-height: 1.3; margin: 0; }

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
.back-link:focus-visible,
.ghost-btn:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}

.card {
  background: var(--card);
  border: 1px solid var(--line);
  border-radius: 24px;
  padding: 20px;
}
.form { display: flex; flex-direction: column; gap: 16px; }
.field { display: flex; flex-direction: column; gap: 8px; }
.field-label { font-size: 0.9rem; font-weight: 600; color: var(--ink); }
.hint { font-size: 0.8rem; color: var(--muted); line-height: 1.5; }

/* ช่องยืนยัน: ปิดอยู่ไม่กินที่ (margin ลบหักล้าง gap ของฟอร์ม) */
.reveal {
  display: grid;
  grid-template-rows: 0fr;
  margin-top: -16px;
  opacity: 0;
  transition: grid-template-rows 0.35s cubic-bezier(0.2, 0.8, 0.2, 1), margin-top 0.35s cubic-bezier(0.2, 0.8, 0.2, 1), opacity 0.3s ease;
}
.reveal.on { grid-template-rows: 1fr; margin-top: 0; opacity: 1; }
.reveal-inner { overflow: hidden; min-height: 0; }
/* เปิดแล้วให้วงโฟกัสของช่องไม่โดนตัด */
.reveal.on .reveal-inner { overflow: visible; }

.msg-slot {
  display: grid;
  grid-template-rows: 0fr;
  margin-top: -16px;
  transition: grid-template-rows 0.3s ease, margin-top 0.3s ease;
}
.msg-slot.on { grid-template-rows: 1fr; margin-top: 0; }
.msg-slot-inner { overflow: hidden; min-height: 0; }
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
.msg-error { background: var(--warn-bg); color: var(--danger); border: 1px solid var(--danger-line); }

.form.shake { animation: shake 0.45s cubic-bezier(0.36, 0.07, 0.19, 0.97); }
@keyframes shake {
  10%, 90% { transform: translateX(-1px); }
  20%, 80% { transform: translateX(3px); }
  30%, 50%, 70% { transform: translateX(-6px); }
  40%, 60% { transform: translateX(6px); }
}

/* ฟอร์มกับแผงสำเร็จซ้อนกันในช่องเดียว สลับด้วยการจาง ความสูงไม่กระโดด */
.swap { display: grid; }
.swap > * { grid-area: 1 / 1; }
.swap .form { transition: opacity 0.3s ease, transform 0.35s ease; }
.swap.fin .form { opacity: 0; transform: scale(0.97); pointer-events: none; }

.done {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 10px;
  text-align: center;
  animation: done-in 0.45s cubic-bezier(0.34, 1.3, 0.64, 1) both;
}
@keyframes done-in {
  from { opacity: 0; transform: scale(0.92); }
  to { opacity: 1; transform: none; }
}
.done h2 { margin: 6px 0 0; font-size: 1.15rem; font-weight: 700; }
.done p { margin: 0; color: var(--muted); font-size: 0.92rem; }
.big-check {
  width: 72px;
  height: 72px;
  border-radius: 50%;
  display: grid;
  place-items: center;
  background: var(--success-bg);
  color: var(--success-ink);
  animation: thud 0.5s 0.1s ease;
}
.big-check path {
  stroke-dasharray: 24;
  stroke-dashoffset: 24;
  animation: draw 0.45s 0.25s ease forwards;
}
@keyframes draw { to { stroke-dashoffset: 0; } }
@keyframes thud { 50% { transform: scale(1.12); } }

.leave-bar { width: 160px; height: 4px; margin-top: 6px; border-radius: 2px; background: var(--track); overflow: hidden; }
.leave-bar > span {
  display: block;
  height: 100%;
  width: 100%;
  border-radius: 2px;
  background: #16a34a;
  transform: scaleX(0);
  transform-origin: left;
  animation: leave var(--hold, 2600ms) linear forwards;
}
@keyframes leave { to { transform: scaleX(1); } }

.ghost-btn {
  min-height: 44px;
  margin-top: 4px;
  padding: 0 18px;
  border: 1.5px solid var(--line);
  border-radius: 999px;
  background: transparent;
  color: var(--ink);
  font-family: inherit;
  font-size: 0.92rem;
  font-weight: 600;
  cursor: pointer;
}
.ghost-btn:hover { border-color: var(--ink); }

@media (prefers-reduced-motion: reduce) {
  .reveal, .msg-slot, .swap .form { transition: none; }
  .form.shake, .done, .big-check { animation: none; }
  .big-check path { animation: none; stroke-dashoffset: 0; }
}
</style>
