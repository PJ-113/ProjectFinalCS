<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { BellOff, ChevronDown, TriangleAlert, TrendingUp, TrendingDown, Sparkles, Info } from '@lucide/vue'
import { authState } from '../auth'
import { provinceState } from '../provinces'
import {
  fetchNotificationList, summarizeHistoryItem,
  historyKind, formatDayLabel, formatTimeOnly, canJoinHistory, historySpanLabel,
} from '../notifications'
import PushPrompt from '../components/PushPrompt.vue'
import { t, provinceName as provinceLabel } from '../i18n'


const route = useRoute()

// ?province= มาจากลิงก์ของ Web Push (push_click_url ใน app.py) กด push ของจังหวัดไหนต้องเห็นประวัติจังหวัดนั้น
// ไม่ใช่จังหวัดหลักหรือจังหวัดที่ดูค้างไว้ ถ้าไม่มี query (เข้าหน้านี้เอง) ใช้จังหวัดตามปกติ
// ค่าที่ไม่ใช่รูปแบบ slug ไม่เอา (backend ก็ตอบ 400 อยู่แล้ว แต่กันค่าแปลกไว้ตั้งแต่ตรงนี้)
const queryProvince = computed(() => {
  const p = route.query.province
  return typeof p === 'string' && /^[a-z]+$/.test(p) ? p : null
})

const watchedProvince = computed(
  () => queryProvince.value || authState.user?.home_province || provinceState.selected,
)


const provinceName = computed(
  () => provinceLabel(provinceState.list.find((p) => p.province_en === watchedProvince.value)),
)


// ไอคอนวงกลมบนเส้นเวลา ชุดเดียวกับกล่องแจ้งเตือนในกระดิ่ง (AppHeader)
const KIND_ICON = { risk: TriangleAlert, worse: TrendingUp, better: TrendingDown, trend: Sparkles, info: Info }

const HISTORY_LIMIT = 50

// loadSeq กันผลของคำขอเก่าที่ตอบช้ามาเขียนทับคำขอใหม่ (เปลี่ยนจังหวัดเร็วๆ)
const rawItems = ref([])
const status = ref('loading') // 'loading' | 'ready' | 'error'
let loadSeq = 0
async function loadHistory() {
  const seq = ++loadSeq
  status.value = 'loading'
  try {
    const list = await fetchNotificationList(HISTORY_LIMIT, watchedProvince.value)
    if (seq !== loadSeq) return
    rawItems.value = list
    status.value = 'ready'
  } catch (err) {
    if (seq !== loadSeq) return
    status.value = 'error'
    console.error('โหลดประวัติการแจ้งเตือนล้มเหลว:', err)
  }
}
onMounted(loadHistory)
// เปิดหน้านี้ค้างไว้แล้วกด push ของจังหวัดอื่น หรือ home_province โหลดเสร็จทีหลัง ให้โหลดใหม่
watch(watchedProvince, (p, old) => { if (p !== old) loadHistory() })

// คิด summary/เวลา/ประเภทไว้ก่อนต่อ item เวลาแสดงแค่ชั่วโมง เพราะหัววันบอกวันไว้แล้ว
// "พยากรณ์เมื่อ" เฉพาะรายการที่มาจากผลพยากรณ์ (เวลาคือตอนที่พยากรณ์ ไม่ใช่เวลาที่เสี่ยง)
const items = computed(() =>
  rawItems.value.map((item) => {
    const time = formatTimeOnly(item.recorded_at_th)
    return {
      ...item,
      timeLabel: item.risk_horizons?.length ? t('พยากรณ์เมื่อ {time}', { time }) : time,
      kind: historyKind(item),
      summary: summarizeHistoryItem(item),
    }
  }),
)

// รอบที่บอกเรื่องเดียวกันติดกันรวมเป็นการ์ดซ้อน (กติกาอยู่ที่ canJoinHistory ใน notifications.js ใช้ร่วมกับกล่องกระดิ่ง)

// การ์ดซ้อนที่กางอยู่ เก็บด้วย recorded_at_th ของรอบล่าสุดในกลุ่ม
const expanded = ref(new Set())
function toggleEntry(key) {
  const next = new Set(expanded.value)
  if (next.has(key)) next.delete(key)
  else next.add(key)
  expanded.value = next
}

