"""
วัดความต่างของข้อมูลอากาศระหว่างตอนฝึกสอนกับตอนใช้งานจริง ด้วย Open-Meteo Previous Runs API (CHANGELOG 323)

ที่มา: ฝึกสอนใช้ Archive API แต่ระบบจริงดึง current จาก Forecast API (future-todo ข้อ 14)
ครั้งก่อน (weather_train_serve_skew.py) เทียบกับ Historical Forecast API แล้วได้ค่าเท่ากันทุกชั่วโมง วัดอะไรไม่ได้

สคริปต์นี้มี 3 ส่วน
  1. ยืนยันว่าข้อมูลฝึกสอน = Archive API = Previous Runs "day0" (ค่าพยากรณ์จากรอบที่ออกวันเดียวกัน)
     ถ้าเท่ากัน แปลว่าข้อมูลฝึกสอนเป็นค่าพยากรณ์ระยะสั้นที่ต่อกัน ไม่ใช่ reanalysis
  2. ขอบบนของผลกระทบ: แทนค่าอากาศใน test set ด้วย "day1" (ค่าพยากรณ์จากรอบที่ออกเมื่อวาน ล่วงหน้า 24-48 ชม.)
     ซึ่งคลาดเคลื่อนมากกว่าค่า current ที่ระบบได้จริงแน่นอน (current มาจากรอบล่าสุด ล่วงหน้าไม่กี่ชั่วโมง)
     แล้วเทียบ MAE ของโมเดล v3 ที่ deploy (P50 ไม่ retrain)
  3. ถ้ามี models/live_weather_capture_log.csv (จาก scripts/diagnostics/capture_live_weather.py)
     เทียบค่า current ที่เก็บได้จริงกับ Archive API ชั่วโมงเดียวกัน = ความต่างจริงของระบบ

รัน: python scripts/experiments/weather_skew_previous_runs.py
"""
import importlib.util
import json
import os
import sys
import time

import numpy as np
import pandas as pd
import requests

sys.stdout.reconfigure(encoding="utf-8")
_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MODEL_DIR = os.path.join(_ROOT, "models")
REGISTRY_PATH = os.path.join(_ROOT, "data", "province_station_registry.json")
CAPTURE_PATH = os.path.join(MODEL_DIR, "live_weather_capture_log.csv")
TIMESTAMP = pd.Timestamp.now().strftime("%Y%m%d_%H%M%S")

RAW_VARS = ["temperature_2m", "relative_humidity_2m", "wind_speed_10m", "precipitation", "wind_direction_10m", "surface_pressure"]
FEAT = {"temperature_2m": "temp", "relative_humidity_2m": "humidity", "wind_speed_10m": "wind_speed",
        "precipitation": "precipitation", "surface_pressure": "pressure"}
COMPARE_VARS = ["temp", "humidity", "wind_speed", "precipitation", "pressure", "wind_dir_deg"]


def load_module(name, rel):
    spec = importlib.util.spec_from_file_location(name, os.path.join(_ROOT, "scripts", rel))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def get_json(url, params):
    for attempt in range(5):
        try:
            r = requests.get(url, params=params, timeout=90)
            if r.status_code == 429 or r.status_code >= 500:
                raise RuntimeError(f"HTTP {r.status_code}")
            r.raise_for_status()
            return r.json()
        except Exception as e:
            print(f"    retry {attempt + 1} ({type(e).__name__}: {e})")
            time.sleep(3 * 2 ** attempt)
    raise RuntimeError(f"ดึงไม่สำเร็จ: {url}")


def to_frame(hourly, suffix=""):
    df = pd.DataFrame({"datetime_utc": pd.to_datetime(hourly["time"])})
    for v in RAW_VARS:
        col = "wind_dir_deg" if v == "wind_direction_10m" else FEAT[v]
        df[col] = hourly[v + suffix]
    return df


