# scripts/

สคริปต์รันเดี่ยว รันจาก root ของโปรเจกต์ด้วย `python scripts/<หมวด>/<ไฟล์>.py` ไม่มี shared library
ทุกไฟล์หา root ด้วย `_ROOT = dirname(dirname(dirname(__file__)))` สคริปต์ที่ใช้โค้ดของไฟล์อื่นจะโหลดผ่าน `importlib` ด้วย path
(เช่น `os.path.join(_ROOT, "scripts", "training", "train_models.py")`) ย้ายหรือเปลี่ยนชื่อไฟล์จึงต้องแก้ผู้เรียกด้วย
สคริปต์ส่วนใหญ่ใช้ชุดข้อมูลตาม `DATA_PATH` ใน `training/train_models.py` รันใหม่จึงได้ผลบนข้อมูลชุดปัจจุบัน

| โฟลเดอร์ | ใช้ทำอะไร |
|---|---|
| `data/` | ดึงข้อมูลดิบ (OpenAQ, Open-Meteo, FIRMS, OSM) สร้างชุดข้อมูลเทรนและทะเบียนจังหวัด |
| `training/` | เทรนและจูนโมเดลที่ใช้จริง และ export ไฟล์ที่ `app.py` โหลด |
| `evaluation/` | วัดผลโมเดล: backtest, zero-shot, เทียบ persistence, ความสามารถในการเตือน, SHAP |
| `experiments/` | การทดลองที่ใช้ตัดสินใจออกแบบ: เลือก feature, conformal, การเติมค่า, ค่าอากาศสำรอง |
| `diagnostics/` | ตรวจข้อมูลสด สถานี และ API, train-serve parity, ทิศทางปัจจัยในสรุปรายวัน, สรุป log |
| `tools/` | เครื่องมือ dev: cert สำหรับทดสอบบนมือถือ, ตั้ง admin, จำลอง Web Push |
| `legacy/` | ระบบเก่า (ขอนแก่นสถานีเดียว, Air4Thai, Prophet, โมเดล v1/v2) ไม่ได้ใช้แล้ว เก็บไว้เป็นประวัติ |

เทสอยู่ที่ `tests/manual/` เป็นสคริปต์รันตรง (`python tests/manual/<ไฟล์>.py`) ที่แตะ DB และเครือข่ายจริง

เครื่องหมาย † ในตารางด้านล่าง = สคริปต์ผูกกับข้อมูลหรือโมเดลรุ่นก่อน v3 (ก่อนแก้ป้ายเวลา OpenAQ วันที่ 2026-09-19)
ผลที่ได้ใช้เป็นประวัติเท่านั้น

## data/

