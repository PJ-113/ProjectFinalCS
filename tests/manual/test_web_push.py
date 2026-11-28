"""
ทดสอบ dispatch_push_for_province() (Web Push Phase 3) — ไม่ส่ง push จริง (monkeypatch app.send_push เป็น
stub ที่แค่บันทึกว่าถูกเรียกด้วย args อะไร คืน True เสมอ) เพื่อตรวจ logic การตัดสินใจ/dedup ล้วนๆ โดยไม่ต้อง
พึ่ง VAPID key จริง/เครือข่ายจริง

เขียนแถวทดสอบลง notification_log/prediction_log/push_subscriptions จริงด้วย marker ปี 2100 (province ปลอม
ที่ไม่ชนกับ 20 จังหวัดจริง) แล้วลบทิ้งทั้งก่อน/หลังใน finally — ตาม convention เดียวกับ
tests/manual/test_notification_history.py

ครอบคลุม:
- เงื่อนไข "threshold" (เกินเพดาน) ยิง push ครั้งแรกที่เข้าเกณฑ์ แล้วไม่ยิงซ้ำอีกตราบใดที่ยังเกินอยู่ต่อเนื่อง
  (dedup sentinel "active" ไม่ใช่ค่า pm25 ดิบที่แกว่งได้)
- เงื่อนไข "transition" ยิง 1 ครั้งตอนเปลี่ยนระดับจริง แล้วเคลียร์ตัวเองในรอบถัดไป (ไม่ค้าง)
- เงื่อนไข "silence" ใช้ now_utc override ทดสอบได้ (เลี่ยงปัญหา marker ปี 2100 อยู่ในอนาคตเทียบเวลาจริง)
- subscription ของผู้ใช้ risk_group ต่างกัน (ผ่าน user_id) เห็นเงื่อนไข "threshold"/"imminent" ต่างกันได้
  ตามที่ risk_group ของตัวเอง ไม่ใช่ตามจังหวัด
- push_dedup_state ถูกเขียนกลับ DB จริงถูกต้องหลัง dispatch แต่ละรอบ
"""
import importlib.util
import os

import pandas as pd

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
APP_PATH = os.path.join(_ROOT, "app.py")
_TEST_MARKER = "2100-"
_TEST_PROVINCE = "pytest_fake_province"  # ไม่ใช่จังหวัดจริง กันชนกับข้อมูล/scheduler จริง


def load_app():
    spec = importlib.util.spec_from_file_location("app_under_test", APP_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FakeSendPush:
    """stub แทน app.send_push — บันทึกทุกครั้งที่ถูกเรียก ไม่แตะเครือข่ายจริง ค่าเริ่มต้นจำลองส่งสำเร็จ
    ตั้ง ok=False / status_code=... เพื่อจำลองส่งล้มเหลว (เติม info แบบเดียวกับ send_push ตัวจริง, CHANGELOG 282)"""
    def __init__(self, ok=True, status_code=None, error_type=None):
        self.calls = []
        self.ok = ok
        self.status_code = status_code
        self.error_type = error_type

    def __call__(self, endpoint, p256dh, auth, title, body, tag, url="/notifications", info=None):
        self.calls.append({"endpoint": endpoint, "title": title, "body": body, "tag": tag, "url": url})
        if info is not None:
            info["status_code"] = self.status_code
            info["error_type"] = self.error_type
        return self.ok


def clear_test_rows(app):
    conn = app.get_db_connection()
    cur = conn.cursor()
    cur.execute("DELETE FROM prediction_log WHERE predicted_at_utc LIKE %s", (f"{_TEST_MARKER}%",))
    cur.execute("DELETE FROM notification_log WHERE province = %s", (_TEST_PROVINCE,))
    cur.execute("DELETE FROM push_subscriptions WHERE province = %s", (_TEST_PROVINCE,))
    cur.execute("DELETE FROM push_log WHERE province = %s", (_TEST_PROVINCE,))
    cur.execute("DELETE FROM users WHERE email LIKE %s", (f"{_TEST_MARKER}%",))
    conn.commit()
    cur.close()
    conn.close()


def insert_snapshot(app, recorded_at_utc, latest_pm25, horizon_rows=None, trend_direction=None, trend_period=None):
    conn = app.get_db_connection()
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO notification_log (recorded_at_utc, latest_pm25, province, trend_direction, trend_period) "
        "VALUES (%s, %s, %s, %s, %s)",
        (recorded_at_utc, latest_pm25, _TEST_PROVINCE, trend_direction, trend_period),
    )
    if horizon_rows:
        target = pd.Timestamp(recorded_at_utc) + pd.Timedelta(hours=1)
        cur.executemany(
            """INSERT INTO prediction_log
               (predicted_at_utc, target_time_utc, horizon, predicted_pm25, model_used, source, province)
               VALUES (%s, %s, %s, %s, %s, 'live', %s)""",
            [(recorded_at_utc, target.isoformat(), h, pred, model, _TEST_PROVINCE) for h, pred, model in horizon_rows],
        )
    conn.commit()
    cur.close()
    conn.close()


