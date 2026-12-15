"""
ความแม่นยำในพื้นที่จำกัดรอบสถานีอ้างอิง ด้วยเซนเซอร์ราคาถูกหลายจุด (CHANGELOG 343)
ตอบคำถามกรรมการ: สถานีเดียวต่อจังหวัดบอกความแม่นยำของพื้นที่รอบๆ ได้แค่ไหน
พื้นที่หลัก สกลนคร (DustBoy + AirGradient), พื้นที่รอง หนองคายฝั่งไทย (AirGradient)

ข้อมูลเข้า: data/lowcost_sensors_sakon_nongkhai_*.csv จาก scripts/data/fetch_lowcost_sensors.py (ไฟล์ล่าสุด)

กติกา (ตั้งก่อนดูผล ดูแผนใน CHANGELOG 343)
- ค่าสถานีอ้างอิงบน OpenAQ และ target ของโมเดลเป็นค่าเฉลี่ยย้อนหลัง 24 ชม. (CHANGELOG 189) เซนเซอร์จึงถูกแปลงเป็น
  ค่าเฉลี่ย 24 ชม. แบบเดียวกันก่อนเทียบ (ต้องมีข้อมูลอย่างน้อย 18 จาก 24 ชม.)
- ช่วงเวลา: FIT 2026-01-24..02-28 (QC + สมการปรับเทียบ), EVAL 2026-03-01..04-30 (A, B2), LIVE 2026-09-19..12-10 (B1)
  ชุดทดสอบของโมเดล v3 ของ 2 จังหวัดนี้เริ่ม 2026-01-23 ช่วง EVAL จึงเป็นข้อมูลที่โมเดลไม่เคยเห็น
- QC รายช่วง: corr กับสถานี >= 0.7, coverage >= 70% ของชั่วโมงในช่วง, ค่าเฉลี่ยเซนเซอร์/สถานี 0.5-2.0
- ปรับเทียบ 2 แบบ เป็นขอบบน/ขอบล่างของความต่างตามพื้นที่
  brand: สมการเดียวต่อยี่ห้อ fit จากจุดที่ติดสถานีที่สุด (ยังรวม bias ของแต่ละเครื่อง = ขอบบน)
  per_sensor: สมการรายจุด fit ใน FIT ใช้ใน EVAL/LIVE (ตัด bias คงที่ของเครื่องออก)
- เพิ่มหลังเห็นผลรอบแรก: in_window = สมการรายจุด fit ในช่วงที่ประเมินเอง เพราะความชันของสมการเปลี่ยนระหว่าง ก.พ.
  กับ มี.ค.-เม.ย. มาก (AirGradient หนองคาย 1.01 -> 0.64, DustBoy สกลนคร 0.79 -> 1.11) สมการจาก FIT จึงใส่
  ความคลาดเคลื่อนของการปรับเทียบเข้าไปในผล in_window ตัดสเกลของเครื่องออกหมด เหลือแต่ความต่างของรูปแบบการขึ้นลง
  เป็นขอบล่างจริงของความต่างตามพื้นที่ (ไม่รั่วข้อมูลเข้าโมเดล เพราะโมเดลไม่เคยเห็นค่าเซนเซอร์)
"""
import glob
import importlib.util
import os
from datetime import datetime as dt

import numpy as np
import pandas as pd

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MODEL_DIR = os.path.join(_ROOT, "models")
FIG_DIR = os.path.join(_ROOT, "figures")
TIMESTAMP = dt.now().strftime("%Y%m%d_%H%M%S")

