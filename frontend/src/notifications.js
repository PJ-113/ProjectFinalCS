import { reactive } from 'vue'
import { provinceState } from './provinces'
import { t, isEn, clock } from './i18n'

// สถานะการแจ้งเตือนที่ใช้ร่วมกันระหว่างกระดิ่ง (AppHeader) กับการ์ดและแบนเนอร์เตือนในหน้าพยากรณ์
export const notificationState = reactive({
  status: 'idle', // 'idle' | 'loading' | 'ready' | 'error'
  highPollutionRisk: false,
  riskGroup: 'ทั่วไป',
  riskHorizons: [],
  fallbackHorizons: [],
  currentPm25: null,
  currentStatus: '',
  // ใกล้ถึงช่วงเสี่ยงแล้ว
  riskImminent: false,
  minRiskHorizon: null,
  minRiskHorizonPm25: null,
  minRiskHorizonDisplayTime: null,
  // คำเตือนฝุ่นสูงแบบรวม (risk_alert_for() ใน app.py) null = ไม่เสี่ยง
  riskAlert: null,
  // ระดับฝุ่นเปลี่ยนในรอบล่าสุด null = ไม่เปลี่ยน
  transition: null,
  // แนวโน้มฝุ่นจะดีขึ้น
  trendDirection: null,
  trendPeriod: null,
  // สถานีเงียบนานผิดปกติ ตั้งค่าเฉพาะใน fetchHomeProvinceStatus() (ดูเหตุผลที่นั่น)
  dataStale: null,
  staleHours: null,
})

const WARNING_ADVICE_BY_RISK_GROUP = {
  ทั่วไป: 'โปรดระมัดระวังเพิ่มเติม',
  'เด็ก-ผู้สูงอายุ': 'กลุ่มเด็ก/ผู้สูงอายุควรหลีกเลี่ยงกิจกรรมกลางแจ้งเป็นเวลานานและระมัดระวังเป็นพิเศษ',
  มีโรคประจำตัว: 'ผู้มีโรคประจำตัวทางเดินหายใจควรหลีกเลี่ยงกิจกรรมกลางแจ้งและเตรียมอุปกรณ์ป้องกัน',
}

// คำเรียกกลุ่มเสี่ยงที่ขึ้นต้นคำเตือน ("{who} ควรระวังฝุ่นตอนนี้") ต้องตรงกับ _RISK_WHO_TH ใน app.py
const RISK_WHO = { ทั่วไป: 'ทุกคน', 'เด็ก-ผู้สูงอายุ': 'เด็กและผู้สูงอายุ', มีโรคประจำตัว: 'ผู้มีโรคประจำตัว' }

// หมายเหตุเรื่องข้อจำกัดของโมเดล แสดงใต้คำเตือนฝุ่นสูงเท่านั้น (แบนเนอร์หน้าแรกกับกระดิ่ง ไม่ใส่ใน push)
export const RISK_ALERT_NOTE = 'ช่วงฝุ่นสูง ค่าพยากรณ์อาจต่ำกว่าความจริงเล็กน้อย'

// คำเตือนฝุ่นสูงแบบรวม แทน buildWarningMessage กับ buildImminentRiskMessage ที่เคยขึ้นคู่กัน
// บอกว่าใครควรระวังและถึงเมื่อไหร่ ไม่ใช้คำว่า "เกณฑ์" เพราะจะสับสนกับป้ายระดับมาตรฐาน
// หัวข้อ "{กลุ่ม} ควรระวังฝุ่นตอนนี้" ผู้ใช้เลือกเอง แทน "ฝุ่นตอนนี้สูงเกินไปสำหรับ…" ที่อ่านแล้วเหมือนแปลมา
// alert คือ risk_alert จาก /api/forecast หรือ /api/notifications/status คืนค่า { title, sub }
// ต้องตรงกับ risk_alert_text_th() ใน app.py (ข้อความ Web Push)
export function buildRiskAlert(alert, riskGroup) {
  const who = t(RISK_WHO[riskGroup] || RISK_WHO['ทั่วไป'])
  const title = alert.now
    ? t('{who} ควรระวังฝุ่นตอนนี้', { who })
    : t('{who} ควรระวังฝุ่นตั้งแต่ {time} (อีก {h} ชม.)', {
        h: alert.start_horizon,
        time: clock(alert.start_display_time),
        who,
      })
  let sub
  if (alert.through_window_end) sub = t('คาดว่าจะสูงแบบนี้ตลอด 24 ชม. ข้างหน้า')
  else if (alert.until_display_time) sub = t('คาดว่าจะสูงแบบนี้ไปจนถึงประมาณ {time}', { time: clock(alert.until_display_time) })
  else sub = t('คาดว่าจะลดลงภายในชั่วโมงหน้า')
  return { title, sub }
}