def insert_subscription(app, endpoint, user_id=None):
    conn = app.get_db_connection()
    cur = conn.cursor()
    cur.execute(
        """INSERT INTO push_subscriptions (endpoint, p256dh, auth, user_id, province, created_at, push_dedup_state)
           VALUES (%s, 'fake_p256dh', 'fake_auth', %s, %s, %s, '{}'::jsonb)
           ON CONFLICT (endpoint) DO UPDATE SET push_dedup_state = '{}'::jsonb""",
        (endpoint, user_id, _TEST_PROVINCE, pd.Timestamp.now(tz="UTC").isoformat()),
    )
    conn.commit()
    cur.close()
    conn.close()


def get_dedup_state(app, endpoint):
    conn = app.get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT push_dedup_state FROM push_subscriptions WHERE endpoint = %s", (endpoint,))
    row = cur.fetchone()
    cur.close()
    conn.close()
    return row[0] if row else None


def check(label, condition):
    status = "PASS" if condition else "FAIL"
    print(f"[{status}] {label}")
    return condition


def tag_count(fake_send, tag):
    return sum(1 for c in fake_send.calls if c["tag"] == tag)


def test_threshold_dedup(app):
    """เข้าเกณฑ์เกินเพดานต่อเนื่อง 3 ชม. ติดกัน — ต้อง push 'threshold' แค่ครั้งแรก ไม่ยิงซ้ำ
    (เช็คด้วย tag_count ไม่ใช่ len(calls) ดิบ เพราะค่า PM2.5 ที่ขยับข้ามเพดาน 37.5 มักข้าม pm25_status band
    ไปด้วยพร้อมกัน ทำให้ 'transition' อาจ push ร่วมด้วยถูกต้องตามจริง ไม่ใช่บั๊ก)"""
    all_ok = True
    clear_test_rows(app)
    fake_send = FakeSendPush()
    app.send_push = fake_send
    try:
        endpoint = "https://test.invalid/threshold-sub"
        insert_subscription(app, endpoint)

        base = app.effective_threshold_for("ทั่วไป")
        risky_pm25 = base + 10.0

        # ชม.ที่ 1: เพิ่งเริ่มเกินเพดาน — ควร push
        insert_snapshot(app, f"{_TEST_MARKER}03-01T00:00:00+00:00", risky_pm25)
        app.dispatch_push_for_province(_TEST_PROVINCE)
        all_ok &= check("ชม.ที่ 1 (เริ่มเกินเพดาน): push 'threshold' 1 ครั้ง", tag_count(fake_send, "threshold") == 1)
        state = get_dedup_state(app, endpoint)
        all_ok &= check("ชม.ที่ 1: dedup_state['threshold'] == 'active'", state.get("threshold") == "active")

        # ชม.ที่ 2: ยังเกินเพดานต่อเนื่อง (ค่าขยับนิดเดียว ไม่ข้าม pm25_status band) — ต้องไม่ push ซ้ำ
        insert_snapshot(app, f"{_TEST_MARKER}03-01T01:00:00+00:00", risky_pm25 + 0.3)
        app.dispatch_push_for_province(_TEST_PROVINCE)
        all_ok &= check("ชม.ที่ 2 (ยังเกินต่อเนื่อง): ไม่ push 'threshold' ซ้ำ", tag_count(fake_send, "threshold") == 1)

        # ชม.ที่ 3: กลับมาปกติแล้ว — เคลียร์ state ไม่ push 'threshold' เพิ่ม (จะมี 'transition' ร่วมด้วยได้
        # เพราะข้าม pm25_status band จริง — ไม่เช็คตรงนี้ เป็นพฤติกรรมถูกต้องคนละเงื่อนไข)
        insert_snapshot(app, f"{_TEST_MARKER}03-01T02:00:00+00:00", 10.0)
        app.dispatch_push_for_province(_TEST_PROVINCE)
        all_ok &= check("ชม.ที่ 3 (กลับปกติ): ไม่ push 'threshold' เพิ่ม", tag_count(fake_send, "threshold") == 1)
        state = get_dedup_state(app, endpoint)
        all_ok &= check("ชม.ที่ 3: dedup_state['threshold'] กลับเป็น None", state.get("threshold") is None)

        # ชม.ที่ 4: เกินเพดานอีกรอบ (เหตุการณ์ใหม่) — ต้อง push 'threshold' อีกครั้ง
        insert_snapshot(app, f"{_TEST_MARKER}03-01T03:00:00+00:00", risky_pm25)
        app.dispatch_push_for_province(_TEST_PROVINCE)
        all_ok &= check("ชม.ที่ 4 (เกินเพดานรอบใหม่): push 'threshold' อีกครั้ง (รวม 2 ครั้ง)", tag_count(fake_send, "threshold") == 2)
    finally:
        clear_test_rows(app)
    return all_ok


