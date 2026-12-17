"""
วัดผลของการเติมช่องว่างตอนต้นหน้าต่าง 48 ชม. ใน build_feature_row() (app.py) ตอนพยากรณ์จริง

build_feature_row() สร้าง grid ตั้งแต่ t-48h ถึง t แล้ว interpolate(limit_direction="both") เฉพาะใน grid
จุด t มีค่าวัดจริงเสมอ จึงไม่มีช่องว่างท้ายข้อมูล แต่ถ้าข้อมูลช่วงต้นหน้าต่างหายไป ค่าช่วงนั้นจะถูกเติมด้วยค่าแรก
ที่มีใน grid (เติมค่าคงที่ย้อนหลัง) ส่วนตอนเทรน build_dataset.py interpolate ทั้งอนุกรม จึงใช้ค่าก่อนหน้าต่างได้
feature ที่อาจต่างกันคือ PM2.5 ทั้ง 9 ตัว (lag 1/3/6/12/24, roll mean/std 6/24)

วิธี (โมเดล v3 ที่ติดตั้ง ไม่เทรนใหม่, P50 ครบ 24 horizon, 17 จังหวัดเทรน, แถว test ทางการ):
- anchor = แถว test ที่ค่า PM2.5 ณ t เป็นค่าวัดจริง (ตอนใช้งานจริง t คือค่าวัดล่าสุดเสมอ)
- df_recent = ค่าวัดจริงของจังหวัดนั้นช่วง [t-72h, t] จาก data/raw_pm25_isaan_*.csv (ช่วงเดียวกับที่ app ดึง)
- คำนวณ feature ด้วย build_feature_row() ตัวจริง (ดึงซอร์สของฟังก์ชันจาก app.py ด้วย ast ไม่ import app ทั้งไฟล์)
  ใส่ค่าอากาศ/เพื่อนบ้าน/จุดความร้อนหลอก เพราะเทียบเฉพาะ feature PM2.5 ทั้ง 9 ตัว
- ไม่ใช้ _filter_pm25_outliers() ของ app เพราะเป็นอีกขั้นตอนหนึ่ง ไม่ใช่เรื่องการเติมช่องว่าง
- เทียบกับ feature ใน dataset: แถว "ได้รับผล" = feature PM2.5 ตัวใดตัวหนึ่งต่างเกิน 0.01
- MAE: predict แถวเดิมสองแบบ คือ feature จาก dataset กับแทน 9 feature ด้วยค่าแบบ live แล้วเทียบกับ target เดียวกัน

ตรวจความถูกต้อง (ต้องผ่านก่อนอ่านผล): anchor ที่ grid 49 ชั่วโมงมีค่าวัดครบทุกชั่วโมง ไม่มีอะไรให้เติม
feature แบบ live ต้องตรงกับ dataset >= 99.5% ของแถว ไม่ผ่าน = สูตรไม่ตรงกันด้วยเหตุอื่น หยุด

เกณฑ์ (ตั้งก่อนรัน ห้ามแก้หลังเห็นผล):
- แถวที่ได้รับผล < 2% ของ anchor → ปิดเป็นข้อจำกัดในเล่ม
- ถ้า >= 2%: MAE เฉลี่ย 24 horizon บนแถวที่ได้รับผล แบบ live ต่างจากแบบ dataset ไม่เกิน 3% ทั้ง LGB และ XGB
  → ปิดเป็นข้อจำกัดในเล่ม ถ้าเกิน → หยุดและถามผู้ใช้ก่อนแก้โค้ด
- รายงานทุกตัวเลขไม่ว่าผลจะเป็นอย่างไร รวมถึงสัดส่วนแถวที่ต้นหน้าต่าง (t-48h) ไม่มีค่าวัด

ผลลัพธ์: models/live_window_edge_effect_<ts>.csv (ผลดิบต่อ anchor x horizon x โมเดล บันทึกก่อนสรุป)
รัน: python scripts/evaluation/live_window_edge_effect.py
"""
import ast
import glob
import importlib.util
import os
import pickle

import numpy as np
import pandas as pd

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MODEL_DIR = os.path.join(_ROOT, "models")
DATA_DIR = os.path.join(_ROOT, "data")
MODEL_TAG = "20260919_203455"
TIMESTAMP = pd.Timestamp.now().strftime("%Y%m%d_%H%M%S")

PM25_FEATURES = [
    "pm25_lag_1", "pm25_lag_3", "pm25_lag_6", "pm25_lag_12", "pm25_lag_24",
    "pm25_roll_mean_6", "pm25_roll_std_6", "pm25_roll_mean_24", "pm25_roll_std_24",
]
ATOL = 0.01
LOOKBACK_H = 72
AFFECTED_SHARE_LIMIT = 2.0
MAE_DIFF_LIMIT = 3.0
VALIDITY_MIN = 99.5

