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
  trendDay: null,
  trendAtRisk: false,
  // สถานีเงียบนานผิดปกติ ตั้งค่าเฉพาะใน fetchHomeProvinceStatus() (ดูเหตุผลที่นั่น)
  dataStale: null,
  staleHours: null,
})

// คำเรียกกลุ่มเสี่ยงที่ขึ้นต้นคำเตือน ("{who} ควรระวังฝุ่นตอนนี้") ต้องตรงกับ _RISK_WHO_TH ใน app.py
const RISK_WHO = { ทั่วไป: 'ทุกคน', 'เด็ก-ผู้สูงอายุ': 'เด็กและผู้สูงอายุ', มีโรคประจำตัว: 'ผู้มีโรคประจำตัว' }

// หมายเหตุเรื่องข้อจำกัดของโมเดล แสดงใต้คำเตือนฝุ่นสูงเท่านั้น (แบนเนอร์หน้าแรกกับกระดิ่ง ไม่ใส่ใน push)
export const RISK_ALERT_NOTE = 'ช่วงฝุ่นสูง ค่าพยากรณ์อาจต่ำกว่าความจริงเล็กน้อย'

// คำเตือนฝุ่นสูงแบบรวม บอกว่าใครควรระวังและถึงเมื่อไหร่ ไม่ใช้คำว่า "เกณฑ์" เพราะจะสับสนกับป้ายระดับมาตรฐาน
// alert คือ risk_alert จาก /api/forecast หรือ /api/notifications/status
// ต้องตรงกับ risk_alert_text_th() ใน app.py (ข้อความ Web Push)
// คืน { title, sub, laterCount } laterCount คือจำนวนช่วงเสี่ยงอื่นหลังช่วงแรก
// ในแอปแสดงเป็นลิงก์ "ดูช่วงเสี่ยงอีก N ช่วง ›" ที่เลื่อนไปกราฟรายชั่วโมง
// push ไม่มีลิงก์ จึงใช้ "หลังจากนั้นยังมีอีก N ช่วง" แทน (risk_alert_text_th ใน app.py)
export function buildRiskAlert(alert, riskGroup) {
  return { ...buildRiskAlertMain(alert, riskGroup), laterCount: (alert.later_periods || []).length }
}

// ลิงก์ "ดูช่วงเสี่ยงอีก N ช่วง" ในกระดิ่ง (AppHeader) อยู่คนละ component กับกราฟ (DashboardMap)
// กระดิ่งตั้ง pending แล้วพาไปหน้าแรก DashboardMap เห็น pending ตอนข้อมูลจังหวัดนั้นโหลดเสร็จ ก็เลื่อนไปกราฟแล้วล้างค่า
export const riskJump = reactive({ pending: false })

// แบนเนอร์เตือนฝุ่นใน DashboardMap บินเข้ากระดิ่งตอนหด เพิ่ม count แล้ว AppHeader สั่นกระดิ่งหนึ่งครั้ง
// (คนละ component กัน จึงสื่อสารผ่านค่าที่แชร์ แบบเดียวกับ riskJump)
export const bellPing = reactive({ count: 0 })

// "พรุ่งนี้ " หน้าเวลาที่ข้ามเที่ยงคืน ต้องตรงกับ _day_th() ใน app.py
function dayPrefix(tomorrow) {
  return (tomorrow ? t('พรุ่งนี้') : t('วันนี้')) + ' '
}