// ใช้ใน ForecastView (หน้าเก่า ไม่อยู่ในเมนูแล้ว) หน้าแรกกับกระดิ่งเปลี่ยนไปใช้ buildRiskAlert แล้ว
export function buildWarningMessage(riskGroup) {
  const advice = WARNING_ADVICE_BY_RISK_GROUP[riskGroup] || WARNING_ADVICE_BY_RISK_GROUP['ทั่วไป']
  return t('ช่วงนี้ PM2.5 อยู่ในระดับสูง ค่าพยากรณ์อาจต่ำกว่าความจริงเล็กน้อยในช่วงมลพิษสูง {advice}', { advice: t(advice) })
}

// ระดับฝุ่นเปลี่ยน: transition คือ { from_level, to_level, from_pm25, to_pm25, direction, levels_moved }
// จาก backend ไม่ขึ้นกับกลุ่มเสี่ยง จึงไม่ต้องมีข้อความแยกต่อกลุ่มแบบ buildWarningMessage
// ขึ้นต้นด้วยสรุปเป็นภาษาพูดก่อน (แย่ลง/ดีขึ้น เล็กน้อย/มาก ตาม levels_moved) แล้วตามด้วย "จาก X เป็น Y"
// ใส่แค่ค่า PM2.5 ล่าสุด (to_pm25) ไม่ใส่ from_pm25 เพราะข้อความยาวจนตัดบรรทัดไม่สวย
// (ผู้ใช้เลือกตัดค่าก่อนหน้าออก แทนการเปลี่ยนวิธีตัดบรรทัด)
export function buildLevelTransitionMessage(transition) {
  const directionWord = transition.direction === 'worse' ? 'แย่ลง' : 'ดีขึ้น'
  const magnitude = transition.levels_moved >= 2 ? 'มาก' : 'เล็กน้อย'
  // แปลทั้งวลีหัว ("อากาศแย่ลงมาก" และอีก 3 แบบ) ไม่แปลทีละคำ เพราะไทยกับอังกฤษเรียงคำไม่เหมือนกัน
  return t('{head} จาก "{from}" เป็น "{to}" ({pm} µg/m³)', {
    head: t(`อากาศ${directionWord}${magnitude}`),
    from: t(transition.from_level),
    to: t(transition.to_level),
    pm: transition.to_pm25,
  })
}

// ใกล้ถึงช่วงเสี่ยงแล้ว: เขียนสั้น ตรงประเด็น ไม่มีคำแนะนำหรืออีโมจิ (ตั้งใจให้ต่างจาก 3 แบบอื่น)
// item ต้องมี min_risk_horizon, min_risk_horizon_pm25 และ min_risk_horizon_display_time
// backend คิดเวลาให้ตรงกับกราฟหลักไว้แล้ว ฝั่งนี้ไม่ต้องแปลง horizon เป็นเวลาเอง
// ใช้ได้ทั้งกับ notificationState (fetchForecast()/fetchHomeProvinceStatus()) และ item ใน notificationHistory.items
// เพราะมี field ชุดนี้เหมือนกัน
export function buildImminentRiskMessage(item) {
  return t('ฝุ่นจะเกินเกณฑ์ {time} น. (อีก {h} ชม.) คาดการณ์ {pm} µg/m³', {
    time: item.min_risk_horizon_display_time,
    h: item.min_risk_horizon,
    pm: item.min_risk_horizon_pm25,
  })
}