| สคริปต์ | ใช้ทำอะไร |
|---|---|
| `build_province_registry.py` | สร้าง `data/province_station_registry.json` 20 จังหวัด จาก OpenAQ `/v3/locations` (เลือก sensor และสถานีให้เอง) |
| `annotate_registry_timestamp_offset.py` | วัดว่าป้ายเวลา `/measurements` ของแต่ละสถานีเลื่อนกี่ชั่วโมงเทียบกับ `/hours` แล้วเขียนลงทะเบียน (สำรองไฟล์เดิมก่อน) |
| `rebuild_dataset_pipeline.py` | สร้างชุดข้อมูลเทรนทั้งสาย: เรียก 4 สคริปต์ด้านล่างต่อกัน แล้วเขียน manifest |
| `build_dataset.py` | ขั้น 1: ดึง PM2.5 (OpenAQ) และสภาพอากาศ (Open-Meteo) จัดการช่องว่าง สร้าง lag/rolling/target |
| `add_neighbor_feature.py` | ขั้น 2: `pm25_neighbor_avg` จากจังหวัดที่ใกล้สุด (k=1) |
| `add_fire_hotspot_feature.py` | ขั้น 3: `fire_hotspot_count_100km_24h` จำนวนจุดความร้อนในรัศมี 100 กม. ย้อนหลัง 24 ชม. |
| `add_neighbor_trend_feature.py` | ขั้น 4: `nb_trend_12h` แนวโน้ม 12 ชม. ของจังหวัดเพื่อนบ้าน |
| `fetch_firms_hotspots.py` | ดึงจุดความร้อน FIRMS ย้อนหลังทั้งช่วงเทรน (archive SP ถ้าไม่มีใช้ NRT) |
| `fetch_firms_hotspots_wide.py` | ดึงจุดความร้อนกรอบกว้างรวมประเทศเพื่อนบ้าน ใช้ทดลอง feature ไฟข้ามพรมแดน |
| `fetch_raw_pm25.py` | ดึง PM2.5 ดิบที่ยังไม่เติมช่องว่าง ใช้รู้ว่าชั่วโมงไหนวัดได้จริง (ใช้ในการทดลองเติมค่า) |
| `fetch_extra_weather.py` | ดึงตัวแปรอากาศเพิ่ม (ความสูงชั้นผสม, รังสีดวงอาทิตย์, เมฆ) สำหรับทดลอง feature |
| `fetch_elevation.py` | ดึงความสูงจากระดับน้ำทะเลของแต่ละจังหวัดลงทะเบียน |
| `fetch_amenity_density.py` | ดึงจำนวนร้านค้าและสถานที่ (OSM) รอบสถานี เป็นตัวแทนความหนาแน่นเมือง |
| `fetch_building_density.py` | ดึงจำนวนอาคาร (OSM) รอบสถานี |
| `export_weather_climatology.py` | สร้างตารางค่าอากาศเฉลี่ย (จังหวัด × เดือน × ชั่วโมง) ที่ `app.py` ใช้เมื่อดึง Open-Meteo ไม่ได้ |

## training/

| สคริปต์ | ใช้ทำอะไร |
|---|---|
| `train_models.py` | **สคริปต์เทรนหลัก**: LightGBM + XGBoost pooled v3 ครบ 24 horizon × 3 quantile พร้อมตาราง conformal เป็นที่กำหนด `FEATURE_COLS`, `DATA_PATH` และการแบ่งข้อมูลที่สคริปต์อื่นใช้ |
| `tune_hyperparams.py` | จูน hyperparameter (random search บน calib split) ค่าที่ได้ใส่ไว้ใน `train_models.py` |
| `tune_quantile_heads.py` | ทดลองปรับหัว P05/P95 (sample weight, hyperparameter แยก) |
| `tune_sample_weight.py` | ทดลองให้น้ำหนักแถวฝุ่นสูงมากขึ้น |
| `export_imputation_h_lite.py` | export ค่าสัมประสิทธิ์การเติมค่าสถานีที่เงียบ (H-lite) เป็น JSON ที่ `app.py` โหลด และตรวจว่าตรงกับสูตรในการทดลอง |

## evaluation/