_DUMMY_WEATHER = {"temperature_2m": 0.0, "relative_humidity_2m": 0.0, "wind_speed_10m": 0.0,
                  "precipitation": 0.0, "wind_direction_10m": 0.0, "surface_pressure": 0.0}


def load_train_module():
    spec = importlib.util.spec_from_file_location(
        "train_models", os.path.join(_ROOT, "scripts", "training", "train_models.py")
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def load_model_pkg(tag):
    path = os.path.join(MODEL_DIR, f"{tag}_pm25_multiprovince_residual_bagged_quantile_{MODEL_TAG}.pkl")
    with open(path, "rb") as f:
        return pickle.load(f)


def load_build_feature_row(feature_cols):
    """ดึงซอร์สของ build_feature_row จาก app.py แล้ว exec แยก จะได้ใช้โค้ดตัวจริงโดยไม่ต่อ DB/โหลดโมเดลของ app"""
    with open(os.path.join(_ROOT, "app.py"), encoding="utf-8") as f:
        tree = ast.parse(f.read())
    node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "build_feature_row")
    ns = {"pd": pd, "np": np, "FEATURE_COLS": list(feature_cols) + [c for c in PM25_FEATURES if c not in feature_cols]}
    exec(compile(ast.Module(body=[node], type_ignores=[]), "app.py:build_feature_row", "exec"), ns)
    return ns["build_feature_row"]


