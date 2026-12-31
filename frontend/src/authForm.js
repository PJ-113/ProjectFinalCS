// ค่าที่หน้าเข้าสู่ระบบ สมัครสมาชิก และข้อมูลส่วนตัวใช้ร่วมกัน
import { User, Users, HeartPulse } from '@lucide/vue'

// แค่ใช้แสดงเครื่องหมายถูกข้างช่องอีเมลเมื่อรูปแบบดูถูก ไม่ใช่การตรวจจริง (backend ตรวจเอง)
export const EMAIL_LOOKS_VALID = /^[^@\s]+@[^@\s]+\.[^@\s]{2,}$/

// ค้างปุ่มสีเขียวไว้ให้เห็นว่าสำเร็จก่อนเปลี่ยนหน้า สั้นลงเมื่อผู้ใช้ตั้งค่าลดการเคลื่อนไหว
export const SUCCESS_HOLD_MS =
  typeof window !== 'undefined' && window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ? 150 : 650

export const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms))

// กลุ่มความเสี่ยง (ชื่อต้องตรงกับ RISK_GROUP_THRESHOLD_OFFSET ใน app.py ทุกตัวอักษร) ไอคอนและคำอธิบายของการ์ดเลือกกลุ่ม
// ใครอยู่กลุ่มไหนอิงประกาศกรมควบคุมมลพิษ เรื่อง ดัชนีคุณภาพอากาศของประเทศไทย พ.ศ. 2566
export const RISK_GROUPS = ['ทั่วไป', 'เด็ก-ผู้สูงอายุ', 'มีโรคประจำตัว']
export const RISK_GROUP_INFO = {
  'ทั่วไป': { icon: User, desc: 'ไม่อยู่ในกลุ่มเสี่ยง' },
  'เด็ก-ผู้สูงอายุ': { icon: Users, desc: 'เด็กอายุไม่เกิน 5 ปี หรือผู้สูงอายุเกิน 60 ปี' },
  'มีโรคประจำตัว': { icon: HeartPulse, desc: 'โรคหัวใจหรือโรคระบบทางเดินหายใจ' },
}