// แนวโน้มฝุ่นจะดีขึ้น (ข่าวดี) เรียกเฉพาะตอน trend_direction === "down"
export function buildImprovingTrendMessage(trendPeriod) {
  return t('แนวโน้มช่วง{period}ฝุ่นจะลดลง', { period: t(trendPeriod) })
}

// สถานีเงียบนานผิดปกติ
export function buildStationSilenceMessage(staleHours) {
  return t('ไม่มีข้อมูลสถานีใหม่มา {n} ชั่วโมงแล้ว', { n: Math.round(staleHours) })
}

let _fetchPromise = null

// /api/forecast ทำงานหนัก (เรียก API ข้างนอก รันโมเดล บางทีก็เรียก Gemini)
// จึงเก็บ promise ไว้ใช้ร่วมกัน กันยิงซ้ำตอน AppHeader กับหน้าพยากรณ์ mount พร้อมกัน
export async function fetchForecast() {
  if (_fetchPromise) return _fetchPromise
  notificationState.status = 'loading'
  _fetchPromise = (async () => {
    const res = await fetch(`/api/forecast?province=${provinceState.selected}`)
    if (!res.ok) {
      const body = await res.json().catch(() => ({}))
      const err = new Error(body.error || `Server error (${res.status})`)
      err.dataUnavailable = Boolean(body.data_unavailable) // 503 = สถานีของจังหวัดนี้ไม่มีข้อมูลเลย ไม่ใช่ server พัง
      throw err
    }
    const data = await res.json()
    notificationState.highPollutionRisk = data.high_pollution_risk
    notificationState.riskGroup = data.risk_group || 'ทั่วไป'
    notificationState.riskHorizons = data.risk_horizons || []
    notificationState.fallbackHorizons = data.fallback_triggered_horizons || []
    notificationState.currentPm25 = data.current?.pm25 ?? null
    notificationState.currentStatus = data.current?.status ?? ''
    notificationState.riskImminent = data.risk_imminent || false
    notificationState.riskAlert = data.risk_alert ?? null
    notificationState.transition = data.transition ?? null
    notificationState.minRiskHorizon = data.min_risk_horizon ?? null
    notificationState.minRiskHorizonPm25 = data.min_risk_horizon_pm25 ?? null
    notificationState.minRiskHorizonDisplayTime = data.min_risk_horizon_display_time ?? null
    notificationState.trendDirection = data.trend_direction ?? null
    notificationState.trendPeriod = data.trend_period ?? null
    notificationState.status = 'ready'
    return data
  })()
  try {
    return await _fetchPromise
  } catch (err) {
    notificationState.status = 'error'
    throw err
  } finally {
    _fetchPromise = null
  }
}

// ดึงแค่ค่า PM2.5 ล่าสุดของจังหวัดเดียว (ไม่สร้าง feature ไม่รันโมเดล ไม่ลง log)
// ใช้ตอนรีเฟรชการ์ด "ตอนนี้" เป็นระยะ ไม่ throw และไม่แตะ notificationState
// ถ้าพลาดคืน null เงียบๆ ให้ผู้เรียกตัดสินใจเองว่าจะทำอะไรต่อ
export async function fetchCurrentPm25(province) {
  try {
    const res = await fetch(`/api/current_pm25?province=${province}`)
    if (!res.ok) return null
    return await res.json()
  } catch {
    return null
  }
}