# FIT เดิมตั้งไว้ 2026-01-24 แต่ไฟล์ DustBoy database/202601 ไม่มีข้อมูล 2026-01-20..02-01 ของทุกจุดในสกลนคร
# ทำให้ coverage ช่วง FIT ได้แค่ 0.68-0.69 (ตกเกณฑ์ 0.70) ทั้งที่ corr 0.89-0.93 ผู้ใช้ตัดสินใจเลื่อนวันเริ่มเป็น
# วันแรกที่ไฟล์มีข้อมูล (2026-02-02) โดยไม่แตะเกณฑ์ QC และช่วง EVAL/LIVE เป็นการปรับหลังเห็นข้อมูล บันทึกใน CHANGELOG 343
FIT = (pd.Timestamp("2026-02-02", tz="UTC"), pd.Timestamp("2026-03-01", tz="UTC"))
EVAL = (pd.Timestamp("2026-03-01", tz="UTC"), pd.Timestamp("2026-05-01", tz="UTC"))
LIVE = (pd.Timestamp("2026-09-19", tz="UTC"), pd.Timestamp("2026-12-11", tz="UTC"))
QC_MIN_CORR, QC_MIN_COVERAGE, QC_RATIO = 0.7, 0.7, (0.5, 2.0)
ROLL_H, ROLL_MIN = 24, 18
THRESHOLD = 37.5
DIST_BINS = [0, 3, 10, 20]
DIST_LABELS = ["<=3 km", "3-10 km", "10-20 km"]
HB_BINS = [0, 1, 6, 12, 18, 24]
HB_LABELS = ["t+1", "t+2..6", "t+7..12", "t+13..18", "t+19..24"]
# จุดที่ใช้ fit สมการระดับยี่ห้อ (ติดสถานีอ้างอิงที่สุดของแต่ละยี่ห้อ)
BRAND_ANCHORS = {"dustboy": "4474", "airgradient": "1236035"}
V3_MODELS = ("lightgbm_pooled_v3", "xgboost_pooled_v3")
KINDS = ("brand", "per_sensor", "in_window")


def latest_input():
    files = sorted(glob.glob(os.path.join(_ROOT, "data", "lowcost_sensors_sakon_nongkhai_*.csv")))
    if not files:
        raise SystemExit("ไม่พบ data/lowcost_sensors_sakon_nongkhai_*.csv ให้รัน scripts/data/fetch_lowcost_sensors.py ก่อน")
    return files[-1]


def load_module(name, *parts):
    spec = importlib.util.spec_from_file_location(name, os.path.join(_ROOT, *parts))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def hourly(s):
    s = s[~s.index.duplicated()].sort_index()
    return s.reindex(pd.date_range(s.index.min(), s.index.max(), freq="h"))


def roll24(s):
    return hourly(s).rolling(ROLL_H, min_periods=ROLL_MIN).mean().dropna()


def window(s, w):
    return s[(s.index >= w[0]) & (s.index < w[1])]


def n_hours(w):
    return int((w[1] - w[0]) / pd.Timedelta(hours=1))


def qc_row(ref, x, w):
    j = pd.concat([window(ref, w).rename("ref"), window(x, w).rename("x")], axis=1, sort=True).dropna()
    if len(j) < 48:
        return dict(n=len(j), coverage=len(j) / n_hours(w), corr=np.nan, ratio=np.nan, pass_qc=False)
    corr = j.ref.corr(j.x)
    ratio = j.x.mean() / j.ref.mean()
    cov = len(j) / n_hours(w)
    ok = corr >= QC_MIN_CORR and cov >= QC_MIN_COVERAGE and QC_RATIO[0] <= ratio <= QC_RATIO[1]
    return dict(n=len(j), coverage=round(cov, 3), corr=round(corr, 3), ratio=round(ratio, 3), pass_qc=bool(ok))


def fit_line(ref, x, w):
    """ref = a * x + b (แปลงค่าเซนเซอร์ให้อยู่สเกลสถานี)"""
    j = pd.concat([window(ref, w).rename("ref"), window(x, w).rename("x")], axis=1, sort=True).dropna()
    a, b = np.polyfit(j.x.values, j.ref.values, 1)
    return float(a), float(b), len(j)


def dist_bucket(d):
    return pd.cut(pd.Series(d), bins=DIST_BINS, labels=DIST_LABELS).astype(str).values


