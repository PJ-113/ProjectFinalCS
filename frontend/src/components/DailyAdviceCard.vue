<script setup>
import { computed, onMounted, onUnmounted, ref, watch } from "vue";
import { Check } from "@lucide/vue";
import { t } from "../i18n";

// การ์ด "คำแนะนำวันนี้" แสดงวิธีป้องกันตัวเป็นช่องภาพประกอบ 2 คอลัมน์ แต่ละช่องมีชื่อกับประโยคสั้นให้อ่านได้ทันที
// ไม่ต้องแตะเพื่ออ่าน (ผู้สูงอายุอาจไม่รู้ว่าต้องแตะ)
// id มาจาก advice_config ของ /api/forecast (กฎอยู่ที่ PROTECTIVE_ADVICE_RULES ใน app.py ที่เดียว ไม่เกิน 4 ข้อ)
// DashboardMap.vue เลือกแถวตามระดับฝุ่นตอนนี้ ไฟล์นี้รู้แค่ว่า id ไหนใช้ภาพและข้อความอะไร (แปลผ่าน t())
// ไม่ได้ทำเป็น checklist ไม่มีให้ติ๊ก และไม่จำว่าทำแล้วหรือยัง
// สีภาพกับช่องเป็นสีกลาง (--ground/--track/--card/--ink) ไม่เปลี่ยนตามระดับฝุ่น ถ้าใช้สีตามระดับ ตอนระดับ "ดี"
// ภาพข้อควรระวังจะกลายเป็นสีเขียว ดูเหมือนบอกว่าปลอดภัย สีเขียวจึงเก็บไว้ใช้กับสถานะ
// "ปกติ ไม่มีข้อควรระวังพิเศษ" อย่างเดียว ระดับฝุ่นดูจากสีการ์ด PM2.5 ด้านบน
const props = defineProps({
  ids: { type: Array, required: true },
  riskGroup: { type: String, default: "ทั่วไป" },
});

// ภาพวาดเองทั้งชุดใน template (kind) เส้นหนา 2 สีตัวหนังสือ พื้นในภาพเป็น --card/--track ให้ใช้ได้ทั้งธีมสว่างและมืด
// note คือประโยคสั้นใต้ชื่อ ไม่ขึ้นต้นซ้ำกับชื่อ (ชื่อบอกว่าทำอะไรแล้ว)
const ITEMS = {
  mask: { kind: "mask", label: "สวมหน้ากาก", note: "ป้องกันฝุ่นเมื่อออกนอกอาคาร" },
  n95: { kind: "n95", label: "หน้ากาก N95", note: "สวมเมื่อจำเป็นต้องออกนอกอาคาร" },
  window: { kind: "window", label: "ปิดหน้าต่าง", note: "ปิดประตูหน้าต่าง ลดฝุ่นเข้าบ้าน" },
  purifier: { kind: "purifier", label: "เครื่องฟอกอากาศ", note: "เปิดในห้องที่อยู่ประจำ (ถ้ามี)" },
  symptom: {
    kind: "symptom",
    label: "สังเกตอาการ",
    noteByGroup: {
      "ทั่วไป": "ระคายเคืองตา จมูก หรือไอ",
      "เด็ก-ผู้สูงอายุ": "เด็กและผู้สูงอายุไอ หายใจลำบาก หรือระคายเคืองตา",
      "มีโรคประจำตัว": "แน่นหน้าอก หายใจลำบาก ถ้าผิดปกติให้พบแพทย์",
    },
  },
  medicine: { kind: "medicine", label: "พกยาประจำตัว", note: "เช่น ยาพ่นขยายหลอดลม ติดตัวไว้เสมอ" },
};

