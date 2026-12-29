<script setup>
import { ref, computed, watch, onMounted, onUnmounted, nextTick } from "vue";
import { MapPin, ChevronDown, RotateCw } from "@lucide/vue";
import { provinceState, selectProvince } from "../provinces";
import { PM25_LEVELS, levelIndex } from "../pm25Levels";
import ProvincePickerSheet from "../components/ProvincePickerSheet.vue";
import { t, isEn, clock, provinceName } from "../i18n";
import { smoothPathD, toRuns } from "../chartPath";

// หน้า "ย้อนหลัง": ค่า PM2.5 ที่วัดได้จริง (OpenAQ /hours) ไม่ใช่ค่าพยากรณ์
// ขอ 90 วันครั้งเดียวจาก /api/pm25/history แล้วตัดเป็น 7/30/90 วันฝั่งนี้เอง
// กราฟหน้าตาเหมือนการ์ดรายชั่วโมงหน้าแรก (ช่องละ 64px + เส้นส้ม) แต่ 1 ช่อง = 1 วัน
const RANGES = [7, 30, 90];
const FETCH_DAYS = 90;
const CELL_W = 64;
const PAD_X = 16;
const CHART_H = 130;
const CHART_PAD = { top: 14, bottom: 12 };
const THRESHOLD = 37.5;

const state = ref("loading"); // "loading" | "error" | "content"
const errorMsg = ref("");
const allDays = ref([]);
const minHours = ref(18);
const stale = ref(false);
const rangeDays = ref(30);
const selDate = ref(null);
const pickerOpen = ref(false);
const scrollEl = ref(null);

const provinceLabel = computed(() => {
  const p = provinceState.list.find((x) => x.province_en === provinceState.selected);
  return provinceName(p) || "...";
});

let requestSeq = 0;
async function load() {
  const seq = ++requestSeq;
  state.value = "loading";
  errorMsg.value = "";
  try {
    const res = await fetch(`/api/pm25/history?province=${provinceState.selected}&days=${FETCH_DAYS}`);
    const data = await res.json().catch(() => ({}));
    if (seq !== requestSeq) return; // ผู้ใช้เปลี่ยนจังหวัดระหว่างรอ ทิ้งผลของคำขอเก่า
    if (!res.ok) throw new Error(data.error || `Server error (${res.status})`);
    allDays.value = data.days || [];
    minHours.value = data.min_hours ?? 18;
    stale.value = !!data.stale;
    const today = allDays.value.at(-1)?.date ?? null;
    selDate.value = today;
    state.value = "content";
    await nextTick();
    scrollToEnd();
  } catch (err) {
    if (seq !== requestSeq) return;
    errorMsg.value = err.message || String(err);
    state.value = "error";
  }
}

onMounted(load);
watch(() => provinceState.selected, load);

// ===== อันดับทั้งภาค (/api/pm25/history/ranking) โหลดครั้งเดียวได้ครบ 7/30/90 วัน แยกจากข้อมูลจังหวัด
// เปลี่ยนจังหวัดไม่ต้องโหลดใหม่ แค่เปลี่ยนแถวที่ถูกเน้น ผิดพลาดก็ซ่อนการ์ดนี้ ไม่กระทบส่วนอื่นของหน้า
const ranking = ref(null);
const rankingFailed = ref(false);
async function loadRanking() {
  rankingFailed.value = false;
  try {
    const res = await fetch("/api/pm25/history/ranking");
    if (!res.ok) throw new Error(String(res.status));
    ranking.value = await res.json();
  } catch {
    rankingFailed.value = true;
  }
}
onMounted(loadRanking);
const rankRows = computed(() => (ranking.value?.ranges?.[String(rangeDays.value)] || []).filter((r) => r.avg != null));
const rankMax = computed(() => Math.max(...rankRows.value.map((r) => r.avg), 1));
const myRank = computed(() => rankRows.value.findIndex((r) => r.province_en === provinceState.selected) + 1);
// ย่อไว้ 5 อันดับแรก ถ้าจังหวัดที่เปิดดูไม่ติด 5 อันดับ ต่อแถวของจังหวัดนั้นไว้ท้าย (มีเส้นประคั่นว่าข้ามอันดับไป)
const RANK_TOP = 5;
const rankExpanded = ref(false);
const rankVisible = computed(() => {
  const all = rankRows.value.map((r, i) => ({ r, i, gapBefore: false }));
  if (rankExpanded.value) return all;
  const top = all.slice(0, RANK_TOP);
  if (myRank.value > RANK_TOP) top.push({ ...all[myRank.value - 1], gapBefore: true });
  return top;
});
// ชื่อจังหวัดตามภาษาที่เลือก ใช้รายชื่อจาก /api/provinces ถ้ายังไม่โหลดใช้ชื่อไทยจาก API อันดับ
const rankName = (r) => provinceName(provinceState.list.find((p) => p.province_en === r.province_en)) || r.province_th;
function pickProvinceFromRanking(en) {
  if (en === provinceState.selected) return;
  selectProvince(en);
  window.scrollTo({ top: 0, behavior: "smooth" });
}

// ===== ข้อมูลตามช่วงที่เลือก =====
const todayDate = computed(() => allDays.value.at(-1)?.date ?? null);
const days = computed(() => allDays.value.slice(-rangeDays.value));
const isToday = (d) => d.date === todayDate.value;
const isFull = (d) => d.n >= minHours.value;
// วันนี้ยังไม่จบ จึงไม่ติดป้าย "ไม่ครบ" (แต่ถ้ายังไม่ถึงเกณฑ์ ก็ไม่ถูกนับเป็นวันสูงสุด/ต่ำสุดเหมือนวันอื่น)
const isPartial = (d) => d.n > 0 && !isFull(d) && !isToday(d);

const extremes = computed(() => {
  const full = days.value.filter(isFull);
  if (!full.length) return { hi: null, lo: null };
  let hi = full[0], lo = full[0];
  for (const d of full) {
    if (d.avg > hi.avg) hi = d;
    if (d.avg < lo.avg) lo = d;
  }
  return { hi: hi.date, lo: hi.date === lo.date ? null : lo.date };
});

