"""
เก็บค่าอากาศ "ปัจจุบัน" จาก Open-Meteo Forecast API แบบเดียวกับที่ app.py ดึงไปเป็น feature (CHANGELOG 323)

ใช้วัดความต่างระหว่างข้อมูลอากาศตอนใช้งานจริงกับข้อมูลที่ใช้ฝึกสอน (Archive API) แบบไปข้างหน้า
เพราะเทียบย้อนหลังไม่ได้: Open-Meteo ไม่เก็บค่า current ที่เคยเสิร์ฟไว้ให้ดึงทีหลัง

params เหมือน app.py:fetch_current_weather_batch() ทุกตัว (current=WEATHER_CURRENT_VARS, timezone=UTC,
20 จังหวัดในคำขอเดียว) เขียนต่อท้าย models/live_weather_capture_log.csv (gitignored)
แต่ละแถว = 1 จังหวัด ณ เวลาที่ดึง พร้อม current.time ที่ API บอก (ค่า 15 นาที)

รันครั้งเดียว: python scripts/diagnostics/capture_live_weather.py
รันวนทุกชั่วโมง N ชั่วโมง: python scripts/diagnostics/capture_live_weather.py 72
เทียบผลทีหลังด้วย scripts/experiments/weather_skew_previous_runs.py
"""
import csv
import json
import os
import sys
import time

import pandas as pd
import requests

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
REGISTRY_PATH = os.path.join(_ROOT, "data", "province_station_registry.json")
OUT_PATH = os.path.join(_ROOT, "models", "live_weather_capture_log.csv")
CURRENT_VARS = "temperature_2m,relative_humidity_2m,wind_speed_10m,precipitation,wind_direction_10m,surface_pressure"
FIELDS = ["fetched_utc", "current_time_utc", "province_en"] + CURRENT_VARS.split(",")


def capture_once(provinces):
    # ฝนใช้ยอดรายชั่วโมงของชั่วโมงที่เพิ่งจบ เหมือน app.py:_with_hourly_precipitation() (CHANGELOG 324)
    params = {"latitude": ",".join(str(p["lat"]) for p in provinces),
              "longitude": ",".join(str(p["lon"]) for p in provinces),
              "current": CURRENT_VARS, "timezone": "UTC",
              "hourly": "precipitation", "past_hours": 3, "forecast_hours": 1}
    for attempt in range(3):
        try:
            r = requests.get("https://api.open-meteo.com/v1/forecast", params=params, timeout=30)
            if r.status_code == 429 or r.status_code >= 500:
                raise RuntimeError(f"HTTP {r.status_code}")
            r.raise_for_status()
            data = r.json()
            break
        except Exception as e:
            print(f"ดึงไม่สำเร็จ (ครั้งที่ {attempt + 1}): {type(e).__name__}")
            time.sleep(5 * (attempt + 1))
    else:
        return 0
    data = data if isinstance(data, list) else [data]
    fetched = pd.Timestamp.now(tz="UTC").strftime("%Y-%m-%dT%H:%M:%SZ")
    new_file = not os.path.exists(OUT_PATH)
    with open(OUT_PATH, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        if new_file:
            w.writeheader()
        for p, item in zip(provinces, data):
            cur = item["current"]
            try:
                hour = pd.Timestamp(cur["time"]).floor("h").strftime("%Y-%m-%dT%H:%M")
                v = item["hourly"]["precipitation"][item["hourly"]["time"].index(hour)]
                if v is not None:
                    cur["precipitation"] = v
            except (KeyError, ValueError, TypeError):
                pass
            w.writerow({"fetched_utc": fetched, "current_time_utc": cur["time"], "province_en": p["province_en"],
                        **{k: cur.get(k) for k in CURRENT_VARS.split(",")}})
    return len(data)


def main():
    with open(REGISTRY_PATH, encoding="utf-8") as f:
        provinces = json.load(f)["provinces"]
    hours = int(sys.argv[1]) if len(sys.argv) > 1 else 1
    for i in range(hours):
        n = capture_once(provinces)
        print(f"[{pd.Timestamp.now(tz='Asia/Bangkok'):%Y-%m-%d %H:%M}] รอบ {i + 1}/{hours}: บันทึก {n} จังหวัด")
        sys.stdout.flush()
        if i < hours - 1:
            # ดึงที่นาทีที่ 5 ของแต่ละชั่วโมง ให้ค่า current ตรงกับชั่วโมงเต็มของ Archive API
            now = pd.Timestamp.now(tz="UTC")
            nxt = now.floor("h") + pd.Timedelta(hours=1, minutes=5)
            time.sleep(max(60, (nxt - now).total_seconds()))


if __name__ == "__main__":
    main()
