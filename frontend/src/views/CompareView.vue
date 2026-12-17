<script setup>

import { ref, computed, onMounted, watch } from "vue";
import { CircleCheck, CircleAlert, CircleX, ChevronDown, ChevronLeft, ChevronRight, MapPin } from "@lucide/vue";
import { provinceState, selectProvince } from "../provinces";
import ProvincePickerSheet from "../components/ProvincePickerSheet.vue";

const RANGE_OPTIONS = [7, 30, 90]; // วัน (API รับได้ถึง 90 = ครอบคลุมตั้งแต่เริ่มใช้ v3)
const HZ_TICKS = [1, 6, 12, 18, 24];
const MODEL_OPTIONS = [
  { value: "all", label: "ทุกโมเดล" },
  { value: "lightgbm_pooled_v3", label: "LightGBM v3" },
  { value: "xgboost_pooled_v3", label: "XGBoost v3" },
  { value: "naive_fallback", label: "Fallback (persistence)" },
];
const MODEL_LABEL = Object.fromEntries(MODEL_OPTIONS.map((m) => [m.value, m.label]));

const horizon = ref(12);
const chartDays = ref(7);
const model = ref("all");
const pickerOpen = ref(false);
const detailsEl = ref(null);

const selectedProvinceMeta = computed(
  () => provinceState.list.find((p) => p.province_en === provinceState.selected) || null
);

// ---------- ภาพรวม ----------
const overview = ref(null);
const overviewState = ref("loading"); // loading | error | content

async function loadOverview() {
  overviewState.value = "loading";
  try {
    const res = await fetch(`/api/comparison/overview?province=${provinceState.selected}&scope=current`);
    if (!res.ok) throw new Error(`Server error (${res.status})`);
    overview.value = await res.json();
    overviewState.value = "content";
  } catch (err) {
    overviewState.value = "error";
    console.error("โหลดภาพรวมความแม่นยำล้มเหลว:", err);
  }
}

function qualityForMae(mae) {
  if (mae <= 1.5) return { label: "แม่นยำมาก", cls: "good", icon: CircleCheck };
  if (mae <= 3) return { label: "แม่นยำดี", cls: "good", icon: CircleCheck };
  if (mae <= 5) return { label: "แม่นยำปานกลาง", cls: "moderate", icon: CircleAlert };
  return { label: "คลาดเคลื่อนค่อนข้างมาก", cls: "bad", icon: CircleX };
}

function biasVerdict(bias) {
  if (bias == null) return "";
  if (bias > 0.5) return "ทายต่ำกว่าจริง";
  if (bias < -0.5) return "ทายสูงกว่าจริง";
  return "ไม่มีอคติชัดเจน";
}

function coverageVerdict(pct) {
  if (pct == null) return "";
  const diff = pct - 90;
  if (Math.abs(diff) <= 5) return "ใกล้เป้า 90%";
  return diff < 0 ? "ต่ำกว่าเป้า (ช่วงแคบไป)" : "สูงกว่าเป้า (ช่วงกว้างไป)";
}

const fmtInt = (n) => (n ?? 0).toLocaleString("en-US");
const fmt2 = (v) => (v == null ? "–" : Number(v).toFixed(2));
const fmtSigned = (v) => (v == null ? "–" : (v > 0 ? "+" : v < 0 ? "−" : "") + Math.abs(v).toFixed(2));

const hasMatched = computed(() => overview.value && overview.value.n_matched > 0);
const quality = computed(() => (hasMatched.value ? qualityForMae(overview.value.overall_mae) : null));
const persistence = computed(() => overview.value?.persistence || null);

const sinceText = computed(() => {
  const s = overview.value?.current_since_utc;
  if (!s) return "";
  return new Date(s).toLocaleDateString("th-TH", { day: "numeric", month: "short", year: "numeric", timeZone: "Asia/Bangkok" });
});

// กราฟ MAE ต่อ horizon (t+1..t+24) เทียบ persistence — แตะจุดเพื่อเลือก horizon ให้กราฟด้านล่าง
const HZ = { w: 440, h: 190, left: 30, right: 12, top: 18, bottom: 24 };
const hzChart = computed(() => {
  const rows = (overview.value?.by_horizon || []).filter((r) => r.model_mae_paired != null && r.persistence_mae != null);
  if (!rows.length) return null;
  const max = Math.ceil(Math.max(...rows.map((r) => Math.max(r.model_mae_paired, r.persistence_mae))) + 0.3);
  const X = (h) => HZ.left + 8 + ((h - 1) / 23) * (HZ.w - HZ.left - HZ.right - 16);
  const Y = (v) => HZ.top + (1 - v / max) * (HZ.h - HZ.top - HZ.bottom);
  const step = max > 6 ? 2 : 1;
  const ticks = [];
  for (let v = 0; v <= max; v += step) ticks.push({ v, y: Y(v) });
  const path = (key) => rows.map((r, i) => `${i ? "L" : "M"}${X(r.horizon)},${Y(r[key])}`).join(" ");
  return {
    ticks,
    X,
    plotTop: HZ.top,
    plotH: HZ.h - HZ.top - HZ.bottom,
    model: path("model_mae_paired"),
    pers: path("persistence_mae"),
    points: rows.map((r) => ({ h: r.horizon, x: X(r.horizon), ym: Y(r.model_mae_paired), yp: Y(r.persistence_mae), m: r.model_mae_paired, p: r.persistence_mae })),
  };
});

// ป้ายแกน t+1/6/12/18/24 + horizon ที่เลือก (ซ่อนป้ายที่ชิดกันจนทับ)
const hzTickLabels = computed(() => [...HZ_TICKS.filter((t) => Math.abs(t - horizon.value) >= 2 || t === horizon.value), horizon.value]
  .filter((t, i, arr) => arr.indexOf(t) === i));