const summary = computed(() => {
  const vals = days.value.flatMap((d) => d.hours.filter((v) => v != null));
  const avg = vals.length ? Math.round((vals.reduce((a, b) => a + b, 0) / vals.length) * 10) / 10 : null;
  const counts = PM25_LEVELS.map(() => 0);
  let fullCount = 0;
  for (const d of days.value) {
    if (!isFull(d)) continue;
    counts[levelIndex(d.avg)] += 1;
    fullCount += 1;
  }
  const missing = days.value.filter((d) => !isFull(d) && !isToday(d)).length;
  return { avg, counts, fullCount, missing };
});

function levelOf(v) {
  return v == null ? null : PM25_LEVELS[levelIndex(v)];
}
const levelColor = (v) => (v == null ? "var(--track)" : `var(${levelOf(v).cssVar})`);

// ===== วันที่แบบอ่านง่าย =====
const TH_MONTHS = ["ม.ค.", "ก.พ.", "มี.ค.", "เม.ย.", "พ.ค.", "มิ.ย.", "ก.ค.", "ส.ค.", "ก.ย.", "ต.ค.", "พ.ย.", "ธ.ค."];
const TH_DOW = ["อาทิตย์", "จันทร์", "อังคาร", "พุธ", "พฤหัสบดี", "ศุกร์", "เสาร์"];
const asUtcDate = (iso) => new Date(`${iso}T00:00:00Z`);

function shortDate(iso) {
  const d = asUtcDate(iso);
  if (isEn()) return d.toLocaleDateString("en-GB", { day: "numeric", month: "short", timeZone: "UTC" });
  return `${d.getUTCDate()} ${TH_MONTHS[d.getUTCMonth()]}`;
}
function longDate(iso) {
  const d = asUtcDate(iso);
  if (isEn()) return d.toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
  return `${TH_DOW[d.getUTCDay()]} ${d.getUTCDate()} ${TH_MONTHS[d.getUTCMonth()]} ${d.getUTCFullYear() + 543}`;
}
const hh = (h) => `${String(h).padStart(2, "0")}:00`;
// ค่าฝุ่นแสดงทศนิยม 1 ตำแหน่งเสมอ (23 -> 23.0) ให้ตัวเลขในคอลัมน์ยาวเท่ากัน
const f1 = (v) => (v == null ? "–" : Number(v).toFixed(1));

// ===== กราฟรายวัน =====
// ช่องละ 64px เหมือนหน้าแรก แต่ถ้าวันน้อยจนไม่เต็มการ์ด (เช่น 7 วันบนจอคอม) ขยายช่องให้เต็มความกว้าง
// ไม่ปล่อยให้กองชิดซ้าย วันเยอะเกินการ์ดก็ยังเป็น 64px และเลื่อนแนวนอนเหมือนเดิม
const scrollWidthPx = ref(0);
let resizeObs = null;
watch(scrollEl, (el) => {
  resizeObs?.disconnect();
  if (!el) return;
  scrollWidthPx.value = el.clientWidth;
  resizeObs = new ResizeObserver(() => { scrollWidthPx.value = el.clientWidth; });
  resizeObs.observe(el);
});
onUnmounted(() => resizeObs?.disconnect());
const cellW = computed(() => {
  const n = days.value.length || 1;
  return Math.max(CELL_W, Math.floor((scrollWidthPx.value - PAD_X * 2) / n));
});
const chartWidth = computed(() => PAD_X * 2 + days.value.length * cellW.value);
const xFor = (i) => PAD_X + i * cellW.value + cellW.value / 2;

function makeScale(values, height, pad) {
  const vals = values.filter((v) => v != null);
  if (!vals.length) return { lo: 0, hi: 1, y: () => height / 2 };
  const minV = Math.min(...vals), maxV = Math.max(...vals);
  const span = maxV - minV;
  const p = span > 0 ? span * 0.2 : Math.max(1, maxV * 0.1);
  const lo = Math.max(0, minV - p), hi = maxV + p;
  const plotH = height - pad.top - pad.bottom;
  return { lo, hi, y: (v) => pad.top + plotH - ((v - lo) / (hi - lo || 1)) * plotH };
}

const chart = computed(() => {
  const values = days.value.map((d) => d.avg);
  const scale = makeScale(values, CHART_H, CHART_PAD);
  const baseY = CHART_H - CHART_PAD.bottom;
  const runs = toRuns(values, xFor, scale.y).filter((r) => r.length >= 2);
  const paths = runs.map((run) => {
    const line = smoothPathD(run);
    return { line, area: `${line} L${run[run.length - 1].x},${baseY} L${run[0].x},${baseY} Z` };
  });
  // วันที่มีค่าแต่ไม่ต่อกับวันข้างๆ (ช่วงละ 1 จุด) ไม่มีเส้น จุดยังขึ้นตามปกติ
  const dots = days.value.map((d, i) => {
    if (d.avg == null) return null;
    const isHi = d.date === extremes.value.hi;
    const isLo = d.date === extremes.value.lo;
    const big = isHi || isLo || d.date === selDate.value;
    return {
      key: d.date, cx: xFor(i), cy: scale.y(d.avg), r: big ? 4 : 2.5,
      fill: isHi ? "var(--danger)" : isLo ? "var(--lowest)" : "var(--w-pm25)",
      ring: isHi || isLo, faded: isPartial(d),
    };
  }).filter(Boolean);
  const thrY = THRESHOLD >= scale.lo && THRESHOLD <= scale.hi ? scale.y(THRESHOLD) : null;
  return { paths, dots, thrY };
});

function selectDay(date) {
  selDate.value = date;
}

const reduceMotion = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;

// ===== ลูกเล่นตอนโหลดหรือเปลี่ยนช่วง =====
// ค่าเฉลี่ยบนการ์ดสรุปนับจากค่าเดิมไปค่าใหม่ (ease-out 0.7 วินาที)
const shownAvg = ref(null);
let avgRaf = 0;
watch(() => summary.value.avg, (to) => {
  cancelAnimationFrame(avgRaf);
  const from = shownAvg.value;
  if (to == null || from == null || reduceMotion()) { shownAvg.value = to; return; }
  const t0 = performance.now();
  const step = (now) => {
    const k = Math.min(1, (now - t0) / 700);
    shownAvg.value = from + (to - from) * (1 - Math.pow(1 - k, 3));
    if (k < 1) avgRaf = requestAnimationFrame(step);
  };
  avgRaf = requestAnimationFrame(step);
}, { immediate: true });
onUnmounted(() => cancelAnimationFrame(avgRaf));

