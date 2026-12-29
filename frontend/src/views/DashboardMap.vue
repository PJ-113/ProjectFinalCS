<script setup>
import { ref, computed, onMounted, onUnmounted, watch } from "vue";
import {
  MapPin, ChevronDown, ChevronRight, TriangleAlert, Info, Sparkles,
  Sun, CloudSun, Cloud, CloudFog, CloudRain, CloudSnow, CloudLightning,
  TrendingUp, TrendingDown, Footprints, Bike, Flame, SportShoe,
  Wind, Droplet, Clock, Thermometer, Gauge, Activity, ArrowUp, ArrowDown,
} from "@lucide/vue";
import {
  fetchForecast, fetchCurrentPm25, formatCardTime,
  buildRiskAlert, RISK_ALERT_NOTE, buildImprovingTrendMessage, riskJump, bellPing,
} from "../notifications";
import { riskScoreState, setActivity, ACTIVITY_LEVELS, ACTIVITY_EXAMPLES, computeRiskScore, riskScoreAdvice } from "../riskScore";
import { provinceState, selectProvince } from "../provinces";
import { statusClass, severityHex, PM25_LEVELS, scaleMarkerPct } from "../pm25Levels";
import ProvincePickerSheet from "../components/ProvincePickerSheet.vue";
import { smoothPathD } from "../chartPath";
import DailyAdviceCard from "../components/DailyAdviceCard.vue";
import HeroDustField from "../components/HeroDustField.vue";
import HeroMoodFace from "../components/HeroMoodFace.vue";
import { t, clock, isEn, localeState, provinceName } from "../i18n";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import isaanMaskGeoJson from "../assets/isaan_provinces_mask.json";
import isaanBoundaryGeoJson from "../assets/isaan_provinces_boundary.json";

// ===== การ์ดแผนที่ภาพรวมทั้งภาค =====
const overviewState = ref("loading"); // "loading" | "error" | "content"
const overviewError = ref("");
const mapEl = ref(null);
let mapInstance = null;
let boundaryLayer = null;
const boundaryLayerBySlug = new Map();
const markerByProvince = new Map();
const focusedProvince = ref(null);

// fill:false ใน Leaflet จะทำให้แตะได้แค่เส้นขอบบางๆ แตะกลางจังหวัดไม่ติด
// เลยใช้ fill:true กับ fillOpacity:0 แทน หน้าตาไม่เปลี่ยนแต่แตะได้ทั้งพื้นที่
const BOUNDARY_STYLE_DEFAULT = { color: "#3b82f6", weight: 1.5, fill: true, fillOpacity: 0, dashArray: "4,3", opacity: 0.7 };
const BOUNDARY_STYLE_SELECTED = { color: "#2563eb", weight: 2.5, fill: true, fillColor: "#60a5fa", fillOpacity: 0.45, dashArray: null, opacity: 1 };

const ISAAN_CENTER = [15.8, 103.5];
const ISAAN_ZOOM = 7;
// ต่ำกว่า ISAAN_ZOOM หนึ่งขั้น ให้ fitBoundaryView() ซูมออกได้เมื่อกล่องแผนที่เล็ก (เช่นมือถือ)
// ไม่งั้นจังหวัดขอบเหนือหรือใต้สุดจะโดนตัด
const ISAAN_MIN_ZOOM = 6;
const ISAAN_MAX_BOUNDS = [
  [13.5, 100.2],
  [21.3, 106.3],
];
const NO_DATA_COLOR = "#94a3b8";
const MIN_HORIZON = 0;
const MAX_HORIZON = 24;
const overviewHorizon = ref(0);

function markerIcon(value, color, name, isSelected) {
  const label = value != null ? Math.round(value) : "-";
  const nameHtml = isSelected ? `<div class="map-marker-name">${name}</div>` : "";
  const badgeClass = isSelected ? "map-marker-badge map-marker-badge-selected" : "map-marker-badge";
  return L.divIcon({
    html: `<div class="map-marker-stack"><div class="${badgeClass}" style="background:${color}">${label}</div>${nameHtml}</div>`,
    className: "map-marker-badge-wrap",
    iconSize: [30, 30],
    iconAnchor: [15, 15],
  });
}

function highlightProvinceOnMap(provinceEn) {
  if (!mapInstance || !boundaryLayer) return;
  boundaryLayer.eachLayer((layer) => layer.setStyle(BOUNDARY_STYLE_DEFAULT));
  const target = boundaryLayerBySlug.get(provinceEn);
  if (target) {
    target.setStyle(BOUNDARY_STYLE_SELECTED);
    target.bringToFront();
    flyToProvince(target);
  }
  focusedProvince.value = provinceEn;
  if (lastOverviewProvinces.length) createOrUpdateMarkers(lastOverviewProvinces);
}


// ค่อยๆ บินไปจังหวัดที่เลือก เผื่อขอบล่างให้การ์ดลอย (map-focus-card) ไม่บังจังหวัด
// การ์ดลอยแสดงเฉพาะจอเล็กกว่า PC_LAYOUT_QUERY (บน PC เห็นค่าในการ์ดข้างแผนที่และกราฟอยู่แล้ว)
// มือถือ: แผนที่สูงแค่ 240px จึงเว้นขอบให้น้อยที่สุดที่ปุ่มซูมออก (บน) กับการ์ด (ล่าง) ยังไม่บังจังหวัด
// PC: ไม่มีการ์ด เว้นขอบเท่ากันทุกด้าน
const PC_LAYOUT_QUERY = "(min-width: 960px)";
const FOCUS_PADDING_MOBILE = { paddingTopLeft: [24, 50], paddingBottomRight: [24, 100] };
const FOCUS_PADDING_PC = { padding: [40, 40] };
const mapReduceMotion = typeof matchMedia === "function" && matchMedia("(prefers-reduced-motion: reduce)").matches;
function focusPadding() {
  return typeof matchMedia === "function" && matchMedia(PC_LAYOUT_QUERY).matches ? FOCUS_PADDING_PC : FOCUS_PADDING_MOBILE;
}
function flyToProvince(layer) {
  if (mapReduceMotion) mapInstance.fitBounds(layer.getBounds(), focusPadding());
  else mapInstance.flyToBounds(layer.getBounds(), { ...focusPadding(), duration: 0.7 });
}

function focusProvince(provinceEn) {
  selectProvince(provinceEn);
}

function clearProvinceFocus() {
  if (!mapInstance || !boundaryLayer) return;
  boundaryLayer.eachLayer((layer) => layer.setStyle(BOUNDARY_STYLE_DEFAULT));
  focusedProvince.value = null;
  fitBoundaryView();
}

function createOrUpdateMarkers(provinces) {
  if (!mapInstance) return;
  const horizon = overviewHorizon.value;
  provinces.forEach((p) => {
    const valueForColor = horizon > 0 ? p.forecast_pm25 : p.current_pm25;
    const color = valueForColor != null ? severityHex(valueForColor) : NO_DATA_COLOR;
    const isSelected = p.province_en === provinceState.selected;
    let marker = markerByProvince.get(p.province_en);
    if (!marker) {
      marker = L.marker([p.lat, p.lon], { icon: markerIcon(valueForColor, color, provinceName(p), isSelected) }).addTo(mapInstance);
      marker.on("click", () => focusProvince(p.province_en));
      markerByProvince.set(p.province_en, marker);
      return;
    }
    marker.setIcon(markerIcon(valueForColor, color, provinceName(p), isSelected));
  });
}

let lastOverviewProvinces = [];
// การ์ดลอยของจังหวัดที่เลือก: ค่าตอนนี้จากชุดเดียวกับหมุด และค่าสูงสุดของชั่วโมงข้างหน้าในรอบพยากรณ์ล่าสุด
// (peak_24h_* จาก /api/provinces/overview)
const overviewRows = ref([]);

// "2026-12-23 14:00" (เวลาไทย) -> "วันนี้ 14:00 น." / "พรุ่งนี้ 14:00 น."
function peakTimeLabel(str) {
  const [datePart, timePart] = str.split(" ");
  const [y, m, d] = datePart.split("-").map(Number);
  const time = isEn() ? timePart : `${timePart} น.`;
  const today = new Date();
  const sameDay = today.getFullYear() === y && today.getMonth() === m - 1 && today.getDate() === d;
  return sameDay ? t("วันนี้ {time}", { time }) : t("พรุ่งนี้ {time}", { time });
}

const focusCard = computed(() => {
  const row = overviewRows.value.find((r) => r.province_en === focusedProvince.value);
  if (!row || row.current_pm25 == null) return null;
  return {
    slug: row.province_en,
    name: provinceName(row),
    pm25: row.current_pm25,
    status: row.current_status,
    peak: row.peak_24h_pm25,
    peakColor: row.peak_24h_pm25 != null ? severityHex(row.peak_24h_pm25) : null,
    peakTime: row.peak_24h_time_th ? peakTimeLabel(row.peak_24h_time_th) : "",
  };
});

async function loadOverview() {
  if (markerByProvince.size === 0) overviewState.value = "loading";
  try {
    const res = await fetch(`/api/provinces/overview?horizon=${overviewHorizon.value}`);
    if (!res.ok) {
      const body = await res.json().catch(() => ({}));
      throw new Error(body.error || `Server error (${res.status})`);
    }
    const data = await res.json();
    overviewState.value = "content";
    lastOverviewProvinces = data;
    overviewRows.value = data;
    createOrUpdateMarkers(data);
  } catch (err) {
    overviewError.value = "";
    overviewState.value = "error";
    console.error("โหลดภาพรวมแผนที่ล้มเหลว:", err);
  }
}

function fitBoundaryView() {
  if (!mapInstance || !boundaryLayer) return;
  mapInstance.fitBounds(boundaryLayer.getBounds(), { padding: [14, 14] });
}

function resyncMapSize() {
  mapInstance?.invalidateSize();
  
  if (focusedProvince.value) {
    const target = boundaryLayerBySlug.get(focusedProvince.value);
    if (target) mapInstance.fitBounds(target.getBounds(), focusPadding());
  } else {
    fitBoundaryView();
  }
}

let resizeObserver = null;

onMounted(() => {
  mapInstance = L.map(mapEl.value, {
    minZoom: ISAAN_MIN_ZOOM,
    maxBounds: ISAAN_MAX_BOUNDS,
    maxBoundsViscosity: 1.0,
    zoomControl: false,
    // ซูมได้ทีละ 0.25 ไม่งั้นตอนบินไปจังหวัดเล็กบนจอเล็ก ระดับเต็มถัดไปใหญ่เกินกรอบ แผนที่เลยไม่ซูมเข้าเลย
    zoomSnap: 0.25,
  }).setView(ISAAN_CENTER, ISAAN_ZOOM);
  L.control.zoom({ position: "topright" }).addTo(mapInstance);
  L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
    maxZoom: 18,
  }).addTo(mapInstance);
  L.geoJSON(isaanMaskGeoJson, { interactive: false, style: { fillColor: "#0f172a", fillOpacity: 0.45, stroke: false } }).addTo(mapInstance);
  boundaryLayer = L.geoJSON(isaanBoundaryGeoJson, {
    style: BOUNDARY_STYLE_DEFAULT,
    // interactive:true ให้แตะพื้นที่จังหวัดได้เลย ไม่ต้องเล็งแตะหมุด
    onEachFeature: (feature, layer) => {
      const slug = (feature.properties?.name_en || "").replace(/\s/g, "").toLowerCase();
      if (!slug) return;
      boundaryLayerBySlug.set(slug, layer);
      layer.on("click", () => focusProvince(slug));
    },
  }).addTo(mapInstance);
  loadOverview();

  resyncMapSize();
  requestAnimationFrame(resyncMapSize);
  if (document.fonts?.ready) document.fonts.ready.then(resyncMapSize);

  if (window.ResizeObserver) {
    resizeObserver = new ResizeObserver(resyncMapSize);
    resizeObserver.observe(mapEl.value);
  } else {
    window.addEventListener("resize", resyncMapSize);
  }
});

onUnmounted(() => {
  if (resizeObserver) {
    resizeObserver.disconnect();
    resizeObserver = null;
  } else {
    window.removeEventListener("resize", resyncMapSize);
  }
  if (mapInstance) {
    mapInstance.remove();
    mapInstance = null;
  }
  boundaryLayer = null;
  boundaryLayerBySlug.clear();
  markerByProvince.clear();
});

// SHOW_EXTRA_CARDS = false ซ่อนการ์ดทั้งหมด, SAMPLE_EXTRA_CARDS_DATA = true ใช้ข้อมูลตัวอย่างแทน API
const SHOW_EXTRA_CARDS = true;
const SAMPLE_EXTRA_CARDS_DATA = false;
// SHOW_UPDATED_LABEL = true แสดงป้าย "อัปเดต ... น." บนการ์ด PM2.5 ตอนนี้ ให้รู้ว่า "ตอนนี้" คือเวลาไหน
const SHOW_UPDATED_LABEL = true;
// SHOW_CHART_LEGEND = false ซ่อน legend (จุด PM2.5/เส้น 37.5) และคำอธิบายใต้กราฟรายชั่วโมง
const SHOW_CHART_LEGEND = false;

const SAMPLE_BEST_TIMES = [
  { time: "05:00", display_time: "05:00", pm25: 11 },
  { time: "04:00", display_time: "04:00", pm25: 19 },
  { time: "18:00", display_time: "18:00", pm25: 27 },
];
// ค่าตัวอย่าง คิดจากสูตรจริงใน app.py (compute_risk_score())
const SAMPLE_RISK_TABLE = {
  เบา: {
    score: 45, level: "ปานกลาง", advice: "ทำกิจกรรมได้แต่ควรสังเกตอาการตนเอง",
    times: [
      { time: "05:00", display_time: "05:00", riskScore: 13, riskLevel: "ดีมาก" },
      { time: "04:00", display_time: "04:00", riskScore: 17, riskLevel: "ดีมาก" },
      { time: "06:00", display_time: "06:00", riskScore: 22, riskLevel: "ดี" },
    ],
  },
  ปานกลาง: {
    score: 53, level: "ปานกลาง", advice: "ทำกิจกรรมได้แต่ควรสังเกตอาการตนเอง",
    times: [
      { time: "05:00", display_time: "05:00", riskScore: 20, riskLevel: "ดีมาก" },
      { time: "04:00", display_time: "04:00", riskScore: 26, riskLevel: "ดี" },
      { time: "06:00", display_time: "06:00", riskScore: 32, riskLevel: "ดี" },
    ],
  },
  หนัก: {
    score: 60, level: "เริ่มมีผลกระทบต่อสุขภาพ", advice: "ควรลดความหนักของกิจกรรมลงกว่าปกติ",
    times: [
      { time: "05:00", display_time: "05:00", riskScore: 30, riskLevel: "ดี" },
      { time: "04:00", display_time: "04:00", riskScore: 36, riskLevel: "ดี" },
      { time: "06:00", display_time: "06:00", riskScore: 42, riskLevel: "ปานกลาง" },
    ],
  },
};
const SAMPLE_DAILY = {
  avg: 38.4,
  text: "วันนี้ฝุ่น PM2.5 ในภาพรวมอยู่ในระดับปานกลาง ช่วงเช้ามืดอากาศดีที่สุด เหมาะสำหรับออกกำลังกายกลางแจ้ง " +
    "ส่วนช่วงบ่ายถึงเย็นค่าฝุ่นมีแนวโน้มสูงขึ้นเล็กน้อย กลุ่มเสี่ยงควรเลี่ยงกิจกรรมหนักในช่วงดังกล่าว",
};

const state = ref("loading"); // "loading" | "error" | "content"
const errorMessage = ref("");

const current = ref({ pm25: "-", datetime_th: "-", status: "" });
const currentWeather = ref({ temp_c: null, humidity_pct: null, wind_speed_kmh: null });
const dailySummary = ref({ daily_avg_pm25: null, explanation: "", generated_at_th: null });
// สรุปวันนี้ฉบับ Local LLM ไว้เทียบกับฉบับหลัก (null = backend ปิดการเทียบ)
const dailySummaryLocal = ref(null);
// สรุปวันนี้โหลดแยกจาก /api/forecast (สร้างครั้งแรกของวันต้องรอโมเดลภาษา) true = การ์ดย่อเหลือแถวหัว "กำลังเขียน"
const summaryLoading = ref(false);
// true หลังรอแล้วข้อความมาถึง เนื้อหาการ์ดจึงค่อยๆ ปรากฏ (โหลดปกติไม่มีแอนิเมชันนี้)
const summaryRevealed = ref(false);
// เพิ่มทุกครั้งที่โหลดจังหวัดใหม่ ผลของคำขอเก่าที่มาถึงทีหลังจะไม่ทับการ์ดของจังหวัดใหม่
let summaryReqId = 0;
// false = ซ่อนฉบับ Typhoon เหลือแต่ฉบับหลัก (backend ยังสร้างและเก็บต่อ) true = แสดงปุ่มสลับ
const SHOW_LOCAL_SUMMARY = false;
const localSummaryShown = computed(() => (SHOW_LOCAL_SUMMARY ? dailySummaryLocal.value : null));
// ปุ่มสลับดูสรุปทีละแหล่ง จำค่าที่เลือกไว้ใน localStorage (โหมดส่วนตัวอาจใช้ไม่ได้ จึงครอบ try ไว้)
const SUMMARY_SOURCE_KEY = "pm25.summarySource";
const SUMMARY_SOURCES = [
  { id: "gemini", label: "Gemini" },
  { id: "local", label: "Typhoon" },
];
const summarySource = ref((() => {
  try {
    return localStorage.getItem(SUMMARY_SOURCE_KEY) === "local" ? "local" : "gemini";
  } catch {
    return "gemini";
  }
})());
function setSummarySource(id) {
  summarySource.value = id;
  try {
    localStorage.setItem(SUMMARY_SOURCE_KEY, id);
  } catch {
    /* เก็บไม่ได้ก็แค่ไม่จำ */
  }
}
const forecast = ref([]);
// เส้นเวลา 49 จุด (ย้อนหลัง 24 ชม. + ตอนนี้ + พยากรณ์ 24 ชม.) จาก data.hourly_timeline ใช้กับกราฟรายชั่วโมง
const hourlyTimeline = ref([]);
// ชั่วโมงที่ฝุ่นต่ำที่สุด (06:00-20:00) คำนวณที่ backend ด้วย find_best_time() ใน app.py ไม่คำนวณซ้ำที่หน้าเว็บ
const bestTime = ref(null);
const chartEl = ref(null);
const weatherScrollEl = ref(null);
const highPollutionRisk = ref(false);
const riskGroup = ref("ทั่วไป");
const fallbackHorizons = ref([]);
// สถานะเตือนของหน้านี้เอง (จาก /api/forecast) ไม่ได้อ่านจาก notificationState แบบกระดิ่งใน AppHeader.vue
const riskImminent = ref(false);
const minRiskHorizon = ref(null);
const minRiskHorizonPm25 = ref(null);
const minRiskHorizonDisplayTime = ref(null);
// คำเตือนฝุ่นสูงแบบรวม (บอกว่าใครควรระวัง ตั้งแต่เมื่อไหร่ถึงเมื่อไหร่)
const riskAlert = ref(null);
// horizon ที่เกินระดับปลอดภัยของกลุ่มผู้ใช้ (risk_horizons จาก /api/forecast)
const riskHorizonSet = ref(new Set());
const trendDirection = ref(null);
const trendPeriod = ref(null);
const trendDay = ref(null);
const trendAtRisk = ref(false);
// สถานะข้อมูลที่ใช้พยากรณ์ (data_quality จาก /api/forecast) target_stale = ค่าล่าสุดของจังหวัดนี้เก่ากว่า 6 ชม.
const dataQuality = ref({ target_stale: false, target_age_hours: 0 });
// เปิด/ปิดรายการที่พับไว้ใน banner คุณภาพข้อมูล (ดู dataQualityIssues) ปิดใหม่ทุกครั้งที่ loadForecast
const dataQualityOpen = ref(false);
const provinceInfo = ref({ th: "", en: "", is_zero_shot: false });
const riskScoreConfig = ref(null);
// ตารางกฎของการ์ด "คำแนะนำวันนี้" ตามกลุ่มเสี่ยงของผู้ใช้ (ระดับฝุ่น -> item id) จาก /api/forecast ดู adviceIds
const adviceConfig = ref(null);

