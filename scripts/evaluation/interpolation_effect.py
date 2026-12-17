"""
วัดว่าแถวที่ค่า PM2.5 เป็นค่าเติม (interpolate ช่องว่าง <=48 ชม. ใน build_dataset.py) ทำให้ MAE บน test ดีเกินจริงแค่ไหน
ค่าเติมใช้ข้อมูลทั้งสองฝั่งของช่องว่าง ค่า "ตอนนี้" ของแถวในช่องว่างจึงมีข้อมูลอนาคตปน และ target อาจไม่ใช่ค่าวัดจริง
ใช้โมเดล v3 ที่ติดตั้ง (P50, LGB+XGB, ครบ 24 horizon) ไม่เทรนใหม่ แบ่งแถว test เป็น
  S0  ทุกแถว (ตัวเลขทางการ)
  S1  ค่าตอนนี้ (t) และ target (t+h) เป็นค่าวัดจริงทั้งคู่
  S1c แถวที่เหลือ
ค่าวัดจริงอ่านจาก data/raw_pm25_isaan_*.csv (สร้างโดย scripts/data/fetch_raw_pm25.py)
ตรวจความถูกต้อง: MAE เฉลี่ย 24 horizon ของ S0 ต้องตรงกับ models/multiprovince_eval_summary_<MODEL_TAG>.csv
เกณฑ์อ่านผล (ตั้งก่อนรัน): MAE ของ S1 ต่างจาก S0 ไม่เกิน 3% และ % ที่ดีกว่า persistence เปลี่ยนไม่เกิน 3 จุด
ผลลัพธ์: models/interpolation_effect_<ts>.csv
รัน: python scripts/evaluation/interpolation_effect.py
"""
import glob
import importlib.util
import os
import pickle

import pandas as pd

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MODEL_DIR = os.path.join(_ROOT, "models")
DATA_DIR = os.path.join(_ROOT, "data")
MODEL_TAG = "20260919_203455"
BURNING_MONTHS = {2, 3, 4}
TIMESTAMP = pd.Timestamp.now().strftime("%Y%m%d_%H%M%S")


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


def summ(g):
    mae_m = (g["predicted"] - g["actual"]).abs().mean()
    mae_p = (g["persistence"] - g["actual"]).abs().mean()
    return pd.Series({"n": len(g), "mae_model": mae_m, "mae_persist": mae_p,
                      "improve_pct": (mae_p - mae_m) / mae_p * 100})


def main():
    tm = load_train_module()
    df = pd.read_csv(tm.DATA_PATH)
    df["datetime_utc"] = pd.to_datetime(df["datetime_utc"])
    df = df[~df["is_zero_shot"]].reset_index(drop=True)
    _, _, test_df = tm.split_train_calib_test(df)

    raw_path = sorted(glob.glob(os.path.join(DATA_DIR, "raw_pm25_isaan_2*.csv")))[-1]
    raw = pd.read_csv(raw_path, usecols=["province_en", "datetime_utc"])
    raw["datetime_utc"] = pd.to_datetime(raw["datetime_utc"])
    observed = pd.MultiIndex.from_frame(raw)
    print(f"ค่าวัดจริง: {raw_path} ({len(raw)} ชั่วโมง)")

    def is_obs(prov, times):
        return pd.MultiIndex.from_arrays([prov, times]).isin(observed)

    official = pd.read_csv(os.path.join(MODEL_DIR, f"multiprovince_eval_summary_{MODEL_TAG}.csv")).set_index("model")
    rows = []
    for tag in ("lgb", "xgb"):
        pkg = load_model_pkg(tag)
        for h in range(1, 25):
            tc = f"pm25_t+{h}"
            sub = test_df.dropna(subset=[tc])
            cur = sub["pm25"].values
            rows.append(pd.DataFrame({
                "model": tag, "horizon": h,
                "province_en": sub["province_en"].values, "datetime_utc": sub["datetime_utc"].values,
                "predicted": pkg["models"][h][0.5].predict(sub[pkg["feature_cols"]]) + cur,
                "persistence": cur, "actual": sub[tc].values,
                "now_obs": is_obs(sub["province_en"], sub["datetime_utc"]),
                "target_obs": is_obs(sub["province_en"], sub["datetime_utc"] + pd.Timedelta(hours=h)),
            }))
        res_tag = pd.concat(rows[-24:])
        mean24 = res_tag.groupby("horizon").apply(lambda g: (g.predicted - g.actual).abs().mean()).mean()
        ref = official.loc[tag, "mae_p50_mean_24h"]
        print(f"{tag}: MAE เฉลี่ย 24 horizon (S0) = {mean24:.4f} | ค่าทางการ = {ref:.4f}")
        if round(mean24, 3) != round(ref, 3):
            raise SystemExit("S0 ไม่ตรงกับค่าทางการ หยุด")

    res = pd.concat(rows, ignore_index=True)
    res["subset"] = (res.now_obs & res.target_obs).map({True: "S1_observed", False: "S1c_interpolated"})
    res["season"] = pd.to_datetime(res["datetime_utc"]).dt.month.isin(BURNING_MONTHS).map({True: "dust", False: "normal"})
    res["hbucket"] = pd.cut(res["horizon"], bins=[0, 1, 6, 12, 18, 24],
                            labels=["t+1", "t+2..6", "t+7..12", "t+13..18", "t+19..24"])
    out_path = os.path.join(MODEL_DIR, f"interpolation_effect_{TIMESTAMP}.csv")
    res.to_csv(out_path, index=False)

    pd.set_option("display.width", 200)
    print("\n[สัดส่วนแถวที่เป็นค่าเติม ต่อโมเดล]")
    print((res.groupby("model")["subset"].value_counts(normalize=True) * 100).round(2).to_string())

    def mean24(d):
        per_h = d.groupby("horizon").apply(summ)
        return per_h[["mae_model", "mae_persist"]].mean()

    print("\n[MAE เฉลี่ย 24 horizon: S0 เทียบ S1]")
    for tag in ("lgb", "xgb"):
        d = res[res.model == tag]
        s0, s1 = mean24(d), mean24(d[d.subset == "S1_observed"])
        imp0 = (s0.mae_persist - s0.mae_model) / s0.mae_persist * 100
        imp1 = (s1.mae_persist - s1.mae_model) / s1.mae_persist * 100
        print(f"{tag}: S0 MAE={s0.mae_model:.3f} (ดีกว่า persistence {imp0:.1f}%) | "
              f"S1 MAE={s1.mae_model:.3f} (ดีกว่า persistence {imp1:.1f}%) | "
              f"MAE ต่าง {(s1.mae_model - s0.mae_model) / s0.mae_model * 100:+.2f}% | "
              f"improve ต่าง {imp1 - imp0:+.2f} จุด")

    print("\n[ต่อชุด x กลุ่ม horizon]")
    print(res.groupby(["model", "subset", "hbucket"], observed=True).apply(summ).round(3).to_string())
    print("\n[ต่อชุด x ฤดู]")
    print(res.groupby(["model", "subset", "season"]).apply(summ).round(3).to_string())
    print(f"\nบันทึกผลดิบที่: {out_path}")


if __name__ == "__main__":
    main()