// แบ่งตามวันของ recorded_at_th เรียงตามลำดับเดิม (ใหม่ไปเก่า) ในแต่ละวันเป็นรายการของ entry (การ์ดเดี่ยวหรือการ์ดซ้อน)
// order คือลำดับรวมทั้งหน้า ใช้หน่วงเวลาให้การ์ดไล่ขึ้นทีละใบตอนเปิดหน้า
const dayGroups = computed(() => {
  const groups = []
  let order = 0
  for (const item of items.value) {
    const date = item.recorded_at_th.slice(0, 10)
    let g = groups[groups.length - 1]
    if (!g || g.date !== date) {
      g = { date, label: formatDayLabel(date), count: 0, entries: [] }
      groups.push(g)
    }
    g.count++
    const last = g.entries[g.entries.length - 1]
    if (last && canJoinHistory(last.items[last.items.length - 1], item)) {
      last.items.push(item)
    } else {
      g.entries.push({ key: item.recorded_at_th, items: [item], order: order++ })
    }
  }
  for (const g of groups) {
    for (const e of g.entries) e.span = e.items.length > 1 ? historySpanLabel(e.items) : ''
  }
  return groups
})
</script>

<template>
  <div class="notifications-page">
    <div class="wrap">
      <h1>{{ t('ประวัติการแจ้งเตือน') }}</h1>
      <p class="subtitle">
        <template v-if="provinceName">{{ t('ช่วงเวลาที่ PM2.5 อยู่ในระดับที่ควรระวัง จังหวัด{name}', { name: provinceName }) }}</template>
        <template v-else>{{ t('ช่วงเวลาที่ PM2.5 อยู่ในระดับที่ควรระวัง') }}</template>
      </p>

      <PushPrompt :province="watchedProvince" />

      <div v-if="status === 'loading'" class="stack">
        <div v-for="n in 3" :key="n" class="history-card skeleton-card">
          <div class="skeleton skeleton-line" style="width: 40%"></div>
          <div class="skeleton skeleton-line" style="width: 90%"></div>
          <div class="skeleton skeleton-line" style="width: 65%"></div>
        </div>
      </div>
      <div v-else-if="status === 'error'" class="state-box" role="alert">
        {{ t('ไม่สามารถโหลดข้อมูลได้ ลองรีเฟรชหน้าอีกครั้ง') }}
      </div>
      <div v-else-if="items.length === 0" class="state-box">
        <BellOff :size="32" :stroke-width="1.8" aria-hidden="true" />
        <p>{{ t('ยังไม่มีประวัติการแจ้งเตือน') }}</p>
      </div>
      <template v-else>
        <div>
          <section v-for="day in dayGroups" :key="day.date" class="history-day">
            <h2 class="day-head">{{ day.label }}<span class="day-count">{{ t('{n} รายการ', { n: day.count }) }}</span></h2>
            <ul class="history-list timeline">
              <!-- entry เดียวอาจมีหลายรอบ (การ์ดซ้อน) หุบอยู่เห็นแค่รอบล่าสุด กางแล้วรอบที่เหลือเรียงต่อลงมา -->
              <li
                v-for="entry in day.entries"
                :key="entry.key"
                class="history-entry"
                :class="{ 'history-stack': entry.items.length > 1, open: expanded.has(entry.key) }"
                :style="{ '--order': Math.min(entry.order, 12) }"
              >
                <div
                  v-for="(item, idx) in (expanded.has(entry.key) ? entry.items : entry.items.slice(0, 1))"
                  :key="item.recorded_at_th"
                  class="history-card"
                  :class="[`kind-${item.kind}`, { 'history-card-member': idx > 0 }]"
                  :style="idx > 0 ? { '--i': idx - 1 } : null"
                >
                  <span class="history-badge" aria-hidden="true">
                    <component :is="KIND_ICON[item.kind]" :size="17" :stroke-width="2.2" />
                  </span>
                  <div class="history-top">
                    <span class="history-time">{{ idx === 0 && entry.items.length > 1 && !expanded.has(entry.key) ? entry.span : item.timeLabel }}</span>
                    <button
                      v-if="idx === 0 && entry.items.length > 1"
                      type="button"
                      class="stack-toggle"
                      :aria-expanded="expanded.has(entry.key)"
                      :aria-label="expanded.has(entry.key) ? t('ย่อรอบที่ซ้ำ') : t('ดูทั้ง {n} รอบ', { n: entry.items.length })"
                      @click="toggleEntry(entry.key)"
                    >
                      {{ t('{n} รอบ', { n: entry.items.length }) }}
                      <ChevronDown :size="14" :stroke-width="2.6" class="stack-chev" aria-hidden="true" />
                    </button>
                  </div>
                  <div class="history-headline">{{ item.summary.headline }}</div>
                  <div v-if="item.summary.ranges.length" class="history-ranges">
                    <span v-for="(r, i) in item.summary.ranges" :key="i" class="history-range-chip">{{ r }}</span>
                  </div>
                  <div v-if="item.summary.note" class="history-note">{{ item.summary.note }}</div>
                  <div v-if="item.summary.transitionNote" class="history-note">{{ item.summary.transitionNote }}</div>
                  <div v-if="item.summary.goodNews" class="history-note" :class="{ 'history-note-good': !item.summary.goodNewsAtRisk }">{{ item.summary.goodNews }}</div>
                </div>
              </li>
            </ul>
          </section>
        </div>
      </template>
    </div>
  </div>