const pickerOpen = ref(false);
// index ของช่องที่เลือกในแถบรายชั่วโมง (null = ยังไม่เลือก)
const selectedIdx = ref(null);

// statusClass/severityVar/PM25_LEVELS อยู่ใน pm25Levels.js (ใช้ร่วมกับหน้าอื่น)

// ชื่อ class ที่ตั้งสี --hero-bg/--hero-ink ของการ์ดหลักตามระดับ ดู .aqi-* ใน <style>
function bodyClassFor(status) {
  if (status === "ดีมาก") return "aqi-excellent";
  if (status === "ดี") return "aqi-good";
  if (status === "ปานกลาง") return "aqi-moderate";
  if (status === "เริ่มมีผลกระทบต่อสุขภาพ") return "aqi-unhealthy";
  return "aqi-bad";
}

function activityIconFor(level) {
  if (level === "เบา") return Footprints;
  if (level === "หนัก") return SportShoe;
  return Bike;
}

// ไอคอนของปุ่มที่เพิ่งกดเด้งหนึ่งครั้ง (ไม่เด้งตอนเปิดหน้า) ล้างค่าเมื่อแอนิเมชันจบ ให้กดซ้ำแล้วเด้งอีกได้
const activityIconPop = ref(null);
function pickActivity(level) {
  setActivity(level);
  activityIconPop.value = null;
  requestAnimationFrame(() => { activityIconPop.value = level; });
}

// ไอคอนอากาศจากรหัส WMO ที่ Open-Meteo ส่งมา (hourly_timeline[].weather_code) ใช้กับการ์ดรายชั่วโมง
function weatherIconFor(code) {
  if (code == null) return Cloud;
  if (code === 0) return Sun;
  if (code === 1 || code === 2) return CloudSun;
  if (code === 3) return Cloud;
  if (code === 45 || code === 48) return CloudFog;
  if ([51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82].includes(code)) return CloudRain;
  if ([71, 73, 75, 77, 85, 86].includes(code)) return CloudSnow;
  if ([95, 96, 99].includes(code)) return CloudLightning;
  return Cloud;
}

// ความกว้างต่อ 1 ชั่วโมงของกราฟและแถวการ์ด (px) ใช้ค่าเดียวกัน คอลัมน์จะได้ตรงกัน
const WEATHER_POINT_GAP = 64;
const WEATHER_PADDING = { top: 14, right: 16, bottom: 26, left: 16 };

function drawWeatherChart(pts) {
  const svg = chartEl.value;
  if (!svg) return;
  svg.innerHTML = "";
  const padding = WEATHER_PADDING;
  const width = padding.left + padding.right + pts.length * WEATHER_POINT_GAP;
  const height = 130;
  svg.setAttribute("width", width);
  svg.setAttribute("height", height);
  svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
  if (!pts.length) return;

  const plotH = height - padding.top - padding.bottom;
  const xFor = (i) => padding.left + i * WEATHER_POINT_GAP + WEATHER_POINT_GAP / 2;

  // ซูมแกน Y ให้พอดีกับค่าที่มีจริง (ไม่ล็อกไว้ที่ 0-37.5) วันที่ฝุ่นน้อยแกว่งแค่ 15-20 µg/m³
  // ถ้าล็อกสเกลเส้นจะแบนราบ ทั้งที่การขึ้นลงนั้นมีความหมาย
  function computeScale(key) {
    const vals = pts.map((p) => p[key]).filter((v) => v != null);
    if (!vals.length) return { lo: 0, hi: 1, fn: () => padding.top + plotH / 2 };
    const minV = Math.min(...vals);
    const maxV = Math.max(...vals);
    const span = maxV - minV;
    const pad = span > 0 ? span * 0.2 : Math.max(1, maxV * 0.1); // กันเส้นชิดขอบบนล่างเกินไป และกันหารศูนย์ตอนค่าเท่ากันหมด
    const lo = Math.max(0, minV - pad);
    const hi = maxV + pad;
    const range = hi - lo || 1;
    return { lo, hi, minV, maxV, fn: (v) => padding.top + plotH - ((v - lo) / range) * plotH };
  }
  const pmScale = computeScale("pm25");
  const yPm = pmScale.fn;

  const ns = "http://www.w3.org/2000/svg";

  // แรเงาช่วงย้อนหลัง (ก่อน "ตอนนี้") ให้แยกจากช่วงพยากรณ์ได้ด้วยตา
  const nowIdx = pts.findIndex((p) => p.is_now);
  if (nowIdx >= 0) {
    const nowX = xFor(nowIdx);
    const pastBand = document.createElementNS(ns, "rect");
    pastBand.setAttribute("x", padding.left);
    pastBand.setAttribute("y", padding.top);
    pastBand.setAttribute("width", Math.max(0, nowX - padding.left));
    pastBand.setAttribute("height", plotH);
    pastBand.setAttribute("class", "past-band");
    svg.appendChild(pastBand);

    // ป้าย "ข้อมูลย้อนหลัง" มี 2 ที่ ที่หนึ่งชิดขอบซ้ายสุด (เห็นตอนเลื่อนไปสุดทางซ้าย) อีกที่ชิดเส้น "ตอนนี้"
    // (ตำแหน่งที่กราฟเลื่อนไปแสดงตอนเริ่ม) ถ้ามีแค่ที่ขอบซ้าย ช่วงย้อนหลังยาวจะมองไม่เห็นป้ายเลย
    const pastLabel = document.createElementNS(ns, "text");
    pastLabel.setAttribute("x", padding.left + 6);
    pastLabel.setAttribute("y", padding.top + 12);
    pastLabel.setAttribute("class", "past-label");
    pastLabel.textContent = t("ข้อมูลย้อนหลัง");
    svg.appendChild(pastLabel);

    if (nowX - padding.left > WEATHER_POINT_GAP * 2) { // เว้นห่างจากป้ายแรกพอที่จะไม่ซ้อนกัน
      const pastLabelNearNow = document.createElementNS(ns, "text");
      pastLabelNearNow.setAttribute("x", nowX - 6);
      pastLabelNearNow.setAttribute("y", padding.top + 12);
      pastLabelNearNow.setAttribute("text-anchor", "end");
      pastLabelNearNow.setAttribute("class", "past-label");
      pastLabelNearNow.textContent = t("ข้อมูลย้อนหลัง");
      svg.appendChild(pastLabelNearNow);
    }

    const line = document.createElementNS(ns, "line");
    line.setAttribute("x1", nowX); line.setAttribute("x2", nowX);
    line.setAttribute("y1", padding.top); line.setAttribute("y2", height - padding.bottom);
    line.setAttribute("class", "now-line");
    svg.appendChild(line);
  }

  // เส้น 37.5 µg/m³ แสดงเฉพาะตอนอยู่ในช่วงที่มองเห็น วันที่ฝุ่นน้อยไม่ต้องลากเส้นที่อยู่ไกลออกไป
  if (37.5 >= pmScale.lo && 37.5 <= pmScale.hi) {
    const thrLine = document.createElementNS(ns, "line");
    thrLine.setAttribute("x1", padding.left); thrLine.setAttribute("x2", width - padding.right);
    thrLine.setAttribute("y1", yPm(37.5)); thrLine.setAttribute("y2", yPm(37.5));
    thrLine.setAttribute("class", "thr-grid-line");
    svg.appendChild(thrLine);
  }

  const labelStep = 2;
  pts.forEach((p, i) => {
    if (i % labelStep !== 0 && !p.is_now) return;
    const label = document.createElementNS(ns, "text");
    label.setAttribute("x", xFor(i));
    label.setAttribute("y", height - padding.bottom + 16);
    label.setAttribute("text-anchor", "middle");
    label.setAttribute("class", "axis-label");
    label.textContent = p.is_now ? t("ตอนนี้") : p.time;
    svg.appendChild(label);
  });

  // เส้นโค้งใช้ smoothPathD() จาก chartPath.js (ใช้ร่วมกับหน้าย้อนหลัง)
  // แบ่งจุดเป็นช่วงๆ ตัดตรงที่ไม่มีค่า เพราะบางจุดอาจเป็น null
  function toRuns(key, yFn) {
    const runs = []; let current = [];
    pts.forEach((p, i) => {
      const v = p[key];
      if (v == null) { if (current.length) runs.push(current); current = []; return; }
      current.push({ x: xFor(i), y: yFn(v) });
    });
    if (current.length) runs.push(current);
    return runs;
  }

  function drawPath(key, yFn, color, gradientId) {
    const runs = toRuns(key, yFn);
    const baseY = padding.top + plotH; // เส้นล่างสุดของพื้นที่กราฟ ใช้ปิดรูปแรเงาใต้เส้น

    // ไล่สีใต้เส้น ทึบที่เส้น จางลงที่ฐาน
    const gradient = document.createElementNS(ns, "linearGradient");
    gradient.setAttribute("id", gradientId);
    gradient.setAttribute("x1", "0"); gradient.setAttribute("y1", "0");
    gradient.setAttribute("x2", "0"); gradient.setAttribute("y2", "1");
    const stop1 = document.createElementNS(ns, "stop");
    stop1.setAttribute("offset", "0%"); stop1.setAttribute("stop-color", color); stop1.setAttribute("stop-opacity", "0.28");
    const stop2 = document.createElementNS(ns, "stop");
    stop2.setAttribute("offset", "100%"); stop2.setAttribute("stop-color", color); stop2.setAttribute("stop-opacity", "0");
    gradient.appendChild(stop1); gradient.appendChild(stop2);
    let defs = svg.querySelector("defs");
    if (!defs) { defs = document.createElementNS(ns, "defs"); svg.insertBefore(defs, svg.firstChild); }
    defs.appendChild(gradient);

    runs.forEach((run) => {
      if (run.length < 2) return;
      const lineD = smoothPathD(run);
      const areaD = `${lineD} L${run[run.length - 1].x},${baseY} L${run[0].x},${baseY} Z`;
      const area = document.createElementNS(ns, "path");
      area.setAttribute("d", areaD);
      area.setAttribute("fill", `url(#${gradientId})`);
      area.setAttribute("stroke", "none");
      svg.appendChild(area);

      const line = document.createElementNS(ns, "path");
      line.setAttribute("d", lineD);
      line.setAttribute("fill", "none");
      line.setAttribute("stroke", color);
      line.setAttribute("stroke-width", "2");
      line.setAttribute("stroke-linecap", "round");
      line.setAttribute("stroke-linejoin", "round");
      svg.appendChild(line);
    });

    // จุดกลมบนเส้นทุกชั่วโมงที่มีค่า จุด "ตอนนี้" และจุดที่เลือกจะใหญ่กว่าจุดอื่น
    // จุดของชั่วโมงที่ฝุ่นต่ำสุด (ป้าย "ต่ำสุด" ในแถบ) เป็นสีเขียว ขอบสีพื้นการ์ดให้แยกจากเส้นสีส้ม
    pts.forEach((p, i) => {
      const v = p[key];
      if (v == null) return;
      const isLowest = i === lowestIdx.value;
      // ช่วงเสี่ยงเป็นสีแดง (--danger) ไม่ใช่ส้ม เพราะเส้นกราฟเป็นสีส้มอยู่แล้ว ถ้าชั่วโมงเดียวกันเป็นทั้งต่ำสุดและเสี่ยง
      // (ทั้งวันเสี่ยงหมด) ให้สีเสี่ยงชนะ เรื่องความปลอดภัยสำคัญกว่า ป้ายใต้ช่องยังขึ้นทั้งคู่
      const isRisk = riskIdxSet.value.has(i);
      const marked = isLowest || isRisk;
      const circle = document.createElementNS(ns, "circle");
      circle.setAttribute("cx", xFor(i));
      circle.setAttribute("cy", yFn(v));
      circle.setAttribute("r", marked || p.is_now || i === selectedIdx.value ? "4" : "2.5");
      circle.setAttribute("fill", isRisk ? "var(--danger)" : isLowest ? "var(--lowest)" : color);
      if (marked) {
        circle.setAttribute("stroke", "var(--card)");
        circle.setAttribute("stroke-width", "1.5");
      }
      svg.appendChild(circle);
    });
  }
  // เส้นตั้งตอนลากดูค่า (scrubbing) วาดก่อนเส้นกราฟไม่ได้เพราะ drawPath เพิ่มทีหลัง จึงแทรกไว้หน้าเส้นแรก
  if (scrubbing.value && selectedIdx.value != null) {
    const guide = document.createElementNS(ns, "line");
    guide.setAttribute("x1", xFor(selectedIdx.value)); guide.setAttribute("x2", xFor(selectedIdx.value));
    guide.setAttribute("y1", padding.top - 6); guide.setAttribute("y2", height - padding.bottom);
    guide.setAttribute("stroke", "var(--ink)"); guide.setAttribute("stroke-width", "1.2"); guide.setAttribute("opacity", "0.45");
    svg.appendChild(guide);
  }
  drawPath("pm25", yPm, "var(--w-pm25)", "pm25-area-gradient");
}

// ลากดูค่าบนกราฟ: เมาส์ชี้แล้วเลือกชั่วโมงนั้นทันที ส่วนนิ้วต้องแตะค้าง SCRUB_HOLD_MS ก่อน
// (กราฟอยู่ในแถบที่เลื่อนแนวนอน ถ้าลากเลยจะชนกับการเลื่อนแถบ) ระหว่างลากหยุดการเลื่อนแถบไว้
// ชั่วโมงที่ลากผ่านเป็น selectedIdx เดียวกับการแตะช่อง การ์ดรายละเอียดด้านล่างจึงเปลี่ยนตาม
const SCRUB_HOLD_MS = 280;
const SCRUB_MOVE_TOLERANCE_PX = 8;
const scrubbing = ref(false);
let scrubHoldTimer = 0;
let scrubTouchStart = null;