// แถบจำนวนวันและแถบอันดับเริ่มจากศูนย์แล้วยืดออก: ตั้ง armed = false แล้วเปิดในเฟรมถัดไปให้ transition วิ่ง
const barsArmed = ref(false);
function armBars() {
  barsArmed.value = false;
  requestAnimationFrame(() => requestAnimationFrame(() => { barsArmed.value = true; }));
}
watch([() => provinceState.selected, () => state.value === "content", () => ranking.value], ([, ready]) => { if (ready) armBars(); });

// เปลี่ยนจังหวัดหรือช่วงวัน กราฟรายวันวาดเส้นใหม่จากซ้ายไปขวา (key ของกลุ่มเส้นเปลี่ยน = เล่นแอนิเมชันใหม่)
const drawKey = computed(() => `${provinceState.selected}-${rangeDays.value}-${allDays.value.length}`);
// จุดเด้งตามเส้น ไล่จากซ้ายไปขวาภายใน 0.6 วินาทีไม่ว่าจะมีกี่วัน
const dotDelay = (i) => `${0.25 + (i / Math.max(1, days.value.length)) * 0.6}s`;

// ลากดูค่าบนกราฟรายวัน (แบบเดียวกับกราฟรายชั่วโมงหน้าแรก): เมาส์ชี้ได้ทันที นิ้วต้องแตะค้างก่อน
// (กราฟอยู่ในแถบเลื่อนแนวนอน ถ้าลากเลยจะชนกับการเลื่อนแถบ) วันที่ลากผ่านเป็น selDate เดียวกับการแตะช่อง
const SCRUB_HOLD_MS = 280;
const SCRUB_MOVE_TOLERANCE_PX = 8;
const chartEl = ref(null);
const scrubbing = ref(false);
let scrubHoldTimer = 0;
let scrubTouchStart = null;
function scrubTo(clientX) {
  const svg = chartEl.value;
  if (!svg || !days.value.length) return;
  const x = clientX - svg.getBoundingClientRect().left - PAD_X;
  const i = Math.min(days.value.length - 1, Math.max(0, Math.floor(x / cellW.value)));
  const date = days.value[i].date;
  if (date !== selDate.value) selDate.value = date;
}
function stopScrub() {
  clearTimeout(scrubHoldTimer);
  scrubTouchStart = null;
  scrubbing.value = false;
}
function onChartPointerMove(e) {
  if (e.pointerType !== "mouse") return;
  scrubbing.value = true;
  scrubTo(e.clientX);
}
function onChartTouchStart(e) {
  if (e.touches.length !== 1) return;
  const touch = e.touches[0];
  scrubTouchStart = { x: touch.clientX, y: touch.clientY };
  clearTimeout(scrubHoldTimer);
  scrubHoldTimer = setTimeout(() => {
    scrubbing.value = true;
    scrubTo(scrubTouchStart?.x ?? touch.clientX);
    navigator.vibrate?.(10);
  }, SCRUB_HOLD_MS);
}
function onChartTouchMove(e) {
  const touch = e.touches[0];
  if (scrubbing.value) {
    e.preventDefault();
    scrubTo(touch.clientX);
  } else if (scrubTouchStart && Math.hypot(touch.clientX - scrubTouchStart.x, touch.clientY - scrubTouchStart.y) > SCRUB_MOVE_TOLERANCE_PX) {
    // นิ้วขยับก่อนครบเวลาแตะค้าง = ตั้งใจเลื่อนแถบ ไม่ใช่ลากดูค่า
    clearTimeout(scrubHoldTimer);
    scrubTouchStart = null;
  }
}
function onChartClick(e) {
  if (!scrubbing.value) scrubTo(e.clientX);
}
onUnmounted(() => clearTimeout(scrubHoldTimer));
// ป้ายลอยข้างเส้นตั้งระหว่างลาก ใกล้ขอบขวาสุดย้ายไปซ้าย
const scrubBubble = computed(() => {
  if (!scrubbing.value) return null;
  const i = days.value.findIndex((d) => d.date === selDate.value);
  const d = days.value[i];
  if (!d || d.avg == null) return null;
  return {
    x: xFor(i),
    flip: i >= days.value.length - 3,
    date: isToday(d) ? t("วันนี้") : shortDate(d.date),
    avg: f1(d.avg),
    level: t(levelOf(d.avg).status),
    color: levelColor(d.avg),
  };
});

// เลื่อนแถบกราฟไปขวาสุด (วันนี้) ใช้ตอนโหลดเสร็จและตอนเปลี่ยนแท็บช่วงวัน
function scrollToEnd() {
  const el = scrollEl.value;
  if (el) el.scrollLeft = el.scrollWidth;
}

function setRange(n) {
  rangeDays.value = n;
  if (!days.value.some((d) => d.date === selDate.value)) selDate.value = todayDate.value;
  nextTick(() => scrollToEnd());
}

// ===== กล่องรายละเอียดของวันที่เลือก + กราฟเล็ก 24 ชม. =====
const selDay = computed(() => allDays.value.find((d) => d.date === selDate.value) || null);
// กราฟเล็กกว้างเต็มกล่องรายละเอียด สูงคงที่ ความกว้างวัดจากกล่องจริง (ค่าเริ่ม 336 ก่อนวัดได้)
const MINI_H = 110;
const MINI_PAD = { top: 10, bottom: 10 };
const MINI_PAD_X = 16;
const miniEl = ref(null);
const miniW = ref(336);
let miniObs = null;
watch(miniEl, (el) => {
  miniObs?.disconnect();
  if (!el) return;
  const update = () => { if (el.clientWidth > 0) miniW.value = el.clientWidth; };
  update();
  miniObs = new ResizeObserver(update);
  miniObs.observe(el);
});
onUnmounted(() => miniObs?.disconnect());
const miniPlotW = computed(() => Math.max(miniW.value - MINI_PAD_X * 2, 120));

