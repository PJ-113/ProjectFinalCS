<script setup>
import { ChevronLeft } from '@lucide/vue'
import { PM25_LEVELS } from '../pm25Levels'
import { t } from '../i18n'

// หน้า "เกี่ยวกับ DustCast24" (CHANGELOG 305) อธิบายว่าพยากรณ์อะไร ข้อมูลมาจากไหน อ่านป้ายบนหน้าจออย่างไร
// และข้อจำกัด เปิดได้โดยไม่ต้อง login เพราะผู้ใช้ทั่วไปก็ต้องเข้าใจหน้าจอ
// เนื้อหาต้องตรงกับระบบจริง แก้ระบบแล้วต้องตามมาแก้ที่นี่ด้วย เช่น
//   เลือกโมเดลจากความแม่นย้อนหลัง -> select_model() ใน app.py, ช่วงฝุ่นต่ำสุด 06:00-20:00 -> find_best_time()
//   ป้าย "เสี่ยง" ดูขอบบน P95 -> is_horizon_at_risk(), ระดับสี -> PM25_LEVELS (pm25Levels.js)

// ช่วงค่าของแต่ละระดับ คิดจาก max ใน PM25_LEVELS ตัวเดียวกับที่ใช้ทั้งแอป จะได้ไม่เขียนตัวเลขซ้ำ
const levels = PM25_LEVELS.map((l, i) => {
  const prevMax = i === 0 ? null : PM25_LEVELS[i - 1].max
  let range
  if (prevMax === null) range = `0–${l.max}`
  else if (l.max === Infinity) range = t('{n} ขึ้นไป', { n: (prevMax + 0.1).toFixed(1).replace(/\.0$/, '') })
  else range = `${(prevMax + 0.1).toFixed(1).replace(/\.0$/, '')}–${l.max}`
  return { status: l.status, hex: l.hex, range }
})
</script>