function scrubIndexAt(clientX) {
  const svg = chartEl.value;
  if (!svg) return null;
  const x = clientX - svg.getBoundingClientRect().left - WEATHER_PADDING.left;
  const n = hourlyTimeline.value.length;
  return n ? Math.min(n - 1, Math.max(0, Math.floor(x / WEATHER_POINT_GAP))) : null;
}
function scrubTo(clientX) {
  const i = scrubIndexAt(clientX);
  if (i != null && i !== selectedIdx.value) selectedIdx.value = i;
}
function stopScrub() {
  clearTimeout(scrubHoldTimer);
  scrubTouchStart = null;
  if (scrubbing.value) {
    scrubbing.value = false;
    drawWeatherChart(hourlyTimeline.value);
  }
}
function onChartMouseMove(e) {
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
// แตะกราฟเฉยๆ (ไม่ค้าง) เลือกชั่วโมงที่แตะ เหมือนแตะช่องด้านบน
function onChartClick(e) {
  if (!scrubbing.value) scrubTo(e.clientX);
}

// ป้ายลอยเหนือกราฟระหว่างลาก บอกเวลา ค่า ระดับ และอุณหภูมิ
const scrubBubble = computed(() => {
  if (!scrubbing.value || selectedIdx.value == null) return null;
  const p = hourlyTimeline.value[selectedIdx.value];
  if (!p || p.pm25 == null) return null;
  const level = PM25_LEVELS.find((l) => p.pm25 <= l.max) || PM25_LEVELS[PM25_LEVELS.length - 1];
  // ป้ายอยู่ข้างเส้นตั้ง (ขวา ถ้าใกล้ขอบขวาสุดของแถบค่อยย้ายไปซ้าย) ไม่บังตัวเลขในช่องด้านบน
  const n = hourlyTimeline.value.length;
  const x = 16 + selectedIdx.value * WEATHER_POINT_GAP + WEATHER_POINT_GAP / 2;
  const flip = selectedIdx.value >= n - 3;
  return {
    left: x,
    flip,
    time: p.is_now ? t("ตอนนี้") : clock(p.time),
    kind: p.is_now ? "" : p.is_forecast ? t("พยากรณ์") : t("ข้อมูลย้อนหลัง"),
    pm25: p.pm25,
    level: t(level.status),
    levelColor: level.hex,
    temp: p.temp_c,
  };
});

// ไอคอนอากาศขยับเบาๆ เฉพาะตอนนี้กับช่วงพยากรณ์ (ช่วงย้อนหลังผ่านไปแล้ว ให้นิ่ง)
function weatherMotionClass(point) {
  if (!point.is_forecast && !point.is_now) return "";
  const code = point.weather_code;
  if (code === 0) return "wx-spin";
  if ([51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82, 95, 96, 99].includes(code)) return "wx-bob";
  return "wx-drift";
}

// เลื่อนแถวการ์ดและกราฟให้ "ตอนนี้" ชิดซ้าย อยากดูย้อนหลังก็เลื่อนเอง
function scrollToNow() {
  const el = weatherScrollEl.value;
  const nowIdx = hourlyTimeline.value.findIndex((p) => p.is_now);
  if (!el || nowIdx < 0) return;
  el.scrollLeft = Math.max(0, nowIdx * WEATHER_POINT_GAP - 8);
}

const pageClass = computed(() => bodyClassFor(current.value.status));
const dailyAvgDisplay = computed(() => {
  if (SAMPLE_EXTRA_CARDS_DATA) return SAMPLE_DAILY.avg;
  return dailySummary.value.daily_avg_pm25 !== null && dailySummary.value.daily_avg_pm25 !== undefined
    ? dailySummary.value.daily_avg_pm25
    : "-";
});
const dailyTextDisplay = computed(() =>
  SAMPLE_EXTRA_CARDS_DATA ? SAMPLE_DAILY.text : dailySummary.value.explanation || t("กำลังเตรียมข้อมูลสำหรับวันนี้")
);
// horizon (1..24) -> display_time ของจุดนั้น (เวลาที่ผู้ใช้เห็น ไม่ใช่ time ดิบ ดู OPENAQ_DISPLAY_LABEL_SHIFT_H ใน app.py)
const fallbackTimesText = computed(() =>
  fallbackHorizons.value.map((h) => forecast.value[h - 1]?.display_time).filter(Boolean).join(", ")
);

// คำเตือนฝุ่นสูง ใช้ builder เดียวกับกระดิ่งใน AppHeader.vue (notifications.js) ข้อความจึงตรงกัน
const riskAlertText = computed(() => (riskAlert.value ? buildRiskAlert(riskAlert.value, riskGroup.value) : null));

// แบนเนอร์เตือนฝุ่นหดเหลือแถบบรรทัดเดียวเมื่อผู้ใช้เลื่อนผ่านมันไปแล้ว (ขอบล่างของแบนเนอร์พ้นใต้ header ขึ้นไป)
// ไม่ใช้ระยะเลื่อนตายตัว เพราะบนมือถือแบนเนอร์อยู่ใต้แผนที่ ถ้าหดตอนเลื่อนไม่กี่สิบ px จะหดก่อนผู้ใช้อ่านทัน
// หดครั้งเดียวต่อการโหลดข้อมูล เปลี่ยนจังหวัดหรือโหลดใหม่ (loadForecast) กลับมาเต็มอีกครั้ง
const riskBannerCompact = ref(false);
const riskBannerOpen = ref(false);
let riskBannerObserver = null;
function watchRiskBanner(el) {
  riskBannerObserver?.disconnect();
  riskBannerObserver = null;
  if (!el || typeof IntersectionObserver !== "function") return;
  const headerPx = parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--app-header-h")) || 64;
  riskBannerObserver = new IntersectionObserver((entries) => {
    const e = entries[0];
    if (!e.isIntersecting && e.boundingClientRect.bottom <= headerPx) {
      flyRiskBannerToBell(el, headerPx);
      riskBannerCompact.value = true;
      riskBannerOpen.value = false;
    }
  }, { rootMargin: `-${headerPx}px 0px 0px 0px` });
  riskBannerObserver.observe(el);
}
onUnmounted(() => riskBannerObserver?.disconnect());

// ตอนหด: สำเนาของแบนเนอร์ย่อตัวบินเข้ากระดิ่งใน header (AppHeader .notif-bell) แล้วกระดิ่งสั่น (bellPing)
// ให้ผู้ใช้เห็นว่าคำเตือนไปอยู่ที่กระดิ่งด้วย แถบบนหน้ายังอยู่ สำเนาเป็นภาพอย่างเดียว ไม่มี role ไม่รับการแตะ
// ไม่มีกระดิ่ง (SHOW_EXTRA_FEATURES ปิด) ก็แค่หด ลดการเคลื่อนไหว: ไม่บิน สั่นกระดิ่งอย่างเดียว (AppHeader ปิดการสั่นเอง)
const FLY_TO_BELL_MS = 700;
function flyRiskBannerToBell(el, headerPx) {
  const bell = document.querySelector(".notif-bell");
  if (!bell) return;
  if (reduceMotion) { bellPing.count++; return; }
  const from = el.getBoundingClientRect();
  const to = bell.getBoundingClientRect();
  const top = Math.max(from.top, headerPx);
  const ghost = el.cloneNode(true);
  ghost.removeAttribute("role");
  ghost.setAttribute("aria-hidden", "true");
  ghost.classList.remove("risk-banner-full");
  ghost.querySelector(".risk-banner-icon")?.classList.remove("risk-banner-icon");
  Object.assign(ghost.style, {
    position: "fixed", left: `${from.left}px`, top: `${top}px`, width: `${from.width}px`, margin: "0",
    zIndex: "1000", pointerEvents: "none", transformOrigin: "top right",
    transition: `transform ${FLY_TO_BELL_MS}ms cubic-bezier(0.6, 0, 0.2, 1), opacity ${FLY_TO_BELL_MS}ms ease`,
  });
  document.body.appendChild(ghost);
  requestAnimationFrame(() => requestAnimationFrame(() => {
    const dx = to.left + to.width / 2 - from.right;
    const dy = to.top + to.height / 2 - top;
    ghost.style.transform = `translate(${dx}px, ${dy}px) scale(0.06)`;
    ghost.style.opacity = "0.2";
  }));
  setTimeout(() => { ghost.remove(); bellPing.count++; }, FLY_TO_BELL_MS);
}
// เวลาเริ่มช่วงเสี่ยงแบบสั้นสำหรับแถบ: "ตอนนี้" หรือ "วันนี้/พรุ่งนี้ HH:MM น."
const riskShortTime = computed(() => {
  const a = riskAlert.value;
  if (!a) return "";
  if (a.now) return t("ตอนนี้");
  return `${a.start_tomorrow ? t("พรุ่งนี้") : t("วันนี้")} ${clock(a.start_display_time)}`;
});
const improvingTrendMessage = computed(() => buildImprovingTrendMessage(trendPeriod.value, trendDay.value, trendAtRisk.value));

// รายการ "ข้อควรทราบเรื่องคุณภาพข้อมูล" เรียงตามความสำคัญ: สถานีขัดข้อง > ใช้ค่าประมาณ >
// ข้อมูลสำรอง (stale_cache/climatology) > ชั่วโมงที่ใช้ค่าคงที่ (fallbackHorizons) แสดงเป็นรายการเดียวที่พับได้
const dataQualityIssues = computed(() => {
  const issues = [];
  if (dataQuality.value.target_stale) {
    issues.push({
      key: "target_stale",
      severity: "alert", // ใช้ role="alert" เมื่อเป็นรายการหลัก
      icon: TriangleAlert,
      text: t(
        'ข้อมูลล่าสุดของสถานีตรวจวัดในจังหวัดนี้เก่ากว่า {n} ชั่วโมง (สถานีอาจขัดข้อง) ค่าที่แสดงอาจไม่ตรงกับสถานการณ์ปัจจุบัน',
        { n: Math.round(dataQuality.value.target_age_hours) },
      ),
    });
  }
  if (dataQuality.value.input_imputed) {
    issues.push({
      key: "input_imputed",
      severity: "info",
      icon: Info,
      text: t(
        'สถานีตรวจวัดในจังหวัดนี้ขาดการรายงานประมาณ {k} ชั่วโมง ค่าที่แสดงเป็นค่าประมาณจากจังหวัดข้างเคียง (ค่าที่วัดได้ล่าสุด {pm} µg/m³ เมื่อ {time}) ช่วงความเชื่อมั่นจึงกว้างกว่าปกติ',
        {
          k: dataQuality.value.input_imputed.k_hours,
          pm: dataQuality.value.input_imputed.last_observed_pm25,
          time: formatCardTime(dataQuality.value.input_imputed.last_observed_datetime_th),
        },
      ),
    });
  }
  if (dataQuality.value.series_source === "stale_cache" || dataQuality.value.weather_source === "climatology") {
    const parts = [];
    if (dataQuality.value.series_source === "stale_cache") {
      parts.push(
        t(
          'ระบบเชื่อมต่อแหล่งข้อมูลฝุ่นไม่ได้ชั่วคราว จึงใช้ข้อมูลที่บันทึกไว้ล่าสุด (เมื่อประมาณ {n} ชั่วโมงก่อน)',
          { n: Math.max(1, Math.round(dataQuality.value.series_age_hours)) },
        ),
      );
    }
    if (dataQuality.value.weather_source === "climatology") {
      parts.push(t('ระบบดึงสภาพอากาศล่าสุดไม่ได้ จึงใช้ค่าเฉลี่ยตามฤดูกาลของจังหวัดนี้แทน ความแม่นยำอาจลดลงเล็กน้อย'));
    }
    issues.push({ key: "fallback_source", severity: "info", icon: Info, text: parts.join(" ") });
  }
  if (fallbackHorizons.value.length > 0) {
    let text = t('ข้อมูลบางช่วงไม่ครบ ระบบจึงใช้ค่าพยากรณ์ชั่วคราว (ความเชื่อมั่นต่ำ)');
    if (fallbackTimesText.value) text += " " + t('ที่เวลา {times}', { times: clock(fallbackTimesText.value) });
    issues.push({ key: "fallback_horizons", severity: "info", icon: Info, text });
  }
  return issues;
});
const dataQualityPrimary = computed(() => dataQualityIssues.value[0] || null);
const dataQualityExtra = computed(() => dataQualityIssues.value.slice(1));

// การ์ด PM2.5 ตอนนี้: ตัวเลขวิ่งจากค่าเดิมไปค่าใหม่ หมุดบนแถบวิ่งตามแล้วเด้งเลยเล็กน้อยก่อนหยุด
// เริ่มตอนการ์ดแสดงเสร็จ (onContentEntered) และทุกครั้งที่ค่าเปลี่ยนตอนรีเฟรช 2 นาที
// heroShownPm = ค่าที่กำลังแสดง (null = ยังไม่เริ่ม), heroMarkerPm = ตำแหน่งหมุด
const HERO_COUNT_MS = 750;
const reduceMotion = typeof matchMedia === "function" && matchMedia("(prefers-reduced-motion: reduce)").matches;
const heroShownPm = ref(null);
const heroMarkerPm = ref(0);
let heroReady = false;
let heroAnimFrame = 0;

const currentPmNumber = computed(() => {
  const n = Number(current.value.pm25);
  return Number.isFinite(n) ? n : null;
});

function animateHeroTo(to) {
  if (heroAnimFrame) cancelAnimationFrame(heroAnimFrame);
  const from = heroShownPm.value ?? 0;
  const fromMarker = heroMarkerPm.value;
  if (reduceMotion || from === to) {
    heroShownPm.value = to;
    heroMarkerPm.value = to;
    return;
  }
  const start = performance.now();
  const step = (now) => {
    const k = Math.min((now - start) / HERO_COUNT_MS, 1);
    // ตัวเลขใช้ ease-out ธรรมดา (ตัวเลขเลยค่าจริงแล้วถอยกลับจะอ่านผิด) หมุดใช้ ease-out-back ให้เด้ง
    const easeOut = 1 - (1 - k) ** 3;
    const easeBack = 1 + 2.70158 * (k - 1) ** 3 + 1.70158 * (k - 1) ** 2;
    heroShownPm.value = from + (to - from) * easeOut;
    heroMarkerPm.value = fromMarker + (to - fromMarker) * easeBack;
    heroAnimFrame = k < 1 ? requestAnimationFrame(step) : 0;
  };
  heroAnimFrame = requestAnimationFrame(step);
}

watch(currentPmNumber, (n) => {
  if (heroReady && n != null) animateHeroTo(n);
});

// ตัวเลขที่แสดง ใช้จำนวนทศนิยมเท่าค่าจริง ค่าที่ไม่ใช่ตัวเลข (เช่น "-") แสดงตามเดิม
const heroPmText = computed(() => {
  if (currentPmNumber.value == null) return current.value.pm25;
  const decimals = (String(current.value.pm25).split(".")[1] || "").length;
  return (heroShownPm.value ?? 0).toFixed(decimals);
});

// เกณฑ์เตือนของกลุ่มผู้ใช้ = HIGH_POLLUTION_THRESHOLD + offset ใน app.py (effective_threshold_for)
// ใช้ตัดสินว่าหน้าคนในป้ายระดับใส่หน้ากากหรือยัง
const HIGH_POLLUTION_THRESHOLD = 37.5;
const heroMaskOn = computed(() =>
  currentPmNumber.value != null
  && currentPmNumber.value > HIGH_POLLUTION_THRESHOLD + (riskScoreConfig.value?.risk_group_offset ?? 0)
);

// ช่องอากาศ: ปรอทสูงตามอุณหภูมิ (15-42°C) หยดน้ำเติมตามความชื้น เส้นลมไหลเร็วตามความเร็วลม
const tempFill = computed(() => Math.min(Math.max(((currentWeather.value.temp_c ?? 15) - 15) / 27, 0), 1));
const humidityFill = computed(() => Math.min(Math.max((currentWeather.value.humidity_pct ?? 0) / 100, 0), 1));
const windStill = computed(() => (currentWeather.value.wind_speed_kmh ?? 0) < 0.5);
const windFlowStyle = computed(() => {
  const w = Math.min(currentWeather.value.wind_speed_kmh ?? 0, 40);
  return { "--wind-dur": `${Math.max(0.4, 3.2 - (w / 40) * 2.8).toFixed(2)}s` };
});

const markerPct = computed(() => scaleMarkerPct(heroMarkerPm.value));
// เลือกแถวจาก current.status ซึ่งรีเฟรชทุก 2 นาทีโดยไม่โหลด /api/forecast ใหม่ จึงรับทั้งตารางมา
// null = ไม่มี advice_config ไม่ต้องแสดงการ์ด
const adviceIds = computed(() => adviceConfig.value?.[current.value.status] ?? null);
const updatedLabel = computed(() =>
  current.value.datetime_th && current.value.datetime_th !== "-" ? formatCardTime(current.value.datetime_th) : ""
);
const activeLevelIndex = computed(() => PM25_LEVELS.findIndex((l) => l.status === current.value.status));

const topBestTime = computed(() => {
  if (SAMPLE_EXTRA_CARDS_DATA) return SAMPLE_BEST_TIMES[0] ?? null;
  return bestTime.value;
});

// Personalized Risk Score รวมค่าฝุ่นตอนนี้ กลุ่มเสี่ยง และกิจกรรมที่เลือกบนหน้าเว็บ เป็นคะแนนเดียว 0-100
// สูตรและ offset ทั้งหมดมาจาก riskScoreConfig ที่ backend ส่งมา
const currentRiskScore = computed(() => {
  if (SAMPLE_EXTRA_CARDS_DATA) {
    const row = SAMPLE_RISK_TABLE[riskScoreState.activity] ?? SAMPLE_RISK_TABLE["ปานกลาง"];
    return { score: row.score, level: row.level, effective_pm25: null };
  }
  return computeRiskScore(current.value.pm25, riskScoreConfig.value, riskScoreState.activity);
});
const currentRiskAdvice = computed(() =>
  SAMPLE_EXTRA_CARDS_DATA
    ? (SAMPLE_RISK_TABLE[riskScoreState.activity] ?? SAMPLE_RISK_TABLE["ปานกลาง"]).advice
    : riskScoreAdvice(currentRiskScore.value.level)
);
// ตำแหน่งช่องที่ active บนเกจ์ 5 ระดับ คะแนน 0/20/40/60/80/100 ตรงกับขอบของ PM25_LEVELS พอดี
// เพราะ RISK_SCORE_BREAKPOINTS ใน app.py ตั้งไว้ตามขอบเดียวกัน
const riskLevelIndex = computed(() => PM25_LEVELS.findIndex((l) => l.status === currentRiskScore.value.level));

// หน้าปัดครึ่งวงกลมของคะแนนความเสี่ยง: 5 ช่องสีเท่ากัน (0-180 องศา) เพราะคะแนน 0/20/40/60/80/100 ตรงกับขอบระดับพอดี
// เข็มหมุนจาก -90 องศา (คะแนน 0) ถึง +90 องศา (คะแนน 100) ด้วย transition แบบเด้ง
const DIAL_CX = 150;
const DIAL_CY = 150;
const DIAL_R = 118;
const DIAL_GAP_DEG = 1.5;
function dialPoint(deg) {
  const rad = ((deg - 180) * Math.PI) / 180;
  return `${(DIAL_CX + Math.cos(rad) * DIAL_R).toFixed(1)} ${(DIAL_CY + Math.sin(rad) * DIAL_R).toFixed(1)}`;
}
const DIAL_ARCS = PM25_LEVELS.map((l, i) => ({
  key: l.status,
  cssVar: l.cssVar,
  d: `M${dialPoint(i * 36 + DIAL_GAP_DEG)} A${DIAL_R} ${DIAL_R} 0 0 1 ${dialPoint((i + 1) * 36 - DIAL_GAP_DEG)}`,
}));
// เริ่มที่คะแนน 0 แล้วค่อยหมุนไปค่าจริงหลังแสดงผลครั้งแรก จะได้เห็นเข็มเหวี่ยง
const dialArmed = ref(false);
onMounted(() => requestAnimationFrame(() => requestAnimationFrame(() => { dialArmed.value = true; })));
const dialAngle = computed(() => -90 + (dialArmed.value ? currentRiskScore.value.score ?? 0 : 0) * 1.8);
// คะแนนกลางหน้าปัดนับจากค่าเดิมไปค่าใหม่ไปพร้อมเข็ม
const shownRiskScore = ref(0);
let riskScoreRaf = 0;
watch([() => currentRiskScore.value.score, dialArmed], ([to, armed]) => {
  cancelAnimationFrame(riskScoreRaf);
  if (to == null) return;
  if (!armed) return;
  const from = shownRiskScore.value;
  if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) { shownRiskScore.value = to; return; }
  const t0 = performance.now();
  const step = (now) => {
    const k = Math.min(1, (now - t0) / 800);
    shownRiskScore.value = Math.round(from + (to - from) * (1 - Math.pow(1 - k, 3)));
    if (k < 1) riskScoreRaf = requestAnimationFrame(step);
  };
  riskScoreRaf = requestAnimationFrame(step);
}, { immediate: true });
onUnmounted(() => cancelAnimationFrame(riskScoreRaf));

// ระดับสูงสุดของ PM25_LEVELS (แดง) ชั่วโมงที่พยากรณ์ว่าถึงระดับนี้ไม่นำมาแนะนำ
const WORST_RISK_LEVEL = PM25_LEVELS[PM25_LEVELS.length - 1].status;

// ทุกชั่วโมงที่ใช้เลือก (06:00-20:00) พร้อมคะแนนความเสี่ยงของกิจกรรมที่เลือก
const scoredActivityHours = computed(() => {
  if (!riskScoreConfig.value) return [];
  const activeHours = forecast.value.filter((f) => f.display_hour_thai >= 6 && f.display_hour_thai <= 20);
  const pool = activeHours.length > 0 ? activeHours : forecast.value;
  return pool.map((f) => {
    const r = computeRiskScore(f.pm25, riskScoreConfig.value, riskScoreState.activity);
    return { ...f, riskScore: r.score, riskLevel: r.level };
  });
});

// เหมือน topBestTime แต่เรียงตามคะแนนความเสี่ยงของกิจกรรมที่เลือก แทนค่าฝุ่นดิบ
// ตัดชั่วโมงที่ถึงระดับแดงออก เหลือไม่ถึง 3 ชั่วโมงก็แสดงเท่าที่มี
const bestActivityTimes = computed(() => {
  if (SAMPLE_EXTRA_CARDS_DATA) return (SAMPLE_RISK_TABLE[riskScoreState.activity] ?? SAMPLE_RISK_TABLE["ปานกลาง"]).times;
  return scoredActivityHours.value
    .filter((f) => f.riskLevel !== WORST_RISK_LEVEL)
    .sort((a, b) => a.riskScore - b.riskScore)
    .slice(0, 3);
});
// ทุกชั่วโมงที่ใช้เลือกถึงระดับแดง: แสดงข้อความไม่แนะนำแทนรายการเวลา
const noSafeActivityTime = computed(
  () => !SAMPLE_EXTRA_CARDS_DATA && scoredActivityHours.value.length > 0 && bestActivityTimes.value.length === 0
);
// ชั่วโมงที่ดีที่สุดยังอยู่ระดับ "เริ่มมีผลกระทบต่อสุขภาพ" หัวข้อจะไม่ใช้คำว่า "เหมาะ"
const bestActivityStillRisky = computed(() => {
  const first = bestActivityTimes.value[0];
  return !!first && first.riskLevel === PM25_LEVELS[PM25_LEVELS.length - 2].status;
});

// ตำแหน่งของ topBestTime ในแถบรายชั่วโมง (หาเฉพาะหลัง "ตอนนี้" เพราะเวลาเดียวกันมีทั้งข้อมูลย้อนหลังและพยากรณ์)
const lowestIdx = computed(() => {
  if (!topBestTime.value) return -1;
  const nowIdx = hourlyTimeline.value.findIndex((p) => p.is_now);
  return hourlyTimeline.value.findIndex((p, i) => i > nowIdx && p.time === topBestTime.value.display_time);
});
// ช่องในแถบรายชั่วโมงที่เกินเกณฑ์ของกลุ่มผู้ใช้: ติดป้าย "เสี่ยง" และจุดบนกราฟเป็นสีแดง
// ทำเครื่องหมายที่ช่องแทนการเปลี่ยนสีตัวเลข เพราะตัวเลขเดียวกันจะเสี่ยงหรือไม่ขึ้นกับกลุ่ม
// ไม่นับจุดเติมช่องว่าง (is_gap_fill) ส่วน "ตอนนี้" นับเมื่อคำเตือนบอกว่าเกินอยู่แล้ว
const riskIdxSet = computed(() => {
  const set = new Set();
  hourlyTimeline.value.forEach((p, i) => {
    const forecastRisk = p.is_forecast && !p.is_gap_fill && riskHorizonSet.value.has(p.horizon);
    if (forecastRisk || (p.is_now && riskAlert.value?.now)) set.add(i);
  });
  return set;
});
// ช่องแรกของพรุ่งนี้ในแถบรายชั่วโมง = จุดแรกหลัง "ตอนนี้" ที่ชั่วโมงวนกลับ (ผ่านเที่ยงคืน) -1 = ไม่มี
// ใช้กับป้าย "พรุ่งนี้" ใต้ช่อง 00:00 และป้ายฝุ่นต่ำสุด ไม่ขึ้นกับนาฬิกาในเครื่องผู้ใช้
const tomorrowStartIdx = computed(() => {
  const tl = hourlyTimeline.value;
  const start = tl.findIndex((p) => p.is_now);
  if (start < 0) return -1;
  return tl.findIndex((p, i) => i > start && p.hour_thai < tl[i - 1].hour_thai);
});
// ชั่วโมงต่ำสุดเป็นของพรุ่งนี้ไหม (พยากรณ์ 24 ชม. ข้างหน้า เปิดตอนบ่ายมักได้ชั่วโมงของพรุ่งนี้ ป้ายต้องบอก)
const lowestIsTomorrow = computed(() => tomorrowStartIdx.value > 0 && lowestIdx.value >= tomorrowStartIdx.value);
// ปุ่ม ⓘ หน้าป้ายฝุ่นต่ำสุด: เปิด/ปิดคำอธิบายเงื่อนไขบนมือถือ (คอมใช้ hover)
const lowestInfoOpen = ref(false);
// แตะป้าย "ฝุ่นต่ำสุด" แล้วเลือกชั่วโมงนั้นและเลื่อนแถบไปให้อยู่กลางจอ
function jumpToLowest() {
  const i = lowestIdx.value;
  if (i < 0) return;
  selectedIdx.value = i;
  const el = weatherScrollEl.value;
  if (el) el.scrollTo({ left: Math.max(0, i * WEATHER_POINT_GAP - el.clientWidth / 2 + WEATHER_POINT_GAP), behavior: "smooth" });
}

