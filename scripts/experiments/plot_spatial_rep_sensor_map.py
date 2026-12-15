"""แผนที่จุดวัดที่ใช้ในการทดลองความแม่นยำรอบสถานี (CHANGELOG 343) บนแผนที่ OpenStreetMap

วาด 2 ภาพต่อพื้นที่: ภาพรวมรัศมี 20 กม. และภาพขยายเขตเมือง 6 กม. แสดงเฉพาะจุดที่ผ่าน QC ช่วงประเมิน
(ชุดที่ใช้คิดผลหลัก) ข้อมูลจุดและผล QC อ่านจาก models/spatial_rep_qc_*.csv
พิกัดสถานีอ้างอิงอ่านจาก data/province_station_registry.json

ภาพพื้นหลังเป็น tile ของ OpenStreetMap (ดึงครั้งเดียวแล้วเก็บไว้ที่ runtime_cache/osm_tiles/ ซึ่ง gitignored)
ใช้งานตามนโยบาย tile ของ OSM: ส่ง User-Agent ระบุตัว ดึงทีละ tile ไม่ดึงซ้ำ และใส่ข้อความ attribution ในภาพ

รัน: python scripts/experiments/plot_spatial_rep_sensor_map.py [province_en]   (ค่าเริ่มต้น sakonnakhon)
ผล: figures/spatial_rep_sensor_map_{province}_{timestamp}.png
"""
import glob
import io
import json
import math
import os
import sys
import time
from datetime import datetime

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.lines import Line2D
import pandas as pd
import requests
from PIL import Image

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TILE_DIR = os.path.join(_ROOT, "runtime_cache", "osm_tiles")
TILE_URL = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
HEADERS = {"User-Agent": "pm25-isan-capstone-map/1.0 (one-off academic figure)"}

# ฟอนต์ไทยของ Windows ถ้าไม่มีจะใช้ฟอนต์ปกติ (ตัวไทยอาจเป็นกล่อง)
for _f in ("C:/Windows/Fonts/leelawad.ttf", "C:/Windows/Fonts/tahoma.ttf"):
    if os.path.exists(_f):
        font_manager.fontManager.addfont(_f)
        plt.rcParams["font.family"] = font_manager.FontProperties(fname=_f).get_name()
        break