def fetch_sources(p, start, end):
    """คืน dict ชื่อแหล่ง -> DataFrame รายชั่วโมง (เวลา UTC แบบ naive)"""
    base = {"latitude": p["lat"], "longitude": p["lon"], "start_date": start, "end_date": end, "timezone": "UTC"}
    arc = get_json("https://archive-api.open-meteo.com/v1/archive", {**base, "hourly": ",".join(RAW_VARS)})["hourly"]
    prev = get_json("https://previous-runs-api.open-meteo.com/v1/forecast",
                    {**base, "hourly": ",".join(RAW_VARS + [v + "_previous_day1" for v in RAW_VARS])})["hourly"]
    return {"archive": to_frame(arc), "day0": to_frame(prev), "day1": to_frame(prev, "_previous_day1")}


def diff_table(a, b, label):
    rows = []
    for v in COMPARE_VARS:
        x, y = a[v].astype(float), b[v].astype(float)
        m = x.notna() & y.notna()
        d = y[m] - x[m]
        if v == "wind_dir_deg":  # มุม: ความต่างที่สั้นที่สุดบนวงกลม
            d = (d + 180) % 360 - 180
        rows.append({"compare": label, "variable": v, "n": int(m.sum()), "mae": d.abs().mean(), "bias": d.mean(),
                     "corr": x[m].corr(y[m]) if v != "wind_dir_deg" else np.nan,
                     "mae_pct_of_std": d.abs().mean() / x[m].std() * 100 if x[m].std() else np.nan})
    return rows


def interp_15min(g):
    """archive รายชั่วโมงของจังหวัดเดียว -> ราย 15 นาทีแบบเส้นตรง (ทิศลมผ่าน sin/cos)"""
    g = g.set_index("datetime_utc").sort_index()
    rad = np.radians(g["wind_dir_deg"])
    g = g.assign(_s=np.sin(rad), _c=np.cos(rad))
    num = g.drop(columns=["province_en", "wind_dir_deg"]).resample("15min").interpolate("linear")
    num["wind_dir_deg"] = np.degrees(np.arctan2(num.pop("_s"), num.pop("_c"))) % 360
    num["province_en"] = g["province_en"].iloc[0]
    return num.reset_index()


def predict_p50(pkg, df, feature_cols):
    out = []
    for h in range(1, 25):
        sub = df.dropna(subset=[f"pm25_t+{h}"])
        p50 = pkg["models"][h][0.5].predict(sub[feature_cols]) + sub["pm25"].values
        out.append(pd.DataFrame({"province_en": sub["province_en"].values, "datetime_utc": sub["datetime_utc"].values,
                                 "horizon": h, "actual": sub[f"pm25_t+{h}"].values, "p50": p50}))
    return pd.concat(out, ignore_index=True)


def main():
    with open(REGISTRY_PATH, encoding="utf-8") as f:
        registry = json.load(f)["provinces"]
    by_slug = {p["province_en"]: p for p in registry}

    bt_mod = load_module("bt", "evaluation/backtest_burning_season.py")
    train_mod = bt_mod.load_train_module()
    print(f"dataset: {train_mod.DATA_PATH}")
    df_all = pd.read_csv(train_mod.DATA_PATH)
    df_all["datetime_utc"] = pd.to_datetime(df_all["datetime_utc"], utc=True).dt.tz_localize(None)
    trained = df_all[~df_all["is_zero_shot"]].reset_index(drop=True)
    _, _, test_df = train_mod.split_train_calib_test(trained)
    test_df = test_df.reset_index(drop=True)
    print(f"test set: {len(test_df)} แถว, {test_df['province_en'].nunique()} จังหวัด, "
          f"{test_df['datetime_utc'].min()} .. {test_df['datetime_utc'].max()}")

    # ===== ส่วนที่ 1-2: ดึง 3 แหล่งตามช่วง test ของแต่ละจังหวัด =====
    # ส่ง path ไฟล์ raw ที่เคยบันทึกไว้เป็น argument แรกเพื่อข้ามการดึงใหม่ (ดึง 17 จังหวัดใช้เวลานาน)
    if len(sys.argv) > 1:
        wx = pd.read_csv(sys.argv[1], parse_dates=["datetime_utc"])
        print(f"ใช้ข้อมูลอากาศที่บันทึกไว้: {sys.argv[1]}")
    else:
        wx = fetch_all(test_df, by_slug)
        wx.to_csv(os.path.join(MODEL_DIR, f"weather_skew_previous_runs_raw_{TIMESTAMP}.csv"), index=False)
    run_rest(wx, test_df, by_slug, bt_mod)


