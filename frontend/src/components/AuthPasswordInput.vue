<script setup>
// ช่องรหัสผ่านของหน้าเข้าสู่ระบบ/สมัครสมาชิก: ไอคอนกุญแจนำหน้า ปุ่มดู/ซ่อนรหัส และเตือนเมื่อเปิด Caps Lock
// attribute อื่น (required, minlength, autocomplete, aria-invalid, class) ส่งต่อไปที่ <input> ตรงๆ
import { ref } from 'vue'
import { Lock, ArrowBigUp } from '@lucide/vue'
import { t } from '../i18n'

defineOptions({ inheritAttrs: false })
const model = defineModel({ type: String, default: '' })

const shown = ref(false)
const capsOn = ref(false)

function checkCaps(e) {
  if (typeof e.getModifierState === 'function') capsOn.value = e.getModifierState('CapsLock')
}
</script>

<template>
  <span class="pw-wrap">
    <span class="iw">
      <Lock class="lead-ic" :size="18" :stroke-width="2" aria-hidden="true" />
      <input
        v-model="model"
        v-bind="$attrs"
        :type="shown ? 'text' : 'password'"
        class="pw-input"
        @keydown="checkCaps"
        @keyup="checkCaps"
        @blur="capsOn = false"
      />
      <!-- mousedown.prevent: กดแล้วโฟกัสยังอยู่ที่ช่องรหัส พิมพ์ต่อได้ทันที -->
      <button
        type="button"
        class="eye-btn"
        :class="{ 'eye-hidden': !shown }"
        :aria-label="shown ? t('ซ่อนรหัสผ่าน') : t('แสดงรหัสผ่าน')"
        :aria-pressed="shown"
        @mousedown.prevent
        @click="shown = !shown"
      >
        <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
          <path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12Z" />
          <circle cx="12" cy="12" r="3" />
          <path class="eye-slash" d="M3 3l18 18" />
        </svg>
      </button>
    </span>
    <span class="caps" :class="{ on: capsOn }" aria-live="polite">
      <span class="caps-inner"><ArrowBigUp :size="16" :stroke-width="2" aria-hidden="true" /><template v-if="capsOn">{{ t('เปิด Caps Lock อยู่') }}</template></span>
    </span>
  </span>
</template>

<style scoped>
.pw-wrap { display: flex; flex-direction: column; }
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
.pw-input {
  width: 100%;
  min-height: 52px;
  padding: 0 52px 0 44px;
  border: 1.5px solid var(--line);
  border-radius: 14px;
  background: var(--card);
  color: var(--ink);
  font-family: inherit;
  font-size: 1rem; /* อย่างน้อย 16px กัน iOS ซูมเข้าตอนแตะช่องพิมพ์ */
  transition: border-color 0.2s ease;
}
.pw-input:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.pw-input.invalid { border-color: var(--danger); }
/* Edge ใส่ปุ่มดูรหัสของตัวเองในช่อง password ซ้อนกับปุ่มรูปตาของเรา */
.pw-input::-ms-reveal,
.pw-input::-ms-clear { display: none; }
.eye-btn {
  position: absolute;
  right: 6px;
  top: 50%;
  transform: translateY(-50%);
  width: 40px;
  height: 40px;
  display: grid;
  place-items: center;
  border: 0;
  border-radius: 10px;
  background: transparent;
  color: var(--muted);
  cursor: pointer;
}
.eye-btn:hover { color: var(--ink); }
.eye-btn:focus-visible { outline: 2px solid var(--accent); outline-offset: 0; }
.eye-slash { stroke-dasharray: 26; stroke-dashoffset: 26; transition: stroke-dashoffset 0.25s ease; }
.eye-hidden .eye-slash { stroke-dashoffset: 0; }

.caps { display: grid; grid-template-rows: 0fr; transition: grid-template-rows 0.25s ease; }
.caps.on { grid-template-rows: 1fr; }
.caps-inner {
  overflow: hidden;
  min-height: 0;
  display: flex;
  align-items: center;
  gap: 6px;
  border-radius: 10px;
  background: var(--warn-bg);
  color: var(--warn-ink);
  font-size: 0.8rem;
  font-weight: 600;
  padding: 0 10px;
  opacity: 0;
  transition: opacity 0.25s ease, padding 0.25s ease, margin 0.25s ease;
}
.caps.on .caps-inner { opacity: 1; padding: 6px 10px; margin-top: 8px; }

@media (prefers-reduced-motion: reduce) {
  .lead-ic, .eye-slash, .caps, .caps-inner { transition: none; }
}
</style>