| สคริปต์ | ใช้ทำอะไร |
|---|---|
| `compare_model_vs_persistence.py` | เทียบโมเดลกับ persistence บน test set แยกตาม horizon, ฤดู, ระดับฝุ่น |
| `accuracy_mape.py` | Accuracy = 100% − MAPE บน test set |
| `interpolation_effect.py` | แถวที่ค่า PM2.5 เป็นค่าเติม (มีข้อมูลอนาคตปน) ทำให้ MAE บน test ดีเกินจริงแค่ไหน |
| `split_effect.py` | split ที่แบ่งทีละจังหวัดตามจำนวนแถว (ช่วงเวลาทับกันข้ามจังหวัด) ทำให้ MAE บน test ดีเกินจริงแค่ไหน |
| `coverage_effect.py` | ผลของค่าเติมและ split เดียวกันต่อ coverage ของช่วง 90% และ coverage รายจังหวัด |
| `live_window_edge_effect.py` | การเติมช่องว่างตอนต้นหน้าต่าง 48 ชม. ใน `build_feature_row()` ทำให้ feature ตอนใช้งานจริงต่างจากตอนเทรนกี่แถว และ MAE ต่างเท่าไร |
| `backtest_burning_season.py` | MAE และ coverage ช่วงฤดูฝุ่น (ก.พ.–เม.ย.) เทียบช่วงปกติ |
| `backtest_dayahead_dust_episodes.py` | จำลองพยากรณ์ทั้งวันล่วงหน้าตอน 00:00 น. ในช่วงฝุ่นสูง ปี 2026 |
| `backtest_recent.py` † | backtest กับข้อมูลจริงหลังช่วงเทรน (ผูกกับโมเดลรุ่นแรก `_20260913`) |
| `alert_capability_hourly.py` | ความสามารถในการเตือนภายใน 24 ชม.: ใช้ค่าพยากรณ์ เทียบกับใช้ขอบบน P95 และ persistence |
| `alert_capability_per_province.py` | recall/precision/F1 ของการเตือนรายวัน แยกรายจังหวัด ที่เกณฑ์ 37.5 และ 50 |
| `backtest_dynamic_routing.py` | จำลอง Dynamic Routing (`select_model()` ตัวจริง) ทีละชั่วโมงบน test set |
| `dynamic_routing_table14.py` | MAE/RMSE/R² ของ Dynamic Routing เฉลี่ย 24 horizon เทียบ LightGBM, XGBoost, persistence |
| `ensemble_vs_routing.py` | เทียบ Dynamic Routing กับการเฉลี่ยสองโมเดล (ensemble) |
| `rolling_r2_stability.py` | ตรวจว่า rolling R² ที่ใช้เลือกโมเดลผันผวนแค่ไหนเมื่อมีคู่ข้อมูลน้อย (ข้อมูลจริงจาก `prediction_log`) |
| `dynamic_routing_live_behavior.py` | สัดส่วนที่ระบบจริงเลือก LightGBM / XGBoost / naive_fallback |
| `holdout_post_training.py` | วัดโมเดลที่ติดตั้งบนข้อมูลหลังช่วงเทรน (ก.ค. 2569 เป็นต้นไป) ที่ไม่เคยใช้ปรับโมเดล เทียบ persistence, LGB กับ XGB แบบจับคู่ และ routing |
| `live_vs_persistence.py` | เทียบโมเดลกับ persistence บนข้อมูลจริงที่บันทึกใน DB |
| `neighbor_staleness_sensitivity.py` | ข้อมูลเพื่อนบ้านเก่าได้นานแค่ไหนโมเดลยังดีกว่า persistence (ใช้ตรวจเกณฑ์ `NEIGHBOR_FRESH_HOURS` ใน `app.py`) |
| `live_degradation_sensitivity.py` † | ผลของ feature เพื่อนบ้านที่เก่าหรือหายต่อ MAE (ผูกกับโมเดล v2) |
| `fallback_interval_coverage.py` | ช่วง 90% ยังครอบคลุมไหมเมื่อ feature เพื่อนบ้านมาจากนโยบายสำรอง |
| `zeroshot_real_provinces.py` | ผลของโมเดลกับ 3 จังหวัด zero-shot (นครพนม, ร้อยเอ็ด, มหาสารคาม) |
| `zeroshot_lopo.py` | leave-one-province-out ทั้ง 17 จังหวัด: ระยะห่างจากจังหวัดที่เทรนสัมพันธ์กับ MAE ไหม |
| `zeroshot_lopo_confounders.py` | ปัจจัยอื่นที่อาจอธิบาย MAE ของ LOPO (ความสูง, ข้อมูลหาย, ระดับฝุ่น ฯลฯ) |
| `zeroshot_spatial_distance.py` | MAE ของจังหวัด zero-shot เทียบระยะทางไปจังหวัดที่เทรน (3 จุด เชิงคุณภาพ) |
| `zeroshot_transfer.py` † | เทียบการเทรนแบบรวมกับไม่รวมจังหวัดทดสอบ (ใช้ชุดข้อมูล `_20260913`) |
| `zeroshot_leakage_effect.py` | ค่า PM2.5 ของจังหวัด zero-shot ที่เข้าไปใน feature เพื่อนบ้านของชุดเทรน ทำให้ MAE ของ zero-shot ดีเกินจริงแค่ไหน (ร้อยเอ็ดเป็นตัวควบคุม) |
| `compare_zeroshot_neighbor_pm25.py` | ค่าจริงของจังหวัด zero-shot สัมพันธ์กับเพื่อนบ้านที่เทรนแค่ไหน |
| `compare_zeroshot_neighbor_predicted.py` | ค่าพยากรณ์ของจังหวัด zero-shot เทียบค่าจริงของตัวเองและของเพื่อนบ้าน |
| `shap_analysis.py` | SHAP ของโมเดล v3 รันเป็นสคริปต์ได้ผลรวมบน test set และ `app.py` import ไปใช้ทำสรุปรายวัน |
| `shap_divergence_by_horizon.py` † | หา horizon ที่ SHAP ของ LightGBM กับ XGBoost ต่างกันมากสุด (ผูกกับโมเดลขอนแก่นรุ่นเก่า) |

