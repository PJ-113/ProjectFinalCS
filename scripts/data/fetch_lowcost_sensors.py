"""
ดึงค่า PM2.5 รายชั่วโมงของเซนเซอร์ราคาถูกรอบสถานีอ้างอิงของสกลนครและหนองคาย สำหรับ
scripts/experiments/spatial_representativeness.py (CHANGELOG 343)

แหล่งข้อมูล
- DustBoy (CMU CCDC): GET https://open-api.cmuccdc.org/api/dustboy/database/{yyyymm} (Bearer DUSTBOY_KEY)
  คืนค่ารายชั่วโมงของทุกจุดทั้งประเทศทั้งเดือน (~90 MB ต่อเดือน) เก็บไฟล์ดิบไว้ใน runtime_cache/dustboy_archive/
  (gitignored) มีไฟล์แล้วไม่โหลดซ้ำ ส่วน endpoint ย้อนหลังรายจุด (data30day/...) key นี้ได้ 403
  log_datetime เป็นเวลาไทย -> ลบ 7 ชม. ให้เป็น UTC (ยืนยันจาก cross-correlation ฤดูฝุ่น 2026)
- AirGradient + สถานีอ้างอิง: OpenAQ v3 /sensors/{id}/hours (period.datetimeFrom = UTC ไม่ต้องเลื่อน)
  ค่าของสถานีอ้างอิง (Air4Thai) บน OpenAQ เป็นค่าเฉลี่ยย้อนหลัง 24 ชม. (CHANGELOG 189) ส่วนเซนเซอร์ราคาถูก
  เป็นค่ารายชั่วโมงจริง ไฟล์นี้เก็บค่าตามที่ได้มา การแปลงเป็นค่าเฉลี่ย 24 ชม. อยู่ในสคริปต์ทดลอง

ผลลัพธ์: data/lowcost_sensors_sakon_nongkhai_{timestamp}.csv (long format)
  source (ref|dustboy|airgradient), sensor_id, name, province, lat, lon, dist_km, hour_utc, pm25_raw
ห้าม print key ใดๆ
"""
import json
import math
import os
import time
from datetime import datetime as dt

import pandas as pd
import requests

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ENV_PATH = os.path.join(_ROOT, ".env")
REGISTRY_PATH = os.path.join(_ROOT, "data", "province_station_registry.json")
ARCHIVE_DIR = os.path.join(_ROOT, "runtime_cache", "dustboy_archive")
TIMESTAMP = dt.now().strftime("%Y%m%d_%H%M%S")
OUT_PATH = os.path.join(_ROOT, "data", f"lowcost_sensors_sakon_nongkhai_{TIMESTAMP}.csv")

PROVINCES = ("sakonnakhon", "nongkhai")
RADIUS_KM = 20.0
DUSTBOY_MONTHS = ("202601", "202602", "202603", "202604", "202609", "202610", "202611", "202612")
DUSTBOY_TZ_SHIFT_H = -7
WINDOWS = [  # ช่วงที่ต้องใช้ (UTC) เผื่อ 2 วันด้านหน้าให้ค่าเฉลี่ย 24 ชม. ครบตั้งแต่ต้นช่วง
    (pd.Timestamp("2026-01-20", tz="UTC"), pd.Timestamp("2026-05-01", tz="UTC")),
    (pd.Timestamp("2026-09-15", tz="UTC"), pd.Timestamp("2026-12-11", tz="UTC")),
]
OPENAQ_BBOX = "101.5,16.8,104.8,18.5"  # ครอบสกลนครและหนองคาย
# หนองคาย: จุดในรัศมี 20 กม. ส่วนใหญ่อยู่ฝั่งเวียงจันทน์ (สปป.ลาว) ใช้เฉพาะฝั่งไทย ระบุ id ตรงๆ เพราะเส้นแม่น้ำโขง
# คดเคี้ยว ตัดด้วย lat/lon เส้นเดียวไม่ได้ (เช่น Salakham ฝั่งลาวอยู่ lat เดียวกับจุดในเมืองหนองคาย)
NONGKHAI_THAI_SIDE_LOCATION_IDS = {1236035, 6551633, 3412669, 4765764, 6218918, 1236075}