const selectedRow = computed(() => (overview.value?.by_horizon || []).find((b) => b.horizon === horizon.value) || null);
const selectedImprove = computed(() => {
  const r = selectedRow.value;
  if (!r || r.model_mae_paired == null || !r.persistence_mae) return null;
  return Math.round((1000 * (r.persistence_mae - r.model_mae_paired)) / r.persistence_mae) / 10;
});

const byModel = computed(() =>
  (overview.value?.by_model || []).map((m) => ({ ...m, label: MODEL_LABEL[m.model_used] || m.model_used }))
);

// เทียบ LGB กับ XGB บนชั่วโมงเดียวกัน (จาก prediction_shadow_log) ค่ารวมทุกจังหวัดอยู่บน จังหวัดที่เลือกอยู่ล่าง
const PAIRED_ROWS = [
  { key: "lgb", label: "LightGBM" },
  { key: "xgb", label: "XGBoost" },
  { key: "routed", label: "ที่ระบบใช้จริง (routing)" },
];
const paired = computed(() => overview.value?.paired_models || null);
const pairedBlocks = computed(() => {
  const p = paired.value;
  if (!p) return [];
  return [
    { key: "all", title: "ทุกจังหวัด", data: p.all },
    { key: "province", title: selectedProvinceMeta.value?.province_th || "จังหวัดที่เลือก", data: p.province },
  ];
});
const pairedSinceText = computed(() => {
  const s = paired.value?.since_utc;
  if (!s) return "";
  return new Date(s).toLocaleDateString("th-TH", { day: "numeric", month: "short", year: "numeric", timeZone: "Asia/Bangkok" });
});
const pairedCountText = (d) => `${fmtInt(d.n_pairs)} คู่ จาก ${fmtInt(d.n_rounds)} รอบ ใน ${fmtInt(d.n_days)} วัน`;
function pairedDiffText(d) {
  const diff = d.lgb_minus_xgb_mae;
  if (diff == null) return "";
  if (diff === 0) return "LightGBM กับ XGBoost มี MAE เท่ากัน";
  const pct = d.lgb_minus_xgb_pct != null ? ` (${Math.abs(d.lgb_minus_xgb_pct)}%)` : "";
  return `LightGBM ${diff < 0 ? "ต่ำกว่า" : "สูงกว่า"} XGBoost ${Math.abs(diff).toFixed(2)} µg/m³${pct}`;
}

// ---------- กราฟค่าพยากรณ์เทียบค่าจริง ----------
const series = ref(null);
const seriesState = ref("loading");

let seriesSeq = 0;
async function loadSeries() {
  const seq = ++seriesSeq;
  if (!series.value) seriesState.value = "loading";
  try {
    const q = `horizon=${horizon.value}&model=${model.value}&province=${provinceState.selected}&scope=current&days=${chartDays.value}`;
    const res = await fetch(`/api/comparison?${q}`);
    if (!res.ok) throw new Error(`Server error (${res.status})`);
    const data = await res.json();
    if (seq !== seriesSeq) return; // มีคำขอใหม่กว่าแล้ว (เลื่อนแถบเร็วๆ หรือเปลี่ยนจังหวัด)
    series.value = data;
    seriesState.value = "content";
  } catch (err) {
    if (seq !== seriesSeq) return;
    seriesState.value = "error";
    console.error("โหลดข้อมูลเปรียบเทียบล้มเหลว:", err);
  }
}

// เลื่อนแถบแล้วตัวเลข/กราฟ MAE เปลี่ยนทันที แต่รอหยุดเลื่อนสักครู่ค่อยดึงกราฟด้านล่าง
let seriesTimer = null;
function setHorizon(h) {
  const next = Math.min(24, Math.max(1, h));
  if (horizon.value === next) return;
  horizon.value = next;
  clearTimeout(seriesTimer);
  seriesTimer = setTimeout(loadSeries, 250);
}

function setRange(d) {
  if (chartDays.value === d) return;
  chartDays.value = d;
  loadSeries();
}

const CH = { w: 440, h: 230, left: 30, right: 12, top: 10, bottom: 26 };

const thaiDay = (d) => d.toLocaleDateString("th-TH", { day: "numeric", month: "short", timeZone: "Asia/Bangkok" });
const thaiClock = (d) => d.toLocaleTimeString("th-TH", { hour: "2-digit", minute: "2-digit", timeZone: "Asia/Bangkok" });