// เหมือน fetchForecast() แต่ใช้กับจังหวัดหลักของผู้ใช้ (home_province) ผ่าน /api/notifications/status
// ซึ่งอ่านจาก notification_log/prediction_log ล่าสุด ไม่เรียก API สดหรือรันโมเดลซ้ำ
// และไม่ได้ค่าพยากรณ์ 24 ชม. ครบแบบหน้าแรก
export async function fetchHomeProvinceStatus(province) {
  notificationState.status = 'loading'
  try {
    const res = await fetch(`/api/notifications/status?province=${province}`)
    if (!res.ok) {
      const body = await res.json().catch(() => ({}))
      throw new Error(body.error || `Server error (${res.status})`)
    }
    const data = await res.json()
    notificationState.highPollutionRisk = data.high_pollution_risk
    notificationState.riskGroup = data.risk_group || 'ทั่วไป'
    notificationState.riskHorizons = data.risk_horizons || []
    notificationState.fallbackHorizons = data.fallback_horizons || []
    notificationState.currentPm25 = data.current_pm25
    notificationState.currentStatus = data.current_status || ''
    notificationState.riskImminent = data.risk_imminent || false
    notificationState.riskAlert = data.risk_alert ?? null
    notificationState.transition = data.transition ?? null
    notificationState.minRiskHorizon = data.min_risk_horizon ?? null
    notificationState.minRiskHorizonPm25 = data.min_risk_horizon_pm25 ?? null
    notificationState.minRiskHorizonDisplayTime = data.min_risk_horizon_display_time ?? null
    notificationState.trendDirection = data.trend_direction ?? null
    notificationState.trendPeriod = data.trend_period ?? null
    // สถานีเงียบนานผิดปกติ ตั้งค่าที่นี่ที่เดียว ไม่ใช่ใน fetchForecast() เพราะ /api/forecast ไม่ได้ส่งค่านี้มา
    // (หน้าแรกใช้ data_quality.target_stale ของตัวเองใน DashboardMap.vue)
    notificationState.dataStale = data.data_stale ?? null
    notificationState.staleHours = data.stale_hours ?? null
    notificationState.status = 'ready'
    return data
  } catch (err) {
    notificationState.status = 'error'
    throw err
  }
}

// ประวัติการแจ้งเตือน ใช้ endpoint แยกจาก /api/forecast และดึงตอนเปิด dropdown หรือเข้าหน้า /notifications เท่านั้น
export const notificationHistory = reactive({
  status: 'idle', // 'idle' | 'loading' | 'ready' | 'error'
  items: [],
})

// "YYYY-MM-DD HH:MM" (เวลาไทยจาก backend, recorded_at_th) แปลงเป็น Date ตามเวลาเครื่อง ไม่ยุ่งกับ timezone
function parseThaiDateTime(str) {
  const [datePart, timePart] = str.split(' ')
  const [y, m, d] = datePart.split('-').map(Number)
  const [hh, mm] = timePart.split(':').map(Number)
  return new Date(y, m - 1, d, hh, mm)
}

const THAI_MONTHS_ABBR = [
  'ม.ค.', 'ก.พ.', 'มี.ค.', 'เม.ย.', 'พ.ค.', 'มิ.ย.',
  'ก.ค.', 'ส.ค.', 'ก.ย.', 'ต.ค.', 'พ.ย.', 'ธ.ค.',
]
const EN_MONTHS_ABBR = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

function formatHM(date) {
  const hh = String(date.getHours()).padStart(2, '0')
  const mm = String(date.getMinutes()).padStart(2, '0')
  return isEn() ? `${hh}:${mm}` : `${hh}:${mm} น.`
}

// หัวการ์ดประวัติ: "2026-09-23 21:00" จาก backend แปลงเป็น "วันนี้ 21:00 น." / "เมื่อวาน ..." / "23 ก.ย. ..."
// เทียบกับวันที่ปัจจุบันของเบราว์เซอร์
export function formatCardTime(str) {
  const d = parseThaiDateTime(str)
  const now = new Date()
  const yesterday = new Date(now)
  yesterday.setDate(now.getDate() - 1)
  if (d.toDateString() === now.toDateString()) return t('วันนี้ {time}', { time: formatHM(d) })
  if (d.toDateString() === yesterday.toDateString()) return t('เมื่อวาน {time}', { time: formatHM(d) })
  const months = isEn() ? EN_MONTHS_ABBR : THAI_MONTHS_ABBR
  return `${d.getDate()} ${months[d.getMonth()]} ${formatHM(d)}`
}

// รวม horizon ที่ติดกันเป็นช่วงเดียว เช่น [1,2,3,7,8] -> [[1,3],[7,8]]
function groupConsecutive(horizons) {
  const groups = []
  let start = horizons[0]
  let prev = horizons[0]
  for (let i = 1; i < horizons.length; i++) {
    if (horizons[i] === prev + 1) {
      prev = horizons[i]
    } else {
      groups.push([start, prev])
      start = horizons[i]
      prev = horizons[i]
    }
  }
  groups.push([start, prev])
  return groups
}

