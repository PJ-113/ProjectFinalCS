"""
ตรวจ prediction_shadow_log กับ DB จริง ใช้แถวปีหลอก 2100 และลบทิ้งทั้งก่อนและหลังรัน
  1. log_predictions คืน True ตอนเพิ่มแถวใหม่ และ False เมื่อรอบเดิมมีอยู่แล้ว (ใช้ตัดสินว่าจะทำ shadow ไหม)
  2. log_shadow_predictions เขียน 24 แถว ค่าของโมเดลที่ถูกเลือกตรงกับที่ get_forecast คำนวณ และเรียกซ้ำไม่เพิ่มแถว
  3. เวลาที่ใช้ต่อรอบ (predict 72 ครั้ง + INSERT)
รัน: python tests/manual/test_shadow_log.py
"""
import importlib.util
import os
import time

import pandas as pd

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
spec = importlib.util.spec_from_file_location("app", os.path.join(_ROOT, "app.py"))
app = importlib.util.module_from_spec(spec)
spec.loader.exec_module(app)

PROVINCE = "khonkaen"
MARKER = "2100-%"
PREDICTED_AT = pd.Timestamp("2100-01-01T00:00:00Z")


def cleanup():
    conn = app.get_db_connection()
    cur = conn.cursor()
    cur.execute("DELETE FROM prediction_shadow_log WHERE predicted_at_utc LIKE %s", (MARKER,))
    cur.execute("DELETE FROM prediction_log WHERE predicted_at_utc LIKE %s", (MARKER,))
    conn.commit()
    cur.close()
    conn.close()


def count_shadow():
    conn = app.get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM prediction_shadow_log WHERE predicted_at_utc LIKE %s", (MARKER,))
    n = cur.fetchone()[0]
    cur.close()
    conn.close()
    return n


def main():
    df = pd.read_csv(os.path.join(_ROOT, "data", "multiprovince_pm25_features_raw_spatial_k1_firehotspot_nbtrend_20260919_174805.csv"),
                     nrows=5000)
    row = df[df["province_en"] == PROVINCE].iloc[[100]]
    X_now = row[app.FEATURE_COLS].reset_index(drop=True)
    latest_pm25 = float(row["pm25"].iloc[0])

    log_rows = []
    for h in range(1, 25):
        model = app.MODEL_LGB if h % 2 else app.MODEL_XGB
        q = (app.MODELS if model == app.MODEL_LGB else app.XGB_MODELS)[h]
        log_rows.append({"horizon": h, "target_time_utc": PREDICTED_AT + pd.Timedelta(hours=h), "model_used": model,
                         "pm25": round(float(q[0.5].predict(X_now)[0]) + latest_pm25, 1), "pm25_lo": 0.0, "pm25_hi": 0.0})

    cleanup()
    try:
        assert app.log_predictions(PREDICTED_AT, log_rows, PROVINCE) is True, "แถวใหม่ต้องคืน True"
        assert app.log_predictions(PREDICTED_AT, log_rows, PROVINCE) is False, "รอบเดิมต้องคืน False"
        print("1. log_predictions คืน True/False ถูกต้อง")

        t0 = time.perf_counter()
        app.log_shadow_predictions(PREDICTED_AT, X_now, latest_pm25, log_rows, PROVINCE)
        elapsed = time.perf_counter() - t0
        assert count_shadow() == 24, "ต้องมี 24 แถว"

        conn = app.get_db_connection()
        cur = conn.cursor()
        cur.execute("""SELECT horizon, model_used, lgb_p50, xgb_p50, lgb_lo, lgb_hi, xgb_lo, xgb_hi
                       FROM prediction_shadow_log WHERE predicted_at_utc LIKE %s ORDER BY horizon""", (MARKER,))
        rows = cur.fetchall()
        cur.close()
        conn.close()
        for (h, model_used, lgb_p50, xgb_p50, lgb_lo, lgb_hi, xgb_lo, xgb_hi), lr in zip(rows, log_rows):
            chosen = lgb_p50 if model_used == app.MODEL_LGB else xgb_p50
            assert abs(chosen - lr["pm25"]) < 1e-9, f"h={h}: ค่าโมเดลที่ถูกเลือกไม่ตรง {chosen} vs {lr['pm25']}"
            assert lgb_lo <= lgb_p50 <= lgb_hi and xgb_lo <= xgb_p50 <= xgb_hi, f"h={h}: ช่วงไม่ครอบ P50"
        print("2. shadow 24 แถว ค่าโมเดลที่ถูกเลือกตรงกับ prediction_log และช่วงครอบ P50 ทุก horizon")

        app.log_shadow_predictions(PREDICTED_AT, X_now, latest_pm25, log_rows, PROVINCE)
        assert count_shadow() == 24, "เรียกซ้ำต้องไม่เพิ่มแถว"
        print("   เรียกซ้ำไม่เพิ่มแถว (ON CONFLICT DO NOTHING)")
        print(f"3. เวลาต่อรอบ {elapsed * 1000:.0f} ms (x20 จังหวัด ~{elapsed * 20:.1f} s ต่อรอบรายชั่วโมง)")
    finally:
        cleanup()
        print("ลบแถวปีหลอก 2100 แล้ว")


if __name__ == "__main__":
    main()
