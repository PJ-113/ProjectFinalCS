import csv
import json
import os
import pickle
import random
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeoutError
from datetime import timedelta
from functools import wraps
from urllib.parse import quote

import numpy as np
import pandas as pd
import psycopg2
import requests
from psycopg2.extras import execute_values
import urllib3
from apscheduler.schedulers.background import BackgroundScheduler
from flask import Flask, jsonify, redirect, request, send_from_directory, session
from werkzeug.security import check_password_hash, generate_password_hash
from google import genai
from google.genai import errors as genai_errors
from google.genai import types as genai_types
from pywebpush import WebPushException, webpush
from sklearn.metrics import r2_score


sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "scripts", "evaluation"))
from shap_analysis import get_shap_explanation

# ===== Config =====

LGB_MODEL_PATH = "models/lgb_pm25_multiprovince_residual_bagged_quantile_20260919_203455.pkl"
XGB_MODEL_PATH = "models/xgb_pm25_multiprovince_residual_bagged_quantile_20260919_203455.pkl"
CONFORMAL_LGB_PATH = "models/conformal_calibration_lgb_20260919_203455.csv"
CONFORMAL_XGB_PATH = "models/conformal_calibration_xgb_20260919_203455.csv"

MODEL_LGB = "lightgbm_pooled_v3"
MODEL_XGB = "xgboost_pooled_v3"
MODEL_NAIVE = "naive_fallback"
PROVINCE_REGISTRY_PATH = "data/province_station_registry.json"

USE_TIMESTAMP_OFFSET = True
OFFSET_FUTURE_TOLERANCE_H = 1
# เวลาภายในระบบ (datetime_utc) ใช้ต้นชั่วโมงของ OpenAQ (datetimeFrom) เหมือนตอนเทรน
# แต่ค่าแต่ละจุดเป็นค่าเฉลี่ยที่จบตอนท้ายชั่วโมง จึงบวกค่านี้ (1 ชม.) เฉพาะตอนแสดงเวลาให้ผู้ใช้
# ห้ามบวกกับเวลาที่ใช้สร้าง feature, ลง DB หรือ backfill ไม่งั้นข้อมูลตอนใช้งานจะเลื่อนไม่ตรงกับตอนเทรน
OPENAQ_DISPLAY_LABEL_SHIFT_H = 1
HIGH_POLLUTION_THRESHOLD = 37.5  # ค่าเดียวกันทุกจังหวัด (มาตรฐาน คพ. ไม่ใช่ค่าที่ผูกกับโมเดล)
# ต้องรัน `npm run build` ใน frontend/ ก่อน โฟลเดอร์นี้ถึงจะมี
FRONTEND_DIST = os.path.join(os.path.dirname(os.path.abspath(__file__)), "frontend", "dist")
DEBUG = True  # ใช้ค่าคงที่นี้เสมอ อย่าใช้ app.debug เพราะมันยังไม่ถูกตั้งจนกว่าจะเรียก app.run()
SIGMA_CRITICAL = 0.3
EXPLORATION_RATE = 0.2
MIN_R2_PAIRS = 15

CONFORMAL_ALPHA = 0.10


# ===== .env / Database config =====

def _load_env():
    """อ่านไฟล์ .env แล้วคืนเป็น dict

    ในนี้มีคีย์ API กับรหัสผ่านฐานข้อมูล ห้าม print หรือเขียนลง log เด็ดขาด"""
    env = {}
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")) as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip()
    return env


_ENV = _load_env()
# ไม่บังคับ: ถ้าไม่มีคีย์ _gemini_client จะเป็น None และสรุปวันนี้ใช้ Local LLM แทนได้
GEMINI_KEY = _ENV.get("GEMINI_KEY")
SECRET_KEY = _ENV["SECRET_KEY"]
OPENAQ_KEY = _ENV["OPENAQ_KEY"]
OPENAQ_HEADERS = {"X-API-Key": OPENAQ_KEY}

FIRMS_KEY = _ENV.get("FIRMS_KEY")

VAPID_PRIVATE_KEY_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), _ENV["VAPID_PRIVATE_KEY_PATH"])
VAPID_PUBLIC_KEY = _ENV["VAPID_PUBLIC_KEY"]
VAPID_CLAIMS_SUB = _ENV["VAPID_CLAIMS_SUB"]


# PostgreSQL: get_db_connection() เปิด connection ใหม่ทุกครั้งที่เรียก
POSTGRES_HOST = _ENV["POSTGRES_HOST"]
POSTGRES_PORT = _ENV["POSTGRES_PORT"]
POSTGRES_DB = _ENV["POSTGRES_DB"]
POSTGRES_USER = _ENV["POSTGRES_USER"]
POSTGRES_PASSWORD = _ENV["POSTGRES_PASSWORD"]


def get_db_connection():
    return psycopg2.connect(
        host=POSTGRES_HOST,
        port=POSTGRES_PORT,
        dbname=POSTGRES_DB,
        user=POSTGRES_USER,
        password=POSTGRES_PASSWORD,
    )

# ===== Flask app + model loading =====

# ไม่เปิด CORS: หน้าเว็บเสิร์ฟจาก origin เดียวกับ API และ dev server ของ Vite proxy /api มาที่นี่อยู่แล้ว
app = Flask(__name__)

app.config["SECRET_KEY"] = SECRET_KEY
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
# Secure เฉพาะตอนรันผ่าน HTTPS (HTTPS=1) ถ้าตั้งตอนรัน http ธรรมดา เบราว์เซอร์จะไม่ส่ง cookie กลับมา login ไม่ติด
app.config["SESSION_COOKIE_SECURE"] = os.environ.get("HTTPS") == "1"
app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(days=7)

# ทะเบียน 20 จังหวัด (เทรน 17 + zero-shot 3) สร้างจาก scripts/data/build_province_registry.py
with open(PROVINCE_REGISTRY_PATH, encoding="utf-8") as f:
    _registry = json.load(f)
PROVINCE_REGISTRY = _registry["provinces"]
PROVINCES_BY_SLUG = {p["province_en"]: p for p in PROVINCE_REGISTRY}
DEFAULT_PROVINCE = "khonkaen"
assert DEFAULT_PROVINCE in PROVINCES_BY_SLUG, f"{DEFAULT_PROVINCE} ต้องอยู่ใน province registry"

# โมเดล pooled ชุดเดียวใช้ทุกจังหวัด: {horizon 1..24: {quantile 0.05/0.5/0.95: model}}
with open(LGB_MODEL_PATH, "rb") as f:
    lgb_package = pickle.load(f)
with open(XGB_MODEL_PATH, "rb") as f:
    xgb_package = pickle.load(f)

MODELS = lgb_package["models"]
XGB_MODELS = xgb_package["models"]
FEATURE_COLS = lgb_package["feature_cols"]
assert FEATURE_COLS == xgb_package["feature_cols"], "feature_cols ของ LightGBM กับ XGBoost ต้องตรงกันเป๊ะ"
QUANTILES = lgb_package["quantiles"]  # [0.05, 0.5, 0.95]

USES_NEIGHBOR = any(c in FEATURE_COLS for c in ("pm25_neighbor_avg", "nb_trend_12h"))
USES_FIRE = "fire_hotspot_count_100km_24h" in FEATURE_COLS

_conformal_lgb_df = pd.read_csv(CONFORMAL_LGB_PATH)
_conformal_xgb_df = pd.read_csv(CONFORMAL_XGB_PATH)
CONFORMAL_QHAT = {
    MODEL_LGB: {int(r.horizon): float(r.q_hat) for r in _conformal_lgb_df.itertuples()},
    MODEL_XGB: {int(r.horizon): float(r.q_hat) for r in _conformal_xgb_df.itertuples()},
}

# ===== เติมข้อมูลของสถานีเป้าหมายที่เงียบ (Data Imputation, H-lite) =====

USE_TARGET_IMPUTATION = True
IMPUTATION_CONFIG_PATH = "models/imputation_h_lite_20260924_204956.json"
IMPUTATION_MIN_K = 3
IMPUTATION_MAX_K = 48

# ===== ตัววัดเวลาแต่ละขั้นของ get_forecast() =====
# ปิดไว้เป็นค่าเริ่มต้น เปิดเมื่ออยากดู log [timing] หาจุดที่ช้า
DEBUG_TIMING = False

# ===== ทางสำรองเมื่อดึง OpenAQ / Open-Meteo ไม่ได้ =====

USE_INPUT_FALLBACK = True
WEATHER_TTL_S = 600
WEATHER_CACHE_MAX_AGE_H = 2
WEATHER_CLIMATOLOGY_PATH = "models/weather_climatology_20260924_211741.json"
TARGET_FALLBACK_MAX_AGE_S = 6 * 3600
SERIES_DISK_CACHE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "runtime_cache")

# เกณฑ์ตามประกาศกรมควบคุมมลพิษ เรื่อง ดัชนีคุณภาพอากาศของประเทศไทย พ.ศ. 2566
# ประชาชนทั่วไปเริ่มต้องใส่หน้ากากที่ระดับส้ม (37.6) ประชาชนกลุ่มเสี่ยงเริ่มที่ระดับเหลือง (25.1)
# ประกาศถือกลุ่มเสี่ยงทุกกลุ่มเป็นกลุ่มเดียว จึงใช้ค่าเดียวกัน (37.5 - 12.5 = 25.0)
RISK_GROUP_THRESHOLD_OFFSET = {"ทั่วไป": 0.0, "เด็ก-ผู้สูงอายุ": -12.5, "มีโรคประจำตัว": -12.5}

ACTIVITY_INTENSITY_OFFSET = {"เบา": 0.0, "ปานกลาง": -5.0, "หนัก": -10.0}

RISK_SCORE_BREAKPOINTS = [(0, 0), (15, 20), (25, 40), (37.5, 60), (75, 80), (150, 100)]


def effective_threshold_for(risk_group):

    return HIGH_POLLUTION_THRESHOLD + RISK_GROUP_THRESHOLD_OFFSET.get(risk_group, 0.0)



def is_horizon_at_risk(predicted_pm25, risk_group):
    return predicted_pm25 > effective_threshold_for(risk_group)


def is_current_at_risk(latest_pm25, risk_group):

    return bool(latest_pm25 > effective_threshold_for(risk_group))


# เตือน "ใกล้ถึงช่วงเสี่ยงแล้ว" เมื่อชั่วโมงเสี่ยงที่ใกล้ที่สุดอยู่ภายในกี่ชั่วโมงข้างหน้า
# แยกจาก risk_horizons ซึ่งบอกแค่ว่ามีช่วงเสี่ยงสักจุดใน 24 ชม.
IMMINENT_HORIZON_H = 2


ACTIVE_HOURS_START_TH = 6
ACTIVE_HOURS_END_TH = 20


def find_best_time(forecast):
    """ชั่วโมงที่ค่าพยากรณ์ต่ำที่สุดใน 24 ชม. ข้างหน้า เฉพาะ 06:00-20:00 (ไม่มีชั่วโมงในช่วงนี้เลยใช้ทั้งหมด)

    คัดด้วย display_hour_thai (เวลาที่ผู้ใช้เห็น) ไม่ใช่ hour_thai ซึ่งน้อยกว่า 1 ชม.
    ไม่งั้นจุดที่โชว์เป็น 21:00 จะหลุดเข้ามาในช่วงนี้ด้วย"""
    active_hours = [f for f in forecast if ACTIVE_HOURS_START_TH <= f["display_hour_thai"] <= ACTIVE_HOURS_END_TH]
    return min(active_hours or forecast, key=lambda x: x["pm25"])


# ช่วงเวลาของวัน ใช้กับสรุปแนวโน้มรายวันเท่านั้น คิดจาก display_hour_thai (เวลาที่โชว์ผู้ใช้) ไม่ใช่ hour_thai ดิบ
# คนละเรื่องกับ ACTIVE_HOURS_START_TH/END_TH ข้างบน ซึ่งเป็นช่วงที่เหมาะจะออกไปทำกิจกรรม
DAILY_TREND_PERIODS = (
    ("เช้า", range(6, 12)),
    ("บ่าย", range(12, 18)),
    ("เย็น-กลางคืน", list(range(18, 24)) + list(range(0, 6))),
)


def classify_daily_trend(forecast, flat_threshold_ugm3=3.0):
    """หาช่วงของวันที่ฝุ่นสูงหรือต่ำกว่าช่วงอื่นชัดที่สุด

    เทียบค่าเฉลี่ยของแต่ละช่วงกับค่าเฉลี่ยของช่วงที่เหลือ ไม่ใช่กับค่าเฉลี่ยทั้งวัน เพราะช่วงเย็น-กลางคืนยาว 12 ชม.
    เป็นครึ่งหนึ่งของค่าเฉลี่ยทั้งวัน ถ้าเทียบแบบนั้น ส่วนต่างของช่วงนี้จะถูกหารครึ่ง เสียเปรียบช่วง 6 ชม.

    คืน (direction, period_label): direction เป็น "flat", "up" หรือ "down" ส่วน period_label คือช่วงที่ต่างมากที่สุด
    (None ถ้า flat) ใช้ทั้งตอนเขียน prompt และตอนตรวจว่าข้อความไม่พูดสวนทาง จึงต้องเรียกด้วยข้อมูลชุดเดียวกัน"""

    deviations = []
    for label, hours in DAILY_TREND_PERIODS:
        in_bucket = [f["pm25"] for f in forecast if f["display_hour_thai"] in hours]
        out_bucket = [f["pm25"] for f in forecast if f["display_hour_thai"] not in hours]
        if not in_bucket or not out_bucket:
            continue
        deviations.append((label, (sum(in_bucket) / len(in_bucket)) - (sum(out_bucket) / len(out_bucket))))

    if not deviations:
        return "flat", None

    label, dev = max(deviations, key=lambda d: abs(d[1]))
    if abs(dev) < flat_threshold_ugm3:
        return "flat", None
    return ("up" if dev > 0 else "down"), label


_THAI_MONTHS_ABBR = ("ม.ค.", "ก.พ.", "มี.ค.", "เม.ย.", "พ.ค.", "มิ.ย.",
                     "ก.ค.", "ส.ค.", "ก.ย.", "ต.ค.", "พ.ย.", "ธ.ค.")


def trend_day_info(base_time_utc, trend_period):
    """ช่วงเวลาของแนวโน้มตกวันไหน คืน {"rel": "today"|"tomorrow", "date": "YYYY-MM-DD"}

    พยากรณ์ครอบคลุม 24 ชม. ถัดจาก base_time_utc ช่วง "บ่าย" ที่พยากรณ์ตอน 16:00 จึงเป็นบ่ายพรุ่งนี้
    ใช้เวลาแสดงผลแบบเดียวกับ display_hour_thai ช่วงที่คร่อมสองวันเลือกวันที่มีชั่วโมงในช่วงนั้นมากกว่า
    (เท่ากันเลือกวันแรก)"""
    hours = dict(DAILY_TREND_PERIODS).get(trend_period)
    if hours is None or base_time_utc is None:
        return None
    base = pd.Timestamp(base_time_utc)
    if base.tzinfo is None:
        base = base.tz_localize("UTC")
    shift = pd.Timedelta(hours=OPENAQ_DISPLAY_LABEL_SHIFT_H)
    anchor_date = (base + shift).tz_convert("Asia/Bangkok").date()
    counts = {}
    for h in range(1, 25):
        t = (base + pd.Timedelta(hours=h) + shift).tz_convert("Asia/Bangkok")
        if t.hour in hours:
            counts[t.date()] = counts.get(t.date(), 0) + 1
    if not counts:
        return None
    day = sorted(counts, key=lambda d: (-counts[d], d))[0]
    rel = "today" if day == anchor_date else ("tomorrow" if (day - anchor_date).days == 1 else None)
    return {"rel": rel, "date": day.isoformat()} if rel else None


def trend_day_text_th(info):
    """ข้อความบอกวันของแนวโน้ม เช่น "พรุ่งนี้ (11 ธ.ค.)" ต้องตรงกับ formatTrendDay ใน frontend/src/notifications.js"""
    if not info:
        return ""
    d = pd.Timestamp(info["date"])
    word = "วันนี้" if info["rel"] == "today" else "พรุ่งนี้"
    return f"{word} ({d.day} {_THAI_MONTHS_ABBR[d.month - 1]})"


def trend_period_horizons(base_time_utc, trend_period):
    """horizon (1..24) ที่เวลาแสดงผลอยู่ในช่วงของแนวโน้ม ใช้วิธีเดียวกับ trend_day_info"""
    hours = dict(DAILY_TREND_PERIODS).get(trend_period)
    if hours is None or base_time_utc is None:
        return []
    base = pd.Timestamp(base_time_utc)
    if base.tzinfo is None:
        base = base.tz_localize("UTC")
    shift = pd.Timedelta(hours=OPENAQ_DISPLAY_LABEL_SHIFT_H)
    return [h for h in range(1, 25)
            if (base + pd.Timedelta(hours=h) + shift).tz_convert("Asia/Bangkok").hour in hours]


def trend_period_at_risk(base_time_utc, trend_period, risk_horizons):
    """ช่วงที่ "ฝุ่นจะลดลง" ยังมีชั่วโมงที่เกินเกณฑ์ของกลุ่มเสี่ยงอยู่ไหม

    แนวโน้มเทียบกับช่วงอื่นของวัน ไม่ได้เทียบกับเกณฑ์ ช่วงที่ลดลงจึงอาจยังเกินเกณฑ์อยู่
    ใช้ risk_horizons ชุดเดียวกับคำเตือน ข้อความแนวโน้มจะได้ไม่ขัดกับคำเตือน"""
    if not risk_horizons:
        return False
    at_risk = set(risk_horizons)
    return any(h in at_risk for h in trend_period_horizons(base_time_utc, trend_period))


def improving_trend_text_th(trend_period, trend_day=None, at_risk=False):
    """ต้องตรงกับ buildImprovingTrendMessage ใน frontend/src/notifications.js"""
    day = trend_day_text_th(trend_day)
    when = f"แนวโน้มช่วง{trend_period}{day} " if day else f"แนวโน้มช่วง{trend_period}"
    return when + ("ฝุ่นจะลดลงเล็กน้อย แต่ยังสูงกว่าเกณฑ์" if at_risk else "ฝุ่นจะลดลง")


def compute_risk_score(pm25, risk_group, activity):

    effective_pm25 = pm25 - RISK_GROUP_THRESHOLD_OFFSET.get(risk_group, 0.0) - ACTIVITY_INTENSITY_OFFSET.get(activity, 0.0)
    cap = RISK_SCORE_BREAKPOINTS[-1][0]
    clamped = max(0.0, min(effective_pm25, cap))
    score = RISK_SCORE_BREAKPOINTS[-1][1]
    for (x0, y0), (x1, y1) in zip(RISK_SCORE_BREAKPOINTS, RISK_SCORE_BREAKPOINTS[1:]):
        if clamped <= x1:
            score = y0 + (y1 - y0) * (clamped - x0) / (x1 - x0)
            break
    return {
        "score": round(score),
        "level": _classify_pm25_level(effective_pm25),
        "effective_pm25": round(effective_pm25, 1),
    }


# ===== Dynamic Routing =====

def compute_missing_ratio(feature_row):

    n_missing = int(feature_row[FEATURE_COLS].isna().sum().sum())
    return n_missing / len(FEATURE_COLS)


def compute_rolling_r2(model_name, horizon, province, N=24):

    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute(
        """SELECT predicted_pm25, actual_pm25
           FROM prediction_log
           WHERE model_used = %s AND horizon = %s AND province = %s AND actual_pm25 IS NOT NULL
           ORDER BY target_time_utc DESC
           LIMIT %s""",
        (model_name, horizon, province, N),
    )
    rows = cur.fetchall()
    cur.close()
    conn.close()

    if len(rows) < MIN_R2_PAIRS:
        return None

    y_pred = [r[0] for r in rows]
    y_true = [r[1] for r in rows]
    return r2_score(y_true, y_pred)


ROLLING_R2_MODELS = (MODEL_XGB, MODEL_LGB)


def fetch_rolling_r2_lookup(province, N=24):

    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute(
        """SELECT model_used, horizon, predicted_pm25, actual_pm25
           FROM (
               SELECT model_used, horizon, predicted_pm25, actual_pm25,
                      ROW_NUMBER() OVER (PARTITION BY model_used, horizon ORDER BY target_time_utc DESC) AS rn
               FROM prediction_log
               WHERE province = %s AND actual_pm25 IS NOT NULL AND model_used = ANY(%s)
           ) sub
           WHERE rn <= %s""",
        (province, list(ROLLING_R2_MODELS), N),
    )
    rows = cur.fetchall()
    cur.close()
    conn.close()

    grouped = {}
    for model_used, horizon, predicted, actual in rows:
        grouped.setdefault((model_used, horizon), []).append((predicted, actual))

    lookup = {}
    for model_used in ROLLING_R2_MODELS:
        for h in range(1, 25):
            pairs = grouped.get((model_used, h), [])
            if len(pairs) < MIN_R2_PAIRS:
                lookup[(model_used, h)] = None
            else:
                y_pred = [p[0] for p in pairs]
                y_true = [p[1] for p in pairs]
                lookup[(model_used, h)] = r2_score(y_true, y_pred)
    return lookup


def select_model(feature_row, horizon, province, r2_lookup, force_naive=False):

    if force_naive or compute_missing_ratio(feature_row) > SIGMA_CRITICAL:
        return MODEL_NAIVE

    r2_xgb = r2_lookup.get((MODEL_XGB, horizon))
    r2_lgb = r2_lookup.get((MODEL_LGB, horizon))

    if r2_xgb is None and r2_lgb is None:
        return random.choice([MODEL_XGB, MODEL_LGB])
    elif r2_xgb is None:
        return MODEL_XGB if random.random() < EXPLORATION_RATE else MODEL_LGB
    elif r2_lgb is None:
        return MODEL_LGB if random.random() < EXPLORATION_RATE else MODEL_XGB
    else:
        return MODEL_XGB if r2_xgb > r2_lgb else MODEL_LGB


# ===== Database schema =====
# init_db() สร้างแค่ตารางพื้นฐาน คอลัมน์ที่เพิ่มทีหลัง (เช่น role, home_province, province, pm25_lo/hi)
# อยู่ในฟังก์ชัน migrate_* ข้างล่าง ซึ่งรัน ALTER TABLE ... ADD COLUMN IF NOT EXISTS ทุกครั้งที่แอปเริ่ม
# ต้องแยกแบบนี้เพราะ DB จริงมีตารางอยู่แล้ว ใส่คอลัมน์ใหม่ใน CREATE TABLE IF NOT EXISTS จะไม่มีผล

def init_db():
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS prediction_log (
            id SERIAL PRIMARY KEY,
            predicted_at_utc TEXT NOT NULL,
            target_time_utc TEXT NOT NULL,
            horizon INTEGER NOT NULL,
            predicted_pm25 DOUBLE PRECISION NOT NULL,
            actual_pm25 DOUBLE PRECISION,
            model_used TEXT DEFAULT 'lightgbm',
            source TEXT DEFAULT 'live',
            actual_pm25_calibrated DOUBLE PRECISION,
            UNIQUE(predicted_at_utc, horizon)
        )
    """)

    # NLG รายวัน สร้างวันละครั้งต่อจังหวัดต่อกลุ่มเสี่ยง ในรอบรายชั่วโมงแรกตั้งแต่ DAILY_NLG_START_HOUR (05:00 น. เวลาไทย)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS daily_nlg_log (
            id SERIAL PRIMARY KEY,
            date_thai TEXT NOT NULL UNIQUE,
            daily_avg_pm25 DOUBLE PRECISION,
            explanation_text TEXT,
            used_fallback BOOLEAN,
            generated_at_utc TEXT
        )
    """)

    # สรุปวันนี้ฉบับ Local LLM เก็บคู่กับฉบับ Gemini ไว้เปรียบเทียบ แยกจาก daily_nlg_log
    # จะได้ไม่ต้องแก้ UNIQUE เดิม และข้อความสองฉบับไม่ปนกัน
    cur.execute("""
        CREATE TABLE IF NOT EXISTS daily_nlg_local_log (
            id SERIAL PRIMARY KEY,
            date_thai TEXT NOT NULL,
            risk_group TEXT NOT NULL,
            province TEXT NOT NULL,
            daily_avg_pm25 DOUBLE PRECISION,
            explanation_text TEXT,
            used_fallback BOOLEAN,
            generated_at_utc TEXT,
            llm_model TEXT,
            nlg_inputs JSONB,
            UNIQUE (date_thai, risk_group, province)
        )
    """)

    # ค่าฝุ่นจริงล่าสุดของแต่ละรอบ ใช้กับ /api/notifications เก็บแค่ latest_pm25
    # ส่วนช่วงเสี่ยงคำนวณตอน query โดย join กับ prediction_log (recorded_at_utc = predicted_at_utc)
    # ไม่เก็บช่วงเสี่ยงไว้ตรงๆ เพราะมันขึ้นกับกลุ่มเสี่ยงของผู้ใช้ เก็บไว้ค่าเดียวจะผิดสำหรับกลุ่มอื่น
    cur.execute("""
        CREATE TABLE IF NOT EXISTS notification_log (
            id SERIAL PRIMARY KEY,
            recorded_at_utc TEXT NOT NULL UNIQUE,
            latest_pm25 DOUBLE PRECISION NOT NULL
        )
    """)

    # risk_group เก็บเป็นข้อความไทยตรงๆ (คีย์เดียวกับ _USER_GROUP_TONE) ใช้กำหนดโทนของ NLG รายวัน
    # และเกณฑ์เตือน (RISK_GROUP_THRESHOLD_OFFSET, effective_threshold_for())
    cur.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id SERIAL PRIMARY KEY,
            email TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            risk_group TEXT NOT NULL DEFAULT 'ทั่วไป',
            age INTEGER,
            created_at TEXT NOT NULL
        )
    """)

    # Web Push subscription: endpoint ใช้ระบุเครื่อง (unique) ส่วน user_id เป็น null ได้ถ้าเป็น guest
    # province ถูกตั้งตอนสมัคร ไม่ได้ตาม home_province อัตโนมัติ (guest ไม่มี home_province อยู่แล้ว)
    # push_dedup_state จำค่าที่ส่งไปล่าสุดของแต่ละเงื่อนไข กันส่งซ้ำทุกรอบ scheduler
    cur.execute("""
        CREATE TABLE IF NOT EXISTS push_subscriptions (
            id SERIAL PRIMARY KEY,
            endpoint TEXT NOT NULL UNIQUE,
            p256dh TEXT NOT NULL,
            auth TEXT NOT NULL,
            user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
            province TEXT NOT NULL,
            created_at TEXT NOT NULL,
            push_dedup_state JSONB NOT NULL DEFAULT '{}'::jsonb
        )
    """)

    # ประวัติการส่ง Web Push ทุกครั้ง ทั้งสำเร็จและไม่สำเร็จ
    # ประวัติในแอปคำนวณย้อนหลังได้จาก notification_log/prediction_log แต่ push ทำไม่ได้ เพราะขึ้นกับว่าตอนนั้น
    # ใครสมัครอยู่ อยู่กลุ่มไหน และ dedup state เป็นอะไร จึงต้องจดตอนส่ง
    # ไม่เก็บ endpoint/p256dh/auth เพราะเอา endpoint ไปส่ง push ถึงเครื่องนั้นได้
    # ไม่ใช้ FK เพราะ subscription ถูกลบได้ (404/410) แต่ log ต้องอยู่ต่อ
    cur.execute("""
        CREATE TABLE IF NOT EXISTS push_log (
            id SERIAL PRIMARY KEY,
            sent_at_utc TEXT NOT NULL,
            source TEXT NOT NULL,
            province TEXT NOT NULL,
            subscription_id INTEGER,
            user_id INTEGER,
            risk_group TEXT,
            condition TEXT NOT NULL,
            dedup_value TEXT,
            title TEXT NOT NULL,
            body TEXT NOT NULL,
            recorded_at_utc TEXT,
            success BOOLEAN NOT NULL,
            status_code INTEGER,
            error_type TEXT
        )
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_push_log_sent_at ON push_log (sent_at_utc)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_push_log_province ON push_log (province)")

    # ค่า PM2.5 รายชั่วโมงจาก OpenAQ /hours สำหรับหน้าย้อนหลัง (/api/pm25/history) เติมตอนมีคนเปิดหน้า
    # ไม่ใช้ prediction_log.actual_pm25 เพราะมีเฉพาะชั่วโมงที่แอปเปิดอยู่ หลายวันขาด
    # hour_utc = period.datetimeFrom ตรงๆ ป้ายเวลาที่โชว์ผู้ใช้บวก OPENAQ_DISPLAY_LABEL_SHIFT_H ตอนรวมรายวัน
    cur.execute("""
        CREATE TABLE IF NOT EXISTS pm25_hourly_history (
            province TEXT NOT NULL,
            hour_utc TIMESTAMPTZ NOT NULL,
            pm25 DOUBLE PRECISION NOT NULL,
            fetched_at_utc TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (province, hour_utc)
        )
    """)
    # ค่าพยากรณ์ของทั้ง LGB และ XGB บน feature row เดียวกัน (shadow) ไว้เทียบสองโมเดลบนคู่ข้อมูลเดียวกัน
    # prediction_log มีแค่โมเดลที่ถูกเลือก ตารางนี้ select_model() ไม่อ่าน จึงไม่กระทบการเลือกโมเดล
    # ค่าจริงไม่เก็บที่นี่ ตอนวิเคราะห์ join prediction_log.actual_pm25 ด้วย (province, predicted_at_utc, horizon)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS prediction_shadow_log (
            id SERIAL PRIMARY KEY,
            predicted_at_utc TEXT NOT NULL,
            target_time_utc TEXT NOT NULL,
            horizon INTEGER NOT NULL,
            province TEXT NOT NULL,
            model_used TEXT NOT NULL,
            lgb_p50 DOUBLE PRECISION NOT NULL,
            lgb_lo DOUBLE PRECISION NOT NULL,
            lgb_hi DOUBLE PRECISION NOT NULL,
            xgb_p50 DOUBLE PRECISION NOT NULL,
            xgb_lo DOUBLE PRECISION NOT NULL,
            xgb_hi DOUBLE PRECISION NOT NULL,
            logged_at_utc TIMESTAMPTZ NOT NULL DEFAULT now(),
            UNIQUE (predicted_at_utc, horizon, province)
        )
    """)
    conn.commit()
    cur.close()
    conn.close()


init_db()


# ===== User accounts (auth) =====

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MIN_PASSWORD_LENGTH = 8


def _public_user(row):
    """แปลงแถวจาก DB เป็นข้อมูลผู้ใช้ที่ส่งให้หน้าเว็บได้ ต้องไม่มี password_hash ติดไปด้วย"""
    return {
        "id": row[0],
        "email": row[1],
        "risk_group": row[2],
        "age": row[3],
        "created_at": row[4],
        "role": row[5],
        "home_province": row[6],
    }


def get_user_by_email(email):
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute(
        "SELECT id, email, risk_group, age, created_at, role, home_province FROM users WHERE email = %s",
        (email,),
    )
    row = cur.fetchone()
    cur.close()
    conn.close()
    return _public_user(row) if row else None


def get_user_by_email_with_hash(email):
    """เหมือน get_user_by_email() แต่ได้ password_hash มาด้วย ใช้แค่ตอน login กับเปลี่ยนรหัสผ่าน"""
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute(
        "SELECT id, email, risk_group, age, created_at, role, home_province, password_hash FROM users WHERE email = %s",
        (email,),
    )
    row = cur.fetchone()
    cur.close()
    conn.close()
    if row is None:
        return None
    return {**_public_user(row[:7]), "password_hash": row[7]}


def get_user_by_id(user_id):
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute(
        "SELECT id, email, risk_group, age, created_at, role, home_province FROM users WHERE id = %s",
        (user_id,),
    )
    row = cur.fetchone()
    cur.close()
    conn.close()
    return _public_user(row) if row else None


def create_user(email, password_hash, risk_group, age, home_province=None):
    conn = get_db_connection()
    cur = conn.cursor()
    created_at = pd.Timestamp.now(tz="UTC").isoformat()
    cur.execute(
        """INSERT INTO users (email, password_hash, risk_group, age, created_at, home_province)
           VALUES (%s, %s, %s, %s, %s, %s) RETURNING id""",
        (email, password_hash, risk_group, age, created_at, home_province),
    )
    user_id = cur.fetchone()[0]
    conn.commit()
    cur.close()
    conn.close()
    return user_id


def update_user_profile(user_id, risk_group, age, home_province=None):
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute(
        "UPDATE users SET risk_group = %s, age = %s, home_province = %s WHERE id = %s",
        (risk_group, age, home_province, user_id),
    )
    conn.commit()
    cur.close()
    conn.close()


def update_user_password(user_id, new_password_hash):
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("UPDATE users SET password_hash = %s WHERE id = %s", (new_password_hash, user_id))
    conn.commit()
    cur.close()
    conn.close()


def login_required(view_func):
    @wraps(view_func)
    def wrapper(*args, **kwargs):
        if "user_id" not in session:
            return jsonify({"error": "กรุณาเข้าสู่ระบบ"}), 401
        return view_func(*args, **kwargs)
    return wrapper


def admin_required(view_func):
    """ให้เฉพาะผู้ใช้ role "admin" เรียก route นี้ได้ ตรวจที่ server ด้วย เพราะ route guard ของ Vue
    กันได้แค่การเปิดหน้า ใครรู้ URL ก็เรียก API ตรงได้
    ไม่ได้ล็อกอิน -> 401, session ชี้ไปผู้ใช้ที่ไม่มีแล้ว -> ล้าง session แล้ว 401, ไม่ใช่ admin -> 403"""
    @wraps(view_func)
    def wrapper(*args, **kwargs):
        if "user_id" not in session:
            return jsonify({"error": "กรุณาเข้าสู่ระบบ"}), 401
        user = get_user_by_id(session["user_id"])
        if user is None:
            session.clear()
            return jsonify({"error": "กรุณาเข้าสู่ระบบ"}), 401
        if user["role"] != "admin":
            return jsonify({"error": "ไม่มีสิทธิ์เข้าถึง"}), 403
        return view_func(*args, **kwargs)
    return wrapper


# ===== Live data fetching (OpenAQ + Open-Meteo) =====

class _CircuitBreaker:


    def __init__(self, name, threshold, cooldown_s, probe_after_open=False):
        self.name, self.threshold, self.cooldown_s = name, threshold, cooldown_s
        # probe_after_open: พอพักครบแล้ว ถ้าครั้งแรกที่ลองยังล้มเหลว ให้เปิดวงจรอีกรอบทันที
        # ไม่ต้องรอล้มเหลวครบ threshold ใหม่ (สำเร็จเมื่อไหร่ success() รีเซ็ตตัวนับเป็น 0)
        self.probe_after_open = probe_after_open
        self._fails, self._open_until = 0, 0.0

    def allow(self):
        return time.monotonic() >= self._open_until

    def success(self):
        self._fails = 0

    def failure(self):
        self._fails += 1
        if self._fails >= self.threshold:
            self._open_until = time.monotonic() + self.cooldown_s
            self._fails = self.threshold - 1 if self.probe_after_open else 0
            print(f"[{self.name}] ล้มเหลวต่อเนื่อง {self.threshold} ครั้ง — พักการเรียก {self.cooldown_s}s ใช้ cache/ทางสำรองแทน")


# OpenAQ: นับล้มเหลว 1 ครั้งเมื่อ /measurements และ /hours พลาดทั้งคู่ ครบ 2 ครั้งเปิดวงจรพัก 5 นาที
# ไม่ตั้งไว้ที่ 1 ครั้ง เพราะเซนเซอร์ตัวเดียวเสียจะพาทุกจังหวัดหยุดดึง ระหว่างพักใช้ cache ไม่เกิน 6 ชม. แทน
_OPENAQ_BREAKER = _CircuitBreaker("openaq", threshold=2, cooldown_s=300, probe_after_open=True)
_WEATHER_BREAKER = _CircuitBreaker("open-meteo", threshold=5, cooldown_s=60)

# งบเวลาดึง PM2.5 ของ 1 จังหวัดสำหรับหน้าพยากรณ์ ใช้ใน fetch_series_from_openaq() เมื่อ USE_INPUT_FALLBACK เปิดอยู่
# ตอนปกติ OpenAQ ตอบใน 1-2.5 วินาที /measurements ได้ 12 วินาทีจึงยังลองซ้ำได้ 2-3 ครั้ง
# เวลาที่เหลือจนครบ 20 วินาทียกให้ /hours หน้าย้อนหลังไม่ใช้งบนี้ (deadline=None)
OPENAQ_SERIES_BUDGET_S = 20
OPENAQ_MEASUREMENTS_BUDGET_S = 12
OPENAQ_MIN_ATTEMPT_S = 3  # เวลาเหลือน้อยกว่านี้ไม่ยิงใหม่ (ยิงไปก็ไม่ทันได้คำตอบ)


def _openaq_get(kind, sensor_id, params, attempts, timeout=15, deadline=None):
    """เรียก OpenAQ /v3/sensors/{id}/{kind}

    เจอ 429, 5xx หรือเน็ตหลุดจะรอแล้วลองใหม่ ส่วน 4xx อื่นโยน error ทันที ลองครบแล้วยังไม่สำเร็จจะโยน RuntimeError
    deadline (เวลาแบบ time.monotonic()) จำกัดเวลารวม: timeout แต่ละครั้งไม่เกินเวลาที่เหลือ และหยุดลองเมื่อเหลือ
    ไม่ถึง OPENAQ_MIN_ATTEMPT_S หรือเมื่อรอก่อนลองใหม่แล้วจะเลย deadline ไม่ใส่ deadline = ไม่จำกัดเวลารวม"""
    _t0 = time.perf_counter() if DEBUG_TIMING else None
    for attempt in range(attempts):
        req_timeout = timeout
        if deadline is not None:
            remaining = deadline - time.monotonic()
            if remaining < OPENAQ_MIN_ATTEMPT_S:
                break
            req_timeout = min(timeout, remaining)
        try:
            r = requests.get(f"https://api.openaq.org/v3/sensors/{sensor_id}/{kind}",
                              headers=OPENAQ_HEADERS, params=params, timeout=req_timeout)
        except requests.exceptions.RequestException:
            r = None
        if r is not None:
            if not (r.status_code == 429 or r.status_code >= 500):
                r.raise_for_status()
                if DEBUG_TIMING and attempt > 0:
                    print(f"[timing] _openaq_get {kind} sensor {sensor_id}: สำเร็จหลัง retry {attempt} ครั้ง "
                          f"({time.perf_counter() - _t0:.2f}s)")
                return r
        if attempt < attempts - 1:
            if deadline is not None and time.monotonic() + 2 ** attempt >= deadline:
                break
            time.sleep(2 ** attempt)
    if DEBUG_TIMING:
        print(f"[timing] _openaq_get {kind} sensor {sensor_id}: ล้มเหลวทั้งหมด {attempts} ครั้ง "
              f"({time.perf_counter() - _t0:.2f}s)")
    raise RuntimeError(f"ดึง pm25 จาก OpenAQ ({kind}) ไม่สำเร็จหลัง retry (sensor {sensor_id})")


# ===== กรองค่า PM2.5 ผิดปกติจากเซนเซอร์แบบ real-time =====
# False = ไม่กรองค่าผิดปกติ: PM2.5 ตัดแค่ค่า null และไม่เช็กช่วงค่าอากาศ
USE_OUTLIER_FILTER = True

PM25_HARD_MIN = 0.0
PM25_HARD_MAX = 1500.0  # ดักแค่ค่าพังอย่าง -999/9999 ไม่ใช่เพดานของฝุ่น ค่าจริงต้องผ่านด่านนี้ได้เสมอ
                         # ค่าจริงสูงสุดที่เคยเจอคือ 226.4 ที่บึงกาฬ 2026-04-17 05:00 UTC (หมอกควันจริง ไม่ใช่เซนเซอร์เสีย)
PM25_SPIKE_REVERT_THRESHOLD = 15.0  # ค่าที่กระโดดห่างจากทั้งชั่วโมงก่อนและหลังเกินค่านี้ แต่ชั่วโมงก่อนกับหลังใกล้กัน
                                     # (ขึ้นแล้วตกกลับทันที) ถือเป็นเซนเซอร์เพี้ยน ทดสอบกับข้อมูล 20 จังหวัด 363,306 แถว
                                     # ค่า 12-25 ได้ผลเท่ากัน: จับได้ 2 จุดที่ขอนแก่น (~18 -> ~55 -> ~17) และไม่โดน
                                     # หมอกควันจริงที่บึงกาฬ ซึ่งลดลงช้าๆ ไม่ได้ตกกลับทันที เลือก 15 เพราะอยู่กลางช่วงนี้
PM25_ANCHOR_JUMP_MULTIPLIER = 8.0
PM25_ANCHOR_JUMP_FLOOR = 150.0
_OUTLIER_NEIGHBOR_MAX_GAP_H = 2.0


def _filter_pm25_outliers(df):
    """ตัดค่า PM2.5 ที่น่าจะมาจากเซนเซอร์เพี้ยนออกก่อนเอาไปพยากรณ์

    ค่าที่ตัดจะถูกตั้งเป็น NaN แล้วให้ผู้เรียก dropna เอง ฟังก์ชันนี้ไม่ลบแถว
    ตั้งใจให้ตัดน้อยไว้ก่อน ไม่แน่ใจก็ปล่อยผ่าน เพราะเป็นระบบเตือนสุขภาพ ตัดฝุ่นที่พุ่งขึ้นจริงทิ้งไป
    เสียหายกว่าปล่อยค่าเพี้ยนหลุดมาบ้าง

    ตรวจ 3 แบบ
    1) ค่าอยู่นอกช่วง PM25_HARD_MIN ถึง PM25_HARD_MAX ตรวจทุกแถวรวมแถวล่าสุด
    2) จุดเดียวที่กระโดดแล้วกลับลงมา ตรวจเฉพาะแถวกลางที่มีข้อมูลทั้งก่อนและหลังห่างไม่เกิน 2 ชม.
       ถ้าต่างจากทั้งสองข้างเกิน PM25_SPIKE_REVERT_THRESHOLD แต่สองข้างใกล้กันเอง ถือว่าเพี้ยน
       ถ้าฝุ่นขึ้นจริงมันจะค้างอยู่หลายชั่วโมง ไม่ตกกลับในชั่วโมงถัดไป
    3) แถวล่าสุดกระโดดสูงผิดปกติ แถวนี้ไม่มีชั่วโมงถัดไปให้เช็ค จึงตัดเฉพาะเมื่อค่าก่อนหน้าต่ำกว่า 150
       และค่าล่าสุดเกินทั้ง 150 และ 8 เท่าของค่าก่อนหน้า (PM25_ANCHOR_JUMP_FLOOR/MULTIPLIER)
       ถ้าค่าก่อนหน้าก็สูงอยู่แล้ว ถือว่าฝุ่นขึ้นต่อเนื่องจริง

    ข้อจำกัด: ค่าที่ผิดแต่ดูไม่แปลก เช่นเซนเซอร์ค้างค่าเดิม หรือคลาดไปไม่มาก จะหลุดผ่านไปได้
    ถ้าไม่มีข้อมูลจากที่อื่นมาเทียบก็จับไม่ได้อยู่แล้ว"""
    df = df.copy()
    pm25 = df["pm25"].to_numpy(dtype=float)
    n = len(df)
    flagged = (pm25 < PM25_HARD_MIN) | (pm25 > PM25_HARD_MAX)

    if n >= 3:
        gap_h = df["datetime_utc"].diff().dt.total_seconds().to_numpy() / 3600.0
        for i in range(1, n - 1):
            if flagged[i] or gap_h[i] > _OUTLIER_NEIGHBOR_MAX_GAP_H or gap_h[i + 1] > _OUTLIER_NEIGHBOR_MAX_GAP_H:
                continue
            prev_v, cur_v, next_v = pm25[i - 1], pm25[i], pm25[i + 1]
            if (abs(cur_v - prev_v) > PM25_SPIKE_REVERT_THRESHOLD and
                    abs(cur_v - next_v) > PM25_SPIKE_REVERT_THRESHOLD and
                    abs(prev_v - next_v) <= PM25_SPIKE_REVERT_THRESHOLD):
                flagged[i] = True

    if n >= 2 and not flagged[n - 1]:
        gap_last_h = (df["datetime_utc"].iloc[-1] - df["datetime_utc"].iloc[-2]).total_seconds() / 3600.0
        if gap_last_h <= _OUTLIER_NEIGHBOR_MAX_GAP_H:
            prev_v, last_v = pm25[n - 2], pm25[n - 1]
            if (prev_v < PM25_ANCHOR_JUMP_FLOOR and
                    last_v > max(PM25_ANCHOR_JUMP_FLOOR, PM25_ANCHOR_JUMP_MULTIPLIER * prev_v)):
                flagged[n - 1] = True

    n_flagged = int(flagged.sum())
    if n_flagged:
        print(f"[openaq] กรองค่า PM2.5 ผิดปกติทิ้ง {n_flagged} จุด จาก {n} แถว")
        df.loc[flagged, "pm25"] = np.nan
    return df


def fetch_recent_pm25_openaq(sensor_id, hours_back=72, offset_hours=0, deadline=None):

    end = pd.Timestamp.now(tz="UTC")
    offset = pd.Timedelta(hours=offset_hours)
    start = end - pd.Timedelta(hours=hours_back)
    params = {"datetime_from": (start - offset).isoformat(), "datetime_to": end.isoformat(), "limit": 1000}

    r = _openaq_get("measurements", sensor_id, params, attempts=5, deadline=deadline)

    results = r.json().get("results", [])
    df = pd.DataFrame([{"datetime_utc": rr["period"]["datetimeFrom"]["utc"], "pm25": rr["value"]} for rr in results])
    if df.empty:
        return df
    df["datetime_utc"] = pd.to_datetime(df["datetime_utc"], utc=True)
    df = df.dropna(subset=["pm25"]).drop_duplicates(subset=["datetime_utc"]).sort_values("datetime_utc").reset_index(drop=True)
    if USE_OUTLIER_FILTER:
        df = _filter_pm25_outliers(df).dropna(subset=["pm25"]).reset_index(drop=True)
    if offset_hours and not df.empty:
        shifted_max = df["datetime_utc"].max() + offset
        if shifted_max > end + pd.Timedelta(hours=OFFSET_FUTURE_TOLERANCE_H):
            print(f"[openaq] sensor {sensor_id}: หลังบวก offset {offset_hours}h ข้อมูลล้ำอนาคต -> OpenAQ น่าจะแก้ป้ายเวลาแล้ว ทิ้ง offset "
                  f"(รัน scripts/data/annotate_registry_timestamp_offset.py ใหม่)")
        else:
            df["datetime_utc"] = df["datetime_utc"] + offset
    return df


def fetch_recent_pm25_openaq_hours(sensor_id, hours_back=72, deadline=None):

    end = pd.Timestamp.now(tz="UTC")
    params = {"datetime_from": (end - pd.Timedelta(hours=hours_back)).isoformat(), "datetime_to": end.isoformat(), "limit": 1000}
    r = _openaq_get("hours", sensor_id, params, attempts=3, deadline=deadline)
    results = r.json().get("results", [])
    df = pd.DataFrame([{"datetime_utc": rr["period"]["datetimeFrom"]["utc"], "pm25": rr["value"]} for rr in results])
    if df.empty:
        return df
    df["datetime_utc"] = pd.to_datetime(df["datetime_utc"], utc=True)
    df = df.dropna(subset=["pm25"]).drop_duplicates(subset=["datetime_utc"]).sort_values("datetime_utc").reset_index(drop=True)
    if USE_OUTLIER_FILTER:
        df = _filter_pm25_outliers(df).dropna(subset=["pm25"]).reset_index(drop=True)
    return df


OPENAQ_PAGE_LIMIT = 1000
HISTORY_MAX_PAGES = 4  # 91 วัน = 2,184 ชม. ใช้ 3 หน้า เผื่อไว้ 1


def fetch_pm25_hours_range(sensor_id, start, end, max_pages=HISTORY_MAX_PAGES):
    """ดึงค่ารายชั่วโมงช่วงยาวจาก OpenAQ /hours ให้หน้าย้อนหลัง

    วนหน้าละ OPENAQ_PAGE_LIMIT แถวจนได้หน้าที่ไม่เต็ม ตัว fetch_recent_pm25_openaq_hours() ดึงแค่หน้าเดียว
    จึงใช้กับ 90 วันไม่ได้ ป้ายเวลาของ /hours ถูกอยู่แล้ว ไม่ต้องบวก openaq_timestamp_offset_hours"""
    records = []
    for page in range(1, max_pages + 1):
        params = {"datetime_from": start.isoformat(), "datetime_to": end.isoformat(),
                  "limit": OPENAQ_PAGE_LIMIT, "page": page}
        r = _openaq_get("hours", sensor_id, params, attempts=3, timeout=30)
        results = r.json().get("results", [])
        records.extend({"datetime_utc": rr["period"]["datetimeFrom"]["utc"], "pm25": rr["value"]} for rr in results)
        if len(results) < OPENAQ_PAGE_LIMIT:
            break
    df = pd.DataFrame(records, columns=["datetime_utc", "pm25"])
    if df.empty:
        return df
    df["datetime_utc"] = pd.to_datetime(df["datetime_utc"], utc=True)
    df = df.dropna(subset=["pm25"]).drop_duplicates(subset=["datetime_utc"]).sort_values("datetime_utc").reset_index(drop=True)
    if USE_OUTLIER_FILTER:
        df = _filter_pm25_outliers(df).dropna(subset=["pm25"]).reset_index(drop=True)
    return df


WEATHER_CURRENT_VARS ="temperature_2m,relative_humidity_2m,wind_speed_10m,precipitation,wind_direction_10m,surface_pressure"
WEATHER_REQUIRED_KEYS = ("temperature_2m", "relative_humidity_2m", "wind_speed_10m", "precipitation", "wind_direction_10m", "surface_pressure")


def _open_meteo_get(params, attempts, timeout):
    """เรียก Open-Meteo พร้อม retry (API นี้ไม่ใช้ key จึงพิมพ์ error ที่มี URL ลง log ได้ ต่างจาก OpenAQ/FIRMS)"""
    for attempt in range(attempts):
        try:
            r = requests.get("https://api.open-meteo.com/v1/forecast", params=params, timeout=timeout)
        except requests.exceptions.RequestException:
            r = None
        if r is not None:
            if not (r.status_code == 429 or r.status_code >= 500):
                r.raise_for_status()
                return r.json()
        if attempt < attempts - 1:
            time.sleep(2 ** attempt)
    raise RuntimeError("ดึงสภาพอากาศจาก Open-Meteo ไม่สำเร็จหลัง retry")


# ช่วงค่าที่เป็นไปได้ จงใจตั้งกว้างกว่าอากาศอีสานจริงมาก เพื่อดักแค่ค่าจาก API ที่พัง (เช่น -999/9999)
# ไม่ได้มีไว้จับอากาศแปรปรวน เป็นส่วนหนึ่งของ USE_OUTLIER_FILTER
WEATHER_PLAUSIBLE_RANGES = {
    "relative_humidity_2m": (0, 100),
    "wind_speed_10m": (0, 300),
    "precipitation": (0, 300),
    "surface_pressure": (850, 1050),
    "temperature_2m": (-10, 55),
}


def _check_weather(w):

    if not isinstance(w, dict) or any(w.get(k) is None for k in WEATHER_REQUIRED_KEYS):
        raise ValueError("ข้อมูลสภาพอากาศจาก Open-Meteo ไม่ครบ")
    if USE_OUTLIER_FILTER:
        for key, (lo, hi) in WEATHER_PLAUSIBLE_RANGES.items():
            v = w.get(key)
            if v is not None and not (lo <= v <= hi):
                raise ValueError(f"ค่าสภาพอากาศผิดปกติ: {key}={v} (ช่วงที่เป็นไปได้ {lo}-{hi})")


# ค่าฝนที่ได้จาก current เป็นปริมาณฝนแค่ 15 นาที แต่ตอนเทรนโมเดลใช้ปริมาณฝนทั้งชั่วโมง
# แล้วขอข้อมูลฝนรายชั่วโมงมาด้วย แล้วใช้ปริมาณฝนของชั่วโมงที่เพิ่งจบไป
# ไม่ใช้วิธีเอาค่า 15 นาทีคูณ 4 เพราะถ้าฝนตกหนักแค่ช่วงสั้นๆ ค่าจะสูงเกินจริง
# False = ใช้ค่าฝน 15 นาทีตรงๆ
USE_HOURLY_PRECIPITATION = True
WEATHER_HOURLY_PRECIP_PARAMS = {"hourly": "precipitation", "past_hours": 3, "forecast_hours": 1}


def _weather_params(base):
    return {**base, **WEATHER_HOURLY_PRECIP_PARAMS} if USE_HOURLY_PRECIPITATION else base


def _with_hourly_precipitation(item):
    """คืน dict current ของคำตอบ Open-Meteo 1 จุด โดยแทน precipitation ด้วยยอดฝนรายชั่วโมงของชั่วโมงที่เพิ่งจบ

    หาค่ารายชั่วโมงไม่เจอ (ไม่มี hourly, ไม่มีชั่วโมงนั้น หรือค่าเป็น null) ใช้ค่า 15 นาทีเดิมของ current
    และ log ไว้ ไม่ทำให้การดึงล้ม (ค่าเดิมเล็กกว่าจริง 4 เท่าแต่ยังดีกว่าไม่มีค่าอากาศเลย)"""
    cur = item["current"]
    if not USE_HOURLY_PRECIPITATION:
        return cur
    try:
        hour = pd.Timestamp(cur["time"]).floor("h").strftime("%Y-%m-%dT%H:%M")
        hourly = item["hourly"]
        value = hourly["precipitation"][hourly["time"].index(hour)]
        if value is None:
            raise ValueError("ค่าฝนรายชั่วโมงเป็น null")
        cur["precipitation"] = value
    except (KeyError, ValueError, TypeError) as e:
        print(f"[weather] ไม่มีฝนรายชั่วโมง ใช้ค่า 15 นาทีของ current แทน ({type(e).__name__})")
    return cur


def fetch_current_weather_openmeteo(lat, lon):

    params = _weather_params({"latitude": lat, "longitude": lon, "current": WEATHER_CURRENT_VARS, "timezone": "UTC"})
    data = _open_meteo_get(params, attempts=2 if USE_INPUT_FALLBACK else 1, timeout=10 if USE_INPUT_FALLBACK else 15)
    return _with_hourly_precipitation(data)


WEATHER_HOURLY_VARS = "temperature_2m,precipitation_probability,weather_code"


def fetch_hourly_weather_openmeteo(lat, lon, past_days=1, forecast_days=2):
    """ดึงสภาพอากาศรายชั่วโมงจาก Open-Meteo ย้อนหลัง past_days วันและล่วงหน้า forecast_days วัน

    ใช้วาดกราฟพยากรณ์อากาศรายชั่วโมงบนหน้าเว็บอย่างเดียว ไม่ได้เข้าโมเดล
    ค่าอากาศที่ใช้เป็น feature ดึงแยกใน fetch_current_weather_openmeteo()"""
    params = {
        "latitude": lat, "longitude": lon, "hourly": WEATHER_HOURLY_VARS,
        "past_days": past_days, "forecast_days": forecast_days, "timezone": "UTC",
    }
    return _open_meteo_get(params, attempts=2 if USE_INPUT_FALLBACK else 1, timeout=10 if USE_INPUT_FALLBACK else 15)["hourly"]


def fetch_current_weather_batch(provinces):

    params = _weather_params({"latitude": ",".join(str(p["lat"]) for p in provinces),
                              "longitude": ",".join(str(p["lon"]) for p in provinces),
                              "current": WEATHER_CURRENT_VARS, "timezone": "UTC"})
    data = _open_meteo_get(params, attempts=3, timeout=20)
    if isinstance(data, dict):
        data = [data]
    if len(data) != len(provinces):
        raise ValueError("จำนวนผลลัพธ์ batch ไม่ตรงกับจำนวนจังหวัด")
    out = {}
    for prov, item in zip(provinces, data):
        cur = _with_hourly_precipitation(item)
        _check_weather(cur)
        out[prov["province_en"]] = cur
    return out


def _load_weather_climatology():

    if not USE_INPUT_FALLBACK:
        return None
    try:
        with open(WEATHER_CLIMATOLOGY_PATH, encoding="utf-8") as f:
            cfg = json.load(f)
        if cfg["features"] != ["temp", "humidity", "wind_speed", "precipitation", "wind_dir_sin", "wind_dir_cos", "pressure"]:
            raise ValueError("ลำดับ feature ไม่ตรง")
        missing = [p["province_en"] for p in PROVINCE_REGISTRY if p["province_en"] not in cfg["table"]]
        if missing:
            raise ValueError(f"ไม่มีจังหวัด {missing}")
        return cfg
    except Exception as e:
        print(f"[weather] ปิด climatology สำรอง ({type(e).__name__}: {e})")
        return None


WEATHER_CLIM = _load_weather_climatology()
_WEATHER_CACHE = {}  # province_en -> (เวลา monotonic ที่ดึงสำเร็จ, dict current weather)
_WEATHER_LOCK = threading.Lock()

HOURLY_WEATHER_TTL_S = 30 * 60        # รายชั่วโมงไม่ต้องสดเท่าค่าปัจจุบัน แคชไว้กันยิง Open-Meteo ซ้ำทุก request
HOURLY_WEATHER_STALE_MAX_AGE_H = 24   # ดึงใหม่ไม่ได้ (เช่นโควตาหมด) ใช้ของเก่าได้ไม่เกินนี้ กราฟจะได้ไม่ว่าง
_HOURLY_WEATHER_CACHE = {}  # province_en -> (เวลา monotonic ที่ดึงสำเร็จ, dict hourly จาก fetch_hourly_weather_openmeteo)


def weather_climatology(province, at=None):

    if WEATHER_CLIM is None:
        return None
    t = pd.Timestamp.now(tz="UTC") if at is None else pd.Timestamp(at)
    row = WEATHER_CLIM["table"][province][t.month - 1][t.hour]
    d = dict(zip(WEATHER_CLIM["features"], row))
    return {
        "temperature_2m": d["temp"], "relative_humidity_2m": d["humidity"], "wind_speed_10m": d["wind_speed"],
        "precipitation": d["precipitation"], "surface_pressure": d["pressure"],
        "wind_direction_10m": float(np.degrees(np.arctan2(d["wind_dir_sin"], d["wind_dir_cos"])) % 360),
        "_wind_dir_sin": d["wind_dir_sin"], "_wind_dir_cos": d["wind_dir_cos"],
    }


def prefetch_weather_all():

    if not USE_INPUT_FALLBACK or not _WEATHER_BREAKER.allow():
        return
    try:
        data = fetch_current_weather_batch(PROVINCE_REGISTRY)
    except Exception as e:
        _WEATHER_BREAKER.failure()
        print(f"[weather] ดึงแบบ batch ไม่สำเร็จ ({type(e).__name__}) — แต่ละจังหวัดจะลองดึงเอง")
        return
    _WEATHER_BREAKER.success()
    now = time.monotonic()
    with _WEATHER_LOCK:
        for prov, w in data.items():
            _WEATHER_CACHE[prov] = (now, w)
    _log_live_weather(data)


# บันทึกค่าอากาศที่แอปได้จริงแต่ละชั่วโมงลง CSV (gitignored) ไว้เทียบกับข้อมูลอากาศที่ใช้เทรน
# ใช้ค่าที่ดึงมาอยู่แล้ว ไม่ยิง API เพิ่ม คอลัมน์เหมือน scripts/diagnostics/capture_live_weather.py
# วิเคราะห์ด้วย scripts/experiments/weather_skew_previous_runs.py   False = ไม่บันทึก
LOG_LIVE_WEATHER = True
LIVE_WEATHER_LOG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "models", "live_weather_capture_log.csv")
_LIVE_WEATHER_LOG_FIELDS = ["fetched_utc", "current_time_utc", "province_en", *WEATHER_REQUIRED_KEYS]
_LIVE_WEATHER_LOG_LOCK = threading.Lock()


def _log_live_weather(data):
    if not LOG_LIVE_WEATHER:
        return
    try:
        fetched = pd.Timestamp.now(tz="UTC").strftime("%Y-%m-%dT%H:%M:%SZ")
        with _LIVE_WEATHER_LOG_LOCK:
            new_file = not os.path.exists(LIVE_WEATHER_LOG_PATH)
            with open(LIVE_WEATHER_LOG_PATH, "a", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                if new_file:
                    w.writerow(_LIVE_WEATHER_LOG_FIELDS)
                for prov, cur in data.items():
                    w.writerow([fetched, cur.get("time"), prov, *(cur.get(k) for k in WEATHER_REQUIRED_KEYS)])
    except Exception as e:  # telemetry ต้องไม่ทำให้งานรายชั่วโมงล้ม
        print(f"[weather] บันทึก live weather log ไม่สำเร็จ ({type(e).__name__})")


def get_current_weather(province_meta, at=None):

    prov = province_meta["province_en"]
    now = time.monotonic()
    with _WEATHER_LOCK:
        hit = _WEATHER_CACHE.get(prov)
    if USE_INPUT_FALLBACK and hit is not None and now - hit[0] < WEATHER_TTL_S:
        return hit[1], {"source": "live", "age_hours": round((now - hit[0]) / 3600, 2)}
    err = None
    if USE_INPUT_FALLBACK and not _WEATHER_BREAKER.allow():
        err = RuntimeError("Open-Meteo circuit open")
    else:
        try:
            w = fetch_current_weather_openmeteo(province_meta["lat"], province_meta["lon"])
            if USE_INPUT_FALLBACK:
                _check_weather(w)
                _WEATHER_BREAKER.success()
                with _WEATHER_LOCK:
                    _WEATHER_CACHE[prov] = (time.monotonic(), w)
            return w, {"source": "live", "age_hours": 0.0}
        except Exception as e:
            err = e
            if USE_INPUT_FALLBACK:
                _WEATHER_BREAKER.failure()
    if not USE_INPUT_FALLBACK:
        raise err
    age_s = time.monotonic() - hit[0] if hit is not None else None
    if hit is not None and age_s <= WEATHER_CACHE_MAX_AGE_H * 3600:
        print(f"[weather] {prov}: ดึงสด ไม่ได้ ({type(err).__name__}) — ใช้ค่าที่ cache ไว้ {age_s / 60:.0f} นาทีที่แล้ว")
        return hit[1], {"source": "stale_cache", "age_hours": round(age_s / 3600, 2)}
    clim = weather_climatology(prov, at)
    if clim is not None:
        print(f"[weather] {prov}: ดึงสด ไม่ได้ ({type(err).__name__}) และไม่มีค่า cache ที่ใหม่พอ — ใช้ climatology (ไม่บันทึก log)")
        return clim, {"source": "climatology", "age_hours": None}
    raise err


# ===== Live features ของโมเดล =====


# --- ความสดของข้อมูลเพื่อนบ้าน (ใช้เป็น feature) ---
NEIGHBOR_FRESH_HOURS = 3       # เพื่อนบ้านนับว่าสด ถ้าค่าล่าสุดห่างจากของจังหวัดเป้าหมายไม่เกิน 3 ชม.
NEIGHBOR_AVG_K = 3             # ถ้าเพื่อนบ้านใกล้สุดไม่สด ใช้ค่าเฉลี่ยของ 3 จังหวัดใกล้สุดที่สดแทน
NEIGHBOR_MAX_FETCH = 8         # ดึงเพื่อนบ้านได้สูงสุด 8 จังหวัดต่อรอบ เรียงจากใกล้ไปไกล

# --- ความสดของข้อมูลจังหวัดเป้าหมาย ---
TARGET_STALE_HOURS = 6         # ค่าล่าสุดเก่ากว่า 6 ชม. ถือว่าข้อมูลเก่า ไม่ลง log และไม่ทำ NLG
TARGET_CACHE_TTL_S = 300       # แคชแค่ 5 นาที เพราะค่าปัจจุบันต้องสด
SERIES_CACHE_TTL_S = 1800      # แคชเพื่อนบ้าน 30 นาที พอสำหรับ job รายชั่วโมงที่วน 20 จังหวัด
SERIES_CACHE_MAX_AGE_S = 6 * 3600  # ดึงเพื่อนบ้านไม่ได้ ใช้แคชเก่าได้ไม่เกิน 6 ชม.

# --- จุดความร้อนไฟป่า (FIRMS) ---
FIRE_CACHE_TTL_S = 3600
FIRE_CACHE_MAX_AGE_S = 6 * 3600
FIRE_RADIUS_KM = 100            # นับจุดความร้อนในรัศมี 100 กม. จากจังหวัดเป้าหมาย
FIRE_WINDOW_HOURS = 24          # นับย้อนหลัง 24 ชม.
FIRMS_AREA = "100.5,13.5,106.5,19.0"  # กรอบพื้นที่ภาคอีสาน เผื่อขอบลาวกับกัมพูชา
FIRMS_NRT_SOURCE = "VIIRS_NOAA20_NRT"  # แหล่งข้อมูลแบบ near real-time


def haversine_km(lat1, lon1, lat2, lon2):
    p1, p2 = np.radians(lat1), np.radians(lat2)
    a = np.sin((p2 - p1) / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(np.radians(lon2 - lon1) / 2) ** 2
    return 2 * 6371.0 * np.arcsin(np.sqrt(a))


# ===== Air4Thai (กรมควบคุมมลพิษ) =====
# ค่า "ตอนนี้" ของ Air4Thai สดกว่า OpenAQ มาก (วัดที่ขอนแก่น ~28 นาที เทียบกับ ~2.5 ชม.)
# เป็นค่าเฉลี่ย 24 ชม. เหมือน OpenAQ ใช้แค่แสดงผล (ตัวเลขตอนนี้, จุดตอนนี้บนกราฟ, หมุดแผนที่)
# ห้ามใช้แทน latest_pm25 ที่เป็นฐานของการพยากรณ์ เพราะโมเดลเทรนด้วยข้อมูล OpenAQ
AIR4THAI_TTL_S = 10 * 60
_AIR4THAI_BREAKER = _CircuitBreaker("air4thai", threshold=5, cooldown_s=60)
_AIR4THAI_CACHE = None  # (เวลา monotonic ที่ดึงสำเร็จล่าสุด, {province_en: {"pm25":, "datetime_utc":, "station_id":}})
_AIR4THAI_LOCK = threading.Lock()


def fetch_air4thai_live_all():
    """ดึงค่าล่าสุดของทุกสถานี Air4Thai ทั่วประเทศในครั้งเดียว แล้วจับคู่แต่ละจังหวัดกับสถานีที่ใกล้ที่สุด

    ใช้ getNewAQI_JSON.php ซึ่งคนละตัวกับ getHistoryData.php ใน scripts/legacy/archive_air4thai.py
    เช็คแล้วทั้ง 20 จังหวัดมีสถานีที่พิกัดตรงกันพอดี (ห่าง 0 กม.) น่าจะเพราะทะเบียนจังหวัดสร้างจากพิกัดชุดเดียวกัน
    จังหวัดที่สถานีไม่มีค่า (-1) หรืออ่านเวลาไม่ได้จะไม่อยู่ในผลลัพธ์
    ดึงไม่ได้จะโยน error ให้เรียกผ่าน get_air4thai_live_all() ซึ่งจับ error และใช้แคชแทน"""
    r = requests.get("https://air4thai.pcd.go.th/services/getNewAQI_JSON.php",
                      headers={"User-Agent": "Mozilla/5.0"}, timeout=15, verify=False)
    r.raise_for_status()
    stations = r.json()["stations"]

    out = {}
    for p in PROVINCE_REGISTRY:
        best = None
        for s in stations:
            try:
                slat, slon = float(s["lat"]), float(s["long"])
            except (TypeError, ValueError):
                continue
            d = haversine_km(p["lat"], p["lon"], slat, slon)
            if best is None or d < best[0]:
                best = (d, s)
        if best is None:
            continue
        _, s = best
        aqi = s.get("AQILast", {})
        try:
            pm25 = float(aqi.get("PM25", {}).get("value"))
        except (TypeError, ValueError):
            continue
        if pm25 < 0:  # Air4Thai ใช้ -1 แทนไม่มีค่า (เซนเซอร์เสียหรือยังไม่ส่ง)
            continue
        try:
            dt_th = pd.Timestamp(f"{aqi['date']} {aqi['time']}").tz_localize("Asia/Bangkok")
        except Exception:
            continue
        out[p["province_en"]] = {"pm25": pm25, "datetime_utc": dt_th.tz_convert("UTC"), "station_id": s["stationID"]}
    return out


def get_air4thai_live_all():
    """คืน {province_en: {"pm25", "datetime_utc", "station_id"}} จากแคช Air4Thai (รีเฟรชทุก AIR4THAI_TTL_S)

    ดึงไม่ได้คืนแคชเก่าถ้ามี ไม่มีก็คืน {} ไม่โยน error ไม่ว่ากรณีไหน
    ถ้าต้องใช้หลายจังหวัด (หมุดแผนที่) ให้เรียกตัวนี้ครั้งเดียว อย่าเรียก get_air4thai_live() ทีละจังหวัด
    เพราะตอน Air4Thai ล่ม แต่ละครั้งจะรอ timeout 15 วิ จนกว่าจะล้มครบ 5 ครั้งแล้ว circuit breaker เปิด"""
    global _AIR4THAI_CACHE
    now = time.monotonic()
    with _AIR4THAI_LOCK:
        cached = _AIR4THAI_CACHE
    if cached is not None and now - cached[0] < AIR4THAI_TTL_S:
        return cached[1]
    if not _AIR4THAI_BREAKER.allow():
        return cached[1] if cached else {}
    try:
        data = fetch_air4thai_live_all()
    except Exception as e:
        _AIR4THAI_BREAKER.failure()
        print(f"[air4thai] ดึงไม่สำเร็จ ({type(e).__name__}) — ใช้ OpenAQ แทนสำหรับค่า \"ตอนนี้\"")
        return cached[1] if cached else {}
    _AIR4THAI_BREAKER.success()
    with _AIR4THAI_LOCK:
        _AIR4THAI_CACHE = (now, data)
    return data


def get_air4thai_live(province):
    """คืน {"pm25", "datetime_utc", "station_id"} ของจังหวัดนี้จากแคช Air4Thai (ดู get_air4thai_live_all)

    คืน None ถ้ายังไม่มีข้อมูล (ดึงไม่ได้และไม่มีแคช) หรือสถานีของจังหวัดนี้ไม่มีค่า ไม่โยน error ไม่ว่ากรณีไหน
    ค่านี้ใช้แค่ให้ตัวเลข "ตอนนี้" สดขึ้น ถ้าไม่มีก็ใช้ OpenAQ ได้ตามปกติ"""
    return get_air4thai_live_all().get(province)


# เพื่อนบ้านของแต่ละจังหวัด เรียงตามระยะทางจริง
NEIGHBOR_RANKING = {
    p["province_en"]: [
        q["province_en"] for q in sorted(
            (q for q in PROVINCE_REGISTRY if q["province_en"] != p["province_en"]),
            key=lambda q: haversine_km(p["lat"], p["lon"], q["lat"], q["lon"]),
        )
    ]
    for p in PROVINCE_REGISTRY
}

_SERIES_CACHE = {}  # province_en -> (เวลา monotonic ที่ดึง, DataFrame[datetime_utc, pm25], source)
_SERIES_LOCK = threading.Lock()

# ให้ get_forecast() ยิงขอข้อมูลหลายอย่างพร้อมกัน (OpenAQ, อากาศ, จุดความร้อน, R², Air4Thai, อากาศรายชั่วโมง)
# วัดแล้วว่าตอนสลับไปจังหวัดที่ยังไม่มีแคช เวลาส่วนใหญ่หมดไปกับการรอทีละอย่าง
_IO_EXECUTOR = ThreadPoolExecutor(max_workers=8, thread_name_prefix="forecast-io")


def _series_disk_path(province):
    return os.path.join(SERIES_DISK_CACHE_DIR, f"openaq_series_{province}.csv")


def _save_series_to_disk(province, df):

    if not USE_INPUT_FALLBACK or df is None:
        return
    try:
        os.makedirs(SERIES_DISK_CACHE_DIR, exist_ok=True)
        path = _series_disk_path(province)
        tmp = path + ".tmp"
        df.to_csv(tmp, index=False)
        os.replace(tmp, path)
    except Exception:
        pass


def _load_series_disk_cache():

    if not USE_INPUT_FALLBACK:
        return
    loaded = 0
    for p in PROVINCE_REGISTRY:
        path = _series_disk_path(p["province_en"])
        try:
            age_s = time.time() - os.path.getmtime(path)
            if age_s > TARGET_FALLBACK_MAX_AGE_S:
                continue
            df = pd.read_csv(path)
            df["datetime_utc"] = pd.to_datetime(df["datetime_utc"], utc=True)
            if df.empty:
                continue
            _SERIES_CACHE[p["province_en"]] = (time.monotonic() - age_s, df, "stale_cache")
            loaded += 1
        except Exception:
            continue
    if loaded:
        print(f"[openaq] โหลด cache จากไฟล์ {loaded} จังหวัด (ใช้เป็นทางสำรองเท่านั้น ไม่ถือว่าสด)")


def fetch_series_from_openaq(meta):

    sensor_id = meta["sensor_id_pm25"]
    offset = int(meta.get("openaq_timestamp_offset_hours", 0)) if USE_TIMESTAMP_OFFSET else 0
    if not USE_INPUT_FALLBACK:
        return fetch_recent_pm25_openaq(sensor_id, offset_hours=offset), "live"
    if not _OPENAQ_BREAKER.allow():
        raise RuntimeError("OpenAQ circuit open")
    t0 = time.monotonic()
    try:
        df, source = fetch_recent_pm25_openaq(sensor_id, offset_hours=offset,
                                              deadline=t0 + OPENAQ_MEASUREMENTS_BUDGET_S), "live"
    except Exception as primary_err:
        try:
            df, source = fetch_recent_pm25_openaq_hours(sensor_id, deadline=t0 + OPENAQ_SERIES_BUDGET_S), "hours_endpoint"
            print(f"[openaq] {meta['province_en']}: /measurements ไม่สำเร็จ ({type(primary_err).__name__}) — ใช้ /hours แทน")
        except Exception:
            _OPENAQ_BREAKER.failure()
            raise primary_err
    _OPENAQ_BREAKER.success()
    return df, source


def get_recent_series(province, strict=False, max_age_s=SERIES_CACHE_TTL_S, info=None):

    now = time.monotonic()
    with _SERIES_LOCK:
        hit = _SERIES_CACHE.get(province)
    if hit is not None and now - hit[0] < max_age_s:
        if info is not None:
            info.update({"source": hit[2] if len(hit) > 2 else "live", "age_hours": round((now - hit[0]) / 3600, 2)})
        return hit[1]
    try:
        df, source = fetch_series_from_openaq(PROVINCES_BY_SLUG[province])
    except Exception:
        now = time.monotonic()
        limit = TARGET_FALLBACK_MAX_AGE_S if (strict and USE_INPUT_FALLBACK) else (None if strict else SERIES_CACHE_MAX_AGE_S)
        if hit is not None and limit is not None and now - hit[0] < limit and (hit[1] is not None or not strict):
            if info is not None:
                info.update({"source": "stale_cache", "age_hours": round((now - hit[0]) / 3600, 2)})
            return hit[1]
        if strict:
            raise
        return None
    if df is None or df.empty:
        df = None
    with _SERIES_LOCK:
        _SERIES_CACHE[province] = (now, df, source)
    _save_series_to_disk(province, df)
    if info is not None:
        info.update({"source": source, "age_hours": 0.0})
    return df


_load_series_disk_cache()


def _filled_grid(df_recent, t):

    s = df_recent.set_index("datetime_utc")["pm25"]
    hist = s[(s.index <= t) & (s.index >= t - pd.Timedelta(hours=72))]
    grid = pd.date_range(t - pd.Timedelta(hours=48), t, freq="h", tz="UTC")
    return hist.reindex(grid).interpolate(method="linear", limit=48, limit_direction="both")


def _neighbor_is_fresh(df_neighbor, latest_time):
    if df_neighbor is None or df_neighbor.empty:
        return False
    n_latest = df_neighbor["datetime_utc"].max()
    window = pd.Timedelta(hours=NEIGHBOR_FRESH_HOURS)
    return (latest_time - n_latest) <= window and (n_latest - latest_time) <= window


def compute_neighbor_features(province, latest_time, fetch=None):

    fetch = fetch or get_recent_series
    fresh = []  # [(province, DataFrame)] เรียงตามระยะทาง
    for idx, q in enumerate(NEIGHBOR_RANKING[province][:NEIGHBOR_MAX_FETCH]):
        df_q = fetch(q)
        is_fresh = _neighbor_is_fresh(df_q, latest_time)
        if is_fresh:
            fresh.append((q, df_q))
        if idx == 0 and is_fresh:
            break
        if len(fresh) >= NEIGHBOR_AVG_K:
            break

    result = {"status": "no_fresh_neighbor", "policy": None, "neighbors_used": [],
              "pm25_neighbor_avg": np.nan, "nb_trend_12h": np.nan}
    if not fresh:
        return result

    used = fresh[:1] if NEIGHBOR_RANKING[province][0] == fresh[0][0] else fresh[:NEIGHBOR_AVG_K]
    now_vals, ago_vals = [], []
    for q, df_q in used:
        grid = _filled_grid(df_q, latest_time)
        now_vals.append(grid.get(latest_time, np.nan))
        ago_vals.append(grid.get(latest_time - pd.Timedelta(hours=12), np.nan))
    avg_now = np.nanmean(now_vals) if not np.all(np.isnan(now_vals)) else np.nan
    if np.isnan(avg_now):
        return result
    avg_ago = np.nanmean(ago_vals) if not np.all(np.isnan(ago_vals)) else np.nan
    result.update({
        "status": "ok",
        "policy": "k1_exact" if used[0][0] == NEIGHBOR_RANKING[province][0] else "avg_nearest_fresh",
        "neighbors_used": [q for q, _ in used],
        "pm25_neighbor_avg": float(avg_now),
        # ไม่มีข้อมูล 12 ชม. ก่อน ให้ trend = 0 ห้ามใช้ NaN (วัดแล้ว MAE แย่กว่า)
        "nb_trend_12h": float(avg_now - avg_ago) if not np.isnan(avg_ago) else 0.0,
    })
    return result


# ลำดับต้องตรงกับ matrix_trailing_lite ใน scripts/experiments/imputation_accuracy.py และ "features" ใน
# ไฟล์ JSON (ค่าสัมประสิทธิ์เรียงตามนี้) ถ้าไม่ตรง _load_imputation_config() จะปิดการเติมค่า
IMPUTATION_FEATURES = ["x0", "nb_now", "dnb", "nb_0", "j", "log1p_j", "hour_sin", "hour_cos"]


def _load_imputation_config():
    if not USE_TARGET_IMPUTATION:
        return None
    try:
        with open(IMPUTATION_CONFIG_PATH, encoding="utf-8") as f:
            cfg = json.load(f)
        if cfg["features"] != IMPUTATION_FEATURES:
            raise ValueError("ลำดับ feature ไม่ตรง")
        cfg["_mean"] = np.array(cfg["scaler_mean"], dtype=float)
        cfg["_scale"] = np.array(cfg["scaler_scale"], dtype=float)
        cfg["_coef"] = np.array(cfg["coef"], dtype=float)
        if not (len(cfg["_mean"]) == len(cfg["_scale"]) == len(cfg["_coef"]) == len(IMPUTATION_FEATURES)):
            raise ValueError("ขนาดเวกเตอร์ไม่ตรง")
        cfg["_q"] = {
            MODEL_LGB: {int(k): {int(h): float(v) for h, v in hs.items()} for k, hs in cfg["q_hat_imputed"]["lgb"].items()},
            MODEL_XGB: {int(k): {int(h): float(v) for h, v in hs.items()} for k, hs in cfg["q_hat_imputed"]["xgb"].items()},
        }
        return cfg
    except Exception as e:
        print(f"[imputation] ปิดฟีเจอร์เติมค่าสถานีเป้าหมาย ({type(e).__name__}: {e}) — ใช้พฤติกรรมเดิม")
        return None


IMPUTATION_CFG = _load_imputation_config()


def imputed_q_hat(model_name, k, h):

    table = IMPUTATION_CFG["_q"][model_name]
    ks = sorted(table)
    k_use = next((x for x in ks if x >= k), ks[-1])
    hs = sorted(table[k_use])
    return float(np.interp(h, hs, [table[k_use][x] for x in hs]))


def impute_target_series(province, df_recent, now=None, fetch=None):

    cfg = IMPUTATION_CFG
    if cfg is None or df_recent is None or df_recent.empty:
        return df_recent, None
    fetch = fetch or get_recent_series
    now = now if now is not None else pd.Timestamp.now(tz="UTC")
    anchor = now.floor("h") - pd.Timedelta(hours=1)
    t0 = df_recent["datetime_utc"].max()
    k = int((anchor - t0) / pd.Timedelta(hours=1))
    if k < IMPUTATION_MIN_K or k > IMPUTATION_MAX_K:
        return df_recent, None
    x0 = float(df_recent.loc[df_recent["datetime_utc"] == t0, "pm25"].iloc[0])
    meta = PROVINCES_BY_SLUG[province]
    series, dist = {}, {}
    for q in NEIGHBOR_RANKING[province][:cfg["n_neighbors_pool"]]:
        df_q = fetch(q)
        if df_q is None or df_q.empty:
            continue
        series[q] = df_q.drop_duplicates("datetime_utc").set_index("datetime_utc")["pm25"]
        qm = PROVINCES_BY_SLUG[q]
        dist[q] = float(haversine_km(meta["lat"], meta["lon"], qm["lat"], qm["lon"]))

    rows = []
    neighbors_now = []
    for j in range(1, k + 1):
        tau = t0 + pd.Timedelta(hours=j)
        w, v_tau, v_0, used = [], [], [], []
        for q in NEIGHBOR_RANKING[province][:cfg["n_neighbors_pool"]]:
            s = series.get(q)
            if s is None:
                continue
            a, b = s.get(tau, np.nan), s.get(t0, np.nan)
            if np.isnan(a) or np.isnan(b):
                continue
            w.append(1.0 / max(dist[q], 1.0) ** 2)
            v_tau.append(float(a))
            v_0.append(float(b))
            used.append(q)
            if len(w) == cfg["max_valid_neighbors"]:
                break
        if not w:
            if j == k:
                return df_recent, None  # ตอนนี้ไม่มีเพื่อนบ้านให้ใช้ ไม่เติมค่า ใช้ข้อมูลที่มีตามปกติ
            rows.append((tau, max(x0, 0.0)))
            continue
        w, v_tau, v_0 = np.array(w), np.array(v_tau), np.array(v_0)
        wsum = w.sum()
        dnb = float((w * (v_tau - v_0)).sum() / wsum)
        if j <= cfg["switch_j"]:
            val = x0 + dnb
        else:
            f = np.array([x0, float((w * v_tau).sum() / wsum), dnb, float((w * v_0).sum() / wsum), j, np.log1p(j),
                          np.sin(2 * np.pi * tau.hour / 24), np.cos(2 * np.pi * tau.hour / 24)])
            val = x0 + cfg["intercept"] + float(cfg["_coef"] @ ((f - cfg["_mean"]) / cfg["_scale"]))
        rows.append((tau, max(float(val), 0.0)))
        if j == k:
            neighbors_now = used

    aug = pd.concat([df_recent, pd.DataFrame(rows, columns=["datetime_utc", "pm25"])], ignore_index=True)
    info = {"k_hours": k, "method": "H-lite", "last_observed_utc": t0, "last_observed_pm25": x0,
            "estimated_pm25": rows[-1][1], "neighbors_used": neighbors_now}
    return aug, info


_FIRE_CACHE = {"fetched": None, "df": None}
_FIRE_LOCK = threading.Lock()


def get_fire_hotspots():

    if not FIRMS_KEY:
        return None, "no_key"
    now = time.monotonic()
    with _FIRE_LOCK:
        cached = dict(_FIRE_CACHE)
    if cached["df"] is not None and now - cached["fetched"] < FIRE_CACHE_TTL_S:
        return cached["df"], "cache"
    try:
        url = f"https://firms.modaps.eosdis.nasa.gov/api/area/csv/{FIRMS_KEY}/{FIRMS_NRT_SOURCE}/{FIRMS_AREA}/2"
        r = requests.get(url, timeout=20)
        text = r.text if r.status_code == 200 else ""
        if not text or "latitude" not in text.split("\n")[0]:
            raise ValueError("FIRMS response ไม่ใช่ CSV")
        from io import StringIO
        df = pd.read_csv(StringIO(text))
        if len(df):
            df["t"] = pd.to_datetime(df["acq_date"] + " " + df["acq_time"].astype(str).str.zfill(4),
                                      format="%Y-%m-%d %H%M", utc=True)
        else:
            df["t"] = pd.Series(dtype="datetime64[ns, UTC]")
    except Exception:
        print("[firms] ดึงจุดความร้อนไม่สำเร็จ (ไม่แสดงรายละเอียดเพราะ URL มีคีย์)")
        if cached["df"] is not None and now - cached["fetched"] < FIRE_CACHE_MAX_AGE_S:
            return cached["df"], "stale_cache"
        return None, "unavailable"
    with _FIRE_LOCK:
        _FIRE_CACHE["fetched"], _FIRE_CACHE["df"] = now, df
    return df, "live"


def count_fire_hotspots(province_meta, latest_time, hotspots_df):

    if hotspots_df is None or hotspots_df.empty:
        return 0
    near = haversine_km(province_meta["lat"], province_meta["lon"],
                        hotspots_df["latitude"].values, hotspots_df["longitude"].values) <= FIRE_RADIUS_KM
    t = hotspots_df["t"][near]
    return int(((t > latest_time - pd.Timedelta(hours=FIRE_WINDOW_HOURS)) & (t <= latest_time)).sum())


def migrate_daily_nlg_risk_group():

    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("ALTER TABLE daily_nlg_log ADD COLUMN IF NOT EXISTS risk_group TEXT NOT NULL DEFAULT 'ทั่วไป'")
    cur.execute("""
        SELECT conname FROM pg_constraint
        WHERE conrelid = 'daily_nlg_log'::regclass AND contype = 'u'
    """)
    existing = {r[0] for r in cur.fetchall()}

    if ("daily_nlg_log_date_thai_risk_group_key" not in existing
            and "daily_nlg_log_date_thai_risk_group_province_key" not in existing):
        for name in existing:
            cur.execute(f"ALTER TABLE daily_nlg_log DROP CONSTRAINT {name}")
        cur.execute(
            "ALTER TABLE daily_nlg_log ADD CONSTRAINT daily_nlg_log_date_thai_risk_group_key "
            "UNIQUE (date_thai, risk_group)"
        )
    conn.commit()
    cur.close()
    conn.close()


migrate_daily_nlg_risk_group()


def migrate_daily_nlg_inputs_column():
    # เก็บสิ่งที่ส่งให้ LLM ตอนสร้างสรุปแต่ละแถว (ปัจจัย SHAP 3 อันดับ แนวโน้ม ข้อความที่ถูกปัดตก)
    # ไว้ตรวจย้อนหลังว่าสาเหตุในข้อความมาจากโมเดลจริง ดู generate_daily_nlg_explanation(details=...)
    # nullable เพราะแถวที่สร้างก่อนมีคอลัมน์นี้ไม่ได้เก็บไว้ ย้อนเติมไม่ได้
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("ALTER TABLE daily_nlg_log ADD COLUMN IF NOT EXISTS nlg_inputs JSONB")
    conn.commit()
    cur.close()
    conn.close()


migrate_daily_nlg_inputs_column()


def migrate_province_column():

    tables = {
        "prediction_log": (["predicted_at_utc", "horizon"], "prediction_log_predicted_at_utc_horizon_province_key"),
        "daily_nlg_log": (["date_thai", "risk_group"], "daily_nlg_log_date_thai_risk_group_province_key"),
        "notification_log": (["recorded_at_utc"], "notification_log_recorded_at_utc_province_key"),
    }
    conn = get_db_connection()
    cur = conn.cursor()
    for table, (unique_cols, new_constraint_name) in tables.items():
        cur.execute(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS province TEXT NOT NULL DEFAULT 'khonkaen'")
        cur.execute(
            "SELECT conname FROM pg_constraint WHERE conrelid = %s::regclass AND contype = 'u'",
            (table,),
        )
        existing = {r[0] for r in cur.fetchall()}
        if new_constraint_name not in existing:
            for name in existing:  # ลบ unique constraint เก่าที่ยังไม่มี province
                cur.execute(f"ALTER TABLE {table} DROP CONSTRAINT {name}")  # ชื่อมาจาก pg_constraint เอง ไม่ใช่ input จากผู้ใช้
            new_cols = ", ".join(unique_cols + ["province"])
            cur.execute(f"ALTER TABLE {table} ADD CONSTRAINT {new_constraint_name} UNIQUE ({new_cols})")
    conn.commit()
    cur.close()
    conn.close()


migrate_province_column()


def migrate_notification_trend_columns():
    # เก็บผล classify_daily_trend() ของแต่ละรอบด้วย (ใช้กับการแจ้งเตือนเรื่องแนวโน้ม)
    # เป็น nullable เพราะแถวเก่าคำนวณย้อนหลังไม่ได้ ตอนนั้นไม่ได้เก็บค่าพยากรณ์ไว้
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("ALTER TABLE notification_log ADD COLUMN IF NOT EXISTS trend_direction TEXT")
    cur.execute("ALTER TABLE notification_log ADD COLUMN IF NOT EXISTS trend_period TEXT")
    conn.commit()
    cur.close()
    conn.close()


migrate_notification_trend_columns()


def migrate_prediction_interval_columns():

    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("ALTER TABLE prediction_log ADD COLUMN IF NOT EXISTS pm25_lo DOUBLE PRECISION")
    cur.execute("ALTER TABLE prediction_log ADD COLUMN IF NOT EXISTS pm25_hi DOUBLE PRECISION")
    conn.commit()
    cur.close()
    conn.close()


migrate_prediction_interval_columns()


def migrate_users_role():

    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS role TEXT NOT NULL DEFAULT 'user'")
    conn.commit()
    cur.close()
    conn.close()


migrate_users_role()


def migrate_users_home_province():

    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS home_province TEXT")
    conn.commit()
    cur.close()
    conn.close()


migrate_users_home_province()


# ===== Feature engineering & prediction logging =====

def build_feature_row(df_recent, current_weather, province_meta, neighbor=None, fire_count=0):

    latest_time = df_recent["datetime_utc"].max()
    pm25_by_time = df_recent.set_index("datetime_utc")["pm25"]

    full_grid = pd.date_range(latest_time - pd.Timedelta(hours=48), latest_time, freq="h", tz="UTC")
    s_filled = pm25_by_time.reindex(full_grid).interpolate(method="linear", limit=48, limit_direction="both")

    def lag(hours_ago):
        return s_filled.get(latest_time - pd.Timedelta(hours=hours_ago), np.nan)

    def roll_stats(n_hours):
        window = s_filled.loc[latest_time - pd.Timedelta(hours=n_hours - 1):latest_time]
        return window.mean(), window.std()

    roll_mean_6, roll_std_6 = roll_stats(6)
    roll_mean_24, roll_std_24 = roll_stats(24)
    wind_dir_deg = current_weather["wind_direction_10m"]

    features = {
        "temp": current_weather["temperature_2m"],
        "humidity": current_weather["relative_humidity_2m"],
        "wind_speed": current_weather["wind_speed_10m"],
        "precipitation": current_weather["precipitation"],
        "hour_sin": np.sin(2 * np.pi * latest_time.hour / 24),
        "hour_cos": np.cos(2 * np.pi * latest_time.hour / 24),
        "month_sin": np.sin(2 * np.pi * latest_time.month / 12),
        "month_cos": np.cos(2 * np.pi * latest_time.month / 12),
        "dayofweek": latest_time.dayofweek,
        "pm25_lag_1": lag(1),
        "pm25_lag_3": lag(3),
        "pm25_lag_6": lag(6),
        "pm25_lag_12": lag(12),
        "pm25_lag_24": lag(24),
        "pm25_roll_mean_6": roll_mean_6,
        "pm25_roll_std_6": roll_std_6,
        "pm25_roll_mean_24": roll_mean_24,
        "pm25_roll_std_24": roll_std_24,
        # _wind_dir_sin/cos มาจาก climatology (เฉลี่ยทิศลมเป็นองศาตรงๆ ไม่ได้) ค่าจริงแปลงจากองศา
        "wind_dir_sin": current_weather.get("_wind_dir_sin", np.sin(2 * np.pi * wind_dir_deg / 360)),
        "wind_dir_cos": current_weather.get("_wind_dir_cos", np.cos(2 * np.pi * wind_dir_deg / 360)),
        "pressure": current_weather["surface_pressure"],
        "lat": province_meta["lat"],
        "lon": province_meta["lon"],
        "pm25_neighbor_avg": neighbor["pm25_neighbor_avg"] if neighbor else np.nan,
        "nb_trend_12h": neighbor["nb_trend_12h"] if neighbor else np.nan,
        "fire_hotspot_count_100km_24h": fire_count,
    }

    X_now = pd.DataFrame([features])[FEATURE_COLS]

    return X_now, latest_time, float(pm25_by_time.loc[latest_time])


def log_predictions(predicted_at, rows, province):
    """คืน True ถ้าเพิ่มแถวใหม่ได้ (False = รอบนี้ของ predicted_at นี้มีอยู่แล้ว)"""
    conn = get_db_connection()
    cur = conn.cursor()
    cur.executemany(
        """INSERT INTO prediction_log
           (predicted_at_utc, target_time_utc, horizon, predicted_pm25, model_used, source, province, pm25_lo, pm25_hi)
           VALUES (%s, %s, %s, %s, %s, 'live', %s, %s, %s)
           ON CONFLICT (predicted_at_utc, horizon, province) DO NOTHING""",
        [(predicted_at.isoformat(), row["target_time_utc"].isoformat(), row["horizon"], row["pm25"],
          row["model_used"], province, row["pm25_lo"], row["pm25_hi"]) for row in rows],
    )
    inserted = cur.rowcount > 0
    conn.commit()
    cur.close()
    conn.close()
    return inserted


# False = ไม่บันทึก prediction_shadow_log
LOG_SHADOW_PREDICTIONS = True


def log_shadow_predictions(predicted_at, X_now, latest_pm25, log_rows, province):
    """predict ทั้ง LGB และ XGB ทุก horizon บน X_now เดียวกับรอบนี้ แล้วบันทึกลง prediction_shadow_log
    ช่วง lo/hi บวก q_hat แล้ว ปัดเหมือน prediction_log เรียกเฉพาะรอบที่ log_predictions เพิ่มแถวใหม่ได้"""
    values = []
    for row in log_rows:
        h = row["horizon"]
        out = []
        for name, models in ((MODEL_LGB, MODELS), (MODEL_XGB, XGB_MODELS)):
            q = models[h]
            q_hat = CONFORMAL_QHAT[name][h]
            out += [round(float(q[0.5].predict(X_now)[0]) + latest_pm25, 1),
                    round(max(0.0, float(q[0.05].predict(X_now)[0]) + latest_pm25 - q_hat), 1),
                    round(max(0.0, float(q[0.95].predict(X_now)[0]) + latest_pm25 + q_hat), 1)]
        values.append((predicted_at.isoformat(), row["target_time_utc"].isoformat(), h, province,
                       row["model_used"], *out))
    conn = get_db_connection()
    cur = conn.cursor()
    cur.executemany(
        """INSERT INTO prediction_shadow_log
           (predicted_at_utc, target_time_utc, horizon, province, model_used,
            lgb_p50, lgb_lo, lgb_hi, xgb_p50, xgb_lo, xgb_hi)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
           ON CONFLICT (predicted_at_utc, horizon, province) DO NOTHING""",
        values,
    )
    conn.commit()
    cur.close()
    conn.close()


def log_notification_snapshot(recorded_at_utc, latest_pm25, province, trend_direction=None, trend_period=None):

    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute(
        """INSERT INTO notification_log (recorded_at_utc, latest_pm25, province, trend_direction, trend_period)
           VALUES (%s, %s, %s, %s, %s)
           ON CONFLICT (recorded_at_utc, province) DO NOTHING""",
        (recorded_at_utc, latest_pm25, province, trend_direction, trend_period),
    )
    conn.commit()
    cur.close()
    conn.close()


def backfill_actuals(df_recent, province):

    pm25_by_time = df_recent.set_index("datetime_utc")["pm25"].to_dict()

    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT id, target_time_utc FROM prediction_log WHERE actual_pm25 IS NULL AND province = %s", (province,))
    pending = cur.fetchall()

    updates = []
    for row_id, target_time_str in pending:
        target_time = pd.Timestamp(target_time_str)
        actual = pm25_by_time.get(target_time)
        if actual is not None:
            updates.append((float(actual), float(actual), row_id))

    if updates:
        cur.executemany(
            "UPDATE prediction_log SET actual_pm25 = %s, actual_pm25_calibrated = %s WHERE id = %s",
            updates,
        )
        conn.commit()
    cur.close()
    conn.close()


# ===== ดัชนีคุณภาพอากาศ PM2.5 มาตรฐาน คพ. ประกาศ พ.ศ. 2566 (ราชกิจจานุเบกษา 3 ก.ค. 2566) =====
PM25_LEVELS = [
    (15, "ดีมาก", ["ดีมาก", "อากาศดีมาก"]),
    (25, "ดี", [("อากาศ", "ดี"), ("คุณภาพอากาศ", "ดี"), ("อยู่ใน", "เกณฑ์ดี"), "ปลอดภัย", "อากาศโปร่ง", "น่าพอใจ"]),
    (37.5, "ปานกลาง", ["ปานกลาง"]),
    (75, "เริ่มมีผลกระทบต่อสุขภาพ", ["เริ่มมีผลกระทบต่อสุขภาพ", "เริ่มมีผลกระทบ", "ส่งผลกระทบต่อสุขภาพ"]),
    (float("inf"), "มีผลกระทบต่อสุขภาพ", ["มีผลกระทบต่อสุขภาพ", "อันตราย", "อันตรายถึงชีวิต"]),
]

_GENERIC_CAUTION_KEYWORDS = [
    # คำเตือนที่ใช้ได้เมื่อฝุ่นถึงระดับปานกลางขึ้นไป ถ้าฝุ่นจริงต่ำกว่านั้น ข้อความที่มีคำเหล่านี้จะถูกปัดตก
    # ไม่ใช้คู่ "ลด" + "กิจกรรมกลางแจ้ง" เพราะ "ลด" ใช้บ่อยในความหมายดี เช่น "ฝุ่นลดลง" ข้อความที่ถูกต้อง
    # จะโดนปัดตกเมื่อ "ลด" บังเอิญอยู่ใกล้ "กิจกรรมกลางแจ้ง" ของอีกประโยค "หลีกเลี่ยง" กับ "ระคายเคือง" เจาะจงพอ
    ("ปานกลาง", [("หลีกเลี่ยง", "กิจกรรมกลางแจ้ง"), "ระคายเคือง"]),
]

_NEGATION_WORDS = ["ไม่ใช่", "ไม่ค่อย", "มิได้", "ไม่"]
_MAX_FLEX_GAP = 20
_MAX_FLEX_GAP_STATUS = 50


def _classify_pm25_level(value):
    for threshold, level_name, _ in PM25_LEVELS:
        if value <= threshold:
            return level_name
    return PM25_LEVELS[-1][1]


def pm25_status(value):
    return _classify_pm25_level(value)


# ===== NLG Safety Check =====
_HEALTH_MESSAGE_TEMPLATES = {
    "ดีมาก": "คุณภาพอากาศอยู่ในเกณฑ์ดีมาก สามารถทำกิจกรรมกลางแจ้งได้ตามปกติ",
    "ดี": "คุณภาพอากาศอยู่ในเกณฑ์ดี สามารถทำกิจกรรมกลางแจ้งได้ตามปกติ",
    "ปานกลาง": "คุณภาพอากาศอยู่ในเกณฑ์ปานกลาง กลุ่มเสี่ยงควรระมัดระวัง",
    "เริ่มมีผลกระทบต่อสุขภาพ": "คุณภาพอากาศเริ่มมีผลกระทบต่อสุขภาพ ควรลดกิจกรรมกลางแจ้งที่ใช้แรงมาก",
    "มีผลกระทบต่อสุขภาพ": "คุณภาพอากาศมีผลกระทบต่อสุขภาพ ควรหลีกเลี่ยงกิจกรรมกลางแจ้ง",
}


def _level_index(level_name):
    return next(i for i, (_, name, _) in enumerate(PM25_LEVELS) if name == level_name)


def level_transition(current_pm25, previous_pm25):
    """เช็คว่าระดับฝุ่นเปลี่ยนจากครั้งก่อนไหม

    คืน None ถ้าระดับเท่าเดิมหรือไม่มีค่าก่อนหน้า ถ้าเปลี่ยนจะคืน dict บอกว่าแย่ลงหรือดีขึ้นและข้ามไปกี่ขั้น
    ใช้ _level_index() เทียบลำดับ เพราะเทียบชื่อระดับตรงๆ จะไม่รู้ทิศทาง"""
    if previous_pm25 is None:
        return None
    from_level = pm25_status(previous_pm25)
    to_level = pm25_status(current_pm25)
    if from_level == to_level:
        return None
    from_idx, to_idx = _level_index(from_level), _level_index(to_level)
    return {
        "from_level": from_level,
        "to_level": to_level,
        "from_pm25": previous_pm25,
        "to_pm25": current_pm25,
        "direction": "worse" if to_idx > from_idx else "better",
        "levels_moved": abs(to_idx - from_idx),
    }


def _find_keyword_occurrences(message_text, keyword, max_gap=_MAX_FLEX_GAP):

    if isinstance(keyword, str):
        occurrences = []
        start = 0
        while True:
            idx = message_text.find(keyword, start)
            if idx == -1:
                break
            occurrences.append((idx, idx + len(keyword)))
            start = idx + 1
        return occurrences

    occurrences = []
    search_start = 0
    first_chunk = keyword[0]
    while True:
        first_idx = message_text.find(first_chunk, search_start)
        if first_idx == -1:
            break
        pos = first_idx + len(first_chunk)
        matched = True
        for chunk in keyword[1:]:
            window_end = pos + max_gap + len(chunk)
            next_idx = message_text.find(chunk, pos, window_end)
            if next_idx == -1:
                matched = False
                break
            gap_text = message_text[pos:next_idx]
            if any(neg in gap_text for neg in _NEGATION_WORDS):
                matched = False
                break
            pos = next_idx + len(chunk)
        if matched:
            occurrences.append((first_idx, pos))
        search_start = first_idx + 1
    return occurrences


# คำชมทั่วไปในรายการของระดับ "ดี" ใช้จับข้อความที่บอกว่าอากาศดีกว่าความจริงได้ แต่ไม่ได้แปลว่าแย่กว่า "ดีมาก"
# ตอนเช็กว่าข้อความบอกแย่กว่าความจริงจึงไม่นับคำเหล่านี้ ไม่งั้นข้อความวันดีมากที่เขียนว่า "น่าพอใจ" ถูกปัดตก
_SOFT_POSITIVE_KEYWORDS = ("ปลอดภัย", "อากาศโปร่ง", "น่าพอใจ")


def _mentioned_levels(message_text, ignore=()):

    all_occurrences = []
    for _, level_name, keywords in PM25_LEVELS:
        for kw in keywords:
            if kw in ignore:
                continue
            is_flexible = not isinstance(kw, str)
            for start, end in _find_keyword_occurrences(message_text, kw, max_gap=_MAX_FLEX_GAP_STATUS):
                all_occurrences.append((start, end, level_name, is_flexible))

    # คำแบบยืดหยุ่น (เช่น ("อากาศ","ดี")) ใช้เฉพาะตอนที่ไม่เจอคำตรงตัวเลยในข้อความ
    # ถ้าเจอคำตรงตัวแล้ว ไม่นับคำยืดหยุ่นของระดับอื่นเพิ่ม เพราะส่วนใหญ่เป็นแค่คำบรรยาย
    # เช่น บอก "ดีมาก" ตอนต้น แล้วท้ายประโยคพูดว่า "สภาพอากาศที่ดีนี้" ไม่ควรนับเป็น 2 ระดับ
    if any(not is_flexible for _, _, _, is_flexible in all_occurrences):
        all_occurrences = [o for o in all_occurrences if not o[3]]

    all_occurrences.sort(key=lambda o: (o[3], -(o[1] - o[0])))

    consumed = [False] * len(message_text)
    mentioned = []
    for start, end, level_name, _ in all_occurrences:
        span = range(start, end)
        if not any(consumed[i] for i in span):
            if level_name not in mentioned:
                mentioned.append(level_name)
            for i in span:
                consumed[i] = True
    return mentioned


def _mentions_generic_caution_below(message_text, actual_idx):
    for floor_level_name, keywords in _GENERIC_CAUTION_KEYWORDS:
        floor_idx = _level_index(floor_level_name)
        if floor_idx <= actual_idx:
            continue
        for kw in keywords:
            if _find_keyword_occurrences(message_text, kw):
                return True
    return False


# เช็คเฉพาะตอนที่แนวโน้มชัด ("up"/"down") ถ้า "flat" ปล่อยผ่าน เพราะคำอย่าง "ลดลงเล็กน้อย" ใช้บรรยาย
# การแกว่งเล็กๆ ได้โดยไม่ได้ขัดกับคำว่าทรงตัว ถ้าเข้มเกินจะปัดตกข้อความที่ถูก (เคส (e) ใน
# tests/manual/test_nlg_safety_check.py)
#
# ต้องมีคำว่า "แนวโน้ม" อยู่ใกล้ๆ ด้วย ไม่ใช่แค่เจอ "ลดลง" หรือ "สูงขึ้น" ที่ไหนก็ได้ในข้อความ
# เพราะส่วนที่อธิบายสาเหตุจาก SHAP มักมีคำพวกนี้อยู่แล้ว เช่น "ฝุ่นจากพื้นที่ใกล้เคียงลดลง" ซึ่งเป็นปัจจัยย่อย
# ไม่ใช่สรุปแนวโน้มรวม ส่วน "แนวโน้ม" เป็นคำที่ _trend_fact_th() ใส่ใน prompt เอง โมเดลจึงมักใช้คำนี้
# ตอนพูดถึงแนวโน้มรวมจริงๆ
_TREND_CONTRADICTION_KEYWORDS = {
    "up": ["ลดลง", "ดีขึ้น"],
    "down": ["สูงขึ้น", "เพิ่มขึ้น", "แย่ลง"],
}
_TREND_PROXIMITY_WORD = "แนวโน้ม"
_TREND_PROXIMITY_GAP = 15


def _mentions_contradicting_trend(message_text, trend):
    direction, _period = trend
    for kw in _TREND_CONTRADICTION_KEYWORDS.get(direction, []):
        if (_find_keyword_occurrences(message_text, (_TREND_PROXIMITY_WORD, kw), max_gap=_TREND_PROXIMITY_GAP) or
                _find_keyword_occurrences(message_text, (kw, _TREND_PROXIMITY_WORD), max_gap=_TREND_PROXIMITY_GAP)):
            return True
    return False


def _fallback_message(level):
    if level is None:
        return "ไม่สามารถประเมินคุณภาพอากาศได้ในขณะนี้ กรุณาตรวจสอบใหม่ภายหลัง"
    return _HEALTH_MESSAGE_TEMPLATES[level]


# ตัวอักษรที่ยอมให้มีในข้อความ NLG: อักษรไทย ตัวเลข ช่องว่าง ขึ้นบรรทัด และเครื่องหมายพื้นฐาน
# ถ้ามีอย่างอื่น (อังกฤษ รัสเซีย จีน emoji) แปลว่าโมเดลพ่น token หลุดมา เช่น "ช่วย Aสมดุลกันไว้" หรือ "ให้อยружиลดลง"
_NLG_DISALLOWED_CHAR_RE = re.compile(r"[^฀-๿0-9\s.,\"'()\-%:“”‘’–]")
# คำที่ไม่ใช่ภาษาไทยแต่ยอมให้มี (ตัดออกก่อนตรวจ) ถ้า prompt จะให้พูดคำอื่นอีกให้เพิ่มตรงนี้
_NLG_ALLOWED_FOREIGN_TOKENS = ("PM2.5", "N95")
# ตัวเลขที่ยอมให้มีในข้อความ นอกจากค่าเฉลี่ยของวัน: เป็นตัวเลขที่ prompt ใส่ให้เอง โมเดลยกไปใช้ได้
# "24 ชั่วโมง" จาก _trend_fact_th() และ "3/6/12/24 ชั่วโมง" จาก _FACTOR_NARRATIVE_TH
# ตัวเลขอื่นแปลว่าเขียนเอง (อาจผิด) หรือ token หลุด เช่น "เปิดรับ1ลม"
# ถ้าเพิ่มตัวเลขใน prompt หรือคำอธิบายปัจจัย ต้องเพิ่มที่นี่ด้วย
_NLG_ALLOWED_NUMBERS = (3, 6, 12, 24)
# ค่าเฉลี่ยที่เขียนต่างจากค่าจริงไม่เกินเท่านี้ยังผ่าน (เช่น ปัด 16.8 เป็น 17)
_NLG_AVG_NUMBER_TOLERANCE = 0.5
_NLG_NUMBER_RE = re.compile(r"\d+(?:\.\d+)?")


def _has_disallowed_chars(message_text):
    text = message_text
    for token in _NLG_ALLOWED_FOREIGN_TOKENS:
        text = text.replace(token, "")
    return _NLG_DISALLOWED_CHAR_RE.search(text) is not None


def _has_unexpected_number(message_text, predicted_pm25):
    """มีตัวเลขที่ไม่ใช่ค่าเฉลี่ยของวันและไม่อยู่ใน _NLG_ALLOWED_NUMBERS ไหม (\\d ของ Python รวมเลขไทยด้วย)"""
    text = message_text
    for token in _NLG_ALLOWED_FOREIGN_TOKENS:
        text = text.replace(token, "")
    for match in _NLG_NUMBER_RE.findall(text):
        value = float(match)
        if value in _NLG_ALLOWED_NUMBERS:
            continue
        if abs(value - predicted_pm25) <= _NLG_AVG_NUMBER_TOLERANCE:
            continue
        return True
    return False


# คำลงท้ายเพี้ยนที่โมเดลเขียนมาบ้าง: "ครับ" ซ้ำ ("นะครับครับ") หรือ "ครับผม" ทั้งที่ system prompt สั่งให้ลงท้าย "ครับ"
# แก้ให้เลย ไม่ปัดตก เพราะเนื้อหาส่วนอื่นถูก ถ้าปัดตกต้องเรียกโมเดลใหม่หรือตกไปใช้ template โดยไม่จำเป็น
_REPEATED_KRAP_RE = re.compile(r"ครับ(?:\s*ครับ)+")
_KRAP_PHOM_RE = re.compile(r"ครับผม")


def _normalize_polite_endings(message_text):
    text = _KRAP_PHOM_RE.sub("ครับ", message_text)
    return _REPEATED_KRAP_RE.sub("ครับ", text)


# คำที่ผิดแน่นอน ข้อความที่มีคำเหล่านี้จะถูกปัดตก
# Typhoon + few-shot เขียน "ค่าฝน" แทน "ค่าฝุ่น" 11 จาก 241 ข้อความในการทดลอง ข้อมูลที่ส่งไปไม่มีคำนี้เลย
# (ปัจจัยฝนเขียนว่า "ฝนตก"/"ไม่มีฝน") และ "ค่าฝน" ไม่ได้เป็นส่วนของ "ค่าฝุ่น" จึงไม่ปัดข้อความดีตก
_NLG_WRONG_WORDS = ("ค่าฝน",)


def validate_health_message(message_text, predicted_pm25, risk_group="ทั่วไป", trend=("flat", None)):
    """ตรวจข้อความสรุปจาก LLM เทียบกับค่าพยากรณ์จริง

    คืน (ผ่านไหม, ระดับจริง, ข้อความที่จะแสดง) ถ้าผ่านคือข้อความที่แก้คำลงท้ายแล้ว
    ถ้าไม่ผ่านคือข้อความ template ของระดับจริง"""

    if predicted_pm25 is None or (isinstance(predicted_pm25, float) and np.isnan(predicted_pm25)):
        return False, None, _fallback_message(None)

    if not message_text or not message_text.strip():
        actual_level = _classify_pm25_level(predicted_pm25)
        return False, actual_level, _fallback_message(actual_level)

    message_text = _normalize_polite_endings(message_text)

    actual_level = _classify_pm25_level(predicted_pm25)
    actual_idx = _level_index(actual_level)

    # มีตัวอักษรนอก whitelist แปลว่า token หลุด ดู _NLG_DISALLOWED_CHAR_RE
    if _has_disallowed_chars(message_text):
        return False, actual_level, _fallback_message(actual_level)
    # ตัวเลขที่ระบบไม่ได้ให้ไป (เขียนเองหรือ token หลุด) ดู _NLG_ALLOWED_NUMBERS
    if _has_unexpected_number(message_text, predicted_pm25):
        return False, actual_level, _fallback_message(actual_level)
    # คำที่ผิดแน่ๆ ไม่ว่าบริบทไหน ดู _NLG_WRONG_WORDS
    if any(w in message_text for w in _NLG_WRONG_WORDS):
        return False, actual_level, _fallback_message(actual_level)

    mentioned_levels = _mentioned_levels(message_text)
    if not mentioned_levels:
        return False, actual_level, _fallback_message(actual_level)

    mentioned_indices = [_level_index(name) for name in mentioned_levels]
    strict_indices = [_level_index(name) for name in _mentioned_levels(message_text, ignore=_SOFT_POSITIVE_KEYWORDS)]
    if any(idx > actual_idx for idx in strict_indices):
        return False, actual_level, _fallback_message(actual_level)  # บอกว่าแย่กว่าความจริง
    if all(idx < actual_idx for idx in mentioned_indices):
        return False, actual_level, _fallback_message(actual_level)  # บอกว่าดีกว่าความจริง
    # เช็คทุกกลุ่มเสี่ยง ไม่ใช่แค่กลุ่มทั่วไป เพราะเตือนแรงเกินจริงก็ผิดสำหรับทุกกลุ่ม
    if _mentions_generic_caution_below(message_text, actual_idx):
        return False, actual_level, _fallback_message(actual_level)  # ใช้คำเตือนของระดับที่สูงกว่าความจริง
    if _mentions_contradicting_trend(message_text, trend):
        return False, actual_level, _fallback_message(actual_level)  # พูดแนวโน้มสวนกับที่คำนวณได้

    return True, actual_level, message_text


# ===== NLG Generation =====
# แปลงค่าพยากรณ์เป็นคำอธิบายภาษาไทยสั้นๆ ผ่าน LLM และต้องผ่าน validate_health_message() ก่อนเสมอ
try:
    _gemini_client = genai.Client(api_key=GEMINI_KEY) if GEMINI_KEY else None
except Exception as e:
    print(f"[nlg] Gemini client init failed ({e}); NLG จะ fallback ไป template เสมอจนกว่าจะตั้ง GEMINI_KEY")
    _gemini_client = None
GEMINI_MODEL = "gemini-3.1-flash-lite"
GEMINI_FALLBACK_MODEL = "gemini-3.5-flash-lite"
GEMINI_TIMEOUT_SECONDS = 11
GEMINI_MAX_RETRIES = 3

_gemini_executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="gemini-nlg")

# ===== Local LLM (Ollama) สำหรับสรุปวันนี้ =====

NLG_PROVIDER = "gemini"
LOCAL_LLM_URL = "http://127.0.0.1:11434"
LOCAL_LLM_MODEL = "scb10x/llama3.1-typhoon2-8b-instruct"
LOCAL_LLM_TIMEOUT_S = 40
LOCAL_LLM_OPTIONS = {"temperature": 0.3, "seed": 42, "num_ctx": 8192, "num_predict": 400}
LOCAL_LLM_KEEP_ALIVE = "24h"
LOCAL_LLM_THINK = None

NLG_FEW_SHOT_PATH = os.path.join("models", "nlg_few_shot_examples_20261230_v9.json")


def _load_few_shot_examples(path):
    try:
        with open(path, encoding="utf-8") as f:
            examples = [(e["prompt"], e["answer"]) for e in json.load(f)["examples"]]
        print(f"[nlg] few-shot examples loaded: {len(examples)}")
        return examples
    except (OSError, ValueError, KeyError, TypeError) as e:
        print(f"[nlg] few-shot examples not loaded ({type(e).__name__}); local LLM runs zero-shot")
        return []


_NLG_FEW_SHOT_EXAMPLES = _load_few_shot_examples(NLG_FEW_SHOT_PATH)

# สร้างสรุปวันนี้ฉบับ local คู่กับฉบับหลัก (NLG_PROVIDER) ทุกวัน เก็บใน daily_nlg_local_log
# และส่งไปใน /api/forecast (daily_summary_local) ไว้เปรียบเทียบ หน้าเว็บจะแสดงหรือไม่ขึ้นกับ
# SHOW_LOCAL_SUMMARY ใน DashboardMap.vue  False = สร้างแค่ฉบับหลัก
NLG_COMPARE_LOCAL = True
NLG_LOCAL_TABLE = "daily_nlg_local_log"
_local_nlg_inflight = set()
_local_nlg_inflight_lock = threading.Lock()
# GPU ทำได้ทีละงาน ถ้าส่งพร้อมกันหลายงาน Ollama ก็เข้าคิวอยู่ดี แต่ตัวที่รอจะ timeout ก่อนได้เริ่ม
_local_llm_semaphore = threading.Semaphore(1)
_THINK_TAG_RE = re.compile(r"<think>.*?</think>", re.DOTALL)


GEMINI_MIN_CALL_SPACING_S = 4.5  # เว้นระยะระหว่างการเรียก Gemini ไม่ให้เกิน 15 ครั้ง/นาที (60/15 = 4.0 วิ เผื่อไว้นิดหน่อย)
_gemini_rate_lock = threading.Lock()
_gemini_last_call_started_at = [0.0]

# ชื่อ feature -> คำอธิบายภาษาไทยที่คนทั่วไปเข้าใจ ใช้ตอนสร้าง prompt
_FEATURE_NAME_TH = {
    "pm25_lag_1": "ค่าฝุ่นเมื่อชั่วโมงที่แล้ว",
    "pm25_lag_3": "ค่าฝุ่นเมื่อ 3 ชั่วโมงก่อน",
    "pm25_lag_6": "ค่าฝุ่นเมื่อ 6 ชั่วโมงก่อน",
    "pm25_lag_12": "ค่าฝุ่นเมื่อ 12 ชั่วโมงก่อน",
    "pm25_lag_24": "ค่าฝุ่นเมื่อวานช่วงเวลาเดียวกัน",
    "pm25_roll_mean_6": "ค่าเฉลี่ยฝุ่นในช่วง 6 ชั่วโมงล่าสุด",
    "pm25_roll_std_6": "ความผันผวนของฝุ่นในช่วง 6 ชั่วโมงล่าสุด",
    "pm25_roll_mean_24": "ค่าเฉลี่ยฝุ่นในช่วง 24 ชั่วโมงล่าสุด",
    "pm25_roll_std_24": "ความผันผวนของฝุ่นในช่วง 24 ชั่วโมงล่าสุด",
    "temp": "อุณหภูมิ",
    "humidity": "ความชื้นในอากาศ",
    "wind_speed": "ความเร็วลม",
    "precipitation": "ปริมาณฝน",
    "hour_sin": "ช่วงเวลาของวัน",
    "hour_cos": "ช่วงเวลาของวัน",
    "month_sin": "ช่วงฤดูกาล",
    "month_cos": "ช่วงฤดูกาล",
    "dayofweek": "วันในสัปดาห์",
    "wind_dir_sin": "ทิศทางลม",
    "wind_dir_cos": "ทิศทางลม",
    "pressure": "ความกดอากาศ",
    "lat": "ตำแหน่งทางภูมิศาสตร์",
    "lon": "ตำแหน่งทางภูมิศาสตร์",
    "fire_hotspot_count_100km_24h": "จุดความร้อนจากไฟป่าในพื้นที่ใกล้เคียง",
    "nb_trend_12h": "แนวโน้มฝุ่นของจังหวัดข้างเคียง",
    # ไม่ใช่ feature จริง เป็นกลุ่มที่สรุปวันนี้รวมไว้ ดู _PM25_HISTORY_FEATURES
    "pm25_history": "ค่าฝุ่นที่วัดได้ในช่วงที่ผ่านมา",
}

# คำอธิบายของแต่ละคู่ (feature, ทิศทาง SHAP) เล่าเป็นปรากฏการณ์แทนชื่อ feature ดิบอย่าง "pm25_lag_3"
# ใช้ทั้งสรุปวันนี้ (h=12) และแผง SHAP รายชั่วโมงทุก horizon (/api/forecast/shap) จึงต้องจริงทุก horizon
# คู่ที่ไม่มีในตาราง (wind_dir, lat/lon, roll_std, temp ฝั่ง down) ใช้ชื่อจาก _FEATURE_NAME_TH แทน ไม่เดาเหตุผลมาเขียน
#
# "up"/"down" = ปัจจัยนี้ดันค่าพยากรณ์ให้สูงขึ้น/ต่ำลง เทียบกับค่าเฉลี่ยของโมเดล ไม่ใช่การเปลี่ยนตามเวลา
# จึงเขียนเป็น "สภาพ" (ลมอ่อน, ความชื้นต่ำ) ไม่ใช้คำว่า "ขึ้น/ลดลง" ยกเว้น nb_trend_12h ที่เป็นแนวโน้มจริง
#
# ทิศทางวัดจากโมเดลจริงบนชุดทดสอบ (h=1/6/12/24 ทั้ง LGB/XGB) ด้วย scripts/diagnostics/check_nlg_factor_directions.py
# ไม่ได้เขียนจากสมมติฐาน เช่น ความชื้นดันฝุ่นขึ้นตอนความชื้น "ต่ำ" ถ้า retrain โมเดลต้องรันใหม่แล้วแก้ตารางนี้ตาม
#
# ฝุ่น 3/6/12 ชม.ก่อน และค่าเฉลี่ย 6/24 ชม. ไม่บอกทิศทาง: โมเดลทาย residual และค่าฝุ่นย้อนหลังเกี่ยวกันมาก
# SHAP จึงแบ่งผลหักล้างกัน แปลทีละตัวเป็นประโยคจะไม่ตรงความจริง ปัจจัยเหล่านี้ยังติดอันดับได้แต่ไม่บอกทิศ
# ตัวเลข 3/6/12/24 ในข้อความต้องอยู่ใน _NLG_ALLOWED_NUMBERS ด้วย
_FACTOR_NARRATIVE_TH = {
    ("pm25_lag_1", "up"): "ค่าฝุ่นชั่วโมงล่าสุดอยู่ในระดับสูง",
    ("pm25_lag_1", "down"): "ค่าฝุ่นชั่วโมงล่าสุดอยู่ในระดับต่ำ",
    ("pm25_lag_3", "up"): "ข้อมูลค่าฝุ่นในช่วง 3 ชั่วโมงที่ผ่านมา",
    ("pm25_lag_3", "down"): "ข้อมูลค่าฝุ่นในช่วง 3 ชั่วโมงที่ผ่านมา",
    ("pm25_lag_6", "up"): "ข้อมูลค่าฝุ่นในช่วง 6 ชั่วโมงที่ผ่านมา",
    ("pm25_lag_6", "down"): "ข้อมูลค่าฝุ่นในช่วง 6 ชั่วโมงที่ผ่านมา",
    ("pm25_lag_12", "up"): "ข้อมูลค่าฝุ่นในช่วง 12 ชั่วโมงที่ผ่านมา",
    ("pm25_lag_12", "down"): "ข้อมูลค่าฝุ่นในช่วง 12 ชั่วโมงที่ผ่านมา",
    ("pm25_lag_24", "up"): "เมื่อวานช่วงเวลาเดียวกันฝุ่นอยู่ในระดับสูง",
    ("pm25_lag_24", "down"): "เมื่อวานช่วงเวลาเดียวกันฝุ่นอยู่ในระดับต่ำ",
    ("pm25_roll_mean_6", "up"): "ข้อมูลค่าเฉลี่ยฝุ่นในช่วง 6 ชั่วโมงล่าสุด",
    ("pm25_roll_mean_6", "down"): "ข้อมูลค่าเฉลี่ยฝุ่นในช่วง 6 ชั่วโมงล่าสุด",
    ("pm25_roll_mean_24", "up"): "ข้อมูลค่าเฉลี่ยฝุ่นในช่วง 24 ชั่วโมงล่าสุด",
    ("pm25_roll_mean_24", "down"): "ข้อมูลค่าเฉลี่ยฝุ่นในช่วง 24 ชั่วโมงล่าสุด",
    # ("temp", "down") ไม่ใส่: ตอนดันลง อุณหภูมิสูงหรือต่ำปนกัน (54-70% สูงกว่า median) ใช้ชื่อปัจจัยแทน
    ("temp", "up"): "อากาศเย็น",
    ("wind_speed", "up"): "ลมอ่อน อากาศนิ่ง",
    ("wind_speed", "down"): "ลมพัดแรง ช่วยระบายฝุ่น",
    ("precipitation", "up"): "อากาศแห้ง ไม่มีฝนช่วยชะล้างฝุ่น",
    ("precipitation", "down"): "มีฝนตกในพื้นที่ ช่วยชะล้างฝุ่นออกจากอากาศ",
    ("pressure", "up"): "ความกดอากาศสูง อากาศปิด กักฝุ่นไว้ใกล้พื้น",
    ("pressure", "down"): "ความกดอากาศต่ำ อากาศถ่ายเทได้ดี",
    ("humidity", "up"): "อากาศแห้ง ความชื้นต่ำ",
    ("humidity", "down"): "ความชื้นในอากาศสูง",
    ("fire_hotspot_count_100km_24h", "up"): "พบจุดความร้อนจากการเผาในพื้นที่ใกล้เคียงจำนวนมาก",
    ("fire_hotspot_count_100km_24h", "down"): "มีจุดความร้อนจากการเผาในพื้นที่ใกล้เคียงน้อย",
    # ตัวเดียวที่เป็นแนวโน้มตามเวลาจริง (ค่าเปลี่ยนของจังหวัดข้างเคียงใน 12 ชม.) จึงใช้คำว่าเพิ่มขึ้น/ลดลงได้
    # ไม่เขียนว่า "กำลังเคลื่อนเข้าพื้นที่" เพราะเป็นการเดาว่าฝุ่นเคลื่อนมา ไม่ได้มาจากข้อมูล
    ("nb_trend_12h", "up"): "ฝุ่นในจังหวัดใกล้เคียงกำลังเพิ่มขึ้น",
    ("nb_trend_12h", "down"): "ฝุ่นในจังหวัดใกล้เคียงกำลังลดลง",
    # กลุ่มค่าฝุ่นย้อนหลังของสรุปวันนี้ (_PM25_HISTORY_FEATURES) ไม่บอกทิศทางเหมือนสมาชิกแต่ละตัว
    ("pm25_history", "up"): "ค่าฝุ่นที่วัดได้ในช่วงหลายชั่วโมงที่ผ่านมา",
    ("pm25_history", "down"): "ค่าฝุ่นที่วัดได้ในช่วงหลายชั่วโมงที่ผ่านมา",
}


def _factor_narrative_th(feature_name, direction):
    return _FACTOR_NARRATIVE_TH.get((feature_name, direction), _feature_name_th(feature_name))


# คำบรรยายปัจจัยในสรุปวันนี้ของวันแนวโน้มทรงตัว LLM ลอกบรรทัดปัจจัยแทบคำต่อคำ จึงใส่ผลไว้ในบรรทัดเลย
# - ฝุ่นเมื่อวานเป็นเบาะแสว่าวันนี้น่าจะคล้ายกัน ไม่ใช่สาเหตุ ถ้าบรรยายแบบสาเหตุจะอ่านแปลก
# - ปัจจัยฝั่งดันขึ้นบอกแค่สภาพ (เช่น "อากาศแห้ง") ถ้าไม่บอกผล LLM มักรวมเข้ากับฝั่งดันลง
#   เป็น "อากาศแห้งและลมพัดแรงช่วยระบายฝุ่น" ซึ่งผิดทิศ ใช้คำว่าไม่ช่วยให้ลดลง ไม่บอกว่าทำให้สูงขึ้น
#   เพราะแนวโน้มรวมทรงตัว
# วันที่แนวโน้มขึ้นหรือลงไม่ใช้ เพราะ "จะไม่สูงขึ้น" จะขัดกับแนวโน้ม แผงปัจจัยรายชั่วโมงก็ไม่ใช้
_FLAT_DAY_NARRATIVE_TH = {
    ("pm25_lag_24", "up"): "เมื่อวานช่วงเวลาเดียวกันฝุ่นอยู่ในระดับสูง จึงคาดว่าวันนี้ฝุ่นจะยังไม่ลดลง",
    ("pm25_lag_24", "down"): "เมื่อวานช่วงเวลาเดียวกันฝุ่นก็อยู่ในระดับต่ำ จึงคาดว่าวันนี้ฝุ่นจะไม่สูงขึ้น",
    ("humidity", "up"): "อากาศแห้ง ความชื้นต่ำ ไม่ช่วยให้ฝุ่นลดลง",
    ("wind_speed", "up"): "ลมอ่อน อากาศนิ่ง ไม่ช่วยระบายฝุ่น",
    ("fire_hotspot_count_100km_24h", "up"): "พบจุดความร้อนจากการเผาในพื้นที่ใกล้เคียงจำนวนมาก ไม่ช่วยให้ฝุ่นลดลง",
    ("nb_trend_12h", "up"): "ฝุ่นในจังหวัดใกล้เคียงกำลังเพิ่มขึ้น ไม่ช่วยให้ฝุ่นในพื้นที่ลดลง",
    ("temp", "up"): "อากาศเย็น ไม่ช่วยให้ฝุ่นลดลง",
}


def _summary_factor_narrative(feature_name, direction, trend_direction=None):
    """คำบรรยายปัจจัยที่ใส่ใน prompt สรุปวันนี้ วันแนวโน้มทรงตัวใช้ _FLAT_DAY_NARRATIVE_TH ก่อนถ้ามี"""
    if trend_direction == "flat" and (feature_name, direction) in _FLAT_DAY_NARRATIVE_TH:
        return _FLAT_DAY_NARRATIVE_TH[(feature_name, direction)]
    return _factor_narrative_th(feature_name, direction)


_USER_GROUP_TONE = {
    "ทั่วไป": "ให้คำแนะนำทั่วไปที่เหมาะกับคนทั่วไป",
    "เด็ก-ผู้สูงอายุ": (
        "เน้นย้ำว่ากลุ่มเด็กและผู้สูงอายุไวต่อฝุ่นมากกว่าคนทั่วไป แต่คำแนะนำต้องสอดคล้องกับระดับ"
        "คุณภาพอากาศจริงเสมอ ห้ามย้อนแย้งกัน — ถ้าอากาศอยู่ในเกณฑ์ดีมาก/ดี ให้เขียนเชิงให้ความมั่นใจ "
        "แค่แนะนำให้สังเกตอาการตนเองเบาๆ พอ ห้ามแนะนำให้หลีกเลี่ยงหรือลดกิจกรรมกลางแจ้งโดยไม่มีเหตุผล"
        "รองรับจากระดับจริง"
    ),
    "มีโรคประจำตัว": (
        "เน้นย้ำว่าผู้มีโรคประจำตัวทางเดินหายใจไวต่อฝุ่นมากกว่าคนทั่วไป แต่คำแนะนำต้องสอดคล้องกับระดับ"
        "คุณภาพอากาศจริงเสมอ ห้ามย้อนแย้งกัน — ถ้าอากาศอยู่ในเกณฑ์ดีมาก/ดี ให้เขียนเชิงให้ความมั่นใจ "
        "แค่แนะนำให้สังเกตอาการตนเองเบาๆ พอ ห้ามแนะนำให้หลีกเลี่ยงหรือลดกิจกรรมกลางแจ้งโดยไม่มีเหตุผล"
        "รองรับจากระดับจริง"
    ),
}

# ใช้ตรวจ risk_group ตอนสมัครและแก้โปรไฟล์ ค่านี้มีผลกับโทนของ NLG และเกณฑ์เตือน
VALID_RISK_GROUPS = set(_USER_GROUP_TONE.keys())

# คำแนะนำเฉพาะของแต่ละ (กลุ่มเสี่ยง, ระดับฝุ่นจริง) ใส่เพิ่มใน prompt คู่กับ _USER_GROUP_TONE ไม่ได้ใช้แทน
# เป็นแนวทางให้ LLM เลือกใช้ ไม่บังคับให้ยกไปทั้งประโยค ข้อความที่ได้ยังต้องผ่าน validate_health_message() เหมือนเดิม
# (ข้อความใน _USER_GROUP_TONE ห้ามแก้ เพราะ tests/manual/test_risk_group_e2e.py เทียบข้อความตรงๆ)
# ระดับที่เริ่มแนะนำหน้ากากอ้างอิงประกาศกรมควบคุมมลพิษ เรื่อง ดัชนีคุณภาพอากาศของประเทศไทย พ.ศ. 2566
# (กลุ่มเสี่ยงตั้งแต่ระดับปานกลาง ประชาชนทั่วไปตั้งแต่ระดับเริ่มมีผลกระทบต่อสุขภาพ) ให้ตรงกับ PROTECTIVE_ADVICE_RULES
# แต่ไม่ใช่คำแนะนำทางการแพทย์
_RISK_GROUP_ACTION_HINTS = {
    ("ทั่วไป", "ดีมาก"): "ทำกิจกรรมกลางแจ้งได้เต็มที่ตามปกติ",
    ("ทั่วไป", "ดี"): "ทำกิจกรรมกลางแจ้งได้ตามปกติ",
    ("ทั่วไป", "ปานกลาง"): "ยังทำกิจกรรมกลางแจ้งได้ตามปกติ แต่ควรสังเกตอาการตนเองหากรู้สึกระคายเคือง",
    ("ทั่วไป", "เริ่มมีผลกระทบต่อสุขภาพ"): "ควรลดระยะเวลาหรือความหนักของกิจกรรมกลางแจ้งลงจากปกติ และสวมหน้ากากป้องกันฝุ่นเมื่ออยู่นอกอาคาร",
    ("ทั่วไป", "มีผลกระทบต่อสุขภาพ"): "ควรเลี่ยงกิจกรรมกลางแจ้งที่ใช้แรงมาก และสวมหน้ากาก N95 หากจำเป็นต้องออกนอกอาคาร",
    ("เด็ก-ผู้สูงอายุ", "ดีมาก"): "เด็กและผู้สูงอายุทำกิจกรรมกลางแจ้งได้ตามปกติ",
    ("เด็ก-ผู้สูงอายุ", "ดี"): "เด็กและผู้สูงอายุทำกิจกรรมกลางแจ้งได้ตามปกติ แต่ควรสังเกตอาการหากทำกิจกรรมต่อเนื่องเป็นเวลานาน",
    ("เด็ก-ผู้สูงอายุ", "ปานกลาง"): "เด็กและผู้สูงอายุควรลดระยะเวลาทำกิจกรรมกลางแจ้งลงบ้าง สวมหน้ากากป้องกันฝุ่นเมื่อออกนอกอาคาร และสังเกตอาการระคายเคืองตาหรือจมูก",
    ("เด็ก-ผู้สูงอายุ", "เริ่มมีผลกระทบต่อสุขภาพ"): "เด็กและผู้สูงอายุควรเลี่ยงกิจกรรมกลางแจ้งที่ใช้แรงมาก และสวมหน้ากากป้องกันฝุ่นหากต้องออกนอกอาคาร",
    ("เด็ก-ผู้สูงอายุ", "มีผลกระทบต่อสุขภาพ"): "เด็กและผู้สูงอายุควรงดกิจกรรมกลางแจ้ง อยู่ในอาคารที่มีอากาศถ่ายเทดี และสวมหน้ากาก N95 หากจำเป็นต้องออกนอกอาคาร",
    ("มีโรคประจำตัว", "ดีมาก"): "ผู้มีโรคประจำตัวทำกิจกรรมกลางแจ้งได้ตามปกติ",
    ("มีโรคประจำตัว", "ดี"): "ผู้มีโรคประจำตัวทำกิจกรรมกลางแจ้งได้ตามปกติ แต่ควรพกยาประจำตัวติดตัวไว้เสมอ",
    ("มีโรคประจำตัว", "ปานกลาง"): "ผู้มีโรคประจำตัวทางเดินหายใจควรลดกิจกรรมกลางแจ้งที่ใช้แรงมาก สวมหน้ากากป้องกันฝุ่นเมื่อออกนอกอาคาร และพกยาประจำตัวติดตัว",
    ("มีโรคประจำตัว", "เริ่มมีผลกระทบต่อสุขภาพ"): "ผู้มีโรคประจำตัวควรเลี่ยงกิจกรรมกลางแจ้ง พกยาประจำตัวติดตัวเสมอ และสวมหน้ากาก N95 หากต้องออกนอกอาคาร",
    ("มีโรคประจำตัว", "มีผลกระทบต่อสุขภาพ"): "ผู้มีโรคประจำตัวควรงดออกนอกอาคารโดยไม่จำเป็น พกยาประจำตัวติดตัวตลอดเวลา และสวมหน้ากาก N95 เมื่อจำเป็นต้องออกนอกอาคาร",
}


def _action_hint_th(risk_group, status):
    return _RISK_GROUP_ACTION_HINTS.get((risk_group, status), "")


# ระดับปานกลาง (25.1-37.5) อยู่เหนือเกณฑ์แจ้งเตือนของกลุ่มเสี่ยง (25.0) ทั้งช่วง กราฟรายชั่วโมงจึงขึ้นป้าย "เสี่ยง"
# แต่ชื่อระดับตามประกาศ คพ. เป็นชื่อเดียวกันทุกกลุ่ม ถ้าสรุปบอกแค่ "ปานกลาง" จะอ่านเหมือนขัดกับกราฟ
# จึงให้สรุปของกลุ่มเสี่ยงบอกเพิ่มหนึ่งประโยคว่าระดับนี้ควรระวังแล้วสำหรับกลุ่มนี้ โดยไม่เปลี่ยนชื่อระดับ
_AT_RISK_GROUP_LABEL_TH = {"เด็ก-ผู้สูงอายุ": "เด็กและผู้สูงอายุ", "มีโรคประจำตัว": "ผู้มีโรคประจำตัว"}


def _at_risk_caution_rule_th(risk_group, status, daily_avg_pm25):
    label = _AT_RISK_GROUP_LABEL_TH.get(risk_group)
    if label is None or status != "ปานกลาง" or daily_avg_pm25 <= effective_threshold_for(risk_group):
        return ""
    return (f'ผู้อ่านเป็น{label} ฝุ่นระดับนี้ถือว่าควรระวังแล้วสำหรับกลุ่มนี้ แม้ชื่อระดับจะเป็นปานกลาง '
            f'ในส่วน (3) ให้เริ่มด้วยประโยคสั้นๆ ทำนอง "สำหรับ{label} ระดับนี้ถือว่าควรระวังแล้ว" แล้วจึงให้คำแนะนำ '
            f'ห้ามเปลี่ยนชื่อระดับในส่วน (1) ')


# การ์ด "คำแนะนำวันนี้" หน้าแรก แสดงวิธีป้องกันตัว 0-4 ข้อตามกลุ่มเสี่ยงและระดับฝุ่น
# ไม่มีเรื่องออกแรงหรือเวลาที่เหมาะ เพราะอยู่ในการ์ดความเสี่ยงตามกิจกรรมแล้ว
# ส่งไปแค่ id ส่วนข้อความ ภาพ และคำแปลอยู่ใน DailyAdviceCard.vue เพราะต้องสลับภาษาได้
# คนละอันกับ _RISK_GROUP_ACTION_HINTS ข้างบนซึ่งใช้กับ NLG รายวัน
PROTECTIVE_ADVICE_ITEMS = ("mask", "n95", "window", "purifier", "symptom", "medicine")
PROTECTIVE_ADVICE_RULES = {
    "ทั่วไป": {
        "ดีมาก": [], "ดี": [], "ปานกลาง": ["symptom"],
        "เริ่มมีผลกระทบต่อสุขภาพ": ["mask", "window", "symptom"],
        "มีผลกระทบต่อสุขภาพ": ["n95", "window", "purifier", "symptom"],
    },
    "เด็ก-ผู้สูงอายุ": {
        "ดีมาก": [], "ดี": [], "ปานกลาง": ["mask", "symptom"],
        "เริ่มมีผลกระทบต่อสุขภาพ": ["mask", "window", "purifier", "symptom"],
        "มีผลกระทบต่อสุขภาพ": ["n95", "window", "purifier", "symptom"],
    },
    "มีโรคประจำตัว": {
        "ดีมาก": [], "ดี": ["medicine"], "ปานกลาง": ["medicine", "mask", "symptom"],
        "เริ่มมีผลกระทบต่อสุขภาพ": ["n95", "medicine", "window", "purifier"],
        "มีผลกระทบต่อสุขภาพ": ["n95", "medicine", "window", "purifier"],
    },
}


def protective_advice_config(risk_group):
    """ส่งตารางคำแนะนำครบทั้ง 5 ระดับของกลุ่มเสี่ยงนี้ ไม่ใช่แค่ระดับตอนนี้

    หน้าเว็บเลือกแถวเองจาก current.status เพราะค่าตอนนี้รีเฟรชทุก 2 นาทีผ่าน /api/current_pm25
    โดยไม่ได้โหลด /api/forecast ใหม่ ทำแบบเดียวกับ risk_score_config
    ถ้าไม่รู้จัก risk_group ที่ส่งมา จะใช้ของกลุ่มทั่วไป"""
    rules = PROTECTIVE_ADVICE_RULES.get(risk_group, PROTECTIVE_ADVICE_RULES["ทั่วไป"])
    return {level: list(ids) for level, ids in rules.items()}

_NLG_SYSTEM_PROMPT = (
    "คุณเป็นผู้ช่วยอธิบายค่าพยากรณ์คุณภาพอากาศ PM2.5 ให้ประชาชนทั่วไปฟัง ตอบเป็นภาษาไทยเท่านั้น "
    "ความยาวไม่เกิน 2-3 ประโยค กระชับ เข้าใจง่าย ห้ามใช้ศัพท์เทคนิคหรือชื่อโมเดล/ฟีเจอร์ตรงๆ "
    "(ห้ามพูดคำว่า SHAP, feature, lag, rolling, โมเดล) ให้อธิบายด้วยภาษาที่คนทั่วไปคุ้นเคยแทน "
    "ห้ามวินิจฉัยโรคหรือให้คำแนะนำเชิงคลินิกใดๆ ให้แนะนำเฉพาะการวางแผนกิจกรรมกลางแจ้งตามระดับฝุ่นเท่านั้น "
    'เรียกผู้อ่านว่า "คุณ" เท่านั้น ห้ามใช้ "ท่าน" และลงท้ายข้อความด้วย "ครับ" '
    'ห้ามขึ้นต้นด้วยคำทักทาย เช่น "คุณครับ" หรือ "สวัสดีครับ" ให้เริ่มประโยคแรกที่สภาพคุณภาพอากาศเลย'
)

_NLG_LEADING_GREETING_RE = re.compile(r"^\s*(?:สวัสดี|คุณ)ครับ[\s,!.]*")


def _strip_leading_greeting(text):
    stripped = _NLG_LEADING_GREETING_RE.sub("", text, count=1)
    return stripped, stripped != text

def _feature_name_th(feature_name):
    return _FEATURE_NAME_TH.get(feature_name, feature_name)


# ค่าฝุ่นย้อนหลังที่ทิศ SHAP แปลทีละตัวไม่ได้ (ดูคอมเมนต์เหนือ _FACTOR_NARRATIVE_TH) สรุปวันนี้รวมเป็นปัจจัยเดียว
# ก่อนจัดอันดับ ถ้าไม่รวม ตัวพวกนี้จะกิน 3 อันดับแรกเกือบครึ่ง ข้อความออกมาเป็น "เกิดจากฝุ่นสะสม
# ในช่วงที่ผ่านมา" ซ้ำๆ ไม่เหลือสาเหตุที่ผู้อ่านเข้าใจได้
# ค่า SHAP บวกกันได้ ผลของกลุ่มจึงเท่ากับผลรวมของสมาชิก ถ้าสมาชิกหักล้างกัน ผลรวมจะเล็กและตกอันดับเอง
# ฝุ่นชั่วโมงล่าสุด (lag_1) กับฝุ่นเมื่อวาน (lag_24) ไม่รวม เพราะมีคำอธิบายตามทิศที่วัดจากโมเดลแล้ว
# ใช้กับสรุปวันนี้เท่านั้น แผง SHAP รายชั่วโมง (/api/forecast/shap) ยังแสดงทีละ feature
_PM25_HISTORY_GROUP = "pm25_history"
_PM25_HISTORY_FEATURES = (
    "pm25_lag_3", "pm25_lag_6", "pm25_lag_12",
    "pm25_roll_mean_6", "pm25_roll_mean_24", "pm25_roll_std_6", "pm25_roll_std_24",
)
# ปัจจัยที่ไม่บอกว่าดันขึ้นหรือดันลง สรุปวันนี้ไม่ส่งเข้า prompt LLM จะได้ไม่เอาไปอธิบายทิศทาง
_DIRECTIONLESS_FACTORS = (_PM25_HISTORY_GROUP,) + _PM25_HISTORY_FEATURES


def _group_shap_pairs(shap_pairs):
    """รวมสมาชิก _PM25_HISTORY_FEATURES เป็นคู่เดียว (_PM25_HISTORY_GROUP, ผลรวม SHAP) แล้วเรียงตาม |SHAP| ใหม่

    คืน (list ของ (feature, SHAP) หลังรวมกลุ่ม, {สมาชิก: ค่า SHAP} ไว้เก็บลง nlg_inputs)"""
    grouped, members = [], {}
    for name, val in shap_pairs or []:
        if name in _PM25_HISTORY_FEATURES:
            members[name] = float(val)
        else:
            grouped.append((name, val))
    if members:
        grouped.append((_PM25_HISTORY_GROUP, sum(members.values())))
    grouped.sort(key=lambda p: abs(p[1]), reverse=True)
    return grouped, members


# พิกัดสถานีคงที่ทุกวัน ไม่ใช่สาเหตุที่ผู้อ่านทำอะไรได้ สรุปวันนี้จึงไม่ใส่ใน prompt อันดับถัดไปขึ้นมาแทน
_SUMMARY_EXCLUDED_FACTORS = ("lat", "lon")


def _top_shap_factors(shap_pairs, limit=3):
    """ปัจจัยที่ส่งเข้า prompt สรุปวันนี้ ใช้ทั้งตอนสร้าง prompt และตอนเก็บลง daily_nlg_log.nlg_inputs
    จะได้เป็นชุดเดียวกันเสมอ"""
    grouped, _ = _group_shap_pairs(shap_pairs)
    return [p for p in grouped if p[0] not in _SUMMARY_EXCLUDED_FACTORS][:limit]


def _has_directional_narrative(feature_name, direction):
    """ปัจจัยนี้มีคำบรรยายตามทิศใน _FACTOR_NARRATIVE_TH ไหม ถ้าไม่มี (เช่น อุณหภูมิฝั่งดันลง ทิศทางลม)
    prompt จะมีแค่ชื่อปัจจัย จึงไม่ส่งเข้า prompt ไม่งั้น LLM เขียนเป็นเหตุผลตามหัวข้อกลุ่มเอง"""
    return (feature_name, direction) in _FACTOR_NARRATIVE_TH and feature_name not in _DIRECTIONLESS_FACTORS


def _shap_direction(val):
    return "up" if val > 0 else "down"


def _factor_in_prompt(name, val):
    """ส่งเข้า prompt เฉพาะปัจจัยที่บอกทิศได้ ปัจจัยที่ไม่บอกทิศ (เช่น ค่าฝุ่นย้อนหลัง) LLM เขียนออกมาเป็น
    ประโยคเรื่องการทำงานของโมเดล เช่น "ค่าฝุ่นที่ผ่านมามีผลต่อการพยากรณ์" ซึ่งผู้อ่านเอาไปใช้ไม่ได้
    ไม่ดึงอันดับถัดไปมาแทน เพราะอันดับ 4-5 มักมีค่า SHAP น้อย ได้เหตุผลที่อ่อนกว่า"""
    return _has_directional_narrative(name, _shap_direction(val))


# หัวข้อเดียวกันทุกแนวโน้ม ถ้าเปลี่ยนหัวข้อของวันทรงตัวเป็น "ไม่ลดลง/ไม่สูงขึ้น" LLM ลอกหัวข้อไปใส่ทุกข้อความ
# อ่านแข็ง วันทรงตัวจึงคุมด้วยกฎใน _FACTOR_GROUP_RULE_FLAT และคำบรรยายใน _FLAT_DAY_NARRATIVE_TH แทน
_FACTOR_SECTION_HEADERS = {
    "up": "ปัจจัยที่ทำให้ค่าฝุ่นที่พยากรณ์สูงขึ้น:",
    "down": "ปัจจัยที่ช่วยให้ค่าฝุ่นที่พยากรณ์ต่ำลง:",
}


def _format_shap_factor_lines(shap_pairs, limit=3, trend_direction=None):
    """แบ่งปัจจัยตามทิศ SHAP: ดันค่าพยากรณ์ขึ้น / ดันลง
    ถ้าส่งเป็นรายการเดียว LLM อาจเอาปัจจัยที่ดันขึ้นไปอธิบายว่าทำไมฝุ่นลดลง
    trend_direction == "flat" ใช้คำบรรยายของวันทรงตัว"""
    top_factors = [(n, v) for n, v in _top_shap_factors(shap_pairs, limit) if _factor_in_prompt(n, v)]
    if not top_factors:
        return "- ไม่มีข้อมูลปัจจัยเพิ่มเติมสำหรับรอบนี้"
    sections = {"up": [], "down": []}
    for name, val in top_factors:
        direction = _shap_direction(val)
        sections[direction].append(f"- {_summary_factor_narrative(name, direction, trend_direction)}")
    return "\n".join(
        _FACTOR_SECTION_HEADERS[key] + "\n" + "\n".join(lines)
        for key, lines in sections.items() if lines
    )


def _trend_fact_th(trend):
    direction, period = trend
    if direction == "flat":
        return "มีแนวโน้มทรงตัวตลอด 24 ชั่วโมงข้างหน้า ไม่เปลี่ยนแปลงมาก"
    verb = "สูงขึ้น" if direction == "up" else "ลดลง"
    return f"มีแนวโน้ม{verb}ชัดเจนในช่วง{period}"


_FACTOR_GROUP_RULE = (
    "ใช้ปัจจัยให้ตรงกลุ่ม: ปัจจัยที่ทำให้ค่าฝุ่นสูงขึ้น ห้ามใช้เป็นเหตุผลว่าฝุ่นลดลงหรืออากาศดี "
    "และปัจจัยที่ช่วยให้ค่าฝุ่นต่ำลง ห้ามใช้เป็นเหตุผลว่าฝุ่นสูงขึ้นหรืออากาศแย่ "
    "ถ้ามีทั้งสองกลุ่ม ให้บอกว่าอะไรทำให้ฝุ่นสูงขึ้นและอะไรช่วยให้ลดลง "
)
# วันทรงตัว: ค่าฝุ่นไม่ได้ขึ้นหรือลงจริง ถ้าเขียนว่าปัจจัยทำให้ฝุ่นสูงขึ้น ผู้อ่านจะเข้าใจว่าฝุ่นกำลังขึ้น
# ให้อธิบายเป็นสภาพด้วยคำทั่วไปแทน, แยกสองกลุ่มด้วย "แต่/ส่วน" กันการรวมปัจจัยต่างกลุ่ม,
# ห้าม "ไม่มีผล" เพราะ LLM เคยเขียนว่าปัจจัยฝั่งดันขึ้นไม่ส่งผลกระทบ, ห้าม "จาง" เพราะอ่านแล้วไม่เป็นธรรมชาติ
_FACTOR_GROUP_RULE_FLAT = (
    "ใช้ปัจจัยให้ตรงกลุ่ม: ปัจจัยที่ทำให้ค่าฝุ่นสูงขึ้น ห้ามใช้เป็นเหตุผลว่าอากาศดี "
    "และปัจจัยที่ช่วยให้ค่าฝุ่นต่ำลง ห้ามใช้เป็นเหตุผลว่าอากาศแย่ "
    "แนวโน้มวันนี้ทรงตัว ค่าฝุ่นจึงไม่ได้สูงขึ้นหรือลดลงจริง ห้ามเขียนว่าปัจจัยใดทำให้ฝุ่นสูงขึ้น "
    "เพิ่มขึ้น หรือลดลง ให้อธิบายปัจจัยเป็นสภาพที่เกิดขึ้นด้วยคำที่คนทั่วไปใช้ "
    "เช่น ลมพัดแรงช่วยระบายฝุ่น หรืออากาศแห้งไม่ช่วยให้ฝุ่นลดลง ไม่ต้องลอกชื่อหัวข้อกลุ่มมาใส่ในข้อความ "
    'ห้ามเขียนว่าปัจจัยใด "ไม่มีผล" หรือ "ไม่ส่งผลกระทบ" ถ้ามีทั้งสองกลุ่ม '
    'ให้แยกปัจจัยสองกลุ่มด้วยคำว่า "แต่" หรือ "ส่วน" ห้ามรวมปัจจัยต่างกลุ่มไว้ในวลีเดียวกัน '
    'ห้ามใช้คำว่า "จาง" '
)
# วันที่แนวโน้มลดลงแต่ปัจจัยที่ส่งไปดันค่าขึ้นทั้งหมด: ทิศของปัจจัยเทียบกับค่าเฉลี่ยของโมเดล ไม่ได้เทียบตามเวลา
# ปัจจัยพวกนี้จึงอธิบายว่าทำไมฝุ่นยังอยู่ในระดับนี้ ไม่ใช่สาเหตุที่ลดลง ถ้าใช้กฎปกติ LLM เขียนว่า
# "แนวโน้มลดลง เนื่องจากฝุ่นในจังหวัดใกล้เคียงเพิ่มขึ้น" เกือบทุกข้อความ กฎอย่างเดียวไม่พอ ต้องมีรูปประโยคให้ด้วย
_FACTOR_GROUP_RULE_DOWN_ALL_UP = (
    "ใช้ปัจจัยให้ตรงกลุ่ม: แนวโน้มวันนี้ลดลง แต่ปัจจัยที่ให้มาทั้งหมดเป็นปัจจัยที่ทำให้ค่าฝุ่นสูงขึ้น "
    "ปัจจัยเหล่านี้อธิบายว่าทำไมฝุ่นยังอยู่ในระดับนี้ ไม่ได้เป็นสาเหตุที่ฝุ่นลดลง "
    "ห้ามเขียนต่อจากแนวโน้มว่าลดลงเพราะ เนื่องจาก หรือเกิดจากปัจจัยเหล่านี้ และห้ามเขียนว่าค่าฝุ่นสูงขึ้น "
    "ไม่ต้องลอกชื่อหัวข้อกลุ่มมาใส่ในข้อความ "
    'ให้เชื่อมปัจจัยกับแนวโน้มด้วยคำว่า "แต่" ตามแบบนี้ '
    '"…และมีแนวโน้มลดลงชัดเจนในช่วง… แต่ฝุ่นยังอยู่ในระดับนี้เพราะ…" '
)


def _factor_group_rule_for(shap_pairs, trend_direction):
    if trend_direction == "flat":
        return _FACTOR_GROUP_RULE_FLAT
    sent = [v for n, v in _top_shap_factors(shap_pairs) if _factor_in_prompt(n, v)]
    if trend_direction == "down" and sent and all(_shap_direction(v) == "up" for v in sent):
        return _FACTOR_GROUP_RULE_DOWN_ALL_UP
    return _FACTOR_GROUP_RULE


def _build_daily_nlg_prompt(daily_avg_pm25, status, shap_pairs, risk_group="ทั่วไป", trend=("flat", None)):
    factor_lines = _format_shap_factor_lines(shap_pairs, trend_direction=trend[0])
    factor_rule = _factor_group_rule_for(shap_pairs, trend[0])
    tone = _USER_GROUP_TONE.get(risk_group, _USER_GROUP_TONE["ทั่วไป"])
    action_hint = _action_hint_th(risk_group, status)
    caution_rule = _at_risk_caution_rule_th(risk_group, status, daily_avg_pm25)
    trend_fact = _trend_fact_th(trend)

    return (
        f'ค่าเฉลี่ย PM2.5 ตลอดวันนี้ (สรุปจากค่าพยากรณ์ล่วงหน้า 24 ชั่วโมง) '
        f'อยู่ที่ {daily_avg_pm25} ไมโครกรัม/ลูกบาศก์เมตร ซึ่งจัดอยู่ในระดับคุณภาพอากาศ "{status}" {trend_fact}\n\n'
        f"ปัจจัยที่มีผลต่อค่าพยากรณ์มากที่สุด (ประเมินจากค่าพยากรณ์ช่วงกลางของ 24 ชั่วโมงข้างหน้า):\n{factor_lines}\n\n"
        f"แนวทางคำแนะนำที่ควรอ้างอิง (เลือกใช้ตามความเหมาะสม ไม่ต้องยกคำมาทั้งหมด): {action_hint}\n\n"
        f"ช่วยเขียนคำอธิบายคุณภาพอากาศวันนี้สั้นๆ ไม่เกิน 2-3 ประโยค ให้ผู้ใช้งานทั่วไปเข้าใจง่าย "
        f"เรียงเนื้อหาตามลำดับนี้: "
        f"(1) สถานการณ์วันนี้ (ระดับคุณภาพอากาศ) และแนวโน้มตามข้อเท็จจริงที่ให้ไว้ข้างต้นเป๊ะๆ ห้ามเปลี่ยนทิศทาง"
        f"แนวโน้มเอง ห้ามพูดตัวเลขค่าเฉลี่ย {daily_avg_pm25} ซ้ำอีก (มีตัวเลขแสดงแยกไว้บนหน้าจออยู่แล้ว ไม่ต้องย้ำ) "
        f"(2) สาเหตุหลักโดยอ้างอิงจากปัจจัยที่ให้มาข้างต้นเท่านั้น ห้ามเดาสาเหตุเอง "
        f"ห้ามระบุช่วงเวลาของวัน (เช่น ช่วงเช้า ช่วงบ่าย ช่วงเย็น กลางคืน) เว้นแต่ข้อเท็จจริงด้านบนระบุไว้ "
        f'ห้ามใช้คำว่า "สะสม" (เช่น "ฝุ่นสะสม" หรือ "ค่าฝุ่นที่สะสมมา") เพราะข้อมูลที่ให้ไม่ได้บอกว่าฝุ่นสะสมเพิ่มขึ้น '
        f"{factor_rule}"
        f'ปัจจัยที่บอกเป็นสภาพ (เช่น มาก น้อย สูง ต่ำ แห้ง อ่อน) ให้เขียนเป็นสภาพตามนั้น ห้ามเปลี่ยนเป็นการเปลี่ยนแปลง '
        f'(เช่น "จุดความร้อนน้อย" ห้ามเขียนว่า "การเผาลดลง") '
        f'ตอนอธิบายปัจจัย ห้ามใช้คำว่า "แนวโน้ม" (ใช้คำนี้เฉพาะตอนพูดถึงแนวโน้มรวมของวันในส่วน (1)) '
        f"{caution_rule}"
        f"(3) คำแนะนำโดย{tone} "
        f'ต้องใช้คำว่า "{status}" ตรงๆ ในส่วน (1) อย่างน้อยหนึ่งครั้งเสมอ (เช่น "อยู่ในระดับ{status}") '
        f'แม้จะเป็นคำยาวหรือฟังดูเป็นทางการก็ตาม ห้ามเลี่ยงไปใช้คำอื่นแทนทั้งหมด '
        f'ห้ามเอ่ยชื่อระดับคุณภาพอากาศอื่นที่ไม่ใช่ "{status}" เด็ดขาด (เช่น ห้ามพูดถึงคำว่า '
        f'"ปานกลาง" หรือ "เริ่มมีผลกระทบต่อสุขภาพ" ถ้าระดับปัจจุบันไม่ใช่ระดับนั้น) '
        f"ให้บรรยายความระมัดระวังด้วยคำทั่วไปแทนการเอ่ยชื่อระดับ"
    )


def _wait_for_gemini_rate_limit():

    with _gemini_rate_lock:
        now = time.monotonic()
        wait = GEMINI_MIN_CALL_SPACING_S - (now - _gemini_last_call_started_at[0])
        if wait > 0:
            time.sleep(wait)
        _gemini_last_call_started_at[0] = time.monotonic()


def _parse_gemini_retry_delay_s(e):

    try:
        err = e.details.get("error", e.details)
        for d in err.get("details", []):
            if str(d.get("@type", "")).endswith("RetryInfo"):
                return float(str(d["retryDelay"]).rstrip("s"))
    except Exception:
        pass
    return None


def _call_single_gemini_attempt(model, prompt):

    future = _gemini_executor.submit(
        _gemini_client.models.generate_content,
        model=model,
        contents=prompt,
        config=genai_types.GenerateContentConfig(system_instruction=_NLG_SYSTEM_PROMPT),
    )
    try:
        response = future.result(timeout=GEMINI_TIMEOUT_SECONDS)
        return (response.text or "").strip(), None
    except Exception as e:
        return None, e


def _call_gemini(prompt):

    if _gemini_client is None:
        return None

    delay = 1
    for attempt in range(GEMINI_MAX_RETRIES):
        _wait_for_gemini_rate_limit()
        text, e = _call_single_gemini_attempt(GEMINI_MODEL, prompt)
        if e is None:
            return text
        if isinstance(e, FutureTimeoutError):
            print(f"[nlg] Gemini call exceeded {GEMINI_TIMEOUT_SECONDS}s timeout")
            break
        if isinstance(e, genai_errors.APIError):

            if e.code in (429, 503) and attempt < GEMINI_MAX_RETRIES - 1:

                retry_delay = _parse_gemini_retry_delay_s(e)
                wait_s = retry_delay if retry_delay is not None else delay
                source = "retryDelay จริง" if retry_delay is not None else "backoff เดิม (parse ไม่ได้)"
                reason = "429 (quota)" if e.code == 429 else "503 (โมเดลโหลดสูงชั่วคราว)"
                print(f"[nlg] Gemini {reason}, retry {attempt + 1}/{GEMINI_MAX_RETRIES} in {wait_s}s ({source})")
                time.sleep(wait_s)
                delay *= 2
                continue
            print(f"[nlg] Gemini API error (code={e.code})")
        else:
            print(f"[nlg] Gemini call failed ({type(e).__name__})")
        break

    # โมเดลหลักไม่ได้ผล (timeout หรือลองครบแล้ว) ลองโมเดลสำรองอีกครั้งก่อนไปใช้ template
    print(f"[nlg] primary model ({GEMINI_MODEL}) failed, trying fallback model ({GEMINI_FALLBACK_MODEL})")
    _wait_for_gemini_rate_limit()
    text, e = _call_single_gemini_attempt(GEMINI_FALLBACK_MODEL, prompt)
    if e is None:
        print(f"[nlg] fallback model ({GEMINI_FALLBACK_MODEL}) succeeded")
        return text
    print(f"[nlg] fallback model also failed ({type(e).__name__}), falling back to template")
    return None


def _local_llm_request_body(prompt, attempt):
    messages = [{"role": "system", "content": _NLG_SYSTEM_PROMPT}]
    for example_prompt, example_answer in _NLG_FEW_SHOT_EXAMPLES:
        messages += [{"role": "user", "content": example_prompt}, {"role": "assistant", "content": example_answer}]
    messages.append({"role": "user", "content": prompt})
    # seed เดิมกับ prompt เดิมได้ข้อความเดิมทุกตัวอักษร ตอนขอข้อความใหม่ (attempt 1) ต้องเปลี่ยน seed
    # ไม่งั้นได้ข้อความที่เพิ่งไม่ผ่านการตรวจจะกลับมาอีก
    options = dict(LOCAL_LLM_OPTIONS, seed=LOCAL_LLM_OPTIONS.get("seed", 0) + attempt)
    body = {"model": LOCAL_LLM_MODEL, "messages": messages, "stream": False, "options": options,
            "keep_alive": LOCAL_LLM_KEEP_ALIVE}
    if LOCAL_LLM_THINK is not None:
        body["think"] = LOCAL_LLM_THINK
    return body


def _call_local_llm(prompt, attempt=0):
    """เรียกโมเดลบนเครื่องผ่าน Ollama คืนข้อความ หรือ None เมื่อไม่ตอบ/เชื่อมต่อไม่ได้/ได้ข้อความว่าง
    ห้ามโยน exception ออกไป /api/forecast ต้องไม่ล้มเพราะ LLM"""
    if not _local_llm_semaphore.acquire(timeout=LOCAL_LLM_TIMEOUT_S):
        print("[nlg] local LLM busy (queue wait exceeded timeout)")
        return None
    try:
        r = requests.post(f"{LOCAL_LLM_URL}/api/chat", json=_local_llm_request_body(prompt, attempt),
                          timeout=LOCAL_LLM_TIMEOUT_S)
        r.raise_for_status()
        text = (r.json().get("message") or {}).get("content") or ""
    except requests.Timeout:
        print(f"[nlg] local LLM exceeded {LOCAL_LLM_TIMEOUT_S}s timeout")
        return None
    except (requests.RequestException, ValueError) as e:
        print(f"[nlg] local LLM call failed ({type(e).__name__})")
        return None
    finally:
        _local_llm_semaphore.release()
    text = _THINK_TAG_RE.sub("", text).strip()
    return text or None


def _call_llm(prompt, attempt=0, provider=None):
    """จุดเดียวที่สรุปวันนี้เรียกโมเดลภาษา เลือกตาม provider (ไม่ระบุ = NLG_PROVIDER)"""
    if (provider or NLG_PROVIDER) == "local":
        return _call_local_llm(prompt, attempt)
    return _call_gemini(prompt)


def _nlg_model_name(provider=None):
    return LOCAL_LLM_MODEL if (provider or NLG_PROVIDER) == "local" else GEMINI_MODEL


def warm_up_local_llm():
    """โหลดโมเดลเข้า VRAM ตอนแอปเริ่ม คำขอแรกของวันจะได้ไม่ต้องรอโหลด เรียกใน thread พื้นหลัง
    Ollama ไม่ได้รันก็แค่ log บรรทัดเดียว แอปทำงานต่อได้ (สรุปวันนี้จะใช้ template)"""
    if NLG_PROVIDER != "local" and not NLG_COMPARE_LOCAL:
        return
    try:
        r = requests.post(f"{LOCAL_LLM_URL}/api/generate",
                          json={"model": LOCAL_LLM_MODEL, "prompt": "", "keep_alive": LOCAL_LLM_KEEP_ALIVE},
                          timeout=120)
        r.raise_for_status()
        print(f"[nlg] local LLM ready ({LOCAL_LLM_MODEL})")
    except (requests.RequestException, ValueError) as e:
        print(f"[nlg] local LLM not reachable at startup ({type(e).__name__}); daily summary will use template "
              f"until Ollama is running")


# ===== NLG รายวัน (สรุปวันนี้) =====


def get_thai_now():
    """เวลาปัจจุบันตามเวลาไทย (Asia/Bangkok)

    แยกเป็นฟังก์ชันไว้ให้เทส monkeypatch ได้ อย่าใช้วันที่จาก UTC ตรงๆ เพราะช่วง 17:00-23:59 UTC
    ของไทยขึ้นวันใหม่ไปแล้ว"""
    return pd.Timestamp.now(tz="UTC").tz_convert("Asia/Bangkok")


_DAILY_NLG_TABLES = ("daily_nlg_log", "daily_nlg_local_log")  # ชื่อตารางที่ยอมให้ใส่ใน SQL


def get_daily_nlg_row(date_thai, risk_group, province, table="daily_nlg_log"):
    assert table in _DAILY_NLG_TABLES
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute(
        f"""SELECT date_thai, daily_avg_pm25, explanation_text, used_fallback, generated_at_utc
           FROM {table} WHERE date_thai = %s AND risk_group = %s AND province = %s""",
        (date_thai, risk_group, province),
    )
    row = cur.fetchone()
    cur.close()
    conn.close()
    if row is None:
        return None
    return {
        "date_thai": row[0],
        "daily_avg_pm25": row[1],
        "explanation_text": row[2],
        "used_fallback": bool(row[3]),
        "generated_at_utc": row[4],
    }


def save_daily_nlg_row(date_thai, risk_group, province, daily_avg_pm25, explanation_text, used_fallback, generated_at_utc,
                       nlg_inputs=None, table="daily_nlg_log", llm_model=None):
    # nlg_inputs แปลงเป็น JSON ไม่ได้ก็เก็บ NULL แถวสรุปต้องบันทึกได้เสมอ ไม่หายเพราะข้อมูลประกอบ
    nlg_inputs_json = None
    if nlg_inputs is not None:
        try:
            nlg_inputs_json = json.dumps(nlg_inputs, ensure_ascii=False)
        except (TypeError, ValueError) as e:
            print(f"[nlg-daily] nlg_inputs not JSON-serializable ({type(e).__name__}) — saving NULL")
    assert table in _DAILY_NLG_TABLES
    conn = get_db_connection()
    cur = conn.cursor()
    # สองคำขอสร้างแถวเดียวกันพร้อมกันได้ (UNIQUE วัน/กลุ่ม/จังหวัด) แถวแรกชนะ แถวหลังไม่ error
    # คืน False ถ้าแถวนี้มีอยู่แล้ว ผู้เรียกจะได้ไม่ log ว่าสร้างสำเร็จ
    if table == "daily_nlg_log":
        cur.execute(
            """INSERT INTO daily_nlg_log
               (date_thai, risk_group, province, daily_avg_pm25, explanation_text, used_fallback, generated_at_utc, nlg_inputs)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
               ON CONFLICT (date_thai, risk_group, province) DO NOTHING""",
            (date_thai, risk_group, province, daily_avg_pm25, explanation_text, bool(used_fallback), generated_at_utc,
             nlg_inputs_json),
        )
    else:
        cur.execute(
            """INSERT INTO daily_nlg_local_log
               (date_thai, risk_group, province, daily_avg_pm25, explanation_text, used_fallback, generated_at_utc,
                nlg_inputs, llm_model)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
               ON CONFLICT (date_thai, risk_group, province) DO NOTHING""",
            (date_thai, risk_group, province, daily_avg_pm25, explanation_text, bool(used_fallback), generated_at_utc,
             nlg_inputs_json, llm_model),
        )
    inserted = cur.rowcount == 1
    conn.commit()
    cur.close()
    conn.close()
    return inserted


REP_HORIZON_FOR_SHAP = 12
NLG_REGENERATE_ON_INVALID = 1  # ถ้าข้อความไม่ผ่าน validate_health_message ขอข้อความใหม่กี่ครั้ง (0 = ไม่ขอใหม่)


def generate_daily_nlg_explanation(forecast, feature_row, model_used, risk_group="ทั่วไป", details=None, provider=None):
    """สร้างสรุปวันนี้ คืน (daily_avg_pm25, ข้อความ, used_fallback)

    provider: None = ใช้ NLG_PROVIDER, "local" = ใช้ Ollama
    ถ้าส่ง dict มาทาง details จะเติมสิ่งที่ใช้สร้างข้อความลงไป (โมเดล ปัจจัย SHAP ที่อยู่ใน prompt แนวโน้ม
    จำนวนครั้งที่เรียกโมเดลภาษา ข้อความที่ถูกปัดตก) ผู้เรียกเก็บลงคอลัมน์ nlg_inputs ของตารางสรุป"""
    if details is None:
        details = {}
    daily_avg_pm25 = round(sum(f["pm25"] for f in forecast) / len(forecast), 1)
    status = pm25_status(daily_avg_pm25)
    trend = classify_daily_trend(forecast)

    provider = provider or NLG_PROVIDER
    details.update({
        "provider": provider,
        "llm_model": _nlg_model_name(provider),
        "latency_s": [],
        "model_used": model_used,
        "shap_horizon": REP_HORIZON_FOR_SHAP,
        "status": status,
        "trend": {"direction": trend[0], "period": trend[1]},
        "factors": [],
        "shap_error": None,
        "attempts": 0,
        "rejected": [],
        "fallback_reason": None,
    })

    try:
        shap_pairs = get_shap_explanation(model_used, REP_HORIZON_FOR_SHAP, feature_row)
    except Exception as e:
        print(f"[nlg-daily] SHAP explanation failed ({type(e).__name__}): {e}")
        shap_pairs = None
        details["shap_error"] = type(e).__name__

    # 3 อันดับแรกชุดเดียวกับที่ _format_shap_factor_lines() ใช้ in_prompt บอกว่าตัวไหนถูกส่งเข้า prompt จริง
    # ค่า SHAP แปลงเป็น float ให้ json.dumps ได้
    # ปัจจัยกลุ่มค่าฝุ่นย้อนหลังเก็บค่าของสมาชิกไว้ใน members ด้วย ย้อนดูได้ว่ารวมจากอะไร
    # factor_grouping แยกแถวที่รวมกลุ่มแล้วออกจากแถวเก่าที่ยังไม่รวม ใช้ตอนวัดผลก่อนและหลัง
    details["factor_grouping"] = _PM25_HISTORY_GROUP
    # แถวที่มีค่านี้: ไม่มีพิกัดใน prompt, ส่งเฉพาะปัจจัยที่บอกทิศได้, วันทรงตัวใช้กฎและคำบรรยายของวันทรงตัว
    # (หัวข้อเดิม), กลุ่มเสี่ยงที่ระดับปานกลางได้กติกาบอกว่าควรระวังแล้ว, วันแนวโน้มลดลงที่ปัจจัยดันขึ้นทั้งหมด
    # ใช้กฎ _FACTOR_GROUP_RULE_DOWN_ALL_UP ใช้แยกแถวก่อนและหลังตอนวัดผล
    details["factor_rules"] = "no_location+directional_only+flat_natural+at_risk_caution+down_all_up"
    _, history_members = _group_shap_pairs(shap_pairs)
    for name, val in _top_shap_factors(shap_pairs):
        direction = _shap_direction(val)
        factor = {
            "feature": name,
            "shap": round(float(val), 4),
            "direction": direction,
            "narrative": _summary_factor_narrative(name, direction, trend[0]),
            "in_prompt": _factor_in_prompt(name, val),
        }
        if name == _PM25_HISTORY_GROUP:
            factor["members"] = {k: round(v, 4) for k, v in history_members.items()}
        details["factors"].append(factor)

    prompt = _build_daily_nlg_prompt(daily_avg_pm25, status, shap_pairs, risk_group, trend)

    # ข้อความที่ไม่ผ่านส่วนใหญ่เป็นความผิดพลาดแบบสุ่มของโมเดล (token หลุด พูดระดับผิด) จึงขอใหม่ได้
    # NLG_REGENERATE_ON_INVALID ครั้ง ก่อนตกไปใช้ template ที่ไม่มีคำอธิบายจาก SHAP
    # ถ้าโมเดลตอบ None ไม่ขอใหม่ เพราะ _call_gemini() ลองซ้ำและใช้โมเดลสำรองไปแล้ว ส่วน local ที่ไม่ตอบ
    # ส่วนใหญ่คือ Ollama ไม่ได้รันหรือ timeout ขอใหม่ก็รอเพิ่มอีกรอบเปล่าๆ
    for attempt in range(1 + NLG_REGENERATE_ON_INVALID):
        t0 = time.monotonic()
        message_text = _call_llm(prompt, attempt, provider)
        details["latency_s"].append(round(time.monotonic() - t0, 2))
        details["attempts"] += 1
        if not message_text:
            # โมเดลไม่ตอบ: แถวเก่าใน DB ใช้ค่า "gemini_no_reply" ความหมายเดียวกัน ดู nlg_inputs.provider ว่าเป็นตัวไหน
            details["fallback_reason"] = "llm_no_reply"
            return daily_avg_pm25, _fallback_message(status), True
        message_text, greeting_stripped = _strip_leading_greeting(message_text)
        if greeting_stripped:
            details["greeting_stripped"] = True
        is_valid, _, final_message = validate_health_message(message_text, daily_avg_pm25, risk_group, trend)
        if is_valid:
            return daily_avg_pm25, final_message, False
        details["rejected"].append(message_text)
        # log ข้อความที่โมเดลตอบมาจริงๆ ด้วย ไม่ใช่แค่บอกว่าไม่ผ่าน
        # เอาไว้ปรับรายการคำใน PM25_LEVELS/_TREND_CONTRADICTION_KEYWORDS จากของจริง
        action = "ขอข้อความใหม่" if attempt < NLG_REGENERATE_ON_INVALID else "ใช้ fallback template"
        print(f"[nlg-daily] safety check failed (ครั้งที่ {attempt + 1}, level '{status}', trend={trend}) — {action}. "
              f"ข้อความที่ถูกปฏิเสธ: {message_text!r}")

    details["fallback_reason"] = "failed_validation"
    return daily_avg_pm25, final_message, True


# ชั่วโมงแรก (เวลาไทย) ที่เริ่มสร้างสรุปของวันใหม่ ให้สรุปพร้อมก่อนคนออกไปออกกำลังกายหรือเดินทางตอนเช้า
# ถ้าเร็วกว่านี้ ช่วง 24 ชม. ที่สรุปครอบคลุมจะเลยไปเป็นกลางดึกของคืนถัดไปมากขึ้น
DAILY_NLG_START_HOUR = 5


def maybe_generate_daily_nlg(forecast, feature_row, risk_group, province, model_used):
    """สร้างสรุปวันนี้ของ (จังหวัด, กลุ่มเสี่ยง) ถ้าวันนี้ยังไม่มี แล้วทำฉบับ local ต่อถ้าเปิดไว้

    คืนสถานะของฉบับหลัก: "generated" สร้างใหม่, "exists" มีอยู่แล้ว, "failed" สร้างไม่สำเร็จ,
    "skipped" ยังไม่ถึง DAILY_NLG_START_HOUR"""
    thai_now = get_thai_now()
    if thai_now.hour < DAILY_NLG_START_HOUR:
        return "skipped"

    date_thai = thai_now.strftime("%Y-%m-%d")
    status = "exists"
    if get_daily_nlg_row(date_thai, risk_group, province) is None:
        try:
            nlg_inputs = {}
            daily_avg_pm25, explanation_text, used_fallback = generate_daily_nlg_explanation(
                forecast, feature_row, model_used, risk_group, details=nlg_inputs
            )
            generated_at_utc = thai_now.tz_convert("UTC").isoformat()
            inserted = save_daily_nlg_row(date_thai, risk_group, province, daily_avg_pm25, explanation_text,
                                          used_fallback, generated_at_utc, nlg_inputs=nlg_inputs)
            if inserted:
                status = "generated"
                print(f"[nlg-daily] generated for {date_thai} ({risk_group}, {province}): avg_pm25={daily_avg_pm25}, fallback={used_fallback}")
            else:
                print(f"[nlg-daily] {date_thai} ({risk_group}, {province}) already saved by another request; kept the existing row")
        except Exception as e:
            status = "failed"
            print(f"[nlg-daily] generation failed for {date_thai} ({risk_group}, {province}): {e}")

    # เริ่มหลังฉบับหลักสร้างเสร็จ (SHAP ของสองฉบับจะได้ไม่รันพร้อมกันในคำขอเดียว)
    if NLG_COMPARE_LOCAL and NLG_PROVIDER != "local":
        start_local_daily_nlg(forecast, feature_row, risk_group, province, model_used, thai_now, date_thai)
    return status


def generate_daily_nlg_all_groups(contexts):
    """สร้างสรุปวันนี้ให้ครบทุกกลุ่มเสี่ยงของทุกจังหวัดใน contexts ผู้ใช้จะได้ไม่ต้องรอโมเดลภาษาตอนเปิดหน้าเว็บ

    contexts มาจากงานรายชั่วโมง เฉพาะจังหวัดที่รอบนี้บันทึก log ได้ ค่าพยากรณ์และ feature เหมือนกันทุกกลุ่ม
    ต่างกันแค่น้ำเสียงและคำแนะนำใน prompt ส่วนที่มีแถวแล้ว maybe_generate_daily_nlg() ข้ามเอง
    กลุ่มหรือจังหวัดหนึ่งพังไม่กระทบตัวอื่น"""
    if get_thai_now().hour < DAILY_NLG_START_HOUR:
        return None
    counts = {"generated": 0, "exists": 0, "failed": 0}
    for ctx in contexts:
        for risk_group in RISK_GROUP_THRESHOLD_OFFSET:
            try:
                status = maybe_generate_daily_nlg(ctx["forecast"], ctx["feature_row"], risk_group,
                                                  ctx["province"], ctx["model_used"])
            except Exception as e:
                print(f"[nlg-daily] all-groups failed ({risk_group}, {ctx.get('province')}): {type(e).__name__}: {e}")
                status = "failed"
            if status in counts:
                counts[status] += 1
    print(f"[nlg-daily] รอบนี้: สร้างใหม่ {counts['generated']}, มีอยู่แล้ว {counts['exists']}, "
          f"ล้มเหลว {counts['failed']} ({len(contexts)} จังหวัด)")
    return counts


def start_local_daily_nlg(forecast, feature_row, risk_group, province, model_used, thai_now, date_thai):
    """สร้างสรุปวันนี้ฉบับ local ลง daily_nlg_local_log แบบรอผล ถ้ามีแถวแล้วหรือกำลังสร้างอยู่ก็ไม่ทำซ้ำ

    รอผลในคำขอเดียวกัน หน้าเว็บจะได้ข้อความทันที ผู้ใช้คนแรกของวันจึงรอเพิ่มราว 3 วินาทีบน GPU
    ถ้า Ollama ไม่ได้เปิด การเชื่อมต่อล้มทันที ไม่ต้องรอ"""
    key = (date_thai, risk_group, province)
    with _local_nlg_inflight_lock:
        if key in _local_nlg_inflight:
            return
        _local_nlg_inflight.add(key)
    try:
        exists = get_daily_nlg_row(date_thai, risk_group, province, table=NLG_LOCAL_TABLE) is not None
    except Exception as e:
        print(f"[nlg-local] lookup failed ({type(e).__name__})")
        exists = True  # อ่าน DB ไม่ได้ก็อย่าเพิ่งสร้าง รอบถัดไปค่อยลองใหม่
    if exists:
        with _local_nlg_inflight_lock:
            _local_nlg_inflight.discard(key)
        return
    _generate_local_daily_nlg_row(forecast, feature_row, risk_group, province, model_used, thai_now, date_thai, key)


def _generate_local_daily_nlg_row(forecast, feature_row, risk_group, province, model_used, thai_now, date_thai, key):
    try:
        nlg_inputs = {}
        daily_avg_pm25, explanation_text, used_fallback = generate_daily_nlg_explanation(
            forecast, feature_row, model_used, risk_group, details=nlg_inputs, provider="local"
        )
        # Ollama ไม่ได้เปิด/ไม่ตอบ ไม่บันทึก template ไว้แทน รอบถัดไป (ชั่วโมงหน้า) จะลองใหม่
        if nlg_inputs.get("fallback_reason") == "llm_no_reply":
            print(f"[nlg-local] no reply for {date_thai} ({risk_group}, {province}); will retry next round")
            return
        save_daily_nlg_row(date_thai, risk_group, province, daily_avg_pm25, explanation_text, used_fallback,
                           thai_now.tz_convert("UTC").isoformat(), nlg_inputs=nlg_inputs,
                           table=NLG_LOCAL_TABLE, llm_model=LOCAL_LLM_MODEL)
        print(f"[nlg-local] generated for {date_thai} ({risk_group}, {province}): fallback={used_fallback}")
    except Exception as e:
        print(f"[nlg-local] generation failed for {date_thai} ({risk_group}, {province}): {type(e).__name__}: {e}")
    finally:
        with _local_nlg_inflight_lock:
            _local_nlg_inflight.discard(key)


def _daily_nlg_time_th(generated_at_utc):
    """แปลงเวลาที่สร้างสรุป (ISO UTC จาก daily_nlg_log) เป็น "HH:MM" เวลาไทย ไว้แสดงบนการ์ดสรุปวันนี้

    ไม่มีค่าหรืออ่านไม่ออกจะคืน None ห้ามทำให้ /api/forecast ล้มเพราะป้ายเวลา
    """
    if not generated_at_utc:
        return None
    try:
        ts = pd.Timestamp(generated_at_utc)
        if ts.tzinfo is None:
            ts = ts.tz_localize("UTC")
        return ts.tz_convert("Asia/Bangkok").strftime("%H:%M")
    except (ValueError, TypeError):
        return None


def get_today_daily_nlg(risk_group, province, table="daily_nlg_log"):
    date_thai = get_thai_now().strftime("%Y-%m-%d")
    row = get_daily_nlg_row(date_thai, risk_group, province, table=table)
    if row is None:
        return {
            "date_thai": date_thai,
            "daily_avg_pm25": None,
            "explanation": "กำลังเตรียมข้อมูลสำหรับวันนี้",
            "used_fallback": None,
            "generated_at_th": None,
        }
    return {
        "date_thai": row["date_thai"],
        "daily_avg_pm25": row["daily_avg_pm25"],
        "explanation": row["explanation_text"],
        "used_fallback": row["used_fallback"],
        "generated_at_th": _daily_nlg_time_th(row.get("generated_at_utc")),
    }


def _daily_summary_payload(risk_group, province):
    """สรุปวันนี้ทั้งฉบับหลักและฉบับ local รูปแบบเดียวกันใน /api/forecast และ /api/forecast/daily_summary"""
    return {
        "daily_summary": get_today_daily_nlg(risk_group, province),
        # ฉบับ local ไว้เทียบ (None ถ้าปิด NLG_COMPARE_LOCAL)
        "daily_summary_local": (dict(get_today_daily_nlg(risk_group, province, table=NLG_LOCAL_TABLE),
                                     model=LOCAL_LLM_MODEL)
                                if NLG_COMPARE_LOCAL else None),
    }


def _daily_summary_missing(summary):
    """True ถ้าเป็นข้อความรอของ get_today_daily_nlg() คือยังไม่มีแถว (แถวจริงมี used_fallback เป็น bool เสมอ)"""
    return summary is None or summary.get("used_fallback") is None


# context ล่าสุดของแต่ละจังหวัด (ค่าพยากรณ์ feature และโมเดลตัวแทน) ที่ /api/forecast เก็บไว้
# ให้ /api/forecast/daily_summary สร้างสรุปวันนี้ต่อ มีเฉพาะรอบที่บันทึก log ได้ เพราะ get_forecast() ใส่ลง sink เฉพาะรอบนั้น
_DAILY_NLG_CONTEXT = {}
_DAILY_NLG_CONTEXT_LOCK = threading.Lock()
DAILY_NLG_CONTEXT_MAX_AGE_S = 2 * 3600  # /api/forecast เขียนทับทุกครั้งที่เปิดหน้าเว็บ ถ้าเก่ากว่านี้ไม่ใช้


def _remember_daily_nlg_context(ctx):
    with _DAILY_NLG_CONTEXT_LOCK:
        _DAILY_NLG_CONTEXT[ctx["province"]] = (time.monotonic(), ctx)


def _recent_daily_nlg_context(province):
    with _DAILY_NLG_CONTEXT_LOCK:
        item = _DAILY_NLG_CONTEXT.get(province)
    if item is None or time.monotonic() - item[0] > DAILY_NLG_CONTEXT_MAX_AGE_S:
        return None
    return item[1]


def daily_summary_pending(nlg_sink, payload):
    """หน้าเว็บควรเรียก /api/forecast/daily_summary ต่อไหม: รอบนี้สร้างสรุปได้ ถึงเวลาเริ่มแล้ว และยังขาดบางฉบับ"""
    if not nlg_sink or get_thai_now().hour < DAILY_NLG_START_HOUR:
        return False
    if _daily_summary_missing(payload.get("daily_summary")):
        return True
    return bool(NLG_COMPARE_LOCAL) and _daily_summary_missing(payload.get("daily_summary_local"))


MIN_LIVE_FOR_SUMMARY = 5


def summarize_errors(all_errors, live_errors):
    if len(live_errors) >= MIN_LIVE_FOR_SUMMARY:
        errs, basis = live_errors, "live"
    else:
        errs, basis = all_errors, "mixed"
    if not errs:
        return None, None, 0, basis
    mae = sum(abs(e) for e in errs) / len(errs)
    bias = sum(errs) / len(errs)
    return mae, bias, len(errs), basis


# ===== Core forecast pipeline =====

class DataUnavailableError(RuntimeError):
    """OpenAQ ไม่มีข้อมูลของจังหวัดนี้เลยใน 72 ชม. ที่ผ่านมา (สถานีน่าจะเสีย) ให้ /api/forecast ตอบ 503 แทน 500"""


def _nan_to_none(x):
    return None if x is None or (isinstance(x, float) and np.isnan(x)) else x


def get_hourly_weather_cached(province_meta):
    """fetch_hourly_weather_openmeteo() แบบมีแคช อายุ HOURLY_WEATHER_TTL_S กันยิง Open-Meteo ทุกครั้งที่เปิดหน้า

    ถ้าดึงใหม่ไม่ได้ (เช่นโควตาหมด) ใช้ค่าในแคชต่อได้ไม่เกิน HOURLY_WEATHER_STALE_MAX_AGE_H ชม.
    เกินนั้นคืน {} ทำแบบเดียวกับ get_current_weather()

    คืน dict ที่ key เป็นเวลา (ปัดลงเป็นชั่วโมง) และ value เป็น (temp, precip_prob, weather_code)"""
    prov = province_meta["province_en"]
    now = time.monotonic()
    with _WEATHER_LOCK:
        hit = _HOURLY_WEATHER_CACHE.get(prov)
    if hit is not None and now - hit[0] < HOURLY_WEATHER_TTL_S:
        return hit[1]
    try:
        hourly = fetch_hourly_weather_openmeteo(province_meta["lat"], province_meta["lon"])
        weather_times = pd.to_datetime(hourly["time"], utc=True)
        weather_by_hour = {
            t: (hourly["temperature_2m"][i], hourly["precipitation_probability"][i], hourly["weather_code"][i])
            for i, t in enumerate(weather_times)
        }
        with _WEATHER_LOCK:
            _HOURLY_WEATHER_CACHE[prov] = (time.monotonic(), weather_by_hour)
        return weather_by_hour
    except Exception as e:
        age_s = time.monotonic() - hit[0] if hit is not None else None
        if hit is not None and age_s <= HOURLY_WEATHER_STALE_MAX_AGE_H * 3600:
            print(f"[hourly_timeline] {prov}: ดึงสภาพอากาศรายชั่วโมงไม่สำเร็จ ({type(e).__name__}) — "
                  f"ใช้ของเก่าที่ cache ไว้ {age_s / 60:.0f} นาทีที่แล้ว")
            return hit[1]
        print(f"[hourly_timeline] {prov}: ดึงสภาพอากาศรายชั่วโมงไม่สำเร็จ ({type(e).__name__}) และไม่มีค่า "
              f"cache ที่ใหม่พอ — กราฟจะไม่มีอุณหภูมิ/โอกาสฝน")
        return {}


def build_hourly_timeline(weather_by_hour, latest_time, df_observed, forecast, live_now=None):
    """รวม 24 ชม. ที่ผ่านมากับพยากรณ์ 24 ชม. ข้างหน้าเป็นเส้นเวลาเดียว 49 จุด ใช้กับกราฟรายชั่วโมงบนหน้าเว็บ

    ฝั่งอดีตเป็น PM2.5 และอากาศที่วัดได้จริง ฝั่งอนาคตเป็นค่าจาก forecast[] บวกอุณหภูมิกับโอกาสฝนจาก Open-Meteo
    ถ้าพังจะคืน [] หน้าเว็บจะแสดงแบบไม่มีอากาศและไม่มีอดีตแทน /api/forecast ไม่ล้มตาม

    weather_by_hour: ผลของ get_hourly_weather_cached() ที่ดึงไว้แล้วใน build_live_feature_row()

    live_now: ผลของ get_air4thai_live() หรือ None ถ้ามีจะใช้ค่า Air4Thai แค่จุด "ตอนนี้" จุดเดียว
    ย้อนหลังใช้ OpenAQ ทั้งหมด เพราะค่าดิบของ Air4Thai แกว่งมาก ต่อกับเส้นของ OpenAQ แล้วดูไม่เข้ากัน
    แลกกับการที่ก่อนถึงจุด "ตอนนี้" อาจมีช่องว่าง 1-2 ชม. เพราะ OpenAQ ช้ากว่า"""

    def weather_at(ts):
        return weather_by_hour.get(ts.floor("h"), (None, None, None))

    pm25_by_hour = {ts.floor("h"): val for ts, val in zip(df_observed["datetime_utc"], df_observed["pm25"])}

    def past_pm25_at(ts):
        return _nan_to_none(round(pm25_by_hour[ts], 1)) if ts in pm25_by_hour else None

    anchor = latest_time.floor("h")
    # ป้ายเวลาของจุดที่มาจาก OpenAQ (อดีตและ anchor) ต้องบวก OPENAQ_DISPLAY_LABEL_SHIFT_H เสมอ
    # ตอนหาค่า PM2.5 (pm25_by_hour) ยังใช้เวลาดิบ เพราะ OpenAQ เก็บค่าไว้ใต้เวลานั้น
    # แต่ตอนหาค่าอากาศ (weather_at) ต้องใช้เวลาจริง (ts + label_shift) เพราะ Open-Meteo ไม่มีปัญหาแบบ OpenAQ
    # ถ้าใช้เวลาดิบ อากาศที่โชว์คู่กันจะเป็นของชั่วโมงก่อนหน้า
    label_shift = pd.Timedelta(hours=OPENAQ_DISPLAY_LABEL_SHIFT_H)
    timeline = []
    for k in range(24, 0, -1):
        ts = anchor - pd.Timedelta(hours=k)
        display_ts = (ts + label_shift).tz_convert("Asia/Bangkok")
        temp, rain_pct, code = weather_at(ts + label_shift)
        timeline.append({
            "time": display_ts.strftime("%H:%M"),
            "hour_thai": display_ts.hour,
            "pm25": past_pm25_at(ts),
            "temp_c": _nan_to_none(temp), "rain_pct": _nan_to_none(rain_pct), "weather_code": _nan_to_none(code),
            "is_forecast": False, "is_now": False,
        })

    # ถ้า Air4Thai ใหม่กว่า anchor ของ OpenAQ จนตรงกับชั่วโมงของจุดพยากรณ์จุดไหน ให้ย้ายตำแหน่ง "ตอนนี้"
    # ไปที่จุดนั้น กราฟจะได้ตรงกับเวลาจริง
    # ต้องย้าย flag ไม่ใช่เขียนทับป้ายเวลาของจุด anchor เพราะทุกจุดมีเวลาของตัวเองอยู่แล้ว
    # เขียนทับป้ายจะทำให้เลขชั่วโมงหายหรือซ้ำ
    offset_h = None
    if live_now is not None:
        real_now_hour = live_now["datetime_utc"].floor("h")
        # เทียบกับเวลาจริงของ anchor (anchor + label_shift) ถ้า OpenAQ ตรงเวลาพอดี (เจอบ่อยสุด) diff_h = 0
        # ซึ่งอยู่นอกช่วง 1..24 ข้างล่าง จึงไปใช้ anchor เป็น "ตอนนี้" เองตาม branch offset_h is None ไม่ต้องเพิ่มเคส
        diff_h = int(round((real_now_hour - (anchor + label_shift)) / pd.Timedelta(hours=1)))
        if 1 <= diff_h <= 24:
            offset_h = diff_h

    temp, rain_pct, code = weather_at(anchor + label_shift)
    anchor_pm25 = past_pm25_at(anchor)
    display_anchor = (anchor + label_shift).tz_convert("Asia/Bangkok")
    now_idx = len(timeline)
    timeline.append({
        "time": "ตอนนี้" if offset_h is None else display_anchor.strftime("%H:%M"),
        "hour_thai": display_anchor.hour,
        "pm25": (round(live_now["pm25"], 1) if live_now is not None else anchor_pm25) if offset_h is None else anchor_pm25,
        "temp_c": _nan_to_none(temp), "rain_pct": _nan_to_none(rain_pct), "weather_code": _nan_to_none(code),
        "is_forecast": False, "is_now": offset_h is None,
    })

    for h, f in enumerate(forecast, start=1):
        temp, rain_pct, code = weather_at(anchor + label_shift + pd.Timedelta(hours=h))
        timeline.append({
            "time": f["display_time"], "hour_thai": f["display_hour_thai"], "pm25": f["pm25"],
            "pm25_lo": f["pm25_lo"], "pm25_hi": f["pm25_hi"], "horizon": h,
            "temp_c": _nan_to_none(temp), "rain_pct": _nan_to_none(rain_pct), "weather_code": _nan_to_none(code),
            "is_forecast": True, "is_now": False,
        })

    if offset_h is not None:
        # ชั่วโมงระหว่าง anchor กับ "ตอนนี้" (ถ้า offset_h > 1) ยังไม่มีค่าจริง ใช้ค่าพยากรณ์ h=1..offset_h-1 ไปก่อน
        # ติด is_gap_fill ไว้ให้หน้าเว็บแสดงเป็นอีกสถานะ ไม่ใช่ทั้งอดีตและอนาคต
        # ไม่แตะ is_forecast เผื่อมีโค้ดอื่นใช้อยู่
        for gap_i in range(now_idx + 1, now_idx + offset_h):
            timeline[gap_i]["is_gap_fill"] = True

        target = timeline[now_idx + offset_h]
        target["is_now"] = True
        target["is_forecast"] = False
        target["pm25_forecast_was"] = target["pm25"]  # ค่าที่เคยพยากรณ์ไว้สำหรับชั่วโมงนี้ เก็บไว้เทียบ
        target["pm25"] = round(live_now["pm25"], 1)
        target["pm25_lo"] = None
        target["pm25_hi"] = None

    return timeline


def build_live_feature_row(province):
    """ดึงข้อมูลล่าสุดของจังหวัดนี้ (PM2.5, อากาศ, จังหวัดข้างเคียง, จุดความร้อน) แล้วสร้าง X_now หนึ่งแถว

    แยกออกมาจาก get_forecast() เพื่อให้ /api/forecast/shap เรียกใช้ซ้ำได้โดยไม่ต้องก๊อปโค้ด
    ถ้าไม่มีข้อมูล PM2.5 เลยจะโยน DataUnavailableError"""
    _t = {}  # ใช้กับ DEBUG_TIMING: ชื่อขั้นตอน -> วินาที
    province_meta = PROVINCES_BY_SLUG[province]
    series_info = {}
    # weather ใช้ at=None (เวลาตอนนี้) แทนเวลาของ target เพราะ at มีผลแค่ตอนตกไปใช้ climatology
    # ต่างกันเล็กน้อยแต่ไม่ต้องรอ target ก่อน
    _t_parallel0 = time.perf_counter()
    _target_future = _IO_EXECUTOR.submit(get_recent_series, province, strict=True, max_age_s=TARGET_CACHE_TTL_S, info=series_info)
    _weather_future = _IO_EXECUTOR.submit(get_current_weather, province_meta, at=None)
    _fire_future = _IO_EXECUTOR.submit(get_fire_hotspots) if USES_FIRE else None
    # ดึงอากาศรายชั่วโมง (ใช้แค่กราฟบนหน้าเว็บ) ไว้ตั้งแต่ตรงนี้ เพราะไม่ต้องรอผลพยากรณ์
    _hourly_weather_future = _IO_EXECUTOR.submit(get_hourly_weather_cached, province_meta)

    df_recent = _target_future.result()
    _t["target"] = time.perf_counter() - _t_parallel0
    if df_recent is None or df_recent.empty:
        raise DataUnavailableError(f"ไม่มีข้อมูล PM2.5 ล่าสุดของ {province} จาก OpenAQ (สถานีอาจขัดข้อง)")
    df_observed = df_recent  # ข้อมูลจริงล้วนก่อนเติมค่า ใช้กับ backfill_actuals() และอายุข้อมูลเสมอ ห้ามใช้ df_recent หลังเติมค่า
    imputed_info = None
    _t0 = time.perf_counter()
    if IMPUTATION_CFG is not None:
        df_recent, imputed_info = impute_target_series(province, df_recent)
    _t["impute"] = time.perf_counter() - _t0
    imputed = imputed_info is not None

    # feature เพื่อนบ้านกับจุดความร้อน ใช้เวลาอ้างอิงเดียวกับ lag และดึงเฉพาะเมื่อโมเดลใช้ feature นั้นจริง
    reference_time = df_recent["datetime_utc"].max()
    # อากาศพร้อมทางสำรอง: ค่าที่ดึงไว้ -> ดึงสด -> ค่าเก่าไม่เกิน 2 ชม. -> climatology ถ้าไม่ใช่ live จะบอกใน data_quality
    _t0 = time.perf_counter()
    current_weather, weather_info = _weather_future.result()
    _t["weather"] = time.perf_counter() - _t0
    input_degraded = series_info.get("source") == "stale_cache" or weather_info["source"] == "climatology"
    _t0 = time.perf_counter()
    _neighbor_fetch_count = [0]
    if USES_NEIGHBOR:
        def _counting_fetch(q):
            _neighbor_fetch_count[0] += 1
            return get_recent_series(q)
        neighbor = compute_neighbor_features(province, reference_time, fetch=_counting_fetch)
    else:
        neighbor = {"status": "not_used", "policy": None, "neighbors_used": [], "pm25_neighbor_avg": np.nan, "nb_trend_12h": np.nan}
    _t["neighbor"] = time.perf_counter() - _t0
    _t["neighbor_fetch_n"] = _neighbor_fetch_count[0]
    _t0 = time.perf_counter()
    if USES_FIRE:
        hotspots_df, fire_source = _fire_future.result()
        fire_count = count_fire_hotspots(province_meta, reference_time, hotspots_df)
    else:
        fire_source, fire_count = "not_used", 0
    _t["fire"] = time.perf_counter() - _t0
    _t0 = time.perf_counter()
    hourly_weather_by_hour = _hourly_weather_future.result()
    _t["hourly_weather_prefetch"] = time.perf_counter() - _t0
    # โมเดลใช้เพื่อนบ้านแต่ไม่มีเพื่อนบ้านสดเลย ให้ใช้ naive_fallback ทุก horizon (ห้ามส่ง NaN เข้าโมเดล)
    force_naive = USES_NEIGHBOR and neighbor["status"] != "ok"

    X_now, latest_time, latest_pm25 = build_feature_row(df_recent, current_weather, province_meta, neighbor, fire_count)

    target_age_hours = (pd.Timestamp.now(tz="UTC") - df_observed["datetime_utc"].max()).total_seconds() / 3600
    target_stale = bool(target_age_hours > TARGET_STALE_HOURS) and not imputed

    return {
        "province_meta": province_meta, "X_now": X_now, "latest_time": latest_time, "latest_pm25": latest_pm25,
        "df_observed": df_observed, "imputed_info": imputed_info, "imputed": imputed,
        "target_age_hours": target_age_hours, "target_stale": target_stale, "input_degraded": input_degraded,
        "force_naive": force_naive, "current_weather": current_weather, "weather_info": weather_info,
        "series_info": series_info, "fire_source": fire_source, "fire_count": fire_count, "neighbor": neighbor,
        "hourly_weather_by_hour": hourly_weather_by_hour,
        "_t": _t,
    }


def get_forecast(province=DEFAULT_PROVINCE, risk_group="ทั่วไป", nlg_sink=None):
    """nlg_sink: list ถ้าส่งมา ข้อมูลสำหรับสรุปวันนี้จะถูกเก็บลง list นี้แทนการสร้างทันที
    งานรายชั่วโมงสร้างครบทุกกลุ่มหลังพยากรณ์ครบทุกจังหวัด ส่วน /api/forecast เก็บไว้ให้ /api/forecast/daily_summary
    สร้างต่อ หน้าเว็บจะได้ไม่ต้องรอโมเดลภาษา ถ้าไม่ส่งจะสร้างทันทีในคำขอนี้"""
    _t_req0 = time.perf_counter()
    # r2 กับ air4thai ใช้แค่ province ไม่ต้องรอ build_live_feature_row() ยิงไปก่อนเลย
    # พอโค้ดข้างล่างต้องใช้ ผลก็น่าจะเสร็จแล้ว
    _r2_future = _IO_EXECUTOR.submit(fetch_rolling_r2_lookup, province)
    _air4thai_future = _IO_EXECUTOR.submit(get_air4thai_live, province)
    ctx = build_live_feature_row(province)
    province_meta = ctx["province_meta"]
    hourly_weather_by_hour = ctx["hourly_weather_by_hour"]
    X_now, latest_time, latest_pm25 = ctx["X_now"], ctx["latest_time"], ctx["latest_pm25"]
    df_observed, imputed_info, imputed = ctx["df_observed"], ctx["imputed_info"], ctx["imputed"]
    target_age_hours, target_stale, input_degraded = ctx["target_age_hours"], ctx["target_stale"], ctx["input_degraded"]
    force_naive, current_weather, weather_info = ctx["force_naive"], ctx["current_weather"], ctx["weather_info"]
    series_info, fire_source, fire_count, neighbor = ctx["series_info"], ctx["fire_source"], ctx["fire_count"], ctx["neighbor"]
    latest_time_th = latest_time.tz_convert("Asia/Bangkok")

    _t = ctx["_t"]
    _t0 = time.perf_counter()
    r2_lookup = _r2_future.result()
    _t["r2"] = time.perf_counter() - _t0

    forecast = []
    log_rows = []
    risk_horizons = []
    fallback_triggered_horizons = []
    for h in range(1, 25):
        model_name = select_model(X_now, h, province, r2_lookup, force_naive)

        if model_name == MODEL_NAIVE:
            pred = round(float(latest_pm25), 1)
            p05_adj = pred
            p95_upper_adj = pred
            fallback_triggered_horizons.append(h)
        else:
            models_by_q = MODELS[h] if model_name == MODEL_LGB else XGB_MODELS[h]
            # โมเดลทายส่วนต่าง pm25_t+h - pm25_now จึงต้องบวก latest_pm25 กลับทุกจุด
            pred = round(float(models_by_q[0.5].predict(X_now)[0]) + latest_pm25, 1)
            p05_pred = float(models_by_q[0.05].predict(X_now)[0]) + latest_pm25
            p95_pred = float(models_by_q[0.95].predict(X_now)[0]) + latest_pm25
            q_hat = imputed_q_hat(model_name, imputed_info["k_hours"], h) if imputed else CONFORMAL_QHAT[model_name][h]
            p05_adj = p05_pred - q_hat
            p95_upper_adj = p95_pred + q_hat

        forecast_time_utc = latest_time + pd.Timedelta(hours=h)
        forecast_time_th = forecast_time_utc.tz_convert("Asia/Bangkok")
        # display_time/display_hour_thai คือเวลาที่โชว์ผู้ใช้ (ดู OPENAQ_DISPLAY_LABEL_SHIFT_H)
        # time/hour_thai คงค่าเดิมไว้เป็นเวลาดิบที่ตรงกับ latest_time
        display_time_th = forecast_time_th + pd.Timedelta(hours=OPENAQ_DISPLAY_LABEL_SHIFT_H)
        forecast.append({
            "time": forecast_time_th.strftime("%H:%M"),
            "hour_thai": forecast_time_th.hour,
            "display_time": display_time_th.strftime("%H:%M"),
            "display_hour_thai": display_time_th.hour,
            "pm25": pred,
            "pm25_lo": round(max(0.0, p05_adj), 1),
            "pm25_hi": round(max(0.0, p95_upper_adj), 1),
            "model_used": model_name,
        })
        log_rows.append({
            "horizon": h,
            "target_time_utc": forecast_time_utc,
            "pm25": pred,
            "model_used": model_name,
            "pm25_lo": round(max(0.0, p05_adj), 1),
            "pm25_hi": round(max(0.0, p95_upper_adj), 1),
        })

        if is_horizon_at_risk(pred, risk_group):
            risk_horizons.append(h)

    # คำนวณทุกครั้ง (นอก if loggable) เพราะ /api/forecast ต้องส่งไปแสดงด้วย
    # generate_daily_nlg_explanation() เรียกซ้ำเองได้ เป็น pure function ใส่ forecast เดียวกันได้ผลเท่ากัน
    trend_direction, trend_period = classify_daily_trend(forecast)

    loggable = not target_stale and not imputed and not input_degraded
    if loggable:
        inserted = log_predictions(latest_time, log_rows, province)
        # ข้ามรอบ naive_fallback (ไม่มีโมเดลให้เทียบ) และรอบที่บันทึกไปแล้ว (เปิดหน้าเว็บซ้ำในชั่วโมงเดียวกัน)
        if LOG_SHADOW_PREDICTIONS and inserted and not fallback_triggered_horizons:
            try:
                log_shadow_predictions(latest_time, X_now, latest_pm25, log_rows, province)
            except Exception as e:
                print(f"[shadow] บันทึกไม่สำเร็จ ({province}): {type(e).__name__}: {e}")
        log_notification_snapshot(
            latest_time.isoformat(), float(latest_pm25), province, trend_direction, trend_period
        )
    backfill_actuals(df_observed, province)
    if loggable:
        rep_model_used = forecast[REP_HORIZON_FOR_SHAP - 1]["model_used"]
        if nlg_sink is not None:
            nlg_sink.append({"province": province, "forecast": forecast, "feature_row": X_now,
                             "model_used": rep_model_used})
        else:
            maybe_generate_daily_nlg(forecast, X_now, risk_group, province, rep_model_used)

    best_time = find_best_time(forecast)

    high_pollution_risk = is_current_at_risk(latest_pm25, risk_group) or len(risk_horizons) > 0

    # ใกล้ถึงช่วงเสี่ยง: forecast เรียง h=1..24 ต่อกัน ดัชนี h-1 จึงตรงกับ horizon h เสมอ
    min_risk_horizon = min(risk_horizons) if risk_horizons else None
    risk_imminent = min_risk_horizon is not None and min_risk_horizon <= IMMINENT_HORIZON_H
    min_risk_horizon_pm25 = forecast[min_risk_horizon - 1]["pm25"] if min_risk_horizon is not None else None
    # ใช้ forecast[].display_time ที่คิดไว้แล้ว เวลาจะได้ตรงกับกราฟหลัก
    min_risk_horizon_display_time = forecast[min_risk_horizon - 1]["display_time"] if min_risk_horizon is not None else None
    risk_alert = risk_alert_for(is_current_at_risk(latest_pm25, risk_group), risk_horizons,
                                lambda h: forecast[h - 1]["display_time"])
    transition = latest_level_transition(province)

    # ค่า "ตอนนี้" ใช้ Air4Thai ถ้ามี แค่แสดงผล latest_pm25 ยังมาจาก OpenAQ (ดูคอมเมนต์ที่ AIR4THAI_TTL_S)
    _t0 = time.perf_counter()
    live_now = _air4thai_future.result()
    _t["air4thai"] = time.perf_counter() - _t0
    current_pm25 = live_now["pm25"] if live_now is not None else float(latest_pm25)
    # เวลาของ Air4Thai ไม่ต้องเลื่อน เฉพาะตอนใช้เวลาของ OpenAQ (latest_time_th) แทนเท่านั้น
    # ที่ต้องบวก OPENAQ_DISPLAY_LABEL_SHIFT_H ให้ตรงกับจุดอื่นบนหน้า
    current_datetime_th = (
        live_now["datetime_utc"].tz_convert("Asia/Bangkok") if live_now is not None
        else latest_time_th + pd.Timedelta(hours=OPENAQ_DISPLAY_LABEL_SHIFT_H)
    )

    _t0 = time.perf_counter()
    hourly_timeline_value = build_hourly_timeline(hourly_weather_by_hour, latest_time, df_observed, forecast, live_now=live_now)
    _t["hourly_timeline"] = time.perf_counter() - _t0

    if DEBUG_TIMING:
        _t["total"] = time.perf_counter() - _t_req0
        _parts = " ".join(f"{k}={v:.2f}s" if k != "neighbor_fetch_n" else f"neighbor_fetch_n={v}" for k, v in _t.items())
        print(f"[timing] {province}: {_parts}")

    return {
        "province": {"th": province_meta["province_th"], "en": province_meta["province_en"],
                      "is_zero_shot": province_meta["is_zero_shot"]},
        "current": {
            "pm25": round(current_pm25, 1),
            "datetime_th": current_datetime_th.strftime("%Y-%m-%d %H:%M"),
            "status": pm25_status(current_pm25),
        },
        "current_weather": {
            "temp_c": round(current_weather["temperature_2m"], 1),
            "humidity_pct": round(current_weather["relative_humidity_2m"]),
            "wind_speed_kmh": round(current_weather["wind_speed_10m"], 1),
        },
        "forecast": forecast,
        "hourly_timeline": hourly_timeline_value,
        "best_time": best_time,
        "high_pollution_risk": high_pollution_risk,
        "risk_horizons": risk_horizons,
        "risk_imminent": risk_imminent,
        "min_risk_horizon": min_risk_horizon,
        "min_risk_horizon_pm25": min_risk_horizon_pm25,
        "min_risk_horizon_display_time": min_risk_horizon_display_time,
        "risk_alert": risk_alert,
        "transition": transition,
        "trend_direction": trend_direction,
        "trend_period": trend_period,
        "trend_day": trend_day_info(latest_time, trend_period),
        "trend_at_risk": trend_period_at_risk(latest_time, trend_period, risk_horizons),
        "fallback_triggered_horizons": fallback_triggered_horizons,
        "data_quality": {
            "target_age_hours": round(float(target_age_hours), 1),
            "observed_lag_k": int((pd.Timestamp.now(tz="UTC").floor("h") - pd.Timedelta(hours=1)
                                   - df_observed["datetime_utc"].max()) / pd.Timedelta(hours=1)),
            "target_stale": target_stale,
            # แหล่งของ PM2.5: live|hours_endpoint|stale_cache ป้ายข้อมูลสำรองบนหน้าแรก, log ความหน่วง
            # และสรุปรอบของ scheduler อ่านค่านี้
            "series_source": series_info.get("source", "live"),
            "series_age_hours": series_info.get("age_hours", 0.0),
            "weather_source": weather_info["source"],
            "weather_age_hours": weather_info["age_hours"],
            "neighbor_status": neighbor["status"],
            "neighbor_policy": neighbor["policy"],
            "neighbors_used": neighbor["neighbors_used"],
            "fire_source": fire_source,
            "fire_count_24h": int(fire_count),
            "input_imputed": None if not imputed else {
                "k_hours": imputed_info["k_hours"],
                "method": imputed_info["method"],
                "last_observed_datetime_th": imputed_info["last_observed_utc"].tz_convert("Asia/Bangkok").strftime("%Y-%m-%d %H:%M"),
                "last_observed_pm25": round(imputed_info["last_observed_pm25"], 1),
                "estimated_pm25": round(imputed_info["estimated_pm25"], 1),
                "neighbors_used": imputed_info["neighbors_used"],
            },
        },
        **_daily_summary_payload(risk_group, province),
        "risk_group": risk_group,
        "risk_score_config": {
            "risk_group_offset": RISK_GROUP_THRESHOLD_OFFSET.get(risk_group, 0.0),
            "activity_offsets": ACTIVITY_INTENSITY_OFFSET,
            "breakpoints": RISK_SCORE_BREAKPOINTS,
        },
        "advice_config": protective_advice_config(risk_group),
    }


TARGET_LATENCY_LOG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "models", "target_latency_scheduler_log.csv")


# ไฟล์ที่สร้างก่อนมีคอลัมน์ series_source จะถูกเปลี่ยน header ให้ตอนเขียนครั้งแรก
TARGET_LATENCY_LOG_HEADER_OLD = "measured_utc,province_en,observed_lag_k,target_age_hours,imputed"
TARGET_LATENCY_LOG_HEADER = TARGET_LATENCY_LOG_HEADER_OLD + ",series_source"
_LATENCY_LOG_LOCK = threading.Lock()
_LATENCY_LOG_CHECKED = set()


def _upgrade_latency_log_header(path):
    with open(path, encoding="utf-8", newline="") as f:
        lines = f.readlines()
    if not lines or lines[0].strip() != TARGET_LATENCY_LOG_HEADER_OLD:
        return
    lines[0] = TARGET_LATENCY_LOG_HEADER + "\n"
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        f.writelines(lines)
    os.replace(tmp, path)


def log_target_latency(province, data_quality):
    try:
        path = TARGET_LATENCY_LOG_PATH
        with _LATENCY_LOG_LOCK:
            new_file = not os.path.exists(path) or os.path.getsize(path) == 0
            if not new_file and path not in _LATENCY_LOG_CHECKED:
                try:
                    _upgrade_latency_log_header(path)
                except Exception:
                    pass
            _LATENCY_LOG_CHECKED.add(path)
            with open(path, "a", encoding="utf-8", newline="") as f:
                if new_file:
                    f.write(TARGET_LATENCY_LOG_HEADER + "\n")
                f.write(f"{pd.Timestamp.now(tz='UTC').isoformat(timespec='seconds')},{province},"
                        f"{data_quality.get('observed_lag_k')},{data_quality.get('target_age_hours')},"
                        f"{int(bool(data_quality.get('input_imputed')))},{data_quality.get('series_source', 'live')}\n")
    except Exception:
        pass  # telemetry ต้องไม่ทำให้งานรายชั่วโมงล้ม


# นาทีของชั่วโมงที่งานรายชั่วโมงรัน ข้อมูล OpenAQ ของชั่วโมงล่าสุดมักยังไม่เข้าในครึ่งแรกของชั่วโมง
# จาก log ความหน่วงจริง นาที 00-14 ยังไม่เข้าเกือบทุกครั้ง นาที 40-44 ยังไม่เข้าราว 3%
SCHEDULER_MINUTE = 40


def scheduled_forecast_job():
    summary = {"ok": 0, "stale": 0, "naive": 0, "imputed": 0, "input_fallback": 0, "failed": 0}
    prefetch_weather_all()
    # สรุปวันนี้ทำหลังลูป การพยากรณ์และ push ของจังหวัดถัดไปจะได้ไม่ต้องรอโมเดลภาษา
    nlg_sink = []
    for p in PROVINCE_REGISTRY:
        try:
            result = get_forecast(province=p["province_en"], nlg_sink=nlg_sink)
            dq = result["data_quality"]
            log_target_latency(p["province_en"], dq)
            try:
                dispatch_push_for_province(p["province_en"])
            except Exception as push_err:
                # push พังต้องไม่ทำให้จังหวัดนี้ถูกนับว่า failed ในสรุปรอบ
                # แยก try/except ไว้ ไม่ให้ไปกระทบการ log และ backfill
                print(f"[push] dispatch ล้มเหลว ({p['province_en']}): {push_err}")
            if dq.get("series_source") == "stale_cache" or dq.get("weather_source") == "climatology":
                summary["input_fallback"] += 1
                print(f"[scheduler] {p['province_en']}: ใช้ข้อมูลสำรอง (pm25={dq.get('series_source')}, weather={dq.get('weather_source')}) — ไม่บันทึก log")
            if dq["target_stale"]:
                summary["stale"] += 1
                print(f"[scheduler] {p['province_en']}: ข้อมูลเก่า {dq['target_age_hours']} ชม. — ไม่บันทึก log")
            elif dq.get("input_imputed"):
                summary["imputed"] += 1
                print(f"[scheduler] {p['province_en']}: สถานีเงียบ {dq['input_imputed']['k_hours']} ชม. — เติมค่าด้วย H-lite (ไม่บันทึก log)")
            elif dq["neighbor_status"] not in ("ok", "not_used"):
                summary["naive"] += 1
                print(f"[scheduler] {p['province_en']}: ไม่มีเพื่อนบ้านที่ข้อมูลสด — ใช้ naive_fallback ทุก horizon")
            else:
                summary["ok"] += 1
                print(f"[scheduler] auto forecast logged OK ({p['province_en']}, neighbor={dq['neighbor_policy']})")
        except Exception as e:
            summary["failed"] += 1
            print(f"[scheduler] auto forecast failed ({p['province_en']}): {e}")
        time.sleep(0.5)
    print(f"[scheduler] สรุปรอบนี้: {summary}")
    try:
        generate_daily_nlg_all_groups(nlg_sink)
    except Exception as e:
        print(f"[nlg-daily] all-groups step failed: {type(e).__name__}: {e}")


def build_scheduler():
    """สร้าง scheduler ของงานรายชั่วโมง (ยังไม่ start) รันทันทีหนึ่งรอบตอนเปิดแอป จากนั้นทุกชั่วโมงที่นาที SCHEDULER_MINUTE
    coalesce: ถ้าพลาดหลายรอบ (เครื่องหลับ) รันแค่รอบเดียว, max_instances=1: รอบก่อนยังไม่จบก็ไม่ซ้อน"""
    scheduler = BackgroundScheduler()
    scheduler.add_job(
        scheduled_forecast_job,
        "cron",
        minute=SCHEDULER_MINUTE,
        id="hourly_forecast",
        next_run_time=pd.Timestamp.now(),
        coalesce=True,
        max_instances=1,
        misfire_grace_time=600,
    )
    return scheduler


# ===== Flask routes =====

SERVER_ERROR_MESSAGE = "เกิดข้อผิดพลาดในระบบ กรุณาลองใหม่อีกครั้ง"


def _server_error(e):
    """ตอบ 500 ด้วยข้อความทั่วไป ส่วนรายละเอียดของ exception (อาจมี SQL หรือข้อมูลภายใน) พิมพ์ลง log ฝั่ง server เท่านั้น"""
    print(f"[error] {request.method} {request.path}: {type(e).__name__}: {e}")
    return jsonify({"error": SERVER_ERROR_MESSAGE}), 500


@app.route("/index.html")
def index_html_redirect():
    return redirect("/")


@app.route("/compare.html")
def compare_html_redirect():
    return redirect("/compare")


@app.route("/dev-cert.pem")
def dev_cert_download():
    """ให้มือถือโหลด dev_cert.pem ไปติดตั้งเป็น cert ที่เชื่อถือ ตอนทดสอบผ่าน HTTPS

    ไฟล์นี้สร้างจาก scripts/tools/generate_dev_cert.py และเป็นแค่ cert สาธารณะ ไม่มี private key
    แต่ก็เปิดให้โหลดเฉพาะตอน DEBUG เพราะเป็นของสำหรับ dev"""
    if not DEBUG:
        return jsonify({"error": "not available"}), 404
    cert_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dev_cert.pem")
    if not os.path.exists(cert_path):
        return jsonify({"error": "ยังไม่ได้สร้าง dev_cert.pem — รัน scripts/tools/generate_dev_cert.py ก่อน"}), 404
    return send_from_directory(
        os.path.dirname(cert_path), "dev_cert.pem",
        mimetype="application/x-x509-ca-cert", as_attachment=False,
    )


@app.route("/", defaults={"path": ""})
@app.route("/<path:path>")
def serve_spa(path):
    full_path = os.path.join(FRONTEND_DIST, path)
    if path and os.path.isfile(full_path):
        return send_from_directory(FRONTEND_DIST, path)
    return send_from_directory(FRONTEND_DIST, "index.html")


# ===== API routes =====

@app.route("/api/auth/register", methods=["POST"])
def api_auth_register():
    try:
        data = request.get_json(silent=True) or {}
        email = str(data.get("email", "")).strip().lower()
        password = str(data.get("password", ""))
        risk_group = data.get("risk_group") or "ทั่วไป"
        age = data.get("age")
        home_province = data.get("home_province") or None  # "" -> None (ยังไม่ตั้ง)

        if not _EMAIL_RE.match(email):
            return jsonify({"error": "รูปแบบอีเมลไม่ถูกต้อง"}), 400
        if len(password) < MIN_PASSWORD_LENGTH:
            return jsonify({"error": f"รหัสผ่านต้องมีอย่างน้อย {MIN_PASSWORD_LENGTH} ตัวอักษร"}), 400
        if risk_group not in VALID_RISK_GROUPS:
            return jsonify({"error": "risk_group ไม่ถูกต้อง"}), 400
        if home_province is not None and home_province not in PROVINCES_BY_SLUG:
            return jsonify({"error": "home_province ไม่ถูกต้อง"}), 400
        if age is not None:
            try:
                age = int(age)
            except (TypeError, ValueError):
                return jsonify({"error": "age ต้องเป็นตัวเลข"}), 400
            if not 1 <= age <= 120:
                return jsonify({"error": "age ต้องอยู่ระหว่าง 1-120"}), 400

        if get_user_by_email(email) is not None:
            return jsonify({"error": "อีเมลนี้ถูกใช้งานแล้ว"}), 409

        # ระบุ scrypt เอง ไม่พึ่งค่าเริ่มต้นของ Werkzeug (บน 3.1 ได้ scrypt:32768:8:1)
        # check_password_hash อ่านวิธีจาก prefix ของ hash เอง hash ที่สร้างไว้ก่อนจึงยังตรวจผ่าน
        user_id = create_user(email, generate_password_hash(password, method="scrypt"), risk_group, age, home_province)
        session.clear()
        session.permanent = True
        session["user_id"] = user_id
        return jsonify(get_user_by_id(user_id)), 201
    except Exception as e:
        return _server_error(e)


# จำกัดการเดารหัสผ่าน: ผิดเกิน LOGIN_MAX_FAILURES ครั้งใน LOGIN_FAILURE_WINDOW_S ต่อ IP หรือต่ออีเมล -> 429
# เก็บในหน่วยความจำ (รีสตาร์ตแอปแล้วนับใหม่) login สำเร็จล้างตัวนับของอีเมลนั้น
LOGIN_MAX_FAILURES = 10
LOGIN_FAILURE_WINDOW_S = 15 * 60
_LOGIN_FAILURES = {}  # key ("ip", ค่า) หรือ ("email", ค่า) -> [เวลา monotonic ที่ผิด]
_LOGIN_FAILURES_LOCK = threading.Lock()


def _login_keys(email):
    return [("ip", request.remote_addr or "unknown"), ("email", email)]


def _login_blocked(keys):
    cutoff = time.monotonic() - LOGIN_FAILURE_WINDOW_S
    with _LOGIN_FAILURES_LOCK:
        for k in keys:
            recent = [t for t in _LOGIN_FAILURES.get(k, []) if t >= cutoff]
            if recent:
                _LOGIN_FAILURES[k] = recent
            else:
                _LOGIN_FAILURES.pop(k, None)
            if len(recent) >= LOGIN_MAX_FAILURES:
                return True
    return False


def _record_login_failure(keys):
    now = time.monotonic()
    with _LOGIN_FAILURES_LOCK:
        for k in keys:
            _LOGIN_FAILURES.setdefault(k, []).append(now)


@app.route("/api/auth/login", methods=["POST"])
def api_auth_login():
    try:
        data = request.get_json(silent=True) or {}
        email = str(data.get("email", "")).strip().lower()
        password = str(data.get("password", ""))
        keys = _login_keys(email)
        if _login_blocked(keys):
            return jsonify({"error": "ลองเข้าสู่ระบบผิดหลายครั้งเกินไป กรุณารอ 15 นาทีแล้วลองใหม่"}), 429

        user = get_user_by_email_with_hash(email)
        if user is None or not check_password_hash(user["password_hash"], password):
            _record_login_failure(keys)
            return jsonify({"error": "อีเมลหรือรหัสผ่านไม่ถูกต้อง"}), 401

        with _LOGIN_FAILURES_LOCK:
            _LOGIN_FAILURES.pop(("email", email), None)
        session.clear()
        session.permanent = True
        session["user_id"] = user["id"]
        return jsonify(get_user_by_id(user["id"])), 200
    except Exception as e:
        return _server_error(e)


@app.route("/api/auth/logout", methods=["POST"])
def api_auth_logout():
    session.clear()
    return jsonify({"ok": True}), 200


@app.route("/api/auth/me", methods=["GET"])
@login_required
def api_auth_me():
    user = get_user_by_id(session["user_id"])
    if user is None:
        session.clear()
        return jsonify({"error": "กรุณาเข้าสู่ระบบ"}), 401
    return jsonify(user), 200


@app.route("/api/auth/profile", methods=["PUT"])
@login_required
def api_auth_update_profile():
    try:
        current = get_user_by_id(session["user_id"])
        if current is None:
            session.clear()
            return jsonify({"error": "กรุณาเข้าสู่ระบบ"}), 401

        data = request.get_json(silent=True) or {}
        # อีเมลเป็นชื่อที่ใช้ล็อกอิน ระบบไม่มีการยืนยันอีเมลหรือกู้รหัสผ่าน ถ้าพิมพ์ผิดจะล็อกอินไม่ได้อีก
        # จึงเปลี่ยนไม่ได้ ส่งอีเมลเดิมมาได้ (เทียบแบบไม่สนตัวพิมพ์และช่องว่าง) แต่ถ้าต่างจากเดิมตอบ 400
        if "email" in data and str(data["email"]).strip().lower() != current["email"]:
            return jsonify({"error": "เปลี่ยนอีเมลไม่ได้"}), 400
        risk_group = data.get("risk_group", current["risk_group"])
        age = data.get("age", current["age"])
        home_province = data.get("home_province", current["home_province"]) or None  # "" -> None (ล้างค่า)

        if risk_group not in VALID_RISK_GROUPS:
            return jsonify({"error": "risk_group ไม่ถูกต้อง"}), 400
        if home_province is not None and home_province not in PROVINCES_BY_SLUG:
            return jsonify({"error": "home_province ไม่ถูกต้อง"}), 400
        if age is not None:
            try:
                age = int(age)
            except (TypeError, ValueError):
                return jsonify({"error": "age ต้องเป็นตัวเลข"}), 400
            if not 1 <= age <= 120:
                return jsonify({"error": "age ต้องอยู่ระหว่าง 1-120"}), 400

        update_user_profile(session["user_id"], risk_group, age, home_province)
        old_home = current["home_province"]
        if old_home and home_province and home_province != old_home:
            move_push_subscriptions_with_home(session["user_id"], old_home, home_province)
        return jsonify(get_user_by_id(session["user_id"])), 200
    except Exception as e:
        return _server_error(e)


@app.route("/api/auth/change-password", methods=["POST"])
@login_required
def api_auth_change_password():
    try:
        user = get_user_by_email_with_hash(get_user_by_id(session["user_id"])["email"])
        data = request.get_json(silent=True) or {}
        current_password = str(data.get("current_password", ""))
        new_password = str(data.get("new_password", ""))

        if not check_password_hash(user["password_hash"], current_password):
            return jsonify({"error": "รหัสผ่านปัจจุบันไม่ถูกต้อง"}), 400
        if len(new_password) < MIN_PASSWORD_LENGTH:
            return jsonify({"error": f"รหัสผ่านใหม่ต้องมีอย่างน้อย {MIN_PASSWORD_LENGTH} ตัวอักษร"}), 400

        update_user_password(user["id"], generate_password_hash(new_password, method="scrypt"))
        return jsonify({"ok": True}), 200
    except Exception as e:
        return _server_error(e)


def resolve_risk_group_from_session():
    """หากลุ่มเสี่ยงของผู้ใช้จาก session ใช้ทั้ง /api/forecast และ /api/notifications

    ไม่บังคับ login ถ้าเป็น guest จะได้กลุ่ม "ทั่วไป" เสมอ"""
    risk_group = "ทั่วไป"
    user_id = session.get("user_id")
    if user_id is not None:
        user = get_user_by_id(user_id)
        if user is not None:
            risk_group = user["risk_group"]
    return risk_group


class InvalidRequestError(ValueError):
    """parameter ของ request ไม่ถูกต้อง route ตอบ 400 พร้อมข้อความนี้
    แยกจาก ValueError ทั่วไป เพราะ ValueError ที่เกิดข้างใน (pandas, ข้อมูลอากาศไม่ครบ ฯลฯ) ต้องเป็น 500/503 ไม่ใช่ 400"""


def int_arg(name, default=None):
    """อ่าน query param เป็นจำนวนเต็ม ค่าไม่ใช่ตัวเลขโยน InvalidRequestError"""
    raw_value = request.args.get(name)
    if raw_value is None:
        return default
    try:
        return int(raw_value)
    except ValueError:
        raise InvalidRequestError(f"{name} ต้องเป็นจำนวนเต็ม: {raw_value}") from None


def resolve_province_from_request():
    """อ่านจังหวัดจาก query param province ถ้าไม่ส่งมาใช้ khonkaen

    ถ้าส่งมาแต่ไม่มีในทะเบียนจะโยน InvalidRequestError (route ตอบ 400) ไม่แอบใช้ค่า default แทน
    เพราะจะทำให้ไม่เห็นบั๊กพิมพ์ชื่อผิดฝั่งหน้าเว็บ"""
    province = request.args.get("province", DEFAULT_PROVINCE)
    if province not in PROVINCES_BY_SLUG:
        raise InvalidRequestError(f"ไม่รู้จักจังหวัด: {province}")
    return province


# ===== หน้าย้อนหลัง: ค่า PM2.5 ที่วัดได้จริงรายชั่วโมง (OpenAQ /hours) เก็บใน pm25_hourly_history =====

HISTORY_MAX_DAYS = 90
HISTORY_MIN_HOURS = 18           # วันที่มีข้อมูลน้อยกว่านี้ หน้าเว็บแสดงเป็น "ไม่ครบ" และไม่นับเป็นวันสูงสุด/ต่ำสุด
HISTORY_REFRESH_S = 1800         # ดึงซ้ำไม่เกินครึ่งชั่วโมงละครั้งต่อจังหวัด (/hours อัปเดตชั่วโมงละครั้งอยู่แล้ว)
HISTORY_RETRY_AFTER_FAIL_S = 120
HISTORY_REFETCH_TAIL_H = 48      # ดึงซ้ำช่วงท้าย เผื่อ OpenAQ ส่งค่าบางชั่วโมงมาช้า
# ชั่วโมงล่าสุดใน DB (datetimeFrom) ตามหลังตอนนี้เกินเท่านี้ = ข้อมูลค้าง ต้องรอดึงก่อนตอบ
# ปกติ /hours ตามหลังได้ถึงราว 3 ชม.
# ตั้งที่ 4 จะได้ไม่ต้องรอ OpenAQ ในภาวะปกติ รอเฉพาะเมื่อค้างจริง
HISTORY_SYNC_IF_BEHIND_H = 4
_HISTORY_FETCHED_AT = {}        # province -> time.monotonic() ของการดึงที่สำเร็จล่าสุด
_HISTORY_FAILED_AT = {}
_HISTORY_LOCKS = {p["province_en"]: threading.Lock() for p in PROVINCE_REGISTRY}


def refresh_pm25_history(province):
    """เติม pm25_hourly_history ของจังหวัดนี้จาก OpenAQ /hours

    ยังไม่มีข้อมูลเลย ดึง HISTORY_MAX_DAYS+1 วัน มีแล้วดึงตั้งแต่ชั่วโมงล่าสุดที่มีย้อนไป HISTORY_REFETCH_TAIL_H
    คืน True ถ้าข้อมูลใน DB สด (ดึงสำเร็จ หรือเพิ่งดึงไปไม่ถึง HISTORY_REFRESH_S) คืน False ถ้าดึงไม่ได้
    ดึงไม่ได้ไม่ใช่ error หน้าเว็บยังได้ของเดิมใน DB พร้อม stale=true"""
    with _HISTORY_LOCKS[province]:
        now_mono = time.monotonic()
        last_ok = _HISTORY_FETCHED_AT.get(province)
        if last_ok is not None and now_mono - last_ok < HISTORY_REFRESH_S:
            return True
        last_fail = _HISTORY_FAILED_AT.get(province)
        if last_fail is not None and now_mono - last_fail < HISTORY_RETRY_AFTER_FAIL_S:
            return False
        if not _OPENAQ_BREAKER.allow():
            return False

        now = pd.Timestamp.now(tz="UTC")
        conn = get_db_connection()
        cur = conn.cursor()
        try:
            cur.execute("SELECT max(hour_utc) FROM pm25_hourly_history WHERE province = %s", (province,))
            latest = cur.fetchone()[0]
            earliest = now - pd.Timedelta(days=HISTORY_MAX_DAYS + 1)
            start = earliest if latest is None else max(
                earliest, pd.Timestamp(latest).tz_convert("UTC") - pd.Timedelta(hours=HISTORY_REFETCH_TAIL_H))
            try:
                df = fetch_pm25_hours_range(PROVINCES_BY_SLUG[province]["sensor_id_pm25"], start, now)
            except Exception as e:
                _OPENAQ_BREAKER.failure()
                _HISTORY_FAILED_AT[province] = time.monotonic()
                print(f"[history] {province}: ดึง OpenAQ /hours ไม่สำเร็จ ({type(e).__name__}) ใช้ข้อมูลเดิมใน DB")
                return False
            _OPENAQ_BREAKER.success()
            if not df.empty:
                rows = [(province, ts.to_pydatetime(), float(v)) for ts, v in zip(df["datetime_utc"], df["pm25"])]
                execute_values(cur, """
                    INSERT INTO pm25_hourly_history (province, hour_utc, pm25) VALUES %s
                    ON CONFLICT (province, hour_utc) DO UPDATE
                    SET pm25 = EXCLUDED.pm25, fetched_at_utc = now()
                """, rows)
                conn.commit()
            _HISTORY_FETCHED_AT[province] = time.monotonic()
            _HISTORY_FAILED_AT.pop(province, None)
            return True
        finally:
            cur.close()
            conn.close()


def refresh_pm25_history_in_background(province):
    """เรียก refresh_pm25_history ใน thread แยก ให้ route ตอบจาก DB ได้ทันทีไม่ต้องรอ OpenAQ

    ถ้ามี thread ของจังหวัดนี้ทำงานอยู่ (lock ถูกถือ) ไม่สร้างเพิ่ม"""
    if _HISTORY_LOCKS[province].locked():
        return

    def _run():
        try:
            refresh_pm25_history(province)
        except Exception as e:  # DB ล่มระหว่างเติม ไม่ให้ thread ตายเงียบโดยไม่มี log
            print(f"[history] {province}: เติมข้อมูลเบื้องหลังไม่สำเร็จ ({type(e).__name__})")

    threading.Thread(target=_run, daemon=True).start()


def history_refresh_failed_recently(province):
    last_fail = _HISTORY_FAILED_AT.get(province)
    return last_fail is not None and time.monotonic() - last_fail < HISTORY_REFRESH_S


def history_rows_behind(rows):
    """True ถ้าชั่วโมงล่าสุดใน rows (เรียงเก่า->ใหม่) ตามหลังตอนนี้เกิน HISTORY_SYNC_IF_BEHIND_H

    ถ้าสถานีเงียบจริง (OpenAQ ก็ไม่มี) จะยัง True ต่อไป แต่ refresh_pm25_history() ข้ามการยิง API เอง
    ถ้าเพิ่งดึงไปไม่ถึง HISTORY_REFRESH_S จึงไม่ทำให้ทุกคำขอต้องรอ OpenAQ"""
    latest = pd.Timestamp(rows[-1][0])
    latest = latest.tz_localize("UTC") if latest.tzinfo is None else latest
    now = pd.Timestamp(get_thai_now()).tz_convert("UTC")
    return now - latest > pd.Timedelta(hours=HISTORY_SYNC_IF_BEHIND_H)


def load_pm25_history_rows(province, days):
    """แถว (hour_utc, pm25) ของ days วันล่าสุด เผื่อหัวท้าย 2 วัน (build_history_days ตัดวันเกินทิ้งเอง)"""
    since = pd.Timestamp.now(tz="UTC") - pd.Timedelta(days=days + 2)
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        cur.execute(
            "SELECT hour_utc, pm25 FROM pm25_hourly_history WHERE province = %s AND hour_utc >= %s ORDER BY hour_utc",
            (province, since.to_pydatetime()),
        )
        return cur.fetchall()
    finally:
        cur.close()
        conn.close()


def build_history_days(rows, today, days):
    """รวมค่ารายชั่วโมงเป็นรายวันตามเวลาไทย คืน list เรียงเก่า->ใหม่ ครบทุกวันจาก today-days+1 ถึง today

    ป้ายชั่วโมงบวก OPENAQ_DISPLAY_LABEL_SHIFT_H ให้ตรงกับเวลาที่หน้าแรกแสดง แล้วจัดวันตามป้ายนั้น
    (ชั่วโมง 00:00-23:00) แต่ละวัน: {date, hours: 24 ค่า (None = ไม่มีข้อมูล), n, avg}
    avg คิดจากค่าดิบก่อนปัด เป็น None ถ้าวันนั้นไม่มีข้อมูลเลย"""
    shift = pd.Timedelta(hours=OPENAQ_DISPLAY_LABEL_SHIFT_H)
    by_date = {}
    for hour_utc, pm25 in rows:
        ts = pd.Timestamp(hour_utc)
        ts = ts.tz_localize("UTC") if ts.tzinfo is None else ts
        label = ts.tz_convert("Asia/Bangkok") + shift
        by_date.setdefault(label.date(), [None] * 24)[label.hour] = float(pm25)

    out = []
    for back in range(days - 1, -1, -1):
        d = today - timedelta(days=back)
        raw = by_date.get(d, [None] * 24)
        vals = [v for v in raw if v is not None]
        out.append({
            "date": d.isoformat(),
            "hours": [None if v is None else round(v, 1) for v in raw],
            "n": len(vals),
            "avg": round(sum(vals) / len(vals), 1) if vals else None,
        })
    return out


@app.route("/api/pm25/history", methods=["GET"])
def api_pm25_history():
    try:
        province = resolve_province_from_request()
    except InvalidRequestError as e:
        return jsonify({"error": str(e)}), 400
    days_raw = request.args.get("days", str(HISTORY_MAX_DAYS))
    try:
        days = min(max(int(days_raw), 1), HISTORY_MAX_DAYS)
    except ValueError:
        return jsonify({"error": f"days ต้องเป็นจำนวนเต็ม: {days_raw}"}), 400

    # ข้อมูลใน DB ใหม่อยู่แล้ว: ตอบทันทีแล้วเติมเบื้องหลัง
    # ข้อมูลค้าง (ไม่มีใครเปิดหน้านี้มาหลายชั่วโมง): รอดึงเฉพาะชั่วโมงที่ขาดก่อน ราว 1-2 วินาที
    #   ไม่งั้นวันล่าสุดจะขึ้น "ไม่ครบ" ทั้งที่ OpenAQ มีข้อมูลแล้ว (หน้าเว็บไม่โหลดซ้ำหลังเติมเบื้องหลังเสร็จ)
    #   ดึงไม่ได้ก็ตอบของเดิมใน DB พร้อม stale=true
    # ยังไม่มีเลย (เปิดจังหวัดนี้ครั้งแรก): ต้องรอดึง 91 วันก่อน ใช้เวลาราว 10-30 วินาที
    try:
        rows = load_pm25_history_rows(province, days)
        if rows and not history_rows_behind(rows):
            refresh_pm25_history_in_background(province)
            stale = history_refresh_failed_recently(province)
        else:
            stale = not refresh_pm25_history(province)
            rows = load_pm25_history_rows(province, days)
    except Exception as e:
        return _server_error(e)
    if not rows and stale:
        return jsonify({"error": "ยังดึงข้อมูลย้อนหลังจาก OpenAQ ไม่ได้", "data_unavailable": True}), 503

    return jsonify({
        "province": province,
        "days": build_history_days(rows, get_thai_now().date(), days),
        "min_hours": HISTORY_MIN_HOURS,
        "stale": stale,
    })


HISTORY_RANKING_RANGES = (7, 30, 90)
_HISTORY_ALL_LOCK = threading.Lock()


def refresh_all_history_in_background():
    """เติมข้อมูลย้อนหลังของทุกจังหวัดทีละจังหวัดใน thread เดียว (ใช้กับการ์ดอันดับทั้งภาค)

    ทีละจังหวัดเพื่อไม่ยิง OpenAQ พร้อมกัน 20 คำขอ จังหวัดที่เพิ่งเติมไปไม่ถึง HISTORY_REFRESH_S
    refresh_pm25_history() ข้ามเองโดยไม่เรียก API มี loop ทำงานอยู่แล้วไม่สร้างเพิ่ม"""
    if _HISTORY_ALL_LOCK.locked():
        return

    def _run():
        with _HISTORY_ALL_LOCK:
            for p in PROVINCE_REGISTRY:
                try:
                    refresh_pm25_history(p["province_en"])
                except Exception as e:
                    print(f"[history] {p['province_en']}: เติมข้อมูลเบื้องหลังไม่สำเร็จ ({type(e).__name__})")

    threading.Thread(target=_run, daemon=True).start()


def load_all_history_rows(days):
    """แถว (hour_utc, pm25) ของทุกจังหวัด แยกตามจังหวัด ช่วง days วันล่าสุด (เผื่อ 2 วันเหมือน load_pm25_history_rows)"""
    since = pd.Timestamp.now(tz="UTC") - pd.Timedelta(days=days + 2)
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        cur.execute(
            "SELECT province, hour_utc, pm25 FROM pm25_hourly_history WHERE hour_utc >= %s ORDER BY hour_utc",
            (since.to_pydatetime(),),
        )
        by_province = {}
        for province, hour_utc, pm25 in cur.fetchall():
            by_province.setdefault(province, []).append((hour_utc, pm25))
        return by_province
    finally:
        cur.close()
        conn.close()


def build_history_ranking(rows_by_province, today, ranges=HISTORY_RANKING_RANGES):
    """อันดับฝุ่นเฉลี่ยของทุกจังหวัดในแต่ละช่วง {n: [แถวเรียงจากมากไปน้อย]}

    avg = ค่าเฉลี่ยของทุกชั่วโมงในช่วง (นับวันนี้ที่ยังไม่จบด้วย) แบบเดียวกับกล่องสรุปในหน้าย้อนหลัง
    full_days = จำนวนวันที่มีข้อมูลอย่างน้อย HISTORY_MIN_HOURS ชั่วโมง จังหวัดที่ไม่มีข้อมูลเลยในช่วงอยู่ท้ายสุด avg=None"""
    longest = max(ranges)
    days_by_province = {
        p["province_en"]: build_history_days(rows_by_province.get(p["province_en"], []), today, longest)
        for p in PROVINCE_REGISTRY
    }
    out = {}
    for n in ranges:
        rows = []
        for p in PROVINCE_REGISTRY:
            days = days_by_province[p["province_en"]][-n:]
            vals = [v for d in days for v in d["hours"] if v is not None]
            rows.append({
                "province_en": p["province_en"],
                "province_th": p["province_th"],
                "avg": round(sum(vals) / len(vals), 1) if vals else None,
                "full_days": sum(1 for d in days if d["n"] >= HISTORY_MIN_HOURS),
                "days": n,
            })
        rows.sort(key=lambda r: (r["avg"] is None, -(r["avg"] or 0)))
        out[n] = rows
    return out


@app.route("/api/pm25/history/ranking", methods=["GET"])
def api_pm25_history_ranking():
    """อันดับฝุ่นเฉลี่ยทั้งภาค 7/30/90 วัน ตอบจาก pm25_hourly_history ทันที แล้วเติมข้อมูลทุกจังหวัดเบื้องหลัง"""
    try:
        rows_by_province = load_all_history_rows(max(HISTORY_RANKING_RANGES))
    except Exception as e:
        return _server_error(e)
    refresh_all_history_in_background()
    ranking = build_history_ranking(rows_by_province, get_thai_now().date())
    return jsonify({
        "ranges": {str(n): rows for n, rows in ranking.items()},
        "min_hours": HISTORY_MIN_HOURS,
        "stale": any(history_refresh_failed_recently(p["province_en"]) for p in PROVINCE_REGISTRY),
    })


# ===== หน้าข่าว: หัวข้อข่าวฝุ่นในภาคอีสานจาก Google News RSS =====
# แสดงแค่หัวข้อ สำนักข่าว เวลา และลิงก์ออกไปอ่านที่ต้นทาง ไม่เก็บลง DB ไม่ดึงใน scheduler
# ข่าวชุดเดียวใช้ร่วมทุกจังหวัด (ข่าวรายจังหวัดมีน้อยมาก) จังหวัดที่เลือกมีผลแค่การติดป้าย

NEWS_TTL_S = 3600
NEWS_RETRY_AFTER_FAIL_S = 300
NEWS_WINDOW_DAYS = 14
NEWS_MAX_ITEMS = 30
NEWS_RSS_URL = "https://news.google.com/rss/search"
NEWS_LINK_PREFIX = "https://news.google.com/"
_NEWS_BREAKER = _CircuitBreaker("google-news", threshold=3, cooldown_s=300)

# Google จับคำจากเนื้อข่าวด้วย จึงกรองหัวข้อซ้ำอีกชั้น ไม่งั้นข่าวฝุ่นกรุงเทพฯ หรือข่าวอีสานเรื่องอื่นหลุดเข้ามา
# "ฝุ่นตลบ" เป็นสำนวน ไม่นับเป็นข่าวฝุ่น
NEWS_DUST_RE = re.compile(r"PM ?2\.5|ฝุ่น(?!ตลบ)|หมอกควัน|คุณภาพอากาศ|ไฟป่า|จุดความร้อน|AQI", re.IGNORECASE)
NEWS_REGION_TERMS = ("ภาคตะวันออกเฉียงเหนือ", "อีสาน")
# ชื่อเรียกสั้นที่ข่าวใช้บ่อย เรียงคำยาวไว้ก่อน (ใช้เลือกคำไฮไลต์)
# ไม่ใช้ "อุบล" เฉยๆ เพราะชนกับ "เขื่อนอุบลรัตน์" ที่อยู่ในขอนแก่น
# "เลย" เป็นคำทั่วไป ("เช็คเลย!") จึงนับเฉพาะเมื่อมีคำนำหน้าบอกว่าเป็นชื่อจังหวัด
_NEWS_PROVINCE_ALIASES = {
    "nakhonratchasima": ("นครราชสีมา", "โคราช"),
    "udonthani": ("อุดรธานี", "อุดรฯ", "อุดร"),
    "ubonratchathani": ("อุบลราชธานี", "อุบลฯ"),
    "loei": ("จังหวัดเลย", "จ.เลย", "เมืองเลย"),
}
NEWS_PROVINCE_TERMS = {
    p["province_en"]: _NEWS_PROVINCE_ALIASES.get(p["province_en"], (p["province_th"],))
    for p in PROVINCE_REGISTRY
}
NEWS_EXCLUDED_SOURCES = {"Facebook", "YouTube", "TikTok", "Instagram", "X"}

# ป้ายประเภทข่าว เช็กตามลำดับ เจออันแรกก็ใช้อันนั้น ไม่เข้าข้อไหนเลยเป็น "pm" (ค่าฝุ่น)
# ไม่ใส่ "จ่อ"/"คาด" ในคำเตือน เพราะข่าวรายงานค่าฝุ่นชอบมีท้ายว่า "กทม. จ่อฝุ่นเพิ่ม"
NEWS_CATEGORY_RULES = (
    ("measure", re.compile(r"ผู้ว่า|ประกาศ|ประชุม|มาตรการ|ห้ามเผา|รับมือ|คิกออฟ|เขตควบคุม|ปลอดการเผา|ลดการเผา")),
    ("fire", re.compile(r"ไฟป่า|จุดความร้อน|เผา")),
    ("warning", re.compile(r"เตือน|เสี่ยง|คาดการณ์")),
)

# ชื่อสำนักข่าวที่ Google News ส่งมาบางทีเป็นชื่อบัญชีหรือโดเมน (pptvhd36, bangkokbiznews) แปลงเป็นชื่อที่คนรู้จัก
# คีย์เป็นตัวพิมพ์เล็ก ชื่อที่ไม่อยู่ในตารางแสดงตามเดิม
NEWS_SOURCE_DISPLAY = {
    "pptvhd36": "PPTV", "pptv": "PPTV", "pptv online": "PPTV",
    "bangkokbiznews": "กรุงเทพธุรกิจ", "กรุงเทพธุรกิจ": "กรุงเทพธุรกิจ",
    "banmuang.co.th": "บ้านเมือง", "banmuang": "บ้านเมือง",
    "tnews - ทีนิวส์": "TNews", "tnews": "TNews",
    "สำนักข่าวอินโฟเควสท์": "อินโฟเควสท์", "infoquest": "อินโฟเควสท์",
    "tnn thailand": "TNN", "tnnthailand": "TNN", "tnn ช่อง16": "TNN",
    "thairath": "ไทยรัฐ", "ไทยรัฐ": "ไทยรัฐ", "thairath online": "ไทยรัฐ", "ไทยรัฐออนไลน์": "ไทยรัฐ",
    "matichon": "มติชน", "มติชนออนไลน์": "มติชน", "matichon online": "มติชน",
    "khaosod": "ข่าวสด", "ข่าวสด": "ข่าวสด",
    "thai pbs": "Thai PBS", "thaipbs": "Thai PBS", "thai pbs news": "Thai PBS",
    "mgronline": "ผู้จัดการออนไลน์", "ผู้จัดการออนไลน์": "ผู้จัดการออนไลน์", "mgr online": "ผู้จัดการออนไลน์",
    "dailynews": "เดลินิวส์", "เดลินิวส์": "เดลินิวส์",
    "amarintv": "อมรินทร์ทีวี", "amarin tv": "อมรินทร์ทีวี",
    "ch3plus": "ข่าว 3", "ch3plus.com": "ข่าว 3",
    "ch7": "ข่าว 7", "ch7.com": "ข่าว 7", "ch7hd": "ข่าว 7",
    "nationtv": "เนชั่นทีวี", "nation tv": "เนชั่นทีวี", "เนชั่นทีวี": "เนชั่นทีวี",
    "thestandard": "THE STANDARD", "the standard": "THE STANDARD",
    "springnews": "สปริงนิวส์", "spring news": "สปริงนิวส์",
    "posttoday": "โพสต์ทูเดย์", "prachachat": "ประชาชาติธุรกิจ", "ประชาชาติธุรกิจ": "ประชาชาติธุรกิจ",
    "naewna": "แนวหน้า", "แนวหน้า": "แนวหน้า", "siamrath": "สยามรัฐ", "สยามรัฐ": "สยามรัฐ",
    "komchadluek": "คมชัดลึก", "คมชัดลึก": "คมชัดลึก", "thansettakij": "ฐานเศรษฐกิจ", "ฐานเศรษฐกิจ": "ฐานเศรษฐกิจ",
    "isranews": "สำนักข่าวอิศรา", "workpointtoday": "workpointTODAY", "sanook": "Sanook", "sanook.com": "Sanook",
    "hfocus": "Hfocus", "nbt connext": "NBT", "nbt2hd": "NBT", "prd": "กรมประชาสัมพันธ์",
}


def news_category(title):
    for name, rx in NEWS_CATEGORY_RULES:
        if rx.search(title):
            return name
    return "pm"


def news_source_display(source):
    return NEWS_SOURCE_DISPLAY.get((source or "").strip().lower(), source)


def _news_queries():
    """คำค้นต่อรอบ: ระดับภาค 1 คำค้น + ชื่อจังหวัดรวมกันด้วย OR กลุ่มละ 6 ชื่อ
    (ค้นทีละจังหวัดได้ข่าวน้อยหรือไม่ได้เลย)"""
    dust = '(ฝุ่น OR PM2.5 OR หมอกควัน OR "คุณภาพอากาศ")'
    window = f"when:{NEWS_WINDOW_DAYS}d"
    queries = [f'{dust} (อีสาน OR "ภาคตะวันออกเฉียงเหนือ") {window}']
    # จังหวัดละคำ (ชื่อเต็ม หรือ "จังหวัดเลย") + "โคราช" ที่ข่าวใช้บ่อยกว่าชื่อเต็ม = 21 คำ แบ่งกลุ่มละ 6 ได้ 4 คำค้น
    names = [NEWS_PROVINCE_TERMS[p["province_en"]][0] for p in PROVINCE_REGISTRY] + ["โคราช"]
    for i in range(0, len(names), 6):
        queries.append(f"{dust} ({' OR '.join(names[i:i + 6])}) {window}")
    return queries


def parse_news_rss(xml_bytes):
    """แปลง RSS ของ Google News เป็น list ของ {title, link, source, published_utc (pd.Timestamp)}

    ตัด " - ชื่อสำนักข่าว" ท้ายหัวข้อ ข้ามรายการที่ไม่มีหัวข้อ อ่านเวลาไม่ได้
    หรือลิงก์ไม่ใช่ news.google.com (กันลิงก์ javascript: หรือโดเมนอื่นหลุดไปถึงหน้าเว็บ)"""
    from email.utils import parsedate_to_datetime
    import xml.etree.ElementTree as ET

    out = []
    for it in ET.fromstring(xml_bytes).findall("./channel/item"):
        title = (it.findtext("title") or "").strip()
        link = (it.findtext("link") or "").strip()
        source = (it.findtext("source") or "").strip()
        if not title or not link.startswith(NEWS_LINK_PREFIX):
            continue
        if source and title.endswith(f" - {source}"):
            title = title[: -len(f" - {source}")].strip()
        try:
            published = pd.Timestamp(parsedate_to_datetime(it.findtext("pubDate") or "")).tz_convert("UTC")
        except (TypeError, ValueError, IndexError):
            continue
        out.append({"title": title, "link": link, "source": source, "published_utc": published})
    return out


def filter_news_items(items, now):
    """เก็บเฉพาะข่าวฝุ่นที่หัวข้อพูดถึงอีสานหรือจังหวัดในอีสาน ภายใน NEWS_WINDOW_DAYS วัน

    ตัดสำนักข่าวที่เป็นโซเชียล ตัดข่าวซ้ำ (หัวข้อเดียวกันหรือลิงก์เดียวกัน) เรียงใหม่ไปเก่า ไม่เกิน NEWS_MAX_ITEMS
    แต่ละรายการได้ provinces (จังหวัดที่หัวข้อพูดถึง) และ terms (คำที่เจอจริงในหัวข้อ ใช้ไฮไลต์)"""
    since = now - pd.Timedelta(days=NEWS_WINDOW_DAYS)
    seen_titles, seen_links, out = set(), set(), []
    for it in sorted(items, key=lambda x: x["published_utc"], reverse=True):
        title = it["title"]
        if it["source"] in NEWS_EXCLUDED_SOURCES or it["published_utc"] < since:
            continue
        if not NEWS_DUST_RE.search(title):
            continue
        provinces = [slug for slug, terms in NEWS_PROVINCE_TERMS.items() if any(t in title for t in terms)]
        terms = [t for t in NEWS_REGION_TERMS if t in title]
        if not terms and not provinces:
            continue
        # ไฮไลต์คำแรกที่เจอของแต่ละจังหวัด (เรียงคำยาวไว้ก่อน "อุดรธานี" จึงไม่ถูกไฮไลต์แค่ "อุดร")
        province_terms = {slug: next(t for t in NEWS_PROVINCE_TERMS[slug] if t in title) for slug in provinces}
        terms += list(province_terms.values())
        key = re.sub(r"\s+", "", title)
        if key in seen_titles or it["link"] in seen_links:
            continue
        seen_titles.add(key)
        seen_links.add(it["link"])
        out.append({
            "title": title,
            "link": it["link"],
            "source": it["source"],
            "source_display": news_source_display(it["source"]),
            "published_utc": it["published_utc"].isoformat(),
            "provinces": provinces,
            "province_terms": province_terms,  # หน้าเว็บไฮไลต์เฉพาะคำของจังหวัดที่เลือก
            "terms": terms,
            "category": news_category(title),
        })
        if len(out) >= NEWS_MAX_ITEMS:
            break
    return out


_NEWS_LOCK = threading.Lock()
_NEWS_CACHE = None          # (time.monotonic(), items, fetched_at_utc ISO)
_NEWS_FAILED_AT = None


def get_isan_news():
    """คืน (items, fetched_at_utc, stale) จากแคช ดึงใหม่เมื่อแคชเก่ากว่า NEWS_TTL_S

    ดึงไม่ได้คืนแคชเก่าพร้อม stale=True ไม่มีแคชก็คืน ([], None, True) ไม่โยน error ไม่ว่ากรณีไหน
    คำค้นใดล้มเหลวก็ข้ามไป นับว่าดึงไม่สำเร็จเมื่อล้มทุกคำค้นเท่านั้น"""
    global _NEWS_CACHE, _NEWS_FAILED_AT
    with _NEWS_LOCK:
        now_mono = time.monotonic()
        cached = _NEWS_CACHE
        if cached is not None and now_mono - cached[0] < NEWS_TTL_S:
            return cached[1], cached[2], False

        def _stale():
            return (cached[1], cached[2], True) if cached else ([], None, True)

        if _NEWS_FAILED_AT is not None and now_mono - _NEWS_FAILED_AT < NEWS_RETRY_AFTER_FAIL_S:
            return _stale()
        if not _NEWS_BREAKER.allow():
            return _stale()

        raw, ok = [], 0
        for q in _news_queries():
            try:
                r = requests.get(NEWS_RSS_URL, params={"q": q, "hl": "th", "gl": "TH", "ceid": "TH:th"},
                                 headers={"User-Agent": "Mozilla/5.0"}, timeout=10)
                r.raise_for_status()
                raw.extend(parse_news_rss(r.content))
                ok += 1
            except Exception as e:
                print(f"[news] คำค้นหนึ่งดึงไม่สำเร็จ ({type(e).__name__})")
        if ok == 0:
            _NEWS_BREAKER.failure()
            _NEWS_FAILED_AT = time.monotonic()
            return _stale()
        _NEWS_BREAKER.success()
        _NEWS_FAILED_AT = None
        now = pd.Timestamp.now(tz="UTC")
        items = filter_news_items(raw, now)
        _NEWS_CACHE = (time.monotonic(), items, now.isoformat())
        return items, _NEWS_CACHE[2], False


@app.route("/api/news", methods=["GET"])
def api_news():
    try:
        province = resolve_province_from_request()
    except InvalidRequestError as e:
        return jsonify({"error": str(e)}), 400
    items, fetched_at, stale = get_isan_news()
    if fetched_at is None:
        return jsonify({"error": "ยังดึงข่าวไม่ได้", "data_unavailable": True}), 503
    out = [{**it, "mentions_province": province in it["provinces"]} for it in items]
    return jsonify({
        "province": province,
        "items": out,
        "province_count": sum(it["mentions_province"] for it in out),
        "fetched_at_utc": fetched_at,
        "stale": stale,
        "window_days": NEWS_WINDOW_DAYS,
    })


@app.route("/api/provinces", methods=["GET"])
def api_provinces():
    return jsonify([
        {"province_th": p["province_th"], "province_en": p["province_en"],
         "lat": p["lat"], "lon": p["lon"], "is_zero_shot": p["is_zero_shot"]}
        for p in PROVINCE_REGISTRY
    ])


@app.route("/api/provinces/overview", methods=["GET"])
def api_provinces_overview():
    horizon_raw = request.args.get("horizon", "0")
    try:
        horizon = int(horizon_raw)
        if not (0 <= horizon <= 24):
            raise ValueError
    except ValueError:
        return jsonify({"error": f"horizon ต้องเป็นจำนวนเต็ม 0-24: {horizon_raw}"}), 400

    try:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("""
            SELECT DISTINCT ON (province) province, recorded_at_utc, latest_pm25
            FROM notification_log
            ORDER BY province, recorded_at_utc DESC
        """)
        current_by_province = {province: (recorded_at_utc, latest_pm25) for province, recorded_at_utc, latest_pm25 in cur.fetchall()}

        # ค่าสูงสุดของรอบพยากรณ์ล่าสุดแต่ละจังหวัด ใช้ในการ์ดลอยบนแผนที่ นับเฉพาะชั่วโมงที่ยังไม่ถึง
        # (รอบล่าสุดเริ่มนับจากเวลาของข้อมูลล่าสุด ซึ่งช้ากว่าเวลาจริง 1-3 ชม. ต้นรอบจึงเป็นอดีตไปแล้ว)
        # เรียงตามเวลา ถ้าค่าเท่ากันได้ชั่วโมงที่มาถึงก่อน
        cur.execute("""
            SELECT pl.province, pl.target_time_utc, pl.predicted_pm25
            FROM prediction_log pl
            JOIN (SELECT province, MAX(predicted_at_utc) AS latest FROM prediction_log GROUP BY province) l
              ON pl.province = l.province AND pl.predicted_at_utc = l.latest
            ORDER BY pl.province, pl.target_time_utc
        """)
        now_utc = pd.Timestamp.now(tz="UTC")
        peak_by_province = {}
        for province, target_time_utc, predicted_pm25 in cur.fetchall():
            target = pd.Timestamp(target_time_utc)
            if target <= now_utc:
                continue
            best = peak_by_province.get(province)
            if best is None or predicted_pm25 > best[1]:
                peak_by_province[province] = (target, predicted_pm25)

        forecast_by_province = {}
        if horizon > 0:
            cur.execute("""
                SELECT DISTINCT ON (province) province, target_time_utc, predicted_pm25, model_used
                FROM prediction_log
                WHERE horizon = %s
                ORDER BY province, predicted_at_utc DESC
            """, (horizon,))
            forecast_by_province = {
                province: (target_time_utc, predicted_pm25, model_used)
                for province, target_time_utc, predicted_pm25, model_used in cur.fetchall()
            }

        cur.close()
        conn.close()

        air4thai_all = get_air4thai_live_all()
        results = []
        for p in PROVINCE_REGISTRY:
            row = {
                "province_th": p["province_th"], "province_en": p["province_en"],
                "lat": p["lat"], "lon": p["lon"], "is_zero_shot": p["is_zero_shot"],
                "horizon": horizon,
                "current_pm25": None, "current_status": None, "current_recorded_at_th": None, "current_source": None,
                "forecast_pm25": None, "forecast_status": None,
                "forecast_target_time_th": None, "forecast_model_used": None,
                "peak_24h_pm25": None, "peak_24h_status": None, "peak_24h_time_th": None,
            }
            # ค่าตอนนี้บนหมุดใช้ Air4Thai ชุดเดียวกับการ์ด "PM2.5 ตอนนี้" (get_forecast/api_current_pm25) สองที่จะได้ตรงกัน
            # ถ้าใช้ latest_pm25 จาก notification_log (OpenAQ ของรอบพยากรณ์ล่าสุด) สีระดับจะไม่ตรงกับการ์ดบ่อย
            # ดึง Air4Thai ไม่ได้หรือไม่มีจังหวัดนี้ ใช้ค่าเดิมจาก notification_log
            live = air4thai_all.get(p["province_en"])
            current_snapshot = current_by_province.get(p["province_en"])
            if live is not None:
                row["current_pm25"] = round(live["pm25"], 1)
                row["current_status"] = pm25_status(live["pm25"])
                row["current_recorded_at_th"] = live["datetime_utc"].tz_convert("Asia/Bangkok").strftime("%Y-%m-%d %H:%M")
                row["current_source"] = "air4thai"
            elif current_snapshot is not None:
                row["current_source"] = "openaq"
                recorded_at_utc, latest_pm25 = current_snapshot
                row["current_pm25"] = round(float(latest_pm25), 1)
                row["current_status"] = pm25_status(latest_pm25)
                row["current_recorded_at_th"] = pd.Timestamp(recorded_at_utc).tz_convert("Asia/Bangkok").strftime("%Y-%m-%d %H:%M")

            forecast_snapshot = forecast_by_province.get(p["province_en"])
            if forecast_snapshot is not None:
                target_time_utc, predicted_pm25, model_used = forecast_snapshot
                row["forecast_pm25"] = round(float(predicted_pm25), 1)
                row["forecast_status"] = pm25_status(predicted_pm25)
                row["forecast_target_time_th"] = pd.Timestamp(target_time_utc).tz_convert("Asia/Bangkok").strftime("%Y-%m-%d %H:%M")
                row["forecast_model_used"] = model_used

            peak = peak_by_province.get(p["province_en"])
            if peak is not None:
                peak_time, peak_pm25 = peak
                row["peak_24h_pm25"] = round(float(peak_pm25), 1)
                row["peak_24h_status"] = pm25_status(peak_pm25)
                row["peak_24h_time_th"] = peak_time.tz_convert("Asia/Bangkok").strftime("%Y-%m-%d %H:%M")

            results.append(row)

        return jsonify(results)
    except Exception as e:
        return _server_error(e)


@app.route("/api/forecast", methods=["GET"])
def api_forecast():
    try:
        province = resolve_province_from_request()
        # ไม่สร้างสรุปวันนี้ในคำขอนี้ (รอโมเดลภาษานาน) เก็บ context ไว้ หน้าเว็บเรียก /api/forecast/daily_summary ต่อเอง
        nlg_sink = []
        result = get_forecast(province, resolve_risk_group_from_session(), nlg_sink=nlg_sink)
        if nlg_sink:
            _remember_daily_nlg_context(nlg_sink[0])
        result["daily_summary_pending"] = daily_summary_pending(nlg_sink, result)
        log_target_latency(province, result["data_quality"])
        return jsonify(result)
    except InvalidRequestError as e:
        return jsonify({"error": str(e)}), 400
    except DataUnavailableError as e:
        return jsonify({"error": str(e), "data_unavailable": True}), 503
    except Exception as e:
        return _server_error(e)


@app.route("/api/forecast/daily_summary", methods=["GET"])
def api_forecast_daily_summary():
    """สรุปวันนี้ของจังหวัดและกลุ่มเสี่ยงของผู้ใช้ ถ้ายังไม่มีจะสร้างก่อนตอบ (รอโมเดลภาษา)

    ใช้ context ที่ /api/forecast เก็บไว้ ถ้าไม่มีหรือเก่าเกินจะไม่สร้าง คืนเท่าที่มีใน DB
    (รอบที่ข้อมูลเก่าหรือเป็นค่าประมาณไม่มี context จึงไม่สร้างสรุปจากรอบนั้น)"""
    try:
        province = resolve_province_from_request()
        risk_group = resolve_risk_group_from_session()
        ctx = _recent_daily_nlg_context(province)
        if ctx is not None:
            maybe_generate_daily_nlg(ctx["forecast"], ctx["feature_row"], risk_group, province, ctx["model_used"])
        return jsonify(_daily_summary_payload(risk_group, province))
    except InvalidRequestError as e:
        return jsonify({"error": str(e)}), 400
    except Exception as e:
        return _server_error(e)


SHAP_API_TOP_N = 5  # 5 อันพอให้เห็นทั้งปัจจัยที่ดันขึ้นและกดลง (การ์ดหน้าเว็บแบ่ง 2 ฝั่ง)


@app.route("/api/forecast/shap", methods=["GET"])
def api_forecast_shap():
    """อธิบายค่าพยากรณ์ของชั่วโมงที่เลือกบน Dashboard ด้วย SHAP ว่าปัจจัยไหนมีผล

    แยกออกจาก /api/forecast เพราะ SHAP คำนวณหนัก จึงคำนวณเฉพาะชั่วโมงที่ถูกกดดูจริง
    (สรุปวันนี้ใช้แค่ชั่วโมงเดียวเป็นตัวแทน ดู REP_HORIZON_FOR_SHAP)"""
    try:
        province = resolve_province_from_request()
        horizon = request.args.get("horizon", type=int)
        if horizon is None or not (1 <= horizon <= 24):
            return jsonify({"error": "horizon ต้องเป็นตัวเลข 1-24"}), 400

        ctx = build_live_feature_row(province)
        r2_lookup = fetch_rolling_r2_lookup(province)
        model_used = select_model(ctx["X_now"], horizon, province, r2_lookup, ctx["force_naive"])

        if model_used == MODEL_NAIVE:
            return jsonify({"model_used": model_used, "horizon": horizon, "factors": None})

        shap_pairs = get_shap_explanation(model_used, horizon, ctx["X_now"])
        factors = []
        for name, val in shap_pairs[:SHAP_API_TOP_N]:
            direction = "up" if val > 0 else "down"
            factors.append({
                "feature": name, "feature_th": _feature_name_th(name),
                "narrative_th": _factor_narrative_th(name, direction),
                "shap_value": round(float(val), 3), "direction": direction,
            })
        return jsonify({"model_used": model_used, "horizon": horizon, "factors": factors})
    except InvalidRequestError as e:
        return jsonify({"error": str(e)}), 400
    except DataUnavailableError as e:
        return jsonify({"error": str(e), "data_unavailable": True}), 503
    except Exception as e:
        return _server_error(e)


@app.route("/api/current_pm25", methods=["GET"])
def api_current_pm25():
    try:
        province = resolve_province_from_request()
        # ใช้ Air4Thai ก่อน (สดกว่า) ถ้าไม่ได้หรือไม่มีจังหวัดนี้ค่อยใช้ OpenAQ ข้างล่าง
        live = get_air4thai_live(province)
        if live is not None:
            return jsonify({
                "pm25": round(live["pm25"], 1),
                "datetime_th": live["datetime_utc"].tz_convert("Asia/Bangkok").strftime("%Y-%m-%d %H:%M"),
                "status": pm25_status(live["pm25"]),
            })

        df = get_recent_series(province, strict=True, max_age_s=TARGET_CACHE_TTL_S)
        if df is None or df.empty:
            return jsonify({"error": f"ไม่มีข้อมูล PM2.5 ล่าสุดของ {province} จาก OpenAQ (สถานีอาจขัดข้อง)",
                             "data_unavailable": True}), 503
        latest = df.iloc[-1]
        latest_time_th = pd.Timestamp(latest["datetime_utc"]).tz_convert("Asia/Bangkok")
        return jsonify({
            "pm25": round(float(latest["pm25"]), 1),
            "datetime_th": latest_time_th.strftime("%Y-%m-%d %H:%M"),
            "status": pm25_status(latest["pm25"]),
        })
    except InvalidRequestError as e:
        return jsonify({"error": str(e)}), 400
    except Exception as e:
        return _server_error(e)



NOTIF_SCAN_WINDOW = 500


# ระดับเปลี่ยน: กันไม่ให้ค่าที่แกว่งข้ามเส้นระหว่าง 2 ระดับไปมาทุกชั่วโมงเตือนซ้ำ
# scheduler รันชั่วโมงละครั้ง นับเป็นแถวจึงเท่ากับนับชั่วโมง
LEVEL_TRANSITION_DEBOUNCE_ROWS = 3


def _recent_levels(snapshots, start_idx, count):
    """ชื่อระดับ PM2.5 ของ snapshots[start_idx : start_idx+count] ใช้เช็ค debounce"""
    return {pm25_status(snapshots[j][1]) for j in range(start_idx, min(start_idx + count, len(snapshots)))}


def _level_transition_for(snapshots, idx):
    """ระดับของ snapshots[idx] เปลี่ยนจากแถวก่อนหน้าไหม (แถวก่อนหน้าคือ idx+1 เพราะเรียงจากใหม่ไปเก่า)

    คืน None ถ้าไม่มีแถวก่อนหน้า ระดับไม่เปลี่ยน หรือเปลี่ยนกลับไปเป็นระดับที่เพิ่งเจอเมื่อไม่กี่แถวก่อน (debounce)"""
    if idx + 1 >= len(snapshots):
        return None
    transition = level_transition(snapshots[idx][1], snapshots[idx + 1][1])
    if transition is None:
        return None
    recent = _recent_levels(snapshots, idx + 1, LEVEL_TRANSITION_DEBOUNCE_ROWS)
    if transition["to_level"] in recent:
        return None
    return transition


# กระดิ่งแสดง "ระดับเปลี่ยน" ในส่วนตอนนี้นานสุดกี่ชั่วโมง นับจากเวลาของข้อมูล
# ถ้าไม่จำกัด สถานีที่เงียบนานจะทำให้เรื่องเมื่อวานขึ้นเป็นตอนนี้ (ข้อมูล OpenAQ ช้าอยู่แล้ว 1-2 ชม.
# ผู้ใช้จึงเห็นป้ายนี้จริงราว 1-2 ชม.) ใช้กับกระดิ่งอย่างเดียว ประวัติและ Web Push ไม่ใช้ค่านี้
TRANSITION_DISPLAY_MAX_AGE_H = 3


def _current_transition_for_display(snapshots, now_utc=None):
    """การเปลี่ยนระดับของแถวล่าสุด สำหรับแสดงในส่วน "ตอนนี้" ของกระดิ่ง

    คืน None ถ้าไม่เปลี่ยน หรือเก่ากว่า TRANSITION_DISPLAY_MAX_AGE_H ชม. (แต่ยังดูได้ในประวัติ)
    now_utc ไว้ให้เทสกำหนดเวลาเอง"""
    if not snapshots:
        return None
    if now_utc is None:
        now_utc = pd.Timestamp.now(tz="UTC")
    age_h = (now_utc - pd.Timestamp(snapshots[0][0])).total_seconds() / 3600
    if age_h > TRANSITION_DISPLAY_MAX_AGE_H:
        return None
    return _level_transition_for(snapshots, 0)


def latest_level_transition(province, now_utc=None):
    """การเปลี่ยนระดับรอบล่าสุดของจังหวัดนี้จาก notification_log
    ใช้กฎ debounce เดียวกับ /api/notifications/status และ Web Push

    ส่งไปกับ /api/forecast ให้กระดิ่งของ guest แสดงได้เหมือนคนที่ล็อกอิน
    แสดงเฉพาะที่ไม่เก่ากว่า TRANSITION_DISPLAY_MAX_AGE_H ชม.
    คืน None ถ้าไม่เปลี่ยน เก่าเกิน หรือ query พัง ต้องไม่ทำให้ /api/forecast ล้ม"""
    try:
        conn = get_db_connection()
        try:
            cur = conn.cursor()
            cur.execute(
                "SELECT recorded_at_utc, latest_pm25 FROM notification_log "
                "WHERE province = %s ORDER BY recorded_at_utc DESC LIMIT %s",
                (province, 1 + LEVEL_TRANSITION_DEBOUNCE_ROWS),
            )
            snapshots = cur.fetchall()
            cur.close()
        finally:
            conn.close()
        return _current_transition_for_display(snapshots, now_utc=now_utc)
    except Exception as e:
        print(f"[forecast] อ่าน transition ไม่สำเร็จ ({type(e).__name__})")
        return None


def _station_silence_for(recorded_at_utc, now_utc=None):
    """เช็คว่าสถานีเงียบนานผิดปกติไหม คืน (stale_hours, data_stale) โดยเทียบกับ TARGET_STALE_HOURS

    now_utc ไว้ให้เทสกำหนดเวลาเอง ปกติใช้เวลาตอนเรียก"""
    if now_utc is None:
        now_utc = pd.Timestamp.now(tz="UTC")
    stale_hours = (now_utc - pd.Timestamp(recorded_at_utc)).total_seconds() / 3600
    return stale_hours, stale_hours > TARGET_STALE_HOURS


def _horizon_display_time(recorded_at_utc, horizon):
    """เวลาที่จะโชว์ผู้ใช้สำหรับ horizon นี้

    นับจาก recorded_at_utc แล้วบวก OPENAQ_DISPLAY_LABEL_SHIFT_H วิธีเดียวกับ forecast[].display_time
    ใน get_forecast() เวลาจะได้ตรงกับกราฟหลัก"""
    t = pd.Timestamp(recorded_at_utc) + pd.Timedelta(hours=horizon + OPENAQ_DISPLAY_LABEL_SHIFT_H)
    return t.tz_convert("Asia/Bangkok").strftime("%H:%M")


def risk_alert_for(current_at_risk, risk_horizons, display_time_for):
    """สร้างคำเตือนฝุ่นสูงก้อนเดียว ใช้ร่วมกันทั้ง /api/forecast, /api/notifications/status และ Web Push
    ข้อความจะได้ตรงกันทุกที่ และบอกว่าเกินสำหรับใคร ตั้งแต่เมื่อไหร่ถึงเมื่อไหร่

    display_time_for(h) คืนเวลา "HH:MM" ของ horizon h รับเป็นฟังก์ชันเพราะแต่ละ endpoint คิดเวลาไม่เหมือนกัน

    คืน None ถ้าไม่เสี่ยงทั้งตอนนี้และใน 24 ชม. ข้างหน้า ถ้าเสี่ยงคืน dict:
      now: ตอนนี้เกินระดับปลอดภัยของกลุ่มแล้ว
      start_horizon / start_display_time: ชั่วโมงแรกที่จะเกิน (None ถ้าเกินอยู่แล้วตอนนี้)
      until_horizon / until_display_time: ชั่วโมงสุดท้ายที่ยังเกินต่อเนื่องจากตอนเริ่ม
        (None ถ้าเกินแค่ตอนนี้ แล้วชั่วโมงหน้าไม่เกินแล้ว)
      through_window_end: เกินยาวไปถึงชั่วโมงที่ 24 (แสดงเป็น ตลอด 24 ชม. ข้างหน้า)
      start_tomorrow / until_tomorrow: เวลาเริ่ม/จบของช่วงแรกเป็นของพรุ่งนี้ (ข้ามเที่ยงคืน)
      later_periods: ช่วงเสี่ยงอื่นที่มาหลังช่วงแรก list ของ
        {start_display_time, end_display_time (None ถ้าชั่วโมงเดียว), start_tomorrow, end_tomorrow}"""
    hs = set(risk_horizons)
    if not current_at_risk and not hs:
        return None
    start = 0 if current_at_risk else min(hs)
    end = start
    nxt = start + 1
    while nxt in hs:
        end = nxt
        nxt += 1

    # display_time เป็นชั่วโมงเต็มเรียงกัน h=1 คือชั่วโมงถัดจากฐาน ข้ามเที่ยงคืนเมื่อ ชั่วโมงฐาน + h >= 24
    base_hour = (int(display_time_for(1)[:2]) - 1) % 24 if hs else 0

    def is_tomorrow(h):
        return base_hour + h >= 24

    groups = []
    for h in sorted(hs):
        if groups and h == groups[-1][1] + 1:
            groups[-1][1] = h
        else:
            groups.append([h, h])
    later_periods = [
        {
            "start_display_time": display_time_for(g_start),
            "end_display_time": display_time_for(g_end) if g_end != g_start else None,
            "start_tomorrow": is_tomorrow(g_start),
            "end_tomorrow": is_tomorrow(g_end),
        }
        for g_start, g_end in groups if g_start > end
    ]
    return {
        "now": bool(current_at_risk),
        "start_horizon": start or None,
        "start_display_time": display_time_for(start) if start else None,
        "until_horizon": end or None,
        "until_display_time": display_time_for(end) if end else None,
        # ช่วงแรกข้ามเที่ยงคืนไหม หัวข้อจะได้บอกว่าเป็นของพรุ่งนี้
        "start_tomorrow": bool(start) and is_tomorrow(start),
        "until_tomorrow": bool(end) and is_tomorrow(end),
        "through_window_end": end == 24,
        "later_periods": later_periods,
    }


# คำเรียกกลุ่มเสี่ยงที่ขึ้นต้นข้อความเตือน ("{who} ควรระวังฝุ่นตอนนี้") หน้าเว็บมีตารางเดียวกันใน notifications.js
# กลุ่มทั่วไปใช้คำว่า "ทุกคน"
_RISK_WHO_TH = {"ทั่วไป": "ทุกคน", "เด็ก-ผู้สูงอายุ": "เด็กและผู้สูงอายุ", "มีโรคประจำตัว": "ผู้มีโรคประจำตัว"}


def risk_alert_text_th(alert, risk_group):
    """หัวข้อกับบรรทัดรองภาษาไทยของ risk_alert ใช้กับ Web Push

    ต้องตรงกับ buildRiskAlert() ใน frontend/src/notifications.js ซึ่งเขียนซ้ำไว้ด้วยมือ
    เพราะ JS กับ Python ใช้โค้ดร่วมกันไม่ได้ แก้ที่หนึ่งต้องแก้อีกที่ด้วย

    ช่วงเสี่ยงอื่นหลังช่วงแรก (later_periods) push ไม่มีที่แสดงเป็นป้ายเวลาแบบในแอป
    จึงต่อท้ายบรรทัดรองเป็นจำนวนช่วงแทน"""
    title, sub = _risk_alert_main_text_th(alert, risk_group)
    n_later = len(alert.get("later_periods") or [])
    if n_later:
        sub = f"{sub} หลังจากนั้นยังมีอีก {n_later} ช่วง"
    return title, sub


def _day_th(tomorrow):
    return "พรุ่งนี้ " if tomorrow else "วันนี้ "


def _risk_alert_main_text_th(alert, risk_group):
    who = _RISK_WHO_TH.get(risk_group, _RISK_WHO_TH["ทั่วไป"])
    if alert["now"]:
        title = f"{who} ควรระวังฝุ่นตอนนี้"
        if alert["through_window_end"]:
            sub = "คาดว่าจะสูงแบบนี้ตลอด 24 ชม. ข้างหน้า"
        elif alert["until_display_time"]:
            sub = f"คาดว่าจะสูงแบบนี้ไปจนถึงประมาณ {_day_th(alert.get('until_tomorrow'))}{alert['until_display_time']} น."
        else:
            sub = "คาดว่าจะลดลงภายในชั่วโมงหน้า"
        return title, sub
    # ยังไม่เกินตอนนี้: หัวข้อบอกว่าระวังเมื่อไร บรรทัดรองบอกว่าสูงอยู่นานเท่าไร
    # ไม่ใส่ "อีก N ชม." เพราะหัวข้อบอกเวลาอยู่แล้ว ตัวเลขสองชุดอ่านแล้วสับสน
    # เวลาเริ่มบอก "วันนี้"/"พรุ่งนี้" เสมอ เวลาจบใส่ "พรุ่งนี้" เฉพาะเมื่อช่วงข้ามเที่ยงคืน
    start_tmr = bool(alert.get("start_tomorrow"))
    start = _day_th(start_tmr) + alert["start_display_time"]
    until = alert["until_display_time"]
    if until and alert.get("until_tomorrow") and not start_tmr:
        until = _day_th(True) + until
    hours = alert["until_horizon"] - alert["start_horizon"] + 1
    if alert["through_window_end"]:
        # เกินต่อเนื่องไปถึงชั่วโมงสุดท้ายที่พยากรณ์ ไม่รู้เวลาจบ จึงบอกว่า "อย่างน้อย"
        return f"{who} ควรระวังฝุ่นตั้งแต่ {start} น. เป็นต้นไป", f"ฝุ่นจะสูงต่อเนื่องอย่างน้อย {hours} ชั่วโมง"
    if hours == 1:
        return f"{who} ควรระวังฝุ่นช่วง {start} น.", "ฝุ่นจะสูงอยู่ประมาณ 1 ชั่วโมง"
    return f"{who} ควรระวังฝุ่นช่วง {start}–{until} น.", f"ฝุ่นจะสูงอยู่ประมาณ {hours} ชั่วโมง"


def _imminent_risk_for(horizon_rows, risk_group, recorded_at_utc):
    """เช็คว่าใกล้ถึงช่วงเสี่ยงหรือยัง จาก horizon_rows ที่ query มาแล้ว (ไม่ query ใหม่)

    คืน (risk_horizons, fallback_horizons, risk_imminent, min_risk_horizon,
    min_risk_horizon_pm25, min_risk_horizon_display_time)"""
    risk_horizons = sorted(h for h, pred, model_used in horizon_rows if is_horizon_at_risk(pred, risk_group))
    fallback_horizons = sorted(h for h, _, model_used in horizon_rows if model_used == MODEL_NAIVE)
    pm25_by_horizon = {h: pred for h, pred, _ in horizon_rows}
    min_risk_horizon = min(risk_horizons) if risk_horizons else None
    risk_imminent = min_risk_horizon is not None and min_risk_horizon <= IMMINENT_HORIZON_H
    min_risk_horizon_pm25 = pm25_by_horizon.get(min_risk_horizon) if min_risk_horizon is not None else None
    min_risk_horizon_display_time = (
        _horizon_display_time(recorded_at_utc, min_risk_horizon) if min_risk_horizon is not None else None
    )
    return (risk_horizons, fallback_horizons, risk_imminent, min_risk_horizon, min_risk_horizon_pm25,
            min_risk_horizon_display_time)


# ===== Web Push notifications =====
# ส่งผ่าน VAPID ตามมาตรฐาน Web Push เก็บ subscription ใน push_subscriptions (ใช้ endpoint ระบุเครื่อง)
# payload เป็น JSON {title, body, tag, url} ไปรับที่ push handler ใน frontend/src/sw.js

def send_push(endpoint, p256dh, auth, title, body, tag, url="/notifications", info=None):
    """ส่ง push หนึ่งครั้ง คืน True ถ้าสำเร็จ

    ถ้า subscription หมดอายุ (404/410) จะลบแถวนั้นทิ้งแล้วคืน False ไม่โยน error ออกไป
    เพราะคนเรียกคือ scheduler ที่วนส่งหลายเครื่องต่อรอบ เครื่องเดียวพังไม่ควรทำให้ทั้งรอบพัง

    info: ถ้าส่ง dict มา จะเติม status_code กับ error_type ให้เอาไปลง push_log
    เก็บแค่ status code กับชื่อ exception ไม่เก็บข้อความ error เต็มๆ เพราะอาจมี URL ของ endpoint ติดมา"""
    if info is None:
        info = {}
    info.setdefault("status_code", None)
    info.setdefault("error_type", None)
    try:
        webpush(
            subscription_info={"endpoint": endpoint, "keys": {"p256dh": p256dh, "auth": auth}},
            data=json.dumps({"title": title, "body": body, "tag": tag, "url": url}),
            vapid_private_key=VAPID_PRIVATE_KEY_PATH,
            vapid_claims={"sub": VAPID_CLAIMS_SUB},
            # ttl=0 ซึ่งเป็นค่าเริ่มต้นของ pywebpush ใช้กับ WNS ไม่ได้ (notify.windows.com ที่ Chrome/Edge บน Windows ใช้)
            # WNS จะตอบ 400 "Ttl value conflicts with X-WNS-Cache-Policy." ทุกครั้ง FCM/APNs รับ 0 ได้
            # แต่ตั้งเป็นค่าบวกไว้เลยจะได้ใช้ได้ทุกที่
            ttl=60,
        )
        return True
    except WebPushException as e:
        info["error_type"] = type(e).__name__
        info["status_code"] = e.response.status_code if e.response is not None else None
        if e.response is not None and e.response.status_code in (404, 410):
            conn = get_db_connection()
            cur = conn.cursor()
            cur.execute("DELETE FROM push_subscriptions WHERE endpoint = %s", (endpoint,))
            conn.commit()
            cur.close()
            conn.close()
        else:
            print(f"[push] ส่งไม่สำเร็จ ({endpoint[:40]}...): {e}")
        return False
    except Exception as e:
        # error อื่นที่ไม่ใช่ WebPushException เช่นเน็ตหลุดหรือ timeout ต้องไม่หลุดออกไป ไม่งั้นเครื่องที่เหลือ
        # ของจังหวัดนั้นจะไม่ได้ส่งทั้งรอบ คืน False แล้วลองใหม่รอบหน้า
        info["error_type"] = type(e).__name__
        print(f"[push] ส่งไม่สำเร็จ ({type(e).__name__})")
        return False


def push_click_url(province):
    """ลิงก์ที่เปิดเมื่อกด push แนบจังหวัดของ push ไปด้วย หน้าที่เปิดจะได้แสดงจังหวัดเดียวกับ push"""
    return f"/notifications?province={quote(province, safe='')}"


def _insert_push_log(row):
    """INSERT หนึ่งแถวลง push_log แยกออกมาจาก log_push() เพื่อให้เทสจำลองว่า log พังได้"""
    conn = get_db_connection()
    try:
        cur = conn.cursor()
        cur.execute(
            """INSERT INTO push_log
               (sent_at_utc, source, province, subscription_id, user_id, risk_group, condition, dedup_value,
                title, body, recorded_at_utc, success, status_code, error_type)
               VALUES (%(sent_at_utc)s, %(source)s, %(province)s, %(subscription_id)s, %(user_id)s, %(risk_group)s,
                       %(condition)s, %(dedup_value)s, %(title)s, %(body)s, %(recorded_at_utc)s, %(success)s,
                       %(status_code)s, %(error_type)s)""",
            row,
        )
        conn.commit()
        cur.close()
    finally:
        conn.close()


def log_push(source, province, condition, title, body, success, subscription_id=None, user_id=None,
             risk_group=None, dedup_value=None, recorded_at_utc=None, status_code=None, error_type=None):
    """บันทึกการส่ง push หนึ่งครั้งลง push_log

    เปิด connection ใหม่ของตัวเองทุกครั้ง ถ้าใช้ connection เดียวกับ dispatch_push_for_province()
    แล้ว INSERT พัง Postgres จะยกเลิกทั้ง transaction ทำให้ UPDATE dedup_state ที่ตามมาพังไปด้วย
    ห่อ try/except ไว้ทั้งหมด log ไม่สำเร็จต้องไม่ทำให้การส่ง push หรือรอบ scheduler ล้ม"""
    try:
        _insert_push_log({
            "sent_at_utc": pd.Timestamp.now(tz="UTC").isoformat(),
            "source": source, "province": province, "subscription_id": subscription_id, "user_id": user_id,
            "risk_group": risk_group, "condition": condition, "dedup_value": dedup_value,
            "title": title, "body": body,
            "recorded_at_utc": str(recorded_at_utc) if recorded_at_utc is not None else None,
            "success": bool(success), "status_code": status_code, "error_type": error_type,
        })
    except Exception as e:
        print(f"[push] บันทึก push_log ไม่สำเร็จ ({type(e).__name__})")


def _push_payload_for(condition, risk_group, transition, min_risk_horizon, min_risk_horizon_pm25,
                       min_risk_horizon_display_time, latest_pm25, trend_period, stale_hours, risk_alert=None,
                       trend_day=None):
    """title กับ body ของ push ตามเงื่อนไข

    ข้อความต้องเหมือนใน frontend/src/notifications.js ทุกตัวอักษร เขียนซ้ำเป็น Python ด้วยมือ
    เพราะ JS กับ Python ใช้โค้ดร่วมกันไม่ได้"""
    if condition == "threshold":
        # ข้อความเดียวกับแบนเนอร์หน้าแรกและกระดิ่ง (risk_alert_text_th)
        # ไม่มีหมายเหตุ "ค่าพยากรณ์อาจต่ำกว่าความจริง" เพราะ push มีที่จำกัด หมายเหตุนั้นอยู่ในแอป
        if risk_alert is None:  # ผู้เรียกแบบเก่าที่ไม่ได้ส่ง risk_alert มา (เช่นสคริปต์ทดสอบ) ใช้ข้อความทั่วไป
            who = _RISK_WHO_TH.get(risk_group, _RISK_WHO_TH["ทั่วไป"])
            return "แจ้งเตือนคุณภาพอากาศ", f"{who} ควรระวังฝุ่น"
        title, sub = risk_alert_text_th(risk_alert, risk_group)
        return "แจ้งเตือนคุณภาพอากาศ", f"{title} — {sub}"
    if condition == "transition":
        direction_word = "แย่ลง" if transition["direction"] == "worse" else "ดีขึ้น"
        magnitude = "มาก" if transition["levels_moved"] >= 2 else "เล็กน้อย"
        return "ระดับคุณภาพอากาศเปลี่ยน", (
            f'อากาศ{direction_word}{magnitude} จาก {transition["from_level"]} เป็น {transition["to_level"]} '
            f'({transition["to_pm25"]} µg/m³)'
        )
    if condition == "imminent":
        who = _RISK_WHO_TH.get(risk_group, _RISK_WHO_TH["ทั่วไป"])
        return "ใกล้ถึงช่วงเสี่ยงแล้ว", (
            f"{who} ควรระวังฝุ่นตั้งแต่ {min_risk_horizon_display_time} น. (อีก {min_risk_horizon} ชม.) "
            f"คาดการณ์ {min_risk_horizon_pm25} µg/m³"
        )
    if condition == "trend":
        return "แนวโน้มฝุ่นดีขึ้น", improving_trend_text_th(trend_period, trend_day)
    if condition == "silence":
        return "ไม่มีข้อมูลสถานีใหม่", f"ไม่มีข้อมูลสถานีใหม่มา {round(stale_hours)} ชั่วโมงแล้ว"
    return "แจ้งเตือนคุณภาพอากาศ", ""


def _push_imminent_value(current_at_risk, risk_imminent):
    """ค่า dedup ของ push "ใกล้ถึงช่วงเสี่ยงแล้ว"

    - ใช้ค่าคงที่ "active" แทนเลข horizon ไม่งั้นพอ 'อีก 2 ชม.' กลายเป็น 'อีก 1 ชม.' จะนับเป็นค่าใหม่แล้วส่งซ้ำ
      จึงส่งครั้งเดียวต่อช่วง และล้างค่าเมื่อพยากรณ์ไม่มีช่วงเสี่ยงใน 2 ชม. แล้ว
    - ถ้าตอนนี้ฝุ่นเกินอยู่แล้วจะไม่ส่ง เพราะ push "ควรระวังฝุ่นตอนนี้" บอกไปแล้ว
      ส่ง "ตั้งแต่ … (อีก 1 ชม.)" ตามมาอีกจะซ้ำและขัดกันเอง"""
    return "active" if (risk_imminent and not current_at_risk) else None


def _imminent_redundant(prev_threshold_state, threshold_value):
    """True ถ้ารอบนี้กำลังจะส่ง push "threshold" เป็นครั้งแรกของช่วงเสี่ยงนี้

    กรณีนี้ไม่ต้องส่ง "ใกล้ถึงช่วงเสี่ยงแล้ว" ในรอบเดียวกัน เพราะข้อความ threshold บอก
    "ตั้งแต่ HH:MM (อีก N ชม.)" อยู่แล้ว imminent มีประโยชน์ตอนที่เตือนล่วงหน้าไปนานแล้ว
    และใกล้ถึงเวลาจริง"""
    return threshold_value is not None and prev_threshold_state != threshold_value


def dispatch_push_for_province(province, now_utc=None):
    """ตัดสินว่าจะส่ง push อะไรให้แต่ละเครื่องที่สมัครจังหวัดนี้ไว้ แล้วส่ง

    scheduled_forecast_job() เรียกทุกชั่วโมงทุกจังหวัด ไม่ได้เรียกจาก get_forecast() ตอนมีคนเปิดหน้าเว็บ
    อ่าน notification_log กับ prediction_log เอง (query เดียวกับ api_notifications_status())
    จึงไม่ต้องแก้ signature ของ get_forecast()

    now_utc: ไว้ให้เทสกำหนดเวลาเอง (ส่งต่อให้ _station_silence_for()) ปกติใช้เวลาตอนเรียก

    การกันส่งซ้ำ (dedup):
    - threshold กับ silence เก็บค่าคงที่ "active" ไม่เก็บค่าดิบอย่าง pm25 หรือ stale_hours
      เพราะสองเงื่อนไขนี้ค้างได้หลายชั่วโมง ถ้าเก็บค่าดิบ ค่าขยับนิดเดียวก็จะส่งซ้ำทุกชั่วโมง
    - transition กลับเป็น None เองหลังผ่านไป 1 ชม. (ดู _level_transition_for)
    - imminent ใช้ "active" เหมือนกัน (ดู _push_imminent_value)
    - trend เก็บชื่อช่วงเวลาจริงได้ เพราะวันหนึ่งเปลี่ยนแค่ไม่กี่ครั้ง"""
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute(
        "SELECT id, endpoint, p256dh, auth, user_id, push_dedup_state FROM push_subscriptions WHERE province = %s",
        (province,),
    )
    subscriptions = cur.fetchall()
    if not subscriptions:
        cur.close()
        conn.close()
        return

    cur.execute(
        "SELECT recorded_at_utc, latest_pm25, trend_direction, trend_period FROM notification_log "
        "WHERE province = %s ORDER BY recorded_at_utc DESC LIMIT %s",
        (province, 1 + LEVEL_TRANSITION_DEBOUNCE_ROWS),
    )
    snapshots = cur.fetchall()
    if not snapshots:
        cur.close()
        conn.close()
        return

    recorded_at_utc, latest_pm25, trend_direction, trend_period = snapshots[0]
    transition = _level_transition_for(snapshots, 0)
    stale_hours, _data_stale = _station_silence_for(recorded_at_utc, now_utc=now_utc)
    transition_value = f'{transition["from_level"]}->{transition["to_level"]}' if transition else None
    trend_value = trend_period if trend_direction == "down" else None

    cur.execute(
        "SELECT horizon, predicted_pm25, model_used FROM prediction_log "
        "WHERE predicted_at_utc = %s AND province = %s",
        (recorded_at_utc, province),
    )
    horizon_rows = cur.fetchall()

    for sub_id, endpoint, p256dh, auth, user_id, dedup_state in subscriptions:
        risk_group = "ทั่วไป"
        if user_id is not None:
            user = get_user_by_id(user_id)
            if user is not None:
                risk_group = user["risk_group"]

        (risk_horizons, _fallback_horizons, risk_imminent, min_risk_horizon, min_risk_horizon_pm25,
         min_risk_horizon_display_time) = _imminent_risk_for(horizon_rows, risk_group, recorded_at_utc)
        current_at_risk = is_current_at_risk(latest_pm25, risk_group)
        threshold_value = "active" if (current_at_risk or bool(risk_horizons)) else None
        risk_alert = risk_alert_for(current_at_risk, risk_horizons,
                                    lambda h: _horizon_display_time(recorded_at_utc, h))
        imminent_value = _push_imminent_value(current_at_risk, risk_imminent)

        # ช่วงที่ฝุ่นจะลดลงยังเกินเกณฑ์ของกลุ่มนี้ ไม่ส่ง "แนวโน้มฝุ่นดีขึ้น" ข่าวดีที่ยังอันตรายอยู่
        # ทำให้เข้าใจผิดว่าปลอดภัย คำเตือน threshold บอกเรื่องฝุ่นสูงไว้แล้ว
        trend_event = None if trend_period_at_risk(recorded_at_utc, trend_period, risk_horizons) else trend_value
        events = {
            "threshold": threshold_value,
            "transition": transition_value,
            "imminent": imminent_value,
            "trend": trend_event,
            # "silence" (สถานีเงียบเกิน TARGET_STALE_HOURS) เตือนแค่ในแอป ไม่ส่ง push
        }

        new_state = dict(dedup_state or {})
        changed = False
        imminent_redundant = _imminent_redundant(new_state.get("threshold"), threshold_value)
        for key, value in events.items():
            if new_state.get(key) == value:
                continue
            if value is None:
                new_state[key] = value  # เงื่อนไขหายไปแล้ว แค่ล้าง state ไม่ต้องส่ง
                changed = True
                continue
            if key == "imminent" and imminent_redundant:
                # threshold รอบนี้บอกเวลาเริ่มไปแล้ว จด imminent ว่าส่งแล้วโดยไม่ส่งจริง
                # ไม่งั้นชั่วโมงหน้าที่ยังอยู่ใน 2 ชม. จะส่งซ้ำ
                new_state[key] = value
                changed = True
                continue
            title, body = _push_payload_for(
                key, risk_group, transition, min_risk_horizon, min_risk_horizon_pm25,
                min_risk_horizon_display_time, latest_pm25, trend_period, stale_hours, risk_alert,
                trend_day=trend_day_info(recorded_at_utc, trend_period),
            )
            # อัปเดต state เฉพาะตอนส่งสำเร็จ ถ้าพลาด (เน็ตหรือ push service มีปัญหาชั่วคราว)
            # ให้ลองใหม่รอบหน้า ไม่ใช่เงียบหายไปเลย
            send_info = {}
            ok = send_push(endpoint, p256dh, auth, title, body, key, url=push_click_url(province), info=send_info)
            log_push(
                "scheduler", province, key, title, body, ok, subscription_id=sub_id, user_id=user_id,
                risk_group=risk_group, dedup_value=value, recorded_at_utc=recorded_at_utc,
                status_code=send_info.get("status_code"), error_type=send_info.get("error_type"),
            )
            if ok:
                new_state[key] = value
                changed = True

        if changed:
            cur2 = conn.cursor()
            cur2.execute(
                "UPDATE push_subscriptions SET push_dedup_state = %s::jsonb WHERE id = %s",
                (json.dumps(new_state), sub_id),
            )
            conn.commit()
            cur2.close()

    cur.close()
    conn.close()


@app.route("/api/push/vapid-public-key", methods=["GET"])
def api_push_vapid_public_key():
    return jsonify({"public_key": VAPID_PUBLIC_KEY})


@app.route("/api/push/subscribe", methods=["POST"])
def api_push_subscribe():
    try:
        data = request.get_json(silent=True) or {}
        endpoint = str(data.get("endpoint", "")).strip()
        keys = data.get("keys") or {}
        p256dh = str(keys.get("p256dh", "")).strip()
        auth = str(keys.get("auth", "")).strip()
        province = str(data.get("province", "")).strip()

        if not endpoint or not p256dh or not auth:
            return jsonify({"error": "ข้อมูล subscription ไม่ครบ"}), 400
        if province not in PROVINCES_BY_SLUG:
            return jsonify({"error": "ไม่พบจังหวัดนี้"}), 400

        user_id = session.get("user_id")  # None = guest ไม่บังคับ login เหมือน /api/notifications
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute(
            """INSERT INTO push_subscriptions (endpoint, p256dh, auth, user_id, province, created_at, push_dedup_state)
               VALUES (%s, %s, %s, %s, %s, %s, '{}'::jsonb)
               ON CONFLICT (endpoint) DO UPDATE SET
                 p256dh = EXCLUDED.p256dh, auth = EXCLUDED.auth, user_id = EXCLUDED.user_id,
                 province = EXCLUDED.province, push_dedup_state = '{}'::jsonb""",
            (endpoint, p256dh, auth, user_id, province, pd.Timestamp.now(tz="UTC").isoformat()),
        )
        conn.commit()
        cur.close()
        conn.close()
        return jsonify({"ok": True}), 201
    except Exception as e:
        return _server_error(e)


@app.route("/api/push/status", methods=["POST"])
def api_push_status():
    """บอกว่า subscription ของเครื่องนี้ตั้งจังหวัดไว้ที่ไหน หน้าตั้งค่าแสดงค่านี้ ไม่ใช่จังหวัดที่กำลังดูอยู่

    ใช้ POST แทน GET เพื่อไม่ให้ endpoint ของ push service ไปอยู่ใน query string หรือ access log
    ไม่บังคับ login เหมือน /api/push/subscribe เพราะ endpoint ก็ระบุเครื่องได้อยู่แล้ว"""
    try:
        data = request.get_json(silent=True) or {}
        endpoint = str(data.get("endpoint", "")).strip()
        if not endpoint:
            return jsonify({"error": "ไม่มี endpoint"}), 400
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("SELECT province FROM push_subscriptions WHERE endpoint = %s", (endpoint,))
        row = cur.fetchone()
        cur.close()
        conn.close()
        if row is None:
            return jsonify({"subscribed": False, "province": None}), 200
        return jsonify({"subscribed": True, "province": row[0]}), 200
    except Exception as e:
        return _server_error(e)


def move_push_subscriptions_with_home(user_id, old_home, new_home):
    """เมื่อผู้ใช้เปลี่ยนจังหวัดหลัก ย้าย push ของทุกเครื่องในบัญชีไปจังหวัดใหม่ด้วย

    ย้ายเฉพาะเครื่องที่ยังตั้งไว้ที่จังหวัดหลักเดิม (province = old_home) ถ้าผู้ใช้เลือกจังหวัดแจ้งเตือน
    เป็นจังหวัดอื่นไว้เองในหน้าตั้งค่า จะไม่ไปทับ และล้าง push_dedup_state เหมือนตอนสมัครใหม่
    ห่อ try/except ไว้ ถ้าย้ายไม่สำเร็จต้องไม่ทำให้การบันทึกโปรไฟล์ล้ม"""
    try:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute(
            """UPDATE push_subscriptions SET province = %s, push_dedup_state = '{}'::jsonb
               WHERE user_id = %s AND province = %s""",
            (new_home, user_id, old_home),
        )
        moved = cur.rowcount
        conn.commit()
        cur.close()
        conn.close()
        if moved:
            print(f"[push] moved {moved} subscription(s) of user {user_id}: {old_home} -> {new_home}")
    except Exception as e:
        print(f"[push] move subscriptions failed for user {user_id}: {type(e).__name__}")


@app.route("/api/push/link-user", methods=["POST"])
def api_push_link_user():
    """ผูก subscription ของเครื่องนี้กับผู้ใช้ที่ล็อกอินอยู่ หรือ null ถ้าเป็น guest

    หน้าเว็บเรียกหลัง login, register, logout และตอนเปิดแอป push จะได้ใช้เกณฑ์ของกลุ่มเสี่ยงตามบัญชีปัจจุบัน
    ถ้าผูกแค่ตอนกดเปิดแจ้งเตือน คนที่เปิดตอนเป็น guest แล้วค่อยล็อกอินจะได้เกณฑ์ทั่วไป (37.5) ตลอด

    ไม่ล้าง push_dedup_state เพราะเงื่อนไขที่กลุ่มใหม่เข้าเกณฑ์แต่กลุ่มเดิมไม่เข้า ค่ายังเป็น None อยู่แล้ว
    รอบหน้าก็จะส่งเอง ส่วนอันที่ส่งไปแล้วก็ไม่ควรส่งซ้ำ
    ใช้ POST ด้วยเหตุผลเดียวกับ /api/push/status"""
    try:
        data = request.get_json(silent=True) or {}
        endpoint = str(data.get("endpoint", "")).strip()
        if not endpoint:
            return jsonify({"error": "ไม่มี endpoint"}), 400
        user_id = session.get("user_id")
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute(
            "UPDATE push_subscriptions SET user_id = %s WHERE endpoint = %s AND user_id IS DISTINCT FROM %s",
            (user_id, endpoint, user_id),
        )
        updated = cur.rowcount
        conn.commit()
        cur.close()
        conn.close()
        return jsonify({"ok": True, "updated": updated}), 200
    except Exception as e:
        return _server_error(e)


@app.route("/api/push/unsubscribe", methods=["POST"])
def api_push_unsubscribe():
    try:
        data = request.get_json(silent=True) or {}
        endpoint = str(data.get("endpoint", "")).strip()
        if endpoint:
            conn = get_db_connection()
            cur = conn.cursor()
            cur.execute("DELETE FROM push_subscriptions WHERE endpoint = %s", (endpoint,))
            conn.commit()
            cur.close()
            conn.close()
        return jsonify({"ok": True}), 200  # ตอบ ok เสมอ ถึงไม่มีแถวให้ลบก็ตาม
    except Exception as e:
        return _server_error(e)


@app.route("/api/push/test", methods=["POST"])
def api_push_test():
    """ส่ง push ทดสอบทันทีโดยไม่ต้องรอ scheduler ใช้ตอน dev เท่านั้น"""
    if not DEBUG:
        return jsonify({"error": "not available"}), 404
    try:
        data = request.get_json(silent=True) or {}
        endpoint = str(data.get("endpoint", "")).strip()
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("SELECT id, p256dh, auth, user_id, province FROM push_subscriptions WHERE endpoint = %s",
                    (endpoint,))
        row = cur.fetchone()
        cur.close()
        conn.close()
        if row is None:
            return jsonify({"error": "ไม่พบ subscription นี้"}), 404
        sub_id, p256dh, auth, user_id, sub_province = row
        title, body = "ทดสอบการแจ้งเตือน", "นี่คือข้อความทดสอบจากระบบพยากรณ์ PM2.5"
        send_info = {}
        ok = send_push(endpoint, p256dh, auth, title, body, "test", url=push_click_url(sub_province), info=send_info)
        log_push("test", sub_province, "test", title, body, ok, subscription_id=sub_id, user_id=user_id,
                 status_code=send_info.get("status_code"), error_type=send_info.get("error_type"))
        return jsonify({"ok": ok})
    except Exception as e:
        return _server_error(e)


@app.route("/api/notifications", methods=["GET"])
def api_notifications():
    try:
        province = resolve_province_from_request()
        risk_group = resolve_risk_group_from_session()
        limit = request.args.get("limit", default=20, type=int)
        limit = max(1, min(limit, 100))

        conn = get_db_connection()
        cur = conn.cursor()

        cur.execute(
            "SELECT recorded_at_utc, latest_pm25, trend_direction, trend_period FROM notification_log "
            "WHERE province = %s ORDER BY recorded_at_utc DESC LIMIT %s",
            (province, NOTIF_SCAN_WINDOW),
        )
        snapshots = cur.fetchall()

        results = []
        for i, (recorded_at_utc, latest_pm25, trend_direction, trend_period) in enumerate(snapshots):
            cur.execute(
                "SELECT horizon, predicted_pm25, model_used FROM prediction_log "
                "WHERE predicted_at_utc = %s AND province = %s",
                (recorded_at_utc, province),
            )
            horizon_rows = cur.fetchall()

            (risk_horizons, fallback_horizons, risk_imminent, min_risk_horizon, min_risk_horizon_pm25,
             min_risk_horizon_display_time) = _imminent_risk_for(horizon_rows, risk_group, recorded_at_utc)
            transition = _level_transition_for(snapshots, i)
            improving = trend_direction == "down"

            # โชว์แถวที่มีเรื่องน่าสนใจ (ระดับเปลี่ยน เสี่ยงจริง แนวโน้มดีขึ้น) ไม่ใช่แค่แถวที่เสี่ยง
            # เรื่องสถานีเงียบไม่เกี่ยวกับ endpoint นี้ (ดู api_notifications_status())
            current_at_risk = is_current_at_risk(latest_pm25, risk_group)
            if not (current_at_risk or risk_horizons or transition or improving):
                continue

            recorded_at_th = pd.Timestamp(recorded_at_utc).tz_convert("Asia/Bangkok")
            results.append({
                "recorded_at_th": recorded_at_th.strftime("%Y-%m-%d %H:%M"),
                "latest_pm25": round(float(latest_pm25), 1),
                "current_at_risk": current_at_risk,
                "risk_horizons": risk_horizons,
                "fallback_horizons": fallback_horizons,
                "risk_imminent": risk_imminent,
                "min_risk_horizon": min_risk_horizon,
                "min_risk_horizon_pm25": min_risk_horizon_pm25,
                "min_risk_horizon_display_time": min_risk_horizon_display_time,
                "transition": transition,
                "trend_direction": trend_direction,
                "trend_period": trend_period,
                "trend_day": trend_day_info(recorded_at_utc, trend_period),
                "trend_at_risk": trend_period_at_risk(recorded_at_utc, trend_period, risk_horizons),
            })
            if len(results) >= limit:
                break

        cur.close()
        conn.close()
        return jsonify(results)
    except InvalidRequestError as e:
        return jsonify({"error": str(e)}), 400
    except Exception as e:
        return _server_error(e)


@app.route("/api/notifications/status", methods=["GET"])
def api_notifications_status():
    try:
        province = resolve_province_from_request()
        risk_group = resolve_risk_group_from_session()

        conn = get_db_connection()
        cur = conn.cursor()
        # เอาแถวล่าสุด 1 แถว บวกย้อนหลังอีก LEVEL_TRANSITION_DEBOUNCE_ROWS แถว
        # ให้ _level_transition_for() เช็ค debounce ของแถวล่าสุดได้เหมือนใน api_notifications()
        cur.execute(
            "SELECT recorded_at_utc, latest_pm25, trend_direction, trend_period FROM notification_log "
            "WHERE province = %s ORDER BY recorded_at_utc DESC LIMIT %s",
            (province, 1 + LEVEL_TRANSITION_DEBOUNCE_ROWS),
        )
        snapshots = cur.fetchall()

        if not snapshots:
            cur.close()
            conn.close()
            return jsonify({
                "high_pollution_risk": False, "risk_horizons": [], "fallback_horizons": [],
                "risk_imminent": False, "min_risk_horizon": None, "min_risk_horizon_pm25": None,
                "min_risk_horizon_display_time": None,
                "transition": None, "trend_direction": None, "trend_period": None,
                "data_stale": None, "stale_hours": None,
                "current_pm25": None, "current_status": None, "recorded_at_th": None,
                "risk_group": risk_group,
            })

        recorded_at_utc, latest_pm25, trend_direction, trend_period = snapshots[0]
        cur.execute(
            "SELECT horizon, predicted_pm25, model_used FROM prediction_log "
            "WHERE predicted_at_utc = %s AND province = %s",
            (recorded_at_utc, province),
        )
        horizon_rows = cur.fetchall()
        cur.close()
        conn.close()

        (risk_horizons, fallback_horizons, risk_imminent, min_risk_horizon, min_risk_horizon_pm25,
         min_risk_horizon_display_time) = _imminent_risk_for(horizon_rows, risk_group, recorded_at_utc)
        # ใช้แค่ส่วนตอนนี้ของกระดิ่ง ตัดทิ้งเมื่อข้อมูลเก่ากว่า TRANSITION_DISPLAY_MAX_AGE_H
        transition = _current_transition_for_display(snapshots)
        high_pollution_risk = is_current_at_risk(latest_pm25, risk_group) or bool(risk_horizons)
        risk_alert = risk_alert_for(is_current_at_risk(latest_pm25, risk_group), risk_horizons,
                                    lambda h: _horizon_display_time(recorded_at_utc, h))
        recorded_at_th = pd.Timestamp(recorded_at_utc).tz_convert("Asia/Bangkok")

        # สถานีเงียบนานผิดปกติ: ดูจากช่องว่างของเวลา ไม่ต้องมีคอลัมน์ใหม่
        # เพราะช่วงที่ไม่ลง log (ข้อมูลเก่า เติมค่า หรือใช้ทางสำรอง) ก็คือช่วงที่ไม่มีแถวใหม่อยู่แล้ว
        stale_hours, data_stale = _station_silence_for(recorded_at_utc)

        return jsonify({
            "high_pollution_risk": high_pollution_risk,
            "risk_horizons": risk_horizons,
            "fallback_horizons": fallback_horizons,
            "risk_imminent": risk_imminent,
            "min_risk_horizon": min_risk_horizon,
            "min_risk_horizon_pm25": min_risk_horizon_pm25,
            "min_risk_horizon_display_time": min_risk_horizon_display_time,
            "risk_alert": risk_alert,
            "transition": transition,
            "trend_direction": trend_direction,
            "trend_period": trend_period,
            "trend_day": trend_day_info(recorded_at_utc, trend_period),
            "trend_at_risk": trend_period_at_risk(recorded_at_utc, trend_period, risk_horizons),
            "data_stale": data_stale,
            "stale_hours": round(stale_hours, 1),
            "current_pm25": round(float(latest_pm25), 1),
            "current_status": pm25_status(latest_pm25),
            "recorded_at_th": recorded_at_th.strftime("%Y-%m-%d %H:%M"),
            "risk_group": risk_group,
        })
    except InvalidRequestError as e:
        return jsonify({"error": str(e)}), 400
    except Exception as e:
        return _server_error(e)


# หน้าเปรียบเทียบ: scope=current นับเฉพาะรุ่นที่ deploy อยู่ (v3 + naive_fallback ตั้งแต่ v3 เริ่มลง log)
# และ live ล้วน ส่วน scope=all (ค่าเริ่มต้น) รวมทุกรุ่นตั้งแต่เริ่มเก็บ
# naive_fallback ไม่มีชื่อรุ่นติดมา จึงต้องตัดด้วยเวลา แถว v3 แถวแรกคือ 2026-09-19T13:00 UTC (ก่อนหน้านั้นเป็น v2)
COMPARISON_CURRENT_SINCE_UTC = "2026-09-19T13:00:00+00:00"
COMPARISON_MAX_DAYS = 90


def _comparison_scope_filter(scope, alias=""):
    """คืน (sql, params) สำหรับต่อท้าย WHERE ของ prediction_log ตาม scope ("all" = ไม่กรอง)
    alias: ชื่อย่อตารางเมื่อ query มี JOIN เช่น "p." """
    if scope == "all":
        return "", ()
    if scope == "current":
        a = alias
        return (f" AND {a}model_used IN (%s, %s, %s) AND {a}predicted_at_utc >= %s AND {a}source <> 'backfill'",
                (MODEL_LGB, MODEL_XGB, MODEL_NAIVE, COMPARISON_CURRENT_SINCE_UTC))
    raise InvalidRequestError("scope ต้องเป็น all/current")


def persistence_comparison(rows):
    """เทียบโมเดลกับ persistence (ทายว่าทุก horizon เท่ากับค่าตอนพยากรณ์) บนแถวชุดเดียวกัน

    rows: (horizon, predicted, actual, pm25_at_forecast) โดย pm25_at_forecast คือ latest_pm25 ใน
    notification_log ของรอบเดียวกัน เป็น None ได้ (แถวนั้นจะไม่ถูกนับ ทั้งสองฝั่ง ให้เทียบกันบนคู่เดียวกันเสมอ)
    คืน {"overall": {...}, "by_horizon": {h: {...}}} แต่ละอันมี n, model_mae, persistence_mae, improve_pct
    """
    def summarize(pairs):
        if not pairs:
            return {"n": 0, "model_mae": None, "persistence_mae": None, "improve_pct": None}
        model_mae = sum(abs(a - p) for p, a, _ in pairs) / len(pairs)
        pers_mae = sum(abs(a - now) for _, a, now in pairs) / len(pairs)
        improve = round(100 * (pers_mae - model_mae) / pers_mae, 1) if pers_mae > 0 else None
        return {"n": len(pairs), "model_mae": round(model_mae, 2), "persistence_mae": round(pers_mae, 2),
                "improve_pct": improve}

    all_pairs, by_h = [], {h: [] for h in range(1, 25)}
    for horizon, predicted, actual, now in rows:
        if actual is None or now is None:
            continue
        all_pairs.append((predicted, actual, now))
        by_h.setdefault(horizon, []).append((predicted, actual, now))
    return {"overall": summarize(all_pairs), "by_horizon": {h: summarize(v) for h, v in by_h.items()}}


# การ์ดเทียบ LGB กับ XGB บนชั่วโมงเดียวกัน (หน้า Compare) ต้องมีข้อมูลอย่างน้อยกี่วันที่ต่างกันถึงจะแสดงตัวเลข
# นับเป็นวัน ไม่นับเป็นคู่ เพราะ 1 รอบของ 1 จังหวัดให้ 24 คู่ที่สัมพันธ์กันสูงอยู่แล้ว
PAIRED_MIN_DAYS = 7


def paired_model_summary(rows, province):
    """สรุป MAE/coverage ของ LGB, XGB และค่าที่ routing ใช้จริง บนแถวชุดเดียวกันจาก prediction_shadow_log

    rows: (province, predicted_at_utc, lgb_p50, lgb_lo, lgb_hi, xgb_p50, xgb_lo, xgb_hi,
           routed_p50, routed_lo, routed_hi, actual) เฉพาะแถวที่มีค่าจริงแล้ว
    คืน {"all": {...}, "province": {...}} ตัวเลข MAE/coverage ใส่เฉพาะเมื่อมีข้อมูลครบ PAIRED_MIN_DAYS วัน
    """
    day_of = {}

    def thai_day(ts):
        if ts not in day_of:
            day_of[ts] = pd.Timestamp(ts).tz_convert("Asia/Bangkok").date()
        return day_of[ts]

    def summarize(sub):
        n_days = len({thai_day(r[1]) for r in sub})
        out = {"n_pairs": len(sub), "n_rounds": len({(r[0], r[1]) for r in sub}), "n_days": n_days,
               "enough": n_days >= PAIRED_MIN_DAYS, "models": None,
               "lgb_minus_xgb_mae": None, "lgb_minus_xgb_pct": None}
        if not out["enough"]:
            return out
        mae, models = {}, {}
        for name, i in (("lgb", 2), ("xgb", 5), ("routed", 8)):
            mae[name] = sum(abs(r[11] - r[i]) for r in sub) / len(sub)
            flags = [r[i + 1] <= r[11] <= r[i + 2] for r in sub if r[i + 1] is not None and r[i + 2] is not None]
            models[name] = {"mae": round(mae[name], 2),
                            "coverage_pct": round(100 * sum(flags) / len(flags), 1) if flags else None}
        diff = mae["lgb"] - mae["xgb"]
        out["models"] = models
        out["lgb_minus_xgb_mae"] = round(diff, 2)
        out["lgb_minus_xgb_pct"] = round(100 * diff / mae["xgb"], 1) if mae["xgb"] else None
        return out

    return {"all": summarize(rows), "province": summarize([r for r in rows if r[0] == province])}


@app.route("/api/comparison", methods=["GET"])
@admin_required
def api_comparison():
    try:
        province = resolve_province_from_request()

        horizon = int_arg("horizon", 1)
        if not 1 <= horizon <= 24:
            return jsonify({"error": "horizon ต้องอยู่ระหว่าง 1-24"}), 400

        model = request.args.get("model", "all")
        # ยังรับชื่อรุ่นเก่า (pooled และ pooled_v2) เพราะแถวเก่าใน prediction_log ใช้ชื่อพวกนี้
        valid_models = ("all", MODEL_LGB, MODEL_XGB, "lightgbm_pooled_v2", "xgboost_pooled_v2", "lightgbm_pooled", "xgboost_pooled", MODEL_NAIVE)
        if model not in valid_models:
            return jsonify({"error": "model ต้องเป็น " + "/".join(valid_models)}), 400

        scope_sql, scope_params = _comparison_scope_filter(request.args.get("scope", "all"))
        days_sql, days_params = "", ()
        if request.args.get("days"):
            days = int_arg("days")
            if not 1 <= days <= COMPARISON_MAX_DAYS:
                return jsonify({"error": f"days ต้องอยู่ระหว่าง 1-{COMPARISON_MAX_DAYS}"}), 400
            # target_time_utc เก็บเป็นข้อความ ISO รูปแบบเดียวกันทุกแถว เทียบแบบข้อความได้
            since = (pd.Timestamp.now(tz="UTC") - pd.Timedelta(days=days)).floor("h")
            days_sql, days_params = " AND target_time_utc >= %s", (since.isoformat(),)
        model_sql, model_params = ("", ()) if model == "all" else (" AND model_used = %s", (model,))

        conn = get_db_connection()
        cur = conn.cursor()
        # actual_pm25_calibrated ของแถวใหม่เท่ากับ actual_pm25 (ไม่มี calibration) แถวเก่ามีค่าที่ calibrate จริง
        calibrated_expr = "COALESCE(actual_pm25_calibrated, actual_pm25)"
        cur.execute(
            f"""SELECT target_time_utc, predicted_pm25, actual_pm25, {calibrated_expr},
                      model_used, source, pm25_lo, pm25_hi
               FROM prediction_log
               WHERE horizon = %s AND province = %s{model_sql}{scope_sql}{days_sql}
               ORDER BY target_time_utc""",
            (horizon, province) + model_params + scope_params + days_params,
        )
        rows = cur.fetchall()
        cur.close()
        conn.close()

        points = []
        errors = []
        live_errors = []
        in_interval_flags = []
        for target_time_str, predicted, actual, actual_calibrated, model_used, source, pm25_lo, pm25_hi in rows:
            target_time_th = pd.Timestamp(target_time_str).tz_convert("Asia/Bangkok")
            in_interval = None
            if actual_calibrated is not None and pm25_lo is not None and pm25_hi is not None and model_used != "naive_fallback":
                in_interval = pm25_lo <= actual_calibrated <= pm25_hi
                in_interval_flags.append(in_interval)
            points.append({
                "time": target_time_th.strftime("%m-%d %H:%M"),
                "target_time_utc": target_time_str,
                "predicted": round(predicted, 1),
                "actual": round(actual_calibrated, 1) if actual_calibrated is not None else None,
                "actual_raw": round(actual, 1) if actual is not None else None,
                "model_used": model_used,
                "source": source,
                "pm25_lo": round(pm25_lo, 1) if pm25_lo is not None else None,
                "pm25_hi": round(pm25_hi, 1) if pm25_hi is not None else None,
                "in_interval": in_interval,
            })
            if actual_calibrated is not None:
                err = actual_calibrated - predicted
                errors.append(err)
                if source != "backfill":
                    live_errors.append(err)

        n_matched = len(errors)
        n_backfill = sum(1 for p in points if p["source"] == "backfill")

        # เลือกโมเดลเดียว: คิด MAE/bias จากข้อมูล live อย่างเดียวถ้ามีพอ (ดู summarize_errors) ถ้าเป็น "all" ไม่ใช้
        if model != "all":
            mae, bias, n_used, basis = summarize_errors(errors, live_errors)
        else:
            mae = sum(abs(e) for e in errors) / n_matched if n_matched else None
            bias = sum(errors) / n_matched if n_matched else None
            n_used, basis = n_matched, None

        coverage_pct = round(100 * sum(in_interval_flags) / len(in_interval_flags), 1) if in_interval_flags else None

        return jsonify({
            "horizon": horizon,
            "model": model,
            "points": points,
            "summary": {
                "n_total": len(points),
                "n_matched": n_matched,
                "n_backfill": n_backfill,
                "n_used": n_used,
                "basis": basis,
                "mae": round(mae, 3) if mae is not None else None,
                "bias": round(bias, 3) if bias is not None else None,
                "coverage_pct": coverage_pct,
                "n_coverage": len(in_interval_flags),
            },
        })
    except InvalidRequestError as e:
        return jsonify({"error": str(e)}), 400
    except Exception as e:
        return _server_error(e)


@app.route("/api/comparison/overview", methods=["GET"])
@admin_required
def api_comparison_overview():
    try:
        province = resolve_province_from_request()
        scope = request.args.get("scope", "all")
        scope_sql, scope_params = _comparison_scope_filter(scope)
        p_scope_sql, _ = _comparison_scope_filter(scope, alias="p.")

        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute(f"SELECT COUNT(*) FROM prediction_log WHERE province = %s{scope_sql}", (province,) + scope_params)
        n_total = cur.fetchone()[0]
        cur.execute(
            f"""SELECT horizon, predicted_pm25, COALESCE(actual_pm25_calibrated, actual_pm25),
                      model_used, source, pm25_lo, pm25_hi
               FROM prediction_log WHERE actual_pm25 IS NOT NULL AND province = %s{scope_sql}""",
            (province,) + scope_params,
        )
        rows = cur.fetchall()
        # persistence: ค่า PM2.5 ตอนพยากรณ์ของรอบเดียวกัน (notification_log ลงคู่กับ prediction_log เสมอ
        # คีย์เดียวกันคือ เวลาข้อมูลล่าสุด + จังหวัด) วิธีเดียวกับ scripts/evaluation/live_vs_persistence.py
        cur.execute(
            f"""SELECT p.horizon, p.predicted_pm25, COALESCE(p.actual_pm25_calibrated, p.actual_pm25), n.latest_pm25
               FROM prediction_log p
               JOIN notification_log n ON n.province = p.province AND n.recorded_at_utc = p.predicted_at_utc
               WHERE p.actual_pm25 IS NOT NULL AND p.province = %s{p_scope_sql}""",
            (province,) + scope_params,
        )
        persistence = persistence_comparison(cur.fetchall())
        # เทียบ LGB/XGB บนชั่วโมงเดียวกัน: shadow log มีค่าของทั้งสองโมเดล ส่วนค่าจริงและค่าที่ routing ใช้อยู่ใน prediction_log
        # ทุกจังหวัด ไม่ขึ้นกับ scope เพราะ shadow log มีแต่โมเดลรุ่นที่ใช้อยู่
        cur.execute("SELECT MIN(predicted_at_utc) FROM prediction_shadow_log")
        paired_since = cur.fetchone()[0]
        cur.execute(
            """SELECT s.province, s.predicted_at_utc, s.lgb_p50, s.lgb_lo, s.lgb_hi, s.xgb_p50, s.xgb_lo, s.xgb_hi,
                      p.predicted_pm25, p.pm25_lo, p.pm25_hi, COALESCE(p.actual_pm25_calibrated, p.actual_pm25)
               FROM prediction_shadow_log s
               JOIN prediction_log p ON p.province = s.province AND p.predicted_at_utc = s.predicted_at_utc
                                    AND p.horizon = s.horizon
               WHERE p.actual_pm25 IS NOT NULL"""
        )
        paired = paired_model_summary(cur.fetchall(), province)
        paired.update({"since_utc": paired_since, "min_days": PAIRED_MIN_DAYS})
        cur.close()
        conn.close()

        by_horizon_errors = {h: {"all": [], "live": []} for h in range(1, 25)}
        by_horizon_coverage = {h: [] for h in range(1, 25)}
        by_model_errors = {}
        all_errors, live_errors = [], []
        overall_coverage_flags = []
        for horizon, predicted, actual, model_used, source, pm25_lo, pm25_hi in rows:
            err = actual - predicted
            is_live = source != "backfill"

            all_errors.append(err)
            by_horizon_errors[horizon]["all"].append(err)
            by_model_errors.setdefault(model_used, {"all": [], "live": [], "n_backfill": 0, "n_live": 0, "coverage": []})
            by_model_errors[model_used]["all"].append(err)

            # coverage: คิดแบบเดียวกับ /api/comparison
            if pm25_lo is not None and pm25_hi is not None and model_used != "naive_fallback":
                covered = pm25_lo <= actual <= pm25_hi
                overall_coverage_flags.append(covered)
                by_horizon_coverage[horizon].append(covered)
                by_model_errors[model_used]["coverage"].append(covered)

            if is_live:
                live_errors.append(err)
                by_horizon_errors[horizon]["live"].append(err)
                by_model_errors[model_used]["live"].append(err)
                by_model_errors[model_used]["n_live"] += 1
            else:
                by_model_errors[model_used]["n_backfill"] += 1

        n_matched = len(all_errors)
        overall_mae, overall_bias, overall_n_used, overall_basis = summarize_errors(all_errors, live_errors)
        overall_coverage_pct = (
            round(100 * sum(overall_coverage_flags) / len(overall_coverage_flags), 1)
            if overall_coverage_flags else None
        )

        by_horizon = []
        for h in range(1, 25):
            mae_h, _, n_h, basis_h = summarize_errors(by_horizon_errors[h]["all"], by_horizon_errors[h]["live"])
            cov_flags_h = by_horizon_coverage[h]
            pers_h = persistence["by_horizon"][h]
            by_horizon.append({
                "horizon": h,
                "mae": round(mae_h, 2) if mae_h is not None else None,
                "n": n_h,
                "basis": basis_h,
                "coverage_pct": round(100 * sum(cov_flags_h) / len(cov_flags_h), 1) if cov_flags_h else None,
                "n_coverage": len(cov_flags_h),
                # เทียบ persistence บนคู่ชุดเดียวกัน (model_mae ตรงนี้อาจต่างจาก mae ข้างบนเล็กน้อย ถ้าบางรอบไม่มี notification_log)
                "persistence_mae": pers_h["persistence_mae"],
                "model_mae_paired": pers_h["model_mae"],
                "n_paired": pers_h["n"],
            })

        with_data = [b for b in by_horizon if b["mae"] is not None]
        best = min(with_data, key=lambda b: b["mae"]) if with_data else None
        worst = max(with_data, key=lambda b: b["mae"]) if with_data else None

        by_model = []
        for model_used, d in sorted(by_model_errors.items()):
            mae_m, bias_m, n_m, basis_m = summarize_errors(d["all"], d["live"])
            cov_flags_m = d["coverage"]
            by_model.append({
                "model_used": model_used,
                "mae": round(mae_m, 2) if mae_m is not None else None,
                "bias": round(bias_m, 2) if bias_m is not None else None,
                "n": n_m,
                "basis": basis_m,
                "n_backfill": d["n_backfill"],
                "n_live": d["n_live"],
                "coverage_pct": round(100 * sum(cov_flags_m) / len(cov_flags_m), 1) if cov_flags_m else None,
                "n_coverage": len(cov_flags_m),
            })

        return jsonify({
            "n_total": n_total,
            "n_matched": n_matched,
            "overall_mae": round(overall_mae, 2) if overall_mae is not None else None,
            "overall_bias": round(overall_bias, 2) if overall_bias is not None else None,
            "overall_n_used": overall_n_used,
            "overall_basis": overall_basis,
            "overall_coverage_pct": overall_coverage_pct,
            "overall_n_coverage": len(overall_coverage_flags),
            "persistence": persistence["overall"],
            "scope": scope,
            "current_since_utc": COMPARISON_CURRENT_SINCE_UTC if scope == "current" else None,
            "by_horizon": by_horizon,
            "by_model": by_model,
            "best_horizon": best,
            "worst_horizon": worst,
            "paired_models": paired,
        })
    except InvalidRequestError as e:
        return jsonify({"error": str(e)}), 400
    except Exception as e:
        return _server_error(e)


if __name__ == "__main__":

    if not DEBUG or os.environ.get("WERKZEUG_RUN_MAIN") == "true":
        scheduler = build_scheduler()
        scheduler.start()
        print(f"[scheduler] started - auto forecast every hour at minute {SCHEDULER_MINUTE}")
        threading.Thread(target=warm_up_local_llm, name="local-llm-warmup", daemon=True).start()

    # ตั้ง PORT ผ่าน env var ได้ ใช้ตอนไล่ปัญหาแคช service worker บนมือถือ เปลี่ยน port ก็ได้ origin ใหม่ แคชใหม่
    # ไม่ต้องพึ่งการล้างแคชบนเครื่อง ซึ่งบางทีไม่ได้ผลบน iOS Web Clip ไม่ตั้งก็ใช้ 5000
    port = int(os.environ.get("PORT", 5000))
    # HTTPS=1 เปิด HTTPS ไว้ทดสอบ เพราะ Notification/PushManager/serviceWorker ใช้ได้แค่ใน secure context
    # (HTTPS หรือ localhost) เข้าทาง IP ในวงแลนด้วย http:// จะไม่มีหน้าขออนุญาตแจ้งเตือนเลย
    # ใช้ cert จาก scripts/tools/generate_dev_cert.py ถ้ามี จะได้ไม่ต้องกดผ่านคำเตือนใหม่ทุกครั้งที่ restart
    # ถ้าไม่มีไฟล์ ใช้ adhoc ที่ Werkzeug สร้าง cert ใหม่ทุกรอบ
    _dev_cert = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dev_cert.pem")
    _dev_key = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dev_key.pem")
    if os.environ.get("HTTPS") != "1":
        ssl_context = None
    elif os.path.exists(_dev_cert) and os.path.exists(_dev_key):
        ssl_context = (_dev_cert, _dev_key)
    else:
        ssl_context = "adhoc"
    # LAN=1 ให้เครื่องอื่นในวงแลนเดียวกันเข้าได้ (ไว้ทดสอบมือถือ) ไม่ตั้งก็ใช้ 127.0.0.1
    # debugger ของ Werkzeug รันโค้ด Python ได้จากหน้าเว็บ จึงเปิดเฉพาะตอนรันบน 127.0.0.1
    # ส่วน reloader และงานอื่นที่ผูกกับ DEBUG ไม่ขึ้นกับ host
    host = "0.0.0.0" if os.environ.get("LAN") == "1" else "127.0.0.1"
    app.run(host=host, port=port, debug=DEBUG, use_debugger=DEBUG and host == "127.0.0.1", ssl_context=ssl_context)