</template>

<style scoped>
/* สีธีมมาจาก :root ใน main.css (ชุดเดียวกับหน้าอื่น) */
.notifications-page {
  min-height: 100vh;
  padding: var(--app-top-offset) 16px calc(var(--app-bottom-offset) + 24px);
  background: var(--ground);
  color: var(--ink);
}

.wrap { max-width: 640px; margin: 0 auto; }

h1 { font-size: 1.6rem; font-weight: 700; line-height: 1.3; margin: 0 0 4px; }
.subtitle { color: var(--muted); font-size: 0.9rem; line-height: 1.55; margin: 0 0 16px; }

.stack, .history-list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 12px; }

.history-card {
  background: var(--card);
  border: 1px solid var(--line);
  border-radius: 24px;
  padding: 16px 18px;
}

.history-top { display: flex; justify-content: space-between; align-items: center; gap: 8px; }
.history-time { font-size: 0.85rem; font-weight: 700; color: var(--accent); }

.history-headline { font-size: 1rem; font-weight: 600; line-height: 1.5; margin-top: 6px; }

.history-ranges { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 10px; }
.history-range-chip {
  background: var(--info-bg);
  color: var(--info-ink);
  font-size: 0.8rem;
  font-weight: 600;
  padding: 5px 12px;
  border-radius: 999px;
  white-space: nowrap;
}

.history-note { font-size: 0.8rem; color: var(--muted); line-height: 1.5; margin-top: 8px; }
.history-note-good { color: var(--success-ink); }

/* หัววัน ค้างอยู่ใต้ header ตอนเลื่อน */
.day-head {
  position: sticky; top: calc(var(--app-header-h) + env(safe-area-inset-top, 0px)); z-index: 2;
  display: flex; align-items: baseline; gap: 8px;
  margin: 0; padding: 12px 0 8px; background: var(--ground);
  font-size: 0.98rem; font-weight: 700;
}
.day-count { font-size: 0.78rem; font-weight: 500; color: var(--muted); }

/* เส้นเวลา: ไอคอนวงกลมของแต่ละการ์ดวางบนเส้นแนวตั้งด้านซ้าย
   เส้นใช้ --muted ผสมจาง ไม่ใช่ --line เพราะ --line ใกล้กับพื้นหน้า (--ground) จนมองไม่เห็นเส้น */