// แกน x เรียงตามเวลา แสดงเฉพาะชั่วโมงที่มีค่าจริงแล้ว ต่อกันเป็นเส้นเดียว
// (ช่วงที่แอปปิดไม่ทิ้งที่ว่างและไม่มีเส้นคั่น — หัวการ์ดบอกไว้) คั่นวันด้วยเส้นบาง
const chart = computed(() => {
  const items = (series.value?.points || [])
    .filter((p) => p.actual != null && p.target_time_utc)
    .map((p) => ({ ...p, d: new Date(p.target_time_utc) }));
  if (!items.length) return null;
  const n = items.length;

  const vals = items.flatMap((p) => [p.predicted, p.actual, p.pm25_lo, p.pm25_hi].filter((v) => v != null));
  const step = 10;
  const vmin = Math.max(0, Math.floor((Math.min(...vals) - 2) / step) * step);
  const vmax = Math.ceil((Math.max(...vals, 37.5) + 2) / step) * step;
  const plotW = CH.w - CH.left - CH.right - 16;
  const X = (i) => CH.left + 8 + (n > 1 ? (i / (n - 1)) * plotW : plotW / 2);
  const Y = (v) => CH.top + (1 - (v - vmin) / (vmax - vmin)) * (CH.h - CH.top - CH.bottom);
  const line = (key) => items.map((p, i) => `${i ? "L" : "M"}${X(i)},${Y(p[key])}`).join(" ");

  // แถบช่วงความเชื่อมั่นต่อเนื่อง แถวที่ไม่มีขอบเขต (เช่น Fallback) ใช้ค่าพยากรณ์ = แถบกว้าง 0 ตรงนั้น
  const hi = (p) => (p.pm25_hi != null ? p.pm25_hi : p.predicted);
  const lo = (p) => (p.pm25_lo != null ? p.pm25_lo : p.predicted);
  const band = n > 1
    ? items.map((p, i) => `${i ? "L" : "M"}${X(i)},${Y(hi(p))}`).join(" ") + " " +
      items.map((p, i) => [p, i]).reverse().map(([p, i]) => `L${X(i)},${Y(lo(p))}`).join(" ") + " Z"
    : null;

  const daySeps = [];
  const dayLabels = [];
  let lastKey = null;
  let lastLabelX = -99;
  items.forEach((p, i) => {
    const key = thaiDay(p.d);
    if (key === lastKey) return;
    if (i > 0 && chartDays.value <= 7) daySeps.push((X(i) + X(i - 1)) / 2);
    if (X(i) - lastLabelX > 44) {
      dayLabels.push({ x: X(i), text: key });
      lastLabelX = X(i);
    }
    lastKey = key;
  });

  const ticks = [];
  for (let v = vmin; v <= vmax; v += step) ticks.push({ v, y: Y(v) });

  return {
    ticks,
    band,
    predLine: n > 1 ? line("predicted") : `M${X(0) - 5},${Y(items[0].predicted)} L${X(0) + 5},${Y(items[0].predicted)}`,
    actualLine: n > 1 ? line("actual") : null,
    daySeps,
    dayLabels,
    threshold: vmax >= 37.5 && vmin <= 37.5 ? Y(37.5) : null,
    // ข้อมูลเยอะ (30/90 วัน) จุดจะทับกันเป็นแถบ จึงเหลือแค่เส้นค่าจริง
    showDots: n <= 120,
    dotR: n > 80 ? 1.8 : n > 40 ? 2.3 : 2.8,
    dots: items.map((p, i) => ({
      cx: X(i),
      cy: Y(p.actual),
      title: `${thaiDay(p.d)} ${thaiClock(p.d)} น.\nพยากรณ์ ${p.predicted}, จริง ${p.actual}` +
        (p.pm25_lo != null ? `\nช่วง ${p.pm25_lo}–${p.pm25_hi}` : "") + `\n${MODEL_LABEL[p.model_used] || p.model_used}`,
    })),
    n,
  };
});

const seriesSummary = computed(() => series.value?.summary || null);

function loadAll() {
  loadOverview();
  loadSeries();
}

onMounted(() => {
  loadAll();
  // จอกว้างวางรายละเอียดทางเทคนิคไว้ใต้กราฟฝั่งซ้าย เปิดไว้ให้เลยเพื่อใช้พื้นที่ข้างการ์ดเจาะดู
  if (detailsEl.value && window.matchMedia("(min-width: 1024px)").matches) detailsEl.value.open = true;
});
watch(() => provinceState.selected, loadAll);
</script>