def test_transition_fires_once(app):
    """ระดับเปลี่ยนสถานะ — push แค่ชั่วโมงที่เปลี่ยนจริง แล้วเคลียร์ตัวเองชั่วโมงถัดไป"""
    all_ok = True
    clear_test_rows(app)
    fake_send = FakeSendPush()
    app.send_push = fake_send
    try:
        endpoint = "https://test.invalid/transition-sub"
        insert_subscription(app, endpoint)

        insert_snapshot(app, f"{_TEST_MARKER}04-01T00:00:00+00:00", 10.0)  # ดีมาก
        app.dispatch_push_for_province(_TEST_PROVINCE)
        all_ok &= check("ชม.ที่ 1 (แถวแรก ไม่มีแถวก่อนหน้าเทียบ): ไม่ push", len(fake_send.calls) == 0)

        insert_snapshot(app, f"{_TEST_MARKER}04-01T01:00:00+00:00", 20.0)  # ดี — ระดับเปลี่ยนจริง
        app.dispatch_push_for_province(_TEST_PROVINCE)
        all_ok &= check("ชม.ที่ 2 (ระดับเปลี่ยนจริง): push 1 ครั้ง", len(fake_send.calls) == 1)
        all_ok &= check("ชม.ที่ 2: tag เป็น 'transition'", fake_send.calls[-1]["tag"] == "transition" if fake_send.calls else False)

        insert_snapshot(app, f"{_TEST_MARKER}04-01T02:00:00+00:00", 20.5)  # ระดับเดิม (ดี) ไม่เปลี่ยน
        app.dispatch_push_for_province(_TEST_PROVINCE)
        all_ok &= check("ชม.ที่ 3 (ระดับเดิม): ไม่ push เพิ่ม (ยังคง 1 ครั้ง)", len(fake_send.calls) == 1)
    finally:
        clear_test_rows(app)
    return all_ok


def test_silence_with_now_utc_override(app):
    """สถานีเงียบ — ใช้ now_utc override เลี่ยงปัญหา marker ปี 2100 อยู่ในอนาคตเทียบเวลาจริง"""
    all_ok = True
    clear_test_rows(app)
    fake_send = FakeSendPush()
    app.send_push = fake_send
    try:
        endpoint = "https://test.invalid/silence-sub"
        insert_subscription(app, endpoint)

        recorded_at = f"{_TEST_MARKER}05-01T00:00:00+00:00"
        insert_snapshot(app, recorded_at, 10.0)

        fresh_now = pd.Timestamp(f"{_TEST_MARKER}05-01T01:00:00+00:00")  # ห่าง 1 ชม. — ไม่เงียบ
        app.dispatch_push_for_province(_TEST_PROVINCE, now_utc=fresh_now)
        all_ok &= check("เพิ่งมีข้อมูล 1 ชม.ก่อน: ไม่ push silence", len(fake_send.calls) == 0)

        # CHANGELOG 277: สถานีเงียบเตือนแค่ในแอป ไม่ส่ง Web Push แล้ว
        stale_now = pd.Timestamp(f"{_TEST_MARKER}05-01T09:00:00+00:00")  # ห่าง 9 ชม. > TARGET_STALE_HOURS
        app.dispatch_push_for_province(_TEST_PROVINCE, now_utc=stale_now)
        all_ok &= check("ห่าง 9 ชม. (เกิน TARGET_STALE_HOURS): ไม่ push silence (เตือนแค่ในแอป)",
                        len(fake_send.calls) == 0)
    finally:
        clear_test_rows(app)
    return all_ok


def test_risk_group_per_subscription(app):
    """2 subscription คนละ risk_group ในจังหวัดเดียวกัน — ต้องเห็นเงื่อนไข threshold ต่างกันตาม risk_group
    ของตัวเอง ไม่ใช่ตามจังหวัดร่วม"""
    all_ok = True
    clear_test_rows(app)
    fake_send = FakeSendPush()
    app.send_push = fake_send
    try:
        user_id = app.create_user(
            f"{_TEST_MARKER}vulnerable@test.invalid", "x", "เด็ก-ผู้สูงอายุ", 70, None,
        )
        endpoint_general = "https://test.invalid/general-sub"
        endpoint_vulnerable = "https://test.invalid/vulnerable-sub"
        insert_subscription(app, endpoint_general, user_id=None)  # guest = ทั่วไป
        insert_subscription(app, endpoint_vulnerable, user_id=user_id)

        base_general = app.effective_threshold_for("ทั่วไป")
        base_vulnerable = app.effective_threshold_for("เด็ก-ผู้สูงอายุ")
        # ค่าอยู่ระหว่างสองเกณฑ์ — เกินของกลุ่มเปราะบางเท่านั้น ไม่เกินของทั่วไป
        borderline_pm25 = (base_general + base_vulnerable) / 2
        assert base_vulnerable < borderline_pm25 < base_general, "สมมติฐานค่าชายขอบผิด ปรับ offset ในการทดสอบ"

        insert_snapshot(app, f"{_TEST_MARKER}06-01T00:00:00+00:00", borderline_pm25)
        app.dispatch_push_for_province(_TEST_PROVINCE)

        tags_by_endpoint = {}
        for call in fake_send.calls:
            tags_by_endpoint.setdefault(call["endpoint"], []).append(call["tag"])

        all_ok &= check(
            "guest (ทั่วไป) ไม่ push (ยังไม่เกินเกณฑ์ตัวเอง)",
            "threshold" not in tags_by_endpoint.get(endpoint_general, []),
        )
        all_ok &= check(
            "ผู้ใช้กลุ่มเปราะบาง push threshold (เกินเกณฑ์ตัวเองแล้ว)",
            "threshold" in tags_by_endpoint.get(endpoint_vulnerable, []),
        )
    finally:
        clear_test_rows(app)
    return all_ok