const items = computed(() => {
  const list = props.ids
    .filter((id) => ITEMS[id]) // id ที่ยังไม่รู้จัก (backend ใหม่กว่า) ข้ามไป การ์ดไม่พัง
    .map((id) => {
      const def = ITEMS[id];
      const note = def.noteByGroup ? def.noteByGroup[props.riskGroup] || def.noteByGroup["ทั่วไป"] : def.note;
      return { id, kind: def.kind, label: t(def.label), note: t(note) };
    });
  // จำนวนคี่ (1 หรือ 3 ข้อ): ช่องสุดท้ายกินเต็มแถวแบบแนวนอน จะได้ไม่มีช่องว่างครึ่งแถว
  return list.map((it, i) => ({ ...it, wide: list.length % 2 === 1 && i === list.length - 1 }));
});

// เลื่อนมาเห็นการ์ดแล้วภาพแต่ละช่องเด้งเข้าและเล่นท่าของตัวเองหนึ่งรอบ (หน้ากากพองยุบ ฝุ่นชนกระจก พัดลมหมุน
// ปอดหายใจ ยาพ่น) แล้วนิ่ง ข้อความไม่ถูกซ่อนหรือหน่วงเลย ถ้า IntersectionObserver ไม่มีหรือผู้ใช้ลดการเคลื่อนไหว ภาพก็แค่ไม่เล่น
// คำแนะนำเปลี่ยน (ระดับฝุ่นเปลี่ยนระหว่างเปิดหน้า) ขณะการ์ดอยู่ในจอแล้ว เล่นใหม่อีกรอบ
const rootEl = ref(null);
const playing = ref(false);
let seen = false;
let observer = null;
function play() {
  playing.value = false;
  requestAnimationFrame(() => requestAnimationFrame(() => { playing.value = true; }));
}
onMounted(() => {
  if (!("IntersectionObserver" in window) || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  observer = new IntersectionObserver((entries) => {
    if (!entries.some((e) => e.isIntersecting)) return;
    seen = true;
    play();
    observer.disconnect();
  }, { threshold: 0.35 });
  if (rootEl.value) observer.observe(rootEl.value);
});
onUnmounted(() => observer?.disconnect());
watch(() => props.ids.join(","), () => { if (seen) play(); });
</script>

<template>
  <section ref="rootEl" class="advice-card" :class="{ 'advice-play': playing }" aria-labelledby="advice-title">
    <div class="advice-head">
      <h2 id="advice-title">{{ t("คำแนะนำวันนี้") }}</h2>
      <span class="advice-group">{{ t("สำหรับกลุ่ม{group}", { group: t(riskGroup) }) }}</span>
    </div>

    <div v-if="items.length === 0" class="advice-ok">
      <span class="advice-ok-circle" aria-hidden="true"><Check :size="26" :stroke-width="2.5" /></span>
      <span class="advice-ok-text">{{ t("ปกติ — ไม่มีอะไรต้องระวังเป็นพิเศษ") }}</span>
    </div>

    <ul v-else class="advice-grid">
      <li v-for="(it, i) in items" :key="it.id" class="advice-tile" :class="[{ 'advice-tile-wide': it.wide }, `kind-${it.kind}`]" :style="{ '--i': i }">
        <span class="advice-art" aria-hidden="true">
          <svg viewBox="0 0 48 48" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
            <!-- หน้ากากอนามัย: แผ่นจีบ 2 เส้น + สายคล้องหู -->
            <template v-if="it.kind === 'mask'">
              <g class="anim-mask">
                <path d="M11 18c-6 0-7 11 0 12M37 18c6 0 7 11 0 12" />
                <rect x="11" y="14" width="26" height="20" rx="6" class="fill-card" />
                <path d="M16 21h16M16 27h16" />
              </g>
            </template>
            <!-- N95: ทรงถ้วย มีรอยพับกลางกับวาล์ว + สายรัด -->
            <template v-else-if="it.kind === 'n95'">
              <path d="M10 19 4 14M38 19l6-5M10 28l-5 5M38 28l5 5" />
              <path d="M10 21c0-6 6-10 14-10s14 4 14 10c0 9-6 15-14 15s-14-6-14-15z" class="fill-card" />
              <path d="M24 11.5v24" />
              <circle cx="31" cy="25" r="3.2" class="fill-track anim-valve" />
            </template>
            <!-- หน้าต่างปิด ฝุ่นอยู่ข้างนอก -->
            <template v-else-if="it.kind === 'window'">
              <rect x="8" y="8" width="26" height="32" rx="3" class="fill-card" />
              <path d="M21 8v32M8 24h26M24 30v4" />
              <g class="fill-ink anim-dust" stroke="none">
                <circle cx="40" cy="12" r="1.6" style="--d: 0" /><circle cx="44" cy="18" r="1.6" style="--d: 1" /><circle cx="39" cy="23" r="1.6" style="--d: 2" />
                <circle cx="43.5" cy="29" r="1.6" style="--d: 3" /><circle cx="39.5" cy="35" r="1.6" style="--d: 4" />
              </g>
            </template>
            <!-- เครื่องฟอกอากาศ: ช่องลม พัดลม และลมที่ออกมา -->
            <template v-else-if="it.kind === 'purifier'">
              <rect x="11" y="9" width="20" height="32" rx="5" class="fill-card" />
              <path d="M16 15h10M16 19h10" />
              <g class="anim-fan">
                <circle cx="21" cy="30" r="5" class="fill-track" />
                <path d="M21 27v6M18 30h6" />
              </g>
              <g class="anim-air">
                <path d="M35 14c3 2 3 6 0 8" style="--d: 0" />
                <path d="M39 11c5 4 5 10 0 14" style="--d: 1" />
              </g>
            </template>
            <!-- สังเกตอาการ: ปอด -->
            <template v-else-if="it.kind === 'symptom'">
              <g class="anim-lungs">
                <path d="M21 18c-4-2-9 2-11 9s-1 13 3 13 8-3 8-8z" class="fill-card" />
                <path d="M27 18c4-2 9 2 11 9s1 13-3 13-8-3-8-8z" class="fill-card" />
              </g>
              <path d="M24 7v15M24 22l-3 3M24 22l3 3" />
            </template>
            <!-- ยาพ่นขยายหลอดลม: หลอดยา + ตัวกด + ละอองยา -->
            <template v-else-if="it.kind === 'medicine'">
              <rect x="19" y="5" width="11" height="19" rx="3.5" class="fill-track anim-can" />
              <path d="M16 22h17v14a4 4 0 0 1-4 4h-5l-8 4V22z" class="fill-card" />
              <path d="M36 30h4M36 34l3 2M36 26l3-2" class="anim-mist" />
            </template>
          </svg>
        </span>
        <span class="advice-text">
          <span class="advice-label">{{ it.label }}</span>
          <span class="advice-note">{{ it.note }}</span>
        </span>
      </li>
    </ul>
  </section>
</template>

<style scoped>
.advice-card {
  background: var(--card);
  border: 1px solid var(--line);
  border-radius: 24px;
  padding: 18px;
  display: flex;
  flex-direction: column;
  gap: 14px;
  color: var(--ink);
}

.advice-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
}
.advice-head h2 {
  margin: 0;
  font-family: var(--font-display);
  font-size: 1.05rem;
  font-weight: 600;
}
.advice-group { font-size: 0.78rem; color: var(--muted); }