<template>
  <div class="compare-page" :class="quality ? 'quality-' + quality.cls : ''">
    <div class="wrap">
      <header class="page-head">
        <h1 class="page-title">เปรียบเทียบผลพยากรณ์</h1>
        <button type="button" class="province-chip" aria-haspopup="dialog" @click="pickerOpen = true">
          <MapPin :size="18" :stroke-width="2" aria-hidden="true" />
          <span class="province-chip-name">{{ selectedProvinceMeta?.province_th || "..." }}</span>
          <span v-if="selectedProvinceMeta?.is_zero_shot" class="zs-badge">zero-shot</span>
          <ChevronDown :size="16" :stroke-width="2" aria-hidden="true" />
        </button>
      </header>

      <div class="layout">
      <!-- 1. สรุปความแม่นยำโดยรวม: MAE, เทียบ persistence, coverage, bias -->
      <section class="card hero-card area-hero" aria-label="สรุปความแม่นยำโดยรวม">
        <div v-if="overviewState === 'loading'" class="skeleton skeleton-hero"></div>
        <div v-else-if="overviewState === 'error'" class="error-box">
          <p>โหลดภาพรวมความแม่นยำไม่สำเร็จ</p>
          <button class="retry-btn" @click="loadOverview">ลองอีกครั้ง</button>
        </div>
        <div v-else-if="!hasMatched" class="hero-empty">
          ยังไม่มีข้อมูลค่าจริงมาเทียบเลยสักคู่ (มีการพยากรณ์ไว้ทั้งหมด {{ fmtInt(overview.n_total) }} รายการ)
          เปิดหน้านี้ใหม่อีกครั้งหลังผ่านไปสักพัก
        </div>
        <div v-else class="hero-grid">
          <div class="hero-main">
            <span class="verdict">
              <component :is="quality.icon" :size="20" :stroke-width="2.4" aria-hidden="true" />
              {{ quality.label }}
            </span>
            <div class="big">
              <span class="big-label">MAE</span>
              <span class="big-num">±{{ fmt2(overview.overall_mae) }}</span>
              <span class="big-unit">µg/m³</span>
            </div>
            <p class="fine">
              {{ fmtInt(overview.n_matched) }} คู่ ทุก horizon เฉพาะ v3<template v-if="sinceText"> ตั้งแต่ {{ sinceText }}</template>
            </p>
          </div>
          <dl class="hero-stats">
            <div v-if="persistence && persistence.n > 0">
              <dt>{{ persistence.improve_pct >= 0 ? "ดีกว่า persistence" : "แย่กว่า persistence" }}</dt>
              <dd>{{ Math.abs(persistence.improve_pct) }}%</dd>
              <span class="hs-sub">MAE ±{{ fmt2(persistence.persistence_mae) }}</span>
            </div>
            <div>
              <dt>Coverage 90%</dt>
              <dd>{{ overview.overall_coverage_pct != null ? overview.overall_coverage_pct + "%" : "–" }}</dd>
              <span class="hs-sub">{{ coverageVerdict(overview.overall_coverage_pct) }}</span>
            </div>
            <div>
              <dt>Bias</dt>
              <dd>{{ fmtSigned(overview.overall_bias) }}</dd>
              <span class="hs-sub">{{ biasVerdict(overview.overall_bias) }}</span>
            </div>
          </dl>
        </div>
      </section>

      <!-- 2. MAE ต่อ horizon เทียบ persistence แตะจุดเพื่อเลือก horizon ให้การ์ดถัดไป -->
      <section v-if="hasMatched" class="card area-hz" aria-label="ความแม่นยำตามระยะเวลาที่พยากรณ์ล่วงหน้า">
        <h2 class="section-title">ความแม่นยำตามชั่วโมงล่วงหน้า</h2>
        <p class="section-cap">MAE (µg/m³) ของ t+1 ถึง t+24 เทียบ persistence แตะจุดเพื่อเจาะดู horizon นั้น</p>
        <div v-if="hzChart" class="chart-wrap">
          <svg :viewBox="`0 0 ${HZ.w} ${HZ.h}`" width="100%" role="img" aria-label="MAE ต่อ horizon ของโมเดลเทียบ persistence">
            <g v-for="tk in hzChart.ticks" :key="tk.v">
              <line :x1="HZ.left" :x2="HZ.w - HZ.right" :y1="tk.y" :y2="tk.y" class="grid-line" />
              <text :x="HZ.left - 6" :y="tk.y + 3.5" text-anchor="end" class="axis-label">{{ tk.v }}</text>
            </g>
            <rect :x="hzChart.X(horizon) - 8" :y="hzChart.plotTop" width="16" :height="hzChart.plotH" rx="5" class="hz-sel" />
            <text
              v-for="h in hzTickLabels"
              :key="'t' + h"
              :x="hzChart.X(h)"
              :y="HZ.h - 7"
              text-anchor="middle"
              class="axis-label"
              :class="{ 'axis-label-on': h === horizon }"
            >t+{{ h }}</text>
            <path :d="hzChart.pers" class="pers-line" />
            <path :d="hzChart.model" class="model-line" />
            <g v-for="pt in hzChart.points" :key="pt.h">
              <circle :cx="pt.x" :cy="pt.yp" :r="pt.h === horizon ? 3.6 : 2" class="pers-dot" />
              <circle :cx="pt.x" :cy="pt.ym" :r="pt.h === horizon ? 4 : 2.4" class="model-dot" />
              <rect
                :x="pt.x - 8"
                :y="hzChart.plotTop"
                width="16"
                :height="hzChart.plotH + 18"
                class="hz-hit"
                @click="setHorizon(pt.h)"
              >
                <title>t+{{ pt.h }}: โมเดล {{ fmt2(pt.m) }}, persistence {{ fmt2(pt.p) }}</title>
              </rect>
            </g>
          </svg>
        </div>
        <div class="key">
          <span><i class="key-line"></i>โมเดล (Dynamic Routing)</span>
          <span><i class="key-dash"></i>Persistence</span>
        </div>
      </section>

      <!-- 3. เจาะดูทีละ horizon: ตัวเลือก + ตัวเลขของ horizon นั้น + กราฟค่าพยากรณ์เทียบค่าจริง -->
      <section class="card area-drill" aria-label="เจาะดูทีละ horizon">
        <div class="drill-head">
          <h2 class="section-title">เจาะดูทีละ horizon</h2>
          <div class="picker">
            <button type="button" class="step" :disabled="horizon <= 1" aria-label="horizon ก่อนหน้า" @click="setHorizon(horizon - 1)">
              <ChevronLeft :size="18" :stroke-width="2" aria-hidden="true" />
            </button>
            <span class="hval">t+{{ horizon }} ชม.</span>
            <button type="button" class="step" :disabled="horizon >= 24" aria-label="horizon ถัดไป" @click="setHorizon(horizon + 1)">
              <ChevronRight :size="18" :stroke-width="2" aria-hidden="true" />
            </button>
          </div>
        </div>
        <input
          class="hz-range"
          type="range"
          min="1"
          max="24"
          :value="horizon"
          aria-label="เลือก horizon"
          @input="setHorizon(Number($event.target.value))"
        />
        <dl v-if="selectedRow" class="readout">
          <div><dt>MAE โมเดล</dt><dd>±{{ fmt2(selectedRow.model_mae_paired) }}</dd></div>
          <div><dt>MAE persistence</dt><dd>±{{ fmt2(selectedRow.persistence_mae) }}</dd></div>
          <div>
            <dt>{{ selectedImprove != null && selectedImprove < 0 ? "แย่กว่า persistence" : "ดีกว่า persistence" }}</dt>
            <dd>{{ selectedImprove != null ? Math.abs(selectedImprove) + "%" : "–" }}</dd>
          </div>
          <div>
            <dt>Coverage</dt>
            <dd>
              {{ selectedRow.coverage_pct != null ? selectedRow.coverage_pct + "%" : "–" }}
              <span class="ro-n">n={{ fmtInt(selectedRow.n_paired) }}</span>
            </dd>
          </div>
        </dl>

        <div class="chart-head">
          <h3 class="sub-title">ค่าพยากรณ์เทียบค่าจริง</h3>
          <div class="range-seg" role="group" aria-label="ช่วงเวลาของกราฟ">
            <button
              v-for="d in RANGE_OPTIONS"
              :key="d"
              type="button"
              :aria-pressed="chartDays === d"
              @click="setRange(d)"
            >{{ d }} วัน</button>
          </div>
        </div>
        <p class="section-cap">
          <template v-if="chart">
            {{ chartDays }} วันล่าสุด {{ fmtInt(chart.n) }} คู่<template v-if="model !== 'all'"> เฉพาะ {{ MODEL_LABEL[model] }}</template><template v-if="seriesSummary && seriesSummary.mae != null"> MAE ±{{ fmt2(seriesSummary.mae) }} µg/m³</template>
          </template>
          <template v-else>{{ chartDays }} วันล่าสุด</template>
        </p>

        <div v-if="seriesState === 'loading'" class="skeleton skeleton-chart"></div>
        <div v-else-if="seriesState === 'error'" class="error-box">
          <p>ไม่สามารถโหลดข้อมูลได้ ลองใหม่อีกครั้ง</p>
          <button class="retry-btn" @click="loadSeries">ลองอีกครั้ง</button>
        </div>
        <div v-else-if="!chart" class="empty-msg">
          ยังไม่มีค่าจริงให้เทียบสำหรับ t+{{ horizon }} ชม. ใน {{ chartDays }} วันล่าสุด
          ต้องรอจนถึงเวลาที่พยากรณ์ไว้ก่อน แล้วเปิดหน้านี้ใหม่
        </div>
        <template v-else>
          <div class="chart-wrap">
            <svg
              :viewBox="`0 0 ${CH.w} ${CH.h}`"
              width="100%"
              role="img"
              :aria-label="`กราฟค่าพยากรณ์ t+${horizon} ชม. เทียบค่าจริง ${chart.n} คู่ล่าสุด`"
            >
              <g v-for="tk in chart.ticks" :key="tk.v">
                <line :x1="CH.left" :x2="CH.w - CH.right" :y1="tk.y" :y2="tk.y" class="grid-line" />
                <text :x="CH.left - 6" :y="tk.y + 3.5" text-anchor="end" class="axis-label">{{ tk.v }}</text>
              </g>
              <line v-for="(sx, i) in chart.daySeps" :key="'s' + i" :x1="sx" :x2="sx" :y1="CH.top" :y2="CH.h - CH.bottom" class="day-sep" />
              <path v-if="chart.band" :d="chart.band" class="band" />
              <line v-if="chart.threshold != null" :x1="CH.left" :x2="CH.w - CH.right" :y1="chart.threshold" :y2="chart.threshold" class="threshold-line" />
              <path v-if="chart.actualLine" :d="chart.actualLine" class="actual-line" :class="{ 'actual-line-solo': !chart.showDots }" />
              <path :d="chart.predLine" class="pred-line" />
              <circle v-for="(dot, i) in chart.showDots ? chart.dots : []" :key="'d' + i" :cx="dot.cx" :cy="dot.cy" :r="chart.dotR" class="actual-dot">
                <title>{{ dot.title }}</title>
              </circle>
              <text v-for="(lb, i) in chart.dayLabels" :key="'x' + i" :x="lb.x" :y="CH.h - 8" class="axis-label">{{ lb.text }}</text>
            </svg>
          </div>
          <div class="key">
            <span><i class="key-line"></i>ค่าพยากรณ์</span>
            <span v-if="chart.showDots"><i class="key-dot"></i>ค่าจริง</span>
            <span v-else><i class="key-line key-line-actual"></i>ค่าจริง</span>
            <span><i class="key-swatch" style="background: var(--band)"></i>ช่วงความเชื่อมั่น 90%</span>
            <span v-if="chart.threshold != null"><i class="key-threshold"></i>เกณฑ์ 37.5</span>
          </div>
          <p class="key-note">ชั่วโมงที่ไม่มีข้อมูลจะต่อเส้นข้ามไป</p>
        </template>
      </section>

      <!-- 5. รายละเอียดทางเทคนิค -->
      <details ref="detailsEl" class="card details-card area-details">
        <summary>
          ดูรายละเอียดทางเทคนิค
          <ChevronDown class="chev" :size="16" :stroke-width="2" aria-hidden="true" />
        </summary>
        <div class="details-body">
          <template v-if="paired">
            <h3 class="sub-title">เทียบ LightGBM กับ XGBoost บนชั่วโมงเดียวกัน</h3>
            <p class="details-note top">
              ระบบเก็บค่าของทั้งสองโมเดลทุกรอบที่พยากรณ์<template v-if="pairedSinceText"> ตั้งแต่ {{ pairedSinceText }}</template>
              ทุกค่าในส่วนนี้คิดจากชั่วโมงชุดเดียวกัน จึงเทียบกันได้ตรงๆ
            </p>
            <div v-for="b in pairedBlocks" :key="b.key" class="paired-block">
              <div class="paired-head">
                <span class="paired-title">{{ b.title }}</span>
                <span class="paired-count">{{ pairedCountText(b.data) }}</span>
              </div>
              <div v-if="b.data.enough" class="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>โมเดล</th>
                      <th class="num">MAE</th>
                      <th class="num">Coverage</th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr v-for="r in PAIRED_ROWS" :key="r.key" :class="{ routed: r.key === 'routed' }">
                      <td>{{ r.label }}</td>
                      <td class="num">{{ fmt2(b.data.models[r.key].mae) }}</td>
                      <td class="num">{{ b.data.models[r.key].coverage_pct != null ? b.data.models[r.key].coverage_pct + "%" : "–" }}</td>
                    </tr>
                  </tbody>
                </table>
                <p class="paired-diff">{{ pairedDiffText(b.data) }}</p>
              </div>
              <template v-else>
                <div class="paired-bar" role="progressbar" :aria-valuenow="b.data.n_days" aria-valuemin="0" :aria-valuemax="paired.min_days">
                  <i :style="{ width: Math.min(100, (100 * b.data.n_days) / paired.min_days) + '%' }"></i>
                </div>
                <p class="details-note tight">
                  {{ b.key === "province" ? "ข้อมูลจังหวัดนี้ยังน้อย" : "ข้อมูลยังน้อย" }}
                  จะแสดงตัวเลขเมื่อมีข้อมูลอย่างน้อย {{ paired.min_days }} วัน
                </p>
              </template>
            </div>
            <p class="details-note">
              ผลทดสอบบนข้อมูลหลังช่วงเทรน (2 ก.ค.–9 ธ.ค. 2569, 1.24 ล้านคู่): ทั้งสองโมเดลไม่ต่างกันอย่างมีนัยสำคัญ
              ตัวเลขในส่วนนี้ใช้ติดตามผลตอนใช้งานจริง ไม่ใช่ข้อสรุปว่าโมเดลไหนดีกว่า
            </p>
          </template>

          <h3 class="sub-title spaced">แถวที่ routing เลือกแต่ละโมเดล</h3>
          <div class="table-wrap" v-if="byModel.length">
            <table>
              <thead>
                <tr>
                  <th>โมเดล</th>
                  <th class="num">n</th>
                  <th class="num">MAE</th>
                  <th class="num">Bias</th>
                  <th class="num">Coverage</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="m in byModel" :key="m.model_used">
                  <td>{{ m.label }}</td>
                  <td class="num">{{ fmtInt(m.n) }}</td>
                  <td class="num">{{ fmt2(m.mae) }}</td>
                  <td class="num">{{ fmtSigned(m.bias) }}</td>
                  <td class="num">{{ m.coverage_pct != null ? m.coverage_pct + "%" : "–" }}</td>
                </tr>
              </tbody>
            </table>
          </div>
          <p v-else class="details-note">ยังไม่มีข้อมูลแยกตามโมเดล</p>
          <p v-if="byModel.length" class="details-note">
            แต่ละโมเดลคิดจากชั่วโมงที่ routing เลือกให้ ซึ่งเป็นคนละชุดกัน ใช้ดูว่าแต่ละโมเดลทำงานได้ดีแค่ไหนตอนถูกเลือก
            แต่เทียบตัวเลขของสองโมเดลตรงๆ ไม่ได้
          </p>

          <div class="ctl">
            <label>
              กรองกราฟเฉพาะโมเดล
              <select v-model="model" @change="loadSeries">
                <option v-for="m in MODEL_OPTIONS" :key="m.value" :value="m.value">{{ m.label }}</option>
              </select>
            </label>
          </div>
          <p class="details-note">
            นับเฉพาะโมเดลรุ่นที่ใช้งานอยู่ (v3) และเฉพาะค่าที่พยากรณ์ตอนใช้งานจริง ไม่นับโมเดลรุ่นก่อนหน้า
            (v2 ที่ป้ายเวลาผิด, โมเดลรวมหลายจังหวัดรุ่นแรก และโมเดลสถานีเดียว)
            Fallback (ถ้ามี) ไม่มี coverage เพราะช่วงกว้างเป็น 0 ส่วน persistence เทียบบนคู่ชุดเดียวกับโมเดล
          </p>
        </div>
      </details>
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
.compare-page {
  --good: #22c55e;
  --moderate: #eab308;
  --bad: #ef4444;
  --predicted: var(--accent);
  --actual: var(--ink);
  --persistence: #a8a194;
  --band: rgba(37, 99, 235, 0.1);
  --threshold: #c2410c;

  --hero-bg: var(--card);
  --hero-ink: var(--ink);

  min-height: 100vh;
  background: var(--ground);
  color: var(--ink);
  padding: var(--app-top-offset) 16px calc(var(--app-bottom-offset) + 24px);
}
:root[data-theme="dark"] .compare-page {
  --persistence: #6b717c;
  --band: rgba(96, 165, 250, 0.16);
  --threshold: #fb923c;
}

