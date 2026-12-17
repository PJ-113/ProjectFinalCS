# ระบบพยากรณ์ค่า PM2.5 และให้คำแนะนำด้านสุขภาพอากาศตามกลุ่มผู้ใช้

**ระบบพยากรณ์ค่า PM2.5 และให้คำแนะนำด้านสุขภาพอากาศตามกลุ่มผู้ใช้** พยากรณ์ค่าฝุ่น PM2.5 ล่วงหน้า
24 ชั่วโมงสำหรับ 20 จังหวัดในภาคตะวันออกเฉียงเหนือ แล้วแปลงค่าพยากรณ์เป็นคำแนะนำตามกลุ่มเสี่ยง
และกิจกรรมของผู้ใช้ แสดงผลผ่าน Progressive Web App (Vue 3)

## คุณสมบัติหลัก

### การพยากรณ์

- **โมเดลเดียวใช้ร่วมทุกจังหวัด (Pooled Model)** — LightGBM และ XGBoost ฝึกสอนจากข้อมูล 17 จังหวัด
  โดยใช้พิกัด lat/lon เป็นฟีเจอร์ จึงพยากรณ์อีก 3 จังหวัดที่ไม่มีข้อมูลฝึกสอนได้ (zero-shot)
- **พยากรณ์ตรงทีละชั่วโมง (Direct Multi-Horizon)** — แยกโมเดลต่อชั่วโมงล่วงหน้า (1–24) และต่อควอนไทล์
  (P05/P50/P95) ไม่นำผลพยากรณ์ป้อนกลับซ้ำ พร้อมช่วงพยากรณ์ 90% ที่ปรับด้วย Conformal Prediction
- **Dynamic Routing** — เลือกโมเดลต่อจังหวัดและต่อชั่วโมงล่วงหน้าโดยอัตโนมัติ ถ้าไม่มีข้อมูลจังหวัดข้างเคียง
  ที่สดพอ หรือข้อมูลสูญหายเกินเกณฑ์ (Circuit Breaker) จะใช้ Persistence (คงค่าล่าสุด) แทน
  ถ้าข้อมูลพร้อม จะเลือกระหว่าง LightGBM กับ XGBoost จาก Rolling R² ล่าสุดของจังหวัดนั้น
- **ข้อมูลนำเข้า** — ค่าฝุ่นย้อนหลัง แนวโน้มฝุ่นของจังหวัดข้างเคียง สภาพอากาศ (Open-Meteo) และจุดความร้อน
  ไฟป่า (NASA FIRMS) ค่า PM2.5 มาจาก OpenAQ v3 ทั้งตอนฝึกสอนและตอนใช้งานจริง จึงอยู่สเกลเดียวกัน
  โดยไม่ต้องปรับเทียบ

### เมื่อข้อมูลขาดหาย

- เติมค่าของสถานีที่หยุดส่งข้อมูลชั่วคราว (ไม่เกิน 48 ชั่วโมง) จากสถานีข้างเคียง ด้วย IDW + Ridge Regression
- มีทางสำรองเมื่อ OpenAQ หรือ Open-Meteo ดึงข้อมูลไม่ได้ (endpoint สำรอง แคช และค่าเฉลี่ยตามฤดูกาล)
  พร้อม Circuit Breaker ไม่ให้งานพยากรณ์รายชั่วโมงค้าง
- ผลพยากรณ์ที่สร้างจากค่าประมาณหรือข้อมูลเก่าจะแสดงพร้อมป้ายเตือน และไม่ถูกบันทึกเพื่อประเมินผล

### สำหรับผู้ใช้

- **แจ้งเตือนตามกลุ่มเสี่ยง** — ใช้เกณฑ์ตามประกาศกรมควบคุมมลพิษ พ.ศ. 2566 (ประชาชนทั่วไป 37.5 µg/m³
  กลุ่มเสี่ยง 25.0 µg/m³) แจ้งในแอปและผ่าน Web Push
- **Personalized Risk Score** — คะแนน 0–100 จากค่าฝุ่น กลุ่มเสี่ยง และความหนักของกิจกรรม พร้อมแนะนำ
  ช่วงเวลาที่เหมาะกับกิจกรรมกลางแจ้ง (หรือแจ้งว่าไม่แนะนำ ถ้าทุกชั่วโมงอยู่ในระดับมีผลกระทบต่อสุขภาพ)
  และวิธีป้องกันตัวตามระดับฝุ่น
- **อธิบายผลพยากรณ์** — แสดงปัจจัยหลักจาก SHAP และสรุปประจำวันเป็นภาษาไทยที่สร้างด้วย Google Gemini
  ทุกข้อความต้องผ่านการตรวจ (ระดับฝุ่น แนวโน้ม ตัวเลข และคำต้องห้าม) ถ้าไม่ผ่านจะใช้ข้อความแม่แบบแทน
