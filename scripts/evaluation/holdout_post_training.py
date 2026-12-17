"""
Holdout หลังช่วงเทรน: วัดโมเดล v3 ที่ติดตั้ง (_20260919_203455, ไม่เทรนใหม่) บนข้อมูล 2026-07-02 ถึงวันที่ตัด
ซึ่งอยู่หลังข้อมูลเทรนทั้งหมด และไม่เคยใช้ปรับ weight/feature/hyperparameter ของ v3
(ช่วง 2 ก.ค.-13 ก.ย. เคยใช้ backtest โมเดลรุ่นเก่า _20260913 มาแล้ว; ข้อมูล live ก.ย.-ธ.ค. เคยใช้ตัดสินเรื่องการแจ้งเตือน
P95 กับค่าพยากรณ์ แต่ไม่ได้ใช้ปรับตัวโมเดล)

ขั้นตอน
  0. ตรวจ offset ป้ายเวลา OpenAQ (/hours เทียบ /measurements) 2 ช่วงในช่วง holdout ทุกสถานีต้องตรงกับ registry ไม่งั้นหยุด
  1. สร้าง feature ด้วย pipeline เดิม (build_dataset -> add_neighbor_feature k=1 -> add_fire_hotspot_feature ->
     add_neighbor_trend_feature) ช่วง 2026-06-20 .. WINDOW_END ไฟล์ทั้งหมดอยู่ใน data/holdout_<ts>/
     FIRMS: ดึงทั้ง SP และ NRT ทุก chunk ใช้ SP ถึงวันสุดท้ายที่ SP มีข้อมูล หลังจากนั้นใช้ NRT ติด tag fire_source ทุกแถว
  2. ตรวจความถูกต้อง: แถว 2026-06-24..06-30 เทียบกับ dataset เทรน >= 99% ของแถวต้องอยู่ในเกณฑ์ ไม่งั้นหยุด
     - feature ที่ pipeline คำนวณเอง (pm25, lag/rolling, เพื่อนบ้าน, nb_trend, จุดความร้อน, ลม, ฝน, lat/lon) ต่างไม่เกิน 0.01
     - ค่าอากาศดิบจาก Open-Meteo: อุณหภูมิ <= 0.5 C, ความชื้น <= 1 %, ความกดอากาศ <= 0.2 hPa
     - ผลต่อค่าพยากรณ์ (P50 ทั้งสองโมเดล ครบ 24 horizon, feature ใหม่เทียบ feature เดิม): เฉลี่ย <= 0.05 ug/m3 ไม่งั้นหยุด;
       p99 <= 0.5 ug/m3 ถ้าเกินไม่หยุด แต่บันทึกเป็นข้อจำกัด
     ค่าอากาศใช้เกณฑ์หลวมกว่า เพราะ Open-Meteo archive ปรับค่าย้อนหลังเล็กน้อยหลังสร้าง dataset เทรน (วัดได้: อุณหภูมิต่าง
     เฉลี่ย 0.086 C สูงสุด 0.4 C, ความชื้นสูงสุด 1 %, ความกดอากาศสูงสุด 0.1 hPa ขณะที่ feature ที่ pipeline คำนวณเองตรงกันเป๊ะ)
     เกณฑ์ชุดนี้กำหนดก่อนขั้น 3 คือก่อนเห็นผลของ holdout
  3. วัดผล: P50/P05/P95 (+q_hat) ของ LGB และ XGB ครบ 24 horizon, routing replay (select_model() ตัวจริง, partial feedback,
     3 seed จาก backtest_dynamic_routing.py), persistence; แถวที่ t >= 2026-07-02 และ t+h <= WINDOW_END

เกณฑ์และการเขียนผล (ตั้งก่อนรัน ห้ามแก้หลังเห็นผล; holdout นี้ใช้ได้ครั้งเดียว)
  - "สอดคล้องกับ test" = skill เทียบ persistence > 0 ทุก horizon bucket ทั้ง LGB และ XGB (17 จังหวัดเทรน รวมทุกเดือน)
    skill = (MAE_persistence - MAE_model) / MAE_persistence
    ผ่าน -> เล่มเขียนว่า บนข้อมูลหลังช่วงเทรนที่ไม่เคยใช้ปรับโมเดล โมเดลยังดีกว่า persistence ทุกช่วง horizon พร้อมตัวเลข
    ไม่ผ่านบาง bucket -> รายงานตามจริงว่า bucket/เดือนไหน เป็นข้อจำกัด ห้ามปรับโมเดลหรือเลือกช่วงใหม่
  - ห้ามเทียบ MAE ตรงๆ กับ test (ฤดูต่างกัน ฝุ่นต่ำ MAE ก็ต่ำเอง) ให้เทียบด้วย skill และห้ามสรุปไปถึงฤดูฝุ่น (มีแค่ ธ.ค.)
  - LGB กับ XGB: ผลต่าง MAE แบบจับคู่ + bootstrap 95% CI รายวัน; CI ครอบ 0 -> "ไม่ต่างอย่างมีนัย"
  - routing: รายงานว่า MAE อยู่ระหว่าง/ดีกว่า/แย่กว่าสองโมเดล ไม่มีเกณฑ์ผ่าน-ไม่ผ่าน
  - coverage 90%: รายงานเป็นข้อมูลประกอบ
  - ข้อจำกัด: อากาศเป็น archive ไม่ใช่ forecast/current, FIRMS ช่วงหลังเป็น NRT (ตอนเทรนใช้ SP), ค่า PM2.5 ที่เติมช่องว่าง
    ยังใช้วิธีเดียวกับตอนเทรน, ช่วง ก.ค.-ก.ย. เคยใช้ backtest โมเดลรุ่นเก่ามาแล้ว
ผลลัพธ์: models/holdout_post_training_<ts>.csv (ค่าพยากรณ์ทุกแถว) และ ..._routing_<ts>.csv
รัน: python scripts/evaluation/holdout_post_training.py [WINDOW_END เช่น 2026-12-09]
     ค่าเริ่มต้น WINDOW_END = วันนี้ 00:00 UTC - 7 วัน; WINDOW_END ต้องอยู่ก่อนเวลาดึงข้อมูลอย่างน้อย 48 ชม.
     เพราะ archive ของ Open-Meteo วันล่าสุดยังเป็นค่าพยากรณ์ที่ไม่นิ่ง แถวสุดท้ายของ holdout คือ t+24 <= WINDOW_END
     ใช้ไฟล์ที่สร้างไว้แล้ว (ข้ามขั้น 0-1): python scripts/evaluation/holdout_post_training.py --reuse data/holdout_manifest_<ts>.json
"""
import importlib.util
import json
import os
import sys
import time