## experiments/

**เลือก feature**

| สคริปต์ | ใช้ทำอะไร |
|---|---|
| `feature_set_timeblocked_cv.py` | CV แบบบล็อกเวลาครอบคลุมฤดูฝุ่น ใช้ตัดสินชุด feature ของ v3 |
| `feature_set_clean_data.py` | ทดสอบ feature เพื่อนบ้าน, จุดความร้อน, ช่วงเวลา บนข้อมูลที่แก้ป้ายเวลาแล้ว |
| `feature_drop_time_cyclical.py` | ตัด feature ช่วงเวลาของวัน/เดือน/วันในสัปดาห์ ออกได้ไหม |
| `time_cyclical_drop.py` | หาสาเหตุว่าทำไมตัด feature ช่วงเวลาแล้ว MAE ดีขึ้น |
| `feature_drop_neighbor_avg_cv.py` | ตัด `pm25_neighbor_avg` ออกได้ไหม (เกณฑ์ไม่แย่ลง) |
| `feature_spatial_lag.py` † | ทดสอบ feature ค่าเฉลี่ยเพื่อนบ้านครั้งแรก |
| `feature_spatial_lag_k.py` | ใช้เพื่อนบ้านกี่จังหวัด (k) |
| `feature_fire_hotspot.py` | ทดสอบ feature จุดความร้อน |
| `feature_fire_hotspot_window.py` † | เลือกรัศมีและหน้าต่างเวลาของจุดความร้อน |
| `feature_fire_wide_cv.py` | ทดสอบจุดความร้อนกรอบกว้างและทิศต้นลม |
| `feature_candidates.py` | ทดสอบ feature ใหม่ทีละตัว (FIRMS แบบอื่น, ฝนสะสม ฯลฯ) บน calib split |
| `feature_neighbor_trend_variants.py` | หน้าต่างแนวโน้มเพื่อนบ้าน 1/3/6/12 ชม. |
| `diurnal_nb_trend_hypothesis.py` | แนวโน้มเพื่อนบ้านกลางคืนกับกลางวันสัมพันธ์กับฝุ่นตอนเช้าต่างกันไหม |
| `diurnal_nb_trend_cv.py` | แยกแนวโน้มเพื่อนบ้านเป็น 2 feature ช่วยพยากรณ์ตอนเช้าไหม |
| `feature_elevation.py` | ทดสอบความสูงจากระดับน้ำทะเลเป็น feature |
| `feature_amenity_density.py` | ทดสอบความหนาแน่นเมืองเป็น feature |
| `ablation_feature_groups.py` | ตัด feature ทีละกลุ่ม |
| `ablation_individual_features.py` | ตัด feature ทีละตัว |
| `timestamp_shift_leakage.py` | วัดว่าป้ายเวลาที่เลื่อน 23 ชม. ทำให้ feature เพื่อนบ้านรั่วข้อมูลอนาคตแค่ไหน |
| `confirm_v3_on_test.py` | ยืนยันชุด feature และ hyperparameter ของ v3 บน test split (ครั้งเดียว) |
| `confirm_improvements_on_test.py` † | ยืนยันการจูนบน test split (ชุดข้อมูลก่อนแก้ป้ายเวลา) |
| `confirm_fire_upwind_on_test.py` | ยืนยัน feature ไฟทิศต้นลมบน test split |
| `train_models_all20.py` | เทรนรวม 20 จังหวัด เทียบกับโมเดลจริงที่เทรน 17 จังหวัด |

