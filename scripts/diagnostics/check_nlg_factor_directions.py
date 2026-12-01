"""เช็คว่าคำอธิบายปัจจัยใน app.py:_FACTOR_NARRATIVE_TH ตรงกับทิศทางที่โมเดลเรียนรู้จริงไหม (CHANGELOG 306)

_FACTOR_NARRATIVE_TH แปลเครื่องหมาย SHAP ("up" = ดันค่าพยากรณ์ขึ้น) เป็นสภาพ เช่น ("humidity", "up") -> "อากาศแห้ง"
ประโยคนั้นจริงก็ต่อเมื่อ ตอน SHAP เป็นบวก ค่าของ feature ต่ำ (ต่ำกว่า median) ในกรณีส่วนใหญ่
สคริปต์นี้วัดสัดส่วนนั้นบนชุดทดสอบ ทุกโมเดล และหลาย horizon (ตารางใช้ทั้งสรุปวันนี้ h=12 และแผง SHAP รายชั่วโมง)

คอลัมน์ที่พิมพ์:
  P(high|up)   = ในแถวที่ SHAP > 0 สัดส่วนที่ค่า feature สูงกว่า median   (ใกล้ 1 = "up" แปลว่าค่าสูง)
  P(high|down) = ในแถวที่ SHAP < 0 สัดส่วนที่ค่า feature สูงกว่า median   (ใกล้ 0 = "down" แปลว่าค่าต่ำ)
  ถ้า P(high|up) ใกล้ 0 แปลว่า "up" คือค่าต่ำ ข้อความต้องเขียนกลับด้าน ถ้าอยู่กลางๆ (0.3-0.7) แปลว่าบอกทิศทางไม่ได้

ต้องรันใหม่หลัง retrain โมเดล แล้วแก้ _FACTOR_NARRATIVE_TH ให้ตรง
อ่านอย่างเดียว ไม่เขียนไฟล์ รัน: python scripts/diagnostics/check_nlg_factor_directions.py
(โหลดโมเดลผ่าน scripts/evaluation/shap_analysis.py ใช้ RAM ราว 1-2 GB และใช้เวลาหลายนาที)
"""
import importlib.util
import os
import sys

import numpy as np

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
HORIZONS = [1, 6, 12, 24]
SAMPLE_ROWS = 3000

sys.path.insert(0, os.path.join(_ROOT, "scripts", "evaluation"))
_spec = importlib.util.spec_from_file_location(
    "shap_analysis", os.path.join(_ROOT, "scripts", "evaluation", "shap_analysis.py")
)
sa = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sa)
import shap  # noqa: E402  (หลังโหลด shap_analysis ซึ่ง import shap อยู่แล้ว)


def main():
    test_df = sa._load_test_split().dropna(subset=sa.FEATURE_COLS)
    X = test_df[sa.FEATURE_COLS].sample(n=min(SAMPLE_ROWS, len(test_df)), random_state=0)
    print(f"rows: {len(X)}")
    medians = X.median()
    for model_name, pkg in sa.MODEL_PACKAGES.items():
        for h in HORIZONS:
            model = pkg["models"][h][sa.EXPLAIN_QUANTILE]
            sv = shap.TreeExplainer(model).shap_values(X)
            print(f"\n=== {model_name} h={h} ===")
            print(f"{'feature':32s} {'P(high|up)':>11s} {'P(high|down)':>13s}")
            for i, f in enumerate(sa.FEATURE_COLS):
                v = X[f].values
                s = sv[:, i]
                if np.std(v) == 0:
                    continue
                high = v > medians[f]
                p_up = high[s > 0].mean() if (s > 0).any() else float("nan")
                p_down = high[s < 0].mean() if (s < 0).any() else float("nan")
                print(f"{f:32s} {p_up:11.2f} {p_down:13.2f}")


if __name__ == "__main__":
    main()