function buildRiskAlertMain(alert, riskGroup) {
  const who = t(RISK_WHO[riskGroup] || RISK_WHO['ทั่วไป'])
  // เวลาเริ่มบอก "วันนี้"/"พรุ่งนี้" เสมอ เวลาจบใส่ "พรุ่งนี้" เฉพาะเมื่อช่วงข้ามเที่ยงคืน
  const startTmr = !!alert.start_tomorrow
  const startLabel = dayPrefix(startTmr)
  const untilLabel = alert.until_tomorrow && !startTmr ? dayPrefix(true) : ''
  if (alert.now) {
    const title = t('{who} ควรระวังฝุ่นตอนนี้', { who })
    let sub
    if (alert.through_window_end) sub = t('คาดว่าจะสูงแบบนี้ตลอด 24 ชม. ข้างหน้า')
    else if (alert.until_display_time) sub = t('คาดว่าจะสูงแบบนี้ไปจนถึงประมาณ {time}', { time: dayPrefix(alert.until_tomorrow) + clock(alert.until_display_time) })
    else sub = t('คาดว่าจะลดลงภายในชั่วโมงหน้า')
    return { title, sub }
  }
  // ยังไม่เกินตอนนี้: หัวข้อบอกว่าระวังเมื่อไร บรรทัดรองบอกว่าสูงอยู่นานเท่าไร
  // ไม่ใส่ "อีก N ชม." เพราะหัวข้อบอกเวลาอยู่แล้ว ตัวเลขสองชุดอ่านแล้วสับสน
  const hours = alert.until_horizon - alert.start_horizon + 1
  if (alert.through_window_end) {
    return {
      title: t('{who} ควรระวังฝุ่นตั้งแต่ {time} เป็นต้นไป', { who, time: startLabel + clock(alert.start_display_time) }),
      sub: t('ฝุ่นจะสูงต่อเนื่องอย่างน้อย {h} ชั่วโมง', { h: hours }),
    }
  }
  const title = hours === 1
    ? t('{who} ควรระวังฝุ่นช่วง {time}', { who, time: startLabel + clock(alert.start_display_time) })
    : t('{who} ควรระวังฝุ่นช่วง {start}–{end}', { who, start: startLabel + alert.start_display_time, end: untilLabel + clock(alert.until_display_time) })
  return { title, sub: t('ฝุ่นจะสูงอยู่ประมาณ {h} ชั่วโมง', { h: hours }) }
}

