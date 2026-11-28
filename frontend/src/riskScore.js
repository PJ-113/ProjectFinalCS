import { reactive } from 'vue'
import { t } from './i18n'

// Personalized Risk Score เก็บกิจกรรมที่ผู้ใช้เลือกล่าสุดไว้ใน localStorage
// ค่า offset/breakpoint ของสูตรมาจาก risk_score_config ที่ /api/forecast ส่งมา
export const ACTIVITY_LEVELS = ['เบา', 'ปานกลาง', 'หนัก']

// ตัวอย่างกิจกรรมระดับละ 2 อย่าง แสดงในปุ่มเลือกความหนัก ให้นึกออกเร็วว่าระดับไหนคือกิจกรรมแบบไหน
// (เดิมมีแค่ "เบา/ปานกลาง/หนัก" ซึ่งไม่ชัดว่าหมายถึงอะไร)
export const ACTIVITY_EXAMPLES = {
  เบา: ['เดินเล่น', 'รดน้ำต้นไม้'],
  ปานกลาง: ['ปั่นจักรยาน', 'เต้นแอโรบิก'],
  หนัก: ['วิ่ง', 'ออกกำลังกายหนัก'],
}

const STORAGE_KEY = 'pm25_activity_intensity'

function loadStoredActivity() {
  const stored = localStorage.getItem(STORAGE_KEY)
  return ACTIVITY_LEVELS.includes(stored) ? stored : 'ปานกลาง'
}

export const riskScoreState = reactive({
  activity: loadStoredActivity(),
})

export function setActivity(level) {
  if (!ACTIVITY_LEVELS.includes(level)) return
  riskScoreState.activity = level
  localStorage.setItem(STORAGE_KEY, level)
}

// ระดับเดียวกับ PM25_LEVELS ใน app.py (มาตรฐาน คพ. 2566) ชื่อต้องตรงกับที่ _classify_pm25_level() ส่งมาทุกตัวอักษร
const LEVEL_BOUNDARIES = [
  [15, 'ดีมาก'],
  [25, 'ดี'],
  [37.5, 'ปานกลาง'],
  [75, 'เริ่มมีผลกระทบต่อสุขภาพ'],
  [Infinity, 'มีผลกระทบต่อสุขภาพ'],
]

function classifyLevel(value) {
  for (const [threshold, name] of LEVEL_BOUNDARIES) {
    if (value <= threshold) return name
  }
  return LEVEL_BOUNDARIES[LEVEL_BOUNDARIES.length - 1][1]
}

// สูตรเดียวกับ compute_risk_score() ใน app.py (linear interpolation)
// offset/breakpoint มาจาก config ที่ backend ส่งมา
export function computeRiskScore(pm25, config, activity) {
  if (pm25 == null || !config) return { score: null, level: '', effective_pm25: null }
  const activityOffset = config.activity_offsets[activity] ?? 0
  const effective = pm25 - config.risk_group_offset - activityOffset
  const breakpoints = config.breakpoints
  const cap = breakpoints[breakpoints.length - 1][0]
  const clamped = Math.max(0, Math.min(effective, cap))

  let score = breakpoints[breakpoints.length - 1][1]
  for (let i = 0; i < breakpoints.length - 1; i++) {
    const [x0, y0] = breakpoints[i]
    const [x1, y1] = breakpoints[i + 1]
    if (clamped <= x1) {
      score = y0 + ((y1 - y0) * (clamped - x0)) / (x1 - x0)
      break
    }
  }

  return {
    score: Math.round(score),
    level: classifyLevel(effective),
    effective_pm25: Math.round(effective * 10) / 10,
  }
}

// คำแนะนำสั้นๆ ต่อท้ายคะแนน ไม่ขึ้นต้นด้วย "ความเสี่ยง<ระดับ>" เพราะ .level-name-lg แสดงอยู่ข้างบนแล้ว
// (ก่อนมีเกจ์สี ข้อความนี้อยู่เดี่ยวๆ เลยต้องบอกระดับในตัวเอง)
const RISK_SCORE_ADVICE = {
  ดีมาก: 'ทำกิจกรรมได้ตามปกติ',
  ดี: 'ทำกิจกรรมได้ตามปกติ',
  ปานกลาง: 'ทำกิจกรรมได้แต่ควรสังเกตอาการตนเอง',
  เริ่มมีผลกระทบต่อสุขภาพ: 'ควรลดความหนักของกิจกรรมลงกว่าปกติ',
  มีผลกระทบต่อสุขภาพ: 'ควรเลี่ยงกิจกรรมนี้ในช่วงนี้',
}

export function riskScoreAdvice(level) {
  return t(RISK_SCORE_ADVICE[level] || '')
}