// ลิงก์ "ดูช่วงเสี่ยงอีก N ช่วง" ในคำเตือน: เลื่อนลงมาที่การ์ดรายชั่วโมง
// แล้วเลือกช่องแรกของช่วงเสี่ยงถัดไป ช่วงที่เป็นของพรุ่งนี้ต้องหาหลังช่อง 00:00 เพราะเวลาเดียวกันมีทั้งวันนี้ (อดีต) และพรุ่งนี้
function jumpToLaterRisk() {
  const el = weatherScrollEl.value;
  if (!el) return;
  el.closest(".card")?.scrollIntoView({ behavior: "smooth", block: "center" });
  const period = riskAlert.value?.later_periods?.[0];
  if (!period) return;
  const tl = hourlyTimeline.value;
  const nowIdx = tl.findIndex((p) => p.is_now);
  const from = period.start_tomorrow && tomorrowStartIdx.value > 0 ? tomorrowStartIdx.value : nowIdx + 1;
  const i = tl.findIndex((p, idx) => idx >= from && p.time === period.start_display_time);
  if (i < 0) return;
  selectedIdx.value = i;
  el.scrollTo({ left: Math.max(0, i * WEATHER_POINT_GAP - el.clientWidth / 2 + WEATHER_POINT_GAP), behavior: "smooth" });
}

// กดลิงก์จากกระดิ่ง: รอให้ข้อมูลของจังหวัดที่เลือกโหลดและการ์ดแสดงแล้วค่อยเลื่อน
// (ถ้าอยู่หน้านี้และจังหวัดตรงกันอยู่แล้วเลื่อนได้ทันที ไม่งั้น onContentEntered() จัดการ)
function handleRiskJump() {
  if (!riskJump.pending || state.value !== "content" || provinceInfo.value.en !== provinceState.selected) return;
  riskJump.pending = false;
  jumpToLaterRisk();
}
watch(() => riskJump.pending, handleRiskJump);

const selectedPoint = computed(() => (selectedIdx.value == null ? null : hourlyTimeline.value[selectedIdx.value] || null));

// ปัจจัย SHAP ของชั่วโมงที่เลือก คำนวณทีละชั่วโมงเพราะ SHAP หนัก (เหตุผลเดียวกับ REP_HORIZON_FOR_SHAP ใน app.py)
const shapLoading = ref(false);
const shapResult = ref(null); // { model_used, horizon, factors } หรือ null = ยังไม่โหลดหรือไม่เกี่ยว
const shapExpanded = ref(false); // false = แสดงแค่ SHAP_LIST_COLLAPSED_N ตัวแรก, true = แสดงทั้งหมดที่ backend ส่งมา
const shapPanelOpen = ref(false); // false = แสดงแค่ปุ่ม "ดูปัจจัยที่มีผล", true = กดแล้ว แสดงรายการ
const SHAP_LIST_COLLAPSED_N = 3;

async function loadShapFactors(province, horizon) {
  shapLoading.value = true;
  shapResult.value = null;
  try {
    const res = await fetch(`/api/forecast/shap?province=${province}&horizon=${horizon}`);
    shapResult.value = res.ok ? await res.json() : null;
  } catch {
    shapResult.value = null;
  } finally {
    shapLoading.value = false;
  }
}

// ไอคอนตามประเภทปัจจัย ให้แยกออกด้วยตาว่าเป็นเรื่องลม ไฟ จังหวัดข้างเคียง หรือค่าฝุ่นย้อนหลัง
function shapFactorIcon(feature) {
  if (feature === "wind_speed" || feature.startsWith("wind_dir")) return Wind;
  if (feature.startsWith("fire_")) return Flame;
  if (feature.startsWith("nb_") || feature.includes("neighbor")) return MapPin;
  if (feature === "humidity") return Droplet;
  if (feature === "precipitation") return CloudRain;
  if (feature === "temp") return Thermometer;
  if (feature === "pressure") return Gauge;
  if (feature.includes("_std_")) return Activity;
  return Clock; // lag / ค่าเฉลี่ยย้อนหลัง / พิกัด
}

// จุด 1-3 จุด เทียบกับปัจจัยที่มีผลมากสุดของชั่วโมงนี้ (ไม่ใช่เกณฑ์ตายตัว เพราะขนาด SHAP ต่างกันมากตามชั่วโมง)
const SHAP_STRENGTH_LABEL = ["", "มีผลน้อย", "มีผลปานกลาง", "มีผลมาก"];

const shapFactorsShown = computed(() => {
  const factors = shapResult.value?.factors;
  if (!factors) return [];
  const maxAbs = Math.max(...factors.map((f) => Math.abs(f.shap_value)), 1e-9);
  const list = shapExpanded.value ? factors : factors.slice(0, SHAP_LIST_COLLAPSED_N);
  return list.map((f) => {
    const ratio = Math.abs(f.shap_value) / maxAbs;
    return { ...f, icon: shapFactorIcon(f.feature), strength: ratio > 0.66 ? 3 : ratio > 0.33 ? 2 : 1 };
  });
});

watch(selectedPoint, (point) => {
  shapExpanded.value = false;
  shapPanelOpen.value = false;
  if (point && point.is_forecast && !point.is_gap_fill && point.horizon != null) {
    loadShapFactors(provinceState.selected, point.horizon);
  } else {
    shapLoading.value = false;
    shapResult.value = null;
  }
});

// แนวโน้มของชั่วโมงที่เลือก: เทียบค่าพยากรณ์กับค่าบนการ์ด "ตอนนี้" ต่างไม่ถึง 0.5 ถือว่าใกล้เคียง
// ไม่แสดงกับจุดเติมช่องว่าง (is_gap_fill) เพราะถือเป็นข้อมูลย้อนหลัง
const trendInfo = computed(() => {
  if (!selectedPoint.value?.is_forecast || selectedPoint.value?.is_gap_fill || current.value.pm25 === "-") return null;
  const diff = selectedPoint.value.pm25 - current.value.pm25;
  if (Math.abs(diff) < 0.5) return { label: t("ใกล้เคียงกับค่าตอนนี้"), diff, kind: "flat" };
  return { label: diff > 0 ? t("ฝุ่นมีแนวโน้มสูงขึ้น") : t("ฝุ่นมีแนวโน้มลดลง"), diff, kind: diff > 0 ? "up" : "down" };
});


// สรุปวันนี้ของจังหวัดนี้ยังไม่มี (/api/forecast ตอบ daily_summary_pending) ขอให้ backend สร้างแล้วรอผล
// ล้มเหลวก็ปล่อยข้อความ "กำลังเตรียมข้อมูลสำหรับวันนี้" ไว้ เปิดหน้าใหม่ครั้งหน้าจะลองอีก
async function loadDailySummary(province) {
  const reqId = ++summaryReqId;
  summaryLoading.value = dailySummary.value.used_fallback == null;
  try {
    const res = await fetch(`/api/forecast/daily_summary?province=${province}`);
    if (!res.ok) return;
    const data = await res.json();
    if (reqId !== summaryReqId || provinceState.selected !== province) return;
    dailySummary.value = data.daily_summary || dailySummary.value;
    dailySummaryLocal.value = data.daily_summary_local || null;
  } catch (err) {
    console.error("โหลดสรุปวันนี้ล้มเหลว:", err);
  } finally {
    if (reqId === summaryReqId) {
      summaryRevealed.value = summaryLoading.value;
      summaryLoading.value = false;
    }
  }
}

async function loadForecast() {
  state.value = "loading";
  summaryReqId++;
  summaryLoading.value = false;
  summaryRevealed.value = false;
  heroReady = false;
  riskBannerCompact.value = false;
  riskBannerOpen.value = false;
  selectedIdx.value = null;
  dataQualityOpen.value = false;
  try {
    const data = await fetchForecast();
    current.value = data.current;
    currentWeather.value = data.current_weather || {};
    dailySummary.value = data.daily_summary || {};
    dailySummaryLocal.value = data.daily_summary_local || null;
    forecast.value = data.forecast;
    bestTime.value = data.best_time ?? null;
    hourlyTimeline.value = data.hourly_timeline || [];
    // เลือกจุด "ตอนนี้" ไว้ตั้งแต่แรก การ์ดรายละเอียดจะไม่ว่างรอให้ผู้ใช้กด
    const nowIdx = hourlyTimeline.value.findIndex((p) => p.is_now);
    selectedIdx.value = nowIdx >= 0 ? nowIdx : null;
    highPollutionRisk.value = data.high_pollution_risk;
    riskGroup.value = data.risk_group || "ทั่วไป";
    fallbackHorizons.value = data.fallback_triggered_horizons || [];
    riskImminent.value = data.risk_imminent || false;
    minRiskHorizon.value = data.min_risk_horizon ?? null;
    minRiskHorizonPm25.value = data.min_risk_horizon_pm25 ?? null;
    minRiskHorizonDisplayTime.value = data.min_risk_horizon_display_time ?? null;
    riskAlert.value = data.risk_alert ?? null;
    riskHorizonSet.value = new Set(data.risk_horizons || []);
    trendDirection.value = data.trend_direction ?? null;
    trendPeriod.value = data.trend_period ?? null;
    trendDay.value = data.trend_day ?? null;
    trendAtRisk.value = data.trend_at_risk ?? false;
    dataQuality.value = data.data_quality || { target_stale: false, target_age_hours: 0 };
    provinceInfo.value = data.province || { th: "", en: "", is_zero_shot: false };
    riskScoreConfig.value = data.risk_score_config || null;
    adviceConfig.value = data.advice_config || null;
    state.value = "content";
    // ไม่ await: การ์ดอื่นแสดงได้เลย การ์ดสรุปวันนี้รอของตัวเอง
    if (data.daily_summary_pending) loadDailySummary(provinceState.selected);
  } catch (err) {
    errorMessage.value = err.dataUnavailable ? err.message : "";
    state.value = "error";
    console.error("โหลดข้อมูลพยากรณ์ล้มเหลว:", err);
  }
}

// วาดกราฟหรือเลื่อนไปที่ "ตอนนี้" ได้ก็ต่อเมื่อ DOM ของการ์ดมีแล้ว (chartEl/weatherScrollEl อยู่ใน .layout)
// .layout อยู่ใน <Transition mode="out-in"> ซึ่งรอ skeleton/error ออกไปก่อนค่อยใส่เนื้อหา (ช้ากว่า 1 tick)
// nextTick() จึงเร็วเกินไป (chartEl ยังเป็น null) ต้องรอ event "after-enter" ของ Transition แทน
function onContentEntered() {
  if (state.value === "content") {
    heroReady = true;
    if (currentPmNumber.value != null) animateHeroTo(currentPmNumber.value);
    drawWeatherChart(hourlyTimeline.value);
    scrollToNow();
    handleRiskJump();
  }
}

// เปลี่ยนจังหวัดจาก ProvincePickerSheet -> provinceState.selected เปลี่ยน -> โหลดพยากรณ์ใหม่
watch(() => provinceState.selected, loadForecast);

// จังหวัดที่เลือกเปลี่ยน ไม่ว่าจะแตะบนแผนที่หรือเลือกจาก ProvincePickerSheet/header
// ไฮไลต์เส้นขอบ ซูม และป้ายชื่อจะย้ายไปจังหวัดใหม่ ทำที่นี่ที่เดียว
watch(() => provinceState.selected, (provinceEn) => {
  highlightProvinceOnMap(provinceEn);
});

// วาดกราฟใหม่เมื่อเลือกช่องอื่น ให้จุดที่เลือกขยายตาม
watch(selectedIdx, () => drawWeatherChart(hourlyTimeline.value));
watch(scrubbing, () => drawWeatherChart(hourlyTimeline.value));
// เปลี่ยนภาษา: ป้ายบนแผนที่ (ชื่อจังหวัด ป๊อปอัป) และในกราฟ (ตอนนี้ ข้อมูลย้อนหลัง) สร้างเป็น DOM เอง
// ไม่ได้ผ่าน template ของ Vue จึงไม่อัปเดตเอง ต้องวาดใหม่
watch(() => localeState.locale, () => {
  if (lastOverviewProvinces.length) createOrUpdateMarkers(lastOverviewProvinces);
  if (state.value === "content") drawWeatherChart(hourlyTimeline.value);
});

onMounted(loadForecast);

// รีเฟรชเฉพาะการ์ด "ตอนนี้" เป็นระยะผ่าน /api/current_pm25 (ไม่โหลด loadForecast() ทั้งหมด)
// อ่าน provinceState.selected ทุกรอบ จึงตามจังหวัดที่เลือกเสมอโดยไม่ต้องตั้ง interval ใหม่
const CURRENT_PM25_POLL_MS = 2 * 60 * 1000;
let currentPm25IntervalId = null;

async function refreshCurrentPm25() {
  const province = provinceState.selected;
  const data = await fetchCurrentPm25(province);
  // ข้ามไปเงียบๆ ถ้า fetch พลาด (data=null) หรือผู้ใช้เปลี่ยนจังหวัดไประหว่างรอ
  // กันค่าของจังหวัดเก่ามาเขียนทับ
  if (data && provinceState.selected === province) {
    current.value = { pm25: data.pm25, datetime_th: data.datetime_th, status: data.status };
  }
  // หมุดแผนที่ตอนดูค่าปัจจุบันใช้ Air4Thai ชุดเดียวกับการ์ดนี้ รีเฟรชรอบเดียวกัน
  // ไม่งั้นเปิดหน้าทิ้งไว้ การ์ดเปลี่ยนแต่หมุดค้างค่าตอนเปิดหน้า ตอนดูค่าพยากรณ์ (horizon > 0) ไม่ต้องรีเฟรช
  if (overviewHorizon.value === 0 && markerByProvince.size > 0) loadOverview();
}

onMounted(() => {
  currentPm25IntervalId = setInterval(refreshCurrentPm25, CURRENT_PM25_POLL_MS);
});
onUnmounted(() => {
  if (currentPm25IntervalId) clearInterval(currentPm25IntervalId);
  if (heroAnimFrame) cancelAnimationFrame(heroAnimFrame);
});

defineExpose({ loadForecast });
</script>

