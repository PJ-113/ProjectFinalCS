# ระบบพยากรณ์ค่า PM2.5 และให้คำแนะนำด้านสุขภาพอากาศตามกลุ่มผู้ใช้

ระบบพยากรณ์ค่าฝุ่น PM2.5 ล่วงหน้า 24 ชั่วโมง ครอบคลุม 20 จังหวัดภาคตะวันออกเฉียงเหนือ (โครงงาน
capstone) — ใช้โมเดลเดียวที่ฝึกสอนร่วมจากหลายจังหวัด (Pooled Model) หลัง **Dynamic Routing**,
อธิบายผลด้วย SHAP + ข้อความภาษาไทย (NLG), ประเมินความเสี่ยงเฉพาะบุคคล และแสดงผลผ่าน
Progressive Web App (Vue 3)

## คุณสมบัติหลัก

- **พยากรณ์ 24 ชม.** ด้วย LightGBM / XGBoost (Pooled Model เดียวฝึกสอนร่วมจาก 17 จังหวัด ใช้
  พิกัด lat/lon เป็นฟีเจอร์ จึงพยากรณ์อีก 3 จังหวัดที่ไม่มีข้อมูลฝึกสอนได้ — Zero-shot) แบบ Direct
  Multi-Horizon (24 horizon × 3 ควอนไทล์ต่อโมเดล) พร้อมช่วงพยากรณ์ P05–P95 (Conformal Prediction)
- **Dynamic Routing** — เลือกโมเดลที่ดีที่สุดต่อจังหวัดและ horizon โดยอัตโนมัติ 3 ระดับ: ความสดของ
  ข้อมูลเพื่อนบ้าน → Circuit Breaker (ข้อมูลสูญหายเกินเกณฑ์) → เทียบ Rolling R² ระหว่าง XGBoost/
  LightGBM — ตกไปใช้ Persistence (คงค่าล่าสุด) เมื่อข้อมูลไม่พร้อม
- **ไม่มี Calibration Layer** — ทั้งข้อมูลฝึกสอนและข้อมูล live ดึงจาก **OpenAQ v3** สเกลเดียวกันอยู่แล้ว
- **กลไกจัดการข้อมูลสูญหาย** — เติมค่าสถานีเงียบด้วย IDW+Ridge Regression (H-lite), ทางสำรองเมื่อ
  OpenAQ/Open-Meteo ดึงข้อมูลไม่ได้ชั่วคราว
- **Explainable Forecast** — SHAP + คำอธิบายภาษาไทยผ่าน Google Gemini (มี NLG safety check
  ตรวจสอบว่าข้อความตรงกับระดับคุณภาพอากาศจริงก่อนแสดงผล)
- **Personalized Risk Score** — ผสานค่าพยากรณ์ + กลุ่มความเสี่ยง + ความหนักกิจกรรมเป็นคะแนน 0–100
  พร้อมหาช่วงเวลาที่เหมาะกับกิจกรรมกลางแจ้งที่สุดในแต่ละวัน
- **จุดความร้อนไฟป่า** — ใช้ข้อมูลจาก NASA FIRMS เป็นฟีเจอร์เสริมการพยากรณ์
- **PWA** — ติดตั้งได้/ออฟไลน์, ระบบผู้ใช้ (login/register/guest/admin), แผนที่ภาพรวมทุกจังหวัด,
  ประวัติการแจ้งเตือนตามจังหวัดหลักที่ตั้งไว้

## Tech stack

| ส่วน | เทคโนโลยี |
|---|---|
| Backend | Flask (`app.py`), APScheduler, psycopg2 |
| ML | LightGBM, XGBoost, scikit-learn, SHAP |
| Database | PostgreSQL (`pm25_forecast`) |
| Frontend | Vue 3 + Vite + vite-plugin-pwa (`frontend/`) |
| NLG | Google Gemini API |
| แหล่งข้อมูล | OpenAQ v3 (PM2.5 — ทั้งฝึกสอนและ live), Open-Meteo (สภาพอากาศ), NASA FIRMS (จุดความร้อนไฟป่า) |