import numpy as np
import pandas as pd

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MODEL_DIR = os.path.join(_ROOT, "models")
DATA_DIR = os.path.join(_ROOT, "data")
MODEL_TAG = "20260919_203455"
TIMESTAMP = pd.Timestamp.now().strftime("%Y%m%d_%H%M%S")
OUT_DIR = os.path.join(DATA_DIR, f"holdout_{TIMESTAMP}")

WINDOW_START = pd.Timestamp("2026-06-20", tz="UTC")
HOLDOUT_START = pd.Timestamp("2026-07-02", tz="UTC")
PARITY_RANGE = (pd.Timestamp("2026-06-24", tz="UTC"), pd.Timestamp("2026-06-30 23:00", tz="UTC"))
PARITY_TOL = 0.01
WEATHER_TOL = {"temp": 0.5, "humidity": 1.0, "pressure": 0.2}
PRED_DIFF_MEAN_MAX = 0.05
PRED_DIFF_P99_MAX = 0.5
MIN_LAG_BEFORE_FETCH = pd.Timedelta(hours=48)
PARITY_MIN_SHARE = 0.99
OFFSET_WINDOWS = [("2026-08-01", "2026-08-20"), ("2026-11-15", "2026-12-05")]
FIRMS_START = pd.Timestamp("2026-06-15")
HBUCKETS = [0, 1, 6, 12, 18, 24]
HBUCKET_LABELS = ["t+1", "t+2..6", "t+7..12", "t+13..18", "t+19..24"]
N_BOOT = 2000


