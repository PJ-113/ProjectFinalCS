"""
วัดว่าค่า PM2.5 ของจังหวัด zero-shot ที่รั่วเข้าชุดเทรนผ่าน feature เพื่อนบ้าน ทำให้ MAE ของ zero-shot ดีเกินจริงแค่ไหน
pm25_neighbor_avg (k=1) คำนวณจากทั้ง 20 จังหวัด: ขอนแก่นและกาฬสินธุ์ใช้มหาสารคาม, สกลนครใช้นครพนม เป็นเพื่อนบ้าน
ไม่มีจังหวัดเทรนใดใช้ร้อยเอ็ด ร้อยเอ็ดจึงเป็นตัวควบคุม (เปลี่ยนมาก = ผลจากโมเดลเปลี่ยน ไม่ใช่ leakage)
ออกแบบ:
  - เปลี่ยน feature เฉพาะแถว train ของ 3 จังหวัดนั้น: เพื่อนบ้าน k1 ใหม่จาก 17 จังหวัดเทรน แล้วคำนวณ nb_trend_12h ใหม่
    ด้วยวิธีเดียวกับ pipeline (ค่า pm25 จากไฟล์ขั้น raw_k3 ใน manifest, ค่า t-12 ชม. ต้องมีแถวของจังหวัดนั้น)
  - ใช้ split เดิมของโมเดลที่ติดตั้ง (train_old) ทั้งสองแบบ จะได้ไม่ปนกับผลของ split (วัดแล้วใน split_effect.py)
  - ชุดแถว train เดียวกันทั้งสองแบบ: ตัดแถวที่เพื่อนบ้านใหม่หาค่าไม่ได้ (หรือ nb_trend ใหม่เป็น NaN ทั้งที่ของเดิมมีค่า)
    ออกจากทั้งแบบเดิมและแบบใหม่ ไม่ใส่ NaN เพิ่ม เพราะโมเดลจริงไม่เคยเห็น NaN ใน pm25_neighbor_avg
  - แถว zero-shot ที่ใช้วัดคง feature เดิม (เหมือนตอนใช้งานจริง) วัดเฉพาะช่วง test ทางการ (test_period_only)
  - เทรน P50 (LGB+XGB, h=1/6/12/18/24, hyperparameter เดียวกับตัวจริง) ทั้งแบบ feature เดิมและแบบใหม่
ตรวจความถูกต้อง: (1) คำนวณ feature ด้วยเพื่อนบ้านเดิมต้องได้ค่าเท่า dataset
  (2) เทรนซ้ำด้วย feature เดิมบนแถว train ชุดเต็ม (ก่อนตัด) ต้องได้ MAE เท่าโมเดลที่ติดตั้ง แล้วค่อยเทียบสองแบบบนแถวชุดที่ตัดแล้ว
เกณฑ์อ่านผล (ตั้งก่อนรัน):
  ผลของ leakage = (% MAE ที่เปลี่ยนของมหาสารคามหรือนครพนม) - (% MAE ที่เปลี่ยนของร้อยเอ็ด) โดย % เปลี่ยน = (ใหม่ - เดิม) / เดิม
  ถ้าผลของ leakage ไม่เกิน 3 จุด -> ไม่ต้องเทรนใหม่ เขียนเป็นข้อจำกัดพร้อมตัวเลข
  ถ้าร้อยเอ็ดเปลี่ยนพอๆ กับอีกสองจังหวัด -> สรุปว่าผลต่างมาจากโมเดลที่เปลี่ยน ไม่ได้มาจาก leakage
รายงานประกอบ: MAE บน test ของขอนแก่น กาฬสินธุ์ สกลนคร เมื่อใช้เพื่อนบ้านใหม่ (ไม่ได้นำไปใช้งาน)
ผลลัพธ์: models/zeroshot_leakage_effect_<ts>.csv
รัน: python scripts/evaluation/zeroshot_leakage_effect.py
"""
import glob
import importlib.util
import json
import math
import os
import pickle

import numpy as np
import pandas as pd

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MODEL_DIR = os.path.join(_ROOT, "models")
DATA_DIR = os.path.join(_ROOT, "data")
MODEL_TAG = "20260919_203455"
HORIZONS = [1, 6, 12, 18, 24]
NB_TREND_HOURS = 12
AFFECTED = ["khonkaen", "kalasin", "sakonnakhon"]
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


def haversine_km(a, b):
    p1, p2 = math.radians(a["lat"]), math.radians(b["lat"])
    dphi, dl = p2 - p1, math.radians(b["lon"] - a["lon"])
    x = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6371.0 * math.asin(x ** 0.5)


def nearest(p, candidates, reg):
    return min((c for c in candidates if c != p), key=lambda c: haversine_km(reg[p], reg[c]))