// horizon (1-24) -> เวลานาฬิกา นับจาก base (เวลาที่บันทึก snapshot)
// แยกออกมาจาก formatRange() เพื่อให้ buildImminentRiskMessage() ที่อยากได้เวลาจุดเดียวใช้ด้วย
function horizonToClockTime(base, h) {
  return new Date(base.getTime() + h * 3600000)
}

// ติดป้าย "พรุ่งนี้" เฉพาะจุดที่ข้ามวันจริง ช่วงละจุดเดียว
// horizon มากสุด 24 ข้ามได้แค่วันเดียว ไม่ต้องมี "มะรืนนี้"
function formatRange(base, start, end) {
  const startDate = horizonToClockTime(base, start)
  const startLabel = startDate.toDateString() === base.toDateString() ? '' : t('พรุ่งนี้') + ' '
  if (start === end) return `${startLabel}${formatHM(startDate)}`
  const endDate = horizonToClockTime(base, end)
  const endLabel = endDate.toDateString() === startDate.toDateString() ? '' : t('พรุ่งนี้') + ' '
  return `${startLabel}${formatHM(startDate)} – ${endLabel}${formatHM(endDate)}`
}

// สรุปประวัติหนึ่งรายการเป็น { headline, ranges, note } ให้ template แสดงเป็นหัวข้อกับ chip
// ใช้ทั้ง dropdown ใน AppHeader และหน้า /notifications
export function summarizeHistoryItem(item) {
  let headline = ''
  let ranges = []
  // เดิมแถวที่มาถึงตรงนี้มีแค่ 2 แบบ (เสี่ยงตอนนี้/เสี่ยงบางช่วง) ดูจาก risk_horizons อย่างเดียวก็รู้
  // ตอนนี้ api_notifications() ส่งแถวที่ระดับเปลี่ยนหรือแนวโน้มดีขึ้นมาด้วยแม้จะไม่เสี่ยง
  // จึงต้องเช็ค current_at_risk ตรงๆ แทนการดูว่า risk_horizons ว่างไหม
  if (item.risk_horizons.length === 24) {
    headline = t('คาดว่า PM2.5 จะอยู่ในระดับสูงตลอด 24 ชั่วโมงข้างหน้า')
  } else if (item.risk_horizons.length > 0) {
    const base = parseThaiDateTime(item.recorded_at_th)
    ranges = groupConsecutive(item.risk_horizons).map(([start, end]) => formatRange(base, start, end))
    // {n} คือจำนวนป้ายช่วงเวลา (ชั่วโมงที่ติดกันนับเป็น 1 ช่วง) ไม่ใช่จำนวนชั่วโมง
    // เดิมนับชั่วโมง หัวข้อเลยบอก "12 ช่วงเวลา" แต่มีป้ายแค่ 3 ใบ
    headline = t('ควรระวังฝุ่น {n} ช่วงเวลาในอีก 24 ชม. ข้างหน้า', { n: ranges.length })
  } else if (item.current_at_risk) {
    headline = t('PM2.5 ปัจจุบันสูง ({pm} µg/m³)', { pm: item.latest_pm25 })
  } else if (item.transition) {
    headline = buildLevelTransitionMessage(item.transition)
  } else if (item.trend_direction === 'down') {
    headline = buildImprovingTrendMessage(item.trend_period)
  } else {
    headline = `PM2.5 ${item.latest_pm25} µg/m³ ` // กันไว้เฉยๆ ปกติไม่ควรมาถึงตรงนี้ เพราะ backend กรองมาแล้ว
  }
  const note = item.fallback_horizons.length > 0 ? t('บางช่วงข้อมูลไม่ครบ ใช้ค่าพยากรณ์ชั่วคราวแทน') : null
  // ระดับเปลี่ยนหรือแนวโน้มดีขึ้นอาจเกิดพร้อมเหตุผลหลักอื่นในแถวเดียวกัน (เช่นเสี่ยงจริงและระดับเปลี่ยนด้วย)
  // ถ้า headline ไม่ได้ใช้ข้อความนี้ไปแล้ว ให้แสดงเป็น field เสริม ไม่ทับและไม่ซ้ำ headline
  const transitionNote = item.transition && headline !== buildLevelTransitionMessage(item.transition)
    ? buildLevelTransitionMessage(item.transition) : null
  const goodNews = item.trend_direction === 'down' && headline !== buildImprovingTrendMessage(item.trend_period)
    ? buildImprovingTrendMessage(item.trend_period) : null
  return { headline, ranges, note, transitionNote, goodNews }
}

