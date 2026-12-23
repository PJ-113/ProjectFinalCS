<script setup>
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { ChevronDown, ChevronLeft, Cloud, CloudSun, Moon, Stethoscope, Sun, TrendingDown, TriangleAlert } from '@lucide/vue'
import { PM25_LEVELS } from '../pm25Levels'
import { t } from '../i18n'

// หน้า "เกี่ยวกับ DustCast24" อธิบายว่าพยากรณ์อะไร ข้อมูลมาจากไหน อ่านป้ายบนหน้าจออย่างไร
// และข้อจำกัด เปิดได้โดยไม่ต้อง login เพราะผู้ใช้ทั่วไปก็ต้องเข้าใจหน้าจอ
const levels = PM25_LEVELS.map((l, i) => {
  const prevMax = i === 0 ? null : PM25_LEVELS[i - 1].max
  let range
  if (prevMax === null) range = `0–${l.max}`
  else if (l.max === Infinity) range = t('{n} ขึ้นไป', { n: (prevMax + 0.1).toFixed(1).replace(/\.0$/, '') })
  else range = `${(prevMax + 0.1).toFixed(1).replace(/\.0$/, '')}–${l.max}`
  return { status: l.status, hex: l.hex, range }
})

// "พยากรณ์ทำงานอย่างไร": ห้าขั้นตามที่ get_forecast() ทำจริง หัวข้อสั้นๆ กด "รายละเอียด" ดูกรณีพิเศษ
// ขั้นเลือกโมเดลตรงกับ select_model(): เทียบ R² ของ 24 คู่ล่าสุดแยกจังหวัดและชั่วโมงข้างหน้า
// ไม่เรียกว่า "แม่นกว่า" เพราะ R² ของแต่ละโมเดลมาจากคนละช่วงเวลา ไม่ใช่การวัดความคลาดเคลื่อนบนข้อมูลชุดเดียวกัน
const HOW_STEPS = [
  {
    title: 'รวบรวมข้อมูลล่าสุด',
    sub: 'ทุกชั่วโมง ทั้ง 20 จังหวัด',
    tags: ['ค่าฝุ่นย้อนหลัง 24 ชม.', 'สภาพอากาศ', 'จุดความร้อนรอบ 100 กม.', 'แนวโน้มฝุ่นจังหวัดข้างเคียง'],
    details: [
      'ค่าฝุ่นจากสถานีตรวจวัดผ่าน OpenAQ',
      'อุณหภูมิ ความชื้น ลม ฝน และความกดอากาศจาก Open-Meteo',
      'จุดความร้อนจากดาวเทียม NASA FIRMS ใน 24 ชม. ที่ผ่านมา',
      'แนวโน้มฝุ่น 12 ชม. ของจังหวัดที่อยู่ใกล้ที่สุด',
      'สถานีเงียบไปหลายชั่วโมง ระบบประมาณค่าฝุ่นช่วงที่ขาดจากจังหวัดใกล้เคียงก่อน แล้วขึ้นป้าย "ค่าประมาณ"',
    ],
  },
  {
    title: 'โมเดล 2 แบบพยากรณ์ 24 ชั่วโมงข้างหน้า',
    sub: 'LightGBM และ XGBoost ทายว่าฝุ่นจะเปลี่ยนจากตอนนี้เท่าไร แยกทีละชั่วโมงข้างหน้า พร้อมช่วงที่ค่าจริงน่าจะอยู่',
    details: [
      'แต่ละชั่วโมงข้างหน้า (1 ถึง 24) มีโมเดลของตัวเอง ไม่ได้เอาผลชั่วโมงก่อนไปทายต่อ',
      'ใช้โมเดลชุดเดียวกันทุกจังหวัด โดยรู้ตำแหน่งของจังหวัด จังหวัดที่ไม่มีข้อมูลตอนฝึกโมเดลจึงพยากรณ์ได้ด้วย',
      'ช่วงที่ค่าจริงน่าจะอยู่ (ราว 90%) เห็นได้เมื่อแตะชั่วโมงบนหน้าแรก',
    ],
  },
  {
    title: 'เลือกโมเดลจากผลงานช่วงที่ผ่านมา',
    sub: 'แยกตามจังหวัดและชั่วโมงข้างหน้า ดูว่าค่าที่แต่ละแบบเคยทายไว้ 24 ครั้งล่าสุดขึ้นลงตามค่าจริงได้ดีแค่ไหน แบบที่คะแนนดีกว่าได้ใช้',
    details: [
      'คะแนนคือค่า R² ระหว่างค่าที่ทายไว้กับค่าจริงที่วัดได้ภายหลัง นับแยกแต่ละจังหวัด',
      'คะแนนดีกว่าในช่วงที่ผ่านมา ไม่ได้รับประกันว่ารอบนี้จะคลาดเคลื่อนน้อยกว่าเสมอ',
      'ผลเทียบยังไม่ถึง 15 ครั้ง ระบบสุ่มสลับให้ทั้งสองแบบได้ลอง จะได้มีผลเทียบครบทั้งคู่',
      'ข้อมูลขาดมากเกินไป ไม่ใช้โมเดล ใช้ค่าฝุ่นตอนนี้เป็นค่าพยากรณ์ทุกชั่วโมงแทน',
    ],
  },
  {
    title: 'เทียบกับเกณฑ์ของกลุ่มคุณ',
    sub: 'ชั่วโมงที่ค่าพยากรณ์เกินระดับที่ปลอดภัยของกลุ่มเสี่ยงที่คุณเลือก ขึ้นป้าย "เสี่ยง" และแจ้งเตือน',
    details: [
      'ใช้เกณฑ์กรมควบคุมมลพิษ พ.ศ. 2566 กลุ่มเด็ก ผู้สูงอายุ และผู้มีโรคประจำตัวใช้เกณฑ์ที่ต่ำกว่ากลุ่มทั่วไป',
      'ใช้ตัวเลขพยากรณ์ที่เห็นบนหน้าจอ ไม่ใช่ขอบบนของช่วง',
    ],
  },
  {
    title: 'แสดงผล แล้วทำใหม่ทุกชั่วโมง',
    sub: 'ตัวเลขจึงอาจเปลี่ยนไปจากรอบก่อนได้',
    details: ['สรุปวันนี้เขียนด้วย AI จากปัจจัยที่มีผลกับค่าพยากรณ์มากที่สุด แล้วตรวจก่อนแสดง'],
  },
]
const openSteps = ref(new Set())
function toggleStep(i) {
  const next = new Set(openSteps.value)
  if (next.has(i)) next.delete(i)
  else next.add(i)
  openSteps.value = next
}