def main():
    path = latest_input()
    print(f"input: {os.path.relpath(path, _ROOT)}")
    raw = pd.read_csv(path, parse_dates=["hour_utc"])
    raw["sensor_id"] = raw["sensor_id"].astype(str)
    meta = raw.drop_duplicates(["source", "sensor_id"]).set_index(["source", "sensor_id"])[["name", "province", "lat", "lon", "dist_km"]]

    refs = {p: hourly(g.set_index("hour_utc").pm25_raw) for p, g in raw[raw.source == "ref"].groupby("province")}
    sensors = {}
    for (src, sid), g in raw[raw.source != "ref"].groupby(["source", "sensor_id"]):
        sensors[(src, sid)] = roll24(g.set_index("hour_utc").pm25_raw)

    # ---------- ตรวจข้อมูลก่อนคำนวณ: ค่าอ้างอิงจาก OpenAQ /hours ต้องตรงกับ pm25 ใน dataset ที่โมเดลใช้ ----------
    train_mod = load_module("train_models", "scripts", "training", "train_models.py")
    ds = pd.read_csv(train_mod.DATA_PATH)
    ds["datetime_utc"] = pd.to_datetime(ds["datetime_utc"], utc=True)
    for p, ref in refs.items():
        d = ds[ds.province_en == p].set_index("datetime_utc").pm25
        j = pd.concat([window(ref, (FIT[0], EVAL[1])).rename("api"), d.rename("ds")], axis=1, sort=True).dropna()
        diff = (j.api - j.ds).abs()
        print(f"check ref vs dataset {p}: n={len(j)}  |diff| median={diff.median():.3f}  p95={diff.quantile(.95):.3f}")

    # ---------- QC รายช่วง + ตรวจค่าเลื่อนเวลาในช่วง FIT ----------
    qc_rows, shift_rows = [], []
    for key, x in sensors.items():
        ref = refs[meta.loc[key, "province"]]
        for wname, w in (("fit", FIT), ("eval", EVAL), ("live", LIVE)):
            qc_rows.append(dict(source=key[0], sensor_id=key[1], window=wname, **qc_row(ref, x, w)))
        best = None
        for sh in range(-6, 7):
            xx = x.copy()
            xx.index = xx.index + pd.Timedelta(hours=sh)
            j = pd.concat([window(ref, FIT).rename("r"), window(xx, FIT).rename("x")], axis=1, sort=True).dropna()
            if len(j) >= 200:
                c = j.r.corr(j.x)
                if best is None or c > best[1]:
                    best = (sh, c)
        if best:
            shift_rows.append(dict(source=key[0], sensor_id=key[1], best_extra_shift_h=best[0]))
    qc = pd.DataFrame(qc_rows).merge(meta.reset_index(), on=["source", "sensor_id"])
    qc.to_csv(os.path.join(MODEL_DIR, f"spatial_rep_qc_{TIMESTAMP}.csv"), index=False, encoding="utf-8")
    shifts = pd.DataFrame(shift_rows)
    print("extra shift ที่ corr สูงสุดในช่วง FIT (หลังเลื่อนเวลาแล้ว ควรใกล้ 0):",
          shifts.groupby("source").best_extra_shift_h.describe()[["count", "mean", "min", "max"]].round(2).to_dict("index"))
    passed = {(r.source, r.sensor_id, r.window) for r in qc.itertuples() if r.pass_qc}
    print("ผ่าน QC:", qc[qc.pass_qc].groupby(["window", "province"]).size().to_dict())

    # ---------- ปรับเทียบ ----------
    cal_rows, calib = [], {}
    for brand, anchor in BRAND_ANCHORS.items():
        key = (brand, anchor)
        if key not in sensors or (brand, anchor, "fit") not in passed:
            raise SystemExit(f"จุดอ้างอิงของ {brand} ({anchor}) ไม่มีข้อมูลหรือไม่ผ่าน QC ช่วง FIT")
        a, b, n = fit_line(refs[meta.loc[key, "province"]], sensors[key], FIT)
        calib[("brand", brand)] = (a, b)
        cal_rows.append(dict(kind="brand", source=brand, sensor_id=anchor, a=round(a, 4), b=round(b, 3), n=n))
    for key, x in sensors.items():
        if (key[0], key[1], "fit") in passed:
            a, b, n = fit_line(refs[meta.loc[key, "province"]], x, FIT)
            calib[("sensor",) + key] = (a, b)
            cal_rows.append(dict(kind="per_sensor", source=key[0], sensor_id=key[1], a=round(a, 4), b=round(b, 3), n=n))
    pd.DataFrame(cal_rows).to_csv(os.path.join(MODEL_DIR, f"spatial_rep_calibration_{TIMESTAMP}.csv"), index=False)

    def calibrated(key, kind, w=None):
        if kind == "in_window":
            a, b, _ = fit_line(refs[meta.loc[key, "province"]], sensors[key], w)
        elif kind == "brand":
            a, b = calib[("brand", key[0])]
        else:
            a, b = calib.get(("sensor",) + key, (np.nan, np.nan))
        return sensors[key] * a + b

    # ---------- แบบ A: สถานีเดียวแทนพื้นที่ได้แค่ไหน (ไม่ใช้โมเดล) ----------
    a_rows = []
    for key in sensors:
        if (key[0], key[1], "eval") not in passed:
            continue
        ref = window(refs[meta.loc[key, "province"]], EVAL)
        row = dict(source=key[0], sensor_id=key[1], **meta.loc[key].to_dict(), is_brand_anchor=BRAND_ANCHORS.get(key[0]) == key[1])
        for kind in KINDS:
            if kind == "per_sensor" and ("sensor",) + key not in calib:
                continue
            x = window(calibrated(key, kind, EVAL), EVAL)
            j = pd.concat([ref.rename("ref"), x.rename("x")], axis=1, sort=True).dropna()
            err = j.x - j.ref
            row.update({f"n_{kind}": len(j), f"corr": round(j.ref.corr(j.x), 3), f"mae_{kind}": round(err.abs().mean(), 2),
                        f"bias_{kind}": round(err.mean(), 2),
                        f"agree37_{kind}": round(((j.ref > THRESHOLD) == (j.x > THRESHOLD)).mean() * 100, 1),
                        f"area_over_station_not_{kind}": round(((j.x > THRESHOLD) & (j.ref <= THRESHOLD)).mean() * 100, 1)})
        row["ref_mean_eval"] = round(ref.mean(), 1)
        a_rows.append(row)
    A = pd.DataFrame(a_rows).sort_values(["province", "dist_km"])
    A["dist_bucket"] = dist_bucket(A.dist_km)
    A.to_csv(os.path.join(MODEL_DIR, f"spatial_rep_A_{TIMESTAMP}.csv"), index=False, encoding="utf-8")
    cols = ["n_brand", "corr", "mae_brand", "mae_per_sensor", "mae_in_window", "agree37_in_window", "area_over_station_not_in_window"]
    print("\n[A] ช่วง EVAL (มี.ค.-เม.ย. 2026) รายกลุ่มระยะ: ค่าเฉลี่ยของจุดในกลุ่ม")
    print(A.groupby(["province", "dist_bucket"])[cols].mean().round(2).assign(n_sensors=A.groupby(["province", "dist_bucket"]).size()).to_string())

    # ---------- แบบ B2: โมเดลพยากรณ์ย้อนหลังช่วง EVAL (ข้อมูลที่โมเดลไม่เคยเห็น) ----------
    cmp_mod = load_module("compare_vs_persist", "scripts", "evaluation", "compare_model_vs_persistence.py")
    ds_tr = ds.copy()
    ds_tr["datetime_utc"] = ds_tr["datetime_utc"].dt.tz_localize(None) if ds_tr["datetime_utc"].dt.tz is not None else ds_tr["datetime_utc"]
    _, _, test_df = train_mod.split_train_calib_test(ds_tr[~ds_tr["is_zero_shot"]].reset_index(drop=True))
    test_df = test_df[test_df.province_en.isin(refs.keys())]
    t0 = pd.Timestamp(test_df.datetime_utc.min())
    assert t0 <= EVAL[0].tz_localize(None), f"ชุดทดสอบเริ่ม {t0} หลังช่วง EVAL เริ่ม ผลจะไม่ใช่ out-of-sample"
    test_df = test_df[(test_df.datetime_utc >= EVAL[0].tz_localize(None)) & (test_df.datetime_utc < EVAL[1].tz_localize(None))]
    b_parts = []
    for tag in ("lgb", "xgb"):
        pkg = cmp_mod.load_model_pkg(tag)
        res = cmp_mod.predict_all_horizons(pkg, test_df, pkg["feature_cols"])
        res["model"] = tag
        res["target_utc"] = pd.to_datetime(res.datetime_utc).dt.tz_localize("UTC") + pd.to_timedelta(res.horizon, unit="h")
        b_parts.append(res)
    preds_b2 = pd.concat(b_parts, ignore_index=True)
    B2 = evaluate_forecasts(preds_b2.rename(columns={"province_en": "province", "actual": "station_actual"}),
                            sensors, meta, passed, "eval", calibrated, EVAL)
    B2.to_csv(os.path.join(MODEL_DIR, f"spatial_rep_B2_{TIMESTAMP}.csv"), index=False, encoding="utf-8")
    print("\n[B2] โมเดล v3 พยากรณ์ย้อนหลัง ช่วง EVAL: MAE ที่สถานี เทียบ MAE ที่เซนเซอร์ (คู่เวลาเดียวกัน)")
    print(summarize_forecast(B2).to_string())

    # ---------- แบบ B1: พยากรณ์จริงของระบบจาก prediction_log ----------
    B1 = None
    try:
        live = load_prediction_log(list(refs.keys()))
        B1 = evaluate_forecasts(live, sensors, meta, passed, "live", calibrated, LIVE)
        B1.to_csv(os.path.join(MODEL_DIR, f"spatial_rep_B1_{TIMESTAMP}.csv"), index=False, encoding="utf-8")
        print("\n[B1] พยากรณ์จริงของระบบ (prediction_log) ช่วง LIVE")
        print(summarize_forecast(B1).to_string())
    except Exception as e:  # ฐานข้อมูลไม่พร้อมไม่ควรทำให้ผล A/B2 หาย
        print(f"\n[B1] ข้าม: {type(e).__name__}: {e}")

    make_figures(A, B2)
    print(f"\nผลทั้งหมด: models/spatial_rep_*_{TIMESTAMP}.csv, figures/spatial_rep_*_{TIMESTAMP}.png")