def deg2tile(lat, lon, z):
    """พิกัดเป็นเลข tile แบบทศนิยม (Web Mercator)"""
    n = 2 ** z
    x = (lon + 180) / 360 * n
    y = (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n
    return x, y


def get_tile(z, x, y):
    path = os.path.join(TILE_DIR, str(z), str(x), f"{y}.png")
    if not os.path.exists(path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        r = requests.get(TILE_URL.format(z=z, x=x, y=y), headers=HEADERS, timeout=30)
        r.raise_for_status()
        with open(path, "wb") as f:
            f.write(r.content)
        time.sleep(0.2)
    return Image.open(path).convert("RGB")


def basemap(lat0, lon0, radius_km, z):
    """ภาพแผนที่ครอบสี่เหลี่ยมรอบจุดกลาง คืน (ภาพ, ฟังก์ชันแปลง lat/lon -> พิกเซลในภาพ)"""
    dlat = radius_km / 110.57
    dlon = radius_km / (111.32 * math.cos(math.radians(lat0)))
    x0, y0 = deg2tile(lat0 + dlat, lon0 - dlon, z)
    x1, y1 = deg2tile(lat0 - dlat, lon0 + dlon, z)
    tx0, ty0, tx1, ty1 = int(x0), int(y0), int(x1), int(y1)
    img = Image.new("RGB", ((tx1 - tx0 + 1) * 256, (ty1 - ty0 + 1) * 256))
    for tx in range(tx0, tx1 + 1):
        for ty in range(ty0, ty1 + 1):
            img.paste(get_tile(z, tx, ty), ((tx - tx0) * 256, (ty - ty0) * 256))
    # ตัดให้เหลือแค่สี่เหลี่ยมที่ต้องการ
    left, top = (x0 - tx0) * 256, (y0 - ty0) * 256
    right, bottom = (x1 - tx0) * 256, (y1 - ty0) * 256
    img = img.crop((int(left), int(top), int(right), int(bottom)))

    def to_px(lat, lon):
        x, y = deg2tile(lat, lon, z)
        return (x - tx0) * 256 - int(left), (y - ty0) * 256 - int(top)

    px_per_km = img.width / (2 * radius_km)
    return img, to_px, px_per_km


def draw_panel(ax, station, sensors, radius_km, z, rings, label_ids, title):
    img, to_px, px_per_km = basemap(station["lat"], station["lon"], radius_km, z)
    # จางพื้นหลังลงให้จุดเด่น
    img = Image.blend(img, Image.new("RGB", img.size, (255, 255, 255)), 0.35)
    ax.imshow(img)
    cx, cy = to_px(station["lat"], station["lon"])
    for r in rings:
        ax.add_patch(plt.Circle((cx, cy), r * px_per_km, fill=False, ls="--", lw=1.2, color="#37474f"))
        ax.text(cx + 4, cy - r * px_per_km - 6, f"{r} กม.", fontsize=9, color="#263238",
                bbox=dict(boxstyle="round,pad=0.15", fc="white", ec="none", alpha=0.8))

    for _, s in sensors.iterrows():
        x, y = to_px(s["lat"], s["lon"])
        if not (0 <= x <= img.width and 0 <= y <= img.height):
            continue
        ok = bool(s["eval"])
        marker = "o" if s["source"] == "dustboy" else "s"
        ax.scatter(x, y, s=70, marker=marker, zorder=5,
                   c="#0a7d4f" if ok else "white", edgecolors="#0a7d4f" if ok else "#78909c", linewidths=1.6)
        if label_ids:
            ax.text(x + 12, y + 4, str(s["sensor_id"]), fontsize=8.5, zorder=4, color="#102a1f",
                    bbox=dict(boxstyle="round,pad=0.1", fc="white", ec="none", alpha=0.75))

    ax.scatter(cx, cy, s=260, marker="*", c="#c2185b", edgecolors="white", linewidths=1, zorder=6)
    # สเกลบาร์ 5 กม. (ภาพรวม) หรือ 1 กม. (ภาพขยาย)
    bar_km = 5 if radius_km > 8 else 1
    bx, by = 20, img.height - 24
    ax.plot([bx, bx + bar_km * px_per_km], [by, by], color="black", lw=3)
    ax.text(bx, by - 8, f"{bar_km} กม.", fontsize=9, bbox=dict(boxstyle="round,pad=0.15", fc="white", ec="none"))
    ax.text(img.width - 6, img.height - 6, "© OpenStreetMap contributors", fontsize=7, ha="right", va="bottom",
            bbox=dict(boxstyle="round,pad=0.15", fc="white", ec="none", alpha=0.85))
    ax.set_xlim(0, img.width)
    ax.set_ylim(img.height, 0)
    ax.set_axis_off()
    ax.set_title(title, fontsize=12)


def main():
    province = sys.argv[1] if len(sys.argv) > 1 else "sakonnakhon"
    registry = json.load(open(os.path.join(_ROOT, "data", "province_station_registry.json"), encoding="utf-8"))
    registry = registry if isinstance(registry, list) else registry.get("provinces", registry)
    station = next(p for p in registry if p["province_en"] == province)

    qc_path = sorted(glob.glob(os.path.join(_ROOT, "models", "spatial_rep_qc_*.csv")))[-1]
    qc = pd.read_csv(qc_path)
    qc = qc[qc["province"] == province]
    if qc.empty:
        print(f"ไม่มีจุดของ {province} ใน {os.path.basename(qc_path)}")
        sys.exit(1)
    sensors = (qc.pivot_table(index=["source", "sensor_id", "name", "lat", "lon", "dist_km"], columns="window",
                              values="pass_qc", aggfunc="first").reset_index().sort_values("dist_km"))
    n_all = len(sensors)
    sensors = sensors[sensors["eval"].astype(bool)]  # ผู้ใช้ขอให้แสดงเฉพาะจุดที่ใช้ในผลหลัก
    n_used = len(sensors)

    fig, axes = plt.subplots(1, 2, figsize=(15, 7.8))
    draw_panel(axes[0], station, sensors, 21, 11, [3, 10, 20], False, "ภาพรวม รัศมี 20 กม.")
    draw_panel(axes[1], station, sensors, 6.3, 14, [1, 3, 5], True, "ขยายเขตเมือง รัศมี 6 กม. (ตัวเลข = รหัสเซนเซอร์)")

    legend = [
        Line2D([], [], marker="*", ls="", ms=16, mfc="#c2185b", mec="white", label="สถานีอ้างอิง (Air4Thai)"),
        Line2D([], [], marker="o", ls="", ms=9, mfc="#0a7d4f", mec="#0a7d4f", label="DustBoy ผ่าน QC ช่วงประเมิน"),
        Line2D([], [], marker="s", ls="", ms=9, mfc="#0a7d4f", mec="#0a7d4f", label="AirGradient ผ่าน QC ช่วงประเมิน"),
    ]
    fig.legend(handles=legend, loc="lower center", ncol=3, frameon=False, fontsize=10)
    fig.suptitle(f"จุดวัดรอบสถานี{station['province_th']}: ใช้ในผลหลัก {n_used} จุด "
                 f"(ผ่าน QC ช่วงประเมิน มี.ค.–เม.ย. 2026 จากทั้งหมด {n_all} จุด)", fontsize=14)
    fig.tight_layout(rect=(0, 0.05, 1, 0.95))

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out = os.path.join(_ROOT, "figures", f"spatial_rep_sensor_map_{province}_{ts}.png")
    fig.savefig(out, dpi=150)
    print(f"QC จาก: {os.path.relpath(qc_path, _ROOT)}")
    print(f"บันทึก: {os.path.relpath(out, _ROOT)}")


if __name__ == "__main__":
    main()