// true = ใช้ข้อมูลตัวอย่างแทนประวัติจริงจาก /api/notifications
// มีผลทั้ง dropdown กระดิ่งใน AppHeader.vue และหน้า /notifications เพราะอ่านจาก notificationHistory.items ตัวเดียวกัน
const SAMPLE_NOTIFICATION_HISTORY = false

function hoursAgo(h) {
  return new Date(Date.now() - h * 3600000)
}
function daysAgo(d, hour) {
  const dt = new Date()
  dt.setDate(dt.getDate() - d)
  dt.setHours(hour, 0, 0, 0)
  return dt
}
function fmtThaiDateTime(date) {
  const p = (n) => String(n).padStart(2, '0')
  return `${date.getFullYear()}-${p(date.getMonth() + 1)}-${p(date.getDate())} ${p(date.getHours())}:${p(date.getMinutes())}`
}

// รูปแบบเดียวกับที่ /api/notifications ส่งจริง (recorded_at_th/latest_pm25/risk_horizons/fallback_horizons)
// ครอบคลุมทุกกรณีที่ summarizeHistoryItem() แยกไว้ (เสี่ยงตลอด 24 ชม., เสี่ยงบางช่วง, ฝุ่นสูงตอนนั้น,
// ข้อมูลไม่ครบ/ใช้ค่าพยากรณ์ชั่วคราว)
function sampleHistoryItems() {
  return [
    { recorded_at_th: fmtThaiDateTime(hoursAgo(2)), latest_pm25: 45.2, risk_horizons: Array.from({ length: 24 }, (_, i) => i + 1), fallback_horizons: [] },
    { recorded_at_th: fmtThaiDateTime(hoursAgo(5)), latest_pm25: 38.1, risk_horizons: [13, 14, 15, 16, 20, 21], fallback_horizons: [] },
    { recorded_at_th: fmtThaiDateTime(daysAgo(1, 14)), latest_pm25: 52.0, risk_horizons: [], fallback_horizons: [] },
    { recorded_at_th: fmtThaiDateTime(daysAgo(3, 7)), latest_pm25: 40.5, risk_horizons: [1, 2, 3], fallback_horizons: [1, 2, 3] },
  ]
}

// province: ไม่ส่งมาจะใช้ provinceState.selected (guest หรือยังไม่ตั้งจังหวัดหลัก)
// ส่งมาเพื่อให้ตรงกับจังหวัดที่กระดิ่งเฝ้าอยู่จริงตอนมี home_province (AppHeader.vue)
export async function fetchNotificationHistory(limit = 5, province = provinceState.selected) {
  if (SAMPLE_NOTIFICATION_HISTORY) {
    notificationHistory.items = sampleHistoryItems().slice(0, limit)
    notificationHistory.status = 'ready'
    return
  }
  notificationHistory.status = 'loading'
  try {
    const res = await fetch(`/api/notifications?limit=${limit}&province=${province}`)
    if (!res.ok) {
      const body = await res.json().catch(() => ({}))
      throw new Error(body.error || `Server error (${res.status})`)
    }
    notificationHistory.items = await res.json()
    notificationHistory.status = 'ready'
  } catch (err) {
    notificationHistory.status = 'error'
    throw err
  }
}

// ===== Web Push =====

// VAPID public key เป็น base64url แต่ PushManager.subscribe() ต้องการ Uint8Array
function urlBase64ToUint8Array(base64String) {
  const padding = '='.repeat((4 - (base64String.length % 4)) % 4)
  const base64 = (base64String + padding).replace(/-/g, '+').replace(/_/g, '/')
  const rawData = window.atob(base64)
  return Uint8Array.from([...rawData].map((c) => c.charCodeAt(0)))
}