**ลักษณะข้อมูล**

| สคริปต์ | ใช้ทำอะไร |
|---|---|
| `spatial_correlation.py` | ความสัมพันธ์ของ PM2.5 ระหว่างจังหวัดเทียบกับระยะทาง |
| `humidity_correlation.py` | ความชื้นกับ PM2.5 แยกหน้าหนาว |
| `elevation_vs_pm25.py` | ความสูงจากระดับน้ำทะเลกับความผันผวนของ PM2.5 |
| `amenity_density_vs_pm25.py` | ความหนาแน่นเมืองกับรูปแบบ PM2.5 |
| `gap_distribution.py` | ความยาวช่องว่างของข้อมูล PM2.5 จริง |
| `retrain_window_2024_2026.py` | ช่วงข้อมูล 2024–2026 มีข้อมูลฤดูฝุ่นพอไหม |
| `rain_vs_error.py` | ฝนตกสัมพันธ์กับความคลาดเคลื่อนของโมเดลไหม |

**ช่วงความเชื่อมั่น (conformal)**

| สคริปต์ | ใช้ทำอะไร |
|---|---|
| `conformal_mondrian_configs.py` | แบ่งกลุ่มตามค่าพยากรณ์แล้วคำนวณ q_hat แยกกลุ่ม หลายแบบ เทียบ q_hat ค่าเดียว |
| `conformal_by_severity.py` | แบ่ง 2 กลุ่ม (ฝุ่นสูง 10% บน กับที่เหลือ) |
| `conformal_by_volatility.py` | แบ่งกลุ่มตามความผันผวนของจังหวัด |
| `conformal_province_severity.py` | แบ่งตาม (จังหวัด, ระดับฝุ่นเทียบจังหวัดตัวเอง) |
| `conformal_province_global_severity.py` | แบ่งตาม (จังหวัด, ระดับฝุ่นเกณฑ์เดียวกันทุกจังหวัด) |
| `quantile_heads_equal_width.py` | เทียบหัว quantile แบบต่างๆ ที่ความกว้างช่วงเท่ากัน |

**การเติมค่าเมื่อสถานีเงียบ**

| สคริปต์ | ใช้ทำอะไร |
|---|---|
| `imputation_accuracy.py` | เทียบวิธีเติมค่า PM2.5 ที่หายกับค่าจริง (ที่มาของวิธี H-lite) |
| `imputation_downstream.py` | เติมค่าแล้วพยากรณ์ต่อ ดีกว่า persistence ไหม |
| `imputation_interval_recalibration.py` | ปรับช่วง 90% ใหม่ตามจำนวนชั่วโมงที่เงียบ |

**สภาพอากาศ**

| สคริปต์ | ใช้ทำอะไร |
|---|---|
| `weather_fallback.py` | ใช้ค่าอากาศเก่าได้นานแค่ไหน และค่าเฉลี่ยรายเดือน/ชั่วโมงใช้แทนได้ไหม (ที่มาของเกณฑ์ 2 ชม.) |
| `weather_horizon_oracle.py` | ถ้ารู้อากาศ ณ เวลาเป้าหมายแม่นยำ จะลด MAE ได้แค่ไหน (เพดานบน) |
| `weather_train_serve_skew.py` | ข้อมูลอากาศตอนเทรน (Archive) ต่างจากตอนใช้งาน (Forecast) แค่ไหน ผ่าน Historical Forecast API |
| `weather_skew_previous_runs.py` | วัดความต่างเดียวกันด้วย Previous Runs API |

## diagnostics/

