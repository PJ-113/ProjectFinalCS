"""
ส่ง Web Push ทดสอบไปยังเครื่องที่สมัครรับการแจ้งเตือนไว้แล้ว โดยไม่แตะ notification_log/prediction_log
และไม่แก้ push_dedup_state (การส่งจากสคริปต์นี้ไม่ทำให้ scheduler ข้ามการแจ้งเตือนจริงรอบถัดไป)

มี 2 แบบ
- current: ข้อความจากข้อมูลจริงรอบล่าสุดของจังหวัดที่เครื่องนั้นสมัครไว้ ตัดสินเงื่อนไขแบบเดียวกับ
  app.dispatch_push_for_province() (ดู push_events_for() ด้านล่าง) ต่างกันตรงที่ไม่ดูว่าเคยส่งไปแล้วหรือยัง
  จึงส่งทุกเงื่อนไขที่เข้าอยู่ตอนนี้ ถ้าไม่มีเงื่อนไขไหนเข้า จะไม่ส่งอะไร
- threshold | threshold_later | transition | imminent | trend | all: ข้อความจากค่าตัวอย่างสมมติ
  ไว้ดูหน้าตาแต่ละแบบแม้สถานการณ์จริงตอนนี้จะไม่เข้าเงื่อนไข ประกอบด้วย app._push_payload_for() ตัวเดียวกับ scheduler
  (ไม่มี "silence" เพราะระบบเตือนสถานีเงียบแค่ในแอป ไม่ส่ง push)

ก่อนรัน: ต้องสมัครรับการแจ้งเตือนก่อน 1 ครั้ง เปิดเว็บ (บน iPhone ต้องเพิ่มไปยังหน้าจอโฮมแล้วเปิดจากไอคอนนั้น
ไม่ใช่เปิดจาก Safari ตรงๆ) ไปหน้า /notifications กดปุ่ม "เปิด" แล้วอนุญาตการแจ้งเตือน

Usage:
    python scripts/tools/simulate_push_notification.py list
    python scripts/tools/simulate_push_notification.py <mode> [--province P] [--sub ID] [--dry-run]

    list            แสดงเครื่องที่สมัครไว้ (id, จังหวัด, กลุ่มเสี่ยง) ไว้เลือก --sub
    mode            current | threshold | threshold_later | transition | imminent | trend | all
    --province P    ส่งเฉพาะเครื่องที่สมัครจังหวัดนี้ (province_en เช่น khonkaen)
    --sub ID        ส่งเฉพาะเครื่องนี้ (id จากคำสั่ง list) แนะนำให้ใช้ เพราะถ้าไม่ใส่จะส่งทุกเครื่องที่ตรงเงื่อนไข
                    ซึ่งอาจมีเครื่องของคนอื่นด้วย
    --dry-run       แสดงข้อความที่จะส่งโดยไม่ส่งจริงและไม่บันทึก push_log
"""
import argparse
import importlib.util
import os

import pandas as pd

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
APP_PATH = os.path.join(_ROOT, "app.py")

EXAMPLE_CONDITIONS = ["threshold", "threshold_later", "transition", "imminent", "trend"]
MODES = ["current"] + EXAMPLE_CONDITIONS + ["all"]

# ค่าตัวอย่างสมมติ ไม่ใช่ข้อมูลจริง แค่ให้ _push_payload_for() ประกอบข้อความได้
_EXAMPLE_TRANSITION = {
    "from_level": "ปานกลาง", "to_level": "เริ่มมีผลกระทบต่อสุขภาพ",
    "from_pm25": 35.0, "to_pm25": 45.0, "direction": "worse", "levels_moved": 1,
}
_EXAMPLE_MIN_RISK_HORIZON = 2
_EXAMPLE_MIN_RISK_HORIZON_PM25 = 45.0
_EXAMPLE_MIN_RISK_HORIZON_DISPLAY_TIME = "15:00"
_EXAMPLE_LATEST_PM25 = 45.0
_EXAMPLE_TREND_PERIOD = "บ่าย"
# risk_alert_for() สองแบบ: เกินอยู่แล้วตอนนี้ และยังไม่เกินแต่จะเกินในอีกไม่กี่ชั่วโมง
_EXAMPLE_RISK_ALERT_NOW = {
    "now": True, "start_horizon": None, "start_display_time": None,
    "until_horizon": 7, "until_display_time": "22:00", "through_window_end": False,
}
_EXAMPLE_RISK_ALERT_LATER = {
    "now": False, "start_horizon": 5, "start_display_time": "18:00", "start_tomorrow": False,
    "until_horizon": 12, "until_display_time": "01:00", "until_tomorrow": True, "through_window_end": False,
}


