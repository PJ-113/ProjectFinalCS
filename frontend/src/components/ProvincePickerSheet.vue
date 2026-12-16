<script setup>
import { computed, onUnmounted, ref, watch } from 'vue'
import { Search, X, Check } from '@lucide/vue'
import { provinceState, fetchProvinces } from '../provinces'
import { t, provinceName, provinceSearchText } from '../i18n'

// ตัวเลือกจังหวัด (20 จังหวัด) พร้อมช่องค้นหา มือถือเป็น bottom sheet จอใหญ่เป็น dialog กลางจอ
// ไม่ได้ตัดสินใจเองว่าเลือกแล้วทำอะไร แค่ emit 'select' (province_en หรือ '' = ไม่ระบุ) ให้ผู้เรียกจัดการ
// ใช้ Teleport ไปที่ body จึงใช้สีจาก :root ใน main.css ไม่ได้สืบทอดจากหน้าที่เรียก
const props = defineProps({
  open: { type: Boolean, default: false },
  selected: { type: String, default: '' }, // province_en ที่ติ๊กถูกอยู่ ('' = ไม่ระบุ)
  allowNone: { type: Boolean, default: false }, // แสดงแถว "ไม่ระบุ" ไว้บนสุด (ใช้ในหน้าข้อมูลส่วนตัว)
})
const emit = defineEmits(['close', 'select'])

const query = ref('')

const filtered = computed(() => {
  const q = query.value.trim().toLowerCase()
  if (!q) return provinceState.list
  return provinceState.list.filter(
    (p) => provinceSearchText(p).includes(q),
  )
})

function pick(provinceEn) {
  emit('select', provinceEn)
  emit('close')
}

function onKeydown(e) {
  if (e.key === 'Escape') emit('close')
}

// รายชื่อจังหวัดโหลดครั้งเดียวตอน header เปิด ถ้ารอบนั้นพลาด (เช่น server กำลังรีสตาร์ท) รายชื่อจะว่างค้าง
// จึงลองโหลดใหม่ตอนเปิดตัวเลือกถ้ายังไม่มีรายชื่อ
function loadListIfEmpty() {
  if (provinceState.list.length === 0 && provinceState.status !== 'loading') {
    fetchProvinces().catch(() => {})
  }
}

// ผูกปุ่ม Esc เฉพาะตอนเปิด และล้างคำค้นทุกครั้งที่เปิดใหม่
watch(
  () => props.open,
  (isOpen) => {
    if (isOpen) {
      query.value = ''
      loadListIfEmpty()
      document.addEventListener('keydown', onKeydown)
    } else {
      document.removeEventListener('keydown', onKeydown)
    }
  },
)
onUnmounted(() => document.removeEventListener('keydown', onKeydown))
</script>

<template>
  <Teleport to="body">
    <div v-if="open" class="sheet-backdrop" @click.self="emit('close')">
      <div class="sheet" role="dialog" aria-modal="true" :aria-label="t('เลือกจังหวัด')">
        <div class="sheet-grip" aria-hidden="true"></div>
        <div class="sheet-head">
          <h2>{{ t('เลือกจังหวัด') }}</h2>
          <button type="button" class="icon-btn" :aria-label="t('ปิด')" @click="emit('close')">
            <X :size="22" :stroke-width="2" />
          </button>
        </div>
        <label class="search">
          <Search :size="18" :stroke-width="2" aria-hidden="true" />
          <input v-model="query" type="search" :placeholder="t('ค้นหาจังหวัด')" :aria-label="t('ค้นหาจังหวัด')" />
        </label>
        <ul class="province-list">
          <li v-if="allowNone && !query.trim()">
            <button type="button" class="province-row" :class="{ active: selected === '' }" @click="pick('')">
              <span class="province-name">{{ t('ไม่ระบุ') }}</span>
              <Check v-if="selected === ''" :size="20" :stroke-width="2.4" class="check" />
            </button>
          </li>
          <li v-for="p in filtered" :key="p.province_en">
            <button
              type="button"
              class="province-row"
              :class="{ active: p.province_en === selected }"
              @click="pick(p.province_en)"
            >
              <span class="province-name">{{ provinceName(p) }}</span>
              <Check v-if="p.province_en === selected" :size="20" :stroke-width="2.4" class="check" />
            </button>
          </li>
          <!-- ยังไม่มีรายชื่อเลย ให้บอกว่ากำลังโหลดหรือโหลดไม่ได้ ไม่ใช่ "ไม่พบจังหวัดที่ค้นหา" -->
          <li v-if="provinceState.list.length === 0 && provinceState.status === 'loading'" class="empty">{{ t('กำลังโหลดรายชื่อจังหวัด…') }}</li>
          <li v-else-if="provinceState.list.length === 0" class="empty">
            {{ t('โหลดรายชื่อจังหวัดไม่ได้') }}
            <button type="button" class="retry-link" @click="loadListIfEmpty">{{ t('ลองอีกครั้ง') }}</button>
          </li>
          <li v-else-if="filtered.length === 0" class="empty">{{ t('ไม่พบจังหวัดที่ค้นหา') }}</li>
        </ul>
      </div>
    </div>
  </Teleport>