def load(rel):
    spec = importlib.util.spec_from_file_location(os.path.basename(rel).replace(".py", "") + "_ho",
                                                  os.path.join(_ROOT, "scripts", rel))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def banner(text):
    print("\n" + "#" * 90 + f"\n# {text}\n" + "#" * 90, flush=True)


def check_offsets(registry):
    sh = load("diagnostics/openaq_timestamp_shift.py")
    headers = {"X-API-Key": sh.load_key()}
    bad, rows = [], []
    for p in registry["provinces"]:
        expected = int(p["openaq_timestamp_offset_hours"])
        res = []
        for a, b in OFFSET_WINDOWS:
            start, end = pd.Timestamp(a, tz="UTC"), pd.Timestamp(b, tz="UTC")
            m = sh.fetch("measurements", p["sensor_id_pm25"], start, end, headers)
            h = sh.fetch("hours", p["sensor_id_pm25"], start, end, headers)
            k, n, d = sh.best_shift(m, h) if len(m) and len(h) else (None, 0, np.nan)
            res.append((k, n, d))
            time.sleep(0.3)
        checked = [(k, n, d) for k, n, d in res if k is not None]
        ok = bool(checked) and all(k == expected and d <= PARITY_TOL for k, n, d in checked)
        rows.append({"province": p["province_en"], "expected": expected, "windows": res, "ok": ok})
        print(f"  {p['province_en']:16s} ต้องเป็น {expected:+d}h | " +
              " | ".join("ไม่มีข้อมูล" if k is None else f"{k:+d}h n={n} diff={d:.3f}" for k, n, d in res) +
              ("" if ok else "  <-- ไม่ผ่าน"), flush=True)
        if not ok and checked:
            bad.append(p["province_en"])
    unverified = [r["province"] for r in rows if not any(k is not None for k, _, _ in r["windows"])]
    return bad, unverified


def fetch_firms(window_end):
    fm = load("data/fetch_firms_hotspots.py")
    dates = pd.date_range(FIRMS_START, window_end.tz_localize(None), freq=f"{fm.DAY_RANGE}D")
    frames = {fm.SOURCE_SP: [], fm.SOURCE_NRT: []}
    for i, d in enumerate(dates, 1):
        for src in (fm.SOURCE_SP, fm.SOURCE_NRT):
            df = fm.parse_hotspots(fm.fetch_chunk(src, d.strftime("%Y-%m-%d")))
            if df is not None and not df.empty:
                frames[src].append(df)
            time.sleep(fm.REQUEST_SLEEP_S)
        if i % 10 == 0 or i == len(dates):
            print(f"  FIRMS [{i}/{len(dates)}] {d.date()}", flush=True)
    sp = pd.concat(frames[fm.SOURCE_SP], ignore_index=True) if frames[fm.SOURCE_SP] else pd.DataFrame()
    nrt = pd.concat(frames[fm.SOURCE_NRT], ignore_index=True) if frames[fm.SOURCE_NRT] else pd.DataFrame()
    sp_last = pd.Timestamp(sp["acq_date"].max()) if not sp.empty else FIRMS_START - pd.Timedelta(days=1)
    sp = sp[pd.to_datetime(sp["acq_date"]) <= sp_last] if not sp.empty else sp
    nrt = nrt[pd.to_datetime(nrt["acq_date"]) > sp_last] if not nrt.empty else nrt
    sp, nrt = sp.assign(_source_used=fm.SOURCE_SP), nrt.assign(_source_used=fm.SOURCE_NRT)
    combined = pd.concat([sp, nrt], ignore_index=True).drop_duplicates()
    combined["acq_datetime_utc"] = pd.to_datetime(
        combined["acq_date"] + " " + combined["acq_time"].astype(str).str.zfill(4), format="%Y-%m-%d %H%M", utc=True)
    path = os.path.join(OUT_DIR, f"firms_hotspots_isaan_{TIMESTAMP}.csv")
    combined.to_csv(path, index=False)
    print(f"  SP ถึง {sp_last.date()} ({len(sp)} จุด), NRT หลังจากนั้น ({len(nrt)} จุด) -> {path}")
    return path, (sp_last + pd.Timedelta(days=1)).tz_localize("UTC")


