// ระดับและสีของ PM2.5 ตรงกับ PM25_LEVELS ใน app.py (มาตรฐาน คพ. 2566) ใช้ร่วมกันหลายหน้า
// ชื่อสถานะต้องตรงกับที่ pm25_status() ส่งมาทุกตัวอักษร

export const PM25_LEVELS = [
  { max: 15, status: "ดีมาก", cssVar: "--excellent", statusClass: "status-excellent", hex: "#3b82f6" },
  { max: 25, status: "ดี", cssVar: "--good", statusClass: "status-good", hex: "#22c55e" },
  { max: 37.5, status: "ปานกลาง", cssVar: "--moderate", statusClass: "status-moderate", hex: "#eab308" },
  { max: 75, status: "เริ่มมีผลกระทบต่อสุขภาพ", cssVar: "--unhealthy", statusClass: "status-unhealthy", hex: "#f97316" },
  { max: Infinity, status: "มีผลกระทบต่อสุขภาพ", cssVar: "--bad", statusClass: "status-bad", hex: "#ef4444" },
];

function levelForPm25(pm25) {
  return PM25_LEVELS.find((l) => pm25 <= l.max) || PM25_LEVELS[PM25_LEVELS.length - 1];
}

export function levelIndex(pm25) {
  const i = PM25_LEVELS.findIndex((l) => pm25 <= l.max);
  return i === -1 ? PM25_LEVELS.length - 1 : i;
}

// ตำแหน่ง (0-100%) ของตัวชี้บนแถบสเกล 5 ช่องเท่ากัน ตำแหน่งในช่องคิดตามสัดส่วนในช่วงของระดับนั้น
// ระดับสุดท้าย (>75) ไม่มีเพดาน ใช้ 75-125 เป็นช่วงแสดงผล ค่าที่เกินจะชิดขวาสุด
const SCALE_LOWS = [0, 15, 25, 37.5, 75];
const SCALE_HIGHS = [15, 25, 37.5, 75, 125];
export function scaleMarkerPct(pm25) {
  if (pm25 == null || Number.isNaN(Number(pm25))) return 0;
  const i = levelIndex(pm25);
  const frac = Math.min(Math.max((pm25 - SCALE_LOWS[i]) / (SCALE_HIGHS[i] - SCALE_LOWS[i]), 0), 1);
  return ((i + frac) / PM25_LEVELS.length) * 100;
}

import { t } from "./i18n";

// คำแนะนำสั้นๆ ใต้ค่า PM2.5 ตอนนี้ ตามระดับที่ backend ส่งมา
const ADVICE_BY_STATUS = {
  ดีมาก: "อากาศดีมาก ทำกิจกรรมกลางแจ้งได้ตามปกติ",
  ดี: "อากาศดี ทำกิจกรรมกลางแจ้งได้ตามปกติ",
  ปานกลาง: "อากาศพอใช้ กลุ่มเสี่ยงควรลดกิจกรรมกลางแจ้งที่ใช้แรงมากเป็นเวลานาน",
  เริ่มมีผลกระทบต่อสุขภาพ: "ควรลดกิจกรรมกลางแจ้ง กลุ่มเสี่ยงควรสวมหน้ากากป้องกันฝุ่นเมื่อออกนอกอาคาร",
  มีผลกระทบต่อสุขภาพ: "หลีกเลี่ยงกิจกรรมกลางแจ้ง และสวมหน้ากาก N95 หากจำเป็นต้องออกนอกอาคาร",
};
export function adviceForStatus(status) {
  return t(ADVICE_BY_STATUS[status] || "");
}

// ค่า pm25 -> ชื่อตัวแปรสี CSS (--excellent/--good/--moderate/--unhealthy/--bad)
export function severityVar(pm25) {
  return levelForPm25(pm25).cssVar;
}

// ชื่อระดับภาษาไทย (เช่น current.status จาก /api/forecast) -> ชื่อ class CSS
export function statusClass(status) {
  const level = PM25_LEVELS.find((l) => l.status === status);
  return level ? level.statusClass : "status-bad";
}

// ค่า pm25 -> สี hex ใช้ตอนต้องการสีจริงๆ เช่น fillColor ของ Leaflet circleMarker
export function severityHex(pm25) {
  return levelForPm25(pm25).hex;
}