</template>

<style scoped>
.sheet-backdrop {
  position: fixed;
  inset: 0;
  z-index: 300;
  background: rgba(15, 18, 22, 0.5);
  display: flex;
  align-items: flex-end;
  justify-content: center;
}

.sheet {
  width: 100%;
  max-width: 480px;
  max-height: 82vh;
  display: flex;
  flex-direction: column;
  background: var(--card);
  color: var(--ink);
  border-radius: 24px 24px 0 0;
  padding: 8px 16px calc(16px + env(safe-area-inset-bottom, 0px));
  box-shadow: 0 -10px 40px rgba(0, 0, 0, 0.25);
}
/* จอใหญ่: dialog กลางจอแทน sheet ชิดล่าง */
@media (min-width: 721px) {
  .sheet-backdrop { align-items: center; }
  .sheet { border-radius: 24px; max-height: 70vh; padding-top: 16px; }
  .sheet-grip { display: none; }
}

.sheet-grip {
  width: 40px;
  height: 4px;
  border-radius: 2px;
  background: var(--line);
  margin: 4px auto 8px;
}
.sheet-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 4px 0 8px;
}
h2 { margin: 0; font-size: 1.15rem; font-weight: 700; }

.icon-btn {
  width: 44px;
  height: 44px;
  border: 0;
  border-radius: 22px;
  background: transparent;
  color: var(--muted);
  display: flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
}

.search {
  display: flex;
  align-items: center;
  gap: 8px;
  min-height: 48px;
  padding: 0 14px;
  border-radius: 14px;
  background: var(--track);
  color: var(--muted);
}
.search input {
  flex: 1;
  min-width: 0;
  border: 0;
  outline: 0;
  background: transparent;
  color: var(--ink);
  font-family: inherit;
  font-size: 1rem; /* ตัวอักษรอย่างน้อย 16px กัน iOS ซูมเข้าตอนแตะช่องพิมพ์ */
}

.province-list {
  list-style: none;
  margin: 12px 0 0;
  padding: 0;
  overflow-y: auto;
  overscroll-behavior: contain;
}
.province-row {
  width: 100%;
  min-height: 52px;
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 0 8px;
  border: 0;
  border-bottom: 1px solid var(--line);
  background: transparent;
  color: var(--ink);
  font-family: inherit;
  font-size: 1rem;
  text-align: left;
  cursor: pointer;
}
.province-row.active { font-weight: 700; color: var(--accent); }
.province-name { flex: 1; }
.check { flex-shrink: 0; }
.empty { padding: 20px 8px; color: var(--muted); }
.retry-link {
  margin-left: 6px; padding: 0; border: none; background: none;
  color: var(--accent); font: inherit; font-weight: 600; cursor: pointer; text-decoration: underline;
}
.retry-link:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; border-radius: 4px; }
</style>