const mini = computed(() => {
  const d = selDay.value;
  if (!d || d.n === 0) return null;
  const step = miniPlotW.value / 24;
  const x = (i) => step * i + step / 2;
  const scale = makeScale(d.hours, MINI_H, MINI_PAD);
  const baseY = MINI_H - MINI_PAD.bottom;
  const paths = toRuns(d.hours, x, scale.y).filter((r) => r.length >= 2).map((run) => {
    const line = smoothPathD(run);
    return { line, area: `${line} L${run[run.length - 1].x},${baseY} L${run[0].x},${baseY} Z` };
  });
  let maxI = -1, minI = -1;
  d.hours.forEach((v, i) => {
    if (v == null) return;
    if (maxI < 0 || v > d.hours[maxI]) maxI = i;
    if (minI < 0 || v < d.hours[minI]) minI = i;
  });
  const hasRange = d.n >= 2 && maxI !== minI;
  const dots = d.hours.map((v, i) => {
    if (v == null) return null;
    const isMax = hasRange && i === maxI;
    const isMin = hasRange && i === minI;
    return {
      key: i, cx: x(i), cy: scale.y(v), r: isMax || isMin ? 4 : 2,
      fill: isMax ? "var(--danger)" : isMin ? "var(--lowest)" : "var(--w-pm25)", ring: isMax || isMin,
    };
  }).filter(Boolean);
  // จอกว้างพอ แสดงป้ายทุก 3 ชม. จอแคบทุก 6 ชม. (ป้ายจะได้ไม่ชนกัน)
  const tickHours = miniPlotW.value >= 480 ? [0, 3, 6, 9, 12, 15, 18, 21, 23] : [0, 6, 12, 18, 23];
  const ticks = tickHours.map((h) => ({ h, x: x(h), label: hh(h) }));
  const thrY = THRESHOLD >= scale.lo && THRESHOLD <= scale.hi ? scale.y(THRESHOLD) : null;
  return {
    paths, dots, ticks, thrY,
    max: hasRange ? { v: d.hours[maxI], h: maxI } : null,
    min: hasRange ? { v: d.hours[minI], h: minI } : null,
  };
});
</script>

