import { reactive } from 'vue'

// รายชื่อ 20 จังหวัดภาคอีสาน (เทรน 17 + zero-shot 3) จาก /api/provinces
// จังหวัดที่เลือกไว้เก็บใน localStorage อย่างเดียว
const STORAGE_KEY = 'pm25_selected_province'
const DEFAULT_PROVINCE = 'khonkaen'

export const provinceState = reactive({
  status: 'idle', // 'idle' | 'loading' | 'ready' | 'error'
  list: [],
  selected: localStorage.getItem(STORAGE_KEY) || DEFAULT_PROVINCE,
})

export function selectProvince(provinceEn) {
  provinceState.selected = provinceEn
  localStorage.setItem(STORAGE_KEY, provinceEn)
}

let _fetchPromise = null

export async function fetchProvinces() {
  if (_fetchPromise) return _fetchPromise
  provinceState.status = 'loading'
  _fetchPromise = (async () => {
    const res = await fetch('/api/provinces')
    if (!res.ok) throw new Error(`Server error (${res.status})`)
    const data = await res.json()
    provinceState.list = data
    // จังหวัดที่เคยเลือกไว้ไม่อยู่ในรายชื่อแล้ว กลับไปใช้ค่าเริ่มต้น
    if (!data.some((p) => p.province_en === provinceState.selected)) {
      selectProvince(DEFAULT_PROVINCE)
    }
    provinceState.status = 'ready'
    return data
  })()
  try {
    return await _fetchPromise
  } catch (err) {
    provinceState.status = 'error'
    throw err
  } finally {
    _fetchPromise = null
  }
}