.compare-page.quality-good     { --hero-bg: #dff4e6; --hero-ink: #14532d; }
.compare-page.quality-moderate { --hero-bg: #faefc1; --hero-ink: #4f3b00; }
.compare-page.quality-bad      { --hero-bg: #fadada; --hero-ink: #7f1d1d; }
:root[data-theme="dark"] .compare-page.quality-good     { --hero-bg: #12291b; --hero-ink: #bdebcb; }
:root[data-theme="dark"] .compare-page.quality-moderate { --hero-bg: #2b2410; --hero-ink: #f5de8a; }
:root[data-theme="dark"] .compare-page.quality-bad      { --hero-bg: #351516; --hero-ink: #ffb8b8; }

.wrap { max-width: 640px; margin: 0 auto; }

.page-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; margin-bottom: 16px; }
.layout { display: grid; grid-template-columns: minmax(0, 1fr); gap: 14px; }
.layout > .card { margin-bottom: 0; }
@media (min-width: 1024px) {
  .wrap { max-width: 1120px; }
  .layout {
    grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
    grid-template-areas: "hero hero" "hz drill" "details drill";
    grid-template-rows: auto auto 1fr;
    align-items: start;
  }
  .area-hero { grid-area: hero; }
  .area-hz { grid-area: hz; }
  .area-drill { grid-area: drill; }
  .area-details { grid-area: details; }
}
.province-chip {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  min-height: 44px;
  padding: 0 14px 0 12px;
  border-radius: 22px;
  border: 1px solid var(--line);
  background: var(--card);
  color: var(--ink);
  font-family: inherit;
  font-size: 1rem;
  font-weight: 600;
  cursor: pointer;
}
.province-chip:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.zs-badge {
  font-size: 0.7rem;
  font-weight: 600;
  padding: 2px 8px;
  border-radius: 999px;
  background: var(--track);
  color: var(--muted);
}

.page-title {
  font-family: var(--font-display);
  font-size: 1.45rem;
  font-weight: 700;
  margin: 0;
}
.subtitle { color: var(--muted); font-size: 0.9rem; margin: 0 0 16px; line-height: 1.5; }

.card {
  background: var(--card);
  border: 1px solid var(--line);
  border-radius: 24px;
  padding: 20px;
  margin-bottom: 14px;
}

.hero-card {
  background: var(--hero-bg);
  color: var(--hero-ink);
  border-color: transparent;
  transition: background 0.4s ease, color 0.4s ease;
}
.compare-page:not([class*="quality-"]) .hero-card { border-color: var(--line); }
.verdict { display: inline-flex; align-items: center; gap: 6px; font-weight: 700; font-size: 0.95rem; }
.hero-grid { display: grid; gap: 18px; }
@media (min-width: 760px) {
  .hero-grid { grid-template-columns: auto minmax(0, 1fr); align-items: end; gap: 40px; }
}
.big { display: flex; align-items: baseline; gap: 8px; margin: 6px 0 4px; flex-wrap: wrap; }
.big-label { font-size: 1rem; font-weight: 600; }
.big-num {
  font-family: var(--font-display);
  font-size: 3rem;
  font-weight: 700;
  line-height: 1;
  font-variant-numeric: tabular-nums;
}
.big-unit { font-size: 0.95rem; font-weight: 600; }
.fine { font-size: 0.8rem; opacity: 0.85; line-height: 1.55; margin: 6px 0 0; }
.hero-stats {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 12px;
  margin: 0;
  padding-top: 14px;
  border-top: 1px solid color-mix(in srgb, var(--hero-ink) 18%, transparent);
}
@media (min-width: 760px) { .hero-stats { padding-top: 0; border-top: 0; } }
.hero-stats dt { font-size: 0.75rem; opacity: 0.8; }
.hero-stats dd { margin: 2px 0 0; font-size: 1.2rem; font-weight: 700; line-height: 1.2; font-variant-numeric: tabular-nums; }
.hs-sub { display: block; font-size: 0.72rem; opacity: 0.8; line-height: 1.4; margin-top: 2px; }
.hero-empty { font-size: 0.92rem; line-height: 1.6; color: var(--ink); }

.section-title { font-size: 1rem; font-weight: 700; margin: 0 0 4px; }
.section-cap { color: var(--muted); font-size: 0.82rem; margin: 0 0 14px; line-height: 1.5; }

.key { display: flex; gap: 14px; flex-wrap: wrap; font-size: 0.78rem; color: var(--muted); margin-top: 6px; }
.key span { display: inline-flex; align-items: center; gap: 5px; }
.key-swatch { display: inline-block; width: 12px; height: 12px; border-radius: 3px; }
.key-line { display: inline-block; width: 14px; height: 3px; border-radius: 2px; background: var(--predicted); }
.key-line-actual { background: var(--actual); opacity: 0.8; }
.key-dot { display: inline-block; width: 8px; height: 8px; border-radius: 50%; background: var(--actual); }
.key-threshold { display: inline-block; width: 14px; border-top: 2px dashed var(--threshold); }
.key-dash { display: inline-block; width: 14px; border-top: 2px dashed var(--persistence); }

.chart-head { display: flex; justify-content: space-between; align-items: center; gap: 10px; flex-wrap: wrap; margin-bottom: 4px; }
.chart-head .section-title { margin: 0; }
.range-seg { display: inline-flex; background: var(--track); border-radius: 999px; padding: 3px; gap: 2px; }
.range-seg button {
  font: inherit;
  font-size: 0.8rem;
  font-weight: 600;
  border: 0;
  background: transparent;
  color: var(--muted);
  padding: 6px 12px;
  border-radius: 999px;
  cursor: pointer;
  min-height: 34px;
}
.range-seg button[aria-pressed="true"] { background: var(--card); color: var(--ink); box-shadow: 0 1px 3px rgba(0, 0, 0, 0.12); }
.range-seg button:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.drill-head { display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; }
.drill-head .section-title { margin: 0; }
.picker { display: flex; align-items: center; gap: 8px; }
.step {
  width: 40px;
  height: 40px;
  flex: none;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border-radius: 50%;
  border: 1px solid var(--line);
  background: var(--card);
  color: var(--ink);
  cursor: pointer;
}
.step:disabled { opacity: 0.35; cursor: default; }
.step:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.hval {
  font-family: var(--font-display);
  font-weight: 700;
  font-size: 1.2rem;
  min-width: 86px;
  text-align: center;
  font-variant-numeric: tabular-nums;
}
.hz-range { display: block; width: 100%; margin: 12px 0 0; accent-color: var(--accent); }
.readout {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
  margin: 14px 0 18px;
  padding: 12px 0;
  border-top: 1px solid var(--line);
  border-bottom: 1px solid var(--line);
}
.readout dt { font-size: 0.72rem; color: var(--muted); }
.readout dd { margin: 2px 0 0; font-weight: 700; font-size: 1.05rem; font-variant-numeric: tabular-nums; }
.ro-n { font-weight: 400; font-size: 0.72rem; color: var(--muted); margin-left: 2px; }
@media (max-width: 520px) { .readout { grid-template-columns: repeat(2, minmax(0, 1fr)); row-gap: 14px; } }
.key-note { font-size: 0.72rem; color: var(--muted); margin: 6px 0 0; }

.chart-wrap { overflow-x: auto; margin: 0 -4px; }
.chart-wrap svg { display: block; max-height: 300px; }
.chart-wrap :deep(.axis-label) { font-size: 9.5px; fill: var(--muted); }
.chart-wrap :deep(.grid-line) { stroke: var(--line); stroke-width: 1; }
.chart-wrap :deep(.threshold-line) { stroke: var(--threshold); stroke-width: 1.5; stroke-dasharray: 5 4; }
.chart-wrap :deep(.day-sep) { stroke: var(--line); stroke-width: 1; }
.chart-wrap :deep(.actual-line) { fill: none; stroke: var(--actual); stroke-width: 1.4; stroke-opacity: 0.5; stroke-linejoin: round; }
.chart-wrap :deep(.actual-line-solo) { stroke-width: 1.6; stroke-opacity: 0.85; }
.chart-wrap :deep(.axis-label-on) { fill: var(--ink); font-weight: 700; }
.chart-wrap :deep(.hz-sel) { fill: color-mix(in srgb, var(--accent) 10%, transparent); }
.chart-wrap :deep(.hz-hit) { fill: transparent; cursor: pointer; }
.chart-wrap :deep(.model-line) { fill: none; stroke: var(--predicted); stroke-width: 2.4; stroke-linejoin: round; }
.chart-wrap :deep(.pers-line) { fill: none; stroke: var(--persistence); stroke-width: 2; stroke-dasharray: 5 4; }
.chart-wrap :deep(.model-dot) { fill: var(--predicted); }
.chart-wrap :deep(.pers-dot) { fill: var(--card); stroke: var(--persistence); stroke-width: 1.6; }
.chart-wrap :deep(.band) { fill: var(--band); }
.chart-wrap :deep(.pred-line) { fill: none; stroke: var(--predicted); stroke-width: 2.2; stroke-linejoin: round; }
.chart-wrap :deep(.actual-dot) { fill: var(--actual); }

@media (max-width: 400px) {
  .big-num { font-size: 2.5rem; }
}

.details-card { padding: 0; }
.details-card summary {
  list-style: none;
  cursor: pointer;
  padding: 16px 20px;
  font-weight: 600;
  font-size: 0.9rem;
  display: flex;
  justify-content: space-between;
  align-items: center;
  border-radius: 24px;
}
.details-card summary::-webkit-details-marker { display: none; }
.details-card summary:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.details-card .chev { transition: transform 0.2s ease; }
.details-card[open] .chev { transform: rotate(180deg); }
.details-body { padding: 0 20px 18px; }
.table-wrap { overflow-x: auto; }
table { width: 100%; border-collapse: collapse; font-size: 0.82rem; }
th, td { text-align: left; padding: 8px 6px; border-bottom: 1px solid var(--line); white-space: nowrap; }
th { color: var(--muted); font-weight: 600; }
.num { text-align: right; font-variant-numeric: tabular-nums; }
.ctl { display: flex; flex-direction: column; gap: 8px; margin-top: 14px; font-size: 0.85rem; }
.ctl select {
  font: inherit;
  margin-left: 6px;
  padding: 6px 10px;
  border-radius: 10px;
  border: 1px solid var(--line);
  background: var(--card);
  color: var(--ink);
}
.ctl select:focus { outline: none; border-color: var(--accent); box-shadow: 0 0 0 3px color-mix(in srgb, var(--accent) 20%, transparent); }
.details-note { font-size: 0.78rem; color: var(--muted); margin: 12px 0 0; line-height: 1.5; }
.details-note.top { margin: 2px 0 12px; }
.details-note.tight { margin-top: 6px; }
.sub-title { font-size: 0.9rem; font-weight: 700; margin: 0; }
.sub-title.spaced { margin-top: 22px; margin-bottom: 6px; }
.paired-block { padding: 10px 0 12px; border-top: 1px solid var(--line); }
.paired-head { display: flex; justify-content: space-between; align-items: baseline; gap: 8px; flex-wrap: wrap; margin-bottom: 4px; }
.paired-title { font-weight: 600; font-size: 0.85rem; }
.paired-count { font-size: 0.75rem; color: var(--muted); font-variant-numeric: tabular-nums; }
.paired-diff { font-size: 0.82rem; font-weight: 600; margin: 8px 0 0; }
tr.routed td { font-weight: 700; }
.paired-bar { height: 8px; background: var(--track); border-radius: 99px; overflow: hidden; margin-top: 6px; }
.paired-bar i { display: block; height: 100%; background: var(--accent); border-radius: 99px; }

.empty-msg { color: var(--muted); font-size: 0.85rem; text-align: center; padding: 24px; }

.skeleton {
  background: linear-gradient(90deg, var(--line) 25%, transparent 37%, var(--line) 63%);
  background-size: 400% 100%;
  animation: shimmer 1.4s ease infinite;
  border-radius: 12px;
}
@keyframes shimmer {
  0% { background-position: 100% 50%; }
  100% { background-position: 0 50%; }
}
.skeleton-hero { height: 130px; }
.skeleton-chart { width: 100%; height: 220px; }

.error-box { text-align: center; padding: 24px 12px; }
.error-box p { color: var(--muted); margin: 0 0 14px; }
.retry-btn {
  min-height: 44px;
  background: var(--accent);
  color: #fff;
  border: none;
  padding: 0 24px;
  border-radius: 22px;
  font-family: inherit;
  font-size: 0.95rem;
  font-weight: 600;
  cursor: pointer;
}
.retry-btn:hover { opacity: 0.9; }

@media (prefers-reduced-motion: reduce) {
  .hero-card, .skeleton, .details-card .chev { animation: none; transition: none; }
}
</style>