def build_features(window_end):
    m1 = load("data/build_dataset.py")
    m1.WINDOW_START, m1.WINDOW_END = WINDOW_START, window_end
    m1.OUT_PATH = os.path.join(OUT_DIR, f"holdout_raw_k3_{TIMESTAMP}.csv")
    m1.LOG_PATH = os.path.join(OUT_DIR, f"holdout_build_log_{TIMESTAMP}.csv")
    m1.main()

    m2 = load("data/add_neighbor_feature.py")
    m2.SOURCE_PATH = m1.OUT_PATH
    m2.OUT_PATH = os.path.join(OUT_DIR, f"holdout_k1_{TIMESTAMP}.csv")
    m2.main()

    m3 = load("data/add_fire_hotspot_feature.py")
    m3.DATA_DIR = OUT_DIR  # latest_file() หา firms_hotspots_isaan_*.csv ในโฟลเดอร์ holdout เท่านั้น
    m3.K1_DATA_PATH = m2.OUT_PATH
    m3.OUT_PATH = os.path.join(OUT_DIR, f"holdout_fire_{TIMESTAMP}.csv")
    m3.main()

    m4 = load("data/add_neighbor_trend_feature.py")
    m4.SOURCE = m3.OUT_PATH
    m4.OUT = os.path.join(OUT_DIR, f"holdout_final_{TIMESTAMP}.csv")
    m4.main()
    return {"raw_k3": m1.OUT_PATH, "k1": m2.OUT_PATH, "with_fire": m3.OUT_PATH, "final": m4.OUT}


def parity_check(df_new, train_path, feature_cols):
    old = pd.read_csv(train_path)
    old["datetime_utc"] = pd.to_datetime(old["datetime_utc"], utc=True)
    lo, hi = PARITY_RANGE
    cols = ["pm25"] + feature_cols
    a = df_new[(df_new.datetime_utc >= lo) & (df_new.datetime_utc <= hi)][["province_en", "datetime_utc"] + cols]
    b = old[(old.datetime_utc >= lo) & (old.datetime_utc <= hi)][["province_en", "datetime_utc"] + cols]
    m = a.merge(b, on=["province_en", "datetime_utc"], suffixes=("_new", "_old"))
    ok = np.ones(len(m), dtype=bool)
    for c in cols:
        x, y = m[f"{c}_new"].values, m[f"{c}_old"].values
        diff = np.abs(x - y)
        ok_c = (diff <= WEATHER_TOL.get(c, PARITY_TOL)) | (np.isnan(x) & np.isnan(y))
        ok &= ok_c
        if (diff > PARITY_TOL).any():
            print(f"    {c}: ต่าง > 0.01 ใน {(diff > PARITY_TOL).mean():.2%} ของแถว (เฉลี่ย {np.nanmean(diff):.3f}, "
                  f"สูงสุด {np.nanmax(diff):.3f}) เกณฑ์ {WEATHER_TOL.get(c, PARITY_TOL)} -> อยู่ในเกณฑ์ {ok_c.mean():.2%}")
    share = ok.mean() if len(m) else 0.0
    print(f"  แถวซ้อน {len(m)} (ใหม่ {len(a)}, เทรน {len(b)}) อยู่ในเกณฑ์ทุก feature {share:.2%}")
    return share, m


def prediction_impact(m, feature_cols):
    """ค่าพยากรณ์ P50 จาก feature ใหม่เทียบ feature เดิม บนแถวช่วงซ้อน (ทั้งสองโมเดล ครบ 24 horizon)"""
    bt = load("evaluation/backtest_burning_season.py")
    X_new = m[[f"{c}_new" for c in feature_cols]].set_axis(feature_cols, axis=1)
    X_old = m[[f"{c}_old" for c in feature_cols]].set_axis(feature_cols, axis=1)
    diffs = []
    for tag in ("lgb", "xgb"):
        pkg = bt.load_model_pkg(tag)
        for h in range(1, 25):
            q = pkg["models"][h][0.5]
            diffs.append(np.abs(q.predict(X_new[pkg["feature_cols"]]) + m["pm25_new"].values
                                - q.predict(X_old[pkg["feature_cols"]]) - m["pm25_old"].values))
    d = np.concatenate(diffs)
    return float(d.mean()), float(np.percentile(d, 99)), float(d.max())


