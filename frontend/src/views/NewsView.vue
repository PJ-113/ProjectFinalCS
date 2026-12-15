<script setup>
import { ref, computed, watch, onMounted } from "vue";
import { MapPin, ChevronDown, RotateCw, ExternalLink, Info, Newspaper } from "@lucide/vue";
import { provinceState, selectProvince } from "../provinces";
import ProvincePickerSheet from "../components/ProvincePickerSheet.vue";
import { t, isEn, clock, provinceName } from "../i18n";

// หน้า "ข่าว": หัวข้อข่าวฝุ่นในภาคอีสานจาก /api/news (Google News RSS, CHANGELOG 326)
// แสดงแค่หัวข้อ สำนักข่าว เวลา กดแล้วไปอ่านที่เว็บต้นทาง ข่าวชุดเดียวกันทุกจังหวัด
// จังหวัดที่เลือกมีผลแค่ชิปบนการ์ดที่พูดถึงจังหวัดนั้น และกล่องแจ้งเมื่อไม่มีข่าวของจังหวัดนี้เลย
const TZ = "Asia/Bangkok";
const TH_MONTHS = ["ม.ค.", "ก.พ.", "มี.ค.", "เม.ย.", "พ.ค.", "มิ.ย.", "ก.ค.", "ส.ค.", "ก.ย.", "ต.ค.", "พ.ย.", "ธ.ค."];
const TH_DOW = ["อาทิตย์", "จันทร์", "อังคาร", "พุธ", "พฤหัสบดี", "ศุกร์", "เสาร์"];

const state = ref("loading"); // "loading" | "error" | "content"
const errorMsg = ref("");
const items = ref([]);
const provinceCount = ref(0);
const windowDays = ref(14);
const stale = ref(false);
const fetchedAt = ref(null);
const pickerOpen = ref(false);

const selectedProvince = computed(() => provinceState.list.find((x) => x.province_en === provinceState.selected));
const provinceLabel = computed(() => provinceName(selectedProvince.value) || "...");

let requestSeq = 0;
async function load() {
  const seq = ++requestSeq;
  state.value = "loading";
  errorMsg.value = "";
  try {
    const res = await fetch(`/api/news?province=${provinceState.selected}`);
    const data = await res.json().catch(() => ({}));
    if (seq !== requestSeq) return; // ผู้ใช้เปลี่ยนจังหวัดระหว่างรอ ทิ้งผลของคำขอเก่า
    if (!res.ok) throw new Error(data.error || `Server error (${res.status})`);
    items.value = data.items || [];
    provinceCount.value = data.province_count ?? 0;
    windowDays.value = data.window_days ?? 14;
    stale.value = !!data.stale;
    fetchedAt.value = data.fetched_at_utc || null;
    state.value = "content";
  } catch (err) {
    if (seq !== requestSeq) return;
    errorMsg.value = err.message || String(err);
    state.value = "error";
  }
}

onMounted(load);
watch(() => provinceState.selected, load);

