<script setup>
// เลือกกลุ่มความเสี่ยงเป็นการ์ด 3 ใบ (หน้าสมัครสมาชิกและหน้าข้อมูลส่วนตัวใช้ร่วมกัน)
// แต่ละใบมีไอคอน ชื่อกลุ่ม และบอกสั้นๆ ว่าใครอยู่กลุ่มนี้ เลือกแล้วขอบเข้ม ไอคอนกลับสี เครื่องหมายถูกเด้งที่มุม
// ใครอยู่กลุ่มไหนอิงประกาศกรมควบคุมมลพิษ เรื่อง ดัชนีคุณภาพอากาศของประเทศไทย พ.ศ. 2566
import { Check } from '@lucide/vue'
import { RISK_GROUPS, RISK_GROUP_INFO } from '../authForm'
import { t } from '../i18n'

const model = defineModel({ type: String, default: 'ทั่วไป' })
defineProps({ label: { type: String, default: '' } })
</script>

<template>
  <div class="group-cards" role="radiogroup" :aria-label="label || undefined">
    <button
      v-for="g in RISK_GROUPS"
      :key="g"
      type="button"
      role="radio"
      class="group-card"
      :aria-checked="model === g"
      @click="model = g"
    >
      <span class="group-icon" aria-hidden="true"><component :is="RISK_GROUP_INFO[g].icon" :size="20" :stroke-width="2" /></span>
      <span class="group-text">
        <span class="group-name">{{ t(g) }}</span>
        <span class="group-desc">{{ t(RISK_GROUP_INFO[g].desc) }}</span>
      </span>
      <span class="group-check" aria-hidden="true"><Check :size="12" :stroke-width="3.5" /></span>
    </button>
  </div>
</template>

<style scoped>
.group-cards { display: flex; flex-direction: column; gap: 8px; }
.group-card {
  position: relative;
  display: grid;
  grid-template-columns: 40px minmax(0, 1fr);
  gap: 12px;
  align-items: center;
  padding: 12px 40px 12px 12px;
  border: 1.5px solid var(--line);
  border-radius: 16px;
  background: var(--card);
  color: var(--ink);
  font-family: inherit;
  text-align: left;
  cursor: pointer;
  transition: border-color 0.25s ease, background 0.25s ease;
}
.group-card:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.group-icon {
  width: 40px;
  height: 40px;
  border-radius: 12px;
  display: grid;
  place-items: center;
  background: var(--track);
  color: var(--muted);
  transition: background 0.25s ease, color 0.25s ease;
}
.group-text { display: flex; flex-direction: column; gap: 1px; min-width: 0; }
.group-name { font-size: 0.95rem; font-weight: 600; }
.group-desc { font-size: 0.8rem; color: var(--muted); line-height: 1.45; }
.group-check {
  position: absolute;
  right: 12px;
  top: 12px;
  width: 20px;
  height: 20px;
  border-radius: 50%;
  display: grid;
  place-items: center;
  background: var(--ink);
  color: var(--card);
  transform: scale(0);
  transition: transform 0.35s cubic-bezier(0.34, 1.56, 0.64, 1);
}
.group-card[aria-checked="true"] { border-color: var(--ink); background: color-mix(in srgb, var(--ink) 4%, var(--card)); }
.group-card[aria-checked="true"] .group-icon { background: var(--ink); color: var(--card); }
.group-card[aria-checked="true"] .group-check { transform: scale(1); }
@media (prefers-reduced-motion: reduce) {
  .group-card, .group-icon, .group-check { transition: none; }
}
</style>