- **หน้าเว็บอื่นๆ** — แผนที่ภาพรวมทุกจังหวัด ค่าฝุ่นย้อนหลัง 7/30/90 วันพร้อมอันดับทั้งภาค ข่าวฝุ่นอีสาน
  ประวัติการแจ้งเตือน และระบบบัญชีผู้ใช้ (สมัครสมาชิก เข้าสู่ระบบ หรือใช้แบบผู้เยี่ยมชม) ติดตั้งเป็นแอปได้
- **หน้าผู้ดูแลระบบ** — เทียบค่าพยากรณ์กับค่าจริง ความแม่นยำตามชั่วโมงล่วงหน้าเทียบกับ Persistence
  และเทียบ LightGBM กับ XGBoost บนรอบพยากรณ์เดียวกัน

## Tech stack

| ส่วน | เทคโนโลยี |
|---|---|
| Backend | Flask (`app.py`), APScheduler, psycopg2 |
| ML | LightGBM, XGBoost, scikit-learn, SHAP |
| Database | PostgreSQL (`pm25_forecast`) |
| Frontend | Vue 3 + Vite + vite-plugin-pwa (`frontend/`) |
| NLG | Google Gemini API |
| แจ้งเตือน | Web Push (pywebpush + VAPID) |
| แหล่งข้อมูล | OpenAQ v3 (PM2.5 — ทั้งฝึกสอนและ live), Open-Meteo (สภาพอากาศ), NASA FIRMS (จุดความร้อนไฟป่า), Air4Thai (ค่า "ตอนนี้" ที่แสดงบนหน้าเว็บเท่านั้น ไม่ได้ป้อนโมเดล), Google News RSS (หน้าข่าว) |

## การติดตั้งและรัน

คำสั่งด้านล่างเป็นของ Windows (Command Prompt)

```bat
:: 1) Python dependencies
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt

:: 2) ตั้งค่าความลับ: คัดลอก .env.example เป็น .env แล้วเติมค่าจริง
copy .env.example .env
::    ต้องมี OPENAQ_KEY, SECRET_KEY, POSTGRES_* และ VAPID_* ครบ
::    ไม่บังคับ: GEMINI_KEY (ถ้าไม่ใส่ สรุปประจำวันจะใช้ข้อความแม่แบบแทน)
::               FIRMS_KEY (ถ้าไม่ใส่ จำนวนจุดความร้อนจะเป็น 0)
::    คีย์ Web Push (VAPID): สร้างด้วย `vapid --gen` (มากับ py-vapid ใน requirements.txt) จะได้ private_key.pem
::    แล้วใช้ `vapid --applicationServerKey` เอาค่า public key ไปใส่ VAPID_PUBLIC_KEY (ไฟล์ .pem ถูก gitignore ไว้แล้ว)

:: 3) โมเดล: ไฟล์ .pkl ของ LightGBM/XGBoost ไม่ได้อยู่ใน git (ใหญ่เกินขีดจำกัดของ GitHub)
::    ดูวิธีดาวน์โหลดและ checksum ที่หัวข้อ "ไฟล์โมเดลที่ไม่ได้อยู่ใน git" ด้านล่าง

:: 4) PostgreSQL: ติดตั้งและเปิดไว้ก่อน แล้วสร้าง database เปล่าชื่อตรงกับ POSTGRES_DB ใน .env
::    (ค่าเริ่มต้นคือ pm25_forecast)
createdb pm25_forecast
::    หรือ: psql -U postgres -c "CREATE DATABASE pm25_forecast;"

:: 5) Build frontend (จำเป็น เพราะ app.py เสิร์ฟหน้าเว็บจาก frontend/dist)
cd frontend
npm install
npm run build
cd ..

:: 6) รันเซิร์ฟเวอร์ (พอร์ต 5000) ตารางและคอลัมน์ทั้งหมดถูกสร้างอัตโนมัติตอนรันครั้งแรก ไม่ต้อง migrate เอง
python app.py
```

### สำหรับการพัฒนา

**แก้หน้าเว็บ**: รัน `npm run dev` ในโฟลเดอร์ `frontend` คู่กับ `python app.py` แล้วเปิด http://localhost:5173
แก้ไฟล์แล้วหน้าเว็บอัปเดตทันทีโดยไม่ต้อง build ใหม่ (คำขอ `/api` จะถูกส่งต่อไปที่ Flask พอร์ต 5000)