<template>
  <div class="forecast-page" :class="pageClass">
    <div class="wrap">
      <div class="top-row">
        <button type="button" class="province-chip" aria-haspopup="dialog" @click="pickerOpen = true">
          <MapPin :size="18" :stroke-width="2" aria-hidden="true" />
          <span class="province-chip-name">{{ (isEn() ? provinceName(provinceState.list.find((p) => p.province_en === provinceInfo.en)) : provinceInfo.th) || provinceInfo.th || "..." }}</span>
          <ChevronDown :size="16" :stroke-width="2" aria-hidden="true" />
        </button>
      </div>

      <!-- แบนเนอร์ (เตือนฝุ่น คุณภาพข้อมูล แนวโน้มดีขึ้น) อยู่นอก .layout เพื่อให้บนมือถือขึ้นก่อนแผนที่
           บน PC วางเต็มแถวเหนือการ์ดค่าฝุ่นกับแผนที่ (ดู .wrap > .banners ใน media 960px)
           แสดงเฉพาะตอนมีข้อมูลแล้ว ตอนโหลดหรือโหลดไม่สำเร็จไม่ขึ้น เพราะค่าที่ค้างอยู่เป็นของจังหวัดก่อนหน้า -->
      <div v-if="state === 'content' && (riskAlertText || dataQualityPrimary || trendDirection === 'down')" class="banners">
          <!-- คำเตือนฝุ่นสูง: สูงเกินไปสำหรับใคร ถึงเมื่อไหร่ และหมายเหตุข้อจำกัดของโมเดล (สิ่งที่ควรทำอยู่ในการ์ด
               "คำแนะนำวันนี้" ไม่ใส่ซ้ำที่นี่) ไม่รวมกับ banner อื่น เพราะเป็นเรื่องความปลอดภัย
               เปิดหน้ามาเห็นเต็มเสมอ พอผู้ใช้เลื่อนผ่านไปแล้ว (อ่านแล้ว) จึงหดเหลือแถบบรรทัดเดียว แตะเพื่อกางกลับได้
               คำเตือนไม่หายไปไหน ดู riskBannerCompact -->
          <div v-if="riskAlertText && !riskBannerCompact" :ref="watchRiskBanner" class="banner banner-warn risk-banner-full" role="alert">
            <TriangleAlert :size="22" :stroke-width="2" class="risk-banner-icon" aria-hidden="true" />
            <div>
              <div class="banner-title">{{ riskAlertText.title }}</div>
              <div class="banner-text">{{ riskAlertText.sub }}</div>
              <button v-if="riskAlertText.laterCount" type="button" class="risk-later-link" @click="jumpToLaterRisk">
                {{ t('ดูช่วงเสี่ยงอีก {n} ช่วง', { n: riskAlertText.laterCount }) }} ›
              </button>
              <div class="banner-note">{{ t(RISK_ALERT_NOTE) }}</div>
            </div>
          </div>
          <div v-else-if="riskAlertText" class="risk-compact" role="alert">
            <button
              type="button"
              class="risk-strip"
              :aria-expanded="riskBannerOpen"
              aria-controls="risk-compact-detail"
              @click="riskBannerOpen = !riskBannerOpen"
            >
              <TriangleAlert :size="18" :stroke-width="2.2" aria-hidden="true" />
              <span class="risk-strip-text">{{ t('ระวังฝุ่น {time}', { time: riskShortTime }) }}</span>
              <ChevronDown :size="18" :stroke-width="2.4" class="risk-strip-chev" aria-hidden="true" />
            </button>
            <div id="risk-compact-detail" class="risk-more" :class="{ open: riskBannerOpen }">
              <div>
                <div class="risk-more-in">
                  <div class="banner-title">{{ riskAlertText.title }}</div>
                  <div class="banner-text">{{ riskAlertText.sub }}</div>
                  <button v-if="riskAlertText.laterCount" type="button" class="risk-later-link" @click="jumpToLaterRisk">
                    {{ t('ดูช่วงเสี่ยงอีก {n} ช่วง', { n: riskAlertText.laterCount }) }} ›
                  </button>
                  <div class="banner-note">{{ t(RISK_ALERT_NOTE) }}</div>
                </div>
              </div>
            </div>
          </div>

          <!-- banner คุณภาพข้อมูล (สถานีขัดข้อง/ใช้ค่าประมาณ/ข้อมูลสำรอง/ชั่วโมงคงที่) รวมเป็นกล่องเดียว
               แสดงรายการแรกที่เป็นจริงเป็นหลัก (เรียงตามความสำคัญใน dataQualityIssues) ที่เหลือพับไว้หลังปุ่มขยาย
               role="alert" เฉพาะตอนรายการหลักคือสถานีขัดข้อง (severity alert) ไม่งั้นใช้ role="status" -->
          <div
            v-if="dataQualityPrimary"
            class="banner dq-banner"
            :class="dataQualityPrimary.severity === 'alert' ? 'banner-warn' : 'banner-info'"
            :role="dataQualityPrimary.severity === 'alert' ? 'alert' : 'status'"
          >
            <component :is="dataQualityPrimary.icon" :size="22" :stroke-width="2" aria-hidden="true" />
            <div class="dq-body">
              <div class="banner-text">{{ dataQualityPrimary.text }}</div>
              <template v-if="dataQualityExtra.length > 0">
                <button
                  type="button"
                  class="dq-toggle"
                  :aria-expanded="dataQualityOpen"
                  @click="dataQualityOpen = !dataQualityOpen"
                >
                  <ChevronDown :size="14" :stroke-width="2.5" :class="{ 'dq-toggle-icon-open': dataQualityOpen }" />
                  {{ dataQualityOpen ? t('ซ่อนรายละเอียด') : t('+{n} ข้อควรทราบ', { n: dataQualityExtra.length }) }}
                </button>
                <ul v-if="dataQualityOpen" class="dq-extra-list">
                  <li v-for="issue in dataQualityExtra" :key="issue.key" class="dq-extra-item">
                    <component :is="issue.icon" :size="18" :stroke-width="2" aria-hidden="true" />
                    <span>{{ issue.text }}</span>
                  </li>
                </ul>
              </template>
            </div>
          </div>

          <!-- แนวโน้มฝุ่นจะดีขึ้น (ข่าวดี) แสดงได้แม้มีคำเตือนฝุ่นสูงหรือ banner คุณภาพข้อมูลอยู่ด้วย ไม่ขัดกัน
               วางไว้ท้ายสุด ให้รายการจบด้วยข่าวดีเมื่อมี -->
          <div v-if="trendDirection === 'down'" class="banner" :class="trendAtRisk ? 'banner-info' : 'banner-good'">
            <Sparkles :size="22" :stroke-width="2" aria-hidden="true" />
            <div class="banner-text">{{ improvingTrendMessage }}</div>
          </div>

        </div>

      <!-- ภาพรวมทั้งภาค โหลดและแสดงแยกจากการ์ดพยากรณ์ข้างล่าง มีแค่แผนที่กับ legend
           ปุ่ม "ดูภาพรวมทั้งภาค" ลอยอยู่บนแผนที่ -->
      <section class="card map-overview-card">
        <div v-if="overviewState === 'error'" class="card error-box" role="alert">
          <p>{{ overviewError || t('ไม่สามารถโหลดข้อมูลได้ ลองใหม่อีกครั้ง') }}</p>
          <button type="button" class="retry-btn" @click="loadOverview">{{ t('ลองอีกครั้ง') }}</button>
        </div>
        <div class="map-card-inner">
          <div ref="mapEl" class="leaflet-container-el"></div>
          <div v-if="overviewState === 'loading'" class="map-loading-overlay">{{ t('กำลังโหลดข้อมูล...') }}</div>
          <button v-if="focusedProvince" type="button" class="map-back-btn map-back-btn-float" @click="clearProvinceFocus">{{ t('← ซูมออก') }}</button>
          <Transition name="map-card">
            <div v-if="focusCard" :key="focusCard.slug" class="map-focus-card" aria-live="polite">
              <div class="mfc-now">
                <div class="mfc-head">
                  <span class="mfc-name">{{ focusCard.name }}</span>
                  <span class="mfc-level" :class="statusClass(focusCard.status)">{{ t(focusCard.status) }}</span>
                </div>
                <span class="mfc-value">{{ focusCard.pm25 }}<span class="mfc-unit">µg/m³</span></span>
              </div>
              <div v-if="focusCard.peak != null" class="mfc-peak">
                <span class="mfc-peak-label">{{ t('สูงสุดใน 24 ชม.') }}</span>
                <span class="mfc-peak-value"><span class="mfc-dot" :style="{ background: focusCard.peakColor }"></span>{{ focusCard.peak }}</span>
                <span class="mfc-peak-time">{{ focusCard.peakTime }}</span>
              </div>
            </div>
          </Transition>
        </div>
        <div class="legend-mini">
          <span class="legend-chip"><span class="dot" style="background: var(--excellent)"></span>{{ t('ดีมาก') }}</span>
          <span class="legend-chip"><span class="dot" style="background: var(--good)"></span>{{ t('ดี') }}</span>
          <span class="legend-chip"><span class="dot" style="background: var(--moderate)"></span>{{ t('ปานกลาง') }}</span>
          <span class="legend-chip"><span class="dot" style="background: var(--unhealthy)"></span>{{ t('เริ่มมีผลกระทบ') }}</span>
          <span class="legend-chip"><span class="dot" style="background: var(--bad)"></span>{{ t('มีผลกระทบ') }}</span>
        </div>
      </section>

      <Transition name="fade" mode="out-in" @after-enter="onContentEntered">
      <!-- โครงตอนโหลด ทำให้หน้าตาเหมือนการ์ดจริงแต่ละใบ (ไม่ใช่กรอบเปล่า) หน้าจะได้ไม่กระโดดตอนข้อมูลมา -->
      <div v-if="state === 'loading'" key="loading" class="stack">
        <div class="skeleton-card skeleton-hero-card">
          <div class="skeleton skeleton-pill"></div>
          <div class="skeleton skeleton-bignum"></div>
          <div class="skeleton skeleton-chip"></div>
          <div class="skeleton skeleton-scale"></div>
          <div class="skeleton-tiles">
            <div class="skeleton skeleton-tile"></div>
            <div class="skeleton skeleton-tile"></div>
            <div class="skeleton skeleton-tile"></div>
          </div>
        </div>
        <div class="card skeleton-card">
          <div class="skeleton skeleton-line" style="width: 180px"></div>
          <div class="skeleton skeleton-row"></div>
          <div class="skeleton skeleton-row"></div>
          <div class="skeleton skeleton-row"></div>
        </div>
        <div class="card skeleton-card">
          <div class="skeleton skeleton-line" style="width: 200px"></div>
          <div class="skeleton skeleton-chart"></div>
        </div>
        <div class="card skeleton-card">
          <div class="skeleton skeleton-line" style="width: 220px"></div>
          <div class="skeleton skeleton-segmented"></div>
          <div class="skeleton skeleton-gauge"></div>
        </div>
      </div>

      <!-- Error state -->
      <div v-else-if="state === 'error'" key="error" class="card error-box">
        <p>{{ errorMessage || t('ไม่สามารถโหลดข้อมูลได้ ลองใหม่อีกครั้ง') }}</p>
        <button type="button" class="retry-btn" @click="loadForecast">{{ t('ลองอีกครั้ง') }}</button>
      </div>

      <!-- Content -->
      <div v-else key="content" class="layout">
          <!-- การ์ดหลัก: ค่า PM2.5 ตอนนี้ -->
          <section class="hero" :aria-label="t('PM2.5 ตอนนี้')">
            <HeroDustField :pm25="currentPmNumber ?? 0" :wind-kmh="currentWeather.wind_speed_kmh ?? 0" />
            <div class="hero-head">
              <span class="hero-label">{{ t('PM2.5 ตอนนี้') }}<span v-if="dataQuality.input_imputed" class="estimate-tag">{{ t('ค่าประมาณ') }}</span></span>
              <span v-if="SHOW_UPDATED_LABEL && updatedLabel" class="hero-updated">{{ t('อัปเดต {time}', { time: updatedLabel }) }}</span>
            </div>
            <div class="pm-value-row">
              <span class="visually-hidden">{{ current.pm25 }}</span>
              <span class="pm-value" aria-hidden="true">{{ heroPmText }}</span>
              <span class="pm-unit">µg/m³</span>
            </div>
            <div class="level-chip" :class="statusClass(current.status)">
              <HeroMoodFace :pm25="heroShownPm ?? 0" :mask-on="heroMaskOn" :size="30" class="level-icon" />
              <span class="level-text">{{ t(current.status) }}</span>
            </div>
            <div class="scale" aria-hidden="true">
              <div class="scale-track">
                <span
                  v-for="(l, i) in PM25_LEVELS"
                  :key="l.status"
                  class="scale-seg"
                  :class="{ 'scale-seg-active': i === activeLevelIndex }"
                  :style="{ background: `var(${l.cssVar})` }"
                ></span>
                <span class="scale-marker" :style="{ left: markerPct + '%' }"></span>
              </div>
              <div class="scale-ends"><span>{{ t('ดีมาก') }}</span><span>{{ t('มีผลกระทบ') }}</span></div>
            </div>

            <div v-if="currentWeather.temp_c != null" class="stat-tiles">
              <div class="stat-tile">
                <svg class="tile-icon" width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true">
                  <clipPath id="hero-therm-clip"><path d="M14 4v10.54a4 4 0 1 1-4 0V4a2 2 0 0 1 4 0Z" /></clipPath>
                  <rect class="tile-fill" x="8" :y="(20 - tempFill * 16).toFixed(1)" width="8" :height="(4 + tempFill * 16).toFixed(1)" fill="var(--unhealthy)" stroke="none" clip-path="url(#hero-therm-clip)" />
                  <path d="M14 4v10.54a4 4 0 1 1-4 0V4a2 2 0 0 1 4 0Z" />
                </svg>
                <div class="stat-tile-value">{{ currentWeather.temp_c }}°C</div>
                <div class="stat-tile-label">{{ t('อุณหภูมิ') }}</div>
              </div>
              <div class="stat-tile">
                <svg class="tile-icon" width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round" aria-hidden="true">
                  <clipPath id="hero-drop-clip"><path d="M12 2.7C12 2.7 5 10 5 14.5a7 7 0 0 0 14 0C19 10 12 2.7 12 2.7Z" /></clipPath>
                  <rect class="tile-fill" x="4" :y="(21 - humidityFill * 18).toFixed(1)" width="16" :height="(3 + humidityFill * 18).toFixed(1)" fill="var(--excellent)" stroke="none" clip-path="url(#hero-drop-clip)" />
                  <path d="M12 2.7C12 2.7 5 10 5 14.5a7 7 0 0 0 14 0C19 10 12 2.7 12 2.7Z" />
                </svg>
                <div class="stat-tile-value">{{ currentWeather.humidity_pct }}%</div>
                <div class="stat-tile-label">{{ t('ความชื้น') }}</div>
              </div>
              <div class="stat-tile">
                <svg class="tile-icon wind-icon" :class="{ still: windStill }" :style="windFlowStyle" width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true">
                  <path class="wind-line" d="M2 8h9a2 2 0 1 0-1.2-3.6" />
                  <path class="wind-line wind-line-2" d="M2 12h17.5a2.5 2.5 0 1 0-2-4" />
                  <path class="wind-line wind-line-3" d="M2 16h12a2 2 0 1 1-1.2 3.6" />
                </svg>
                <div class="stat-tile-value">{{ currentWeather.wind_speed_kmh }} {{ t('กม./ชม.') }}</div>
                <div class="stat-tile-label">{{ t('ลม') }}</div>
              </div>
            </div>
          </section>

        <!-- คำแนะนำกับสรุปวันนี้ อยู่คู่กันในคอลัมน์ซ้ายบน PC -->
        <div class="notes-col">
          <!-- คำแนะนำวันนี้ ใต้ค่า PM2.5 -->
          <DailyAdviceCard v-if="adviceIds" :ids="adviceIds" :risk-group="riskGroup" />

          <!-- สรุปวันนี้ -->
          <section v-if="SHOW_EXTRA_CARDS" class="card" :aria-busy="summaryLoading ? 'true' : null">
            <!-- แถวหัวการ์ด: ชื่อการ์ดชิดซ้าย ปุ่มสลับแหล่งสรุปชิดขวา (แสดงเมื่อ localSummaryShown มีค่า) -->
            <div class="summary-head">
              <div class="summary-eyebrow">
                <Sparkles :size="18" :stroke-width="2" aria-hidden="true" />
                <!-- เวลาที่สร้างสรุปจริงจาก backend ยังไม่มีสรุปหรือไม่รู้เวลาก็ไม่ใส่เวลา -->
                <span v-if="dailySummary.generated_at_th && !localSummaryShown">{{ t('สรุปวันนี้ อัปเดต {time}', { time: clock(dailySummary.generated_at_th) }) }}</span>
                <span v-else>{{ t('สรุปวันนี้') }}</span>
                <!-- ตอนแสดงฉบับเดียว ป้ายข้อความสำรองอยู่แถวหัวการ์ด ตอนแสดงสองฉบับอยู่ใต้ค่าเฉลี่ยของแต่ละฉบับ -->
                <span v-if="!localSummaryShown && dailySummary.used_fallback" class="summary-tag">{{ t('ข้อความสำรอง') }}</span>
              </div>
              <!-- ระหว่างรอ backend สร้างสรุปครั้งแรกของวัน การ์ดย่อเหลือแถวหัว แล้วกางออกเมื่อข้อความมา การ์ดอื่นไม่ต้องรอ -->
              <span v-if="summaryLoading" class="summary-writing" role="status">
                {{ t('กำลังเขียน') }}<span class="writing-dots" aria-hidden="true"><span></span><span></span><span></span></span>
              </span>
              <div v-else-if="localSummaryShown" class="summary-switch" role="group" :aria-label="t('แหล่งที่สร้างสรุป')">
                <button
                  v-for="s in SUMMARY_SOURCES"
                  :key="s.id"
                  type="button"
                  :aria-pressed="summarySource === s.id"
                  @click="setSummarySource(s.id)"
                >{{ s.label }}</button>
              </div>
            </div>
            <div v-if="!summaryLoading" :class="{ 'summary-reveal': summaryRevealed }">
            <div class="summary-value">
              {{ dailyAvgDisplay }}<span class="summary-unit"> {{ t('µg/m³ ค่าเฉลี่ยพยากรณ์ 24 ชม.') }}</span>
            </div>
            <!-- ข้อความของแหล่งที่เลือก ใต้ค่าเฉลี่ยบอกเวลาสร้าง และป้ายถ้าเป็นข้อความสำรอง -->
            <template v-if="localSummaryShown">
              <div v-if="summarySource === 'gemini'" class="summary-source">
                <div class="summary-source-label">
                  <span v-if="dailySummary.generated_at_th">{{ t('อัปเดต {time}', { time: clock(dailySummary.generated_at_th) }) }}</span>
                  <span v-if="dailySummary.used_fallback" class="summary-tag">{{ t('ข้อความสำรอง') }}</span>
                </div>
                <p class="summary-text">{{ dailyTextDisplay }}</p>
              </div>
              <div v-else class="summary-source">
                <div class="summary-source-label">
                  <span>{{ t('ประมวลผลบนเครื่อง') }}</span>
                  <span v-if="dailySummaryLocal.generated_at_th">{{ t('อัปเดต {time}', { time: clock(dailySummaryLocal.generated_at_th) }) }}</span>
                  <span v-if="dailySummaryLocal.used_fallback" class="summary-tag">{{ t('ข้อความสำรอง') }}</span>
                </div>
                <p class="summary-text">{{ dailySummaryLocal.generated_at_th ? dailySummaryLocal.explanation : t('กำลังเตรียมข้อมูลสำหรับวันนี้') }}</p>
              </div>
            </template>
            <p v-else class="summary-text">{{ dailyTextDisplay }}</p>
            <!-- สรุปรายวันสร้างเป็นภาษาไทยอย่างเดียว การแปลภาษามีแค่ส่วน UI -->
            <p v-if="isEn()" class="disclaimer-text">Daily summary is available in Thai only.</p>
            <!-- ข้อความเตือนทางการแพทย์ แยกจากเนื้อหาสรุปด้วยเส้นคั่นกับไอคอน ให้อ่านออกชัดว่าเป็นหมายเหตุ
                 แต่ไม่จางจนมองข้าม และไม่เด่นแข่งกับข้อความสรุป -->
            <p class="medical-disclaimer">
              <Info :size="15" :stroke-width="2" aria-hidden="true" />
              <span>{{ t('คำแนะนำนี้เป็นข้อมูลประกอบการวางแผนกิจกรรม ไม่ใช่คำวินิจฉัยหรือคำแนะนำทางการแพทย์ ผู้มีโรคประจำตัวควรปฏิบัติตามคำแนะนำของบุคลากรทางการแพทย์') }}</span>
            </p>
            </div>
          </section>
        </div>

          <!-- พยากรณ์อากาศรายชั่วโมง: การ์ดกับกราฟเส้น เลื่อนดูได้ทั้งย้อนหลัง 24 ชม. และล่วงหน้า 24 ชม. -->
          <section class="card chart-card">
            <div class="card-head chart-head">
              <h2>{{ t('พยากรณ์รายชั่วโมง') }}</h2>
              <!-- ช่วงที่ฝุ่นต่ำที่สุดใน 24 ชม. ข้างหน้า อยู่ในแถวหัวการ์ดชิดขวา
                   แตะแล้วเลื่อนแถบไปที่ชั่วโมงนั้น จอแคบตกลงไปบรรทัดใต้หัวข้อ -->
              <!-- ปุ่ม ⓘ หน้าป้าย บอกเงื่อนไข 06:00-20:00 (ช่องกลางคืนข้างๆ อาจต่ำกว่าแต่ไม่ได้ถูกนับ)
                   คอม: ชี้เมาส์หรือโฟกัสด้วยคีย์บอร์ด มือถือ: แตะเปิด/ปิด แตะที่อื่นแล้วปิด (blur) -->
              <span v-if="lowestIdx >= 0" class="lowest-chip-wrap">
                <button
                  type="button"
                  class="lowest-info-btn"
                  :aria-label="t('เฉพาะช่วง 06:00–20:00 น.')"
                  :aria-expanded="lowestInfoOpen"
                  aria-describedby="lowest-chip-tip"
                  @click="lowestInfoOpen = !lowestInfoOpen"
                  @blur="lowestInfoOpen = false"
                >
                  <Info :size="16" :stroke-width="2" aria-hidden="true" />
                </button>
                <button
                  type="button"
                  class="lowest-chip"
                  :aria-label="t('ฝุ่นต่ำสุด {time} ค่า {pm} µg/m³', { time: (lowestIsTomorrow ? t('พรุ่งนี้') + ' ' : '') + clock(topBestTime.display_time), pm: topBestTime.pm25 })"
                  @click="jumpToLowest"
                >
                  <span class="lowest-chip-dot"></span>
                  <span class="lowest-chip-label">{{ t('ฝุ่นต่ำสุด') }}</span>
                  <span class="lowest-chip-value"><span v-if="lowestIsTomorrow" class="lowest-chip-day">{{ t('พรุ่งนี้') }}</span>{{ clock(topBestTime.display_time) }}</span>
                  <ChevronRight :size="16" :stroke-width="2.2" aria-hidden="true" />
                </button>
                <span id="lowest-chip-tip" role="tooltip" class="lowest-chip-tip" :class="{ open: lowestInfoOpen }">{{ t('เฉพาะช่วง 06:00–20:00 น.') }}</span>
              </span>
            </div>
            <div class="weather-scroll" ref="weatherScrollEl">
              <div class="weather-inner" :style="{ width: (hourlyTimeline.length * WEATHER_POINT_GAP + 32) + 'px' }">
                <div class="hour-cards" role="group" :aria-label="t('สภาพอากาศรายชั่วโมง อดีตและพยากรณ์')">
                  <button
                    v-for="(point, i) in hourlyTimeline"
                    :key="point.time + '-' + i"
                    type="button"
                    class="hour-card"
                    :class="{
                      selected: selectedIdx === i,
                      'hour-card-now': point.is_now,
                      'hour-card-past': !point.is_forecast && !point.is_now,
                      'hour-card-gap': point.is_gap_fill,
                    }"
                    :aria-pressed="selectedIdx === i"
                    :aria-label="`${point.is_now ? t('ตอนนี้') : clock(point.time)} ${point.is_gap_fill ? t('(ประมาณการ ข้อมูลจริงยังไม่มา)') + ' ' : (!point.is_forecast && !point.is_now ? t('(ข้อมูลย้อนหลัง)') + ' ' : '')}PM2.5 ${point.pm25 ?? '-'}`"
                    @click="selectedIdx = selectedIdx === i ? null : i"
                  >
                    <span class="hour-card-time">{{ point.is_now ? t("ตอนนี้") : point.time }}</span>
                    <component
                      :is="weatherIconFor(point.weather_code)"
                      :size="20"
                      :stroke-width="1.8"
                      class="hour-card-icon"
                      :class="weatherMotionClass(point)"
                      :style="{ animationDelay: `${-(i % 5) * 0.7}s` }"
                    />
                    <span class="hour-card-pm25">{{ point.pm25 ?? "-" }}</span>
                    <span v-if="i === lowestIdx" class="hour-card-lowest-tag">{{ t('ต่ำสุด') }}</span>
                    <span v-if="riskIdxSet.has(i)" class="hour-card-risk-tag">{{ t('เสี่ยง') }}</span>
                    <span v-if="i === tomorrowStartIdx" class="hour-card-day-tag">{{ t('พรุ่งนี้') }}</span>
                  </button>
                </div>
                <svg
                  ref="chartEl"
                  class="weather-chart-svg"
                  @pointermove="onChartMouseMove"
                  @mouseleave="stopScrub"
                  @touchstart.passive="onChartTouchStart"
                  @touchmove="onChartTouchMove"
                  @touchend="stopScrub"
                  @touchcancel="stopScrub"
                  @click="onChartClick"
                ></svg>
                <div v-if="scrubBubble" class="scrub-bubble" :class="{ flip: scrubBubble.flip }" :style="{ left: scrubBubble.left + 'px' }" aria-hidden="true">
                  <span class="scrub-time">{{ scrubBubble.time }}<span v-if="scrubBubble.kind" class="scrub-kind">{{ scrubBubble.kind }}</span></span>
                  <span class="scrub-value"><span class="scrub-dot" :style="{ background: scrubBubble.levelColor }"></span>{{ scrubBubble.pm25 }}<span class="scrub-unit">µg/m³</span></span>
                  <span class="scrub-meta">{{ scrubBubble.level }}<template v-if="scrubBubble.temp != null">, {{ scrubBubble.temp }}°C</template></span>
                </div>
              </div>
            </div>
            <div class="chart-foot">
              <div v-if="SHOW_CHART_LEGEND" class="weather-legend">
                <span><span class="dot" style="background: var(--w-pm25)"></span>PM2.5</span>
                <span><span class="thr-swatch"></span>{{ t('เกณฑ์ 37.5 µg/m³') }}</span>
              </div>
              <span class="scroll-hint">{{ t('ข้อมูลย้อนหลัง ← ตอนนี้ → พยากรณ์') }}</span>
            </div>
            <p v-if="SHOW_CHART_LEGEND" class="chart-caption">
              {{ t('พื้นที่แรเงาคือช่วงเวลาที่ผ่านไปแล้ว (ค่าจริง ไม่ใช่พยากรณ์) เส้นประตั้งตรงกลางคือเวลาปัจจุบัน ("ตอนนี้") และจุดที่ใหญ่กว่าจุดอื่นคือชั่วโมงที่กำลังดูอยู่') }}
            </p>
            <div class="bar-detail" aria-live="polite">
              <template v-if="selectedPoint">
                <div class="bar-detail-time">
                  {{ selectedPoint.is_now ? `${t("ตอนนี้")} (${clock(String(selectedPoint.hour_thai).padStart(2, "0") + ":00")})` : clock(selectedPoint.time) }}
                  <span v-if="!selectedPoint.is_forecast && !selectedPoint.is_now" class="hist-tag">{{ t('ข้อมูลย้อนหลัง') }}</span>
                  <span v-else-if="selectedPoint.is_gap_fill" class="hist-tag">{{ t('ประมาณการ (ข้อมูลจริงยังไม่มา)') }}</span>
                </div>
                <div class="bar-detail-main">
                  <span class="bar-detail-value">{{ selectedPoint.pm25 ?? "-" }}</span>
                  <span class="best-unit">µg/m³</span>
                </div>
                <div v-if="selectedPoint.is_forecast && !selectedPoint.is_gap_fill && selectedPoint.pm25_lo != null" class="bar-detail-meta">
                  {{ t('คาดว่าค่าฝุ่น PM2.5 จะอยู่ระหว่าง {lo}–{hi} µg/m³', { lo: selectedPoint.pm25_lo, hi: selectedPoint.pm25_hi }) }}
                </div>
                <div v-if="trendInfo" class="trend-row" :class="`trend-${trendInfo.kind}`">
                  <component
                    v-if="trendInfo.kind !== 'flat'"
                    :is="trendInfo.kind === 'up' ? TrendingUp : TrendingDown"
                    :size="16" :stroke-width="2.5"
                  />
                  <span>
                    {{ trendInfo.label }}
                    <template v-if="trendInfo.kind !== 'flat'">{{ t('({diff} µg/m³ จากตอนนี้)', { diff: (trendInfo.diff > 0 ? "+" : "") + trendInfo.diff.toFixed(1) }) }}</template>
                  </span>
                </div>
                <div
                  v-if="selectedPoint.is_forecast && !selectedPoint.is_gap_fill"
                  class="shap-block"
                  :class="{ 'shap-open': shapPanelOpen }"
                >
                  <button
                    type="button"
                    class="shap-toggle shap-reveal-btn"
                    :aria-expanded="shapPanelOpen"
                    aria-controls="shap-panel"
                    @click="shapPanelOpen = !shapPanelOpen"
                  >
                    <ChevronDown :size="14" :stroke-width="2.5" :class="{ 'shap-reveal-icon-open': shapPanelOpen }" />
                    {{ shapPanelOpen ? t("ซ่อนปัจจัยที่มีผล") : t("ดูปัจจัยที่มีผลต่อค่าพยากรณ์นี้") }}
                  </button>
                  <!-- แผงอยู่ใน DOM ตลอดเพื่อให้กาง/หุบแบบเลื่อนนุ่มได้ ตอนหุบใช้ inert กันโฟกัสและโปรแกรมอ่านหน้าจอ -->
                  <div id="shap-panel" class="shap-panel" :inert="shapPanelOpen ? null : true">
                    <div class="shap-panel-inner">
                      <div v-if="shapLoading" class="shap-loading">{{ t('กำลังวิเคราะห์ปัจจัย...') }}</div>
                      <div v-else-if="shapResult?.model_used === 'naive_fallback'" class="shap-loading">
                        {{ t('ชั่วโมงนี้ใช้ค่าคงที่ล่าสุดแทนการพยากรณ์ จึงไม่มีปัจจัยให้วิเคราะห์') }}
                      </div>
                      <template v-else-if="shapResult?.factors?.length">
                        <div class="shap-label">{{ t('ปัจจัยที่มีอิทธิพลต่อค่าพยากรณ์นี้มากที่สุด') }}</div>
                        <ul class="shap-list">
                          <li
                            v-for="(f, i) in shapFactorsShown"
                            :key="f.feature"
                            class="shap-item"
                            :class="f.direction === 'up' ? 'shap-dir-up' : 'shap-dir-down'"
                            :style="{ '--i': i }"
                          >
                            <span class="shap-badge" aria-hidden="true">
                              <component :is="f.icon" :size="17" :stroke-width="2" />
                              <span class="shap-badge-dir">
                                <component :is="f.direction === 'up' ? ArrowUp : ArrowDown" :size="10" :stroke-width="3" />
                              </span>
                            </span>
                            <span class="shap-item-name">{{ f.narrative_th }}</span>
                            <span class="shap-item-side">
                              <span
                                class="shap-pips"
                                role="img"
                                :aria-label="`${f.direction === 'up' ? t('ดันค่าฝุ่นขึ้น') : t('ช่วยให้ค่าฝุ่นลดลง')} ${t(SHAP_STRENGTH_LABEL[f.strength])}`"
                              >
                                <i v-for="k in 3" :key="k" :class="{ on: k <= f.strength }"></i>
                              </span>
                              <span class="shap-item-val">{{ f.shap_value > 0 ? "+" : "" }}{{ f.shap_value.toFixed(2) }} µg/m³</span>
                            </span>
                          </li>
                        </ul>
                        <button
                          v-if="shapResult.factors.length > SHAP_LIST_COLLAPSED_N"
                          type="button"
                          class="shap-toggle"
                          @click="shapExpanded = !shapExpanded"
                        >
                          {{ shapExpanded ? t("แสดงน้อยลง") : t("ดูเพิ่มเติม ({n})", { n: shapResult.factors.length - SHAP_LIST_COLLAPSED_N }) }}
                        </button>
                      </template>
                    </div>
                  </div>
                </div>
              </template>
              <div v-else class="bar-detail-empty">{{ t('แตะชั่วโมงที่ต้องการ เพื่อดูรายละเอียด') }}</div>
            </div>
          </section>

          <!-- ความเสี่ยงตามกิจกรรมของคุณ -->
          <section v-if="SHOW_EXTRA_CARDS" class="card activity-card">
            <h2>{{ t('ความเสี่ยงจากฝุ่นตามกิจกรรม') }}</h2>
            <p class="card-caption">{{ t('เลือกความหนักของกิจกรรมกลางแจ้งที่วางแผนจะทำ') }}</p>
            <div class="segmented" role="group" :aria-label="t('ความหนักของกิจกรรม')">
              <button
                v-for="level in ACTIVITY_LEVELS"
                :key="level"
                type="button"
                class="segmented-btn"
                :class="{ active: riskScoreState.activity === level }"
                :aria-pressed="riskScoreState.activity === level"
                @click="pickActivity(level)"
              >
                <component
                  :is="activityIconFor(level)"
                  :size="20"
                  :stroke-width="2"
                  aria-hidden="true"
                  :class="{ 'activity-icon-pop': activityIconPop === level }"
                  @animationend="activityIconPop = null"
                />
                <span class="segmented-label">{{ t(level) }}</span>
                <span class="segmented-examples">
                  <span v-for="ex in ACTIVITY_EXAMPLES[level]" :key="ex">● {{ t(ex) }}</span>
                </span>
              </button>
            </div>
            <div
              class="risk-dial"
              role="img"
              :aria-label="`${t(currentRiskScore.level) || '-'} ${t('{score} จาก 100 คะแนน', { score: currentRiskScore.score ?? '-' })}`"
            >
              <svg viewBox="0 0 300 166" aria-hidden="true">
                <path
                  v-for="(a, i) in DIAL_ARCS"
                  :key="a.key"
                  :d="a.d"
                  class="risk-dial-arc"
                  :class="{ active: i === riskLevelIndex }"
                  :stroke="`var(${a.cssVar})`"
                />
                <g class="risk-dial-needle" :style="{ transform: `rotate(${dialAngle}deg)` }">
                  <path d="M150 150 L146 60 L150 44 L154 60 Z" />
                  <circle cx="150" cy="150" r="10" />
                </g>
              </svg>
              <div class="risk-dial-ends"><span>{{ t('ปลอดภัย') }}</span><span>{{ t('เสี่ยงสูง') }}</span></div>
              <div class="risk-dial-score">{{ currentRiskScore.score == null ? "-" : shownRiskScore }}</div>
              <div class="risk-dial-sub">{{ t('จาก 100 คะแนน') }}</div>
              <div class="risk-dial-level" :class="statusClass(currentRiskScore.level)">{{ t(currentRiskScore.level) || "-" }}</div>
            </div>
            <p class="risk-advice risk-advice-center">{{ currentRiskAdvice }}</p>
            <template v-if="noSafeActivityTime">
              <div class="risk-sublabel">{{ t('ช่วงเวลาที่เหมาะกับกิจกรรมนี้มากที่สุด') }}</div>
              <p class="risk-advice no-safe-time">
                {{ t('ไม่แนะนำให้ทำกิจกรรมนี้กลางแจ้งในช่วง 24 ชั่วโมงข้างหน้า ลองเลือกกิจกรรมที่เบากว่า หรือทำในอาคารแทน') }}
              </p>
            </template>
            <template v-else-if="bestActivityTimes.length">
              <div class="risk-sublabel">
                {{ bestActivityStillRisky ? t('ช่วงเวลาที่เสี่ยงน้อยที่สุดสำหรับกิจกรรมนี้') : t('ช่วงเวลาที่เหมาะกับกิจกรรมนี้มากที่สุด') }}
              </div>
              <ol class="best-list">
                <li v-for="point in bestActivityTimes" :key="point.display_time" class="best-row">
                  <span class="best-dot" :class="statusClass(point.riskLevel)"></span>
                  <span class="best-time">{{ clock(point.display_time) }}</span>
                </li>
              </ol>
            </template>
          </section>
      </div>
      </Transition>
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
.forecast-page {
  /* สีหลัก (ground/card/ink/muted/line/track/accent/warn/info) มาจาก :root ใน assets/main.css
     ตรงนี้มีแค่สีที่หน้านี้ใช้เอง (สีระดับฝุ่น โมเดล การ์ดหลัก) */
  --chip-bg: rgba(255, 255, 255, 0.72);

  --excellent: #3b82f6;
  --good: #22c55e;
  --moderate: #eab308;
  --unhealthy: #f97316;
  --bad: #ef4444;

  /* สีในกราฟรายชั่วโมง: w-pm25 คือเส้นกราฟ, w-icon คือสีไอคอนอากาศบนการ์ด */
  --w-icon: #3b82f6;
  --w-pm25: #f97316;
  /* สีเขียวของ "ฝุ่นต่ำสุด" ใช้ชุดเดียวทั้งป้ายหัวการ์ด ป้ายใต้ช่อง และจุดบนกราฟ
     เข้มพอให้อ่านเป็นตัวหนังสือบนพื้นขาวได้ (--good สว่างจนแสบตา) */
  --lowest: #15803d;

  --hero-bg: #faefc1;
  --hero-ink: #4f3b00;

  min-height: 100vh;
  background: var(--ground);
  color: var(--ink);
  padding: var(--app-top-offset) 16px calc(var(--app-bottom-offset) + 24px);
}

  :root[data-theme="dark"] .forecast-page {
    --chip-bg: rgba(255, 255, 255, 0.09);
    --lowest: #4ade80;
  }