// วันที่ตามเวลาไทยแบบ YYYY-MM-DD (en-CA ให้รูปแบบนี้พอดี) ใช้จัดกลุ่มและเทียบวันนี้/เมื่อวาน
const thaiDateKey = (d) => d.toLocaleDateString("en-CA", { timeZone: TZ });
const thaiClock = (iso) =>
  clock(new Date(iso).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", hourCycle: "h23", timeZone: TZ }));

function dayLabel(key) {
  const d = new Date(`${key}T00:00:00Z`);
  const now = new Date();
  const today = thaiDateKey(now);
  const yesterday = thaiDateKey(new Date(now.getTime() - 86400000));
  const date = isEn()
    ? d.toLocaleDateString("en-GB", { day: "numeric", month: "short", timeZone: "UTC" })
    : `${d.getUTCDate()} ${TH_MONTHS[d.getUTCMonth()]}`;
  let head;
  if (key === today) head = t("วันนี้");
  else if (key === yesterday) head = t("เมื่อวาน");
  else head = isEn() ? d.toLocaleDateString("en-GB", { weekday: "short", timeZone: "UTC" }) : TH_DOW[d.getUTCDay()];
  return `${head} ${date}`;
}

// ไฮไลต์เฉพาะคำของจังหวัดที่เลือก (province_terms จาก backend, CHANGELOG 332) ไม่ใช้ v-html
// จังหวัดอื่นที่ข่าวพูดถึงไปเป็นชิปใต้หัวข้อแทน คำว่า "อีสาน" ไม่ไฮไลต์
function titleParts(title, term) {
  if (!term || !title.includes(term)) return [{ text: title, hit: false }];
  const out = [];
  title.split(term).forEach((text, i) => {
    if (i > 0) out.push({ text: term, hit: true });
    if (text) out.push({ text, hit: false });
  });
  return out;
}

const CATEGORY_LABEL = { pm: "ค่าฝุ่น", warning: "คำเตือน", fire: "ไฟป่า/การเผา", measure: "มาตรการ" };

// ข่าววันนี้บอกเวลาแบบนับย้อน ("3 ชม.ที่แล้ว") ข่าววันอื่นบอกเวลา (และวันที่ ถ้าการ์ดไม่ได้อยู่ใต้หัววัน)
function whenText(iso, withDay) {
  const d = new Date(iso);
  const key = thaiDateKey(d);
  if (key === thaiDateKey(new Date())) {
    const mins = Math.max(0, Math.round((Date.now() - d.getTime()) / 60000));
    return mins < 60 ? t("{n} นาทีที่แล้ว", { n: Math.max(1, mins) }) : t("{n} ชม.ที่แล้ว", { n: Math.floor(mins / 60) });
  }
  if (!withDay) return thaiClock(iso);
  const yesterday = thaiDateKey(new Date(Date.now() - 86400000));
  const dd = new Date(`${key}T00:00:00Z`);
  const day = key === yesterday ? t("เมื่อวาน")
    : isEn() ? dd.toLocaleDateString("en-GB", { day: "numeric", month: "short", timeZone: "UTC" })
    : `${dd.getUTCDate()} ${TH_MONTHS[dd.getUTCMonth()]}`;
  return `${day} ${thaiClock(iso)}`;
}

const provinceLabelOf = (slug) => provinceName(provinceState.list.find((x) => x.province_en === slug)) || slug;

const decorate = (it, withDay) => ({
  ...it,
  sourceLabel: it.source_display || it.source,
  when: whenText(it.published_utc, withDay),
  category: it.category || "pm",
  categoryLabel: t(CATEGORY_LABEL[it.category] || CATEGORY_LABEL.pm),
  parts: titleParts(it.title, it.province_terms?.[provinceState.selected]),
  otherProvinces: (it.provinces || []).filter((p) => p !== provinceState.selected).map(provinceLabelOf),
});

// ข่าวที่พูดถึงจังหวัดที่เลือก ยกขึ้นไว้ส่วนบนสุด (ใหม่ไปเก่า) ไม่ซ้ำในรายการตามวันข้างล่าง
// การ์ดในส่วนนี้ไม่ได้อยู่ใต้หัววัน จึงบอกวันที่ไว้ในบรรทัดเดียวกับเวลา
const provinceItems = computed(() =>
  items.value.filter((it) => it.mentions_province).map((it) => decorate(it, true)),
);

const groups = computed(() => {
  const out = [];
  for (const it of items.value) {
    if (it.mentions_province) continue;
    const key = thaiDateKey(new Date(it.published_utc));
    let g = out.at(-1);
    if (!g || g.key !== key) {
      g = { key, label: dayLabel(key), items: [] };
      out.push(g);
    }
    g.items.push(decorate(it, false));
  }
  return out;
});

const fetchedClock = computed(() => (fetchedAt.value ? thaiClock(fetchedAt.value) : ""));
</script>

<template>
  <div class="news-page">
    <div class="wrap">
      <div class="top-row">
        <h1 class="page-title">{{ t('ข่าว') }}</h1>
        <button type="button" class="province-chip" aria-haspopup="dialog" @click="pickerOpen = true">
          <MapPin :size="18" :stroke-width="2" aria-hidden="true" />
          <span>{{ provinceLabel }}</span>
          <ChevronDown :size="16" :stroke-width="2" aria-hidden="true" />
        </button>
      </div>

      <div v-if="state === 'loading'" class="stack" aria-busy="true" :aria-label="t('กำลังโหลดข่าว…')">
        <div v-for="n in 2" :key="n" class="news-card skeleton">
          <div class="sk sk-meta"></div>
          <div class="sk sk-line"></div>
          <div class="sk sk-line short"></div>
        </div>
      </div>

      <div v-else-if="state === 'error'" class="card state-card" role="alert">
        <p class="state-title">{{ t('ยังโหลดข่าวไม่ได้') }}</p>
        <p class="state-sub">{{ t('ส่วนอื่นของแอปยังใช้ได้ตามปกติ ลองใหม่อีกครั้งภายหลัง') }}</p>
        <button type="button" class="retry-btn" @click="load">
          <RotateCw :size="16" :stroke-width="2" aria-hidden="true" />{{ t('ลองใหม่') }}
        </button>
      </div>

      <div v-else-if="!items.length" class="card state-card">
        <Newspaper :size="32" :stroke-width="1.8" class="state-icon" aria-hidden="true" />
        <p class="state-title">{{ t('{n} วันล่าสุดยังไม่มีข่าวฝุ่นในภาคตะวันออกเฉียงเหนือ', { n: windowDays }) }}</p>
        <p class="state-sub">{{ t('ค่าฝุ่นของจังหวัดดูได้ตลอดที่หน้าพยากรณ์') }}</p>
        <router-link to="/" class="retry-btn">{{ t('ดูค่าฝุ่นที่หน้าพยากรณ์') }}</router-link>
      </div>

      <div v-else class="stack">
        <p v-if="stale" class="stale-note">{{ t('ดึงข่าวล่าสุดไม่ได้ แสดงข่าวที่เก็บไว้เมื่อ {time}', { time: fetchedClock }) }}</p>

        <p v-if="provinceCount === 0" class="info-note">
          <Info :size="18" :stroke-width="2" aria-hidden="true" class="info-icon" />
          <span>{{ t('{n} วันล่าสุดยังไม่มีข่าวฝุ่นที่พูดถึง{province}โดยตรง จึงแสดงข่าวระดับภาคตะวันออกเฉียงเหนือแทน', { n: windowDays, province: provinceLabel }) }}</span>
        </p>

        <section v-if="provinceItems.length" class="day-group">
          <h2 class="section-title">{{ t('ข่าวจังหวัด{province}', { province: provinceLabel }) }}</h2>
          <a
            v-for="it in provinceItems"
            :key="it.link"
            class="news-card news-card-mine"
            :href="it.link"
            target="_blank"
            rel="noopener noreferrer"
          >
            <div class="news-body">
              <div class="news-meta">
                <span class="news-cat" :class="'cat-' + it.category">{{ it.categoryLabel }}</span>
                <span class="news-source">{{ it.sourceLabel }}</span>
                <span class="news-when">{{ it.when }}</span>
              </div>
              <p class="news-title">
                <template v-for="(p, i) in it.parts" :key="i"><strong v-if="p.hit" class="news-hit">{{ p.text }}</strong><template v-else>{{ p.text }}</template></template>
              </p>
              <div v-if="it.otherProvinces.length" class="news-provs">
                <span v-for="pv in it.otherProvinces" :key="pv" class="news-prov">{{ pv }}</span>
              </div>
            </div>
            <ExternalLink :size="18" :stroke-width="2" class="news-ext" aria-hidden="true" />
          </a>
        </section>

        <h2 v-if="provinceItems.length && groups.length" class="section-title section-title-rest">{{ t('ข่าวในภาคตะวันออกเฉียงเหนือ') }}</h2>

        <section v-for="g in groups" :key="g.key" class="day-group">
          <h2 class="day-label">{{ g.label }}</h2>
          <a
            v-for="it in g.items"
            :key="it.link"
            class="news-card"
            :href="it.link"
            target="_blank"
            rel="noopener noreferrer"
          >
            <div class="news-body">
              <div class="news-meta">
                <span class="news-cat" :class="'cat-' + it.category">{{ it.categoryLabel }}</span>
                <span class="news-source">{{ it.sourceLabel }}</span>
                <span class="news-when">{{ it.when }}</span>
              </div>
              <p class="news-title">
                <template v-for="(p, i) in it.parts" :key="i"><strong v-if="p.hit" class="news-hit">{{ p.text }}</strong><template v-else>{{ p.text }}</template></template>
              </p>
              <div v-if="it.otherProvinces.length" class="news-provs">
                <span v-for="pv in it.otherProvinces" :key="pv" class="news-prov">{{ pv }}</span>
              </div>
            </div>
            <ExternalLink :size="18" :stroke-width="2" class="news-ext" aria-hidden="true" />
          </a>
        </section>

        <p class="source-note">
          {{ t('หัวข้อข่าวรวบรวมจาก Google News กดเพื่ออ่านที่เว็บไซต์ต้นทาง') }}<br />
          <template v-if="fetchedClock">{{ t('อัปเดตล่าสุด {time}', { time: fetchedClock }) }}</template>
        </p>
      </div>
    </div>

    <ProvincePickerSheet
      :open="pickerOpen"
      :selected="provinceState.selected"
      @select="selectProvince"
      @close="pickerOpen = false"
    />
  </div>
</template>

<style scoped>
/* สีทั้งหมดมาจาก :root ใน assets/main.css (ธีมสว่าง/มืด) ระยะและการ์ดชุดเดียวกับ HistoryView.vue */
.news-page {
  /* ป้ายประเภทข่าว (CHANGELOG 332) */
  --c-pm-bg: #e6eefc; --c-pm-ink: #1d4ed8;
  --c-warning-bg: #fdf0d5; --c-warning-ink: #8a4b00;
  --c-fire-bg: #fde4dc; --c-fire-ink: #a3300f;
  --c-measure-bg: #dff4e6; --c-measure-ink: #166534;
  min-height: 100vh;
  background: var(--ground);
  color: var(--ink);
  padding: var(--app-top-offset) 16px calc(var(--app-bottom-offset) + 24px);
}
:root[data-theme="dark"] .news-page {
  --c-pm-bg: #172642; --c-pm-ink: #9ec0ff;
  --c-warning-bg: #2e2410; --c-warning-ink: #f5cf7a;
  --c-fire-bg: #351a12; --c-fire-ink: #ffab8f;
  --c-measure-bg: #12291b; --c-measure-ink: #9be3b1;
}

.wrap { max-width: 760px; margin: 0 auto; }
.stack { display: flex; flex-direction: column; gap: 16px; }

.top-row { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin-bottom: 16px; }
.page-title { margin: 0; font-family: var(--font-display); font-size: 1.4rem; font-weight: 600; }
.province-chip {
  display: inline-flex; align-items: center; gap: 8px; min-height: 44px;
  padding: 0 14px 0 12px; border-radius: 22px; border: 1px solid var(--line);
  background: var(--card); color: var(--ink); font-family: inherit; font-size: 1rem; font-weight: 600; cursor: pointer;
}
.province-chip:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }

.card { background: var(--card); border: 1px solid var(--line); border-radius: 24px; padding: 20px; }
.state-card { text-align: center; padding: 32px 20px; display: flex; flex-direction: column; align-items: center; }
.state-icon { color: var(--muted); margin-bottom: 8px; }
.state-title { margin: 0; font-weight: 600; }
.state-sub { margin: 6px 0 0; color: var(--muted); font-size: 0.88rem; overflow-wrap: anywhere; }
.retry-btn {
  display: inline-flex; align-items: center; gap: 6px; margin-top: 14px; min-height: 44px; padding: 0 18px;
  border: 1px solid var(--line); border-radius: 22px; background: var(--card); color: var(--ink);
  font-family: inherit; font-size: 0.95rem; font-weight: 600; cursor: pointer; text-decoration: none;
}
.retry-btn:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.stale-note { margin: 0; padding: 10px 14px; border-radius: 14px; background: var(--warn-bg); color: var(--warn-ink); border: 1px solid var(--warn-line); font-size: 0.85rem; }
.info-note {
  display: flex; gap: 10px; align-items: flex-start; margin: 0; padding: 12px 14px; border-radius: 14px;
  background: var(--info-bg); border: 1px solid var(--info-line); color: var(--info-ink); font-size: 0.85rem; line-height: 1.55;
}
.info-icon { flex-shrink: 0; margin-top: 2px; }