<template>
  <div class="settings-sub-page">
    <div class="wrap">
      <router-link to="/settings" class="back-link">
        <ChevronLeft :size="22" :stroke-width="2" aria-hidden="true" />
        {{ t('ตั้งค่า') }}
      </router-link>
      <h1>{{ t('เกี่ยวกับ') }}</h1>

      <section class="card hero">
        <div class="brand">
          <img src="/pwa-192x192.png" alt="" class="logo" width="44" height="44" />
          <div>
            <div class="brand-name">DustCast24</div>
            <div class="brand-sub">{{ t('พยากรณ์ฝุ่น PM2.5 ล่วงหน้า 24 ชั่วโมง') }}</div>
          </div>
        </div>
        <div class="facts">
          <div class="fact"><b>24</b><span>{{ t('ชม. ล่วงหน้า') }}</span></div>
          <div class="fact"><b>{{ t('ทุก 1') }}</b><span>{{ t('ชม. อัปเดต') }}</span></div>
          <div class="fact"><b>20</b><span>{{ t('จังหวัดภาคอีสาน') }}</span></div>
        </div>
      </section>

      <section class="card">
        <h2>{{ t('พยากรณ์ทำงานอย่างไร') }}</h2>
        <!-- ลูกศรอยู่ใน span เดียวกับ "โมเดล ML" ตอนจอแคบจะตกบรรทัดไปด้วยกัน ไม่ค้างท้ายบรรทัดแรก -->
        <div class="flow">
          <span class="flow-chip">{{ t('ค่าฝุ่นย้อนหลัง') }}</span><span class="flow-op">+</span>
          <span class="flow-chip">{{ t('สภาพอากาศ') }}</span><span class="flow-op">+</span>
          <span class="flow-chip">{{ t('จุดความร้อน') }}</span>
          <span class="flow-end"><span class="flow-op">→</span><span class="flow-chip">{{ t('โมเดล ML') }}</span></span>
        </div>
        <p>{{ t('ระบบใช้โมเดล Machine Learning 2 แบบ และเลือกแบบที่ทายได้ใกล้ค่าจริงมากกว่าในช่วงที่ผ่านมาให้เองในแต่ละจังหวัด ทุกชั่วโมงจะพยากรณ์ใหม่ด้วยข้อมูลล่าสุด ค่าที่เห็นจึงอาจเปลี่ยนไปจากรอบก่อนได้') }}</p>
      </section>

      <section class="card">
        <h2>{{ t('ข้อมูลมาจากไหน') }}</h2>
        <dl class="sources">
          <div><dt>{{ t('ค่าฝุ่น PM2.5') }}</dt><dd>{{ t('สถานีตรวจวัด ผ่าน OpenAQ') }}</dd></div>
          <div><dt>{{ t('สภาพอากาศ') }}</dt><dd>Open-Meteo</dd></div>
          <div><dt>{{ t('จุดความร้อน') }}</dt><dd>NASA FIRMS</dd></div>
          <div><dt>{{ t('สรุปวันนี้') }}</dt><dd>{{ t('เขียนด้วย AI แล้วตรวจก่อนแสดง') }}</dd></div>
        </dl>
      </section>

      <section class="card">
        <h2>{{ t('อ่านหน้าจออย่างไร') }}</h2>
        <div class="marks">
          <div class="mark">
            <span class="mark-label mark-lowest">{{ t('ต่ำสุด') }}</span>
            <span>{{ t('ชั่วโมงที่ฝุ่นต่ำที่สุด นับเฉพาะ 06:00–20:00 น. ที่คนส่วนใหญ่ออกไปข้างนอก') }}</span>
          </div>
          <div class="mark">
            <span class="mark-label mark-risk">{{ t('เสี่ยง') }}</span>
            <span>{{ t('ชั่วโมงที่ฝุ่นอาจสูงเกินระดับที่ปลอดภัยสำหรับกลุ่มของคุณ ระบบดูจากค่าที่อาจสูงที่สุด ไม่ใช่ตัวเลขที่เห็นอย่างเดียว ช่องที่ตัวเลขไม่สูงมากจึงขึ้นว่าเสี่ยงได้') }}</span>
          </div>
          <div class="mark">
            <span class="mark-label mark-muted">{{ t('ค่าประมาณ') }}</span>
            <span>{{ t('สถานีไม่ส่งข้อมูลมาสักพัก ระบบประมาณจากจังหวัดใกล้เคียงแทน') }}</span>
          </div>
        </div>
      </section>

      <section class="card">
        <h2>{{ t('ระดับคุณภาพอากาศ') }}</h2>
        <ul class="levels">
          <li v-for="l in levels" :key="l.status">
            <span class="swatch" :style="{ background: l.hex }" aria-hidden="true"></span>
            <span class="level-name">{{ t(l.status) }}</span>
            <span class="level-range">{{ l.range }}</span>
          </li>
        </ul>
        <p class="note">{{ t('หน่วย µg/m³ ตามเกณฑ์กรมควบคุมมลพิษ (พ.ศ. 2566)') }}</p>
      </section>

      <section class="card card-warn">
        <h2>{{ t('ข้อควรรู้') }}</h2>
        <ul class="caveats">
          <li>{{ t('เป็นค่าพยากรณ์ อาจคลาดเคลื่อนจากค่าจริง') }}</li>
          <li>{{ t('ช่วงฝุ่นสูง ค่าพยากรณ์มักต่ำกว่าความจริงเล็กน้อย') }}</li>
          <li>{{ t('ไม่ใช่คำแนะนำทางการแพทย์ หากมีอาการควรพบแพทย์') }}</li>
        </ul>
      </section>
    </div>
  </div>
</template>