def _future_rows(app, risky_horizons, risky_pm25):
    """horizon 1-24: ชั่วโมงใน risky_horizons ได้ค่าเกินเกณฑ์ ที่เหลือค่าต่ำ"""
    return [(h, risky_pm25 if h in risky_horizons else 5.0, app.MODEL_LGB) for h in range(1, 25)]


def test_imminent_not_duplicated_with_threshold(app):
    """CHANGELOG 281: รอบแรกที่เจอช่วงเสี่ยงซึ่งอยู่ภายใน 2 ชม. พอดี — ส่งแค่ threshold (ข้อความบอกเวลาเริ่มอยู่แล้ว)
    ไม่ส่ง imminent ซ้ำในรอบเดียวกัน และชั่วโมงถัดไปก็ไม่ส่ง imminent ตามมา"""
    all_ok = True
    clear_test_rows(app)
    fake_send = FakeSendPush()
    app.send_push = fake_send
    try:
        endpoint = "https://test.invalid/imminent-dup-sub"
        insert_subscription(app, endpoint)
        risky = app.effective_threshold_for("ทั่วไป") + 10.0

        insert_snapshot(app, f"{_TEST_MARKER}07-01T00:00:00+00:00", 10.0, _future_rows(app, {2, 3, 4}, risky))
        app.dispatch_push_for_province(_TEST_PROVINCE)
        all_ok &= check("รอบแรก (เสี่ยงในอีก 2 ชม.): push threshold 1 ครั้ง", tag_count(fake_send, "threshold") == 1)
        all_ok &= check("รอบแรก: ไม่ push imminent ซ้ำ", tag_count(fake_send, "imminent") == 0)
        state = get_dedup_state(app, endpoint)
        all_ok &= check("รอบแรก: จด imminent = 'active' ไว้ (กันส่งชั่วโมงหน้า)", state.get("imminent") == "active")

        insert_snapshot(app, f"{_TEST_MARKER}07-01T01:00:00+00:00", 10.0, _future_rows(app, {1, 2, 3}, risky))
        app.dispatch_push_for_province(_TEST_PROVINCE)
        all_ok &= check("ชั่วโมงถัดไป (เหลืออีก 1 ชม.): ยังไม่ push imminent", tag_count(fake_send, "imminent") == 0)
        all_ok &= check("ชั่วโมงถัดไป: ไม่ push threshold ซ้ำ", tag_count(fake_send, "threshold") == 1)
    finally:
        clear_test_rows(app)
    return all_ok


def test_imminent_after_early_threshold(app):
    """เตือนล่วงหน้าไว้นานแล้ว (ช่วงเสี่ยงอีก 10 ชม.) — พอใกล้ถึง (อีก 2 ชม.) ต้อง push imminent ได้ตามเดิม"""
    all_ok = True
    clear_test_rows(app)
    fake_send = FakeSendPush()
    app.send_push = fake_send
    try:
        endpoint = "https://test.invalid/imminent-late-sub"
        insert_subscription(app, endpoint)
        risky = app.effective_threshold_for("ทั่วไป") + 10.0

        insert_snapshot(app, f"{_TEST_MARKER}08-01T00:00:00+00:00", 10.0, _future_rows(app, {10, 11}, risky))
        app.dispatch_push_for_province(_TEST_PROVINCE)
        all_ok &= check("เสี่ยงในอีก 10 ชม.: push threshold", tag_count(fake_send, "threshold") == 1)
        all_ok &= check("เสี่ยงในอีก 10 ชม.: ยังไม่ push imminent", tag_count(fake_send, "imminent") == 0)

        insert_snapshot(app, f"{_TEST_MARKER}08-01T08:00:00+00:00", 10.2, _future_rows(app, {2, 3}, risky))
        app.dispatch_push_for_province(_TEST_PROVINCE)
        all_ok &= check("ใกล้ถึง (อีก 2 ชม.): push imminent 1 ครั้ง", tag_count(fake_send, "imminent") == 1)
        all_ok &= check("ใกล้ถึง: ไม่ push threshold ซ้ำ", tag_count(fake_send, "threshold") == 1)
    finally:
        clear_test_rows(app)
    return all_ok


def _subscription_user_id(app, endpoint):
    conn = app.get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT user_id FROM push_subscriptions WHERE endpoint = %s", (endpoint,))
    row = cur.fetchone()
    cur.close()
    conn.close()
    return row[0] if row else "missing"