// เส้นเติมสีและเลขติดไฟทีละขั้น เล่นครั้งเดียวเมื่อเลื่อนมาถึง
const howEl = ref(null)
const howPlay = ref(false)
let howObserver = null
onMounted(() => {
  if (!('IntersectionObserver' in window)) { howPlay.value = true; return }
  howObserver = new IntersectionObserver((entries) => {
    if (entries.some((e) => e.isIntersecting)) {
      howPlay.value = true
      howObserver.disconnect()
    }
  }, { threshold: 0.3 })
  if (howEl.value) howObserver.observe(howEl.value)
})
onUnmounted(() => howObserver?.disconnect())

// "อ่านหน้าจออย่างไร": ช่องรายชั่วโมงจำลองหน้าตาเดียวกับหน้าแรก แตะป้ายไหนคำอธิบายของป้ายนั้นขึ้นข้างล่าง
// ตัวเลขเป็นตัวอย่าง ไม่ใช่ค่าจริง
const MARKS = {
  lowest: { label: 'ต่ำสุด', text: 'ชั่วโมงที่ฝุ่นต่ำที่สุด นับเฉพาะ 06:00–20:00 น. ที่คนส่วนใหญ่ออกไปข้างนอก' },
  risk: { label: 'เสี่ยง', text: 'ชั่วโมงที่ฝุ่นอาจสูงเกินระดับที่ปลอดภัยสำหรับกลุ่มของคุณ' },
  estimate: { label: 'ค่าประมาณ', text: 'สถานีไม่ส่งข้อมูลมาสักพัก ระบบประมาณจากจังหวัดใกล้เคียงแทน' },
}
const SAMPLE_HOURS = [
  { time: 'ตอนนี้', icon: Sun, pm25: 31, now: true },
  { time: '09:00', icon: CloudSun, pm25: 22, mark: 'lowest' },
  { time: '15:00', icon: Cloud, pm25: 27 },
  { time: '21:00', icon: Moon, pm25: 41, mark: 'risk' },
]
const selectedMark = ref('risk')
const selectedMarkInfo = computed(() => MARKS[selectedMark.value])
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

      <section ref="howEl" class="card how" :class="{ play: howPlay }">
        <h2>{{ t('พยากรณ์ทำงานอย่างไร') }}</h2>
        <ol class="steps">
          <li v-for="(step, i) in HOW_STEPS" :key="step.title" class="step" :style="{ '--i': i }">
            <span class="step-num" aria-hidden="true">{{ i + 1 }}</span>
            <div class="step-body">
              <h3 class="step-title">{{ t(step.title) }}</h3>
              <p class="step-sub">{{ t(step.sub) }}</p>
              <div v-if="step.tags" class="step-tags">
                <span v-for="tag in step.tags" :key="tag">{{ t(tag) }}</span>
              </div>
              <button
                type="button"
                class="more-btn"
                :aria-expanded="openSteps.has(i)"
                :aria-controls="`how-detail-${i}`"
                @click="toggleStep(i)"
              >
                {{ t('รายละเอียด') }}<ChevronDown :size="14" :stroke-width="2.2" aria-hidden="true" />
              </button>
              <div :id="`how-detail-${i}`" class="step-detail" :class="{ on: openSteps.has(i) }" :inert="!openSteps.has(i)">
                <div class="step-detail-inner">
                  <ul>
                    <li v-for="d in step.details" :key="d">{{ t(d) }}</li>
                  </ul>
                </div>
              </div>
            </div>
          </li>
        </ol>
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
        <p class="tap-hint">{{ t('แตะป้ายเพื่อดูความหมาย (ตัวเลขเป็นตัวอย่าง)') }}</p>
        <button
          type="button"
          class="sample-now"
          :class="{ selected: selectedMark === 'estimate' }"
          :aria-pressed="selectedMark === 'estimate'"
          aria-controls="mark-explain"
          @click="selectedMark = 'estimate'"
        >
          {{ t('PM2.5 ตอนนี้') }}<span class="estimate-tag">{{ t('ค่าประมาณ') }}</span>
        </button>
        <div class="sample-hours">
          <component
            :is="h.mark ? 'button' : 'div'"
            v-for="h in SAMPLE_HOURS"
            :key="h.time"
            class="sample-hour"
            :class="{ now: h.now, tappable: h.mark, selected: h.mark && selectedMark === h.mark }"
            v-bind="h.mark ? { type: 'button', 'aria-pressed': selectedMark === h.mark, 'aria-controls': 'mark-explain' } : {}"
            @click="h.mark && (selectedMark = h.mark)"
          >
            <span class="sh-time">{{ t(h.time) }}</span>
            <component :is="h.icon" :size="18" :stroke-width="1.8" class="sh-icon" aria-hidden="true" />
            <span class="sh-pm25">{{ h.pm25 }}</span>
            <span class="sh-tag" :class="h.mark ? `mark-${h.mark}` : ''">{{ h.mark ? t(MARKS[h.mark].label) : '' }}</span>
          </component>
        </div>
        <p id="mark-explain" class="mark-explain" aria-live="polite">
          <b :class="`mark-${selectedMark}`">{{ t(selectedMarkInfo.label) }}</b>{{ t(selectedMarkInfo.text) }}
        </p>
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
          <li><span class="cv-icon"><TriangleAlert :size="16" :stroke-width="2" aria-hidden="true" /></span>{{ t('เป็นค่าพยากรณ์ อาจคลาดเคลื่อนจากค่าจริง') }}</li>
          <li><span class="cv-icon"><TrendingDown :size="16" :stroke-width="2" aria-hidden="true" /></span>{{ t('ช่วงฝุ่นสูง ค่าพยากรณ์มักต่ำกว่าความจริงเล็กน้อย') }}</li>
          <li><span class="cv-icon"><Stethoscope :size="16" :stroke-width="2" aria-hidden="true" /></span>{{ t('ไม่ใช่คำแนะนำทางการแพทย์ หากมีอาการควรพบแพทย์') }}</li>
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