def load_app():
    spec = importlib.util.spec_from_file_location("app_under_test", APP_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def example_payload(app, condition, risk_group):
    key = "threshold" if condition == "threshold_later" else condition
    risk_alert = _EXAMPLE_RISK_ALERT_LATER if condition == "threshold_later" else _EXAMPLE_RISK_ALERT_NOW
    trend_day = app.trend_day_info(pd.Timestamp.now(tz="UTC"), _EXAMPLE_TREND_PERIOD)
    return key, app._push_payload_for(
        key, risk_group, _EXAMPLE_TRANSITION,
        _EXAMPLE_MIN_RISK_HORIZON, _EXAMPLE_MIN_RISK_HORIZON_PM25, _EXAMPLE_MIN_RISK_HORIZON_DISPLAY_TIME,
        _EXAMPLE_LATEST_PM25, _EXAMPLE_TREND_PERIOD, 0, risk_alert, trend_day=trend_day,
    )


def risk_group_of(app, user_id):
    if user_id is not None:
        user = app.get_user_by_id(user_id)
        if user is not None:
            return user["risk_group"]
    return "ทั่วไป"


def fetch_subscriptions(app, province=None, sub_id=None):
    sql = "SELECT id, endpoint, p256dh, auth, user_id, province, created_at FROM push_subscriptions"
    where, params = [], []
    if province:
        where.append("province = %s")
        params.append(province)
    if sub_id is not None:
        where.append("id = %s")
        params.append(sub_id)
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY id"
    conn = app.get_db_connection()
    cur = conn.cursor()
    cur.execute(sql, params)
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return rows


def load_push_inputs(app, province):
    """แถว notification_log ล่าสุด (เรียงใหม่สุดก่อน) และค่าพยากรณ์ 24 ชม. ของรอบนั้น
    query เดียวกับใน app.dispatch_push_for_province()"""
    conn = app.get_db_connection()
    cur = conn.cursor()
    cur.execute(
        "SELECT recorded_at_utc, latest_pm25, trend_direction, trend_period FROM notification_log "
        "WHERE province = %s ORDER BY recorded_at_utc DESC LIMIT %s",
        (province, 1 + app.LEVEL_TRANSITION_DEBOUNCE_ROWS),
    )
    snapshots = cur.fetchall()
    horizon_rows = []
    if snapshots:
        cur.execute(
            "SELECT horizon, predicted_pm25, model_used FROM prediction_log "
            "WHERE predicted_at_utc = %s AND province = %s",
            (snapshots[0][0], province),
        )
        horizon_rows = cur.fetchall()
    cur.close()
    conn.close()
    return snapshots, horizon_rows


def push_events_for(app, snapshots, horizon_rows, risk_group):
    """เงื่อนไขที่เข้าอยู่ตอนนี้ของกลุ่มเสี่ยงหนึ่ง คืน [(key, title, body), ...]

    คัดลอกขั้นตอนตัดสินเงื่อนไขมาจาก app.dispatch_push_for_province() เรียกฟังก์ชันย่อยของ app ตัวเดียวกัน
    ถ้าแก้เงื่อนไขหรือข้อความแจ้งเตือนใน app.py ต้องแก้ตรงนี้ให้ตรงกันด้วย"""
    recorded_at_utc, latest_pm25, trend_direction, trend_period = snapshots[0]
    transition = app._level_transition_for(snapshots, 0)
    stale_hours, _data_stale = app._station_silence_for(recorded_at_utc)

    (risk_horizons, _fallback_horizons, risk_imminent, min_risk_horizon, min_risk_horizon_pm25,
     min_risk_horizon_display_time) = app._imminent_risk_for(horizon_rows, risk_group, recorded_at_utc)
    current_at_risk = app.is_current_at_risk(latest_pm25, risk_group)
    risk_alert = app.risk_alert_for(current_at_risk, risk_horizons,
                                    lambda h: app._horizon_display_time(recorded_at_utc, h))
    trend_value = trend_period if trend_direction == "down" else None
    events = {
        "threshold": "active" if (current_at_risk or bool(risk_horizons)) else None,
        "transition": transition,
        "imminent": app._push_imminent_value(current_at_risk, risk_imminent),
        # ช่วงที่ฝุ่นจะลดลงแต่ยังเกินเกณฑ์ของกลุ่มนี้ scheduler ไม่ส่ง "แนวโน้มฝุ่นดีขึ้น"
        "trend": None if app.trend_period_at_risk(recorded_at_utc, trend_period, risk_horizons) else trend_value,
        # "silence" เตือนแค่ในแอป ไม่ส่ง push
    }
    trend_day = app.trend_day_info(recorded_at_utc, trend_period)
    return [
        (key, *app._push_payload_for(
            key, risk_group, transition, min_risk_horizon, min_risk_horizon_pm25,
            min_risk_horizon_display_time, latest_pm25, trend_period, stale_hours, risk_alert,
            trend_day=trend_day,
        ))
        for key, value in events.items() if value is not None
    ]


def current_payloads(app, province, risk_group, cache):
    """เงื่อนไขที่เข้าอยู่ตอนนี้ของจังหวัด/กลุ่มเสี่ยงนี้ คืน (recorded_at_utc, [(key, title, body), ...])"""
    if province not in cache:
        cache[province] = load_push_inputs(app, province)
    snapshots, horizon_rows = cache[province]
    if not snapshots:
        return None, []
    return snapshots[0][0], push_events_for(app, snapshots, horizon_rows, risk_group)


def print_list(app):
    rows = fetch_subscriptions(app)
    if not rows:
        print("ยังไม่มีเครื่องที่สมัครรับการแจ้งเตือน")
        return
    print(f"{'id':>4}  {'จังหวัด':<16} {'กลุ่มเสี่ยง':<16} สมัครเมื่อ (UTC)")
    for sub_id, _endpoint, _p, _a, user_id, province, created_at in rows:
        print(f"{sub_id:>4}  {province:<16} {risk_group_of(app, user_id):<16} {str(created_at)[:16]}")


def main():
    parser = argparse.ArgumentParser(description="ส่ง Web Push ทดสอบ", usage=__doc__)
    parser.add_argument("mode", choices=MODES + ["list"])
    parser.add_argument("--province")
    parser.add_argument("--sub", type=int)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    app = load_app()

    if args.mode == "list":
        print_list(app)
        return

    if args.province is not None and args.province not in app.PROVINCES_BY_SLUG:
        print(f"ไม่รู้จักจังหวัด '{args.province}' ดู province_en ที่ถูกต้องได้จาก data/province_station_registry.json")
        raise SystemExit(1)

    subscriptions = fetch_subscriptions(app, args.province, args.sub)
    if not subscriptions:
        print("ไม่พบเครื่องที่ตรงเงื่อนไข ดูรายการด้วยคำสั่ง list หรือสมัครรับการแจ้งเตือนก่อน:")
        print("1. เปิดเว็บ (iPhone: ต้องเพิ่มไปยังหน้าจอโฮมก่อน แล้วเปิดจากไอคอนนั้น ไม่ใช่เปิดจาก Safari ตรงๆ)")
        print("2. ไปหน้า /notifications")
        print("3. กดปุ่ม 'เปิด' แล้วอนุญาตการแจ้งเตือนเมื่อเบราว์เซอร์ถาม")
        raise SystemExit(1)

    if args.sub is None and len(subscriptions) > 1 and not args.dry_run:
        print(f"หมายเหตุ: จะส่งไป {len(subscriptions)} เครื่อง ถ้าต้องการส่งเครื่องเดียวให้ใส่ --sub (ดู id ด้วยคำสั่ง list)\n")

    examples = EXAMPLE_CONDITIONS if args.mode == "all" else [args.mode]
    inputs_cache = {}
    sent = failed = 0

    for sub_id, endpoint, p256dh, auth, user_id, sub_province, _created in subscriptions:
        risk_group = risk_group_of(app, user_id)
        print(f"--- เครื่อง id {sub_id} (จังหวัด {sub_province}, กลุ่มเสี่ยง {risk_group}) ---")

        if args.mode == "current":
            recorded_at_utc, payloads = current_payloads(app, sub_province, risk_group, inputs_cache)
            if recorded_at_utc is None:
                print("  จังหวัดนี้ยังไม่มีข้อมูลการแจ้งเตือนใน notification_log")
                continue
            print(f"  ข้อมูลรอบ {recorded_at_utc} (UTC)")
            if not payloads:
                print("  ตอนนี้ไม่มีเงื่อนไขไหนเข้า scheduler จะไม่ส่งอะไร (ใช้โหมดตัวอย่างถ้าอยากดูหน้าตาข้อความ)")
                continue
        else:
            payloads = [(key, *payload) for key, payload in
                        (example_payload(app, c, risk_group) for c in examples)]

        for key, title, body in payloads:
            if args.dry_run:
                print(f"  [{key}] (dry-run ไม่ได้ส่ง)")
            else:
                send_info = {}
                ok = app.send_push(endpoint, p256dh, auth, title, body, key,
                                   url=app.push_click_url(sub_province), info=send_info)
                # source="simulate" แยกจาก "scheduler" ในสถิติของ push_log
                app.log_push("simulate", sub_province, key, title, body, ok, subscription_id=sub_id,
                             user_id=user_id, risk_group=risk_group,
                             status_code=send_info.get("status_code"), error_type=send_info.get("error_type"))
                sent += ok
                failed += not ok
                print(f"  [{key}] {'ส่งสำเร็จ' if ok else 'ส่งไม่สำเร็จ (เครื่องนี้อาจยกเลิกการสมัครไปแล้ว)'}")
            print(f"    title: {title}")
            print(f"    body:  {body}")

    if args.dry_run:
        return
    print(f"\nส่งสำเร็จ {sent} ไม่สำเร็จ {failed}")
    if sent:
        print("ถ้ามือถือไม่ขึ้นแจ้งเตือน ตรวจ: (1) iPhone ต้องเปิดจากไอคอนบนหน้าจอโฮม ไม่ใช่ Safari "
              "(2) การแจ้งเตือนไม่ได้ถูกปิดไว้ในการตั้งค่าของเครื่อง")


if __name__ == "__main__":
    main()