def test_link_user_follows_login_state(app):
    """CHANGELOG 281: /api/push/link-user ผูก subscription กับผู้ใช้ที่ล็อกอินอยู่ตอนนี้ และกลับเป็น guest หลัง logout"""
    all_ok = True
    clear_test_rows(app)
    try:
        user_id = app.create_user(f"{_TEST_MARKER}link@test.invalid", "x", "มีโรคประจำตัว", 40, None)
        endpoint = "https://test.invalid/link-sub"
        insert_subscription(app, endpoint, user_id=None)  # เปิด push ตอนยังเป็น guest
        client = app.app.test_client()

        with client.session_transaction() as sess:
            sess["user_id"] = user_id  # จำลองว่าล็อกอินแล้ว
        res = client.post("/api/push/link-user", json={"endpoint": endpoint})
        all_ok &= check("ล็อกอินแล้ว: 200 + updated 1", res.status_code == 200 and res.get_json().get("updated") == 1)
        all_ok &= check("ล็อกอินแล้ว: subscription ผูกกับผู้ใช้", _subscription_user_id(app, endpoint) == user_id)

        res = client.post("/api/push/link-user", json={"endpoint": endpoint})
        all_ok &= check("เรียกซ้ำ (ผู้ใช้เดิม): ไม่เขียนซ้ำ updated 0", res.get_json().get("updated") == 0)

        with client.session_transaction() as sess:
            sess.clear()  # จำลอง logout
        client.post("/api/push/link-user", json={"endpoint": endpoint})
        all_ok &= check("logout แล้ว: subscription กลับเป็น guest (null)", _subscription_user_id(app, endpoint) is None)

        res = client.post("/api/push/link-user", json={})
        all_ok &= check("ไม่มี endpoint: 400", res.status_code == 400)
    finally:
        clear_test_rows(app)
    return all_ok


# ----- push_log (CHANGELOG 282) -----

_ORIGINAL = {}  # send_push/webpush/_insert_push_log ตัวจริง — main() เก็บไว้ก่อนเทสใดๆ ทับ


def push_log_rows(app):
    conn = app.get_db_connection()
    cur = conn.cursor()
    cur.execute(
        "SELECT source, province, subscription_id, user_id, risk_group, condition, dedup_value, title, body, "
        "recorded_at_utc, success, status_code, error_type FROM push_log WHERE province = %s ORDER BY id",
        (_TEST_PROVINCE,),
    )
    cols = [d[0] for d in cur.description]
    rows = [dict(zip(cols, r)) for r in cur.fetchall()]
    cur.close()
    conn.close()
    return rows


def _subscription_id(app, endpoint):
    conn = app.get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT id FROM push_subscriptions WHERE endpoint = %s", (endpoint,))
    row = cur.fetchone()
    cur.close()
    conn.close()
    return row[0] if row else None


def test_push_log_success_and_dedup(app):
    """ส่งสำเร็จ -> 1 แถวข้อมูลครบ; ชั่วโมงถัดไปที่ dedup ทำให้ไม่ส่ง -> ไม่มีแถวเพิ่ม"""
    all_ok = True
    clear_test_rows(app)
    app.send_push = FakeSendPush()
    try:
        user_id = app.create_user(f"{_TEST_MARKER}log@test.invalid", "x", "มีโรคประจำตัว", 50, None)
        endpoint = "https://test.invalid/log-ok-sub"
        insert_subscription(app, endpoint, user_id=user_id)
        sub_id = _subscription_id(app, endpoint)
        # 27.5 + 5 = 32.5 -> 32.7 อยู่ในระดับเดียวกัน (ถ้าใช้ +10 = 37.5 -> 37.7 จะข้ามเส้นระดับ ได้ transition จริงด้วย)
        risky = app.effective_threshold_for("มีโรคประจำตัว") + 5.0
        recorded = f"{_TEST_MARKER}09-01T00:00:00+00:00"

        insert_snapshot(app, recorded, risky)
        app.dispatch_push_for_province(_TEST_PROVINCE)
        rows = [r for r in push_log_rows(app) if r["condition"] == "threshold"]
        all_ok &= check("ส่ง threshold สำเร็จ: มี 1 แถวใน push_log", len(rows) == 1)
        if rows:
            r = rows[0]
            all_ok &= check("แถว: source='scheduler', success=True", r["source"] == "scheduler" and r["success"] is True)
            all_ok &= check("แถว: subscription_id/user_id/risk_group ตรง",
                            (r["subscription_id"], r["user_id"], r["risk_group"]) == (sub_id, user_id, "มีโรคประจำตัว"))
            all_ok &= check("แถว: dedup_value='active', recorded_at_utc ตรงกับ snapshot",
                            r["dedup_value"] == "active" and r["recorded_at_utc"] == recorded)
            all_ok &= check("แถว: title/body ตรงกับที่ส่งจริง",
                            r["title"] == app.send_push.calls[0]["title"] and r["body"] == app.send_push.calls[0]["body"])
            all_ok &= check("แถว: status_code/error_type ว่างเมื่อสำเร็จ", r["status_code"] is None and r["error_type"] is None)
        n_before = len(push_log_rows(app))
        n_calls_before = len(app.send_push.calls)

        insert_snapshot(app, f"{_TEST_MARKER}09-01T01:00:00+00:00", risky + 0.2)
        app.dispatch_push_for_province(_TEST_PROVINCE)
        all_ok &= check("ชั่วโมงถัดไป (dedup ไม่ส่ง): ไม่มีแถวเพิ่ม",
                        len(app.send_push.calls) == n_calls_before and len(push_log_rows(app)) == n_before)
    finally:
        clear_test_rows(app)
    return all_ok