def fetch_all(test_df, by_slug):
    frames = []
    for prov, g in test_df.groupby("province_en"):
        start, end = g["datetime_utc"].min().strftime("%Y-%m-%d"), g["datetime_utc"].max().strftime("%Y-%m-%d")
        src = fetch_sources(by_slug[prov], start, end)
        m = src["archive"].merge(src["day0"], on="datetime_utc", suffixes=("", "_day0"))
        m = m.merge(src["day1"].add_suffix("_day1").rename(columns={"datetime_utc_day1": "datetime_utc"}), on="datetime_utc")
        m["province_en"] = prov
        frames.append(m)
        print(f"  {prov}: {start} .. {end} ({len(m)} ชม.)")
        time.sleep(0.5)
    return pd.concat(frames, ignore_index=True)


def run_rest(wx, test_df, by_slug, bt_mod):
    def pick(suffix):
        d = wx[["datetime_utc", "province_en"] + [v + suffix for v in COMPARE_VARS]].copy()
        d.columns = ["datetime_utc", "province_en"] + COMPARE_VARS
        return d

    arc, d0, d1 = pick(""), pick("_day0"), pick("_day1")
    # ข้อมูลฝึกสอนเทียบ Archive API วันนี้ (เช็คว่า Archive ไม่เปลี่ยนไปหลังสร้าง dataset)
    ds = test_df[["datetime_utc", "province_en", "temp", "humidity", "wind_speed", "precipitation", "pressure",
                  "wind_dir_sin", "wind_dir_cos"]].copy()
    ds["wind_dir_deg"] = np.degrees(np.arctan2(ds["wind_dir_sin"], ds["wind_dir_cos"])) % 360
    ds_arc = ds.merge(arc, on=["datetime_utc", "province_en"], suffixes=("", "_a"))
    rows = diff_table(ds_arc[COMPARE_VARS], ds_arc[[v + "_a" for v in COMPARE_VARS]].set_axis(COMPARE_VARS, axis=1), "dataset vs archive")
    rows += diff_table(arc, d0, "archive vs day0")
    rows += diff_table(arc, d1, "archive vs day1 (ขอบบน)")

    # ===== ส่วนที่ 3: ค่า current ที่เก็บจริง =====
    if os.path.exists(CAPTURE_PATH):
        cap = pd.read_csv(CAPTURE_PATH)
        cap["datetime_utc"] = pd.to_datetime(cap["current_time_utc"])
        # แอปดึงนาทีไหนก็ได้ (งานรายชั่วโมงนับจากตอนเปิดแอป) ค่า current เป็นค่า 15 นาที
        # จึงประมาณค่า archive ระหว่างชั่วโมงแบบเส้นตรง (ทิศลมประมาณผ่าน sin/cos)
        # ฝน: ตั้งแต่ CHANGELOG 324 ทั้งแอปและสคริปต์เก็บค่าบันทึกยอดฝนรายชั่วโมงของชั่วโมงที่เพิ่งจบ (ค่าที่ป้อนโมเดลจริง)
        # แถวก่อนหน้านั้น (2026-12-07 ช่วงบ่าย ก่อนแก้) เป็นยอด 15 นาที แต่ฝนเป็น 0 ทุกแถว (หน้าแล้ง) จึงไม่กระทบ
        cap = cap.rename(columns={
            "temperature_2m": "temp", "relative_humidity_2m": "humidity", "wind_speed_10m": "wind_speed",
            "surface_pressure": "pressure", "wind_direction_10m": "wind_dir_deg"})
        cap = cap.drop_duplicates(["province_en", "datetime_utc"], keep="last")
        # Archive ของวันนี้ (UTC) ยังเป็นค่าพยากรณ์จากรอบล่าสุด ซึ่งเกือบเท่ากับค่า current ที่เพิ่งดึง
        # ถ้านับด้วยความต่างจะดูเล็กเกินจริง (2026-12-09: วันนี้ temp MAE 0.04 เทียบกับวันก่อนๆ 0.37) ใช้แค่วันก่อนหน้า
        today_utc = pd.Timestamp.now(tz="UTC").tz_localize(None).normalize()
        n_before = len(cap)
        cap = cap[cap["datetime_utc"] < today_utc]
        print(f"\nตัดชั่วโมงของวันนี้ (UTC) ที่ Archive ยังไม่นิ่งออก {n_before - len(cap)} แถว")
        if len(cap):
            s, e = cap["datetime_utc"].min().strftime("%Y-%m-%d"), cap["datetime_utc"].max().strftime("%Y-%m-%d")
            arc_live = []
            for prov in cap["province_en"].unique():
                a = fetch_sources(by_slug[prov], s, e)["archive"]
                a["province_en"] = prov
                arc_live.append(a)
                time.sleep(0.3)
            arc_live = pd.concat(arc_live, ignore_index=True).dropna(subset=["temp"])
            arc_live = pd.concat([interp_15min(g) for _, g in arc_live.groupby("province_en")], ignore_index=True)
            mm = cap.merge(arc_live, on=["datetime_utc", "province_en"], suffixes=("_live", ""))
            print(f"\nค่า current ที่เก็บจริง: {len(cap)} แถว, จับคู่กับ Archive ได้ {len(mm)} แถว ({s} .. {e})")
            if len(mm):
                rows += diff_table(mm[COMPARE_VARS], mm[[v + "_live" for v in COMPARE_VARS]].set_axis(COMPARE_VARS, axis=1),
                                   "archive vs live current (ของจริง)")

    summary = pd.DataFrame(rows)
    print("\n" + summary.round(3).to_string(index=False))
    summary.to_csv(os.path.join(MODEL_DIR, f"weather_skew_previous_runs_summary_{TIMESTAMP}.csv"), index=False)

    # ===== ผลต่อ MAE ของโมเดล: แทนค่าอากาศใน test set ด้วย day0 (ควรเท่าเดิม) และ day1 (ขอบบน) =====
    def with_weather(src):
        src = src.rename(columns={v: v + "_new" for v in COMPARE_VARS})
        t = test_df.merge(src, on=["datetime_utc", "province_en"], how="inner")
        for v in ["temp", "humidity", "wind_speed", "precipitation", "pressure"]:
            t[v] = t[v + "_new"]
        t["wind_dir_sin"] = np.sin(np.radians(t["wind_dir_deg_new"]))
        t["wind_dir_cos"] = np.cos(np.radians(t["wind_dir_deg_new"]))
        return t.dropna(subset=["temp", "humidity", "wind_speed", "precipitation", "pressure", "wind_dir_sin"])

    t1 = with_weather(d1)
    t0 = with_weather(d0).merge(t1[["datetime_utc", "province_en"]], on=["datetime_utc", "province_en"])
    base = test_df.merge(t1[["datetime_utc", "province_en"]], on=["datetime_utc", "province_en"])
    print(f"\nแถว test ที่มีครบทุกแหล่ง: {len(base)}")
    mae_rows = []
    for tag in ("lgb", "xgb"):
        pkg = bt_mod.load_model_pkg(tag)
        fc = pkg["feature_cols"]
        res = {}
        for name, df_ in (("dataset", base), ("day0", t0), ("day1", t1)):
            pr = predict_p50(pkg, df_, fc)
            pr["err"] = (pr["p50"] - pr["actual"]).abs()
            res[name] = pr
        for name in ("dataset", "day0", "day1"):
            by_h = res[name].groupby("horizon")["err"].mean()
            mae = res[name]["err"].mean()
            mae_rows.append({"model": tag, "weather": name, "mae": mae,
                             "delta_pct": (mae / res["dataset"]["err"].mean() - 1) * 100,
                             "mae_h1": by_h[1], "mae_h12": by_h[12], "mae_h24": by_h[24],
                             "mae_high": res[name].loc[res[name]["actual"] > 37.5, "err"].mean()})
        del pkg
    mae_df = pd.DataFrame(mae_rows)
    print("\n" + mae_df.round(4).to_string(index=False))
    mae_df.to_csv(os.path.join(MODEL_DIR, f"weather_skew_previous_runs_mae_{TIMESTAMP}.csv"), index=False)


if __name__ == "__main__":
    main()
