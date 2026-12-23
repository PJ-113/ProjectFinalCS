<script setup>
// หน้าคนในป้ายระดับของการ์ด PM2.5 ตอนนี้ ปากค่อยๆ เปลี่ยนจากยิ้มเป็นบึ้งตามค่าฝุ่น กะพริบตาเป็นระยะ
// ใส่หน้ากากเมื่อ maskOn (ค่าตอนนี้เกินเกณฑ์เตือนของกลุ่มผู้ใช้ ตรงกับคำแนะนำให้สวมหน้ากาก)
// สีมาจาก currentColor ของป้ายระดับ (.status-* .level-icon ใน DashboardMap.vue)
import { ref, computed, watch } from "vue";
import { levelIndex } from "../pm25Levels";

const props = defineProps({
  pm25: { type: Number, default: 0 },
  maskOn: { type: Boolean, default: false },
  size: { type: Number, default: 30 },
});

// ความโค้งของปาก +1 ยิ้มกว้าง, 0 เส้นตรง, -1 บึ้ง จุดหักตรงกับขอบระดับของ คพ.
const CURVE_POINTS = [[0, 1], [15, 0.75], [25, 0.4], [37.5, 0], [75, -0.65], [125, -1]];

const curve = computed(() => {
  const pm = Math.max(props.pm25 || 0, 0);
  for (let i = 0; i < CURVE_POINTS.length - 1; i++) {
    const [a, ca] = CURVE_POINTS[i];
    const [b, cb] = CURVE_POINTS[i + 1];
    if (pm <= b) return ca + (cb - ca) * ((pm - a) / (b - a));
  }
  return -1;
});

const mouthD = computed(() => {
  const c = curve.value;
  return `M15 ${(31 - c * 1.5).toFixed(2)} Q24 ${(31 + c * 7).toFixed(2)} 33 ${(31 - c * 1.5).toFixed(2)}`;
});

// เด้งเบาๆ ตอนเปลี่ยนระดับ (เช่น ดี -> ปานกลาง) ไม่เด้งทุกครั้งที่ตัวเลขขยับ
const popping = ref(false);
watch(() => levelIndex(props.pm25 || 0), (next, prev) => {
  if (prev === undefined || next === prev) return;
  popping.value = false;
  requestAnimationFrame(() => { popping.value = true; });
});
</script>

<template>
  <svg
    class="mood-face"
    :class="{ popping }"
    :width="size"
    :height="size"
    viewBox="0 0 48 48"
    fill="none"
    stroke="currentColor"
    stroke-linecap="round"
    stroke-linejoin="round"
    aria-hidden="true"
    @animationend="popping = false"
  >
    <circle cx="24" cy="24" r="20.5" stroke-width="3.4" />
    <path class="brows" :class="{ on: curve < -0.3 }" stroke-width="3" d="M14 15 L20 17 M34 15 L28 17" />
    <g class="eyes">
      <circle cx="17" cy="20" r="2.4" fill="currentColor" stroke="none" />
      <circle cx="31" cy="20" r="2.4" fill="currentColor" stroke="none" />
    </g>
    <path class="mouth" :class="{ hidden: maskOn }" stroke-width="3.4" :d="mouthD" />
    <g class="mask" :class="{ on: maskOn }">
      <path stroke-width="2.4" d="M11.5 27 L5 22.5 M36.5 27 L43 22.5" />
      <rect x="11" y="24" width="26" height="14" rx="6" stroke-width="2.8" class="mask-body" />
      <path stroke-width="2" d="M16 29.5 H32 M16 33.5 H32" />
    </g>
  </svg>
</template>

<style scoped>
.mood-face { flex-shrink: 0; overflow: visible; }
/* ปากเปลี่ยนตาม pm25 ที่ส่งมาทีละเฟรมตอนตัวเลขนับขึ้น จึงไม่ต้อง transition เอง */
.mouth { transition: opacity 0.3s ease; }
.mouth.hidden { opacity: 0; }
.brows { opacity: 0; transition: opacity 0.4s ease; }
.brows.on { opacity: 1; }
.mask-body { fill: var(--card); }
.mask {
  opacity: 0;
  transform: translateY(5px) scale(0.85);
  transform-origin: 50% 70%;
  transform-box: fill-box;
  transition: opacity 0.35s ease, transform 0.45s cubic-bezier(0.34, 1.56, 0.64, 1);
}
.mask.on { opacity: 1; transform: none; }
.eyes {
  transform-origin: 50% 50%;
  transform-box: fill-box;
  animation: blink 5s infinite;
}
@keyframes blink {
  0%, 92%, 100% { transform: scaleY(1); }
  95% { transform: scaleY(0.1); }
}
.popping { animation: pop 0.55s ease; }
@keyframes pop {
  0% { transform: scale(1); }
  35% { transform: scale(1.25) rotate(-8deg); }
  70% { transform: scale(0.94); }
  100% { transform: scale(1); }
}
@media (prefers-reduced-motion: reduce) {
  .eyes, .popping { animation: none; }
  .mouth, .brows, .mask { transition: none; }
}
</style>
