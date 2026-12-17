"""
วัดว่าการแบ่ง split แยกทีละจังหวัดตามจำนวนแถว (split_train_calib_test ใน train_models.py) ทำให้ MAE บน test ดีเกินจริงแค่ไหน
split เดิมทำให้ train ของบางจังหวัด (กาฬสินธุ์, ขอนแก่น) ยาวเข้าไปในช่วง test ของจังหวัดอื่น และไม่มีช่วงเว้นระหว่าง split
เทรน P50 ใหม่สองแบบที่ต่างกันแค่วิธีแบ่ง แล้ววัดบนแถว test ชุดเดียวกัน (LGB+XGB, horizon 1/6/12/18/24, hyperparameter เดียวกับตัวจริง)
  เดิม : train ของ split เดิม
  ใหม่ : วันตัดเดียวกันทุกจังหวัด (ค่ามัธยฐานของวันสิ้นสุด train เดิม) และ target t+24 ต้องไม่เกินวันตัด
ชุดวัด: แถว test ของ split เดิมที่ t >= ค่ามัธยฐานของวันเริ่ม test เดิม
ตรวจความถูกต้อง: แบบ "เดิม" ที่เทรนซ้ำต้องได้ MAE ใกล้กับโมเดล v3 ที่ติดตั้ง (ชุดวัดเดียวกัน)
เกณฑ์อ่านผล (ตั้งก่อนรัน): MAE ต่างไม่เกิน 3% และ % ที่ดีกว่า persistence เปลี่ยนไม่เกิน 3 จุด -> ไม่ต้องเทรนใหม่
ผลลัพธ์: models/split_effect_<ts>.csv
รัน: python scripts/evaluation/split_effect.py
"""
import importlib.util
import os
import pickle

import pandas as pd

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MODEL_DIR = os.path.join(_ROOT, "models")
MODEL_TAG = "20260919_203455"
HORIZONS = [1, 6, 12, 18, 24]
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


def main():
    tm = load_train_module()
    df = pd.read_csv(tm.DATA_PATH)
    df["datetime_utc"] = pd.to_datetime(df["datetime_utc"])
    df = df[~df["is_zero_shot"]].reset_index(drop=True)
    train_old, _, test_old = tm.split_train_calib_test(df)

    train_end = train_old.groupby("province_en")["datetime_utc"].max()
    test_start_by_prov = test_old.groupby("province_en")["datetime_utc"].min()
    common_train_end = train_end.median()
    eval_start = test_start_by_prov.median()
    overlap_end = train_end.max() + pd.Timedelta(hours=24)
    print(f"วันสิ้นสุด train เดิม: {train_end.min()} .. {train_end.max()}")
    print(f"วันตัด train แบบใหม่ (มัธยฐาน): {common_train_end}")
    print(f"ชุดวัดเริ่ม (มัธยฐานวันเริ่ม test เดิม): {eval_start}")
    print(f"ช่วงที่ train เดิมทับ test ของจังหวัดอื่น: {eval_start} .. {overlap_end}")

    train_new_base = df[df["datetime_utc"] + pd.Timedelta(hours=24) <= common_train_end]
    eval_df = test_old[test_old["datetime_utc"] >= eval_start]
    print(f"train เดิม {len(train_old)} แถว | train ใหม่ {len(train_new_base)} แถว | ชุดวัด {len(eval_df)} แถว")
    print(train_new_base.groupby("province_en").size().rename("train_new_rows").to_string())

    deployed = {tag: load_model_pkg(tag) for tag in ("lgb", "xgb")}
    fit = {"lgb": tm.fit_lgb_quantile, "xgb": tm.fit_xgb_quantile}
    rows = []
    for h in HORIZONS:
        tc = f"pm25_t+{h}"
        ev = eval_df.dropna(subset=[tc])
        X_ev, cur, y = ev[tm.FEATURE_COLS], ev["pm25"].values, ev[tc].values
        for tag in ("lgb", "xgb"):
            preds = {"deployed": deployed[tag]["models"][h][0.5].predict(X_ev) + cur, "persistence": cur}
            for variant, tr in (("old", train_old), ("new", train_new_base)):
                tr_h = tr.dropna(subset=[tc])
                model = fit[tag](tr_h[tm.FEATURE_COLS], tr_h[tc] - tr_h["pm25"], 0.5)
                preds[variant] = model.predict(X_ev) + cur
                print(f"  h={h:2d} {tag} {variant}: เทรนแล้ว ({len(tr_h)} แถว)", flush=True)
            frame = pd.DataFrame({
                "province_en": ev["province_en"].values, "datetime_utc": ev["datetime_utc"].values,
                "horizon": h, "model": tag, "actual": y, **{f"pred_{k}": v for k, v in preds.items()},
            })
            rows.append(frame)

    res = pd.concat(rows, ignore_index=True)
    out_path = os.path.join(MODEL_DIR, f"split_effect_{TIMESTAMP}.csv")
    res.to_csv(out_path, index=False)
    res["datetime_utc"] = pd.to_datetime(res["datetime_utc"], utc=True)
    res["is_burning"] = res["datetime_utc"].dt.month.isin(BURNING_MONTHS)
    res["in_overlap"] = res["datetime_utc"] < overlap_end

    def summ(g):
        mae = {k: (g[f"pred_{k}"] - g["actual"]).abs().mean() for k in ("deployed", "old", "new", "persistence")}
        return pd.Series({
            "n": len(g), "mae_deployed": mae["deployed"], "mae_old": mae["old"], "mae_new": mae["new"],
            "new_vs_old_pct": (mae["new"] - mae["old"]) / mae["old"] * 100,
            "old_vs_deployed_pct": (mae["old"] - mae["deployed"]) / mae["deployed"] * 100,
            "improve_old_pct": (mae["persistence"] - mae["old"]) / mae["persistence"] * 100,
            "improve_new_pct": (mae["persistence"] - mae["new"]) / mae["persistence"] * 100,
        })

    pd.set_option("display.width", 200)
    print("\n[ต่อโมเดล x horizon]")
    print(res.groupby(["model", "horizon"]).apply(summ).round(3).to_string())
    print("\n[ต่อโมเดล เฉลี่ยทุก horizon ที่วัด]")
    print(res.groupby("model").apply(summ).round(3).to_string())
    print("\n[ต่อโมเดล x ฤดูฝุ่น]")
    print(res.groupby(["model", "is_burning"]).apply(summ).round(3).to_string())
    print("\n[ต่อโมเดล x ช่วงที่ทับกัน]")
    print(res.groupby(["model", "in_overlap"]).apply(summ).round(3).to_string())
    print(f"\nบันทึกผลดิบที่: {out_path}")


if __name__ == "__main__":
    main()
