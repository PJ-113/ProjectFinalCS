"""
ประเมินต้นทุนสรุปวันนี้ (daily NLG): Gemini API เทียบกับ Local LLM (ส่วนหนึ่งของ CHANGELOG 338)

ตัวเลขที่ใช้ (วัดหรือค้นมาเมื่อ 10 ธ.ค. 2026):
- token ต่อครั้ง: วัดด้วย Gemini count_tokens บน prompt จริง 20 ชุด (system + user) และข้อความตอบ 20 ข้อความ
  input เฉลี่ย 877, output เฉลี่ย 86.5 (ไม่รวม thinking token ถ้าโมเดลมี ซึ่งจะทำให้ต้นทุนจริงสูงกว่านี้)
- ราคา Gemini paid tier ต่อ 1M token (ประกาศของ Google มี.ค. 2026 และเว็บรวมราคา ยังไม่ได้เทียบกับหน้าราคาทางการตรงๆ):
  3.1 Flash-Lite (โมเดลหลัก) $0.25 / $1.50, 3.5 Flash-Lite (โมเดลสำรอง) $0.30 / $2.50
- พลังงาน local ต่อข้อความ: models/local_llm_hw_usage_summary_20261210_162656.csv (กำลังไฟการ์ดจอเฉลี่ย x เวลา)
  คูณ SYSTEM_POWER_FACTOR เผื่อ CPU/RAM/จอ เพราะวัดได้แค่การ์ดจอ
- ค่าไฟ / อัตราแลกเปลี่ยน เป็นค่าสมมติ (ระบุไว้ในผล)

สถานการณ์:
- current: ระบบจริงตอนนี้ (~20 ครั้ง/วัน: กลุ่มทั่วไป 20 จังหวัด กลุ่มอื่นสร้างเมื่อมีคนเปิด)
- design_max: เพดานของการออกแบบปัจจุบัน (20 จังหวัด x 3 กลุ่มเสี่ยง = 60 ครั้ง/วัน) ไม่ขึ้นกับจำนวนผู้ใช้
- per_user_*: ถ้าเปลี่ยนเป็นสร้างข้อความเฉพาะบุคคลวันละครั้งต่อผู้ใช้ (ไม่ใช่การออกแบบตอนนี้ ใช้ดูว่าเมื่อไรค่า API จะมีนัย)
"""
import os
import sys

sys.stdout.reconfigure(encoding="utf-8")

import pandas as pd

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MODELS_DIR = os.path.join(_ROOT, "models")
HW_SUMMARY = os.path.join(MODELS_DIR, "local_llm_hw_usage_summary_20261210_162656.csv")

INPUT_TOKENS = 877.05
OUTPUT_TOKENS = 86.5
REGEN_RATE = 0.02  # ส่วนที่ต้องขอข้อความใหม่ (ไม่ผ่านตัวตรวจครั้งแรก) จากการทดลอง ~0-2%
PRICES = {  # USD ต่อ 1M token (input, output)
    "gemini-3.1-flash-lite": (0.25, 1.50),
    "gemini-3.5-flash-lite": (0.30, 2.50),
}
USD_THB = 34.0  # สมมติ
ELECTRICITY_THB_PER_KWH = 4.2  # สมมติ (อัตราบ้านอยู่อาศัยโดยประมาณ)
SYSTEM_POWER_FACTOR = 1.5  # วัดได้แค่การ์ดจอ เผื่อส่วนอื่นของเครื่อง
DAYS_PER_MONTH = 30
SCENARIOS = {"current": 20, "design_max": 60, "per_user_1k": 1_000, "per_user_10k": 10_000}


def main():
    hw = pd.read_csv(HW_SUMMARY, encoding="utf-8-sig").set_index("candidate")
    rows = []
    for scen, per_day in SCENARIOS.items():
        calls_month = per_day * DAYS_PER_MONTH * (1 + REGEN_RATE)
        for model, (p_in, p_out) in PRICES.items():
            usd = calls_month * (INPUT_TOKENS * p_in + OUTPUT_TOKENS * p_out) / 1e6
            rows.append({"scenario": scen, "calls_per_day": per_day, "option": model, "kind": "api",
                         "usd_per_month": round(usd, 3), "thb_per_month": round(usd * USD_THB, 2)})
        for cand in hw.index:
            kwh = calls_month * hw.loc[cand, "energy_wh_per_msg"] * SYSTEM_POWER_FACTOR / 1000
            thb = kwh * ELECTRICITY_THB_PER_KWH
            # local สร้างได้ทีละข้อความ: ใช้เวลา GPU กี่นาทีต่อวัน
            gpu_min_day = per_day * (1 + REGEN_RATE) * hw.loc[cand, "latency_p50_s"] / 60
            rows.append({"scenario": scen, "calls_per_day": per_day, "option": cand, "kind": "local_marginal_energy",
                         "usd_per_month": round(thb / USD_THB, 3), "thb_per_month": round(thb, 2),
                         "kwh_per_month": round(kwh, 3), "gpu_minutes_per_day": round(gpu_min_day, 1)})
    df = pd.DataFrame(rows)
    ts = pd.Timestamp.now().strftime("%Y%m%d_%H%M%S")
    out = os.path.join(MODELS_DIR, f"llm_cost_estimate_{ts}.csv")
    df.to_csv(out, index=False, encoding="utf-8-sig")
    pd.set_option("display.width", 200)
    print(df.to_string(index=False))
    print(f"\nสมมติ: {USD_THB} บาท/USD, ค่าไฟ {ELECTRICITY_THB_PER_KWH} บาท/kWh, เผื่อพลังงานทั้งเครื่อง x{SYSTEM_POWER_FACTOR}")
    print(f"-> {out}")


if __name__ == "__main__":
    main()
