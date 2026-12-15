<script setup>
import { ref, computed, onMounted, onUnmounted, watch } from "vue";
import {
  Laugh, Smile, Meh, Frown, Angry, ThermometerSun, Droplets, Wind,
  MapPin, ChevronDown, ChevronRight, TriangleAlert, Info, Sparkles,
  Sun, CloudSun, Cloud, CloudFog, CloudRain, CloudSnow, CloudLightning,
  TrendingUp, TrendingDown, Footprints, Bike, Flame,
} from "@lucide/vue";
import {
  fetchForecast, fetchCurrentPm25, formatCardTime,
  buildRiskAlert, RISK_ALERT_NOTE, buildImprovingTrendMessage, riskJump,
} from "../notifications";
import { riskScoreState, setActivity, ACTIVITY_LEVELS, ACTIVITY_EXAMPLES, computeRiskScore, riskScoreAdvice } from "../riskScore";
import { provinceState, selectProvince } from "../provinces";
import { statusClass, severityHex, PM25_LEVELS, scaleMarkerPct } from "../pm25Levels";
import ProvincePickerSheet from "../components/ProvincePickerSheet.vue";
import { smoothPathD } from "../chartPath";
import DailyAdviceCard from "../components/DailyAdviceCard.vue";
import { t, clock, isEn, localeState, provinceName } from "../i18n";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import isaanMaskGeoJson from "../assets/isaan_provinces_mask.json";
import isaanBoundaryGeoJson from "../assets/isaan_provinces_boundary.json";

// ===== การ์ดแผนที่ภาพรวมทั้งภาค (ย้ายมาจาก MapView.vue ฝังไว้ในหน้าแทนการแยกแท็บ)
// หน้านี้คือหน้าแรก "/" แทน ForecastView.vue เดิมแล้ว
const overviewState = ref("loading"); // "loading" | "error" | "content"
const overviewError = ref("");
const mapEl = ref(null);
let mapInstance = null;
let boundaryLayer = null;
const boundaryLayerBySlug = new Map();
const markerByProvince = new Map();
const focusedProvince = ref(null);

// fill:false ใน Leaflet จะทำให้แตะได้แค่เส้นขอบบางๆ แตะกลางจังหวัดไม่ติด
// เลยใช้ fill:true กับ fillOpacity:0 แทน หน้าตาเหมือนเดิมแต่แตะได้ทั้งพื้นที่
const BOUNDARY_STYLE_DEFAULT = { color: "#3b82f6", weight: 1.5, fill: true, fillOpacity: 0, dashArray: "4,3", opacity: 0.7 };
const BOUNDARY_STYLE_SELECTED = { color: "#2563eb", weight: 2.5, fill: true, fillColor: "#60a5fa", fillOpacity: 0.45, dashArray: null, opacity: 1 };

const ISAAN_CENTER = [15.8, 103.5];
const ISAAN_ZOOM = 7;
// ให้ต่ำกว่า ISAAN_ZOOM (7) หนึ่งขั้น เดิม minZoom เท่ากับ zoom เริ่มต้นพอดี
// พอ fitBoundaryView() อยากซูมออกเพื่อให้พอดีกับกล่องที่แคบหรือเตี้ยกว่า (เช่นบนมือถือ) ก็ซูมออกไม่ได้
// จังหวัดที่อยู่ขอบเหนือหรือใต้สุดเลยโดนตัด จึงต้องให้ซูมออกได้มากกว่าค่าเริ่มต้นเสมอ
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
  // แสดงชื่อถาวรเฉพาะจังหวัดที่เลือกอยู่ (provinceState.selected) ไม่ใช่ทั้ง 20 จังหวัด
  // เคยลองแสดงทุกจังหวัดแล้วรกเกินไป เพราะบางจังหวัดอยู่ใกล้กันมาก จังหวัดอื่นยังดูชื่อได้จาก tooltip หรือแตะเปิด popup
  // ชื่อวางแบบ absolute ใต้วงกลม (ดู CSS .map-marker-name) แทนการขยาย iconSize/iconAnchor ตามความยาวชื่อ
  // จุดยึดพิกัดจะได้ตรงกลางวงกลมเสมอไม่ว่าชื่อจะยาวแค่ไหน
  const nameHtml = isSelected ? `<div class="map-marker-name">${name}</div>` : "";
  const badgeClass = isSelected ? "map-marker-badge map-marker-badge-selected" : "map-marker-badge";
  return L.divIcon({
    html: `<div class="map-marker-stack"><div class="${badgeClass}" style="background:${color}">${label}</div>${nameHtml}</div>`,
    className: "map-marker-badge-wrap",
    iconSize: [30, 30],
    iconAnchor: [15, 15],
  });
}

// ไฮไลต์เส้นขอบ ซูมเข้าจังหวัดที่ระบุ และอัปเดตป้ายชื่อบนหมุด แยกออกมาจาก focusProvince()
// เพื่อให้ทำงานทุกครั้งที่ provinceState.selected เปลี่ยน ไม่ใช่แค่ตอนแตะแผนที่ (ดู watch ข้างล่าง)
// เดิมถ้าเปลี่ยนจังหวัดจาก ProvincePickerSheet หรือ header เส้นขอบจะค้างอยู่ที่จังหวัดที่เคยแตะล่าสุด
function highlightProvinceOnMap(provinceEn) {
  if (!mapInstance || !boundaryLayer) return;
  boundaryLayer.eachLayer((layer) => layer.setStyle(BOUNDARY_STYLE_DEFAULT));
  const target = boundaryLayerBySlug.get(provinceEn);
  if (target) {
    target.setStyle(BOUNDARY_STYLE_SELECTED);
    target.bringToFront();
    mapInstance.fitBounds(target.getBounds(), { padding: [40, 40] });
  }
  focusedProvince.value = provinceEn;
  if (lastOverviewProvinces.length) createOrUpdateMarkers(lastOverviewProvinces);
}