<template>
  <div class="history-page">
    <div class="wrap">
      <div class="top-row">
        <h1 class="page-title">{{ t('ข้อมูลย้อนหลัง') }}</h1>
        <button type="button" class="province-chip" aria-haspopup="dialog" @click="pickerOpen = true">
          <MapPin :size="18" :stroke-width="2" aria-hidden="true" />
          <span>{{ provinceLabel }}</span>
          <ChevronDown :size="16" :stroke-width="2" aria-hidden="true" />
        </button>
      </div>

      <div class="range-tabs" role="group" :aria-label="t('ช่วงเวลา')">
        <!-- แถบทึบใต้ปุ่มที่เลือก เลื่อนไปหาปุ่มใหม่แทนการกระโดด -->
        <span class="range-pill" :style="{ '--idx': RANGES.indexOf(rangeDays) }" aria-hidden="true"></span>
        <button
          v-for="n in RANGES"
          :key="n"
          type="button"
          class="range-btn"
          :class="{ active: rangeDays === n }"
          :aria-pressed="rangeDays === n"
          :disabled="state !== 'content'"
          @click="setRange(n)"
        >{{ t('{n} วัน', { n }) }}</button>
      </div>

      <div v-if="state === 'loading'" class="card state-card" aria-live="polite">
        <p class="state-title">{{ t('กำลังโหลดข้อมูลย้อนหลัง…') }}</p>
        <p class="state-sub">{{ t('เปิดจังหวัดนี้ครั้งแรกอาจใช้เวลาสักครู่') }}</p>
      </div>

      <div v-else-if="state === 'error'" class="card state-card" role="alert">
        <p class="state-title">{{ t('โหลดข้อมูลย้อนหลังไม่สำเร็จ') }}</p>
        <p class="state-sub">{{ errorMsg }}</p>
        <button type="button" class="retry-btn" @click="load">
          <RotateCw :size="16" :stroke-width="2" aria-hidden="true" />{{ t('ลองใหม่') }}
        </button>
      </div>

      <div v-else class="stack">
        <p v-if="stale" class="stale-note">{{ t('ดึงข้อมูลล่าสุดจาก OpenAQ ไม่ได้ แสดงข้อมูลที่เก็บไว้') }}</p>

        <!-- สรุปช่วงที่เลือก -->
        <section class="card">
          <h2>{{ t('ค่าเฉลี่ย {n} วันล่าสุด', { n: rangeDays }) }}</h2>
          <div class="sum-main">
            <span class="sum-value">{{ f1(shownAvg) }}</span>
            <span class="unit">µg/m³</span>
            <span v-if="summary.avg != null" class="level-chip" :style="{ '--lv': levelColor(summary.avg) }">{{ t(levelOf(summary.avg).status) }}</span>
          </div>
          <template v-if="summary.fullCount">
            <div class="days-bar" role="img" :aria-label="t('จำนวนวันในแต่ละระดับ')">
              <span
                v-for="(c, i) in summary.counts"
                v-show="c > 0"
                :key="i"
                class="days-bar-seg"
                :style="{ flexGrow: barsArmed ? c : 0, background: `var(${PM25_LEVELS[i].cssVar})` }"
              ></span>
            </div>
            <ul :key="drawKey" class="days-legend">
              <template v-for="(c, i) in summary.counts" :key="i">
                <li v-if="c > 0">
                  <span class="legend-dot" :style="{ background: `var(${PM25_LEVELS[i].cssVar})` }"></span>
                  {{ t(PM25_LEVELS[i].status) }} <b>{{ t('{n} วัน', { n: c }) }}</b>
                </li>
              </template>
            </ul>
          </template>
          <p v-if="summary.missing" class="muted-line">{{ t('ข้อมูลไม่ครบหรือไม่มีข้อมูล {n} วัน', { n: summary.missing }) }}</p>
        </section>

        <!-- กราฟค่าเฉลี่ยรายวัน -->
        <section class="card chart-card">
          <div class="card-head">
            <h2>{{ t('ค่าเฉลี่ยรายวัน') }}</h2>
          </div>
          <div ref="scrollEl" class="day-scroll">
            <div class="day-inner" :style="{ width: chartWidth + 'px' }">
              <div
                v-if="scrubBubble"
                class="scrub-bubble"
                :class="{ flip: scrubBubble.flip }"
                :style="{ left: scrubBubble.x + 'px' }"
                aria-hidden="true"
              >
                <span class="scrub-date">{{ scrubBubble.date }}</span>
                <span class="scrub-value"><span class="scrub-dot" :style="{ background: scrubBubble.color }"></span>{{ scrubBubble.avg }}<span class="scrub-unit">µg/m³</span></span>
                <span class="scrub-meta">{{ scrubBubble.level }}</span>
              </div>
              <div class="day-cells" role="group" :aria-label="t('ค่าเฉลี่ยรายวัน')">
                <button
                  v-for="d in days"
                  :key="d.date"
                  type="button"
                  class="day-cell"
                  :style="{ flexBasis: cellW + 'px' }"
                  :class="{ selected: selDate === d.date, partial: isPartial(d), today: isToday(d) }"
                  :aria-pressed="selDate === d.date"
                  :aria-label="`${longDate(d.date)} PM2.5 ${d.avg ?? '-'}${isPartial(d) ? ' ' + t('(ข้อมูลไม่ครบ)') : ''}`"
                  @click="selectDay(d.date)"
                >
                  <span class="day-cell-time">{{ isToday(d) ? t('วันนี้') : shortDate(d.date) }}</span>
                  <span class="day-cell-dot" :style="{ background: levelColor(d.avg) }"></span>
                  <span class="day-cell-pm">{{ f1(d.avg) }}</span>
                  <span v-if="d.date === extremes.hi" class="tag tag-high">{{ t('สูงสุด') }}</span>
                  <span v-if="d.date === extremes.lo" class="tag tag-low">{{ t('ต่ำสุด') }}</span>
                  <span v-if="isPartial(d)" class="tag tag-part">{{ t('ไม่ครบ') }}</span>
                </button>
              </div>
              <svg
                ref="chartEl"
                class="day-chart"
                :width="chartWidth"
                :height="CHART_H"
                :viewBox="`0 0 ${chartWidth} ${CHART_H}`"
                aria-hidden="true"
                @pointermove="onChartPointerMove"
                @mouseleave="stopScrub"
                @touchstart.passive="onChartTouchStart"
                @touchmove="onChartTouchMove"
                @touchend="stopScrub"
                @touchcancel="stopScrub"
                @click="onChartClick"
              >
                <defs>
                  <linearGradient id="hist-area" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0%" stop-color="var(--w-pm25)" stop-opacity="0.28" />
                    <stop offset="100%" stop-color="var(--w-pm25)" stop-opacity="0" />
                  </linearGradient>
                </defs>
                <line v-if="chart.thrY != null" class="thr-line" :x1="PAD_X" :x2="chartWidth - PAD_X" :y1="chart.thrY" :y2="chart.thrY" />
                <line
                  v-if="scrubBubble"
                  class="scrub-guide"
                  :x1="scrubBubble.x" :x2="scrubBubble.x" y1="0" :y2="CHART_H"
                />
                <g :key="drawKey" class="draw">
                  <template v-for="(p, i) in chart.paths" :key="i">
                    <path :d="p.area" fill="url(#hist-area)" class="draw-area" />
                    <path :d="p.line" class="pm-line draw-line" pathLength="1" />
                  </template>
                  <circle
                    v-for="(c, i) in chart.dots"
                    :key="c.key"
                    :cx="c.cx" :cy="c.cy" :r="c.r" :fill="c.fill"
                    class="draw-dot"
                    :class="{ ring: c.ring, faded: c.faded }"
                    :style="{ animationDelay: dotDelay(i) }"
                  />
                </g>
              </svg>
            </div>
          </div>

          <div class="detail" aria-live="polite">
            <template v-if="selDay">
              <div class="detail-time">
                {{ isToday(selDay) ? `${t('วันนี้')} (${shortDate(selDay.date)})` : longDate(selDay.date) }}
                <span v-if="isPartial(selDay)" class="pill">{{ t('ข้อมูลไม่ครบ') }}</span>
              </div>
              <template v-if="selDay.n > 0">
                <div class="detail-main">
                  <span class="detail-value">{{ f1(selDay.avg) }}</span>
                  <span class="unit">{{ t('µg/m³ เฉลี่ยทั้งวัน') }}</span>
                  <span class="level-chip" :style="{ '--lv': levelColor(selDay.avg) }">{{ t(levelOf(selDay.avg).status) }}</span>
                </div>
                <div class="mini-head">
                  <span class="mini-title">{{ t('ค่ารายชั่วโมง') }}</span>
                  <span>{{ t('มีข้อมูล {n} จาก 24 ชั่วโมง', { n: selDay.n }) + (isToday(selDay) ? ' ' + t('(วันนี้ยังไม่จบ)') : '') }}</span>
                </div>
                <div ref="miniEl" class="mini">
                  <!-- viewBox กว้างเท่าพื้นที่จริง (วัดด้วย ResizeObserver) กราฟจึงเต็มกล่องแต่สูงคงที่ ตัวหนังสือไม่ขยายตามจอ
                       เผื่อขอบซ้ายขวา MINI_PAD_X ให้ป้าย 00:00 / 23:00 ที่จัดกึ่งกลางใต้จุดไม่ถูกตัด -->
                  <svg v-if="mini" :viewBox="`${-MINI_PAD_X} 0 ${miniW} ${MINI_H + 16}`" :height="MINI_H + 16" role="img" :aria-label="t('ค่ารายชั่วโมงของวันที่เลือก')">
                    <defs>
                      <linearGradient id="hist-mini-area" x1="0" y1="0" x2="0" y2="1">
                        <stop offset="0%" stop-color="var(--w-pm25)" stop-opacity="0.25" />
                        <stop offset="100%" stop-color="var(--w-pm25)" stop-opacity="0" />
                      </linearGradient>
                    </defs>
                    <line v-if="mini.thrY != null" class="thr-line" x1="0" :x2="miniPlotW" :y1="mini.thrY" :y2="mini.thrY" />
                    <!-- เลือกวันใหม่ (หรือเปลี่ยนจังหวัด) วาดเส้นใหม่แบบเดียวกับกราฟรายวัน -->
                    <g :key="`${provinceState.selected}-${selDate}`" class="draw">
                      <template v-for="(p, i) in mini.paths" :key="i">
                        <path :d="p.area" fill="url(#hist-mini-area)" class="draw-area" />
                        <path :d="p.line" class="pm-line draw-line" pathLength="1" />
                      </template>
                      <circle
                        v-for="c in mini.dots"
                        :key="c.key"
                        :cx="c.cx" :cy="c.cy" :r="c.r" :fill="c.fill"
                        class="draw-dot"
                        :class="{ ring: c.ring }"
                        :style="{ animationDelay: `${0.25 + (c.key / 24) * 0.6}s` }"
                      />
                    </g>
                    <text v-for="tk in mini.ticks" :key="tk.h" :x="tk.x" :y="MINI_H + 12" text-anchor="middle" class="mini-tick">{{ tk.label }}</text>
                  </svg>
                </div>
                <div v-if="mini && mini.max" class="extremes">
                  <div class="extreme extreme-high">
                    <span class="extreme-label"><span class="extreme-dot"></span>{{ t('สูงสุด') }}<span class="extreme-time">{{ t('เวลา {time}', { time: clock(hh(mini.max.h)) }) }}</span></span>
                    <span class="extreme-value">{{ f1(mini.max.v) }}<span class="unit">µg/m³</span></span>
                  </div>
                  <div class="extreme extreme-low">
                    <span class="extreme-label"><span class="extreme-dot"></span>{{ t('ต่ำสุด') }}<span class="extreme-time">{{ t('เวลา {time}', { time: clock(hh(mini.min.h)) }) }}</span></span>
                    <span class="extreme-value">{{ f1(mini.min.v) }}<span class="unit">µg/m³</span></span>
                  </div>
                </div>
              </template>
              <p v-else class="muted-line">{{ t('ไม่มีข้อมูลในวันที่เลือก') }}</p>
            </template>
          </div>
        </section>

        <!-- อันดับทั้งภาค: ใช้แท็บ 7/30/90 วันเดียวกับด้านบน แตะแถวเพื่อเปลี่ยนไปดูจังหวัดนั้น -->
        <section v-if="rankRows.length && !rankingFailed" class="card">
          <div class="rank-head">
            <h2>{{ t('อันดับค่าฝุ่นเฉลี่ย {n} วัน', { n: rangeDays }) }}</h2>
            <span class="rank-sub">
              <span class="rank-sub-total">{{ t('{total} จังหวัดภาคอีสาน', { total: rankRows.length }) }}</span><template v-if="myRank">{{ t('{name}อันดับ {r}', { name: provinceLabel, r: myRank }) }}</template>
            </span>
          </div>
          <!-- TransitionGroup เลื่อนแถวไปอันดับใหม่ตอนเปลี่ยนช่วงวัน (FLIP ผ่าน .rank-move) -->
          <TransitionGroup tag="ol" name="rank" class="rank">
            <li v-for="{ r, i, gapBefore } in rankVisible" :key="r.province_en" :class="{ 'rank-gap': gapBefore }">
              <button
                type="button"
                class="rank-row"
                :class="{ me: r.province_en === provinceState.selected }"
                :aria-current="r.province_en === provinceState.selected ? 'true' : undefined"
                @click="pickProvinceFromRanking(r.province_en)"
              >
                <span class="rank-no">{{ i + 1 }}</span>
                <span class="rank-name">
                  <span class="rank-name-text">{{ rankName(r) }}</span>
                  <span v-if="r.full_days < r.days * 0.8" class="rank-cov">{{ t('ข้อมูลครบ {a}/{b} วัน', { a: r.full_days, b: r.days }) }}</span>
                </span>
                <span class="rank-track"><span class="rank-bar" :style="{ width: barsArmed ? (r.avg / rankMax) * 100 + '%' : '0%', background: levelColor(r.avg), transitionDelay: `${Math.min(i, 8) * 40}ms` }"></span></span>
                <span class="rank-val">{{ f1(r.avg) }}</span>
              </button>
            </li>
          </TransitionGroup>
          <button
            v-if="rankRows.length > RANK_TOP"
            type="button"
            class="rank-more"
            :aria-expanded="rankExpanded"
            @click="rankExpanded = !rankExpanded"
          >
            {{ rankExpanded ? t('ย่อเหลือ {n} อันดับแรก', { n: RANK_TOP }) : t('ดูทั้ง {n} จังหวัด', { n: rankRows.length }) }}
            <ChevronDown :size="16" :stroke-width="2" aria-hidden="true" :class="{ flip: rankExpanded }" />
          </button>
          <p class="muted-line">{{ t('แตะชื่อจังหวัดเพื่อดูจังหวัดนั้น') }}</p>
        </section>


        <p class="source-note">{{ t('ค่าที่วัดได้จริงจาก OpenAQ ไม่ใช่ค่าพยากรณ์') }}</p>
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
.history-page {
  /* สีหลักมาจาก :root ใน assets/main.css ตรงนี้มีแค่สีที่หน้านี้ใช้เอง ค่าเดียวกับ DashboardMap.vue */
  --excellent: #3b82f6;
  --good: #22c55e;
  --moderate: #eab308;
  --unhealthy: #f97316;
  --bad: #ef4444;
  --w-pm25: #f97316;
  --lowest: #15803d;

  min-height: 100vh;
  background: var(--ground);
  color: var(--ink);
  padding: var(--app-top-offset) 16px calc(var(--app-bottom-offset) + 24px);
}
:root[data-theme="dark"] .history-page { --lowest: #4ade80; }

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

.range-tabs { position: relative; display: grid; grid-template-columns: repeat(3, 1fr); gap: 6px; padding: 5px; border-radius: 16px; background: var(--track); margin-bottom: 16px; }
.range-pill {
  position: absolute; top: 5px; bottom: 5px; left: 5px; width: calc((100% - 22px) / 3);
  border-radius: 12px; background: var(--ink);
  transform: translateX(calc(var(--idx, 1) * (100% + 6px)));
  transition: transform 0.35s cubic-bezier(0.34, 1.3, 0.64, 1);
}
.range-btn {
  position: relative; transition: color 0.25s ease;
  min-height: 40px; border: 0; border-radius: 12px; background: transparent; color: var(--ink);
  font-family: inherit; font-size: 0.92rem; font-weight: 600; cursor: pointer;
}
.range-btn.active { color: var(--card); }
.range-btn:disabled { cursor: default; opacity: 0.6; }
.range-btn.active:disabled { opacity: 1; }
.range-btn:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }

.card { background: var(--card); border: 1px solid var(--line); border-radius: 24px; padding: 20px; }
.card h2 { margin: 0; font-size: 1.05rem; font-weight: 600; }
.card-head { padding-bottom: 12px; }

.state-card { text-align: center; padding: 32px 20px; }
.state-title { margin: 0; font-weight: 600; }
.state-sub { margin: 6px 0 0; color: var(--muted); font-size: 0.88rem; overflow-wrap: anywhere; }
.retry-btn {
  display: inline-flex; align-items: center; gap: 6px; margin-top: 14px; min-height: 40px; padding: 0 16px;
  border: 1px solid var(--line); border-radius: 20px; background: var(--card); color: var(--ink);
  font-family: inherit; font-weight: 600; cursor: pointer;
}
.stale-note { margin: 0; padding: 10px 14px; border-radius: 14px; background: var(--warn-bg); color: var(--warn-ink); border: 1px solid var(--warn-line); font-size: 0.85rem; }

.unit { color: var(--muted); font-size: 0.82rem; }
/* ชิประดับ: พื้นกลาง + จุดสีระดับแบบทึบ (สีตรงกับ PM25_LEVELS ทุกที่ในแอป ไม่ผสมให้จาง) */
.level-chip {
  display: inline-flex; align-items: center; gap: 6px;
  padding: 2px 10px 2px 8px; border-radius: 999px; font-size: 0.78rem; font-weight: 600; color: var(--ink);
  background: var(--track);
}
.level-chip::before { content: ""; width: 9px; height: 9px; border-radius: 50%; background: var(--lv); flex-shrink: 0; }
.muted-line { margin: 8px 0 0; font-size: 0.82rem; color: var(--muted); }