.timeline { position: relative; padding-left: 46px; padding-bottom: 6px; }
.timeline::before {
  content: ""; position: absolute; left: 16.5px; top: 8px; bottom: 8px;
  width: 3px; border-radius: 2px; background: color-mix(in srgb, var(--muted) 38%, transparent);
}
.timeline .history-card { position: relative; }
.history-badge {
  position: absolute; left: -46px; top: 14px;
  width: 36px; height: 36px; border-radius: 50%;
  display: grid; place-items: center;
  box-shadow: 0 0 0 4px var(--ground);
}
.kind-risk .history-badge { background: var(--warn-bg); color: var(--warn-ink); }
.kind-worse .history-badge { background: color-mix(in srgb, var(--danger) 14%, var(--card)); color: var(--danger); }
.kind-better .history-badge,
.kind-trend .history-badge { background: var(--success-bg); color: var(--success-ink); }
.kind-info .history-badge { background: var(--info-bg); color: var(--info-ink); }

/* การ์ดไล่ขึ้นทีละใบตอนเปิดหน้า (--order ตั้งใน template ไม่เกิน 12) */
.history-entry { display: flex; flex-direction: column; gap: 10px; animation: history-rise 0.42s cubic-bezier(0.2, 0.8, 0.2, 1) both; animation-delay: calc(var(--order) * 50ms); }

/* การ์ดซ้อน: ตอนหุบมีขอบการ์ดสองชั้นโผล่ใต้การ์ดใบบน บอกว่าข้างในมีหลายรอบ
   z-index: 0 ทำให้ li มี stacking context ของตัวเอง ขอบที่ z-index -1 จึงอยู่ใต้การ์ดแต่ไม่จมใต้พื้นหน้า */
.history-stack { position: relative; z-index: 0; }
.history-stack:not(.open) { margin-bottom: 12px; }
.history-stack::before, .history-stack::after {
  content: ""; position: absolute; height: 14px;
  background: var(--card); border: 1px solid var(--line); border-top: 0; border-radius: 0 0 20px 20px;
  transition: opacity 0.25s ease, transform 0.25s ease;
}
.history-stack::before { left: 10px; right: 10px; bottom: -7px; z-index: -1; }
.history-stack::after { left: 20px; right: 20px; bottom: -13px; z-index: -2; opacity: 0.75; }
.history-stack.open::before, .history-stack.open::after { opacity: 0; transform: translateY(-8px); }
.history-top .stack-toggle {
  margin-left: auto; display: inline-flex; align-items: center; gap: 4px; min-height: 32px; padding: 3px 10px;
  border: 0; border-radius: 999px; background: var(--track); color: var(--ink);
  font: inherit; font-size: 0.76rem; font-weight: 700; cursor: pointer; white-space: nowrap;
}
.stack-toggle:hover { background: var(--line); }
.stack-toggle:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.stack-chev { transition: transform 0.25s ease; }
.history-stack.open .stack-chev { transform: rotate(180deg); }
/* รอบที่เหลือกางลงมาทีละใบ */
.history-card-member { animation: history-fan 0.35s cubic-bezier(0.2, 0.8, 0.2, 1) both; animation-delay: calc(var(--i) * 60ms); }
@keyframes history-fan {
  from { opacity: 0; transform: translateY(-14px) scale(0.97); }
  to { opacity: 1; transform: none; }
}
@keyframes history-rise {
  from { opacity: 0; transform: translateY(12px); }
  to { opacity: 1; transform: none; }
}
@media (prefers-reduced-motion: reduce) {
  .history-entry, .history-card-member { animation: none; }
  .history-stack::before, .history-stack::after, .stack-chev { transition: none; }
}

.state-box {
  background: var(--card);
  border: 1px solid var(--line);
  border-radius: 24px;
  padding: 32px 20px;
  text-align: center;
  color: var(--muted);
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
}
.state-box p { margin: 0; }

.skeleton-card { display: flex; flex-direction: column; gap: 10px; }
.skeleton {
  background: linear-gradient(90deg, var(--line) 25%, transparent 37%, var(--line) 63%);
  background-size: 400% 100%;
  animation: shimmer 1.4s ease infinite;
  border-radius: 8px;
}
.skeleton-line { height: 14px; }
@keyframes shimmer {
  0% { background-position: 100% 50%; }
  100% { background-position: 0 50%; }
}
@media (prefers-reduced-motion: reduce) {
  .skeleton { animation: none; }
}
</style>