def evaluate_forecasts(pred, sensors, meta, passed, wname, calibrated, w):
    """pred ต้องมี province, model, horizon, target_utc, predicted, station_actual
    คืนแถวรายเซนเซอร์ x model x horizon: MAE ที่สถานีและที่เซนเซอร์ บนคู่เวลาเดียวกัน"""
    rows = []
    for key in sensors:
        if (key[0], key[1], wname) not in passed:
            continue
        prov = meta.loc[key, "province"]
        p = pred[pred.province == prov]
        if p.empty:
            continue
        for kind in KINDS:
            x = calibrated(key, kind, w)
            if x.isna().all():
                continue
            m = p.merge(x.rename("sensor_actual").rename_axis("target_utc").reset_index(), on="target_utc", how="inner")
            m = m.dropna(subset=["station_actual", "sensor_actual"])
            for (model, h), g in m.groupby(["model", "horizon"]):
                rows.append(dict(source=key[0], sensor_id=key[1], province=prov, dist_km=meta.loc[key, "dist_km"],
                                 calibration=kind, model=model, horizon=h, n=len(g),
                                 mae_station=(g.predicted - g.station_actual).abs().mean(),
                                 mae_sensor=(g.predicted - g.sensor_actual).abs().mean(),
                                 bias_sensor=(g.predicted - g.sensor_actual).mean()))
    out = pd.DataFrame(rows)
    if not out.empty:
        out["dist_bucket"] = dist_bucket(out.dist_km)
        out["hbucket"] = pd.cut(out.horizon, bins=HB_BINS, labels=HB_LABELS).astype(str)
    return out