**ทดสอบบนมือถือ** (รวมการแจ้งเตือน Web Push): ให้มือถือกับคอมพิวเตอร์ต่อ Wi-Fi วงเดียวกัน แล้วรันใน PowerShell

```powershell
.\scripts\tools\run_mobile_test.ps1
```

สคริปต์นี้จะหา IP ของเครื่อง สร้างใบรับรอง HTTPS build หน้าเว็บ แล้วรันเซิร์ฟเวอร์ให้มือถือเปิดได้ที่ `https://<IP>:5000`
ต้องใช้ HTTPS เพราะเบราว์เซอร์ยอมให้ขออนุญาตแจ้งเตือนเฉพาะเว็บที่เป็น HTTPS หรือ localhost
บน iPhone ต้องกด "เพิ่มไปยังหน้าจอโฮม" แล้วเปิดจากไอคอนนั้นก่อน จึงจะรับการแจ้งเตือนได้

<details><summary>ถ้าต้องการตั้งค่าเอง</summary>

| ตัวแปร | ผล |
|---|---|
| `HTTPS=1` | รันผ่าน HTTPS และตั้ง session cookie เป็น Secure |
| `LAN=1` | ให้เครื่องอื่นในวงแลนเข้าได้ (ค่าเริ่มต้นรับเฉพาะ 127.0.0.1) |
| `PORT` | เปลี่ยนพอร์ต (ค่าเริ่มต้น 5000) |

ใน Command Prompt ให้ตั้งด้วย `set HTTPS=1` แยกบรรทัดก่อน `python app.py`

</details>

## โครงสร้างโปรเจกต์

```
app.py                 # Flask backend (REST API + เสิร์ฟ SPA + Dynamic Routing + NLG)
requirements.txt       # Python dependencies
frontend/              # Vue 3 SPA + PWA (build ด้วย Vite)
models/                # โมเดล .pkl (LightGBM/XGBoost pooled) + ตาราง conformal calibration
data/                  # ชุดข้อมูลเทรน (.csv) + ทะเบียนจังหวัด (province_station_registry.json)
scripts/               # สคริปต์รันเดี่ยว แยกตามหน้าที่ (ดู scripts/README.md)
  data/  training/  evaluation/  experiments/  diagnostics/  tools/  legacy/
tests/manual/          # สคริปต์ทดสอบรันตรง แตะ DB/เครือข่ายจริง
figures/               # กราฟ/ภาพผลการทดลอง (ส่วนใหญ่ไม่ได้ขึ้น git — regenerate ได้จาก scripts/)
```

## สคริปต์สำคัญ (`scripts/`)

คำอธิบายของทุกสคริปต์อยู่ที่ [scripts/README.md](scripts/README.md) ด้านล่างนี้มีแค่ส่วนที่เกี่ยวกับการสร้างโมเดลและไฟล์ที่ `app.py` ใช้

**สร้างโมเดลใหม่** (รันตามลำดับ):
1. `data/build_province_registry.py` สร้างทะเบียน 20 จังหวัดจาก OpenAQ v3
2. `data/annotate_registry_timestamp_offset.py` วัด offset ป้ายเวลาของแต่ละสถานีลงทะเบียน (ต้องรันก่อนข้อ 3 เพราะข้อ 3 อ่านค่านี้ตอนดึง PM2.5)
3. `data/rebuild_dataset_pipeline.py` สร้างชุดข้อมูลเทรน (เรียก `build_dataset.py` → `add_neighbor_feature.py` → `add_fire_hotspot_feature.py` → `add_neighbor_trend_feature.py`)
4. `diagnostics/dataset_alignment.py` ตรวจว่าเวลาของชุดข้อมูลถูกต้อง
5. `training/train_models.py` **สคริปต์เทรนหลัก** (LightGBM + XGBoost pooled v3) เป็นที่กำหนด `FEATURE_COLS`, `DATA_PATH` และการแบ่งข้อมูลที่สคริปต์อื่นโหลดผ่าน `importlib`
6. `diagnostics/check_nlg_factor_directions.py` ตรวจว่าข้อความอธิบายปัจจัยในสรุปรายวัน (`_FACTOR_NARRATIVE_TH` ใน `app.py`) ยังตรงกับทิศทางที่โมเดลใหม่เรียนรู้

**ไฟล์อื่นที่ `app.py` ใช้**:
- `evaluation/shap_analysis.py` ถูก `app.py` import ตรง สำหรับคำอธิบาย SHAP
- `models/imputation_h_lite_*.json` (การเติมค่าเมื่อสถานีเงียบ) สร้างด้วย `training/export_imputation_h_lite.py`
- `models/weather_climatology_*.json` (ค่าอากาศเฉลี่ยเมื่อดึง Open-Meteo ไม่ได้) สร้างด้วย `data/export_weather_climatology.py`
- ไฟล์ JSON ทั้งสองอยู่ใน git แล้ว ไม่ต้องรันเอง