def test_push_log_failure_then_retry(app):
    """ส่งล้มเหลว (500) -> แถว success=False + dedup ไม่จด; รอบหน้าส่งสำเร็จ -> แถวที่ 2 success=True"""
    all_ok = True
    clear_test_rows(app)
    app.send_push = FakeSendPush(ok=False, status_code=500, error_type="WebPushException")
    try:
        endpoint = "https://test.invalid/log-fail-sub"
        insert_subscription(app, endpoint)
        risky = app.effective_threshold_for("ทั่วไป") + 10.0

        insert_snapshot(app, f"{_TEST_MARKER}10-01T00:00:00+00:00", risky)
        app.dispatch_push_for_province(_TEST_PROVINCE)
        rows = [r for r in push_log_rows(app) if r["condition"] == "threshold"]
        all_ok &= check("ส่งล้มเหลว: มีแถว success=False, status 500, error_type",
                        len(rows) == 1 and rows[0]["success"] is False and rows[0]["status_code"] == 500
                        and rows[0]["error_type"] == "WebPushException")
        all_ok &= check("ส่งล้มเหลว: dedup_state ไม่จด threshold", get_dedup_state(app, endpoint).get("threshold") is None)

        app.send_push = FakeSendPush()
        insert_snapshot(app, f"{_TEST_MARKER}10-01T01:00:00+00:00", risky + 0.2)
        app.dispatch_push_for_province(_TEST_PROVINCE)
        rows = [r for r in push_log_rows(app) if r["condition"] == "threshold"]
        all_ok &= check("รอบหน้าส่งสำเร็จ: มี 2 แถว (ล้มเหลว แล้ว สำเร็จ)",
                        [r["success"] for r in rows] == [False, True])
    finally:
        clear_test_rows(app)
    return all_ok


def test_push_log_skips_suppressed_imminent(app):
    """imminent ที่ถูกกดไว้เพราะซ้ำกับ threshold (CHANGELOG 281) ไม่ได้ส่งจริง -> ไม่มีแถว imminent ใน push_log"""
    all_ok = True
    clear_test_rows(app)
    app.send_push = FakeSendPush()
    try:
        insert_subscription(app, "https://test.invalid/log-imminent-sub")
        risky = app.effective_threshold_for("ทั่วไป") + 10.0
        insert_snapshot(app, f"{_TEST_MARKER}11-01T00:00:00+00:00", 10.0, _future_rows(app, {2, 3}, risky))
        app.dispatch_push_for_province(_TEST_PROVINCE)
        conds = [r["condition"] for r in push_log_rows(app)]
        all_ok &= check("มีแถว threshold แต่ไม่มีแถว imminent", "threshold" in conds and "imminent" not in conds)
    finally:
        clear_test_rows(app)
    return all_ok


class _FakeResponse:
    def __init__(self, status_code):
        self.status_code = status_code
        self.text = ""
        self.headers = {}


def test_push_log_expired_subscription(app):
    """send_push ตัวจริง + webpush จำลองตอบ 410 -> แถว success=False/410, subscription ถูกลบ แต่ log ยังอยู่"""
    from pywebpush import WebPushException
    all_ok = True
    clear_test_rows(app)
    app.send_push = _ORIGINAL["send_push"]

    def fake_webpush(**kwargs):
        raise WebPushException("Push failed: 410 Gone", response=_FakeResponse(410))

    app.webpush = fake_webpush
    try:
        endpoint = "https://test.invalid/log-expired-sub"
        insert_subscription(app, endpoint)
        sub_id = _subscription_id(app, endpoint)
        insert_snapshot(app, f"{_TEST_MARKER}12-01T00:00:00+00:00", app.effective_threshold_for("ทั่วไป") + 10.0)
        app.dispatch_push_for_province(_TEST_PROVINCE)

        rows = [r for r in push_log_rows(app) if r["condition"] == "threshold"]
        all_ok &= check("410: แถว success=False, status 410, error_type=WebPushException",
                        len(rows) == 1 and rows[0]["success"] is False and rows[0]["status_code"] == 410
                        and rows[0]["error_type"] == "WebPushException")
        all_ok &= check("410: subscription ถูกลบแล้ว", _subscription_id(app, endpoint) is None)
        all_ok &= check("410: แถว log ยังอยู่และยังมี subscription_id เดิม",
                        bool(rows) and rows[0]["subscription_id"] == sub_id)
    finally:
        app.webpush = _ORIGINAL["webpush"]
        clear_test_rows(app)
    return all_ok