// แตะหมุดจังหวัดไหนก็เปลี่ยน provinceState ทันที (การ์ดอื่นจะโหลดข้อมูลจังหวัดใหม่เองผ่าน watch ที่มีอยู่)
// การไฮไลต์ ซูม และป้ายชื่อทำใน watch(() => provinceState.selected) ข้างล่างทั้งหมด
// ไม่เรียก highlightProvinceOnMap() ตรงนี้อีก จะได้ไม่ทำซ้ำสองรอบ
function focusProvince(provinceEn) {
  selectProvince(provinceEn);
}

// ปุ่ม "ดูภาพรวมทั้งภาค" (แสดงตอนกำลังดูจังหวัดเดียว) เลิกไฮไลต์แล้วซูมออกให้เห็นครบ 20 จังหวัด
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

// เก็บผลล่าสุดไว้เรียก createOrUpdateMarkers() ใหม่ตอนเปลี่ยนจังหวัด (ดู watch ข้างล่าง) โดยไม่ต้อง fetch ใหม่
// ข้อมูล 20 จังหวัดเหมือนเดิม เปลี่ยนแค่ว่าจะไฮไลต์ชื่อของจังหวัดไหน
let lastOverviewProvinces = [];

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
    createOrUpdateMarkers(data);
  } catch (err) {
    overviewError.value = "";
    overviewState.value = "error";
    console.error("โหลดภาพรวมแผนที่ล้มเหลว:", err);
  }
}

// แก้บั๊กแผนที่เลื่อนไปผิดตำแหน่งตอนฝังในหน้านี้ (หน้า /map เดิมไม่เป็น เพราะไม่มีอะไรอื่นทำให้ layout ขยับ)
// Leaflet วัดขนาดแผนที่ตอน mount ครั้งแรก ซึ่ง DOM อาจยังไม่นิ่ง ฟอนต์ "Prompt"/"Noto Sans Thai" โหลดช้ากว่า
// ความกว้างการ์ดเลยขยับนิดหน่อยหลัง mount พอค่าเพี้ยนนิดเดียว `maxBoundsViscosity: 1.0` ก็จะรั้งไปผิดที่เลย
// จึงต้องเรียก invalidateSize() ใหม่หลัง layout นิ่งแล้ว ไม่ใช่แค่ครั้งเดียวตอน mount
// และใช้ fitBounds() ตามขอบเขตจริงของ isaanBoundaryGeoJson แทนค่า ISAAN_CENTER/ISAAN_ZOOM ตายตัว
// เพราะการ์ดในหน้านี้แคบและเตี้ยกว่าหน้า /map เดิม ค่าตายตัวจะไม่พอดีทุกสัดส่วน
function fitBoundaryView() {
  if (!mapInstance || !boundaryLayer) return;
  mapInstance.fitBounds(boundaryLayer.getBounds(), { padding: [14, 14] });
}