def neighbour_features(rows, mapping, pivot, row_keys):
    """คืน (pm25_neighbor_avg, nb_trend_12h) ของ rows ตาม mapping {province: neighbour}"""
    nb = pd.Series(np.nan, index=rows.index)
    for p, n in mapping.items():
        m = rows["province_en"] == p
        nb[m] = pivot[n].reindex(rows.loc[m, "datetime_utc"]).values
    lag_t = rows["datetime_utc"] - pd.Timedelta(hours=NB_TREND_HOURS)
    lag_exists = pd.MultiIndex.from_arrays([rows["province_en"], lag_t]).isin(row_keys)
    nb_lag = pd.Series(np.nan, index=rows.index)
    for p, n in mapping.items():
        m = (rows["province_en"] == p).values & lag_exists
        nb_lag[m] = pivot[n].reindex(lag_t[m]).values
    return nb, nb - nb_lag


def main():
    tm = load_train_module()
    reg = {p["province_en"]: p for p in json.load(open(
        os.path.join(DATA_DIR, "province_station_registry.json"), encoding="utf-8"))["provinces"]}
    manifest = json.load(open(sorted(glob.glob(os.path.join(DATA_DIR, "rebuild_clean_manifest_*.json")))[-1], encoding="utf-8"))
    assert os.path.basename(manifest["final"]) == os.path.basename(tm.DATA_PATH), "manifest ไม่ตรงกับ DATA_PATH"

    df = pd.read_csv(tm.DATA_PATH)
    df["datetime_utc"] = pd.to_datetime(df["datetime_utc"])
    raw = pd.read_csv(manifest["raw_k3"], usecols=["province_en", "datetime_utc", "pm25"])
    raw["datetime_utc"] = pd.to_datetime(raw["datetime_utc"])
    pivot = raw.pivot_table(index="datetime_utc", columns="province_en", values="pm25")
    row_keys = pd.MultiIndex.from_frame(df[["province_en", "datetime_utc"]])

    all_prov = list(pivot.columns)
    trained = sorted(p for p in all_prov if not reg[p]["is_zero_shot"])
    orig_map = {p: nearest(p, all_prov, reg) for p in all_prov}
    new_map = {p: nearest(p, trained, reg) for p in AFFECTED}
    leaked = {p: orig_map[p] for p in trained if reg[orig_map[p]]["is_zero_shot"]}
    print(f"จังหวัดเทรนที่ใช้ zero-shot เป็นเพื่อนบ้าน: {leaked}")
    print(f"เพื่อนบ้านใหม่ (จาก 17 จังหวัดเทรน): {new_map}")
    assert sorted(leaked) == sorted(AFFECTED), "จังหวัดที่รั่วไม่ตรงกับที่คาด"

    nb_chk, tr_chk = neighbour_features(df, orig_map, pivot, row_keys)
    ok_nb = np.allclose(nb_chk.values, df["pm25_neighbor_avg"].values, equal_nan=True)
    ok_tr = np.allclose(tr_chk.values, df["nb_trend_12h"].values, equal_nan=True)
    print(f"ตรวจ: คำนวณด้วยเพื่อนบ้านเดิมได้ค่าเท่า dataset  neighbor_avg={ok_nb}  nb_trend_12h={ok_tr}")
    if not (ok_nb and ok_tr):
        raise SystemExit("คำนวณ feature ไม่ตรงกับ dataset หยุด")

    trained_df = df[~df["is_zero_shot"]].reset_index(drop=True)
    train_old, _, test_old = tm.split_train_calib_test(trained_df)
    test_start, test_end = test_old["datetime_utc"].min(), test_old["datetime_utc"].max()

    def with_new_features(rows):
        """แทน feature เพื่อนบ้านของ AFFECTED ด้วยค่าใหม่ คืน (frame ใหม่, mask แถวที่ใช้ได้ทั้งสองแบบ)"""
        out = rows.copy()
        nb_new, tr_new = neighbour_features(out, new_map, pivot, row_keys)
        m_aff = out["province_en"].isin(AFFECTED)
        out.loc[m_aff, "pm25_neighbor_avg"] = nb_new[m_aff]
        out.loc[m_aff, "nb_trend_12h"] = tr_new[m_aff]
        bad = m_aff & (out["pm25_neighbor_avg"].isna() | (out["nb_trend_12h"].isna() & rows["nb_trend_12h"].notna()))
        return out, ~bad, int(m_aff.sum())

    train_new_all, keep, n_aff = with_new_features(train_old)
    train_old_cut, train_new = train_old[keep], train_new_all[keep]
    print(f"train เต็ม {len(train_old)} แถว | แถวที่เปลี่ยน feature {n_aff} | "
          f"ตัดออกจากทั้งสองแบบ {int((~keep).sum())} แถว -> เหลือ {len(train_old_cut)} แถว")

    zs_eval = df[df["is_zero_shot"] & (df["datetime_utc"] >= test_start) & (df["datetime_utc"] <= test_end)]
    aux_all = test_old[test_old["province_en"].isin(AFFECTED)]
    aux_new, aux_keep, _ = with_new_features(aux_all)
    aux_old, aux_new = aux_all[aux_keep], aux_new[aux_keep]
    print(f"ชุดวัด zero-shot (test_period_only {test_start} .. {test_end}): "
          f"{zs_eval.groupby('province_en').size().to_dict()}", flush=True)

    deployed = {tag: load_model_pkg(tag) for tag in ("lgb", "xgb")}
    fit = {"lgb": tm.fit_lgb_quantile, "xgb": tm.fit_xgb_quantile}
    rows = []
    for h in HORIZONS:
        tc = f"pm25_t+{h}"
        for tag in ("lgb", "xgb"):
            models = {"deployed": deployed[tag]["models"][h][0.5]}
            for variant, tr in (("old_full", train_old), ("old", train_old_cut), ("new", train_new)):
                tr_h = tr.dropna(subset=[tc])
                models[variant] = fit[tag](tr_h[tm.FEATURE_COLS], tr_h[tc] - tr_h["pm25"], 0.5)
            for group, ev_old, ev_new in (("zero_shot", zs_eval, zs_eval), ("affected_aux", aux_old, aux_new)):
                eo, en = ev_old.dropna(subset=[tc]), ev_new.dropna(subset=[tc])
                cur = eo["pm25"].values
                rows.append(pd.DataFrame({
                    "group": group, "model": tag, "horizon": h,
                    "province_en": eo["province_en"].values, "datetime_utc": eo["datetime_utc"].values,
                    "actual": eo[tc].values, "persistence": cur,
                    "pred_deployed": models["deployed"].predict(eo[tm.FEATURE_COLS]) + cur,
                    "pred_old_full": models["old_full"].predict(eo[tm.FEATURE_COLS]) + cur,
                    "pred_old": models["old"].predict(eo[tm.FEATURE_COLS]) + cur,
                    "pred_new": models["new"].predict(en[tm.FEATURE_COLS]) + en["pm25"].values,
                }))
            print(f"  h={h:2d} {tag}: เทรนแล้ว", flush=True)

    res = pd.concat(rows, ignore_index=True)
    out_path = os.path.join(MODEL_DIR, f"zeroshot_leakage_effect_{TIMESTAMP}.csv")
    res.to_csv(out_path, index=False)

    def summ(g):
        mae = {k: (g[f"pred_{k}"] - g["actual"]).abs().mean() for k in ("deployed", "old_full", "old", "new")}
        mae_p = (g["persistence"] - g["actual"]).abs().mean()
        return pd.Series({
            "n": len(g), "mae_deployed": mae["deployed"], "mae_old": mae["old"], "mae_new": mae["new"],
            "new_vs_old_pct": (mae["new"] - mae["old"]) / mae["old"] * 100,
            "old_full_vs_deployed_pct": (mae["old_full"] - mae["deployed"]) / mae["deployed"] * 100,
            "improve_old_pct": (mae_p - mae["old"]) / mae_p * 100,
            "improve_new_pct": (mae_p - mae["new"]) / mae_p * 100,
        })

    pd.set_option("display.width", 220)
    for group in ("zero_shot", "affected_aux"):
        d = res[res.group == group]
        print(f"\n[{group}] ต่อโมเดล x จังหวัด (เฉลี่ย 5 horizon)")
        print(d.groupby(["model", "province_en"]).apply(summ).round(3).to_string())
        print(f"\n[{group}] ต่อโมเดล x จังหวัด x horizon")
        print(d.groupby(["model", "province_en", "horizon"]).apply(summ).round(3).to_string())
    print("\n[ผลของ leakage] (% เปลี่ยนของจังหวัดที่รั่ว) - (% เปลี่ยนของร้อยเอ็ด) เฉลี่ย 5 horizon")
    zs = res[res.group == "zero_shot"]
    for tag in ("lgb", "xgb"):
        pct = zs[zs.model == tag].groupby("province_en").apply(summ)["new_vs_old_pct"]
        for p in ("mahasarakham", "nakhonphanom"):
            print(f"  {tag} {p}: {pct[p]:+.2f}% - roiet {pct['roiet']:+.2f}% = {pct[p] - pct['roiet']:+.2f} จุด")
    print(f"\nบันทึกผลดิบที่: {out_path}")


if __name__ == "__main__":
    main()
