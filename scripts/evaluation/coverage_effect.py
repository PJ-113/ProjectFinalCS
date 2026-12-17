"""
วัดว่าค่าเติม (interpolation) และการแบ่ง split ทีละจังหวัด ทำให้ coverage ของช่วง 90% (P05/P95 + conformal q_hat) บน test ดีเกินจริงแค่ไหน
ภาคต่อของ interpolation_effect.py และ split_effect.py ซึ่งวัดแค่ MAE ของ P50
  A (ไม่เทรนใหม่, ครบ 24 horizon): หัว P05/P95 และ q_hat ของโมเดล v3 ที่ติดตั้ง
     เทียบ coverage ทุกแถว (S0) กับเฉพาะแถวที่ t และ t+h เป็นค่าวัดจริง (S1) และรายงาน coverage รายจังหวัดของ S0
  B (horizon 1/6/12/18/24): split เดิม = หัวและ q_hat ของโมเดลที่ติดตั้ง
     split ใหม่ = เทรน P05/P95 บน train วันตัดร่วม (เหมือน split_effect.py) แล้วคำนวณ q_hat จาก calib วันตัดร่วม
     (t >= วันตัด train และ t+24 < วันเริ่มชุดวัด) วัดบนแถว test ชุดเดียวกับ split_effect.py
ตรวจความถูกต้อง: coverage เฉลี่ย 24 horizon ของ S0 ต้องตรงกับ coverage_after_mean ใน eval summary
เกณฑ์อ่านผล (ตั้งก่อนรัน): coverage ต่างไม่เกิน 2 จุด (จาก 0-100) -> ไม่ต้องเทรนใหม่
ผลลัพธ์: models/coverage_effect_<ts>.csv
รัน: python scripts/evaluation/coverage_effect.py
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
HORIZONS_B = [1, 6, 12, 18, 24]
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


def interval(models_by_q, X, cur, q_hat):
    return models_by_q[0.05].predict(X) + cur - q_hat, models_by_q[0.95].predict(X) + cur + q_hat


def main():
    tm = load_train_module()
    df = pd.read_csv(tm.DATA_PATH)
    df["datetime_utc"] = pd.to_datetime(df["datetime_utc"])
    df = df[~df["is_zero_shot"]].reset_index(drop=True)
    train_old, _, test_old = tm.split_train_calib_test(df)

    raw_path = sorted(glob.glob(os.path.join(DATA_DIR, "raw_pm25_isaan_2*.csv")))[-1]
    raw = pd.read_csv(raw_path, usecols=["province_en", "datetime_utc"])
    raw["datetime_utc"] = pd.to_datetime(raw["datetime_utc"])
    observed = pd.MultiIndex.from_frame(raw)

    def is_obs(prov, times):
        return pd.MultiIndex.from_arrays([prov, times]).isin(observed)

    pkgs = {tag: load_model_pkg(tag) for tag in ("lgb", "xgb")}
    qhat = {tag: pd.read_csv(os.path.join(MODEL_DIR, f"conformal_calibration_{tag}_{MODEL_TAG}.csv"))
            .set_index("horizon")["q_hat"] for tag in ("lgb", "xgb")}
    official = pd.read_csv(os.path.join(MODEL_DIR, f"multiprovince_eval_summary_{MODEL_TAG}.csv")).set_index("model")
    pd.set_option("display.width", 200)

    # ---- A: ค่าเติม ----
    rows_a = []
    for tag in ("lgb", "xgb"):
        for h in range(1, 25):
            tc = f"pm25_t+{h}"
            sub = test_old.dropna(subset=[tc])
            cur, y = sub["pm25"].values, sub[tc].values
            lo, hi = interval(pkgs[tag]["models"][h], sub[tm.FEATURE_COLS], cur, qhat[tag][h])
            rows_a.append(pd.DataFrame({
                "part": "A", "model": tag, "horizon": h, "province_en": sub["province_en"].values,
                "datetime_utc": sub["datetime_utc"].values, "actual": y, "lo": lo, "hi": hi,
                "observed": is_obs(sub["province_en"], sub["datetime_utc"])
                & is_obs(sub["province_en"], sub["datetime_utc"] + pd.Timedelta(hours=h)),
            }))
    a = pd.concat(rows_a, ignore_index=True)
    a["covered"] = (a.actual >= a.lo) & (a.actual <= a.hi)
    a["width"] = a.hi - a.lo

    print("[A] coverage เฉลี่ย 24 horizon (%)")
    for tag in ("lgb", "xgb"):
        d = a[a.model == tag]
        s0 = d.groupby("horizon").covered.mean().mean() * 100
        s1 = d[d.observed].groupby("horizon").covered.mean().mean() * 100
        s1c = d[~d.observed].groupby("horizon").covered.mean().mean() * 100
        ref = official.loc[tag, "coverage_after_mean"] * 100
        print(f"{tag}: S0={s0:.2f} (ทางการ {ref:.2f}) | S1 วัดจริง={s1:.2f} ({s1 - s0:+.2f} จุด) | ค่าเติม={s1c:.2f}")
        if round(s0, 2) != round(ref, 2):
            raise SystemExit("S0 ไม่ตรงกับค่าทางการ หยุด")
    print("\n[A] coverage รายจังหวัด S0 (%) เฉลี่ยทุก horizon")
    per_prov = a.groupby(["model", "province_en"]).covered.mean().unstack(0) * 100
    print(per_prov.round(1).sort_values("lgb").to_string())
    print(per_prov.describe().round(1).loc[["min", "max", "mean"]].to_string())

    # ---- B: split ----
    train_end = train_old.groupby("province_en")["datetime_utc"].max()
    common_train_end = train_end.median()
    eval_start = test_old.groupby("province_en")["datetime_utc"].min().median()
    overlap_end = train_end.max() + pd.Timedelta(hours=24)
    train_new = df[df["datetime_utc"] + pd.Timedelta(hours=24) <= common_train_end]
    calib_new = df[(df["datetime_utc"] >= common_train_end)
                   & (df["datetime_utc"] + pd.Timedelta(hours=24) < eval_start)]
    eval_df = test_old[test_old["datetime_utc"] >= eval_start]
    print(f"\n[B] train ใหม่ {len(train_new)} | calib ใหม่ {len(calib_new)} "
          f"({calib_new.datetime_utc.min()} .. {calib_new.datetime_utc.max()}) | ชุดวัด {len(eval_df)}", flush=True)

    fit = {"lgb": tm.fit_lgb_quantile, "xgb": tm.fit_xgb_quantile}
    rows_b = []
    for h in HORIZONS_B:
        tc = f"pm25_t+{h}"
        tr, ca, ev = (x.dropna(subset=[tc]) for x in (train_new, calib_new, eval_df))
        for tag in ("lgb", "xgb"):
            new_q = {q: fit[tag](tr[tm.FEATURE_COLS], tr[tc] - tr["pm25"], q) for q in (0.05, 0.95)}
            lo_c, hi_c = interval(new_q, ca[tm.FEATURE_COLS], ca["pm25"].values, 0.0)
            q_new = tm.conformalize(lo_c, hi_c, ca[tc].values)
            cur = ev["pm25"].values
            for variant, models_by_q, q in (("old", pkgs[tag]["models"][h], qhat[tag][h]), ("new", new_q, q_new)):
                lo, hi = interval(models_by_q, ev[tm.FEATURE_COLS], cur, q)
                rows_b.append(pd.DataFrame({
                    "part": "B", "model": tag, "horizon": h, "variant": variant, "q_hat": q,
                    "province_en": ev["province_en"].values, "datetime_utc": ev["datetime_utc"].values,
                    "actual": ev[tc].values, "lo": lo, "hi": hi,
                }))
            print(f"  h={h:2d} {tag}: q_hat เดิม {qhat[tag][h]:.3f} | ใหม่ {q_new:.3f}", flush=True)
    b = pd.concat(rows_b, ignore_index=True)

    out_path = os.path.join(MODEL_DIR, f"coverage_effect_{TIMESTAMP}.csv")
    pd.concat([a, b], ignore_index=True).to_csv(out_path, index=False)

    b["covered"] = (b.actual >= b.lo) & (b.actual <= b.hi)
    b["width"] = b.hi - b.lo
    b["datetime_utc"] = pd.to_datetime(b["datetime_utc"], utc=True)
    b["season"] = b.datetime_utc.dt.month.isin(BURNING_MONTHS).map({True: "dust", False: "normal"})
    b["in_overlap"] = b.datetime_utc < overlap_end

    def tab(keys):
        t = b.groupby(keys + ["variant"]).agg(cov=("covered", "mean"), width=("width", "mean")).unstack("variant")
        t[("cov", "old")] *= 100
        t[("cov", "new")] *= 100
        t[("cov", "diff_pts")] = t[("cov", "new")] - t[("cov", "old")]
        return t.round(2)

    print("\n[B] coverage (%) และความกว้างช่วง: split เดิม vs ใหม่")
    print(tab(["model", "horizon"]).to_string())
    print(tab(["model"]).to_string())
    print(tab(["model", "season"]).to_string())
    print(tab(["model", "in_overlap"]).to_string())
    print(f"\nบันทึกผลดิบที่: {out_path}")


if __name__ == "__main__":
    main()