function resyncMapSize() {
  mapInstance?.invalidateSize();
  // ถ้ากำลังดูจังหวัดเดียวอยู่ ต้อง fit ตามขอบเขตจังหวัดนั้นต่อ ไม่ใช่รีเซ็ตกลับไปทั้งภาค
  // ทุกครั้งที่ resize หรือฟอนต์โหลดเสร็จ ไม่งั้นผู้ใช้จะโดนซูมออกเองโดยไม่ได้กด
  if (focusedProvince.value) {
    const target = boundaryLayerBySlug.get(focusedProvince.value);
    if (target) mapInstance.fitBounds(target.getBounds(), { padding: [40, 40] });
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

  // เรียกหลายจังหวะ: ทันที, เฟรมถัดไปหลังเบราว์เซอร์วาด, และหลังฟอนต์โหลดเสร็จ (document.fonts.ready)
  // ครอบคลุมทุกช่วงที่ขนาดการ์ดอาจขยับหลัง mount
  resyncMapSize();
  requestAnimationFrame(resyncMapSize);
  if (document.fonts?.ready) document.fonts.ready.then(resyncMapSize);

  // กล่องแผนที่เปลี่ยนขนาดได้อีกหลัง mount (หมุนจอ ปรับขนาดหน้าต่าง)
  // ดูแค่ window resize ไม่พอ เพราะการ์ดอยู่ในคอลัมน์ที่กว้างแคบตาม breakpoint ของ .layout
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
// SHOW_UPDATED_LABEL = true แสดงป้าย "อัปเดต ... น." บนการ์ด PM2.5 ตอนนี้
// เคยปิดไว้ก่อนนำเสนอ (2026-10-20) แล้วเปิดกลับตามที่ผู้ใช้ขอ (2026-11-05) ให้เห็นว่า "ตอนนี้" หมายถึงเวลาไหน
// เพราะบางครั้ง Air4Thai ก็รายงานช้า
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
// สรุปวันนี้ฉบับ Local LLM ไว้เทียบกับฉบับหลัก (CHANGELOG 338) null = backend ปิดการเทียบ แสดงข้อความเดียวแบบเดิม
const dailySummaryLocal = ref(null);
// ซ่อนฉบับ Typhoon บนหน้าเว็บ ให้เหลือแต่ Gemini (ผู้ใช้ขอ 2026-12-14, CHANGELOG 352)
// backend ยังสร้างและเก็บลง daily_nlg_local_log ต่อ แค่ไม่แสดง ตั้ง true เพื่อให้ปุ่มสลับกลับมา
const SHOW_LOCAL_SUMMARY = false;
const localSummaryShown = computed(() => (SHOW_LOCAL_SUMMARY ? dailySummaryLocal.value : null));
// ปุ่มสลับดูสรุปทีละแหล่ง (ชั่วคราว ระหว่างเทียบ Gemini กับ Typhoon) จำค่าที่เลือกไว้ในเบราว์เซอร์นี้
// localStorage อาจใช้ไม่ได้ (โหมดส่วนตัว) จึงครอบ try ไว้ อ่านไม่ได้ก็เริ่มที่ Gemini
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
// ชั่วโมงที่ฝุ่นต่ำที่สุด (06:00-20:00) คำนวณที่ backend ด้วย find_best_time() ใน app.py ที่เดียว
const bestTime = ref(null);
const chartEl = ref(null);
const weatherScrollEl = ref(null);
const highPollutionRisk = ref(false);
const riskGroup = ref("ทั่วไป");
const fallbackHorizons = ref([]);
// ใกล้ถึงช่วงเสี่ยงแล้ว และแนวโน้มฝุ่นจะดีขึ้น ใช้คู่กับ highPollutionRisk ข้างบน
// (เป็น state ของหน้านี้เอง ไม่ได้อ่านจาก notificationState แบบกระดิ่งใน AppHeader.vue)
const riskImminent = ref(false);
const minRiskHorizon = ref(null);
const minRiskHorizonPm25 = ref(null);
const minRiskHorizonDisplayTime = ref(null);
// คำเตือนฝุ่นสูงแบบรวม แทนแบนเนอร์ riskImminent กับ highPollutionRisk ที่เคยขึ้นคู่กัน
const riskAlert = ref(null);
// horizon ที่เกินระดับปลอดภัยของกลุ่มผู้ใช้ (risk_horizons จาก /api/forecast ตัดสินจากขอบบน P95 ไม่ใช่ค่าที่โชว์)
const riskHorizonSet = ref(new Set());
const trendDirection = ref(null);
const trendPeriod = ref(null);
const trendDay = ref(null);
const trendAtRisk = ref(false);
// สถานะข้อมูลที่ใช้พยากรณ์ (data_quality จาก /api/forecast) target_stale = ค่าล่าสุดของจังหวัดนี้เก่ากว่า 6 ชม.
const dataQuality = ref({ target_stale: false, target_age_hours: 0 });
// รวม banner คุณภาพข้อมูล (target_stale/input_imputed/stale_cache-climatology/fallbackHorizons) เป็นอันเดียว
// แสดงอันดับแรกที่เป็นจริงเป็นหลัก พับที่เหลือไว้หลังปุ่มขยาย ปิดใหม่ทุกครั้งที่โหลดพยากรณ์ใหม่ (loadForecast)
const dataQualityOpen = ref(false);
const provinceInfo = ref({ th: "", en: "", is_zero_shot: false });
const riskScoreConfig = ref(null);
// ตารางกฎของการ์ด "คำแนะนำวันนี้" ตามกลุ่มเสี่ยงของผู้ใช้ (ระดับฝุ่น -> item id) จาก /api/forecast ดู adviceIds
const adviceConfig = ref(null);

const pickerOpen = ref(false);
// index ของแท่งที่แตะในกราฟ (null = ยังไม่เลือก)
const selectedIdx = ref(null);

// statusClass/severityVar/PM25_LEVELS อยู่ใน pm25Levels.js (ใช้ร่วมกับ MapView.vue)

// ชื่อ class ที่ตั้งสี --hero-bg/--hero-ink ของการ์ดหลักตามระดับ ดู .aqi-* ใน <style>
function bodyClassFor(status) {
  if (status === "ดีมาก") return "aqi-excellent";
  if (status === "ดี") return "aqi-good";
  if (status === "ปานกลาง") return "aqi-moderate";
  if (status === "เริ่มมีผลกระทบต่อสุขภาพ") return "aqi-unhealthy";
  return "aqi-bad";
}

// ไอคอนหน้าคน (ชุด Lucide เหมือนทั้งการ์ด) ไล่จากยิ้มกว้างไปหน้าบึ้งตามความรุนแรง
function moodIconFor(status) {
  if (status === "ดีมาก") return Laugh;
  if (status === "ดี") return Smile;
  if (status === "ปานกลาง") return Meh;
  if (status === "เริ่มมีผลกระทบต่อสุขภาพ") return Frown;
  return Angry;
}

function activityIconFor(level) {
  if (level === "เบา") return Footprints;
  if (level === "หนัก") return Flame;
  return Bike;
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
    // (ซึ่งเป็นตำแหน่งที่กราฟเลื่อนไปแสดงตอนเริ่ม) เดิมมีแค่ที่ขอบซ้าย ถ้าช่วงย้อนหลังยาวจะมองไม่เห็นป้ายเลย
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

    // ไล่สีใต้เส้น (ทึบที่เส้น จางลงที่ฐาน) ให้กราฟดูมีน้ำหนัก ไม่โล่งเกินไป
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
  drawPath("pm25", yPm, "var(--w-pm25)", "pm25-area-gradient");
}

// เลื่อนแถวการ์ดและกราฟให้ "ตอนนี้" ชิดซ้าย (แบบเดิมก่อนมีข้อมูลย้อนหลัง อยากดูย้อนหลังก็เลื่อนเอง)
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
// horizon (1..24) -> เวลาของจุดนั้นใน forecast[] ใช้ display_time (ตรงกับที่เว็บ OpenAQ แสดง
// ดู OPENAQ_DISPLAY_LABEL_SHIFT_H ใน app.py) ไม่ใช่ time ดิบที่ backend ใช้คำนวณ
const fallbackTimesText = computed(() =>
  fallbackHorizons.value.map((h) => forecast.value[h - 1]?.display_time).filter(Boolean).join(", ")
);

// คำเตือนฝุ่นสูง ใช้ builder เดียวกับกระดิ่งใน AppHeader.vue (notifications.js) ข้อความจึงตรงกัน
const riskAlertText = computed(() => (riskAlert.value ? buildRiskAlert(riskAlert.value, riskGroup.value) : null));
const improvingTrendMessage = computed(() => buildImprovingTrendMessage(trendPeriod.value, trendDay.value, trendAtRisk.value));

// รายการ "ข้อควรทราบเรื่องคุณภาพข้อมูล" เรียงตามลำดับความสำคัญที่ตกลงกันไว้: สถานีขัดข้อง > ใช้ค่าประมาณ >
// ข้อมูลสำรอง (stale_cache/climatology) > ชั่วโมงที่ใช้ค่าคงที่ (fallbackHorizons) เนื้อหาข้อความเดิมของแต่ละ
// รายการคงไว้ครบ ไม่ตัดทิ้ง — แค่เปลี่ยนจาก banner แยก 4 กล่อง เป็นรายการเดียวที่พับได้
const dataQualityIssues = computed(() => {
  const issues = [];
  if (dataQuality.value.target_stale) {
    issues.push({
      key: "target_stale",
      severity: "alert", // สถานีขัดข้อง = ยังเตือนแบบ alert ได้เมื่อเป็นรายการหลักที่แสดง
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

const markerPct = computed(() => scaleMarkerPct(current.value.pm25));
// เลือกแถวจาก current.status ที่อัปเดตทุก 2 นาที (refreshCurrentPm25 โดยไม่โหลด /api/forecast ใหม่)
// เลยรับทั้งตารางมา แทนรายการที่เลือกไว้แล้ว null = backend เก่าไม่มี advice_config ไม่ต้องแสดงการ์ด
const adviceIds = computed(() => adviceConfig.value?.[current.value.status] ?? null);
const updatedLabel = computed(() =>
  current.value.datetime_th && current.value.datetime_th !== "-" ? formatCardTime(current.value.datetime_th) : ""
);
const activeLevelIndex = computed(() => PM25_LEVELS.findIndex((l) => l.status === current.value.status));

// ชั่วโมงที่ฝุ่นต่ำที่สุด ใช้ best_time จาก /api/forecast (find_best_time() ใน app.py) ไม่คำนวณซ้ำที่หน้าเว็บ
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

// เหมือน topBestTime แต่เรียงตามคะแนนความเสี่ยงของกิจกรรมที่เลือก แทนค่าฝุ่นดิบ
const bestActivityTimes = computed(() => {
  if (SAMPLE_EXTRA_CARDS_DATA) return (SAMPLE_RISK_TABLE[riskScoreState.activity] ?? SAMPLE_RISK_TABLE["ปานกลาง"]).times;
  if (!riskScoreConfig.value) return [];
  const activeHours = forecast.value.filter((f) => f.display_hour_thai >= 6 && f.display_hour_thai <= 20);
  const pool = activeHours.length > 0 ? activeHours : forecast.value;
  return [...pool]
    .map((f) => {
      const r = computeRiskScore(f.pm25, riskScoreConfig.value, riskScoreState.activity);
      return { ...f, riskScore: r.score, riskLevel: r.level };
    })
    .sort((a, b) => a.riskScore - b.riskScore)
    .slice(0, 3);
});

// ตำแหน่งของ topBestTime ในแถบรายชั่วโมง (หาเฉพาะหลัง "ตอนนี้" เพราะเวลาเดียวกันมีทั้งข้อมูลย้อนหลังและพยากรณ์)
const lowestIdx = computed(() => {
  if (!topBestTime.value) return -1;
  const nowIdx = hourlyTimeline.value.findIndex((p) => p.is_now);
  return hourlyTimeline.value.findIndex((p, i) => i > nowIdx && p.time === topBestTime.value.display_time);
});
// ช่องในแถบรายชั่วโมงที่เป็นช่วงเสี่ยงของกลุ่มผู้ใช้ (CHANGELOG 304) ใช้ติดป้าย "เสี่ยง" และทำจุดบนกราฟเป็นสีแดง
// เดิมกดลิงก์ "ดูช่วงเสี่ยงอีก N ช่วง" มาถึงกราฟแล้วไม่มีอะไรบอกว่าช่องไหนเสี่ยง
// ทำเครื่องหมายที่ช่อง ไม่เปลี่ยนสีตัวเลข เพราะเสี่ยงตัดสินจากขอบบน P95 ตัวเลขที่โชว์ (ค่ากลาง) อาจไม่ได้สูงกว่าช่องข้างๆ
// ไม่นับจุดเติมช่องว่าง (is_gap_fill) เพราะเป็นอดีต ส่วน "ตอนนี้" นับเมื่อคำเตือนบอกว่าเกินอยู่แล้วตอนนี้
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

// ลิงก์ "ดูช่วงเสี่ยงอีก N ช่วง" ในคำเตือน (CHANGELOG 303): เลื่อนลงมาที่การ์ดรายชั่วโมง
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

// อธิบายว่าทำไมโมเดลทายชั่วโมงนี้ได้ค่านี้ด้วย SHAP (ตามคอมเมนต์กรรมการที่อยากให้ Actual vs Predicted
// มีปัจจัยจาก SHAP กำกับ) คำนวณเฉพาะชั่วโมงที่ผู้ใช้แตะเลือก ไม่ใช่ทั้ง 24 ชม. เพราะ SHAP คำนวณหนัก
// (เหตุผลเดียวกับที่ NLG รายวันใช้แค่ชั่วโมงเดียว ดู REP_HORIZON_FOR_SHAP ใน app.py)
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

const shapFactorsShown = computed(() => {
  const factors = shapResult.value?.factors;
  if (!factors) return [];
  return shapExpanded.value ? factors : factors.slice(0, SHAP_LIST_COLLAPSED_N);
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

// แนวโน้มของชั่วโมงที่เลือกเทียบกับ "ตอนนี้" ใช้ค่าที่ backend คิดมาแล้ว (คือ residual pm25_t+h - pm25_now
// ของโมเดล ไม่ต้องคิดใหม่) ถ้าใกล้ 0 มากจนดูเป็น noise ไม่ต้องแสดง
// และไม่แสดงกับจุดที่เติมช่องว่าง (is_gap_fill) เพราะผู้ใช้มองว่าควรถือเป็นข้อมูลย้อนหลัง ไม่ใช่พยากรณ์จริง
const trendInfo = computed(() => {
  if (!selectedPoint.value?.is_forecast || selectedPoint.value?.is_gap_fill || current.value.pm25 === "-") return null;
  const diff = selectedPoint.value.pm25 - current.value.pm25;
  if (Math.abs(diff) < 0.5) return { label: t("ใกล้เคียงกับค่าตอนนี้"), diff, kind: "flat" };
  return { label: diff > 0 ? t("ฝุ่นมีแนวโน้มสูงขึ้น") : t("ฝุ่นมีแนวโน้มลดลง"), diff, kind: diff > 0 ? "up" : "down" };
});


async function loadForecast() {
  state.value = "loading";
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
    // เลือกจุด "ตอนนี้" ไว้ตั้งแต่แรก ไม่ปล่อยว่าง กราฟจะได้ไม่มีช่องโล่งรอให้ผู้ใช้กดก่อน
    // ผู้ใช้ยังกดเลือกชั่วโมงอื่นได้ตามปกติ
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
  } catch (err) {
    errorMessage.value = err.dataUnavailable ? err.message : "";
    state.value = "error";
    console.error("โหลดข้อมูลพยากรณ์ล้มเหลว:", err);
  }
}

// วาดกราฟหรือเลื่อนไปที่ "ตอนนี้" ได้ก็ต่อเมื่อ DOM ของการ์ดมีแล้ว (chartEl/weatherScrollEl อยู่ใน .layout)
// เดิมเรียกหลัง nextTick() ทันทีที่ state เป็น "content" ก็ใช้ได้ เพราะ DOM มาใน tick เดียวกัน
// แต่ตอนนี้ .layout อยู่ใน <Transition mode="out-in"> ซึ่งรอ skeleton/error ออกไปก่อนค่อยใส่เนื้อหา (ช้ากว่า 1 tick)
// nextTick() เลยเร็วเกินไป (chartEl ยังเป็น null) ต้องรอ event "after-enter" ของ Transition แทน
function onContentEntered() {
  if (state.value === "content") {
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

// วาดกราฟใหม่ตอนเลือกหรือยกเลิกการ์ด จุดที่เลือกจะได้ใหญ่ขึ้นจริง (ไม่ใช่แค่ตอนโหลดครั้งแรก)
watch(selectedIdx, () => drawWeatherChart(hourlyTimeline.value));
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
  // หมุดแผนที่ตอนดูค่าปัจจุบันใช้ Air4Thai ชุดเดียวกับการ์ดนี้ (CHANGELOG 325) รีเฟรชรอบเดียวกัน
  // ไม่งั้นเปิดหน้าทิ้งไว้ การ์ดเปลี่ยนแต่หมุดค้างค่าตอนเปิดหน้า ตอนดูค่าพยากรณ์ (horizon > 0) ไม่ต้องรีเฟรช
  if (overviewHorizon.value === 0 && markerByProvince.size > 0) loadOverview();
}

onMounted(() => {
  currentPm25IntervalId = setInterval(refreshCurrentPm25, CURRENT_PM25_POLL_MS);
});
onUnmounted(() => {
  if (currentPm25IntervalId) clearInterval(currentPm25IntervalId);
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
        <!--<span class="page-title">{{ t('พยากรณ์ PM2.5') }}</span> -->
      </div>

      <!-- ภาพรวมทั้งภาค (ย้ายมาจาก MapView.vue โหลดและแสดงแยกจากการ์ดพยากรณ์ข้างล่าง)
           ตัดหัวข้อกับคำอธิบายออกตามที่ขอ เหลือแค่แผนที่กับ legend
           ปุ่ม "ดูภาพรวมทั้งภาค" ย้ายไปลอยบนแผนที่ เพราะ card-head ที่เคยใส่ไว้ถูกตัดออกแล้ว -->
      <section class="card map-overview-card">
        <div v-if="overviewState === 'error'" class="card error-box" role="alert">
          <p>{{ overviewError || t('ไม่สามารถโหลดข้อมูลได้ ลองใหม่อีกครั้ง') }}</p>
          <button type="button" class="retry-btn" @click="loadOverview">{{ t('ลองอีกครั้ง') }}</button>
        </div>
        <div class="map-card-inner">
          <div ref="mapEl" class="leaflet-container-el"></div>
          <div v-if="overviewState === 'loading'" class="map-loading-overlay">{{ t('กำลังโหลดข้อมูล...') }}</div>
          <button v-if="focusedProvince" type="button" class="map-back-btn map-back-btn-float" @click="clearProvinceFocus">{{ t('← ซูมออก') }}</button>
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
        <div class="col-primary">
          <!-- คำเตือนฝุ่นสูง: สูงเกินไปสำหรับใคร ถึงเมื่อไหร่ และหมายเหตุข้อจำกัดของโมเดล (สิ่งที่ควรทำอยู่ในการ์ด
               "คำแนะนำวันนี้" ไม่ใส่ซ้ำที่นี่) เต็มเสมอ ไม่พับ ไม่รวมกับ banner อื่น เพราะเป็นเรื่องความปลอดภัย -->
          <div v-if="riskAlertText" class="banner banner-warn" role="alert">
            <TriangleAlert :size="22" :stroke-width="2" aria-hidden="true" />
            <div>
              <div class="banner-title">{{ riskAlertText.title }}</div>
              <div class="banner-text">{{ riskAlertText.sub }}</div>
              <button v-if="riskAlertText.laterCount" type="button" class="risk-later-link" @click="jumpToLaterRisk">
                {{ t('ดูช่วงเสี่ยงอีก {n} ช่วง', { n: riskAlertText.laterCount }) }} ›
              </button>
              <div class="banner-note">{{ t(RISK_ALERT_NOTE) }}</div>
            </div>
          </div>

          <!-- รวม banner คุณภาพข้อมูล 4 กล่องเดิม (สถานีขัดข้อง/ใช้ค่าประมาณ/ข้อมูลสำรอง/ชั่วโมงคงที่) เป็นกล่องเดียว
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

          <!-- แนวโน้มฝุ่นจะดีขึ้น (ข่าวดี) — แสดงได้แม้มีคำเตือนฝุ่นสูงหรือ banner คุณภาพข้อมูลอยู่ด้วย ไม่ขัดกัน
               วางไว้ท้ายสุดตามลำดับความสำคัญที่ตกลงกัน ให้รายการจบด้วยข่าวดีเมื่อมี ไม่ใช่คำเตือนค้างอยู่ -->
          <div v-if="trendDirection === 'down'" class="banner" :class="trendAtRisk ? 'banner-info' : 'banner-good'">
            <Sparkles :size="22" :stroke-width="2" aria-hidden="true" />
            <div class="banner-text">{{ improvingTrendMessage }}</div>
          </div>

          <!-- การ์ดหลัก: ค่า PM2.5 ตอนนี้ -->
          <section class="hero" :aria-label="t('PM2.5 ตอนนี้')">
            <div class="hero-head">
              <span class="hero-label">{{ t('PM2.5 ตอนนี้') }}<span v-if="dataQuality.input_imputed" class="estimate-tag">{{ t('ค่าประมาณ') }}</span></span>
              <span v-if="SHOW_UPDATED_LABEL && updatedLabel" class="hero-updated">{{ t('อัปเดต {time}', { time: updatedLabel }) }}</span>
            </div>
            <div class="pm-value-row">
              <span class="pm-value">{{ current.pm25 }}</span>
              <span class="pm-unit">µg/m³</span>
            </div>
            <div class="level-chip" :class="statusClass(current.status)">
              <component :is="moodIconFor(current.status)" :size="28" :stroke-width="2" class="level-icon" />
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
                <ThermometerSun :size="20" :stroke-width="2" aria-hidden="true" />
                <div class="stat-tile-value">{{ currentWeather.temp_c }}°C</div>
                <div class="stat-tile-label">{{ t('อุณหภูมิ') }}</div>
              </div>
              <div class="stat-tile">
                <Droplets :size="20" :stroke-width="2" aria-hidden="true" />
                <div class="stat-tile-value">{{ currentWeather.humidity_pct }}%</div>
                <div class="stat-tile-label">{{ t('ความชื้น') }}</div>
              </div>
              <div class="stat-tile">
                <Wind :size="20" :stroke-width="2" aria-hidden="true" />
                <div class="stat-tile-value">{{ currentWeather.wind_speed_kmh }} {{ t('กม./ชม.') }}</div>
                <div class="stat-tile-label">{{ t('ลม') }}</div>
              </div>
            </div>
          </section>

          <!-- คำแนะนำวันนี้ แทนประโยค hero-advice เดิมใต้ค่า PM2.5 -->
          <DailyAdviceCard v-if="adviceIds" :ids="adviceIds" :risk-group="riskGroup" />

          <!-- สรุปวันนี้ -->
          <section v-if="SHOW_EXTRA_CARDS" class="card">
            <!-- แถวหัวการ์ด: ชื่อการ์ดชิดซ้าย ปุ่มสลับแหล่งสรุปชิดขวา (ช่วงเทียบสองโมเดล ชั่วคราว)
                 ปิดการเทียบที่ backend (dailySummaryLocal = null) ปุ่มหายไป เหลือหัวการ์ดแบบเดิม -->
            <div class="summary-head">
              <div class="summary-eyebrow">
                <Sparkles :size="18" :stroke-width="2" aria-hidden="true" />
                <!-- เวลาที่สร้างสรุปจริงจาก backend ยังไม่มีสรุปหรือไม่รู้เวลาก็ไม่ใส่เวลา -->
                <span v-if="dailySummary.generated_at_th && !localSummaryShown">{{ t('สรุปวันนี้ · อัปเดต {time}', { time: clock(dailySummary.generated_at_th) }) }}</span>
                <span v-else>{{ t('สรุปวันนี้') }}</span>
              </div>
              <div v-if="localSummaryShown" class="summary-switch" role="group" :aria-label="t('แหล่งที่สร้างสรุป')">
                <button
                  v-for="s in SUMMARY_SOURCES"
                  :key="s.id"
                  type="button"
                  :aria-pressed="summarySource === s.id"
                  @click="setSummarySource(s.id)"
                >{{ s.label }}</button>
              </div>
            </div>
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
            <!-- สรุปรายวันสร้างโดย Gemini เป็นภาษาไทยอย่างเดียว (การแปลรอบนี้ทำแค่ UI) -->
            <p v-if="isEn()" class="disclaimer-text">Daily summary is available in Thai only.</p>
            <!-- ข้อความเตือนทางการแพทย์ แยกจากเนื้อหาสรุปด้วยเส้นคั่นกับไอคอน ให้อ่านออกชัดว่าเป็นหมายเหตุ
                 แต่ไม่จางจนมองข้าม และไม่เด่นแข่งกับข้อความสรุป -->
            <p class="medical-disclaimer">
              <Info :size="15" :stroke-width="2" aria-hidden="true" />
              <span>{{ t('คำแนะนำนี้เป็นข้อมูลประกอบการวางแผนกิจกรรม ไม่ใช่คำวินิจฉัยหรือคำแนะนำทางการแพทย์ ผู้มีโรคประจำตัวควรปฏิบัติตามคำแนะนำของบุคลากรทางการแพทย์') }}</span>
            </p>
          </section>
        </div>

        <div class="col-secondary">
          <!-- พยากรณ์อากาศรายชั่วโมง: การ์ดกับกราฟเส้น เลื่อนดูได้ทั้งย้อนหลัง 24 ชม. และล่วงหน้า 24 ชม. -->
          <section class="card chart-card">
            <div class="card-head chart-head">
              <h2>{{ t('พยากรณ์รายชั่วโมง') }}</h2>
              <!-- ช่วงที่ฝุ่นต่ำที่สุดใน 24 ชม. ข้างหน้า (เดิมเป็นการ์ดแยกใต้คำแนะนำวันนี้ ทั้งการ์ดมีข้อมูลบรรทัดเดียว)
                   อยู่ในแถวหัวการ์ดชิดขวา แตะแล้วเลื่อนแถบไปที่ชั่วโมงนั้น จอแคบตกลงไปบรรทัดใต้หัวข้อ -->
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
                  :aria-label="t('ฝุ่นต่ำสุด {time} · {pm} µg/m³', { time: (lowestIsTomorrow ? t('พรุ่งนี้') + ' ' : '') + clock(topBestTime.display_time), pm: topBestTime.pm25 })"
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
                    <component :is="weatherIconFor(point.weather_code)" :size="20" :stroke-width="1.8" class="hour-card-icon" />
                    <span class="hour-card-pm25">{{ point.pm25 ?? "-" }}</span>
                    <span v-if="i === lowestIdx" class="hour-card-lowest-tag">{{ t('ต่ำสุด') }}</span>
                    <span v-if="riskIdxSet.has(i)" class="hour-card-risk-tag">{{ t('เสี่ยง') }}</span>
                    <span v-if="i === tomorrowStartIdx" class="hour-card-day-tag">{{ t('พรุ่งนี้') }}</span>
                  </button>
                </div>
                <svg ref="chartEl" class="weather-chart-svg"></svg>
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
              {{ t('พื้นที่แรเงา = ช่วงเวลาที่ผ่านไปแล้ว (ค่าจริง ไม่ใช่พยากรณ์) · เส้นประตั้งตรงกลาง = เวลาปัจจุบัน ("ตอนนี้") · จุดบนเส้นที่ใหญ่กว่าจุดอื่น = ชั่วโมงที่กำลังดูอยู่') }}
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
                <div v-if="selectedPoint.is_forecast && !selectedPoint.is_gap_fill" class="shap-block">
                  <button
                    type="button"
                    class="shap-toggle shap-reveal-btn"
                    :aria-expanded="shapPanelOpen"
                    @click="shapPanelOpen = !shapPanelOpen"
                  >
                    <ChevronDown :size="14" :stroke-width="2.5" :class="{ 'shap-reveal-icon-open': shapPanelOpen }" />
                    {{ shapPanelOpen ? t("ซ่อนปัจจัยที่มีผล") : t("ดูปัจจัยที่มีผลต่อค่าพยากรณ์นี้") }}
                  </button>
                  <template v-if="shapPanelOpen">
                    <div v-if="shapLoading" class="shap-loading">{{ t('กำลังวิเคราะห์ปัจจัย...') }}</div>
                    <div v-else-if="shapResult?.model_used === 'naive_fallback'" class="shap-loading">
                      {{ t('ชั่วโมงนี้ใช้ค่าคงที่ล่าสุดแทนการพยากรณ์ จึงไม่มีปัจจัยให้วิเคราะห์') }}
                    </div>
                    <template v-else-if="shapResult?.factors?.length">
                      <div class="shap-label">{{ t('ปัจจัยที่มีอิทธิพลต่อค่าพยากรณ์นี้มากที่สุด') }}</div>
                      <ul class="shap-list">
                        <li v-for="f in shapFactorsShown" :key="f.feature" class="shap-item">
                          <component
                            :is="f.direction === 'up' ? TrendingUp : TrendingDown"
                            :size="14" :stroke-width="2.5"
                            :class="f.direction === 'up' ? 'shap-up' : 'shap-down'"
                          />
                          <span class="shap-item-name">{{ f.narrative_th }}</span>
                          <span class="shap-item-val" :class="f.direction === 'up' ? 'shap-up' : 'shap-down'">
                            {{ f.shap_value > 0 ? "+" : "" }}{{ f.shap_value.toFixed(2) }} µg/m³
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
                  </template>
                </div>
              </template>
              <div v-else class="bar-detail-empty">{{ t('แตะชั่วโมงที่ต้องการ เพื่อดูรายละเอียด') }}</div>
            </div>
          </section>

          <!-- ความเสี่ยงตามกิจกรรมของคุณ -->
          <section v-if="SHOW_EXTRA_CARDS" class="card">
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
                @click="setActivity(level)"
              >
                <component :is="activityIconFor(level)" :size="20" :stroke-width="2" aria-hidden="true" />
                <span class="segmented-label">{{ t(level) }}</span>
                <span class="segmented-examples">
                  <span v-for="ex in ACTIVITY_EXAMPLES[level]" :key="ex">● {{ t(ex) }}</span>
                </span>
              </button>
            </div>
            <div class="level-chip-lg" :class="statusClass(currentRiskScore.level)">
              <span class="level-icon-badge">
                <component :is="moodIconFor(currentRiskScore.level)" :size="24" :stroke-width="2" class="level-icon-lg" />
              </span>
              <div>
                <div class="level-name-lg">{{ t(currentRiskScore.level) || "-" }}</div>
                <div class="level-score-sm">{{ t('{score} จาก 100 คะแนน', { score: currentRiskScore.score ?? "-" }) }}</div>
              </div>
            </div>
            <div class="gauge-track" aria-hidden="true">
              <span
                v-for="(l, i) in PM25_LEVELS"
                :key="l.status"
                class="gauge-seg"
                :class="{ 'gauge-seg-active': i === riskLevelIndex }"
                :style="{ background: `var(${l.cssVar})` }"
              ></span>
              <span class="gauge-marker" :style="{ left: (currentRiskScore.score ?? 0) + '%' }"></span>
            </div>
            <div class="gauge-ends"><span>{{ t('ปลอดภัย') }}</span><span>{{ t('เสี่ยงสูง') }}</span></div>
            <p class="risk-advice">{{ currentRiskAdvice }}</p>
            <template v-if="bestActivityTimes.length">
              <div class="risk-sublabel">{{ t('ช่วงเวลาที่เหมาะกับกิจกรรมนี้มากที่สุด') }}</div>
              <ol class="best-list">
                <li v-for="point in bestActivityTimes" :key="point.display_time" class="best-row">
                  <span class="best-dot" :class="statusClass(point.riskLevel)"></span>
                  <span class="best-time">{{ clock(point.display_time) }}</span>
                </li>
              </ol>
            </template>
          </section>
        </div>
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
.col-primary, .col-secondary { display: flex; flex-direction: column; gap: 16px; min-width: 0; }

@media (min-width: 960px) {
  .layout { display: grid; grid-template-columns: 420px minmax(0, 1fr); gap: 20px; align-items: start; }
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
  background: var(--hero-bg);
  color: var(--hero-ink);
  border-radius: 32px;
  padding: 24px 22px 22px;
  display: flex;
  flex-direction: column;
  gap: 16px;
  transition: background 0.4s ease, color 0.4s ease;
}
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
.pm-value-row { display: flex; align-items: flex-end; gap: 8px; line-height: 1; }
.pm-value {
  font-family: var(--font-display);
  font-weight: 600;
  font-size: 6rem;
  letter-spacing: -0.02em;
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
  transition: left 0.5s ease;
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
.stat-tile-value { font-size: 1.1rem; font-weight: 600; color: var(--ink); }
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

.weather-chart-svg { display: block; margin-top: 4px; }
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
.shap-up { color: var(--bad); flex-shrink: 0; }
.shap-down { color: var(--good); flex-shrink: 0; }

.shap-list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 7px; }
.shap-item { display: flex; align-items: center; gap: 6px; font-size: 0.85rem; }
.shap-item-name { flex: 1; min-width: 0; }
.shap-item-val { font-size: 0.78rem; font-variant-numeric: tabular-nums; flex-shrink: 0; }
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
.shap-reveal-btn :deep(svg) { transition: transform 0.15s ease; }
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
.segmented-btn:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.segmented-label { font-size: 0.92rem; font-weight: 600; }
.segmented-examples { display: flex; flex-direction: column; gap: 3px; align-items: center; }
.segmented-examples span { font-size: 0.7rem; line-height: 1.2; white-space: nowrap; }
/* ปุ่มที่ไม่ได้เลือก: ไอคอนกับชื่อระดับใช้ var(--ink) ทั้งสองธีม เดิมได้ var(--muted) จาก .segmented-btn
   ซึ่งจางจนกลืนกับพื้น var(--track) ส่วนตัวอย่างกิจกรรมยังเป็น var(--muted) ตามเดิม (ได้จาก .segmented-btn อยู่แล้ว) */
.segmented-btn:not(.active) .segmented-label,
.segmented-btn:not(.active) svg {
  color: var(--ink);
}
/* เกจ์ความเสี่ยงของกิจกรรม หน้าตาเหมือน .level-chip/.scale ของการ์ด PM2.5 ตอนนี้ด้านบน
   ผู้ใช้จะอ่านสองการ์ดได้แบบเดียวกัน คะแนน 0/20/40/60/80/100 ตรงกับขอบ PM25_LEVELS ทั้ง 5 ช่วงพอดี
   (ดู riskLevelIndex) จึงใช้ currentRiskScore.score เป็นตำแหน่ง % บนแถบได้เลย ไม่ต้องคิดแบบ scaleMarkerPct() */
.level-chip-lg {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 12px 14px;
  border-radius: 18px;
  background: var(--track);
  margin-bottom: 4px;
}
.level-icon-badge {
  flex-shrink: 0;
  width: 42px;
  height: 42px;
  border-radius: 50%;
  background: var(--card);
  display: flex;
  align-items: center;
  justify-content: center;
}
.status-excellent .level-icon-lg { color: var(--excellent); }
.status-good .level-icon-lg { color: var(--good); }
.status-moderate .level-icon-lg { color: var(--moderate); }
.status-unhealthy .level-icon-lg { color: var(--unhealthy); }
.status-bad .level-icon-lg { color: var(--bad); }
.level-name-lg { font-size: 1.05rem; font-weight: 600; line-height: 1.3; }
.level-score-sm { font-size: 0.8rem; color: var(--muted); margin-top: 1px; }
.gauge-track { position: relative; display: flex; gap: 4px; padding: 8px 0; }
.gauge-seg { flex: 1; height: 8px; border-radius: 4px; opacity: 0.35; }
.gauge-seg-active { opacity: 1; }
.gauge-marker {
  position: absolute;
  top: 50%;
  width: 16px;
  height: 16px;
  margin-left: -8px;
  border-radius: 50%;
  background: var(--card);
  border: 3px solid var(--ink);
  transform: translateY(-50%);
  transition: left 0.5s ease;
}
.gauge-ends { display: flex; justify-content: space-between; font-size: 0.75rem; color: var(--muted); margin-top: 5px; }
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

/* สรุปวันนี้ */
.summary-eyebrow { display: flex; align-items: center; gap: 8px; color: var(--muted); font-size: 0.8rem; font-weight: 500; }
.summary-value { font-family: var(--font-display); font-weight: 600; font-size: 2rem; line-height: 1.2; margin: 8px 0; }
/* margin-left: ช่องว่างใน span ที่ฟอนต์ 0.85rem แคบไป ดูติดกับตัวเลขใหญ่ */
.summary-unit { font-family: var(--font-sans); font-weight: 400; font-size: 0.85rem; color: var(--muted); margin-left: 0.3em; }
.summary-text { margin: 0; font-size: 0.95rem; line-height: 1.6; }
/* ช่วงเทียบสองโมเดล: ปุ่มสลับแบบแคปซูลมุมขวาบน (หน้าตาเดียวกับ .range-seg ในหน้าเทียบผล) แล้วแสดงทีละแหล่ง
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
  .hero, .scale-marker, .bar, .bar-range-cap { transition: none; }
  .skeleton { animation: none; }
  .fade-enter-active, .fade-leave-active { transition: none; }
  .dq-toggle :deep(svg) { transition: none; }
}

/* ===== แผนที่ภาพรวมทั้งภาค (CSS ย้ายมาจาก MapView.vue ปรับให้ใช้สีของหน้านี้) ===== */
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

@media (max-width: 600px) {
  .leaflet-container-el { height: 240px; }
}
</style>