<style scoped>
/* สีมาจาก :root ใน main.css หน้าตาชุดเดียวกับหน้าย่อยอื่นของตั้งค่า (SettingsPasswordView.vue) */
.settings-sub-page {
  min-height: 100vh;
  padding: var(--app-top-offset) 16px calc(var(--app-bottom-offset) + 24px);
  background: var(--ground);
  color: var(--ink);
}
.wrap {
  max-width: 480px;
  margin: 0 auto;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
h1 { font-size: 1.6rem; font-weight: 700; line-height: 1.3; margin: 0 0 6px; }
.back-link {
  align-self: flex-start;
  min-height: 44px;
  display: inline-flex;
  align-items: center;
  gap: 2px;
  margin: -8px 0 -8px -6px;
  padding-right: 8px;
  color: var(--muted);
  text-decoration: none;
  font-size: 0.95rem;
  font-weight: 600;
}
.back-link:hover { color: var(--ink); }

.card {
  background: var(--card);
  border: 1px solid var(--line);
  border-radius: 24px;
  padding: 16px 18px;
}
.card h2 { font-family: var(--font-display); font-size: 1rem; font-weight: 600; margin: 0 0 10px; }
.card p { margin: 0; font-size: 0.9rem; line-height: 1.65; }

.brand { display: flex; align-items: center; gap: 12px; }
.logo { width: 44px; height: 44px; border-radius: 12px; flex-shrink: 0; }
.brand-name { font-family: var(--font-display); font-size: 1.15rem; font-weight: 600; line-height: 1.2; }
.brand-sub { font-size: 0.82rem; color: var(--muted); }
.facts { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; margin-top: 14px; }
.fact { background: var(--track); border-radius: 14px; padding: 10px 6px; text-align: center; }
.fact b { display: block; font-family: var(--font-display); font-size: 1.25rem; font-weight: 600; line-height: 1.1; }
.fact span { display: block; margin-top: 3px; font-size: 0.72rem; color: var(--muted); line-height: 1.3; }

.flow { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; margin-bottom: 10px; }
.flow-end { display: inline-flex; align-items: center; gap: 6px; }
.flow-chip {
  background: var(--info-bg);
  color: var(--info-ink);
  font-size: 0.78rem;
  font-weight: 600;
  padding: 4px 10px;
  border-radius: 999px;
  white-space: nowrap;
}
.flow-op { color: var(--muted); font-size: 0.85rem; }

.sources { margin: 0; display: flex; flex-direction: column; gap: 8px; }
.sources div { display: flex; justify-content: space-between; gap: 12px; font-size: 0.9rem; }
.sources dt { font-weight: 500; }
.sources dd { margin: 0; color: var(--muted); text-align: right; }

.marks { display: flex; flex-direction: column; gap: 12px; }
.mark { display: flex; gap: 12px; font-size: 0.9rem; line-height: 1.55; }
.mark-label { flex-shrink: 0; width: 64px; padding-top: 1px; font-size: 0.75rem; font-weight: 700; }
/* สีเดียวกับป้ายใต้ช่องในการ์ดรายชั่วโมง (DashboardMap.vue: --lowest และ --danger) */
.mark-lowest { color: #15803d; }
.mark-risk { color: var(--danger); }
.mark-muted { color: var(--muted); }
@media (prefers-color-scheme: dark) {
  :root:not([data-theme="light"]) .mark-lowest { color: #4ade80; }
}
:root[data-theme="dark"] .mark-lowest { color: #4ade80; }

.levels { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 7px; }
.levels li { display: flex; align-items: center; gap: 10px; font-size: 0.88rem; }
.swatch { width: 12px; height: 12px; border-radius: 4px; flex-shrink: 0; }
.level-name { flex: 1; min-width: 0; }
.level-range { color: var(--muted); font-variant-numeric: tabular-nums; white-space: nowrap; }
.note { margin-top: 8px !important; font-size: 0.78rem !important; color: var(--muted); }

.card-warn { background: var(--warn-bg); border-color: var(--warn-line); color: var(--warn-ink); }
.caveats { margin: 0; padding-left: 18px; display: flex; flex-direction: column; gap: 4px; font-size: 0.9rem; line-height: 1.55; }
</style>