**การทดสอบ**: `python tests/manual/test_xxx.py` (สคริปต์รันตรง ใช้ฐานข้อมูลและเครือข่ายจริง แถวทดสอบใช้ปีสมมติ เช่น 2100 และลบทิ้งเองหลังรัน)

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

ตรวจว่าไฟล์ที่ดาวน์โหลดหรือกู้คืนมาไม่เสียหาย (ค่า SHA-256 ต้องตรงกับตาราง):

```
python -c "import hashlib,sys; h=hashlib.sha256(open(sys.argv[1],'rb').read()).hexdigest(); print(h)" models/<ชื่อไฟล์>.pkl
```

### ที่เก็บโมเดล

- GitHub Release: https://github.com/PJ-113/ProjectFinalCS/releases/tag/model-v3-20260919_203455 — อัปโหลดเมื่อ 2026-09-21 ขนาดตรงกับต้นฉบับ
  ดาวน์โหลดด้วย `gh release download model-v3-20260919_203455 --repo PJ-113/ProjectFinalCS --dir models`

### ถ้าไฟล์หาย

เทรนใหม่ได้จากสคริปต์ แต่ผลอาจไม่เหมือนเดิมทุกตัวเลข เพราะ OpenAQ อาจแก้ข้อมูลย้อนหลัง
1. `python scripts/data/rebuild_dataset_pipeline.py` (ดึงข้อมูลและสร้างชุดข้อมูลสะอาด พร้อม offset ป้ายเวลาจาก registry)
2. `python scripts/training/train_models.py` (20 feature, hyperparameter ที่จูนแล้วอยู่ในสคริปต์)
3. ปรับ path/ชื่อโมเดลใน `app.py` ให้ตรงกับไฟล์ใหม่ (`LGB_MODEL_PATH`, `XGB_MODEL_PATH`, `CONFORMAL_*`, `MODEL_LGB`, `MODEL_XGB`)
4. `python scripts/diagnostics/check_nlg_factor_directions.py` แล้วแก้ `_FACTOR_NARRATIVE_TH` ใน `app.py` ถ้าทิศทางของปัจจัยใดเปลี่ยน

ชุดข้อมูลเทรน (`data/multiprovince_pm25_features_raw_spatial_k1_firehotspot_nbtrend_20260919_174805.csv`)
และข้อมูลจุดความร้อน (`data/firms_hotspots_isaan_*.csv`) ก็ไม่ได้อยู่ใน git เช่นกัน (ไฟล์ใหญ่เกินขีดจำกัด) และไม่มีสำเนาสำรอง
ถ้าหาย ดึงข้อมูลใหม่ได้ด้วยขั้นตอนด้านบน แต่ตัวเลขอาจไม่ตรงกับเดิมทุกค่าด้วยเหตุผลเดียวกัน

## ข้อจำกัดการใช้งาน

- **ระบบนี้ไม่ใช่คำแนะนำทางการแพทย์** ผลพยากรณ์ PM2.5 และคะแนนความเสี่ยง (Risk Score) เป็นเครื่องมือช่วยตัดสินใจทั่วไปเท่านั้น ไม่สามารถใช้แทนคำแนะนำจากแพทย์หรือผู้เชี่ยวชาญด้านสุขภาพได้
- เกณฑ์แจ้งเตือน (ประชาชนทั่วไป 37.5 µg/m³ และกลุ่มเสี่ยง 25.0 µg/m³ ค่าเฉลี่ย 24 ชม.) อ้างอิงประกาศกรมควบคุมมลพิษ เรื่อง ดัชนีคุณภาพอากาศของประเทศไทย พ.ศ. 2566 ส่วนค่าออฟเซ็ตตามความหนักของกิจกรรมในคะแนนความเสี่ยง เป็น**พารามิเตอร์เชิงออกแบบที่กำหนดขึ้นเพื่อสาธิตหลักการ** ไม่ใช่ค่าทางการแพทย์ที่ผ่านการรับรองหรืออ้างอิงจากงานวิจัยทางคลินิก
- ผู้ใช้ที่มีภาวะสุขภาพเฉพาะ (เช่น โรคระบบทางเดินหายใจ โรคหัวใจ) ควรปรึกษาแพทย์เพื่อขอคำแนะนำที่เหมาะกับตนเองโดยตรง ไม่ควรอิงจากคะแนน/คำแนะนำของระบบนี้เพียงอย่างเดียว