## การติดตั้ง & รัน

```bash
# 1) Python dependencies
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt

# 2) ตั้งค่าความลับ — คัดลอก .env.example เป็น .env แล้วเติมค่าจริง
copy .env.example .env
# ต้องมี OPENAQ_KEY, GEMINI_KEY, SECRET_KEY, POSTGRES_* ครบ — FIRMS_KEY ไม่บังคับ (ไม่ใส่ก็รันได้
# แค่ฟีเจอร์จุดความร้อนไฟป่าจะปิดตัวเองแทน)

# 3) โมเดล — ไฟล์ .pkl ของ LightGBM/XGBoost ไม่ได้ขึ้น git (ไฟล์ใหญ่เกินลิมิตของ GitHub)
#    ดูวิธีขอไฟล์/checksum ที่หัวข้อ "ไฟล์โมเดลที่ไม่ได้อยู่ใน git" ด้านล่างก่อนรันเซิร์ฟเวอร์

# 4) PostgreSQL — ต้องติดตั้ง/รันอยู่ก่อน แล้วสร้าง database เปล่าๆ ชื่อให้ตรงกับ POSTGRES_DB ใน .env
#    (ค่าเริ่มต้นคือ pm25_forecast) แอปสร้างตาราง/คอลัมน์ทั้งหมดเองอัตโนมัติตอนรันครั้งแรก
#    ไม่ต้องรันคำสั่ง migrate ใดๆเอง
createdb pm25_forecast   # หรือ: psql -U postgres -c "CREATE DATABASE pm25_forecast;"

# 5) Build frontend (จำเป็น — app.py เสิร์ฟจาก frontend/dist)
cd frontend && npm install && npm run build && cd ..

# 6) รันเซิร์ฟเวอร์ (พอร์ต 5000) — ตาราง/คอลัมน์ทั้งหมดถูกสร้าง/อัปเดตอัตโนมัติตอนนี้
python app.py
```

> ระหว่างพัฒนา frontend: `cd frontend && npm run dev` (hot-reload + proxy `/api` ไป :5000)
> รันคู่กับ `python app.py`

### Local LLM สำหรับสรุปวันนี้ (Ollama)

