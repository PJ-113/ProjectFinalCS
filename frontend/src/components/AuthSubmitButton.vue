<script setup>
// ปุ่มส่งฟอร์มของหน้าเข้าสู่ระบบ/สมัครสมาชิก บอกสถานะในตัวปุ่ม: idle, loading (หมุนรอ), success (เขียว + เครื่องหมายถูกวาดขึ้น)
defineProps({
  state: { type: String, default: 'idle' }, // 'idle' | 'loading' | 'success'
  label: { type: String, required: true },
  busyLabel: { type: String, required: true },
  doneLabel: { type: String, required: true },
})
</script>

<template>
  <button
    type="submit"
    class="submit-btn"
    :class="`is-${state}`"
    :disabled="state !== 'idle'"
    :aria-busy="state === 'loading'"
  >
    <span v-if="state === 'loading'" class="spin" aria-hidden="true"></span>
    <svg v-else-if="state === 'success'" class="check" viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
      <path d="M20 6 9 17l-5-5" />
    </svg>
    <span aria-live="polite">{{ state === 'loading' ? busyLabel : state === 'success' ? doneLabel : label }}</span>
  </button>
</template>

<style scoped>
.submit-btn {
  min-height: 52px;
  width: 100%;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  border-radius: 26px;
  border: 1.5px solid var(--ink);
  background: var(--ink);
  color: var(--card);
  font-family: inherit;
  font-size: 1rem;
  font-weight: 600;
  cursor: pointer;
  transition: background 0.3s ease, border-color 0.3s ease, transform 0.12s ease;
}
.submit-btn:active:not(:disabled) { transform: scale(0.98); }
.submit-btn:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.submit-btn:disabled { cursor: default; }
.is-loading { opacity: 0.85; }
/* เขียวเข้มของ "ฝุ่นต่ำสุด" อ่านตัวหนังสือสีขาวได้ทั้งสองธีม */
.is-success { background: #15803d; border-color: #15803d; color: #fff; }

.spin {
  width: 20px;
  height: 20px;
  border-radius: 50%;
  border: 2.5px solid color-mix(in srgb, currentColor 30%, transparent);
  border-top-color: currentColor;
  animation: spin 0.7s linear infinite;
}
@keyframes spin { to { transform: rotate(360deg); } }
.check path { stroke-dasharray: 24; stroke-dashoffset: 24; animation: draw 0.4s 0.05s ease forwards; }
@keyframes draw { to { stroke-dashoffset: 0; } }

@media (prefers-reduced-motion: reduce) {
  .submit-btn { transition: none; }
  .spin { animation-duration: 1.6s; }
  .check path { animation: none; stroke-dashoffset: 0; }
}
</style>