def fire_source_tag(times, sp_until):
    t = pd.Series(times)
    return np.where(t <= sp_until, "SP", np.where(t - pd.Timedelta(hours=24) >= sp_until, "NRT", "mixed"))


def bootstrap_ci(daily, rng):
    vals = daily.values
    boots = [rng.choice(vals, len(vals), replace=True).mean() for _ in range(N_BOOT)]
    return float(np.percentile(boots, 2.5)), float(np.percentile(boots, 97.5))


def main():
    tm = load("training/train_models.py")
    if len(sys.argv) > 2 and sys.argv[1] == "--reuse":
        with open(sys.argv[2], encoding="utf-8") as f:
            manifest = json.load(f)
        paths = {k: manifest[k] for k in ("raw_k3", "k1", "with_fire", "final")}
        window_end, sp_until = pd.Timestamp(manifest["window_end"]), pd.Timestamp(manifest["firms_sp_until"])
        fetched_at = (pd.Timestamp(manifest["fetched_at"]) if "fetched_at" in manifest
                      else pd.to_datetime(manifest["created"], format="%Y%m%d_%H%M%S").tz_localize("Asia/Bangkok").tz_convert("UTC"))
        print(f"ใช้ไฟล์จาก {sys.argv[2]} (ขั้น 0-1 ผ่านแล้วในรอบ {manifest['created']}: offset ตรงทุกสถานี, "
              f"ตรวจไม่ได้ {manifest['unverified_offset']})")
    else:
        window_end = (pd.Timestamp(sys.argv[1], tz="UTC") if len(sys.argv) > 1
                      else pd.Timestamp.now(tz="UTC").floor("D") - pd.Timedelta(days=7))
        fetched_at = pd.Timestamp.now(tz="UTC")
    if fetched_at - window_end < MIN_LAG_BEFORE_FETCH:
        raise SystemExit(f"WINDOW_END {window_end} ห่างจากเวลาดึงข้อมูล {fetched_at} ไม่ถึง 48 ชม. หยุด")
    print(f"holdout {HOLDOUT_START.date()} .. {window_end.date()} (ดึงข้อมูล {fetched_at})")

    if not (len(sys.argv) > 2 and sys.argv[1] == "--reuse"):
        os.makedirs(OUT_DIR, exist_ok=True)
        registry = json.load(open(os.path.join(DATA_DIR, "province_station_registry.json"), encoding="utf-8"))
        banner("0/3 ตรวจ offset ป้ายเวลา OpenAQ ในช่วง holdout")
        bad, unverified = check_offsets(registry)
        if bad:
            raise SystemExit(f"offset ไม่ตรงกับ registry: {bad} หยุด ไม่ดึงข้อมูลต่อ")
        print(f"  offset ตรงทุกสถานีที่มีข้อมูล | ตรวจไม่ได้ (ไม่มีข้อมูลทั้งสองช่วง): {unverified}")

        banner("1/3 FIRMS + สร้าง feature ด้วย pipeline เดิม")
        firms_path, sp_until = fetch_firms(window_end)
        paths = build_features(window_end)
        manifest = {"created": TIMESTAMP, "fetched_at": str(fetched_at), "window_start": str(WINDOW_START),
                    "window_end": str(window_end), "holdout_start": str(HOLDOUT_START), "firms": firms_path,
                    "firms_sp_until": str(sp_until),
                    "offsets": {p["province_en"]: p["openaq_timestamp_offset_hours"] for p in registry["provinces"]},
                    "unverified_offset": unverified, **paths}
        with open(os.path.join(DATA_DIR, f"holdout_manifest_{TIMESTAMP}.json"), "w", encoding="utf-8") as f:
            json.dump(manifest, f, ensure_ascii=False, indent=2)

    df = pd.read_csv(paths["final"])
    df["datetime_utc"] = pd.to_datetime(df["datetime_utc"], utc=True)

    banner("2/3 ตรวจความถูกต้อง: ช่วงซ้อนกับ dataset เทรน")
    share, m_overlap = parity_check(df, tm.DATA_PATH, tm.FEATURE_COLS)
    if len(m_overlap) == 0 or share < PARITY_MIN_SHARE:
        raise SystemExit(f"feature ช่วงซ้อนอยู่ในเกณฑ์แค่ {share:.2%} (< {PARITY_MIN_SHARE:.0%}) หยุด")
    d_mean, d_p99, d_max = prediction_impact(m_overlap, tm.FEATURE_COLS)
    print(f"  ผลต่อค่าพยากรณ์ P50 (feature ใหม่ vs เดิม): เฉลี่ย {d_mean:.4f}, p99 {d_p99:.4f}, สูงสุด {d_max:.4f} ug/m3")
    if d_mean > PRED_DIFF_MEAN_MAX:
        raise SystemExit(f"ค่าพยากรณ์ต่างเฉลี่ย {d_mean:.4f} > {PRED_DIFF_MEAN_MAX} หยุด")
    if d_p99 > PRED_DIFF_P99_MAX:
        print(f"  !! p99 {d_p99:.4f} > {PRED_DIFF_P99_MAX}: บันทึกเป็นข้อจำกัด (ค่าอากาศจาก Open-Meteo ถูกปรับย้อนหลัง)")

    banner("3/3 วัดผลโมเดล v3 บน holdout")
    ho = df[df["datetime_utc"] >= HOLDOUT_START].copy()
    ho["fire_source"] = fire_source_tag(ho["datetime_utc"], sp_until)
    ens = load("evaluation/ensemble_vs_routing.py")
    btr = load("evaluation/backtest_dynamic_routing.py")
    bt = load("evaluation/backtest_burning_season.py")
    ho_naive = ho.assign(datetime_utc=ho["datetime_utc"].dt.tz_localize(None))
    merged = btr.build_merged_predictions(ens, bt, ho_naive)
    merged = merged.merge(ho_naive[["province_en", "datetime_utc", "fire_source"]], on=["province_en", "datetime_utc"])
    for tag in ("lgb", "xgb"):
        q = pd.read_csv(os.path.join(MODEL_DIR, f"conformal_calibration_{tag}_{MODEL_TAG}.csv")).set_index("horizon")["q_hat"]
        merged[f"lo_{tag}"] = merged[f"p05_{tag}"] - merged["horizon"].map(q)
        merged[f"hi_{tag}"] = merged[f"p95_{tag}"] + merged["horizon"].map(q)
    out_path = os.path.join(MODEL_DIR, f"holdout_post_training_{TIMESTAMP}.csv")
    merged.to_csv(out_path, index=False)
    print(f"  ค่าพยากรณ์ {len(merged)} แถว -> {out_path}", flush=True)

    app = btr.load_app()
    btr.MIN_PAIRS = app.MIN_R2_PAIRS
    sims = []
    for seed in btr.SEEDS:
        for p in sorted(merged["province_en"].unique()):
            sims.append(btr.simulate_province(p, merged[merged.province_en == p], app,
                                              app.MODEL_LGB, app.MODEL_XGB, app.MODEL_NAIVE, seed))
    sim = pd.concat(sims, ignore_index=True)
    sim_path = os.path.join(MODEL_DIR, f"holdout_post_training_routing_{TIMESTAMP}.csv")
    sim.to_csv(sim_path, index=False)

    # ---------- สรุป ----------
    merged["hbucket"] = pd.cut(merged["horizon"], bins=HBUCKETS, labels=HBUCKET_LABELS)
    merged["month"] = pd.to_datetime(merged["datetime_utc"]).dt.strftime("%Y-%m")
    for tag in ("lgb", "xgb"):
        merged[f"ae_{tag}"] = (merged[f"p50_{tag}"] - merged["actual"]).abs()
        merged[f"cov_{tag}"] = (merged["actual"] >= merged[f"lo_{tag}"]) & (merged["actual"] <= merged[f"hi_{tag}"])
    merged["ae_persist"] = (merged["pm25"] - merged["actual"]).abs()

    def summ(g):
        out = {"n": len(g), "mae_persist": g.ae_persist.mean()}
        for tag in ("lgb", "xgb"):
            out[f"mae_{tag}"] = g[f"ae_{tag}"].mean()
            out[f"skill_{tag}_pct"] = (out["mae_persist"] - out[f"mae_{tag}"]) / out["mae_persist"] * 100
            out[f"cov_{tag}_pct"] = g[f"cov_{tag}"].mean() * 100
        return pd.Series(out)

    pd.set_option("display.width", 220)
    trained = merged[~merged["is_zero_shot"].astype(bool)]
    zs = merged[merged["is_zero_shot"].astype(bool)]
    print("\n[เกณฑ์หลัก] 17 จังหวัดเทรน ต่อ horizon bucket")
    by_bucket = trained.groupby("hbucket", observed=True).apply(summ)
    print(by_bucket.round(3).to_string())
    passed = bool((by_bucket["skill_lgb_pct"] > 0).all() and (by_bucket["skill_xgb_pct"] > 0).all())
    print(f"\n=> skill > 0 ทุก bucket ทั้งสองโมเดล: {'ผ่าน (สอดคล้องกับ test)' if passed else 'ไม่ผ่าน (รายงานเป็นข้อจำกัด)'}")
    print("\n[รวม] 17 จังหวัดเทรน / 3 zero-shot")
    print(pd.DataFrame({"trained": summ(trained), "zero_shot": summ(zs)}).round(3).to_string())
    print("\n[รายเดือน] 17 จังหวัดเทรน")
    print(trained.groupby("month").apply(summ).round(3).to_string())
    print("\n[ราย fire_source] 17 จังหวัดเทรน")
    print(trained.groupby("fire_source").apply(summ).round(3).to_string())
    print("\n[zero-shot รายจังหวัด]")
    print(zs.groupby("province_en").apply(summ).round(3).to_string())

    rng = np.random.default_rng(0)
    d = trained.assign(day=pd.to_datetime(trained["datetime_utc"]).dt.floor("D"),
                       diff=trained["ae_lgb"] - trained["ae_xgb"])
    daily = d.groupby("day")["diff"].mean()
    lo, hi = bootstrap_ci(daily, rng)
    print(f"\n[LGB - XGB แบบจับคู่] MAE ต่าง {d['diff'].mean():+.4f} (95% CI รายวัน {lo:+.4f} .. {hi:+.4f}, {len(daily)} วัน) "
          f"-> {'ไม่ต่างอย่างมีนัย' if lo <= 0 <= hi else ('LGB ดีกว่า' if hi < 0 else 'XGB ดีกว่า')}")
    for b in HBUCKET_LABELS:
        db = d[d["hbucket"] == b].groupby("day")["diff"].mean()
        lo_b, hi_b = bootstrap_ci(db, rng)
        print(f"  {b:9s} {d[d['hbucket'] == b]['diff'].mean():+.4f} ({lo_b:+.4f} .. {hi_b:+.4f})")

    sim["ae"] = (sim["predicted"] - sim["actual"]).abs()
    st = sim[~sim["is_zero_shot"]]
    r_mae = st.groupby("seed")["ae"].mean()
    print(f"\n[routing replay 17 จังหวัดเทรน] MAE {r_mae.mean():.3f} ± {r_mae.std():.3f} (3 seed) | "
          f"LGB {trained.ae_lgb.mean():.3f} | XGB {trained.ae_xgb.mean():.3f} | persistence {trained.ae_persist.mean():.3f}")
    print(f"  สัดส่วนที่เลือก: {st['model_chosen'].value_counts(normalize=True).round(3).to_dict()}")
    print(f"\nบันทึกผลดิบที่:\n  {out_path}\n  {sim_path}")


if __name__ == "__main__":
    main()