def test_push_log_failure_does_not_break_dispatch(app):
    """INSERT push_log พัง -> dispatch ต้องจบปกติและยังจด dedup_state"""
    all_ok = True
    clear_test_rows(app)
    app.send_push = FakeSendPush()

    def broken_insert(row):
        raise RuntimeError("simulated push_log failure")

    app._insert_push_log = broken_insert
    try:
        endpoint = "https://test.invalid/log-broken-sub"
        insert_subscription(app, endpoint)
        insert_snapshot(app, f"{_TEST_MARKER}12-02T00:00:00+00:00", app.effective_threshold_for("ทั่วไป") + 10.0)
        try:
            app.dispatch_push_for_province(_TEST_PROVINCE)
            raised = False
        except Exception:
            raised = True
        all_ok &= check("log พัง: dispatch ไม่ throw", not raised)
        all_ok &= check("log พัง: ยังส่ง push", tag_count(app.send_push, "threshold") == 1)
        all_ok &= check("log พัง: dedup_state ยังจด threshold", get_dedup_state(app, endpoint).get("threshold") == "active")
    finally:
        app._insert_push_log = _ORIGINAL["_insert_push_log"]
        clear_test_rows(app)
    return all_ok


def test_push_log_has_no_secrets(app):
    """ตาราง push_log ไม่มีคอลัมน์ endpoint/p256dh/auth และค่าที่บันทึกไม่มีสตริง endpoint/คีย์ของเทส"""
    all_ok = True
    clear_test_rows(app)
    app.send_push = FakeSendPush()
    try:
        conn = app.get_db_connection()
        cur = conn.cursor()
        cur.execute("SELECT column_name FROM information_schema.columns WHERE table_name = 'push_log'")
        columns = {r[0] for r in cur.fetchall()}
        cur.close()
        conn.close()
        all_ok &= check("ไม่มีคอลัมน์ endpoint/p256dh/auth", not ({"endpoint", "p256dh", "auth"} & columns))

        endpoint = "https://test.invalid/log-secret-sub-UNIQUE123"
        insert_subscription(app, endpoint)
        insert_snapshot(app, f"{_TEST_MARKER}12-03T00:00:00+00:00", app.effective_threshold_for("ทั่วไป") + 10.0)
        app.dispatch_push_for_province(_TEST_PROVINCE)
        blob = repr(push_log_rows(app))
        all_ok &= check("ค่าที่บันทึกไม่มี endpoint/คีย์",
                        "UNIQUE123" not in blob and "fake_p256dh" not in blob and "fake_auth" not in blob)
    finally:
        clear_test_rows(app)
    return all_ok


def test_push_log_from_test_route(app):
    """/api/push/test บันทึก source='test' (route ใช้ได้เฉพาะ DEBUG)"""
    all_ok = True
    clear_test_rows(app)
    app.send_push = _ORIGINAL["send_push"]
    sent = []
    app.webpush = lambda **kwargs: sent.append(kwargs)
    try:
        endpoint = "https://test.invalid/log-route-sub"
        insert_subscription(app, endpoint)
        res = app.app.test_client().post("/api/push/test", json={"endpoint": endpoint})
        rows = push_log_rows(app)
        if not app.DEBUG:
            all_ok &= check("DEBUG ปิดอยู่: route ตอบ 404 และไม่ log", res.status_code == 404 and not rows)
        else:
            all_ok &= check("route ตอบ ok และเรียก webpush 1 ครั้ง", res.get_json().get("ok") is True and len(sent) == 1)
            all_ok &= check("มีแถว source='test', condition='test', success=True",
                            len(rows) == 1 and rows[0]["source"] == "test" and rows[0]["condition"] == "test"
                            and rows[0]["success"] is True)
    finally:
        app.webpush = _ORIGINAL["webpush"]
        clear_test_rows(app)
    return all_ok


def test_latest_level_transition_helper(app):
    """CHANGELOG 283: latest_level_transition() (ให้ /api/forecast ส่ง transition) ตรงกับ logic ของ status/push
    และคืน None เมื่อ DB พัง แทนที่จะทำให้ /api/forecast ล้ม"""
    all_ok = True
    clear_test_rows(app)
    try:
        insert_snapshot(app, f"{_TEST_MARKER}12-04T00:00:00+00:00", 10.0)  # ดีมาก
        all_ok &= check("แถวเดียว (ไม่มีแถวก่อนหน้า): None", app.latest_level_transition(_TEST_PROVINCE) is None)
        insert_snapshot(app, f"{_TEST_MARKER}12-04T01:00:00+00:00", 20.0)  # ดี
        tr = app.latest_level_transition(_TEST_PROVINCE)
        all_ok &= check("ดีมาก -> ดี: ได้ transition ทิศ worse",
                        tr is not None and (tr["from_level"], tr["to_level"], tr["direction"]) == ("ดีมาก", "ดี", "worse"))

        # CHANGELOG 284: กระดิ่งแสดงเฉพาะข้อมูลอายุไม่เกิน TRANSITION_DISPLAY_MAX_AGE_H (3 ชม.)
        reading = pd.Timestamp(f"{_TEST_MARKER}12-04T01:00:00+00:00")
        all_ok &= check("ค่าคงที่ = 3 ชม.", app.TRANSITION_DISPLAY_MAX_AGE_H == 3)
        all_ok &= check("อายุ 2 ชม.: ยังแสดง",
                        app.latest_level_transition(_TEST_PROVINCE, now_utc=reading + pd.Timedelta(hours=2)) is not None)
        all_ok &= check("อายุ 3 ชม. พอดี: ยังแสดง",
                        app.latest_level_transition(_TEST_PROVINCE, now_utc=reading + pd.Timedelta(hours=3)) is not None)
        all_ok &= check("อายุ 3 ชม. 1 นาที: ไม่แสดงแล้ว",
                        app.latest_level_transition(_TEST_PROVINCE,
                                                    now_utc=reading + pd.Timedelta(hours=3, minutes=1)) is None)
        snaps = [(f"{_TEST_MARKER}12-04T01:00:00+00:00", 20.0), (f"{_TEST_MARKER}12-04T00:00:00+00:00", 10.0)]
        all_ok &= check("_current_transition_for_display: อายุ 5 ชม. -> None แต่ _level_transition_for ยังเห็น (ประวัติ/push ไม่ถูกตัด)",
                        app._current_transition_for_display(snaps, now_utc=reading + pd.Timedelta(hours=5)) is None
                        and app._level_transition_for(snaps, 0) is not None)
        insert_snapshot(app, f"{_TEST_MARKER}12-04T02:00:00+00:00", 20.4)  # ดี (ระดับเดิม)
        all_ok &= check("ระดับเดิม: None", app.latest_level_transition(_TEST_PROVINCE) is None)
        all_ok &= check("จังหวัดที่ไม่มีข้อมูล: None", app.latest_level_transition("no_such_province") is None)

        original = app.get_db_connection

        def broken():
            raise RuntimeError("simulated DB down")

        app.get_db_connection = broken
        try:
            all_ok &= check("DB พัง: คืน None ไม่ throw", app.latest_level_transition(_TEST_PROVINCE) is None)
        finally:
            app.get_db_connection = original
    finally:
        clear_test_rows(app)
    return all_ok