| สคริปต์ | ใช้ทำอะไร |
|---|---|
| `forecast_all_provinces.py` | เรียก `/api/forecast` ครบ 20 จังหวัดด้วยข้อมูลสด แล้วตรวจผลและการบันทึก DB |
| `app_feature_parity.py` | feature เพื่อนบ้านและจุดความร้อนที่ `app.py` คำนวณ ตรงกับชุดข้อมูลเทรนไหม |
| `live_feature_parity.py` | สูตร feature แบบใช้งานจริงตรงกับชุดข้อมูลเทรนไหม (ไม่เรียก `app.py`) |
| `dataset_alignment.py` | พิสูจน์ว่าชุดข้อมูลที่สร้างใหม่มีเวลาถูกต้อง |
| `openaq_timestamp_shift.py` | หาว่าป้ายเวลา `/measurements` เลื่อนกี่ชั่วโมง ต่อสถานี และคงที่ไหม |
| `live_data_availability.py` | อายุข้อมูลล่าสุดของ OpenAQ ทั้ง 20 จังหวัดตอนนี้ |
| `target_data_latency.py` | วัดความหน่วงของข้อมูลล่าสุดต่อจังหวัด เก็บสะสมลงไฟล์ |
| `summarize_target_latency.py` | สรุปความหน่วงจาก log เพื่อกำหนด `IMPUTATION_MIN_K` (รันใหม่เมื่อพฤติกรรม OpenAQ เปลี่ยน) |
| `capture_live_weather.py` | เก็บค่าอากาศปัจจุบันจาก Forecast API ไว้เทียบกับข้อมูลเทรนภายหลัง |
| `check_nlg_factor_directions.py` | ตรวจว่าข้อความอธิบายปัจจัยในสรุปรายวันตรงกับทิศทางที่โมเดลเรียนรู้ (รันใหม่ทุกครั้งที่เทรนใหม่) |
| `gemini_latency.py` | วัดเวลาตอบของ Gemini เพื่อตั้ง timeout |
| `push_log_summary.py` | สรุปประวัติการส่ง Web Push จากตาราง `push_log` |
| `firms_api_access.py` | ทดสอบการเข้าถึง FIRMS API |
| `firms_nrt_vs_sp.py` | เทียบจุดความร้อนแบบ NRT (ใช้งานจริง) กับ SP (ใช้เทรน) |
| `boundary_layer_height_availability.py` | Open-Meteo มีความสูงชั้นผสมครบช่วงไหม |
| `loei_station_status.py` | ตรวจว่าทำไมสถานีจังหวัดเลยไม่มีข้อมูล และมีสถานีสำรองไหม |
| `mahasarakham_sensor_quality.py` | ตรวจคุณภาพข้อมูลสถานีมหาสารคามเทียบจังหวัดข้างเคียง |
| `amenity_density_quality.py` | จำนวนร้านค้าและสถานที่ใน OSM ใช้แทนความหนาแน่นเมืองได้ไหม |
| `building_count_anomaly.py` | ตรวจจำนวนอาคารใน OSM ที่ผิดปกติ |

## tools/

| สคริปต์ | ใช้ทำอะไร |
|---|---|
| `run_mobile_test.ps1` | เตรียมทุกอย่างสำหรับทดสอบ Web Push บนมือถือผ่าน LAN ในคำสั่งเดียว |
| `generate_dev_cert.py` | สร้าง TLS cert สำหรับทดสอบผ่าน HTTPS บนมือถือ |
| `promote_admin.py` | ตั้ง user ให้เป็น admin |
| `simulate_push_notification.py` | ส่ง Web Push ทดสอบไปยังเครื่องที่สมัครไว้: `current` ส่งข้อความจากข้อมูลจริงรอบล่าสุด (ตัดสินเงื่อนไขแบบเดียวกับ scheduler แต่ไม่ดูว่าเคยส่งแล้วหรือยัง) หรือข้อความตัวอย่างแต่ละแบบ; `list` ดู id เครื่อง, `--sub` ส่งเครื่องเดียว, `--dry-run` ดูข้อความโดยไม่ส่ง |