/* สรุป */
.sum-main { display: flex; align-items: baseline; flex-wrap: wrap; gap: 6px 8px; margin: 6px 0 12px; }
.sum-value { font-family: var(--font-display); font-weight: 600; font-size: 2.2rem; line-height: 1.1; }
.days-bar { display: flex; gap: 2px; height: 10px; border-radius: 6px; overflow: hidden; }
.days-bar-seg { flex-basis: 0; min-width: 4px; transition: flex-grow 0.6s cubic-bezier(0.2, 0.8, 0.2, 1); }
.days-legend { list-style: none; margin: 10px 0 0; padding: 0; display: flex; flex-wrap: wrap; gap: 6px 14px; font-size: 0.82rem; color: var(--muted); }
.days-legend li { display: inline-flex; align-items: center; gap: 6px; animation: legend-in 0.35s ease both; }
.days-legend li:nth-child(2) { animation-delay: 0.08s; }
.days-legend li:nth-child(3) { animation-delay: 0.16s; }
.days-legend li:nth-child(4) { animation-delay: 0.24s; }
.days-legend li:nth-child(5) { animation-delay: 0.32s; }
@keyframes legend-in { from { opacity: 0; transform: translateY(4px); } }
.days-legend b { color: var(--ink); font-weight: 600; }
.legend-dot { width: 9px; height: 9px; border-radius: 50%; flex-shrink: 0; }

/* กราฟรายวัน (แบบเดียวกับการ์ดรายชั่วโมงหน้าแรก) */
.chart-card { padding-left: 0; padding-right: 0; }
.chart-card .card-head, .chart-card .detail { padding-left: 20px; padding-right: 20px; }
.day-scroll { overflow-x: auto; -webkit-overflow-scrolling: touch; padding-bottom: 4px; }
.day-cells { display: flex; padding: 0 16px; }
.day-cell {
  flex: 0 0 64px; display: flex; flex-direction: column; align-items: center; gap: 4px; padding: 8px 0;
  border: 0; border-radius: 12px; background: transparent; color: var(--ink); font-family: inherit; cursor: pointer;
}
.day-cell.selected { background: var(--track); }
.day-cell.partial { opacity: 0.55; }
.day-cell.partial.selected { opacity: 0.85; }
.day-cell.today { font-weight: 700; }
.day-cell:focus-visible { outline: 2px solid var(--accent); outline-offset: -2px; }
.day-cell-time { font-size: 0.72rem; color: var(--muted); white-space: nowrap; }
.day-cell-dot { width: 10px; height: 10px; border-radius: 50%; }
.day-cell-pm { font-size: 1rem; font-weight: 600; font-variant-numeric: tabular-nums; }
.tag { font-size: 0.65rem; font-weight: 700; line-height: 1; }
.tag-high { color: var(--danger); }
.tag-low { color: var(--lowest); }
.tag-part { color: var(--muted); }

.day-inner { position: relative; }
.day-chart { display: block; margin-top: 4px; cursor: crosshair; -webkit-touch-callout: none; user-select: none; }
/* เส้นวาดจากซ้ายไปขวา (pathLength=1 ทำให้ dasharray เป็นสัดส่วนของความยาวเส้น) พื้นใต้เส้นค่อยๆ ขึ้น จุดเด้งตาม */
.draw-line { stroke-dasharray: 1; stroke-dashoffset: 1; animation: line-draw 0.9s cubic-bezier(0.4, 0, 0.2, 1) forwards; }
@keyframes line-draw { to { stroke-dashoffset: 0; } }
.draw-area { animation: area-in 0.8s 0.3s ease both; }
@keyframes area-in { from { opacity: 0; } }
.draw-dot { transform-box: fill-box; transform-origin: center; animation: dot-pop 0.35s cubic-bezier(0.34, 1.56, 0.64, 1) both; }
@keyframes dot-pop { from { opacity: 0; transform: scale(0); } }
.scrub-guide { stroke: var(--ink); stroke-width: 1.2; opacity: 0.45; }
.scrub-bubble {
  position: absolute; bottom: 30px; transform: translateX(10px); z-index: 2; pointer-events: none;
  display: flex; flex-direction: column; gap: 1px; padding: 7px 11px; border-radius: 12px;
  background: var(--ink); color: var(--card); box-shadow: 0 4px 14px rgba(0, 0, 0, 0.2);
  font-size: 0.75rem; line-height: 1.3; white-space: nowrap;
}
.scrub-bubble.flip { transform: translateX(calc(-100% - 10px)); }
.scrub-date { font-weight: 600; }
.scrub-value { display: flex; align-items: center; gap: 5px; font-size: 1.05rem; font-weight: 700; font-variant-numeric: tabular-nums; }
.scrub-unit { font-size: 0.7rem; font-weight: 500; opacity: 0.75; }
.scrub-dot { width: 8px; height: 8px; border-radius: 50%; }
.scrub-meta { opacity: 0.8; }
.pm-line { fill: none; stroke: var(--w-pm25); stroke-width: 2; stroke-linecap: round; stroke-linejoin: round; }
.thr-line { stroke: var(--w-pm25); stroke-width: 1; opacity: 0.3; stroke-dasharray: 2 3; }
circle.ring { stroke: var(--card); stroke-width: 1.5; }
circle.faded { opacity: 0.5; }