สรุปวันนี้ฉบับ local (Typhoon 2 8B) ต้องมี [Ollama](https://ollama.com) รันอยู่บนเครื่องเดียวกับ `app.py` (CHANGELOG 338) ถ้าไม่มี แอปยังรันได้ตามปกติ ส่วนฉบับ local จะไม่ถูกสร้าง และระบบจะลองใหม่รอบถัดไป

```bash
winget install Ollama.Ollama                              # หรือโหลดจาก ollama.com
ollama pull scb10x/llama3.1-typhoon2-8b-instruct           # ~4.9 GB
ollama list                                                # ต้องเห็นโมเดลนี้ และ server ตอบที่ http://127.0.0.1:11434
```

- ต้องมี GPU ที่มี VRAM อย่างน้อย 8 GB (วัดบน RTX 5060 Laptop 8 GB: โมเดลใช้ ~6 GB) ถ้ารันบน CPU จะช้ามาก
- สวิตช์ใน `app.py`:
    - `NLG_PROVIDER`: ตัวหลักใน `daily_summary`
    - `NLG_COMPARE_LOCAL`: สร้างและแสดงฉบับ local คู่กัน
    - `LOCAL_LLM_MODEL`: ชื่อโมเดลใน Ollama

## โครงสร้างโปรเจกต์

```
app.py                 # Flask backend (REST API + เสิร์ฟ SPA + Dynamic Routing + NLG)
requirements.txt       # Python dependencies
frontend/              # Vue 3 SPA + PWA (build ด้วย Vite)
models/                # โมเดล .pkl (LightGBM/XGBoost pooled) + ตาราง conformal calibration
data/                  # ชุดข้อมูลเทรน (.csv) + ทะเบียนจังหวัด (province_station_registry.json)
scripts/               # สคริปต์รันเดี่ยว แยกตามหน้าที่ (ดู scripts/README.md)
  data/  training/  evaluation/  experiments/  diagnostics/  tools/  legacy/
tests/unit/            # pytest (CI รัน) — ไม่ต้องมี DB/โมเดลจริง
tests/manual/          # สคริปต์ทดสอบรันตรง แตะ DB/เครือข่ายจริง
figures/               # กราฟ/ภาพผลการทดลอง (ส่วนใหญ่ไม่ได้ขึ้น git — regenerate ได้จาก scripts/)
```

## สคริปต์สำคัญ (`scripts/`)

`scripts/` แยกโฟลเดอร์ตามหน้าที่ ดูคำอธิบายแต่ละหมวดและตารางชื่อเก่า→ชื่อใหม่ได้ที่ [scripts/README.md](scripts/README.md) — รายการด้านล่างคือไฟล์ที่จำเป็นต่อการรัน

**Pipeline เตรียมข้อมูล + เทรนโมเดล** (รันตามลำดับถ้าต้องสร้างโมเดลใหม่ ดูหัวข้อ "ถ้าไฟล์หาย" ด้านล่าง):
- `data/build_province_registry.py` — สร้าง registry 20 จังหวัด (query OpenAQ v3 โดยตรง)
- `data/build_dataset.py` → `data/add_neighbor_feature.py` → `data/add_fire_hotspot_feature.py` → `data/add_neighbor_trend_feature.py` — 4 ขั้นตอนเตรียมข้อมูล (เรียกรวมด้วย `data/rebuild_dataset_pipeline.py`)
- `diagnostics/dataset_alignment.py` — ตรวจสอบ timestamp alignment หลัง rebuild
- `data/annotate_registry_timestamp_offset.py` — วัด/เขียน offset เวลาของแต่ละสถานีลง registry
- `training/train_models.py` — **สคริปต์เทรนหลัก** (LightGBM+XGBoost pooled v3, source of truth ของ `FEATURE_COLS`/`DATA_PATH`/split ที่สคริปต์อื่นโหลดผ่าน `importlib`)

**ประเมินผล/ใช้งานจริงใน `app.py`**:
- `evaluation/shap_analysis.py` — **ถูก `app.py` import ตรง** สำหรับคำอธิบาย SHAP
- `evaluation/backtest_recent.py`, `evaluation/zeroshot_transfer.py`, `evaluation/zeroshot_real_provinces.py` — ประเมินผล/zero-shot
- `experiments/feature_set_timeblocked_cv.py` — วิธีมาตรฐานของโปรเจกต์สำหรับตัดสินใจเพิ่ม/ตัดฟีเจอร์
- `experiments/imputation_accuracy.py`, `training/export_imputation_h_lite.py` — สูตร/config การเติมค่าสถานีเงียบ (H-lite)
- `diagnostics/summarize_target_latency.py` — คำนวณค่าคงที่ `IMPUTATION_MIN_K` จาก latency log จริง
- `tools/promote_admin.py` — ops utility สร้าง admin user

**เทส**: `pytest tests/unit` (CI รัน, ไม่ต้องมี DB/โมเดลจริง) และ `python tests/manual/test_xxx.py` (สคริปต์รันตรง แตะ DB/เครือข่ายจริง)

## ไฟล์โมเดลที่ไม่ได้อยู่ใน git

โมเดลที่ `app.py` ใช้อยู่ (v3, `_20260919_203455`) มีขนาดเกิน 100 MB ต่อไฟล์ ซึ่งเป็นขีดจำกัดของ GitHub จึงไม่ได้ commit
ไฟล์ conformal และตารางสรุปผลของโมเดลนี้ (ขนาดเล็ก) อยู่ใน git แล้ว (`models/conformal_calibration_{lgb,xgb}_20260919_203455.csv`,
`models/multiprovince_eval_summary_20260919_203455.csv`)

### ไฟล์ที่ต้องมีจึงจะรัน `python app.py` ได้

วางไว้ในโฟลเดอร์ `models/` (ชื่อไฟล์ต้องตรงตามนี้ เพราะ `app.py` อ้างชื่อเหล่านี้)

| ไฟล์ | ขนาด (ไบต์) | SHA-256 |
|---|---|---|
| `lgb_pm25_multiprovince_residual_bagged_quantile_20260919_203455.pkl` | 167,347,473 | `6596666cd72f450613b6d2a15896700dc936c222d3e9253742e4edff897ad898` |
| `xgb_pm25_multiprovince_residual_bagged_quantile_20260919_203455.pkl` | 598,681,006 | `37ecdb91f0bb532873b4baed38e56bb3dcc96ff800225a9cfe65e16a520cb6d8` |

ตรวจว่าไฟล์ที่ดาวน์โหลด/กู้คืนมาไม่เสียหาย (ค่า SHA-256 ต้องตรงกับตาราง):

```
python -c "import hashlib,sys; h=hashlib.sha256(open(sys.argv[1],'rb').read()).hexdigest(); print(h)" models/<ชื่อไฟล์>.pkl
```

### ที่เก็บโมเดล

- GitHub Release : https://github.com/PJ-113/ProjectFinalCS/releases/tag/model-v3-20260919_203455 — อัปโหลดเมื่อ 2026-09-21 ขนาดตรงกับต้นฉบับ
  ดาวน์โหลดด้วย `gh release download model-v3-20260919_203455 --repo PJ-113/ProjectFinalCS --dir models`

### ถ้าไฟล์หาย

เทรนใหม่ได้จากสคริปต์ แต่ผลอาจไม่เหมือนเดิมทุกตัวเลข เพราะ OpenAQ อาจแก้ข้อมูลย้อนหลัง
1. `python scripts/data/rebuild_dataset_pipeline.py` (ดึงข้อมูลและสร้างชุดข้อมูลสะอาด พร้อม offset ป้ายเวลาจาก registry)
2. `python scripts/training/train_models.py` (20 feature, hyperparameter ที่จูนแล้วอยู่ในสคริปต์)
3. ปรับ path/ชื่อโมเดลใน `app.py` ให้ตรงกับไฟล์ใหม่ (`LGB_MODEL_PATH`, `XGB_MODEL_PATH`, `CONFORMAL_*`, `MODEL_LGB`, `MODEL_XGB`)

ชุดข้อมูลเทรน (`data/multiprovince_pm25_features_raw_spatial_k1_firehotspot_nbtrend_20260919_174805.csv`)
และข้อมูลจุดความร้อน (`data/firms_hotspots_isaan_*.csv`) ก็ไม่ได้อยู่ใน git เหมือนกัน (ไฟล์ใหญ่เกินลิมิต) และไม่มีที่สำรองไว้ที่ไหน —
ถ้าหาย ดึงข้อมูลใหม่ได้ด้วยคำสั่งข้างบน แต่ตัวเลขอาจไม่เหมือนเดิมเป๊ะเหมือนที่บอกไว้แล้ว

## ข้อจำกัดการใช้งาน

- **ระบบนี้ไม่ใช่คำแนะนำทางการแพทย์** ผลพยากรณ์ PM2.5 และคะแนนความเสี่ยง (Risk Score) เป็นเครื่องมือช่วยตัดสินใจทั่วไปเท่านั้น ไม่สามารถใช้แทนคำแนะนำจากแพทย์หรือผู้เชี่ยวชาญด้านสุขภาพได้
- ค่าออฟเซ็ตที่ใช้ปรับคะแนนความเสี่ยงตามกลุ่มเสี่ยงและความหนักของกิจกรรม เป็น**พารามิเตอร์เชิงออกแบบที่กำหนดขึ้นเพื่อสาธิตหลักการ** ไม่ใช่ค่าทางการแพทย์ที่ผ่านการรับรองหรืออ้างอิงจากงานวิจัยทางคลินิก
- ผู้ใช้ที่มีภาวะสุขภาพเฉพาะ (เช่น โรคระบบทางเดินหายใจ โรคหัวใจ) ควรปรึกษาแพทย์เพื่อขอคำแนะนำที่เหมาะกับตนเองโดยตรง ไม่ควรอิงจากคะแนน/คำแนะนำของระบบนี้เพียงอย่างเดียว
