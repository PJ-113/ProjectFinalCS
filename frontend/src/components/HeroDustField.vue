<script setup>
// จุดฝุ่นลอยอยู่หลังการ์ด PM2.5 ตอนนี้ จำนวนและความทึบตามค่าฝุ่น ลอยเร็วตามความเร็วลม
// เป็นภาพประกอบอย่างเดียว ไม่ได้แทนจำนวนอนุภาคจริง
// หยุดวาดเมื่อแท็บซ่อนหรือการ์ดพ้นจอ ถ้าเครื่องตั้งลดการเคลื่อนไหวไว้จะวาดครั้งเดียวแบบนิ่ง
import { ref, watch, onMounted, onUnmounted } from "vue";

const props = defineProps({
  pm25: { type: Number, default: 0 },
  windKmh: { type: Number, default: 0 },
});

const canvasEl = ref(null);
const reduceMotion = typeof matchMedia === "function" && matchMedia("(prefers-reduced-motion: reduce)").matches;

let ctx = null;
let width = 0;
let height = 0;
let particles = [];
let color = "#000";
let frame = 0;
let rafId = 0;
let visible = false;
let resizeObs = null;
let viewObs = null;

function makeParticle() {
  return {
    x: Math.random() * width,
    y: Math.random() * height,
    r: 0.8 + Math.random() * 2.4,
    phase: Math.random() * Math.PI * 2,
    speed: 0.6 + Math.random() * 0.8,
  };
}

function fit() {
  const el = canvasEl.value;
  if (!el) return;
  const dpr = window.devicePixelRatio || 1;
  width = el.clientWidth;
  height = el.clientHeight;
  el.width = Math.round(width * dpr);
  el.height = Math.round(height * dpr);
  ctx = el.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  particles.forEach((p) => { p.x = Math.min(p.x, width); p.y = Math.min(p.y, height); });
  color = getComputedStyle(el).color;
}

function draw(move) {
  if (!ctx || !width) return;
  const pm = Math.min(Math.max(props.pm25 || 0, 0), 150);
  const count = Math.round(10 + pm * 1.25);
  while (particles.length < count) particles.push(makeParticle());
  if (particles.length > count) particles.length = count;
  // สีตาม --hero-ink ซึ่งเปลี่ยนตามระดับ อ่านใหม่เป็นระยะพอ ไม่ต้องทุกเฟรม
  if (frame++ % 30 === 0) color = getComputedStyle(canvasEl.value).color;
  const alpha = 0.1 + (pm / 150) * 0.32;
  const vx = 0.08 + (Math.min(props.windKmh || 0, 40) / 40) * 0.9;
  ctx.clearRect(0, 0, width, height);
  ctx.fillStyle = color;
  for (const p of particles) {
    if (move) {
      p.x += vx * p.speed;
      p.phase += 0.02;
      p.y += Math.sin(p.phase) * 0.25;
      if (p.x > width + 4) { p.x = -4; p.y = Math.random() * height; }
    }
    ctx.globalAlpha = alpha * (0.5 + p.r / 3.2);
    ctx.beginPath();
    ctx.arc(p.x, p.y, p.r, 0, Math.PI * 2);
    ctx.fill();
  }
}

function loop() {
  rafId = 0;
  draw(true);
  schedule();
}

function schedule() {
  if (!rafId && !reduceMotion && visible && !document.hidden) rafId = requestAnimationFrame(loop);
}

function onVisibility() {
  schedule();
}

onMounted(() => {
  fit();
  draw(false);
  resizeObs = new ResizeObserver(() => { fit(); draw(false); });
  resizeObs.observe(canvasEl.value);
  viewObs = new IntersectionObserver((entries) => {
    visible = entries.some((e) => e.isIntersecting);
    schedule();
  });
  viewObs.observe(canvasEl.value);
  document.addEventListener("visibilitychange", onVisibility);
});

onUnmounted(() => {
  if (rafId) cancelAnimationFrame(rafId);
  resizeObs?.disconnect();
  viewObs?.disconnect();
  document.removeEventListener("visibilitychange", onVisibility);
});

// ค่าเปลี่ยนตอนเครื่องลดการเคลื่อนไหว ต้องวาดภาพนิ่งใหม่เอง
watch(() => [props.pm25, props.windKmh], () => { if (reduceMotion) draw(false); });
</script>

<template>
  <canvas ref="canvasEl" class="dust-field" aria-hidden="true"></canvas>
</template>

<style scoped>
.dust-field {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  z-index: 0;
  pointer-events: none;
  color: var(--hero-ink);
}
</style>