/* ช่องภาพประกอบ 2 คอลัมน์ พื้นช่องเป็นสีพื้นหน้า (--ground) ไม่มีเส้นขอบ จะได้ไม่ดูเป็นการ์ดซ้อนการ์ด */
.advice-grid {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}
.advice-tile {
  background: var(--ground);
  border-radius: 18px;
  padding: 12px;
  display: flex;
  flex-direction: column;
  gap: 8px;
  min-width: 0;
}
.advice-tile-wide { grid-column: 1 / -1; flex-direction: row; align-items: center; gap: 12px; }

.advice-art {
  width: 52px;
  height: 52px;
  flex-shrink: 0;
  border-radius: 14px;
  background: var(--track);
  color: var(--ink);
  display: flex;
  align-items: center;
  justify-content: center;
}
.advice-art svg { width: 40px; height: 40px; }
.fill-card { fill: var(--card); }
.fill-track { fill: var(--track); }
.fill-ink { fill: currentColor; }

.advice-text { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.advice-label { font-size: 0.95rem; font-weight: 700; line-height: 1.35; }
/* text-wrap: pretty กันคำสุดท้ายหลุดไปอยู่บรรทัดเดียว เช่น "(ถ้า" / "มี)" */
.advice-note { font-size: 0.82rem; line-height: 1.45; color: var(--muted); text-wrap: pretty; }

.advice-ok { display: flex; align-items: center; gap: 12px; }
.advice-ok-circle {
  width: 52px;
  height: 52px;
  flex-shrink: 0;
  border-radius: 50%;
  display: flex;
  align-items: center;
  justify-content: center;
  background: var(--success-bg);
  color: var(--success-ink);
}
.advice-ok-text { font-size: 0.95rem; font-weight: 600; color: var(--success-ink); }

/* เล่นหนึ่งรอบเมื่อการ์ดเข้ามาในจอ (.advice-play) ภาพเด้งเข้าไล่ตามลำดับช่อง แล้วแต่ละภาพเล่นท่าของตัวเอง */
.advice-art svg * { transform-box: fill-box; }
.advice-play .advice-art { animation: advice-art-in 0.5s cubic-bezier(0.34, 1.56, 0.64, 1) both; animation-delay: calc(var(--i, 0) * 90ms); }
@keyframes advice-art-in { from { transform: scale(0.6) rotate(-10deg); } }
.advice-play .anim-mask { transform-origin: center; animation: advice-puff 0.9s ease-in-out 2; animation-delay: calc(var(--i, 0) * 90ms + 0.35s); }
@keyframes advice-puff { 50% { transform: scaleY(0.9); } }
.advice-play .anim-valve { transform-origin: center; animation: advice-valve 0.8s ease-in-out 2; animation-delay: calc(var(--i, 0) * 90ms + 0.35s); }
@keyframes advice-valve { 50% { transform: scale(1.35); } }
.advice-play .anim-dust circle { animation: advice-drift 1.2s ease-in-out; animation-delay: calc(var(--i, 0) * 90ms + 0.35s + var(--d) * 0.1s); }
@keyframes advice-drift { 45% { transform: translateX(-4px); } 55% { transform: translateX(-3px); } }
.advice-play .anim-fan { transform-origin: center; animation: advice-spin 1.2s cubic-bezier(0.2, 0.8, 0.2, 1); animation-delay: calc(var(--i, 0) * 90ms + 0.35s); }
@keyframes advice-spin { to { transform: rotate(360deg); } }
.advice-play .anim-air path { animation: advice-wave 0.6s ease-in-out 2; animation-delay: calc(var(--i, 0) * 90ms + 0.35s + var(--d) * 0.15s); }
@keyframes advice-wave { 50% { opacity: 0.15; } }
.advice-play .anim-lungs { transform-origin: 50% 40%; animation: advice-breathe 1.4s ease-in-out; animation-delay: calc(var(--i, 0) * 90ms + 0.35s); }
@keyframes advice-breathe { 50% { transform: scale(1.08); } }
.advice-play .anim-can { animation: advice-press 0.9s ease-in-out; animation-delay: calc(var(--i, 0) * 90ms + 0.35s); }
@keyframes advice-press { 30% { transform: translateY(3px); } }
.advice-play .anim-mist { animation: advice-mist 0.9s ease-out; animation-delay: calc(var(--i, 0) * 90ms + 0.35s); }
@keyframes advice-mist { 0%, 25% { opacity: 0; transform: translateX(-2px); } 45% { opacity: 1; } 100% { opacity: 1; transform: none; } }
@media (prefers-reduced-motion: reduce) {
  .advice-play .advice-art, .advice-play .advice-art * { animation: none !important; }
}
</style>
