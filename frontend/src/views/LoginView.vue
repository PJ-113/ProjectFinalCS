<script setup>
import { computed, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { TriangleAlert, Mail, Check } from '@lucide/vue'
import { login } from '../auth'
import { selectProvince } from '../provinces'
import { t } from '../i18n'
import AuthPasswordInput from '../components/AuthPasswordInput.vue'
import AuthSubmitButton from '../components/AuthSubmitButton.vue'
import { EMAIL_LOOKS_VALID, SUCCESS_HOLD_MS, wait } from '../authForm'

const route = useRoute()
const router = useRouter()

const email = ref('')
const password = ref('')
const errorMessage = ref('')
const status = ref('idle') // idle | loading | success
const shaking = ref(false)

const emailOk = computed(() => EMAIL_LOOKS_VALID.test(email.value.trim()))

// สั่นการ์ดเมื่อผิด: ถอด class ก่อนแล้วใส่ใหม่ในเฟรมถัดไป ให้ผิดซ้ำก็ยังสั่นทุกครั้ง
function shake() {
  shaking.value = false
  requestAnimationFrame(() => { shaking.value = true })
}

async function handleSubmit() {
  errorMessage.value = ''
  status.value = 'loading'
  try {
    const user = await login(email.value, password.value)
    status.value = 'success'
    // มีจังหวัดหลักก็เปิดจังหวัดนั้น (เครื่องใหม่จะได้ไม่ค้างที่ขอนแก่นซึ่งเป็นค่าเริ่มต้น)
    if (user?.home_province) selectProvince(user.home_province)
    await wait(SUCCESS_HOLD_MS)
    router.push(route.query.redirect || '/')
  } catch (e) {
    status.value = 'idle'
    errorMessage.value = e.message
    shake()
  }
}
</script>

<template>
  <div class="auth-page">
    <div class="wrap">
      <div class="intro">
        <h1>{{ t('เข้าสู่ระบบ') }}</h1>
        <p class="lead">{{ t('รับการแจ้งเตือนฝุ่นของจังหวัดหลัก และปรับคำแนะนำให้ตรงกับกลุ่มเสี่ยงของคุณ') }}</p>
      </div>

      <form class="card form" :class="{ shake: shaking }" @submit.prevent="handleSubmit" @animationend="shaking = false">
        <label class="field">
          <span class="field-label">{{ t('อีเมล') }}</span>
          <span class="iw">
            <Mail class="lead-ic" :size="18" :stroke-width="2" aria-hidden="true" />
            <input v-model="email" type="email" required autocomplete="email" placeholder="name@example.com" />
            <span class="tick" :class="{ on: emailOk }" aria-hidden="true"><Check :size="14" :stroke-width="3" /></span>
          </span>
        </label>

        <label class="field">
          <span class="field-label">{{ t('รหัสผ่าน') }}</span>
          <AuthPasswordInput v-model="password" required autocomplete="current-password" />
        </label>

        <div class="msg-slot" :class="{ on: errorMessage }">
          <div class="msg-slot-inner">
            <p v-if="errorMessage" class="msg msg-error" role="alert">
              <TriangleAlert :size="18" :stroke-width="2" aria-hidden="true" />{{ errorMessage }}
            </p>
          </div>
        </div>

        <AuthSubmitButton
          :state="status"
          :label="t('เข้าสู่ระบบ')"
          :busy-label="t('กำลังเข้าสู่ระบบ...')"
          :done-label="t('เข้าสู่ระบบแล้ว')"
        />
      </form>

      <p class="switch-link">
        {{ t('ยังไม่มีบัญชี?') }} <router-link to="/register">{{ t('สมัครสมาชิก') }}</router-link>
      </p>
    </div>
  </div>
</template>

<style scoped>
/* สีธีมมาจาก :root ใน main.css (ชุดเดียวกับหน้าอื่น) */
.auth-page {
  min-height: 100vh;
  padding: var(--app-top-offset) 16px calc(var(--app-bottom-offset) + 24px);
  background: var(--ground);
  color: var(--ink);
}

.wrap {
  max-width: 440px;
  margin: 0 auto;
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.intro { display: flex; flex-direction: column; gap: 4px; padding: 8px 4px 0; }
h1 { font-size: 1.9rem; font-weight: 700; line-height: 1.25; margin: 0; }
.lead { margin: 0; font-size: 0.95rem; line-height: 1.55; color: var(--muted); }

.card {
  background: var(--card);
  border: 1px solid var(--line);
  border-radius: 24px;
  padding: 20px;
}
.form { display: flex; flex-direction: column; gap: 16px; }

.field { display: flex; flex-direction: column; gap: 8px; }
.field-label { font-size: 0.9rem; font-weight: 600; color: var(--ink); }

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
input:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}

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


/* ช่องกรอกมีไอคอนนำหน้า (เด้งเป็นสีฟ้าตอนแตะ) และเครื่องหมายถูกเมื่ออีเมลรูปแบบถูก */
.iw { position: relative; display: block; }
.lead-ic {
  position: absolute;
  left: 14px;
  top: 50%;
  transform: translateY(-50%);
  color: var(--muted);
  pointer-events: none;
  transition: color 0.2s ease, transform 0.3s cubic-bezier(0.34, 1.56, 0.64, 1);
}
.iw:focus-within .lead-ic { color: var(--accent); transform: translateY(-50%) scale(1.15); }
.tick {
  position: absolute;
  right: 14px;
  top: 50%;
  width: 24px;
  height: 24px;
  border-radius: 50%;
  display: grid;
  place-items: center;
  background: var(--success-bg);
  color: var(--success-ink);
  transform: translateY(-50%) scale(0);
  transition: transform 0.35s cubic-bezier(0.34, 1.56, 0.64, 1);
  pointer-events: none;
}
.tick.on { transform: translateY(-50%) scale(1); }

/* ข้อความผิดพลาดเลื่อนลงมา (ชดเชย gap ของฟอร์มตอนว่างด้วย margin ติดลบ) */
.msg-slot {
  display: grid;
  grid-template-rows: 0fr;
  margin-top: -16px;
  transition: grid-template-rows 0.3s ease, margin-top 0.3s ease;
}
.msg-slot.on { grid-template-rows: 1fr; margin-top: 0; }
.msg-slot-inner { overflow: hidden; min-height: 0; }

.form.shake { animation: shake 0.45s cubic-bezier(0.36, 0.07, 0.19, 0.97); }
@keyframes shake {
  10%, 90% { transform: translateX(-1px); }
  20%, 80% { transform: translateX(3px); }
  30%, 50%, 70% { transform: translateX(-6px); }
  40%, 60% { transform: translateX(6px); }
}
@media (prefers-reduced-motion: reduce) {
  .lead-ic, .tick, .msg-slot { transition: none; }
  .form.shake { animation: none; }
}

.switch-link { text-align: center; margin: 0; padding: 4px 0; font-size: 0.95rem; color: var(--muted); }
.switch-link a { color: var(--accent); font-weight: 600; text-decoration: none; }
.switch-link a:hover { text-decoration: underline; }

/* จอใหญ่: จัดกล่องฟอร์มไว้กลางจอทั้งแนวตั้งและแนวนอน (margin: auto ใน flex column
   ถ้าเนื้อหาสูงกว่าจอจะชิดบนเองโดยไม่โดนตัด) มือถือชิดบน */
@media (min-width: 721px) {
  .auth-page { display: flex; flex-direction: column; }
  .wrap { margin: auto; width: 100%; }
}
</style>