// ระดับฝุ่นเปลี่ยน: transition คือ { from_level, to_level, from_pm25, to_pm25, direction, levels_moved }
// จาก backend ไม่ขึ้นกับกลุ่มเสี่ยง จึงไม่ต้องมีข้อความแยกต่อกลุ่ม
// ขึ้นต้นด้วยสรุปเป็นภาษาพูดก่อน (แย่ลง/ดีขึ้น เล็กน้อย/มาก ตาม levels_moved) แล้วตามด้วย "จาก X เป็น Y"
// ใส่แค่ค่า PM2.5 ล่าสุด (to_pm25) ไม่ใส่ from_pm25 เพราะข้อความยาวจนตัดบรรทัดไม่สวย
export function buildLevelTransitionMessage(transition) {
  const directionWord = transition.direction === 'worse' ? 'แย่ลง' : 'ดีขึ้น'
  const magnitude = transition.levels_moved >= 2 ? 'มาก' : 'เล็กน้อย'
  // แปลทั้งวลีหัว ("อากาศแย่ลงมาก" และอีก 3 แบบ) ไม่แปลทีละคำ เพราะไทยกับอังกฤษเรียงคำไม่เหมือนกัน
  // ไม่ใส่เครื่องหมายคำพูดรอบชื่อระดับ ต้องตรงกับ _push_payload_for() ใน app.py
  return t('{head} จาก {from} เป็น {to} ({pm} µg/m³)', {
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
// trendDay = {rel: 'today'|'tomorrow', date: 'YYYY-MM-DD'} จาก backend (trend_day_info ใน app.py)
// ช่วงเวลาในพยากรณ์ 24 ชม. อาจเป็นของพรุ่งนี้ จึงบอกวันด้วย
// ข้อความต้องตรงกับ improving_trend_text_th ใน app.py (ใช้กับ push)
export function formatTrendDay(trendDay) {
  if (!trendDay?.date) return ''
  const [, m, d] = trendDay.date.split('-').map(Number)
  const months = isEn() ? EN_MONTHS_ABBR : THAI_MONTHS_ABBR
  let word = trendDay.rel === 'today' ? t('วันนี้') : t('พรุ่งนี้')
  if (isEn()) word = word.toLowerCase()
  return isEn() ? `${word} (${months[m - 1]} ${d})` : `${word} (${d} ${months[m - 1]})`
}

// atRisk = ช่วงนั้นยังมีชั่วโมงที่เกินเกณฑ์ของกลุ่มเสี่ยง (trend_at_risk จาก backend)
// ฝุ่นแค่ต่ำกว่าช่วงอื่นของวัน ไม่ได้ปลอดภัย ข้อความต้องบอก และการ์ดใช้สีกลางแทนสีเขียว
export function buildImprovingTrendMessage(trendPeriod, trendDay = null, atRisk = false) {
  const day = formatTrendDay(trendDay)
  const period = t(trendPeriod)
  if (atRisk) {
    return day
      ? t('แนวโน้มช่วง{period}{day} ฝุ่นจะลดลงเล็กน้อย แต่ยังสูงกว่าเกณฑ์', { period, day })
      : t('แนวโน้มช่วง{period}ฝุ่นจะลดลงเล็กน้อย แต่ยังสูงกว่าเกณฑ์', { period })
  }
  if (!day) return t('แนวโน้มช่วง{period}ฝุ่นจะลดลง', { period })
  return t('แนวโน้มช่วง{period}{day} ฝุ่นจะลดลง', { period, day })
}

// สถานีเงียบนานผิดปกติ
export function buildStationSilenceMessage(staleHours) {
  return t('ไม่มีข้อมูลสถานีใหม่มา {n} ชั่วโมงแล้ว', { n: Math.round(staleHours) })
}

let _fetchPromise = null

// /api/forecast ทำงานหนัก (เรียก API ข้างนอก รันโมเดล) สรุปวันนี้ที่ต้องรอ LLM แยกไปอยู่ที่ /api/forecast/daily_summary
// จึงเก็บ promise ไว้ใช้ร่วมกัน กันยิงซ้ำตอน AppHeader กับหน้าพยากรณ์ mount พร้อมกัน
// จังหวัดที่กระดิ่งเฝ้าผ่าน /api/notifications/status (home_province ของผู้ใช้) null = เฝ้าจังหวัดที่เปิดดูอยู่
// fetchForecast() ถูกเรียกทุกครั้งที่หน้าแรกโหลดจังหวัดที่เปิดดู ห้ามเขียนทับ notificationState
// ถ้าผู้ใช้ตั้งจังหวัดหลักไว้ ไม่งั้นกระดิ่งจะแสดงจังหวัดที่เปิดดูแทนจังหวัดหลัก
let _bellHomeProvince = null

// กระดิ่งเฝ้าจังหวัดที่เปิดดูอยู่ (guest หรือผู้ใช้ที่ยังไม่ตั้งจังหวัดหลัก) ใช้แทนการเรียก fetchForecast() ตรงๆ จาก AppHeader
export function watchSelectedProvince() {
  _bellHomeProvince = null
  return fetchForecast()
}

export async function fetchForecast() {
  if (_fetchPromise) return _fetchPromise
  const province = provinceState.selected
  // อัปเดตกระดิ่งเฉพาะตอนกระดิ่งเฝ้าจังหวัดเดียวกับที่โหลด ค่าที่คืนให้หน้าแรกไม่ขึ้นกับเงื่อนไขนี้
  // เช็คตอนผลมาถึง ไม่ใช่ตอนเริ่ม: หน้าแรกเริ่มโหลดก่อน fetchCurrentUser() เสร็จ ตอนเริ่มจึงยังไม่รู้ว่ามีจังหวัดหลัก
  const feedsBell = () => !_bellHomeProvince || _bellHomeProvince === province
  if (feedsBell()) notificationState.status = 'loading'
  _fetchPromise = (async () => {
    const res = await fetch(`/api/forecast?province=${province}`)
    if (!res.ok) {
      const body = await res.json().catch(() => ({}))
      const err = new Error(body.error || `Server error (${res.status})`)
      err.dataUnavailable = Boolean(body.data_unavailable) // 503 = สถานีของจังหวัดนี้ไม่มีข้อมูลเลย ไม่ใช่ server พัง
      throw err
    }
    const data = await res.json()
    if (!feedsBell()) return data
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
    notificationState.trendDay = data.trend_day ?? null
    notificationState.trendAtRisk = data.trend_at_risk ?? false
    notificationState.status = 'ready'
    return data
  })()
  try {
    return await _fetchPromise
  } catch (err) {
    if (feedsBell()) notificationState.status = 'error'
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
  _bellHomeProvince = province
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
    notificationState.trendDay = data.trend_day ?? null
    notificationState.trendAtRisk = data.trend_at_risk ?? false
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
// ป้ายเวลาของรายการประวัติ: รายการที่มีช่วงเสี่ยงใน 24 ชม. เป็นผลพยากรณ์ ณ เวลานั้น
// จึงขึ้นต้นว่า "พยากรณ์เมื่อ" ผู้ใช้จะเข้าใจว่าเวลาต่างจากคำเตือนปัจจุบันได้ ส่วนรายการอื่น (ระดับเปลี่ยน,
// ฝุ่นตอนนั้นสูง, แนวโน้มดีขึ้น) มาจากค่าที่วัดได้จริง ใช้เวลาเฉยๆ
// ประเภทหลักของรายการประวัติ ใช้เลือกไอคอนวงกลมทั้งในกล่องกระดิ่ง (AppHeader) และหน้า /notifications
// เรื่องเสี่ยงมาก่อน เพราะเป็นหัวข้อหลักของแถวนั้น (summarizeHistoryItem ก็เลือก headline แบบเดียวกัน)
export function historyKind(item) {
  if (item.risk_horizons?.length || item.current_at_risk) return 'risk'
  if (item.transition) return item.transition.direction === 'worse' ? 'worse' : 'better'
  if (item.trend_direction === 'down') return 'trend'
  return 'info'
}

// "2026-12-23" -> "วันนี้" / "เมื่อวาน" / "21 ธ.ค." ใช้เป็นหัววันของหน้า /notifications
export function formatDayLabel(dateStr) {
  const d = parseThaiDateTime(`${dateStr} 00:00`)
  const now = new Date()
  const yesterday = new Date(now)
  yesterday.setDate(now.getDate() - 1)
  if (d.toDateString() === now.toDateString()) return t('วันนี้')
  if (d.toDateString() === yesterday.toDateString()) return t('เมื่อวาน')
  const months = isEn() ? EN_MONTHS_ABBR : THAI_MONTHS_ABBR
  return `${d.getDate()} ${months[d.getMonth()]}`
}

// เวลาอย่างเดียว ("13:00 น.") ของ recorded_at_th ใช้ใต้หัววันที่บอกวันไว้แล้ว
export function formatTimeOnly(str) {
  return formatHM(parseThaiDateTime(str))
}

// รอบที่ติดกันในวันเดียวกันที่บอกเรื่องเดียวกัน (ประเภทและหัวข้อเหมือนกัน ไม่มีหมายเหตุเพิ่ม) รวมเป็นรายการเดียว
// ช่วงฝุ่นสูงระบบพยากรณ์ใหม่ทุกชั่วโมง ข้อความ "ควรระวังฝุ่น..." จึงซ้ำทุกชั่วโมง
// รอบที่มีหมายเหตุ (ระดับเปลี่ยน แนวโน้ม ข้อมูลไม่ครบ) แยกเป็นรายการของตัวเองเสมอ ไม่ให้หายไปในกลุ่ม
// item ต้องมี kind (historyKind) และ summary (summarizeHistoryItem) แล้ว ใช้ทั้งกล่องกระดิ่งและหน้า /notifications
function isPlainHistoryItem(item) {
  const sm = item.summary
  return !sm.note && !sm.transitionNote && !sm.goodNews
}
export function canJoinHistory(prev, item) {
  return prev.recorded_at_th.slice(0, 10) === item.recorded_at_th.slice(0, 10)
    && isPlainHistoryItem(prev) && isPlainHistoryItem(item)
    && prev.kind === item.kind && prev.summary.headline === item.summary.headline
}

// เรียงรายการ (ใหม่ไปเก่า) เป็นกลุ่มตาม canJoinHistory แต่ละกลุ่มคือ { key, items } key = เวลาของรอบล่าสุด
export function groupHistoryItems(items) {
  const entries = []
  for (const item of items) {
    const last = entries[entries.length - 1]
    if (last && canJoinHistory(last.items[last.items.length - 1], item)) last.items.push(item)
    else entries.push({ key: item.recorded_at_th, items: [item] })
  }
  return entries
}

// "18:00–19:00 น." จากรอบเก่าสุดถึงรอบล่าสุดของกลุ่ม withDay: ใส่ "วันนี้"/"เมื่อวาน"/วันที่ข้างหน้าด้วย (กล่องกระดิ่งไม่มีหัววัน)
export function historySpanLabel(entryItems, { withDay = false } = {}) {
  const latestDate = parseThaiDateTime(entryItems[0].recorded_at_th)
  const latest = formatHM(latestDate)
  const oldest = formatHM(parseThaiDateTime(entryItems[entryItems.length - 1].recorded_at_th)).replace(/ น\.$/, '')
  const range = `${oldest}–${latest}`
  const time = withDay ? formatCardTime(entryItems[0].recorded_at_th).replace(latest, range) : range
  return entryItems[0].risk_horizons?.length ? t('พยากรณ์เมื่อ {time}', { time }) : time
}

export function historyTimeLabel(item) {
  const time = formatCardTime(item.recorded_at_th)
  return item.risk_horizons?.length ? t('พยากรณ์เมื่อ {time}', { time }) : time
}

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
  // แถวที่มาถึงตรงนี้อาจเป็นแถวที่ระดับเปลี่ยนหรือแนวโน้มดีขึ้นโดยไม่เสี่ยง
  // จึงต้องเช็ค current_at_risk ตรงๆ แทนการดูว่า risk_horizons ว่างไหม
  if (item.risk_horizons.length === 24) {
    headline = t('คาดว่า PM2.5 จะอยู่ในระดับสูงตลอด 24 ชั่วโมงข้างหน้า')
  } else if (item.risk_horizons.length > 0) {
    const base = parseThaiDateTime(item.recorded_at_th)
    ranges = groupConsecutive(item.risk_horizons).map(([start, end]) => formatRange(base, start, end))
    // {n} คือจำนวนป้ายช่วงเวลา (ชั่วโมงที่ติดกันนับเป็น 1 ช่วง) ไม่ใช่จำนวนชั่วโมง
    headline = t('ควรระวังฝุ่น {n} ช่วงเวลาในอีก 24 ชม. ข้างหน้า', { n: ranges.length })
  } else if (item.current_at_risk) {
    headline = t('PM2.5 ปัจจุบันสูง ({pm} µg/m³)', { pm: item.latest_pm25 })
  } else if (item.transition) {
    headline = buildLevelTransitionMessage(item.transition)
  } else if (item.trend_direction === 'down') {
    headline = buildImprovingTrendMessage(item.trend_period, item.trend_day, item.trend_at_risk)
  } else {
    headline = `PM2.5 ${item.latest_pm25} µg/m³ ` // กันไว้เฉยๆ ปกติไม่ควรมาถึงตรงนี้ เพราะ backend กรองมาแล้ว
  }
  const note = item.fallback_horizons.length > 0 ? t('บางช่วงข้อมูลไม่ครบ ใช้ค่าพยากรณ์ชั่วคราวแทน') : null
  // ระดับเปลี่ยนหรือแนวโน้มดีขึ้นอาจเกิดพร้อมเหตุผลหลักอื่นในแถวเดียวกัน (เช่นเสี่ยงจริงและระดับเปลี่ยนด้วย)
  // ถ้า headline ไม่ได้ใช้ข้อความนี้ไปแล้ว ให้แสดงเป็น field เสริม ไม่ทับและไม่ซ้ำ headline
  const transitionNote = item.transition && headline !== buildLevelTransitionMessage(item.transition)
    ? buildLevelTransitionMessage(item.transition) : null
  const trendMsg = buildImprovingTrendMessage(item.trend_period, item.trend_day, item.trend_at_risk)
  const goodNews = item.trend_direction === 'down' && headline !== trendMsg ? trendMsg : null
  // goodNewsAtRisk: แสดงด้วยสีกลาง ไม่ใช่สีเขียว
  return { headline, ranges, note, transitionNote, goodNews, goodNewsAtRisk: !!item.trend_at_risk }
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

// ประวัติสำหรับหน้า /notifications โหลดแยกจาก notificationHistory (ชุดของกล่องกระดิ่ง)
// ไม่งั้นเปิดกระดิ่งระหว่างอยู่หน้านี้ รายการในหน้าจะถูกแทนด้วย 5 รายการของกระดิ่ง คืน array ของรายการ
export async function fetchNotificationList(limit, province) {
  if (SAMPLE_NOTIFICATION_HISTORY) {
    return sampleHistoryItems().slice(0, limit)
  }
  const params = new URLSearchParams({ limit: String(limit), province })
  const res = await fetch(`/api/notifications?${params}`)
  if (!res.ok) {
    const body = await res.json().catch(() => ({}))
    throw new Error(body.error || `Server error (${res.status})`)
  }
  return res.json()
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

// เช็คว่าสมัครไว้แล้วหรือยัง ใช้ตอน PushPrompt.vue mount เพื่อเลือกว่าจะแสดงปุ่มเปิดหรือปิด
// ใช้ getRegistration() ที่ตอบทันที แทน `serviceWorker.ready` ซึ่งค้างตลอดถ้าไม่มี service worker
// (เช่น `npm run dev`) ทำให้ PushPrompt.vue ค้างที่ 'checking'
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