def summarize_forecast(df):
    if df is None or df.empty:
        return pd.DataFrame()
    g = df.groupby(["calibration", "province", "dist_bucket", "hbucket"])
    s = g.apply(lambda d: pd.Series({
        "n_sensors": d.sensor_id.nunique(),
        "mae_station": np.average(d.mae_station, weights=d.n),
        "mae_sensor": np.average(d.mae_sensor, weights=d.n),
    }), include_groups=False)
    s["increase_pct"] = (s.mae_sensor - s.mae_station) / s.mae_station * 100
    return s.round(2)


def load_prediction_log(provinces):
    import psycopg2
    env = {}
    with open(os.path.join(_ROOT, ".env"), encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if "=" in line and not line.startswith("#"):
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip().strip('"').strip("'")
    conn = psycopg2.connect(host=env.get("POSTGRES_HOST"), port=env.get("POSTGRES_PORT"), dbname=env.get("POSTGRES_DB"),
                            user=env.get("POSTGRES_USER"), password=env.get("POSTGRES_PASSWORD"))
    try:
        df = pd.read_sql("""SELECT province, model_used AS model, horizon, target_time_utc, predicted_pm25 AS predicted,
                                   actual_pm25 AS station_actual
                            FROM prediction_log
                            WHERE province = ANY(%(p)s) AND model_used = ANY(%(m)s) AND actual_pm25 IS NOT NULL""",
                         conn, params={"p": provinces, "m": list(V3_MODELS)})
    finally:
        conn.close()
    df["target_utc"] = pd.to_datetime(df.target_time_utc, utc=True)
    df = df[(df.target_utc >= LIVE[0]) & (df.target_utc < LIVE[1])]
    return df.drop(columns="target_time_utc")


def make_figures(A, B2):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    os.makedirs(FIG_DIR, exist_ok=True)

    fig, ax = plt.subplots(figsize=(7, 4.2))
    for (prov, src), d in A.groupby(["province", "source"]):
        ax.scatter(d.dist_km, d.mae_brand, label=f"{prov} {src} (brand)", marker="o")
        ax.scatter(d.dist_km, d.mae_in_window, label=f"{prov} {src} (in-window)", marker="x")
    ax.set_xlabel("Distance from reference station (km)")
    ax.set_ylabel("MAE vs station, 24-h mean (µg/m³)")
    ax.set_title("A: how well one station represents nearby points (Mar-Apr 2026)")
    ax.legend(fontsize=7)
    ax.grid(alpha=.3)
    fig.tight_layout()
    fig.savefig(os.path.join(FIG_DIR, f"spatial_rep_A_mae_by_distance_{TIMESTAMP}.png"), dpi=150)
    plt.close(fig)

    d = B2[(B2.calibration == "in_window") & (B2.model == "lgb") & (B2.province == "sakonnakhon")]
    if d.empty:
        return
    fig, ax = plt.subplots(figsize=(7, 4.2))
    st = d.groupby("horizon").apply(lambda g: np.average(g.mae_station, weights=g.n), include_groups=False)
    ax.plot(st.index, st.values, color="black", lw=2, label="at station")
    for b, g in d.groupby("dist_bucket"):
        s = g.groupby("horizon").apply(lambda x: np.average(x.mae_sensor, weights=x.n), include_groups=False)
        ax.plot(s.index, s.values, label=f"at sensors {b}")
    ax.set_xlabel("Forecast horizon (h)")
    ax.set_ylabel("MAE (µg/m³)")
    ax.set_title("B2 Sakon Nakhon: forecast error at the station vs nearby points\n(LightGBM v3, in-window calibration, Mar-Apr 2026)", fontsize=9)
    ax.legend(fontsize=8)
    ax.grid(alpha=.3)
    fig.tight_layout()
    fig.savefig(os.path.join(FIG_DIR, f"spatial_rep_B2_mae_by_horizon_{TIMESTAMP}.png"), dpi=150)
    plt.close(fig)


if __name__ == "__main__":
    main()