.forecast-page.aqi-excellent { --hero-bg: #e3edfd; --hero-ink: #1e3a8a; }
.forecast-page.aqi-good      { --hero-bg: #dff4e6; --hero-ink: #14532d; }
.forecast-page.aqi-moderate  { --hero-bg: #faefc1; --hero-ink: #4f3b00; }
.forecast-page.aqi-unhealthy { --hero-bg: #fce4ce; --hero-ink: #6e2a00; }
.forecast-page.aqi-bad       { --hero-bg: #fadada; --hero-ink: #7f1d1d; }

  :root[data-theme="dark"] .forecast-page.aqi-excellent { --hero-bg: #14233f; --hero-ink: #c3d8ff; }
  :root[data-theme="dark"] .forecast-page.aqi-good { --hero-bg: #12291b; --hero-ink: #bdebcb; }
  :root[data-theme="dark"] .forecast-page.aqi-moderate { --hero-bg: #2b2410; --hero-ink: #f5de8a; }
  :root[data-theme="dark"] .forecast-page.aqi-unhealthy { --hero-bg: #33200f; --hero-ink: #ffc999; }
  :root[data-theme="dark"] .forecast-page.aqi-bad { --hero-bg: #351516; --hero-ink: #ffb8b8; }


.wrap { max-width: 1080px; margin: 0 auto; }

.top-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 16px;
}
.page-title { color: var(--muted); font-weight: 600; font-size: 0.95rem; }

@media (max-width: 720px) { .page-title { display: none; } }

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

.stack { display: flex; flex-direction: column; gap: 16px; }
.layout { display: flex; flex-direction: column; gap: 16px; }
.banners, .notes-col { display: flex; flex-direction: column; gap: 16px; min-width: 0; }
/* มือถือ: .wrap ไม่ใช่ grid ระยะห่างก่อนแผนที่จึงใช้ margin (บน PC ใช้ gap ของ grid) */
.banners { margin-bottom: 16px; }

/* PC: แถวบนเป็นคำเตือน แถวถัดมาค่าฝุ่นตอนนี้ (ซ้าย) คู่แผนที่ (ขวา) แล้วพยากรณ์รายชั่วโมงเต็มแถว
   แถวล่างคำแนะนำกับสรุปวันนี้ (ซ้าย) คู่ความเสี่ยงตามกิจกรรม (ขวา) มือถือยังเรียงเป็นคอลัมน์เดียวตามลำดับใน template
   แผนที่ต้องอยู่นอก .layout เพราะ Leaflet สร้างครั้งเดียวตอน mount ส่วน .layout ถูกสร้างใหม่ทุกครั้งที่โหลดพยากรณ์
   จึงให้ .wrap เป็น grid และ .layout ใช้ subgrid แถว/คอลัมน์เดียวกัน แผนที่จะได้วางข้างการ์ดค่าฝุ่นได้
   ถ้าไม่มี banner ทุกอย่างเลื่อนขึ้นหนึ่งแถว ไม่เหลือแถวว่างกับระยะ gap ส่วนเกิน */
@media (min-width: 960px) {
  .wrap { display: grid; grid-template-columns: minmax(0, 5fr) minmax(0, 7fr); gap: 20px; align-items: start; }
  .top-row { grid-column: 1 / -1; margin-bottom: 0; }
  /* .wrap > นำหน้าเพื่อให้ชนะกฎ .map-overview-card เดิมท้ายไฟล์ ที่ใส่ margin-bottom ไว้สำหรับมือถือ
     ไม่งั้นการ์ดแผนที่จะสั้นกว่าการ์ดค่าฝุ่นเท่ากับ margin นั้น */
  .wrap > .map-overview-card {
    grid-column: 2; grid-row: 2; align-self: stretch; margin-bottom: 0;
    display: flex; flex-direction: column;
  }
  .map-overview-card .map-card-inner { flex: 1; min-height: 300px; }
  .map-overview-card .leaflet-container-el { position: absolute; inset: 0; height: auto; }
  .layout {
    grid-column: 1 / -1; grid-row: 2 / span 3;
    display: grid; grid-template-columns: subgrid; grid-template-rows: subgrid; gap: 20px; align-items: start;
  }
  .hero { grid-column: 1; grid-row: 1; align-self: stretch; }
  .chart-card { grid-column: 1 / -1; grid-row: 2; }
  .notes-col { grid-column: 1; grid-row: 3; }
  .activity-card { grid-column: 2; grid-row: 3; }
  /* มี banner: banner เต็มแถวที่ 2 การ์ดค่าฝุ่น แผนที่ และที่เหลือเลื่อนลงหนึ่งแถว */
  .wrap > .banners { grid-column: 1 / -1; grid-row: 2; margin-bottom: 0; }
  .wrap:has(> .banners) > .layout { grid-row: 3 / span 3; }
  .wrap:has(> .banners) > .map-overview-card { grid-row: 3; }
  /* ตอนโหลดหรือโหลดไม่สำเร็จ ให้อยู่คอลัมน์ซ้าย แผนที่อยู่แถวบนสุดทางขวา */
  .wrap > .stack, .wrap > .error-box { grid-column: 1; grid-row: 2 / span 4; }
  .wrap:has(> .stack) .map-overview-card,
  .wrap:has(> .error-box) .map-overview-card { align-self: start; }
}

/* banners */
.banner {
  display: flex;
  gap: 12px;
  padding: 14px 16px;
  border-radius: 16px;
  border: 1px solid;
  line-height: 1.55;
}
.banner > svg { flex-shrink: 0; margin-top: 1px; }
.banner-warn { background: var(--warn-bg); border-color: var(--warn-line); color: var(--warn-ink); }
.banner-info { background: var(--info-bg); border-color: var(--info-line); color: var(--info-ink); }
.banner-good { background: var(--success-bg); border-color: color-mix(in srgb, var(--success-ink) 35%, transparent); color: var(--success-ink); }
.banner-title { font-weight: 600; font-size: 0.95rem; line-height: 1.4; }
.banner-text { font-size: 0.9rem; }
.banner-note { margin-top: 4px; font-size: 0.78rem; opacity: 0.8; }
/* แบนเนอร์เตือนฝุ่นตอนขึ้นมา: เลื่อนลงจากด้านบนพร้อมจางเข้า แล้วไอคอนสั่นสั้นๆ ครั้งเดียวให้สะดุดตา
   หน่วงไว้ให้การ์ดทั้งหน้าจางเข้าเสร็จก่อน (.fade-enter-active) ไม่งั้นสองแอนิเมชันซ้อนกันจนมองไม่ออก */
.risk-banner-full { animation: risk-banner-in 0.5s cubic-bezier(0.2, 0.8, 0.2, 1) 0.15s both; }
.risk-banner-icon { transform-origin: 50% 80%; animation: risk-icon-shake 0.6s ease-in-out 0.6s both; }
@keyframes risk-banner-in {
  from { opacity: 0; transform: translateY(-12px) scale(0.98); }
  to { opacity: 1; transform: none; }
}
@keyframes risk-icon-shake {
  0%, 100% { transform: rotate(0); }
  20% { transform: rotate(-14deg); }
  40% { transform: rotate(12deg); }
  60% { transform: rotate(-8deg); }
  80% { transform: rotate(4deg); }
}
@media (prefers-reduced-motion: reduce) {
  .risk-banner-full, .risk-banner-icon { animation: none; }
}
/* แบนเนอร์เตือนฝุ่นแบบหด (riskBannerCompact): แถบบรรทัดเดียว แตะแล้วกางรายละเอียดเดิมทั้งหมด */
.risk-compact {
  border-radius: 14px; border: 1px solid var(--warn-line); background: var(--warn-bg); color: var(--warn-ink);
  animation: risk-compact-in 0.3s ease;
}
@keyframes risk-compact-in { from { opacity: 0; transform: translateY(-4px); } to { opacity: 1; transform: none; } }
.risk-strip {
  display: flex; align-items: center; gap: 8px; width: 100%; min-height: 44px; padding: 8px 14px;
  border: 0; background: transparent; color: inherit; font: inherit; font-size: 0.9rem; font-weight: 600;
  text-align: left; cursor: pointer; border-radius: 14px;
}
.risk-strip:focus-visible { outline: 2px solid var(--accent); outline-offset: -2px; }
.risk-strip-text { flex: 1; min-width: 0; }
.risk-strip-chev { flex-shrink: 0; transition: transform 0.25s ease; }
.risk-strip[aria-expanded="true"] .risk-strip-chev { transform: rotate(180deg); }
.risk-more { display: grid; grid-template-rows: 0fr; transition: grid-template-rows 0.3s ease; }
.risk-more > div { min-height: 0; overflow: hidden; }
.risk-more.open { grid-template-rows: 1fr; }
.risk-more-in { padding: 0 14px 12px 40px; line-height: 1.55; }
@media (prefers-reduced-motion: reduce) {
  .risk-compact { animation: none; }
  .risk-strip-chev, .risk-more { transition: none; }
}
.dq-banner { align-items: flex-start; }
.dq-body { display: flex; flex-direction: column; gap: 8px; min-width: 0; }
.dq-toggle {
  display: flex;
  align-items: center;
  gap: 4px;
  width: fit-content;
  padding: 2px 0;
  border: 0;
  background: transparent;
  color: inherit;
  font-family: inherit;
  font-size: 0.82rem;
  font-weight: 600;
  text-decoration: underline;
  text-underline-offset: 2px;
  cursor: pointer;
}
.dq-toggle:focus-visible { outline: 2px solid currentColor; outline-offset: 2px; border-radius: 4px; }
.dq-toggle :deep(svg) { transition: transform 0.15s ease; }
.dq-toggle-icon-open { transform: rotate(180deg); }
.dq-extra-list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 8px; }
.dq-extra-item { display: flex; gap: 8px; font-size: 0.86rem; line-height: 1.5; }
.dq-extra-item > svg { flex-shrink: 0; margin-top: 1px; }

/* hero */
.hero {
  position: relative;
  overflow: hidden;
  isolation: isolate;
  background: var(--hero-bg);
  color: var(--hero-ink);
  border-radius: 32px;
  padding: 24px 22px 22px;
  display: flex;
  flex-direction: column;
  gap: 16px;
  transition: background 0.4s ease, color 0.4s ease;
}
/* เนื้อหาการ์ดอยู่เหนือจุดฝุ่น (HeroDustField z-index 0) */
.hero > :not(.dust-field) { position: relative; z-index: 1; }
.hero-head { display: flex; justify-content: space-between; align-items: center; font-size: 0.9rem; }
.hero-label { font-weight: 600; color: var(--ink); }
.hero-updated { color: var(--muted); }
.estimate-tag {
  margin-left: 8px;
  padding: 2px 10px;
  border-radius: 999px;
  background: var(--chip-bg);
  font-size: 0.75rem;
  font-weight: 600;
}
/* ค่าจริงสำหรับโปรแกรมอ่านหน้าจอ ตัวเลขที่เห็นวิ่งทีละเฟรมจึงซ่อนจากโปรแกรมอ่านหน้าจอ */
.visually-hidden {
  position: absolute !important;
  width: 1px;
  height: 1px;
  overflow: hidden;
  clip-path: inset(50%);
  white-space: nowrap;
}
.pm-value-row { display: flex; align-items: flex-end; gap: 8px; line-height: 1; }
.pm-value {
  font-family: var(--font-display);
  font-weight: 600;
  font-size: 6rem;
  letter-spacing: -0.02em;
  font-variant-numeric: tabular-nums;
}
.pm-unit { font-size: 1rem; padding-bottom: 14px; opacity: 0.85; }
.level-chip {
  display: inline-flex;
  align-items: center;
  align-self: flex-start;
  gap: 10px;
  padding: 8px 16px 8px 10px;
  border-radius: 24px;
  background: var(--chip-bg);
  color: var(--hero-ink);
}
.level-icon { flex-shrink: 0; }
.status-excellent .level-icon { color: var(--excellent); }
.status-good .level-icon { color: var(--good); }
.status-moderate .level-icon { color: var(--moderate); }
.status-unhealthy .level-icon { color: var(--unhealthy); }
.status-bad .level-icon { color: var(--bad); }
.level-text { font-size: 1.05rem; font-weight: 600; }

.scale-track { position: relative; display: flex; gap: 4px; padding: 4px 0; }
.scale-seg { flex: 1; height: 8px; border-radius: 4px; opacity: 0.35; }
.scale-seg-active { opacity: 1; }
.scale-marker {
  position: absolute;
  top: 0;
  width: 16px;
  height: 16px;
  margin-left: -8px;
  border-radius: 50%;
  background: var(--card);
  border: 3px solid var(--hero-ink);
}
.scale-ends { display: flex; justify-content: space-between; font-size: 0.75rem; color: var(--muted); margin-top: 4px; }


.stat-tiles { display: flex; gap: 8px; padding-top: 4px; }
.stat-tile {
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 12px;
  border-radius: 16px;
  background: var(--chip-bg);
  color: var(--ink);
}
.stat-tile-value { font-size: 1.1rem; font-weight: 600; color: var(--ink); font-variant-numeric: tabular-nums; }
.tile-icon { display: block; }
.tile-fill { transition: y 0.6s ease, height 0.6s ease; }
/* เส้นลมเป็นขีดที่ไหลไปทางขวา ความเร็วจาก --wind-dur (windFlowStyle) ลมนิ่งไม่ไหล */
.wind-line { stroke-dasharray: 14 6; animation: wind-flow var(--wind-dur, 2s) linear infinite; }
.wind-line-2 { animation-delay: -0.4s; }
.wind-line-3 { animation-delay: -0.8s; }
.wind-icon.still .wind-line { animation: none; }
@keyframes wind-flow { to { stroke-dashoffset: -40; } }
.stat-tile-label { font-size: 0.75rem; color: var(--muted); }

/* การ์ดทั่วไป */
.card {
  background: var(--card);
  border: 1px solid var(--line);
  border-radius: 24px;
  padding: 20px;
}
.card h2 { margin: 0; font-size: 1.05rem; font-weight: 600; }
.card-head { display: flex; justify-content: space-between; align-items: baseline; gap: 8px; padding-bottom: 8px; }
.card-head-sub { font-size: 0.8rem; color: var(--muted); }
.card-caption { margin: 4px 0 12px; font-size: 0.85rem; color: var(--muted); line-height: 1.5; }
.dot { display: inline-block; width: 10px; height: 10px; border-radius: 50%; margin-right: 6px; flex-shrink: 0; }

/* รายการอันดับ (ช่วงที่ควรออก / เหมาะกับกิจกรรม) */
.best-list { list-style: none; margin: 0; padding: 0; }
.best-row {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 12px 0;
  border-top: 1px solid var(--line);
}
.best-dot { width: 10px; height: 10px; border-radius: 50%; flex-shrink: 0; }
.best-dot.status-excellent { background: var(--excellent); }
.best-dot.status-good { background: var(--good); }
.best-dot.status-moderate { background: var(--moderate); }
.best-dot.status-unhealthy { background: var(--unhealthy); }
.best-dot.status-bad { background: var(--bad); }
.best-time { flex: 1; font-size: 1.05rem; font-weight: 600; }
.best-pm { display: inline-flex; align-items: center; font-size: 0.95rem; }
.best-unit { color: var(--muted); font-size: 0.8rem; margin-left: 4px; }

/* กราฟพยากรณ์อากาศ (การ์ด + เส้น) */
.chart-head { padding-bottom: 12px; }
.chart-card { padding-left: 0; padding-right: 0; }
.chart-card .card-head, .chart-card .chart-foot, .chart-card .chart-caption, .chart-card .bar-detail { padding-left: 20px; padding-right: 20px; }

.weather-scroll {
  overflow-x: auto;
  -webkit-overflow-scrolling: touch;
  padding-bottom: 4px;
}
.weather-inner { position: relative; }

.hour-cards { display: flex; padding: 0 16px; }
.hour-card {
  flex: 0 0 64px;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 4px;
  padding: 8px 0;
  border: 0;
  border-radius: 12px;
  background: transparent;
  color: var(--ink);
  font-family: inherit;
  cursor: pointer;
}
.hour-card.selected { background: var(--track); }
.hour-card-now { font-weight: 700; }
.hour-card-past { opacity: 0.55; }
.hour-card-past.selected { opacity: 0.85; }
.hour-card-gap { opacity: 0.78; }
.hour-card-gap.selected { opacity: 0.95; }
.hour-card:focus-visible { outline: 2px solid var(--accent); outline-offset: -2px; }
.hour-card-time { font-size: 0.72rem; color: var(--muted); }
.hour-card-icon { color: var(--w-icon); }
.hour-card-pm25 { font-size: 1rem; font-weight: 600; }
/* ชั่วโมงที่ฝุ่นต่ำที่สุด: ป้าย "ต่ำสุด" ใต้ตัวเลข แบบเดียวกับป้าย "พรุ่งนี้" (ไม่มีกรอบ) */
.hour-card-lowest-tag { font-size: 0.65rem; font-weight: 700; color: var(--lowest); line-height: 1; }
.hour-card-day-tag { font-size: 0.65rem; font-weight: 700; color: var(--accent); line-height: 1; }
.hour-card-risk-tag { font-size: 0.65rem; font-weight: 700; color: var(--danger); line-height: 1; }.chart-head { flex-wrap: wrap; align-items: center; row-gap: 8px; }
.lowest-chip {
  display: inline-flex; align-items: center; gap: 6px; min-height: 36px;
  padding: 4px 8px 4px 12px; border: 0; border-radius: 18px;
  background: color-mix(in srgb, var(--lowest) 12%, transparent); color: var(--ink);
  font: inherit; font-size: 0.85rem; cursor: pointer; white-space: nowrap;
}
.lowest-chip:hover { background: color-mix(in srgb, var(--lowest) 20%, transparent); }
.lowest-chip-dot { width: 8px; height: 8px; border-radius: 50%; flex-shrink: 0; background: var(--lowest); }
.lowest-chip-label { color: var(--muted); }
.lowest-chip-value { font-weight: 700; font-variant-numeric: tabular-nums; }
/* ช่องว่างหลัง "พรุ่งนี้" ใช้ margin เพราะ Vue ตัดช่องว่างท้าย element ใน template ทิ้ง */
.lowest-chip-day { margin-right: 0.35em; }
.lowest-chip svg { color: var(--muted); }
.lowest-chip:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.lowest-chip-wrap { position: relative; display: inline-flex; align-items: center; gap: 2px; }
.lowest-info-btn {
  display: inline-flex; align-items: center; justify-content: center; width: 36px; height: 36px;
  padding: 0; border: 0; border-radius: 50%; background: transparent; color: var(--muted); cursor: pointer;
}
.lowest-info-btn:hover, .lowest-info-btn[aria-expanded="true"] { color: var(--ink); background: var(--track); }
.lowest-info-btn:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.lowest-chip-tip {
  position: absolute; left: 0; top: calc(100% + 6px); z-index: 5;
  width: max-content; white-space: nowrap; padding: 8px 11px; border-radius: 10px;
  background: var(--card); color: var(--muted); border: 1px solid var(--line); font-size: 0.8rem; line-height: 1.45;
  box-shadow: 0 4px 14px rgba(0, 0, 0, 0.08);
  opacity: 0; transform: translateY(-4px); pointer-events: none; transition: opacity 0.15s ease, transform 0.15s ease;
}
.lowest-chip-tip::before {
  content: ""; position: absolute; left: 13px; top: -5px; width: 10px; height: 10px;
  background: var(--card); border-left: 1px solid var(--line); border-top: 1px solid var(--line); transform: rotate(45deg);
}
/* ชี้เมาส์ได้จริงเท่านั้น (มือถือแตะแล้ว :hover ค้าง) หรือโฟกัสด้วยคีย์บอร์ด */
@media (hover: hover) { .lowest-info-btn:hover ~ .lowest-chip-tip { opacity: 1; transform: none; } }
.lowest-info-btn:focus-visible ~ .lowest-chip-tip, .lowest-chip-tip.open { opacity: 1; transform: none; }
@media (prefers-reduced-motion: reduce) { .lowest-chip-tip { transition: none; } }

.weather-chart-svg { display: block; margin-top: 4px; cursor: crosshair; -webkit-touch-callout: none; user-select: none; }
/* ป้ายลอยตอนลากดูค่า อยู่ในพื้นที่กราฟ ข้างเส้นตั้งของชั่วโมงที่เลือก */
.scrub-bubble {
  position: absolute; bottom: 44px; transform: translateX(10px); z-index: 2; pointer-events: none;
  display: flex; flex-direction: column; gap: 1px; padding: 7px 11px; border-radius: 12px;
  background: var(--ink); color: var(--card); box-shadow: 0 4px 14px rgba(0, 0, 0, 0.2);
  font-size: 0.75rem; line-height: 1.3; white-space: nowrap;
}
.scrub-bubble.flip { transform: translateX(calc(-100% - 10px)); }
.scrub-time { font-weight: 600; }
.scrub-kind { margin-left: 6px; opacity: 0.7; font-weight: 500; }
.scrub-value { display: flex; align-items: center; gap: 5px; font-size: 1.05rem; font-weight: 700; font-variant-numeric: tabular-nums; }
.scrub-unit { font-size: 0.7rem; font-weight: 500; opacity: 0.75; }
.scrub-dot { width: 8px; height: 8px; border-radius: 50%; }
.scrub-meta { opacity: 0.8; }
/* ไอคอนอากาศ: พระอาทิตย์หมุนช้าๆ เมฆลอยซ้ายขวา ฝนเด้งขึ้นลง */
.wx-spin { animation: wx-spin 18s linear infinite; }
.wx-drift { animation: wx-drift 4s ease-in-out infinite; }
.wx-bob { animation: wx-bob 1.6s ease-in-out infinite; }
@keyframes wx-spin { to { transform: rotate(360deg); } }
@keyframes wx-drift { 0%, 100% { transform: translateX(-1.5px); } 50% { transform: translateX(1.5px); } }
@keyframes wx-bob { 0%, 100% { transform: translateY(0); } 50% { transform: translateY(1.5px); } }
@media (prefers-reduced-motion: reduce) { .wx-spin, .wx-drift, .wx-bob { animation: none; } }
.weather-chart-svg :deep(.axis-label) { font-size: 9px; fill: var(--muted); }
.weather-chart-svg :deep(.now-line) { stroke: var(--muted); stroke-width: 1.5; stroke-dasharray: 3 3; opacity: 0.55; }
.weather-chart-svg :deep(.thr-grid-line) { stroke: var(--w-pm25); stroke-width: 1; opacity: 0.25; stroke-dasharray: 2 3; }
.weather-chart-svg :deep(.past-band) { fill: var(--track); opacity: 0.55; }
.weather-chart-svg :deep(.past-label) { font-size: 10px; font-weight: 600; fill: var(--muted); }

.chart-foot {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  padding-top: 12px;
  font-size: 0.75rem;
  color: var(--muted);
}
.weather-legend { display: flex; gap: 12px; }
.weather-legend span { display: inline-flex; align-items: center; }
.thr-swatch { width: 16px; margin-right: 6px; border-top: 1.5px dashed var(--w-pm25); }
.chart-caption { margin: 6px 0 0; font-size: 0.72rem; color: var(--muted); line-height: 1.5; }

.bar-detail {
  margin-top: 12px;
  padding-top: 12px;
  border-top: 1px solid var(--line);
  min-height: 92px;
}
.bar-detail-time { display: flex; align-items: center; gap: 8px; font-size: 0.8rem; font-weight: 600; color: var(--muted); }
.hist-tag {
  padding: 1px 8px;
  border-radius: 999px;
  background: var(--track);
  color: var(--muted);
  font-size: 0.68rem;
  font-weight: 600;
}
.bar-detail-main { display: flex; align-items: baseline; gap: 6px; margin: 2px 0 6px; }
.bar-detail-value { font-family: var(--font-display); font-weight: 600; font-size: 1.8rem; line-height: 1.1; }
.bar-detail-meta { display: flex; align-items: center; font-size: 0.85rem; color: var(--muted); line-height: 1.6; }
.bar-detail-empty { font-size: 0.9rem; color: var(--muted); padding-top: 8px; }

.trend-row { display: flex; align-items: center; gap: 6px; font-size: 0.85rem; margin: 2px 0 0; }
.trend-up { color: var(--bad); }
.trend-down { color: var(--good); }
.trend-flat { color: var(--muted); }

.shap-block { margin-top: 10px; padding-top: 10px; border-top: 1px dashed var(--line); }
.shap-loading { font-size: 0.82rem; color: var(--muted); }
.shap-label { font-size: 0.72rem; font-weight: 600; color: var(--muted); margin-bottom: 8px; }

/* กาง/หุบแบบเลื่อน: grid-template-rows 0fr -> 1fr สูงตามเนื้อหาจริงโดยไม่ต้องรู้ความสูงล่วงหน้า */
.shap-panel {
  display: grid;
  grid-template-rows: 0fr;
  transition: grid-template-rows 0.32s cubic-bezier(0.2, 0.8, 0.2, 1);
}
.shap-open .shap-panel { grid-template-rows: 1fr; }
.shap-panel-inner { overflow: hidden; min-height: 0; }
.shap-open .shap-panel-inner { padding: 10px 0 4px; }

.shap-list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 9px; }
.shap-item {
  --dir: var(--bad);
  --dir-text: var(--bad);
  display: grid;
  grid-template-columns: 34px minmax(0, 1fr) auto;
  align-items: center;
  gap: 10px;
  font-size: 0.85rem;
}
.shap-item.shap-dir-down { --dir: var(--good); --dir-text: var(--lowest); }
.shap-open .shap-item {
  animation: shap-row-in 0.34s cubic-bezier(0.2, 0.8, 0.2, 1) both;
  animation-delay: calc(var(--i, 0) * 55ms + 80ms);
}
@keyframes shap-row-in {
  from { opacity: 0; transform: translateY(6px); }
  to { opacity: 1; transform: none; }
}
.shap-badge {
  position: relative;
  width: 34px;
  height: 34px;
  border-radius: 11px;
  display: grid;
  place-items: center;
  background: color-mix(in srgb, var(--dir) 15%, var(--card));
  color: var(--dir-text);
}
.shap-badge-dir {
  position: absolute;
  right: -4px;
  bottom: -4px;
  width: 16px;
  height: 16px;
  border-radius: 50%;
  display: grid;
  place-items: center;
  background: var(--card);
  color: var(--dir-text);
  box-shadow: 0 0 0 1.5px var(--line);
}
.shap-item-name { min-width: 0; line-height: 1.4; }
.shap-item-side { display: flex; flex-direction: column; align-items: flex-end; gap: 3px; }
.shap-pips { display: flex; gap: 3px; }
.shap-pips i { width: 7px; height: 7px; border-radius: 50%; background: var(--track); }
.shap-pips i.on { background: var(--dir); }
.shap-item-val { font-size: 0.68rem; color: var(--muted); font-variant-numeric: tabular-nums; white-space: nowrap; }
@media (prefers-reduced-motion: reduce) {
  .shap-panel { transition: none; }
  .shap-open .shap-item { animation: none; }
}
.shap-toggle {
  margin-top: 8px;
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--accent);
  font-family: inherit;
  font-size: 0.78rem;
  font-weight: 600;
  cursor: pointer;
}
.shap-reveal-btn { display: flex; align-items: center; gap: 4px; margin-top: 0; }
.shap-reveal-btn :deep(svg) { transition: transform 0.2s ease; }
.shap-reveal-btn :deep(.shap-reveal-icon-open) { transform: rotate(180deg); }
.shap-toggle:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }

/* ความเสี่ยงส่วนบุคคล: ปุ่มเลือกความหนักของกิจกรรม มีไอคอน ชื่อระดับ และตัวอย่างกิจกรรม 2 อย่าง
   (ชื่อระดับอย่างเดียว "เบา/ปานกลาง/หนัก" ไม่ชัดว่าหมายถึงอะไร) */
.segmented {
  display: flex;
  gap: 8px;
  padding: 6px;
  border-radius: 18px;
  background: var(--track);
  margin-bottom: 16px;
}
.segmented-btn {
  flex: 1;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
  min-height: 44px;
  border: 0;
  border-radius: 14px;
  padding: 14px 6px 12px;
  background: transparent;
  color: var(--muted);
  font-family: inherit;
  cursor: pointer;
}
.segmented-btn.active { background: var(--ink); color: var(--card); }
.activity-icon-pop { animation: activity-icon-pop 0.45s cubic-bezier(0.34, 1.56, 0.64, 1); }
@keyframes activity-icon-pop { 40% { transform: scale(1.3) rotate(-8deg); } }
@media (prefers-reduced-motion: reduce) { .activity-icon-pop { animation: none; } }
.segmented-btn:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.segmented-label { font-size: 0.92rem; font-weight: 600; }
.segmented-examples { display: flex; flex-direction: column; gap: 3px; align-items: center; }
.segmented-examples span { font-size: 0.7rem; line-height: 1.2; white-space: nowrap; }
/* ปุ่มที่ไม่ได้เลือก: ไอคอนกับชื่อระดับใช้ var(--ink) ทั้งสองธีม เพราะ var(--muted) จาก .segmented-btn
   จางจนกลืนกับพื้น var(--track) ส่วนตัวอย่างกิจกรรมยังเป็น var(--muted) (ได้จาก .segmented-btn อยู่แล้ว) */
.segmented-btn:not(.active) .segmented-label,
.segmented-btn:not(.active) svg {
  color: var(--ink);
}
/* หน้าปัดความเสี่ยงของกิจกรรม: ช่องสีของระดับปัจจุบันเข้ม ช่องอื่นจาง เข็มหมุนแบบเด้ง (cubic-bezier เกิน 1)
   คะแนน 0/20/40/60/80/100 ตรงกับขอบ PM25_LEVELS ทั้ง 5 ช่วงพอดี (ดู riskLevelIndex) แต่ละช่องจึงกว้าง 36 องศาเท่ากัน */
.risk-dial { position: relative; display: flex; flex-direction: column; align-items: center; margin-top: 8px; }
.risk-dial svg { width: min(100%, 280px); height: auto; overflow: visible; }
.risk-dial-arc { fill: none; stroke-width: 22; opacity: 0.35; transition: opacity 0.4s ease; }
.risk-dial-arc.active { opacity: 1; }
.risk-dial-needle {
  fill: var(--ink);
  transform-origin: 150px 150px;
  transition: transform 0.9s cubic-bezier(0.34, 1.45, 0.64, 1);
}
.risk-dial-ends {
  display: flex; justify-content: space-between; width: min(100%, 280px);
  margin-top: 2px; font-size: 0.72rem; color: var(--muted);
}
.risk-dial-score { margin-top: 2px; font-family: var(--font-display); font-weight: 600; font-size: 2.1rem; line-height: 1; font-variant-numeric: tabular-nums; }
.risk-dial-sub { font-size: 0.75rem; color: var(--muted); }
.risk-dial-level { margin-top: 4px; font-size: 0.95rem; font-weight: 700; }
.risk-dial-level.status-excellent { color: var(--excellent); }
.risk-dial-level.status-good { color: var(--lowest); }
.risk-dial-level.status-moderate { color: #a16207; }
.risk-dial-level.status-unhealthy { color: #c2410c; }
.risk-dial-level.status-bad { color: var(--danger); }
:root[data-theme="dark"] .risk-dial-level.status-moderate { color: var(--moderate); }
:root[data-theme="dark"] .risk-dial-level.status-unhealthy { color: var(--unhealthy); }
.risk-advice-center { text-align: center; }
@media (prefers-reduced-motion: reduce) {
  .risk-dial-needle, .risk-dial-arc { transition: none; }
}
.risk-advice { margin: 12px 0 0; font-size: 0.92rem; line-height: 1.55; color: var(--muted); }
.disclaimer-text { margin: 8px 0 0; font-size: 0.78rem; line-height: 1.5; color: var(--muted); opacity: 0.85; }
/* หมายเหตุทางการแพทย์: เล็กกว่าข้อความสรุป สีเทาแต่ไม่ลด opacity (ต่างจาก .disclaimer-text ที่จางกว่า)
   มีเส้นคั่นด้านบนกับไอคอน ให้แยกจากเนื้อหาสรุปโดยไม่ต้องใช้ตัวใหญ่หรือตัวหนา */
.medical-disclaimer {
  display: flex; gap: 6px; align-items: flex-start;
  margin: 12px 0 0; padding-top: 10px; border-top: 1px solid var(--line);
  font-size: 0.82rem; line-height: 1.55; color: var(--muted);
}
.medical-disclaimer svg { flex-shrink: 0; margin-top: 3px; }
.risk-sublabel { margin: 16px 0 4px; font-size: 0.8rem; font-weight: 600; color: var(--muted); }
.risk-advice.no-safe-time { margin-top: 6px; color: var(--ink); font-weight: 600; }

/* สรุปวันนี้ */
.summary-eyebrow { display: flex; align-items: center; gap: 8px; color: var(--muted); font-size: 0.8rem; font-weight: 500; }
.summary-value { font-family: var(--font-display); font-weight: 600; font-size: 2rem; line-height: 1.2; margin: 8px 0; }
/* margin-left: ช่องว่างใน span ที่ฟอนต์ 0.85rem แคบไป ดูติดกับตัวเลขใหญ่ */
.summary-unit { font-family: var(--font-sans); font-weight: 400; font-size: 0.85rem; color: var(--muted); margin-left: 0.3em; }
.summary-text { margin: 0; font-size: 0.95rem; line-height: 1.6; }
/* ใช้ตอนเทียบสองโมเดล: ปุ่มสลับแบบแคปซูลมุมขวาบน (หน้าตาเดียวกับ .range-seg ในหน้าเทียบผล) แล้วแสดงทีละแหล่ง
   flex-wrap: จอแคบมากจนไม่พอ ปุ่มตกลงไปบรรทัดใต้ชื่อการ์ดแทนการดันการ์ดให้กว้าง */
.summary-head { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 8px; }
.summary-switch { display: inline-flex; flex-shrink: 0; background: var(--track); border-radius: 999px; padding: 2px; gap: 2px; }
.summary-switch button {
  font: inherit;
  font-size: 0.72rem;
  font-weight: 600;
  color: var(--muted);
  background: transparent;
  border: 0;
  border-radius: 999px;
  padding: 3px 10px;
  min-height: 26px;
  cursor: pointer;
}
.summary-switch button[aria-pressed="true"] { background: var(--card); color: var(--ink); box-shadow: 0 1px 3px rgba(0, 0, 0, 0.12); }
.summary-switch button:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.summary-source { padding: 10px 0 4px; }
.summary-source-label { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 8px; margin-bottom: 6px; font-size: 0.8rem; color: var(--muted); }
.summary-tag { padding: 1px 8px; border-radius: 999px; background: var(--line); color: var(--muted); font-size: 0.75rem; }
/* ระหว่างรอสรุป: ป้าย "กำลังเขียน" ชิดขวาของแถวหัว จุดสามจุดกะพริบไล่กัน */
.summary-writing { display: inline-flex; align-items: center; gap: 6px; font-size: 0.8rem; font-weight: 500; color: var(--accent); }
.writing-dots { display: inline-flex; gap: 3px; }
.writing-dots span { width: 5px; height: 5px; border-radius: 50%; background: currentColor; animation: writing-dot 1.2s ease-in-out infinite; }
.writing-dots span:nth-child(2) { animation-delay: 0.15s; }
.writing-dots span:nth-child(3) { animation-delay: 0.3s; }
@keyframes writing-dot { 0%, 80%, 100% { opacity: 0.25; } 40% { opacity: 1; } }
.summary-reveal { animation: summary-reveal 0.5s cubic-bezier(0.16, 1, 0.3, 1); }
@keyframes summary-reveal { from { opacity: 0; transform: translateY(4px); } }

/* โครงตอนโหลด ทำให้หน้าตาเหมือนการ์ดจริงแต่ละใบ (ไม่ใช่กรอบเปล่า) หน้าจะได้ไม่กระโดดตอนเปลี่ยนเป็นเนื้อหาจริง
   ความสูงรวมควรใกล้ของจริงที่สุด */
.skeleton {
  background: linear-gradient(90deg, var(--line) 25%, transparent 37%, var(--line) 63%);
  background-size: 400% 100%;
  animation: shimmer 1.4s ease infinite;
  border-radius: 8px;
}
@keyframes shimmer {
  0% { background-position: 100% 50%; }
  100% { background-position: 0 50%; }
}
.skeleton-card { display: flex; flex-direction: column; gap: 10px; }
.skeleton-hero-card {
  background: var(--card);
  border: 1px solid var(--line);
  border-radius: 32px;
  padding: 24px 22px 22px;
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.skeleton-pill { width: 140px; height: 14px; }
.skeleton-bignum { width: 160px; height: 64px; border-radius: 14px; }
.skeleton-chip { width: 110px; height: 36px; border-radius: 24px; }
.skeleton-scale { width: 100%; height: 10px; border-radius: 6px; }
.skeleton-tiles { display: flex; gap: 8px; }
.skeleton-tile { flex: 1; height: 64px; border-radius: 16px; }
.skeleton-line { width: 220px; height: 16px; margin: 6px 0; }
.skeleton-row { width: 100%; height: 40px; border-radius: 12px; margin: 8px 0; }
.skeleton-chart { width: 100%; height: 200px; }
.skeleton-segmented { width: 100%; height: 90px; border-radius: 18px; }
.skeleton-gauge { width: 100%; height: 50px; border-radius: 16px; margin-top: 8px; }

.fade-enter-active, .fade-leave-active { transition: opacity 0.2s ease; }
.fade-enter-from, .fade-leave-to { opacity: 0; }

/* error state */
.error-box { text-align: center; padding: 32px 20px; }
.error-box p { color: var(--muted); margin: 0 0 16px; }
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
  .hero, .scale-marker, .bar, .bar-range-cap, .tile-fill { transition: none; }
  .wind-line { animation: none; }
  .skeleton { animation: none; }
  .writing-dots span, .summary-reveal { animation: none; }
  .fade-enter-active, .fade-leave-active { transition: none; }
  .dq-toggle :deep(svg) { transition: none; }
}

/* ===== แผนที่ภาพรวมทั้งภาค ===== */
.map-overview-card { padding-bottom: 14px; margin-bottom: 16px; }
.map-back-btn {
  border: 0; background: var(--track); color: var(--ink); font-family: inherit; font-weight: 600;
  font-size: 0.8rem; padding: 6px 12px; border-radius: 999px; cursor: pointer; flex-shrink: 0;
}
.map-back-btn:hover { background: var(--line); }
.map-back-btn-float {
  /* z-index:600 ต้องสูงกว่า .map-loading-overlay (500) ไม่งั้นตอนโหลดใหม่ปุ่มจะถูกบัง
     เทียบกันแค่ใน .map-card-inner เพราะ isolation:isolate กันไม่ให้ไปแข่งกับ z-index ข้างนอกแล้ว */
  position: absolute; top: 10px; left: 10px; z-index: 600;
  background: var(--card); box-shadow: 0 2px 8px rgba(0, 0, 0, 0.18);
}
/* isolation:isolate แก้ปัญหาแผนที่บังป๊อปอัปเลือกจังหวัด Leaflet ตั้ง z-index ภายในไว้สูงมาก
   (.leaflet-pane 400-700, ปุ่ม zoom 1000) ถ้า .map-card-inner ไม่มี stacking context ของตัวเอง
   ค่าพวกนี้จะไปเทียบกับทั้งหน้า และสูงกว่า ProvincePickerSheet.vue (z-index:300) จนทะลุไปบัง
   isolation:isolate ทำให้ชั้นของ Leaflet ซ้อนกันเองข้างในได้ตามปกติ แต่ไม่ออกไปแข่งกับของข้างนอก */
.map-card-inner { position: relative; isolation: isolate; border-radius: 18px; overflow: hidden; }
.leaflet-container-el { width: 100%; height: 320px; background: var(--track); }
.map-loading-overlay {
  position: absolute; inset: 0; z-index: 500; display: flex; align-items: center; justify-content: center;
  background: color-mix(in srgb, var(--card) 70%, transparent); font-weight: 600; color: var(--ink);
}
.legend-mini { display: flex; flex-wrap: wrap; gap: 10px; margin-top: 12px; }
.legend-chip { display: flex; align-items: center; gap: 5px; font-size: 0.74rem; color: var(--muted); }
.legend-chip .dot { margin-right: 0; }

:deep(.leaflet-container) { font-family: inherit; }
:deep(.leaflet-bar) { border: 1px solid var(--line); box-shadow: none; border-radius: 14px; overflow: hidden; }
:deep(.leaflet-bar a) { width: 36px; height: 36px; line-height: 36px; background: var(--card); color: var(--ink); border-bottom: 1px solid var(--line); }
:deep(.leaflet-bar a:last-child) { border-bottom: 0; }
:deep(.leaflet-bar a:hover) { background: var(--track); }
:deep(.leaflet-control-attribution) { background: color-mix(in srgb, var(--card) 80%, transparent); color: var(--muted); font-size: 0.6rem; }
:deep(.leaflet-control-attribution a) { color: var(--accent); }
:deep(.map-marker-badge-wrap) { background: transparent; border: none; overflow: visible; }
:deep(.map-marker-stack) { position: relative; width: 30px; height: 30px; }
:deep(.map-marker-badge) {
  width: 30px; height: 30px; border-radius: 50%; border: 2px solid #ffffff; box-shadow: 0 2px 6px rgba(0, 0, 0, 0.3);
  display: flex; align-items: center; justify-content: center; color: #ffffff; font-weight: 600; font-size: 0.65rem;
  font-family: inherit; letter-spacing: -0.2px; line-height: 1; padding-top: 1px;
}
/* ไฮไลต์หมุดของจังหวัดที่เลือก วงกลมใหญ่ขึ้นนิดหน่อยและขอบสีฟ้า (accent) หนาขึ้นแทนขอบขาว
   ให้เด่นกว่าหมุดอื่นชัดๆ ไม่ใช่แค่มีชื่อโผล่มา */
:deep(.map-marker-badge-selected) {
  width: 34px; height: 34px; border: 3px solid #2563eb; box-shadow: 0 2px 8px rgba(37, 99, 235, 0.5);
  font-size: 0.7rem;
}
/* ชื่อจังหวัดแสดงถาวรใต้หมุดที่เลือกเท่านั้น (จังหวัดอื่นดูชื่อจาก tooltip หรือ popup
   แสดงทุกจังหวัดพร้อมกันจะรกเพราะบางจังหวัดอยู่ใกล้กันมาก) ใช้สีคงที่แทน var(--ink)/var(--accent)
   เพราะพื้นหลังคือแผนที่ ไม่ใช่พื้นของแอป เหตุผลเดียวกับ .map-marker-badge */
:deep(.map-marker-name) {
  position: absolute; top: 38px; left: 50%; transform: translateX(-50%);
  white-space: nowrap; background: #2563eb; color: #ffffff; font-weight: 700;
  font-size: 0.72rem; padding: 3px 9px; border-radius: 7px; box-shadow: 0 1px 5px rgba(0, 0, 0, 0.35);
  pointer-events: none;
}

/* การ์ดลอยของจังหวัดที่เลือก อยู่เหนือแผนที่ ชั้นเดียวกับปุ่มซูมออก เว้นขอบล่างให้ข้อความลิขสิทธิ์แผนที่ */
.map-focus-card {
  position: absolute; left: 10px; right: 10px; bottom: 22px; z-index: 600;
  display: grid; grid-template-columns: minmax(0, 1fr) auto; align-items: center; column-gap: 16px;
  padding: 12px 16px; border-radius: 16px;
  background: var(--card); color: var(--ink); box-shadow: 0 4px 18px rgba(0, 0, 0, 0.16);
}
.mfc-now { display: flex; flex-direction: column; gap: 4px; min-width: 0; }
.mfc-head { display: flex; align-items: center; gap: 8px; min-width: 0; }
.mfc-name { font-size: 0.85rem; font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.mfc-value { font-family: var(--font-display); font-size: 1.75rem; font-weight: 600; line-height: 1; font-variant-numeric: tabular-nums; }
.mfc-unit { font-family: var(--font-sans); font-size: 0.72rem; font-weight: 500; color: var(--muted); margin-left: 4px; }
.mfc-level {
  flex-shrink: 0; padding: 2px 9px; border-radius: 999px; font-size: 0.72rem; font-weight: 600; line-height: 1.5;
  color: #fff; white-space: nowrap;
}
.mfc-level.status-excellent { background: var(--excellent); }
.mfc-level.status-good { background: #15803d; }
.mfc-level.status-moderate { background: #a16207; }
.mfc-level.status-unhealthy { background: #c2410c; }
.mfc-level.status-bad { background: #b91c1c; }
/* ฝั่งขวาแยกด้วยเส้นบาง อ่านเป็นอีกเรื่อง (ค่าข้างหน้า) ไม่ปนกับค่าตอนนี้ */
.mfc-peak {
  display: flex; flex-direction: column; align-items: flex-start; gap: 3px;
  padding-left: 16px; border-left: 1px solid var(--line);
}
.mfc-peak-label, .mfc-peak-time { font-size: 0.72rem; color: var(--muted); line-height: 1.2; white-space: nowrap; }
.mfc-peak-value { display: flex; align-items: center; gap: 6px; font-size: 1.15rem; font-weight: 700; line-height: 1.1; font-variant-numeric: tabular-nums; }
.mfc-dot { width: 9px; height: 9px; border-radius: 50%; flex-shrink: 0; }
/* ตรงกับ PC_LAYOUT_QUERY */
@media (min-width: 960px) { .map-focus-card { display: none; } }
.map-card-enter-active { transition: transform 0.35s cubic-bezier(0.2, 0.8, 0.2, 1), opacity 0.35s ease; }
.map-card-leave-active { transition: opacity 0.15s ease; }
.map-card-enter-from { transform: translateY(16px); opacity: 0; }
.map-card-leave-to { opacity: 0; }

@media (prefers-reduced-motion: reduce) {
  .map-card-enter-active, .map-card-leave-active { transition: none; }
}

@media (max-width: 600px) {
  .leaflet-container-el { height: 240px; }
}
</style>