.detail { margin-top: 12px; padding-top: 12px; border-top: 1px solid var(--line); min-height: 92px; }
.detail-time { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; font-size: 0.8rem; font-weight: 600; color: var(--muted); }
.pill { padding: 1px 8px; border-radius: 999px; background: var(--track); color: var(--muted); font-size: 0.68rem; font-weight: 600; }
.detail-main { display: flex; align-items: baseline; flex-wrap: wrap; gap: 6px 8px; margin: 2px 0 6px; }
.detail-value { font-family: var(--font-display); font-weight: 600; font-size: 1.8rem; line-height: 1.1; }
.mini-head {
  display: flex; justify-content: space-between; align-items: baseline; flex-wrap: wrap; gap: 2px 12px;
  margin-top: 14px; font-size: 0.75rem; color: var(--muted);
}
.mini-title { font-weight: 600; }
.mini { margin-top: 4px; }
.mini svg { display: block; width: 100%; }
.mini-tick { font-size: 10px; fill: var(--muted); }

/* สูงสุด/ต่ำสุดของวัน: สถิติ 2 คอลัมน์ไม่มีกรอบ คั่นด้วยเส้นบาง จุดสีตรงกับจุดบนกราฟ
   ป้ายกับเวลาอยู่บรรทัดเดียวกัน ตัวเลขเป็นตัวหลัก */
.extremes {
  display: grid; grid-template-columns: repeat(2, minmax(0, 1fr));
  margin-top: 12px; padding-top: 12px; border-top: 1px solid var(--line);
}
.extreme { display: flex; flex-direction: column; gap: 2px; min-width: 0; padding: 0 16px; }
.extreme:first-child { padding-left: 0; }
.extreme + .extreme { border-left: 1px solid var(--line); }
.extreme-high { --extreme-c: var(--danger); }
.extreme-low { --extreme-c: var(--lowest); }
.extreme-label { display: flex; align-items: center; flex-wrap: wrap; gap: 2px 6px; font-size: 0.78rem; font-weight: 600; color: var(--extreme-c); }
.extreme-dot { width: 8px; height: 8px; border-radius: 50%; background: var(--extreme-c); flex-shrink: 0; }
.extreme-time { font-weight: 400; color: var(--muted); white-space: nowrap; }
.extreme-value { font-family: var(--font-display); font-size: 1.6rem; font-weight: 600; line-height: 1.15; font-variant-numeric: tabular-nums; }
.extreme-value .unit { margin-left: 4px; font-family: var(--font-sans); font-weight: 400; }


.source-note { margin: 0; text-align: center; font-size: 0.78rem; color: var(--muted); }

/* อันดับทั้งภาค: แถบสีระดับแบบทึบ ยาวตามค่าเทียบกับจังหวัดที่สูงสุดในช่วง */
/* หัวข้อซ้าย บรรทัดรองชิดขวาในแถวเดียวกัน จอแคบที่ไม่พอจะตกลงบรรทัดใหม่แต่ยังชิดขวา (margin-left:auto) */
.rank-head { display: flex; align-items: baseline; flex-wrap: wrap; gap: 2px 12px; margin-bottom: 10px; }
.rank-sub { margin-left: auto; font-size: 0.8rem; color: var(--muted); white-space: nowrap; }
/* จอแคบ ซ่อน "20 จังหวัดภาคอีสาน" ให้ "…อันดับ N" อยู่แถวเดียวกับหัวข้อได้ (จำนวนจังหวัดมีบนปุ่มดูทั้งหมดอยู่แล้ว) */
.rank-sub-total { margin-right: 0.6em; }
@media (max-width: 480px) { .rank-sub-total { display: none; } }
.rank { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 2px; }
.rank-row {
  width: 100%; display: grid; grid-template-columns: 1.8em 7.5em minmax(0, 1fr) 2.8em; gap: 10px; align-items: center;
  min-height: 34px; padding: 4px 8px; border: 0; border-radius: 10px; background: transparent; color: var(--ink);
  font-family: inherit; font-size: 0.88rem; text-align: left; cursor: pointer;
}
.rank-row:hover { background: color-mix(in srgb, var(--track) 60%, transparent); }
.rank-row.me { background: var(--track); font-weight: 700; cursor: default; }
.rank-row:focus-visible { outline: 2px solid var(--accent); outline-offset: -2px; }
.rank-no { color: var(--muted); font-size: 0.75rem; text-align: right; font-variant-numeric: tabular-nums; }
.rank-name { display: flex; flex-direction: column; line-height: 1.25; }
.rank-name-text { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.rank-track { display: block; height: 10px; }
.rank-bar { display: block; height: 100%; border-radius: 5px; min-width: 4px; transition: width 0.6s cubic-bezier(0.2, 0.8, 0.2, 1), background 0.4s ease; }
.rank-move { transition: transform 0.55s cubic-bezier(0.2, 0.8, 0.2, 1); }
.rank-enter-active { transition: opacity 0.3s ease, transform 0.3s ease; }
.rank-enter-from { opacity: 0; transform: translateY(-4px); }
.rank-val { font-family: var(--font-display); font-weight: 600; font-variant-numeric: tabular-nums; white-space: nowrap; text-align: right; }
.rank-cov { font-size: 0.68rem; font-weight: 400; color: var(--muted); white-space: nowrap; }
.rank-gap { margin-top: 6px; padding-top: 6px; border-top: 1px dashed var(--line); }
.rank-more {
  display: inline-flex; align-items: center; gap: 4px; margin-top: 8px; min-height: 40px; padding: 0 8px;
  border: 0; border-radius: 10px; background: transparent; color: var(--accent);
  font-family: inherit; font-size: 0.88rem; font-weight: 600; cursor: pointer;
}
.rank-more:hover { background: var(--track); }
.rank-more:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.rank-more .flip { transform: rotate(180deg); }

@media (prefers-reduced-motion: reduce) {
  .range-pill, .range-btn, .days-bar-seg, .rank-bar, .rank-move, .rank-enter-active { transition: none; }
  .days-legend li, .draw-area, .draw-dot { animation: none; }
  .draw-line { animation: none; stroke-dashoffset: 0; }
}
</style>