def load_env():
    env = {}
    with open(ENV_PATH, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if "=" in line and not line.startswith("#"):
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip().strip('"').strip("'")
    return env


def km(lat1, lon1, lat2, lon2):
    p = math.radians
    a = math.sin(p(lat2 - lat1) / 2) ** 2 + math.cos(p(lat1)) * math.cos(p(lat2)) * math.sin(p(lon2 - lon1) / 2) ** 2
    return 2 * 6371 * math.asin(math.sqrt(a))


def in_windows(ts):
    return any(a <= ts < b for a, b in WINDOWS)


def openaq_hours(sensor_id, headers):
    out = []
    for a, b in WINDOWS:
        page = 1
        while True:
            for attempt in range(4):
                r = requests.get(f"https://api.openaq.org/v3/sensors/{sensor_id}/hours", headers=headers, timeout=90,
                                 params={"datetime_from": a.isoformat(), "datetime_to": b.isoformat(),
                                         "limit": 1000, "page": page})
                if r.status_code == 200:
                    break
                time.sleep(5 * (attempt + 1))
            if r.status_code != 200:
                print(f"  OpenAQ sensor {sensor_id} ดึงไม่สำเร็จ (HTTP {r.status_code}) ข้ามช่วง {a.date()}")
                break
            res = r.json()["results"]
            out += [(pd.Timestamp(x["period"]["datetimeFrom"]["utc"]), x["value"]) for x in res]
            if len(res) < 1000:
                break
            page += 1
            time.sleep(0.4)
    return out


def download_dustboy_month(ym, key):
    path = os.path.join(ARCHIVE_DIR, f"{ym}.json")
    if os.path.exists(path):
        return path
    t0 = time.time()
    r = requests.get(f"https://open-api.cmuccdc.org/api/dustboy/database/{ym}",
                     headers={"Authorization": f"Bearer {key}"}, timeout=600)
    if r.status_code != 200 or not r.content.startswith(b"["):
        print(f"  DustBoy {ym}: HTTP {r.status_code} ไม่ได้ข้อมูล")
        return None
    with open(path + ".tmp", "wb") as f:
        f.write(r.content)
    os.replace(path + ".tmp", path)
    print(f"  DustBoy {ym}: {len(r.content) / 1e6:.0f} MB ({time.time() - t0:.0f} วินาที)")
    return path


def main():
    env = load_env()
    oaq_headers = {"X-API-Key": env["OPENAQ_KEY"]}
    with open(REGISTRY_PATH, encoding="utf-8") as f:
        reg = json.load(f)
    if isinstance(reg, dict):
        reg = next(v for v in reg.values() if isinstance(v, list))
    refs = {r["province_en"]: r for r in reg if r["province_en"] in PROVINCES}
    rows = []

    print("[1/3] สถานีอ้างอิง (OpenAQ)")
    for prov, r in refs.items():
        vals = openaq_hours(r["sensor_id_pm25"], oaq_headers)
        rows += [dict(source="ref", sensor_id=str(r["sensor_id_pm25"]), name=r["location_name"], province=prov,
                      lat=r["lat"], lon=r["lon"], dist_km=0.0, hour_utc=t, pm25_raw=v) for t, v in vals]
        print(f"  {prov}: {len(vals)} ชม.")

    print("[2/3] AirGradient (OpenAQ)")
    page, locs = 1, []
    while True:
        r = requests.get("https://api.openaq.org/v3/locations", headers=oaq_headers, timeout=90,
                         params={"bbox": OPENAQ_BBOX, "parameters_id": 2, "limit": 1000, "page": page})
        r.raise_for_status()
        res = r.json()["results"]
        locs += res
        if len(res) < 1000:
            break
        page += 1
    for L in locs:
        if (L.get("provider") or {}).get("name") != "AirGradient" or L.get("isMobile"):
            continue
        la, lo = L["coordinates"]["latitude"], L["coordinates"]["longitude"]
        prov = min(refs, key=lambda p: km(la, lo, refs[p]["lat"], refs[p]["lon"]))
        d = km(la, lo, refs[prov]["lat"], refs[prov]["lon"])
        if d > RADIUS_KM:
            continue
        if prov == "nongkhai" and L["id"] not in NONGKHAI_THAI_SIDE_LOCATION_IDS:
            continue
        sensor = next((s for s in L.get("sensors", []) if (s.get("parameter") or {}).get("name") == "pm25"), None)
        if sensor is None:
            continue
        vals = openaq_hours(sensor["id"], oaq_headers)
        rows += [dict(source="airgradient", sensor_id=str(L["id"]), name=L.get("name"), province=prov, lat=la, lon=lo,
                      dist_km=round(d, 2), hour_utc=t, pm25_raw=v) for t, v in vals]
        print(f"  {prov} {L['id']} {d:.1f} กม.: {len(vals)} ชม.")
        time.sleep(0.4)

    print("[3/3] DustBoy (CMU CCDC รายเดือน)")
    os.makedirs(ARCHIVE_DIR, exist_ok=True)
    n_before = len(rows)
    for ym in DUSTBOY_MONTHS:
        path = download_dustboy_month(ym, env["DUSTBOY_KEY"])
        if path is None:
            continue
        with open(path, encoding="utf-8") as f:
            stations = json.load(f)
        for st in stations:
            try:
                la, lo = float(st["location_lat"]), float(st["location_lon"])
            except (TypeError, ValueError):
                continue
            prov = min(refs, key=lambda p: km(la, lo, refs[p]["lat"], refs[p]["lon"]))
            d = km(la, lo, refs[prov]["lat"], refs[prov]["lon"])
            if d > RADIUS_KM or prov == "nongkhai":  # หนองคายใช้เฉพาะ AirGradient ฝั่งไทยตามแผน
                continue
            for v in st.get("value") or []:
                pm = v.get("log_pm25")
                if pm in (None, ""):
                    continue
                t = pd.Timestamp(v["log_datetime"]).tz_localize("UTC") + pd.Timedelta(hours=DUSTBOY_TZ_SHIFT_H)
                if not in_windows(t):
                    continue
                rows.append(dict(source="dustboy", sensor_id=str(st["source_id"]), name=(st.get("location_name") or "").strip(),
                                 province=prov, lat=la, lon=lo, dist_km=round(d, 2), hour_utc=t, pm25_raw=float(pm)))
    print(f"  DustBoy rows: {len(rows) - n_before}")

    df = pd.DataFrame(rows)
    df = df[df.hour_utc.apply(in_windows)]
    df = df.drop_duplicates(subset=["source", "sensor_id", "hour_utc"]).sort_values(["province", "source", "sensor_id", "hour_utc"])
    df.to_csv(OUT_PATH, index=False, encoding="utf-8")
    print(f"\nบันทึก {len(df)} แถว ({df.groupby(['province', 'source']).sensor_id.nunique().to_dict()} จุด) -> {OUT_PATH}")


if __name__ == "__main__":
    main()
