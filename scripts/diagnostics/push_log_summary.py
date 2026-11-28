"""สรุปประวัติการส่ง Web Push จากตาราง push_log (CHANGELOG 282) — อ่านอย่างเดียว ไม่แก้ข้อมูล

นับเฉพาะ source='scheduler' (push จริงจากรอบรายชั่วโมง) — ไม่นับ 'test' (/api/push/test) และ 'simulate'
(scripts/tools/simulate_push_notification.py) แต่โชว์จำนวนแยกไว้ท้ายรายงาน

ไม่โหลด app.py (โหลดโมเดล ~2.5 GB) — อ่าน .env เองแบบเดียวกับ _load_env() ใน app.py แล้วต่อ Postgres ตรงๆ

รัน: python scripts/diagnostics/push_log_summary.py [--days 30]
"""
import argparse
import os
from collections import Counter, defaultdict

import pandas as pd
import psycopg2

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def load_env():
    env = {}
    with open(os.path.join(_ROOT, ".env"), encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                env[key.strip()] = value.strip()
    return env


def fetch_rows(days):
    env = load_env()
    conn = psycopg2.connect(
        host=env["POSTGRES_HOST"], port=env["POSTGRES_PORT"], dbname=env["POSTGRES_DB"],
        user=env["POSTGRES_USER"], password=env["POSTGRES_PASSWORD"],
    )
    try:
        cur = conn.cursor()
        since = (pd.Timestamp.now(tz="UTC") - pd.Timedelta(days=days)).isoformat()
        cur.execute(
            "SELECT sent_at_utc, source, province, risk_group, condition, success, status_code, error_type "
            "FROM push_log WHERE sent_at_utc >= %s ORDER BY sent_at_utc",
            (since,),
        )
        rows = cur.fetchall()
        cur.close()
    finally:
        conn.close()
    cols = ["sent_at_utc", "source", "province", "risk_group", "condition", "success", "status_code", "error_type"]
    return [dict(zip(cols, r)) for r in rows]


def print_counter(title, counter, total):
    print(f"\n{title}")
    for key, n in counter.most_common():
        print(f"  {str(key):<28} {n:>5}  ({n / total:.0%})")


def main():
    parser = argparse.ArgumentParser(description="สรุปประวัติการส่ง Web Push (push_log)")
    parser.add_argument("--days", type=int, default=30, help="ย้อนหลังกี่วัน (ค่าเริ่มต้น 30)")
    args = parser.parse_args()

    rows = fetch_rows(args.days)
    other = Counter(r["source"] for r in rows if r["source"] != "scheduler")
    sched = [r for r in rows if r["source"] == "scheduler"]

    print(f"=== สรุป push_log ย้อนหลัง {args.days} วัน (source='scheduler') ===")
    if not sched:
        print("ยังไม่มีข้อมูลการส่ง push จาก scheduler ในช่วงนี้")
        if other:
            print(f"(มีแถวจาก test/simulate: {dict(other)})")
        return

    total = len(sched)
    ok = sum(1 for r in sched if r["success"])
    print(f"ส่งทั้งหมด {total} ครั้ง — สำเร็จ {ok} ({ok / total:.1%}), ล้มเหลว {total - ok}")

    print_counter("ตามเงื่อนไข", Counter(r["condition"] for r in sched), total)
    print_counter("ตามกลุ่มเสี่ยง", Counter(r["risk_group"] or "-" for r in sched), total)
    print_counter("ตามจังหวัด", Counter(r["province"] for r in sched), total)

    failed = [r for r in sched if not r["success"]]
    if failed:
        reasons = Counter(f'{r["error_type"] or "-"} {r["status_code"] or ""}'.strip() for r in failed)
        print_counter("สาเหตุที่ล้มเหลว (ชนิด error + HTTP status)", reasons, len(failed))

    by_day = defaultdict(lambda: [0, 0])
    for r in sched:
        day = pd.Timestamp(r["sent_at_utc"]).tz_convert("Asia/Bangkok").strftime("%Y-%m-%d")
        by_day[day][0] += 1
        by_day[day][1] += 1 if r["success"] else 0
    print("\nรายวัน (เวลาไทย): ส่ง / สำเร็จ")
    for day in sorted(by_day):
        sent, success = by_day[day]
        print(f"  {day}  {sent:>4} / {success:>4}")

    if other:
        print(f"\nไม่นับในสรุปข้างบน (test/simulate): {dict(other)}")


if __name__ == "__main__":
    main()
