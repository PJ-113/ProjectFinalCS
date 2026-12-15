"""ทดสอบคำเตือนฝุ่นสูงแบบรวม risk_alert_for() + risk_alert_text_th() + ข้อความ push (app.py, CHANGELOG 272)
ไม่แตะ DB ไม่เรียก API ภายนอก — รัน: python tests/manual/test_risk_alert.py
"""
import os
import sys
import importlib.util

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
APP_PATH = os.path.join(_ROOT, "app.py")
results = []


def check(name, cond):
    results.append(cond)
    print(f"[{'PASS' if cond else 'FAIL'}] {name}")


def load_app():
    os.chdir(_ROOT)
    spec = importlib.util.spec_from_file_location("app_under_test", APP_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main():
    app = load_app()
    t = lambda h: f"{(16 + h) % 24:02d}:00"  # เวลาสมมติ: horizon h -> 16+h นาฬิกา

    check("ไม่เสี่ยงทั้งตอนนี้และ 24 ชม. -> None", app.risk_alert_for(False, [], t) is None)

    a = app.risk_alert_for(True, [5, 6], t)
    check("เกินตอนนี้ แต่ชั่วโมงหน้าไม่เกิน -> now, until None", a["now"] and a["until_horizon"] is None)
    title, sub = app.risk_alert_text_th(a, "ทั่วไป")
    check("  ข้อความ: 'คาดว่าจะลดลงภายในชั่วโมงหน้า'", sub == "คาดว่าจะลดลงภายในชั่วโมงหน้า · หลังจากนั้นยังมีอีก 1 ช่วง")

    a = app.risk_alert_for(True, [1, 2, 3, 7, 8], t)
    check("เกินตอนนี้ + h1-3 ติดกัน -> until = 3 (ไม่นับช่วงหลังที่ขาดตอน)", a["until_horizon"] == 3 and a["until_display_time"] == "19:00")
    title, sub = app.risk_alert_text_th(a, "มีโรคประจำตัว")
    check("  หัวข้อ: 'ผู้มีโรคประจำตัว ควรระวังฝุ่นตอนนี้'", title == "ผู้มีโรคประจำตัว ควรระวังฝุ่นตอนนี้")
    check("  บรรทัดรอง: 'ไปจนถึงประมาณ 19:00 น.'", sub == "คาดว่าจะสูงแบบนี้ไปจนถึงประมาณ วันนี้ 19:00 น. · หลังจากนั้นยังมีอีก 1 ช่วง")

    a = app.risk_alert_for(False, [2, 3, 4, 10], t)
    check("ยังไม่เกิน จะเกิน h2 ถึง h4 -> start 2, until 4", (a["now"], a["start_horizon"], a["until_horizon"]) == (False, 2, 4))
    title, sub = app.risk_alert_text_th(a, "เด็ก-ผู้สูงอายุ")
    check("  หัวข้อ: 'เด็กและผู้สูงอายุ ควรระวังฝุ่นช่วง 18:00–20:00 น.'",
          title == "เด็กและผู้สูงอายุ ควรระวังฝุ่นช่วง วันนี้ 18:00–20:00 น.")
    check("  บรรทัดรอง: 'ฝุ่นจะสูงอยู่ประมาณ 3 ชั่วโมง' (ไม่มีคำว่า 'แบบนี้')", sub == "ฝุ่นจะสูงอยู่ประมาณ 3 ชั่วโมง · หลังจากนั้นยังมีอีก 1 ช่วง")

    # CHANGELOG 302: เกินแค่ชั่วโมงเดียว เดิมได้ "ตั้งแต่ 22:00 ... ไปจนถึง 22:00"
    a = app.risk_alert_for(False, [6], t)
    title, sub = app.risk_alert_text_th(a, "เด็ก-ผู้สูงอายุ")
    check("ยังไม่เกิน จะเกินแค่ h6 -> 'ช่วง 22:00 น.' / 'ประมาณ 1 ชั่วโมง'",
          title == "เด็กและผู้สูงอายุ ควรระวังฝุ่นช่วง วันนี้ 22:00 น."
          and sub == "ฝุ่นจะสูงอยู่ประมาณ 1 ชั่วโมง")

    a = app.risk_alert_for(False, list(range(20, 25)), t)
    title, sub = app.risk_alert_text_th(a, "ทั่วไป")
    check("ยังไม่เกิน จะเกิน h20 ถึง h24 -> 'ตั้งแต่ ... เป็นต้นไป' ไม่ใช่ 'ตลอด 24 ชม.'",
          title == "ทุกคน ควรระวังฝุ่นตั้งแต่ พรุ่งนี้ 12:00 น. เป็นต้นไป" and sub == "ฝุ่นจะสูงต่อเนื่องอย่างน้อย 5 ชั่วโมง")
    a = app.risk_alert_for(False, [24], t)
    check("ยังไม่เกิน จะเกินแค่ h24 -> ไม่บอกว่า 'ตลอด 24 ชม.'",
          "ตลอด" not in "".join(app.risk_alert_text_th(a, "ทั่วไป")))

    # CHANGELOG 303: ช่วงเสี่ยงอื่นหลังช่วงแรก (t: horizon h -> 16+h นาฬิกา ข้ามเที่ยงคืนที่ h=8)
    a = app.risk_alert_for(False, [4, 6, 7, 8, 9, 17], t)
    lp = a["later_periods"]
    check("later_periods: ไม่รวมช่วงแรก มี 2 ช่วง", len(lp) == 2)
    check("  ช่วง 22:00-01:00 เริ่มวันนี้ จบพรุ่งนี้",
          lp[0] == {"start_display_time": "22:00", "end_display_time": "01:00", "start_tomorrow": False, "end_tomorrow": True})
    check("  ช่วง 09:00 ชั่วโมงเดียว พรุ่งนี้",
          lp[1] == {"start_display_time": "09:00", "end_display_time": None, "start_tomorrow": True, "end_tomorrow": True})
    _, sub = app.risk_alert_text_th(a, "ทั่วไป")
    check("  push ต่อท้าย 'หลังจากนั้นยังมีอีก 2 ช่วง'", sub == "ฝุ่นจะสูงอยู่ประมาณ 1 ชั่วโมง · หลังจากนั้นยังมีอีก 2 ช่วง")
    a = app.risk_alert_for(True, [1, 2, 5], t)
    check("เกินตอนนี้ ถึง h2 แล้วมี h5 -> later 1 ช่วง",
          len(a["later_periods"]) == 1 and a["later_periods"][0]["start_display_time"] == "21:00")
    check("ช่วงเดียว -> later_periods ว่าง", app.risk_alert_for(False, [3, 4], t)["later_periods"] == [])

    # ช่วงแรกข้ามวัน: หัวข้อต้องบอก "พรุ่งนี้" (เดิมขึ้น "ช่วง 16:00 น." ตอน 22:00 ไม่รู้ว่าวันไหน)
    a = app.risk_alert_for(False, [10], t)  # 02:00 พรุ่งนี้
    check("ช่วงแรกชั่วโมงเดียวพรุ่งนี้ -> 'ช่วง พรุ่งนี้ 02:00 น.'",
          a["start_tomorrow"] and app.risk_alert_text_th(a, "มีโรคประจำตัว")[0] == "ผู้มีโรคประจำตัว ควรระวังฝุ่นช่วง พรุ่งนี้ 02:00 น.")
    a = app.risk_alert_for(False, [6, 7, 8, 9], t)  # 22:00-01:00
    check("ช่วงแรกข้ามเที่ยงคืน -> 'พรุ่งนี้' เฉพาะเวลาจบ",
          app.risk_alert_text_th(a, "ทั่วไป")[0] == "ทุกคน ควรระวังฝุ่นช่วง วันนี้ 22:00–พรุ่งนี้ 01:00 น.")
    a = app.risk_alert_for(False, [10, 11], t)  # 02:00-03:00 ทั้งช่วงพรุ่งนี้
    check("ทั้งช่วงอยู่พรุ่งนี้ -> 'พรุ่งนี้' แค่หน้าเวลาเริ่ม",
          app.risk_alert_text_th(a, "ทั่วไป")[0] == "ทุกคน ควรระวังฝุ่นช่วง พรุ่งนี้ 02:00–03:00 น.")
    a = app.risk_alert_for(False, [2, 3], t)
    check("ช่วงวันนี้ -> 'ช่วง วันนี้ 18:00–19:00 น.'", app.risk_alert_text_th(a, "ทั่วไป")[0] == "ทุกคน ควรระวังฝุ่นช่วง วันนี้ 18:00–19:00 น.")
    a = app.risk_alert_for(True, list(range(1, 11)), t)
    check("เกินตอนนี้ไปถึงพรุ่งนี้ -> 'ไปจนถึงประมาณ พรุ่งนี้ 02:00 น.'",
          app.risk_alert_text_th(a, "ทั่วไป")[1] == "คาดว่าจะสูงแบบนี้ไปจนถึงประมาณ พรุ่งนี้ 02:00 น.")

    a = app.risk_alert_for(True, list(range(1, 25)), t)
    check("เกินตลอด 24 ชม. -> through_window_end", a["through_window_end"])
    check("  ข้อความ: 'ตลอด 24 ชม. ข้างหน้า'", app.risk_alert_text_th(a, "ทั่วไป")[1] == "คาดว่าจะสูงแบบนี้ตลอด 24 ชม. ข้างหน้า")

    _, body = app._push_payload_for("threshold", "มีโรคประจำตัว", None, None, None, None, 30.0, None, None,
                                    app.risk_alert_for(True, [1, 2], t))
    check("push threshold ใช้ข้อความเดียวกับแบนเนอร์ (ไม่มีหมายเหตุ/เกณฑ์)",
          body == "ผู้มีโรคประจำตัว ควรระวังฝุ่นตอนนี้ — คาดว่าจะสูงแบบนี้ไปจนถึงประมาณ วันนี้ 18:00 น."
          and "เกณฑ์" not in body and "ต่ำกว่าความจริง" not in body)
    _, body = app._push_payload_for("threshold", "ทั่วไป", None, None, None, None, 40.0, None, None)
    check("push threshold ไม่ส่ง risk_alert (ผู้เรียกเก่า) -> ไม่พัง", body == "ทุกคน ควรระวังฝุ่น")
    _, body = app._push_payload_for("imminent", "ทั่วไป", None, 1, 38.2, "18:00", 30.0, None, None)
    check("push imminent ไม่ใช้คำว่า 'เกณฑ์'", "เกณฑ์" not in body and "18:00 น." in body)

    # CHANGELOG 275: push imminent ครั้งเดียวต่อช่วง และไม่ส่งถ้าฝุ่นเกินอยู่แล้ว
    iv = app._push_imminent_value
    check("ช่วงเสี่ยงยังไกล -> ไม่ส่ง imminent", iv(False, False) is None)
    check("อีก <= 2 ชม. จะเกิน -> imminent 'active'", iv(False, True) == "active")
    check("ค่าเดียวกันไม่ว่าจะอีก 2 หรือ 1 ชม. -> dedup ไม่ส่งซ้ำ", iv(False, True) == iv(False, True))
    check("เกินอยู่แล้วตอนนี้ -> ไม่ส่ง imminent (threshold ครอบคลุม)", iv(True, True) is None)

    # CHANGELOG 281: imminent ซ้ำกับ threshold ที่เพิ่งส่งครั้งแรกในรอบเดียวกัน
    ir = app._imminent_redundant
    check("threshold เพิ่งเริ่มรอบนี้ -> imminent ซ้ำ", ir(None, "active") is True)
    check("threshold ส่งไปตั้งแต่รอบก่อน -> imminent ไม่ซ้ำ (ส่งได้)", ir("active", "active") is False)
    check("ไม่มี threshold -> imminent ไม่ซ้ำ", ir(None, None) is False)

    print()
    print("ALL TESTS PASSED" if all(results) else f"SOME TESTS FAILED ({results.count(False)}/{len(results)})")
    sys.exit(0 if all(results) else 1)


if __name__ == "__main__":
    main()