// รอ service worker พร้อมแบบมี timeout เพราะ `serviceWorker.ready` จะค้างไปตลอดถ้าไม่มี service worker
// (เช่นตอน `npm run dev`) ไม่งั้นปุ่มเปิด/ปิดการแจ้งเตือนจะหมุนค้าง
function waitForServiceWorker(timeoutMs = 5000) {
  return Promise.race([
    navigator.serviceWorker.ready,
    new Promise((_, reject) => setTimeout(() => reject(new Error('service worker ยังไม่พร้อม')), timeoutMs)),
  ])
}

// สมัครรับ push ของจังหวัดนี้ คืน subscription ถ้าสำเร็จ ถ้าพลาดจะ throw
// ให้ผู้เรียกจัดการเอง เช่นแสดงข้อความใน PushPrompt.vue
export async function subscribeToPush(province) {
  const registration = await waitForServiceWorker()
  let subscription = await registration.pushManager.getSubscription()
  if (!subscription) {
    const res = await fetch('/api/push/vapid-public-key')
    const { public_key } = await res.json()
    subscription = await registration.pushManager.subscribe({
      userVisibleOnly: true,
      applicationServerKey: urlBase64ToUint8Array(public_key),
    })
  }
  const res = await fetch('/api/push/subscribe', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ ...subscription.toJSON(), province }),
  })
  if (!res.ok) {
    const body = await res.json().catch(() => ({}))
    throw new Error(body.error || `Server error (${res.status})`)
  }
  return subscription
}

// ยกเลิกรับ push ทั้งฝั่งเบราว์เซอร์ (pushManager.unsubscribe) และฝั่ง backend (ลบแถวใน DB)
export async function unsubscribeFromPush() {
  const registration = await waitForServiceWorker()
  const subscription = await registration.pushManager.getSubscription()
  if (!subscription) return
  const endpoint = subscription.endpoint
  await subscription.unsubscribe()
  await fetch('/api/push/unsubscribe', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ endpoint }),
  })
}

// เช็คว่าสมัครไว้แล้วหรือยัง ใช้ตอน PushPrompt.vue mount เพื่อเลือกว่าจะแสดงปุ่มเปิดหรือปิดการแจ้งเตือน
//
// ใช้ getRegistration() แทน `serviceWorker.ready` เพราะ `.ready` จะ resolve ก็ต่อเมื่อมี service worker ทำงานอยู่
// ถ้าไม่เคย register เลย (เช่นรัน `npm run dev` ซึ่งไม่ได้เปิด devOptions ของ vite-plugin-pwa)
// มันจะค้างไปตลอดและไม่ reject ด้วย PushPrompt.vue เลยค้างที่ 'checking' และการ์ดไม่ขึ้น
// getRegistration() ตอบทันที (undefined ถ้ายังไม่มี) จึงไม่ค้าง
export async function getExistingPushSubscription() {
  if (!('serviceWorker' in navigator)) return null
  const registration = await navigator.serviceWorker.getRegistration()
  if (!registration) return null
  return registration.pushManager.getSubscription()
}

// ผูก push ของเครื่องนี้กับผู้ใช้ที่ล็อกอินอยู่ (guest = ไม่ผูก) push จะได้ใช้กลุ่มเสี่ยงเดียวกับในแอป
// เรียกหลัง login, register, logout และตอนเปิดแอป ไม่ throw เลย เครื่องที่ไม่ได้เปิด push
// หรือเบราว์เซอร์ไม่รองรับก็แค่ไม่ทำอะไร และต้องไม่ทำให้การล็อกอินพัง
export async function linkPushToCurrentUser() {
  try {
    const subscription = await getExistingPushSubscription()
    if (!subscription) return
    await fetch('/api/push/link-user', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ endpoint: subscription.endpoint }),
    })
  } catch {
    // ไม่มี service worker หรือเน็ตมีปัญหา เปิดแอปครั้งหน้าจะลองใหม่เอง
  }
}
