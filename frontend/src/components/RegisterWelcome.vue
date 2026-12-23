<script setup>
// หน้าต้อนรับหลังสมัครเสร็จ (แสดงแทนฟอร์มใน RegisterView.vue): หน้ากลมยิ้มเด้งเข้า ฝุ่นสีเขียวโปรยรอบๆ
// สรุปสิ่งที่ตั้งไว้ ค้างไว้ WELCOME_HOLD_MS แล้วส่ง done ให้หน้าแม่พาไปหน้าแรกเอง ไม่มีปุ่มให้กด
import { onMounted, onUnmounted, ref } from 'vue'
import { MapPin, Users, Bell } from '@lucide/vue'
import HeroMoodFace from './HeroMoodFace.vue'
import { t } from '../i18n'

const WELCOME_HOLD_MS = 3200

const props = defineProps({
  provinceName: { type: String, default: '' },
  riskGroupLabel: { type: String, required: true },
  threshold: { type: Number, required: true },
})
const emit = defineEmits(['done'])

const headingEl = ref(null)
const canvasEl = ref(null)
let rafId = 0
let leaveTimer = 0

// ฝุ่นสีเขียวพุ่งออกจากหน้ากลมแล้วค่อยๆ ร่วงจาง 1.8 วินาที ไม่เล่นเมื่อผู้ใช้ตั้งค่าลดการเคลื่อนไหว
function burst() {
  const c = canvasEl.value
  if (!c || window.matchMedia('(prefers-reduced-motion: reduce)').matches) return
  const ctx = c.getContext('2d')
  const dpr = window.devicePixelRatio || 1
  const w = c.clientWidth
  const h = c.clientHeight
  c.width = w * dpr
  c.height = h * dpr
  const color = getComputedStyle(c).color
  const parts = Array.from({ length: 40 }, () => ({
    a: Math.random() * Math.PI * 2,
    v: 1.2 + Math.random() * 2.4,
    r: 1.5 + Math.random() * 2.5,
  }))
  const t0 = performance.now()
  const frame = (now) => {
    const s = (now - t0) / 1000
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
    ctx.clearRect(0, 0, w, h)
    if (s > 1.8) return
    ctx.fillStyle = color
    ctx.globalAlpha = Math.max(0, 1 - s / 1.8) * 0.7
    for (const p of parts) {
      const d = p.v * 60 * s * (1 - s / 3)
      ctx.beginPath()
      ctx.arc(w / 2 + Math.cos(p.a) * d, 62 + Math.sin(p.a) * d + 30 * s * s, p.r, 0, Math.PI * 2)
      ctx.fill()
    }
    rafId = requestAnimationFrame(frame)
  }
  rafId = requestAnimationFrame(frame)
}

onMounted(() => {
  headingEl.value?.focus()
  burst()
  leaveTimer = setTimeout(() => emit('done'), WELCOME_HOLD_MS)
})
onUnmounted(() => {
  cancelAnimationFrame(rafId)
  clearTimeout(leaveTimer)
})
</script>

<template>
  <section class="welcome" aria-labelledby="welcome-title" :style="{ '--hold': `${WELCOME_HOLD_MS}ms` }">
    <canvas ref="canvasEl" class="burst" aria-hidden="true"></canvas>
    <span class="face"><HeroMoodFace :pm25="0" :size="84" /></span>
    <h1 id="welcome-title" ref="headingEl" tabindex="-1">{{ t('ยินดีต้อนรับ') }}</h1>

    <ul class="sum">
      <li v-if="provinceName" style="--i: 0">
        <MapPin :size="18" :stroke-width="2" aria-hidden="true" />{{ t('จังหวัดหลัก {name}', { name: provinceName }) }}
      </li>
      <li style="--i: 1">
        <Users :size="18" :stroke-width="2" aria-hidden="true" />{{ t('กลุ่ม{group}', { group: riskGroupLabel }) }}
      </li>
      <li style="--i: 2">
        <Bell :size="18" :stroke-width="2" aria-hidden="true" />{{ t('แจ้งเตือนเมื่อพยากรณ์ว่าฝุ่นเกิน {n} µg/m³', { n: threshold.toFixed(1) }) }}
      </li>
    </ul>

    <!-- แถบบอกว่ากำลังจะพาไปหน้าแรก เติมเต็มพอดีตอนเปลี่ยนหน้า -->
    <div class="leave-bar" role="progressbar" :aria-label="t('กำลังพาไปหน้าแรก')"><span></span></div>
  </section>
</template>

<style scoped>
.welcome {
  position: relative;
  background: var(--card);
  border: 1px solid var(--line);
  border-radius: 24px;
  padding: 28px 20px 20px;
  text-align: center;
  overflow: hidden;
}
.burst { position: absolute; inset: 0; width: 100%; height: 100%; pointer-events: none; color: #22c55e; }
.face { display: inline-block; color: #16a34a; animation: face-in 1s cubic-bezier(0.34, 1.56, 0.64, 1); }
@keyframes face-in {
  0% { transform: scale(0.4); opacity: 0; }
  50% { transform: scale(1.1) rotate(-8deg); opacity: 1; }
  75% { transform: rotate(5deg); }
  100% { transform: none; }
}
h1 { font-size: 1.7rem; font-weight: 700; line-height: 1.25; margin: 8px 0 18px; }
h1:focus { outline: none; }

.sum { list-style: none; margin: 0 0 20px; padding: 0; display: flex; flex-direction: column; gap: 8px; text-align: left; }
.sum li {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 11px 14px;
  border-radius: 14px;
  background: var(--ground);
  font-size: 0.92rem;
  opacity: 0;
  animation: row-in 0.45s cubic-bezier(0.2, 0.8, 0.2, 1) forwards;
  animation-delay: calc(0.35s + var(--i, 0) * 0.1s);
}
.sum li > svg { color: var(--accent); flex-shrink: 0; }
@keyframes row-in {
  from { opacity: 0; transform: translateY(8px); }
  to { opacity: 1; transform: none; }
}

.leave-bar { height: 4px; border-radius: 2px; background: var(--track); overflow: hidden; }
.leave-bar > span {
  display: block;
  height: 100%;
  width: 100%;
  border-radius: 2px;
  background: #16a34a;
  transform: scaleX(0);
  transform-origin: left;
  animation: leave var(--hold, 3200ms) linear forwards;
}
@keyframes leave { to { transform: scaleX(1); } }

@media (prefers-reduced-motion: reduce) {
  .face { animation: none; }
  .sum li { animation: none; opacity: 1; }
}
</style>