.steps { position: relative; list-style: none; margin: 0; padding: 0; }
/* เส้นเชื่อมจากเลขขั้นหนึ่งลงไปเลขขั้นถัดไป: ราง + เส้นสีที่เติมลงมาทีละช่วงเมื่อเลื่อนมาถึง */
.step:not(:last-child)::before,
.step:not(:last-child)::after {
  content: "";
  position: absolute;
  left: 17px;
  top: 36px;
  bottom: 0;
  width: 2px;
}
.step:not(:last-child)::before { background: var(--track); }
.step:not(:last-child)::after {
  background: var(--accent);
  transform: scaleY(0);
  transform-origin: top;
  transition: transform 0.38s linear calc(var(--i) * 0.38s + 0.2s);
}
.how.play .step::after { transform: scaleY(1); }
.step { position: relative; display: grid; grid-template-columns: 36px minmax(0, 1fr); gap: 12px; padding-bottom: 14px; }
.step:last-child { padding-bottom: 0; }
.step-num {
  position: relative;
  z-index: 1;
  width: 36px;
  height: 36px;
  border-radius: 50%;
  display: grid;
  place-items: center;
  background: var(--track);
  color: var(--muted);
  font-weight: 700;
  font-size: 0.92rem;
}
.how.play .step-num { animation: step-lit 0.4s calc(var(--i) * 0.38s) forwards; }
@keyframes step-lit {
  from { transform: scale(0.8); }
  to { transform: none; background: var(--accent); color: #fff; }
}
.step-title { margin: 7px 0 0; font-size: 0.92rem; font-weight: 700; line-height: 1.4; }
.card .step-sub { margin-top: 3px; font-size: 0.84rem; line-height: 1.55; color: var(--muted); }
.step-tags { display: flex; flex-wrap: wrap; gap: 4px; margin-top: 7px; }
.step-tags span {
  background: var(--info-bg);
  color: var(--info-ink);
  font-size: 0.72rem;
  font-weight: 600;
  padding: 2px 9px;
  border-radius: 999px;
}
.more-btn {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  min-height: 32px;
  margin-top: 2px;
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--accent);
  font-family: inherit;
  font-size: 0.8rem;
  font-weight: 600;
  cursor: pointer;
}
.more-btn svg { transition: transform 0.25s ease; }
.more-btn[aria-expanded="true"] svg { transform: rotate(180deg); }
.more-btn:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; border-radius: 4px; }
.step-detail { display: grid; grid-template-rows: 0fr; transition: grid-template-rows 0.3s ease; }
.step-detail.on { grid-template-rows: 1fr; }
.step-detail-inner { overflow: hidden; min-height: 0; }
.step-detail ul {
  margin: 4px 0 0;
  padding: 8px 12px 8px 26px;
  border-radius: 12px;
  background: var(--track);
  font-size: 0.82rem;
  line-height: 1.55;
  color: var(--muted);
}
.step-detail li + li { margin-top: 3px; }