def main():
    tm = load_train_module()
    df = pd.read_csv(tm.DATA_PATH)
    df["datetime_utc"] = pd.to_datetime(df["datetime_utc"], utc=True)
    df = df[~df["is_zero_shot"]].reset_index(drop=True)
    _, _, test_df = tm.split_train_calib_test(df)
    test_df = test_df.reset_index(drop=True)

    raw_path = sorted(glob.glob(os.path.join(DATA_DIR, "raw_pm25_isaan_2*.csv")))[-1]
    raw = pd.read_csv(raw_path)
    raw["datetime_utc"] = pd.to_datetime(raw["datetime_utc"], utc=True)
    print(f"ค่าวัดจริง: {raw_path} ({len(raw)} ชั่วโมง)")
    raw_by_prov = {p: g[["datetime_utc", "pm25"]].sort_values("datetime_utc").reset_index(drop=True)
                   for p, g in raw.groupby("province_en")}

    lgb_pkg, xgb_pkg = load_model_pkg("lgb"), load_model_pkg("xgb")
    feature_cols = lgb_pkg["feature_cols"]
    assert feature_cols == xgb_pkg["feature_cols"]
    build_feature_row = load_build_feature_row(feature_cols)

    # ---- คำนวณ feature แบบ live ทุก anchor ----
    recs = []
    for prov, g in test_df.groupby("province_en"):
        r = raw_by_prov[prov]
        times = r["datetime_utc"].values
        obs_set = set(r["datetime_utc"])
        for idx, t in zip(g.index, g["datetime_utc"]):
            if t not in obs_set:
                continue
            lo = np.searchsorted(times, (t - pd.Timedelta(hours=LOOKBACK_H)).to_datetime64(), side="left")
            hi = np.searchsorted(times, t.to_datetime64(), side="right")
            df_recent = r.iloc[lo:hi]
            X, _, _ = build_feature_row(df_recent, _DUMMY_WEATHER, {"lat": 0.0, "lon": 0.0})
            grid = pd.date_range(t - pd.Timedelta(hours=48), t, freq="h", tz="UTC")
            n_obs_grid = int(pd.Index(grid).isin(df_recent["datetime_utc"]).sum())
            rec = {"idx": idx, "province_en": prov, "datetime_utc": t,
                   "grid_complete": n_obs_grid == len(grid),
                   "window_start_missing": (t - pd.Timedelta(hours=48)) not in obs_set}
            for c in PM25_FEATURES:
                rec[f"live_{c}"] = float(X[c].iloc[0])
            recs.append(rec)
    live = pd.DataFrame(recs).set_index("idx")
    print(f"anchor (ค่า ณ t วัดจริง): {len(live)} จาก test {len(test_df)} แถว")

    diff = pd.DataFrame({c: (live[f"live_{c}"] - test_df.loc[live.index, c]).abs() for c in PM25_FEATURES})
    live["affected"] = (diff > ATOL).any(axis=1) | diff.isna().any(axis=1)

    complete = live[live["grid_complete"]]
    validity = 100 * (1 - complete["affected"].mean())
    print(f"\n[ตรวจความถูกต้อง] anchor ที่ grid ครบ {len(complete)} แถว: feature ตรง {validity:.3f}% (ต้อง >= {VALIDITY_MIN}%)")
    if validity < VALIDITY_MIN:
        print("ตัวอย่างที่ไม่ตรง:")
        print(diff.loc[complete[complete["affected"]].index].head(10).round(4).to_string())
        raise SystemExit("สูตรไม่ตรงกันด้วยเหตุอื่นที่ไม่ใช่การเติมช่องว่าง หยุด")

    # ---- predict สองแบบ ----
    base_X = test_df.loc[live.index, feature_cols].copy()
    live_X = base_X.copy()
    for c in PM25_FEATURES:
        if c in feature_cols:
            live_X[c] = live[f"live_{c}"].values
    cur = test_df.loc[live.index, "pm25"].values
    rows = []
    for tag, pkg in (("lgb", lgb_pkg), ("xgb", xgb_pkg)):
        for h in range(1, 25):
            tc = f"pm25_t+{h}"
            actual = test_df.loc[live.index, tc].values
            ok = ~np.isnan(actual)
            m = pkg["models"][h][0.5]
            rows.append(pd.DataFrame({
                "model": tag, "horizon": h,
                "province_en": live["province_en"].values[ok], "datetime_utc": live["datetime_utc"].values[ok],
                "affected": live["affected"].values[ok], "window_start_missing": live["window_start_missing"].values[ok],
                "actual": actual[ok], "persistence": cur[ok],
                "pred_dataset": m.predict(base_X[ok]) + cur[ok],
                "pred_live": m.predict(live_X[ok]) + cur[ok],
            }))
    res = pd.concat(rows, ignore_index=True)
    out_path = os.path.join(MODEL_DIR, f"live_window_edge_effect_{TIMESTAMP}.csv")
    res.to_csv(out_path, index=False)
    print(f"บันทึกผลดิบที่: {out_path}")

    # ---- สรุป ----
    share = 100 * live["affected"].mean()
    print(f"\n[สัดส่วน] แถวที่ได้รับผล {live['affected'].sum()}/{len(live)} = {share:.3f}%")
    print(f"  ต้นหน้าต่าง (t-48h) ไม่มีค่าวัด {100 * live['window_start_missing'].mean():.3f}% ของ anchor")
    print(f"  ในแถวที่ได้รับผล ต้นหน้าต่างไม่มีค่าวัด {100 * live.loc[live['affected'], 'window_start_missing'].mean():.1f}%")
    print("  feature ที่ต่าง (% ของ anchor):")
    print((100 * (diff > ATOL).mean()).round(3).to_string())

    def mae24(d, col):
        return d.groupby("horizon").apply(lambda g: (g[col] - g["actual"]).abs().mean()).mean()

    verdict_mae = []
    for tag in ("lgb", "xgb"):
        d = res[res.model == tag]
        a = d[d.affected]
        all_ds, all_lv = mae24(d, "pred_dataset"), mae24(d, "pred_live")
        line = f"{tag}: ทุก anchor MAE dataset={all_ds:.4f} live={all_lv:.4f} ({(all_lv - all_ds) / all_ds * 100:+.3f}%)"
        if len(a):
            a_ds, a_lv, a_p = mae24(a, "pred_dataset"), mae24(a, "pred_live"), mae24(a, "persistence")
            rel = (a_lv - a_ds) / a_ds * 100
            verdict_mae.append(abs(rel) <= MAE_DIFF_LIMIT)
            line += (f" | แถวที่ได้รับผล MAE dataset={a_ds:.4f} live={a_lv:.4f} ({rel:+.2f}%)"
                     f" persistence={a_p:.4f}")
        print(line)

    print("\n[ผลตามเกณฑ์]")
    if share < AFFECTED_SHARE_LIMIT:
        print(f"แถวที่ได้รับผล {share:.3f}% < {AFFECTED_SHARE_LIMIT}% → ปิดเป็นข้อจำกัดในเล่ม")
    elif verdict_mae and all(verdict_mae):
        print(f"แถวที่ได้รับผล {share:.3f}% แต่ MAE ต่างไม่เกิน {MAE_DIFF_LIMIT}% ทั้งสองโมเดล → ปิดเป็นข้อจำกัดในเล่ม")
    else:
        print(f"แถวที่ได้รับผล {share:.3f}% และ MAE ต่างเกิน {MAE_DIFF_LIMIT}% → หยุด ถามผู้ใช้ก่อนแก้โค้ด")


if __name__ == "__main__":
    main()