def test_push_click_url_has_province(app):
    """CHANGELOG 286: กด push แล้วต้องเปิดหน้าการแจ้งเตือนของจังหวัดของ push (ไม่ใช่ /notifications เฉยๆ)"""
    import json as _json
    all_ok = True
    all_ok &= check("push_click_url('udonthani') = /notifications?province=udonthani",
                    app.push_click_url("udonthani") == "/notifications?province=udonthani")
    all_ok &= check("push_click_url encode อักขระพิเศษ (กัน query แตก)",
                    app.push_click_url("a&b=c") == "/notifications?province=a%26b%3Dc")

    clear_test_rows(app)
    app.send_push = FakeSendPush()
    try:
        insert_subscription(app, "https://test.invalid/click-url-sub")
        insert_snapshot(app, f"{_TEST_MARKER}12-05T00:00:00+00:00", app.effective_threshold_for("ทั่วไป") + 10.0)
        app.dispatch_push_for_province(_TEST_PROVINCE)
        urls = {c["url"] for c in app.send_push.calls}
        all_ok &= check("scheduler: ทุก push แนบจังหวัดของ subscription ใน url",
                        bool(urls) and urls == {app.push_click_url(_TEST_PROVINCE)})
    finally:
        clear_test_rows(app)

    # ผ่าน send_push ตัวจริง -> payload ที่ส่งให้ sw.js ต้องมี url นี้
    app.send_push = _ORIGINAL["send_push"]
    sent = []
    app.webpush = lambda **kwargs: sent.append(kwargs)
    try:
        endpoint = "https://test.invalid/click-url-route-sub"
        insert_subscription(app, endpoint)
        app.app.test_client().post("/api/push/test", json={"endpoint": endpoint})
        if app.DEBUG and sent:
            payload = _json.loads(sent[0]["data"])
            all_ok &= check("payload ถึง sw.js: url = /notifications?province=<จังหวัด>",
                            payload.get("url") == app.push_click_url(_TEST_PROVINCE))
        else:
            all_ok &= check("DEBUG ปิด: ข้ามเคส route (ไม่ใช่ความผิดพลาด)", not app.DEBUG)
    finally:
        app.webpush = _ORIGINAL["webpush"]
        clear_test_rows(app)
    return all_ok


def main():
    app = load_app()
    original_send_push = app.send_push
    _ORIGINAL.update(send_push=app.send_push, webpush=app.webpush, _insert_push_log=app._insert_push_log)
    try:
        results = [
            test_threshold_dedup(app),
            test_transition_fires_once(app),
            test_silence_with_now_utc_override(app),
            test_risk_group_per_subscription(app),
            test_imminent_not_duplicated_with_threshold(app),
            test_imminent_after_early_threshold(app),
            test_link_user_follows_login_state(app),
            test_push_log_success_and_dedup(app),
            test_push_log_failure_then_retry(app),
            test_push_log_skips_suppressed_imminent(app),
            test_push_log_expired_subscription(app),
            test_push_log_failure_does_not_break_dispatch(app),
            test_push_log_has_no_secrets(app),
            test_push_log_from_test_route(app),
            test_latest_level_transition_helper(app),
            test_push_click_url_has_province(app),
        ]
    finally:
        app.send_push = original_send_push
        app.webpush = _ORIGINAL["webpush"]
        app._insert_push_log = _ORIGINAL["_insert_push_log"]
        clear_test_rows(app)

    all_ok = all(results)
    print("\nALL TESTS PASSED" if all_ok else "\nSOME TESTS FAILED")
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