.sources { margin: 0; display: flex; flex-direction: column; gap: 8px; }
.sources div { display: flex; justify-content: space-between; gap: 12px; font-size: 0.9rem; }
.sources dt { font-weight: 500; }
.sources dd { margin: 0; color: var(--muted); text-align: right; }

/* ช่องตัวอย่างหน้าตาเดียวกับ .hour-card และป้าย "ค่าประมาณ" ข้าง "PM2.5 ตอนนี้" ใน DashboardMap.vue */
.tap-hint { font-size: 0.78rem !important; color: var(--muted); margin-bottom: 10px !important; }
.sample-now,
.sample-hour {
  border: 1.5px solid var(--line);
  background: var(--card);
  color: var(--ink);
  font-family: inherit;
  transition: border-color 0.2s ease, transform 0.25s cubic-bezier(0.34, 1.56, 0.64, 1);
}
.sample-now {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-height: 40px;
  padding: 0 12px;
  border-radius: 12px;
  font-size: 0.82rem;
  font-weight: 600;
  color: var(--muted);
  cursor: pointer;
}
.estimate-tag {
  font-size: 0.68rem;
  font-weight: 700;
  padding: 1px 7px;
  border-radius: 999px;
  background: var(--track);
  color: var(--muted);
}
.sample-hours { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 6px; margin-top: 8px; }
.sample-hour {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 4px;
  padding: 8px 0;
  border-radius: 14px;
  border-style: dashed;
}
.sample-hour.tappable { border-style: solid; cursor: pointer; }
.sample-now.selected,
.sample-hour.selected { border-color: var(--ink); transform: translateY(-3px); }
.sample-now:focus-visible,
.sample-hour:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.sh-time { font-size: 0.72rem; color: var(--muted); }
.sample-hour.now .sh-time { font-weight: 700; color: var(--ink); }
.sh-icon { color: var(--muted); }
.sh-pm25 { font-size: 1rem; font-weight: 600; }
.sh-tag { min-height: 0.75rem; font-size: 0.65rem; font-weight: 700; line-height: 1; }
.mark-explain {
  margin-top: 10px !important;
  min-height: 4.8em;
  padding: 10px 12px;
  border-radius: 14px;
  background: var(--track);
  font-size: 0.86rem !important;
  line-height: 1.55 !important;
}
.mark-explain b { margin-right: 6px; font-size: 0.78rem; }
/* สีเดียวกับป้ายใต้ช่องในการ์ดรายชั่วโมง (DashboardMap.vue: --lowest และ --danger) */
.mark-lowest { color: #15803d; }
.mark-risk { color: var(--danger); }
.mark-estimate { color: var(--muted); }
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
.caveats { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 10px; font-size: 0.9rem; line-height: 1.55; }
.caveats li { display: flex; align-items: flex-start; gap: 10px; }
.cv-icon {
  width: 30px;
  height: 30px;
  flex-shrink: 0;
  display: grid;
  place-items: center;
  margin-top: -3px;
  border-radius: 10px;
  background: color-mix(in srgb, currentColor 14%, transparent);
}

@media (prefers-reduced-motion: reduce) {
  .sample-now, .sample-hour, .more-btn svg, .step-detail, .step::after { transition: none; }
  .step::after { transform: none; }
  .step-num { background: var(--accent); color: #fff; }
  .how.play .step-num { animation: none; }
}
</style>