.day-group { display: flex; flex-direction: column; gap: 10px; }
.day-label { margin: 4px 4px 0; font-size: 0.82rem; font-weight: 600; color: var(--muted); }

.news-card {
  display: flex; gap: 12px; align-items: flex-start; padding: 16px; border-radius: 20px;
  background: var(--card); border: 1px solid var(--line); color: var(--ink); text-decoration: none;
}
a.news-card:hover { border-color: var(--muted); }
a.news-card:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.news-body { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 6px; }
.news-meta { display: flex; align-items: center; flex-wrap: wrap; gap: 4px 10px; font-size: 0.8rem; color: var(--muted); }
.news-source { font-weight: 700; color: var(--ink); }
.news-cat { font-size: 0.72rem; font-weight: 700; padding: 2px 9px; border-radius: 999px; white-space: nowrap; }
.cat-pm { background: var(--c-pm-bg); color: var(--c-pm-ink); }
.cat-warning { background: var(--c-warning-bg); color: var(--c-warning-ink); }
.cat-fire { background: var(--c-fire-bg); color: var(--c-fire-ink); }
.cat-measure { background: var(--c-measure-bg); color: var(--c-measure-ink); }
.news-provs { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 2px; }
.news-prov { font-size: 0.74rem; font-weight: 600; color: var(--muted); background: var(--track); border-radius: 999px; padding: 2px 9px; }
/* ข่าวของจังหวัดที่เลือก: กรอบสีเน้น (accent) หนากว่าการ์ดปกติ */
.news-card-mine { border: 2px solid var(--accent); padding: 15px; }
.section-title { margin: 4px 4px 0; font-family: var(--font-display); font-size: 1.05rem; font-weight: 600; }
.section-title-rest { margin-top: 12px; margin-bottom: -6px; }
.news-title { margin: 0; font-size: 0.97rem; font-weight: 600; line-height: 1.55; overflow-wrap: anywhere; }
/* ชื่อจังหวัดที่เลือก: ตัวหนาสี accent (เลิกใช้พื้นสีส้มแบบเดิม ที่ดูเหมือนคำเตือน) */
.news-hit { color: var(--accent); font-weight: 800; }
.news-ext { flex-shrink: 0; margin-top: 2px; color: var(--muted); }

.skeleton { flex-direction: column; gap: 10px; }
.sk { height: 14px; border-radius: 7px; background: var(--track); width: 92%; }
.sk-meta { height: 11px; width: 38%; }
.sk-line.short { width: 62%; }

.source-note { margin: 8px 0 0; text-align: center; font-size: 0.78rem; line-height: 1.6; color: var(--muted); }
</style>
