"""
เทียบ Local LLM (ผ่าน Ollama) กับ Gemini สำหรับสรุปวันนี้ (daily NLG) บน input ชุดเดียวกัน

ที่มา: อาจารย์ที่ปรึกษาแจ้ง (10 ธ.ค. 2026) ว่าตอนสอบจบใช้ Gemini ไม่ได้ ให้ใช้ local LLM แทน
สคริปต์นี้ใช้ prompt / ตัวตรวจข้อความ / template ของ app.py ตรงๆ ไม่เขียนแยก ผลจึงเทียบกับระบบจริงได้

ชุดข้อมูล
- real: แถว daily_nlg_log ที่มี nlg_inputs (แถวที่มีการเก็บ nlg_inputs) สร้าง prompt ใหม่ด้วยโค้ดปัจจุบัน
  (แถวที่สร้างก่อนการรวมกลุ่มค่าฝุ่นย้อนหลังจึงได้ prompt แบบรวมกลุ่มค่าฝุ่นย้อนหลังเหมือนกันทุกตัวเลือก)
  แถวหลัง 334 จำนวน FEW_SHOT_POOL_SIZE แถวกันไว้เป็นคลังตัวอย่าง few-shot ไม่เอามาวัดผล
- stress: ใช้ปัจจัยจากแถวจริง แต่เปลี่ยนค่าเฉลี่ย/ระดับ/แนวโน้ม/กลุ่มเสี่ยง ให้ครอบคลุมระดับสูงที่ธันวาคมยังไม่มี

วิธีใช้ (python scripts/experiments/local_llm_nlg_compare.py <คำสั่ง> ...)
  run [ชื่อตัวเลือก ...]     รันตัวเลือกที่ระบุ (ไม่ระบุ = ทุกตัวใน CANDIDATES) ผลเก็บต่อท้ายไฟล์ cache
                              รันซ้ำจะข้ามเคสที่ทำไปแล้ว หยุดกลางคันแล้วรันต่อได้
  summary                    สรุปจาก cache -> models/local_llm_nlg_compare_{detail,summary}_<ts>.csv
  rating <ตัวA> <ตัวB> [n]    สร้างไฟล์ให้คนให้คะแนนแบบ blind (สลับซ้ายขวาแบบสุ่ม, default 30 คู่)
  score <ไฟล์ rating ที่กรอกแล้ว>  รวมคะแนนกลับเป็นของแต่ละตัวเลือก
  examples                   พิมพ์คลังตัวอย่าง few-shot ให้ตรวจด้วยตา
"""
import csv
import glob
import importlib.util
import json
import os
import re
import sys
import time

sys.stdout.reconfigure(encoding="utf-8")

import numpy as np
import pandas as pd
import requests

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
APP_PATH = os.path.join(_ROOT, "app.py")
MODELS_DIR = os.path.join(_ROOT, "models")
# ไฟล์สะสม (ไม่ใช่ผลสุดท้าย) แยกไฟล์ต่อตัวเลือก รันหลายตัวพร้อมกันได้โดยไม่เขียนทับกัน
CACHE_GLOB = os.path.join(MODELS_DIR, "local_llm_nlg_compare_cache*.csv")


def cache_path(name):
    return os.path.join(MODELS_DIR, f"local_llm_nlg_compare_cache_{name}.csv")


def read_all_cache():
    files = [f for f in glob.glob(CACHE_GLOB)]
    return pd.concat([pd.read_csv(f, encoding="utf-8") for f in files], ignore_index=True)

OLLAMA_URL = "http://127.0.0.1:11434"
OLLAMA_TIMEOUT_S = 180  # ตอนทดลองให้เวลาเยอะ จะได้วัดเวลาจริงทั้งหาง ไม่ตัดทิ้ง
OLLAMA_OPTIONS = {"temperature": 0.3, "seed": 42, "num_ctx": 8192, "num_predict": 400}
OLLAMA_KEEP_ALIVE = "30m"

SEED = 42
# ล็อกชุดข้อมูลจริงไว้ที่แถวที่มี ณ ตอนทดลอง (10 ธ.ค. 2026, 207 แถว) ไม่งั้นแถวใหม่ที่ระบบสร้างระหว่างวัน
# ทำให้คลัง few-shot ที่สุ่มได้เปลี่ยน และตัวอย่างที่ export ไม่ตรงกับที่ทดลองจริง (เจอตอน export ครั้งแรก)
# Gemini รันทีหลังจึงได้เคสจริงเพิ่ม 7 เคส ซึ่ง summary ตัดออกอยู่แล้ว (เทียบเฉพาะเคสที่ทุกตัวมี)
MAX_ROW_ID = 1425
FEW_SHOT_POOL_SIZE = 12
FEW_SHOT_N = 3
MAX_CONSECUTIVE_NO_REPLY = 3

# ชื่อ Ollama ต้องตรงกับที่ ollama pull มาจริง (เช็คด้วย ollama list)
CANDIDATES = {
    "gemini": {"provider": "gemini"},
    "typhoon2-8b": {"provider": "ollama", "model": "scb10x/llama3.1-typhoon2-8b-instruct"},
    "qwen3-8b": {"provider": "ollama", "model": "qwen3:8b", "think": False},
    "gemma3-4b": {"provider": "ollama", "model": "gemma3:4b"},
    # ตัวที่ดีที่สุดจาก zero-shot + few-shot เพิ่มหลังเห็นผลรอบแรก
    "typhoon2-8b-fewshot": {"provider": "ollama", "model": "scb10x/llama3.1-typhoon2-8b-instruct",
                            "few_shot": True},
}

# ค่าเฉลี่ยตัวแทนของแต่ละระดับใน PM25_LEVELS (ดีมาก/ดี/ปานกลาง/เริ่มมีผลฯ/มีผลฯ)
STRESS_LEVEL_AVGS = [9.5, 20.3, 31.8, 56.4, 96.2]
STRESS_EXTRA_AVGS = [42.7, 68.9, 81.5, 128.0, 165.3]  # เน้นระดับสูง ซึ่งข้อมูลจริงเดือนธันวาแทบไม่มี
STRESS_TRENDS = [("flat", None), ("up", "เช้า"), ("down", "บ่าย"), ("up", "เย็น-กลางคืน"), ("down", "เช้า")]

_JARGON_RE = re.compile(r"SHAP|shap|feature|ฟีเจอร์|\blag\b|rolling|โมเดล|\bmodel\b", re.IGNORECASE)
_LATIN_WORD_RE = re.compile(r"[A-Za-z]{2,}")
_ALLOWED_LATIN = {"PM"}
_CJK_RE = re.compile(r"[぀-ヿ㐀-鿿]")
_THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL)

_FLAG_KEYS = ["flag_jargon", "flag_than", "flag_no_krap", "flag_repeat_avg", "flag_latin", "flag_cjk", "chars"]
# ไฟล์ cache เขียนต่อท้ายทีละแถว ทุกแถวต้องมีคอลัมน์ชุดเดียวกันและเรียงเหมือนกัน (แถวที่ไม่ได้ขอใหม่ a2_* ว่าง)
CACHE_COLUMNS = (["candidate", "case_id", "set", "status", "risk_group", "trend", "daily_avg_pm25"]
                 + [f"a{n}_{k}" for n in (1, 2) for k in ["text", "valid", "latency_s", "error"] + _FLAG_KEYS]
                 + ["final_text", "final_valid", "run_at_utc"])


def load_app():
    spec = importlib.util.spec_from_file_location("app_under_test", APP_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# ---------- ชุดข้อมูล ----------

def load_real_rows(app):
    conn = app.get_db_connection()
    df = pd.read_sql(
        """SELECT id, date_thai, province, risk_group, daily_avg_pm25, explanation_text, used_fallback, nlg_inputs
           FROM daily_nlg_log WHERE nlg_inputs IS NOT NULL AND id <= %(max_id)s ORDER BY id""",
        conn, params={"max_id": MAX_ROW_ID},
    )
    conn.close()
    df["nlg_inputs"] = df["nlg_inputs"].apply(lambda v: v if isinstance(v, dict) else json.loads(v))
    return df


def _case_from_inputs(case_id, case_set, daily_avg, risk_group, inp, reference_text=None):
    trend = inp.get("trend") or {}
    return {
        "case_id": case_id,
        "set": case_set,
        "daily_avg_pm25": float(daily_avg),
        "status": None,  # คำนวณใหม่จาก daily_avg ด้วย app.pm25_status ตอนสร้าง prompt
        "risk_group": risk_group,
        "trend": (trend.get("direction", "flat"), trend.get("period")),
        "shap_pairs": [(f["feature"], float(f["shap"])) for f in inp.get("factors", [])],
        "reference_text": reference_text,
    }


def build_cases(app):
    real = load_real_rows(app)
    rng = np.random.default_rng(SEED)

    # คลัง few-shot: แถวที่รวมกลุ่มค่าฝุ่นย้อนหลังแล้วที่ Gemini ตอบผ่านตั้งแต่ครั้งแรก (ข้อความได้จาก prompt แบบปัจจุบันแล้ว)
    post334 = real[real["nlg_inputs"].apply(lambda d: "factor_grouping" in d)
                   & ~real["used_fallback"].astype(bool)]
    post334 = post334[post334["nlg_inputs"].apply(lambda d: d.get("attempts") == 1)]
    pool_ids = set(post334.sample(n=min(FEW_SHOT_POOL_SIZE, len(post334)), random_state=SEED)["id"])

    cases, pool = [], []
    for _, r in real.iterrows():
        c = _case_from_inputs(f"real-{r['id']}", "real", r["daily_avg_pm25"], r["risk_group"], r["nlg_inputs"],
                              None if r["used_fallback"] else r["explanation_text"])
        (pool if r["id"] in pool_ids else cases).append(c)

    # stress: ระดับ x แนวโน้ม x กลุ่มเสี่ยง ปัจจัยสุ่มจากแถวจริง (ไม่ใช่คลัง few-shot)
    real_inputs = [r["nlg_inputs"] for _, r in real.iterrows() if r["id"] not in pool_ids and r["nlg_inputs"].get("factors")]
    groups = sorted(app.VALID_RISK_GROUPS)
    n = 0
    for avg in STRESS_LEVEL_AVGS:
        for t_i, trend in enumerate(STRESS_TRENDS[:3]):
            for g in groups:
                inp = dict(real_inputs[rng.integers(len(real_inputs))])
                inp["trend"] = {"direction": trend[0], "period": trend[1]}
                cases.append(_case_from_inputs(f"stress-{n}", "stress", avg, g, inp))
                n += 1
    for i, avg in enumerate(STRESS_EXTRA_AVGS):
        for trend in STRESS_TRENDS[i % 2 * 2: i % 2 * 2 + 3]:
            inp = dict(real_inputs[rng.integers(len(real_inputs))])
            inp["trend"] = {"direction": trend[0], "period": trend[1]}
            cases.append(_case_from_inputs(f"stress-{n}", "stress", avg, groups[n % len(groups)], inp))
            n += 1
    return cases, pool


def build_prompt(app, case):
    status = app.pm25_status(case["daily_avg_pm25"])
    return status, app._build_daily_nlg_prompt(case["daily_avg_pm25"], status, case["shap_pairs"],
                                               case["risk_group"], case["trend"])


# ---------- เรียกโมเดล ----------

def call_gemini(app, prompt):
    t0 = time.monotonic()
    text = app._call_gemini(prompt)
    return text, time.monotonic() - t0, None if text else "no_reply"


def call_ollama(cfg, app, prompt, attempt, few_shot_msgs):
    messages = [{"role": "system", "content": app._NLG_SYSTEM_PROMPT}] + few_shot_msgs + [
        {"role": "user", "content": prompt}]
    # seed เดิม + prompt เดิม = ข้อความเดิม ขอใหม่ต้องเปลี่ยน seed ไม่งั้นได้ข้อความที่ไม่ผ่านซ้ำ
    options = dict(OLLAMA_OPTIONS, seed=OLLAMA_OPTIONS["seed"] + attempt)
    body = {"model": cfg["model"], "messages": messages, "stream": False, "options": options,
            "keep_alive": OLLAMA_KEEP_ALIVE}
    if "think" in cfg:
        body["think"] = cfg["think"]
    t0 = time.monotonic()
    try:
        r = requests.post(f"{OLLAMA_URL}/api/chat", json=body, timeout=OLLAMA_TIMEOUT_S)
        r.raise_for_status()
        text = _THINK_RE.sub("", r.json().get("message", {}).get("content", "")).strip()
        return (text or None), time.monotonic() - t0, None if text else "empty"
    except requests.Timeout:
        return None, time.monotonic() - t0, "timeout"
    except requests.RequestException as e:
        return None, time.monotonic() - t0, type(e).__name__


def few_shot_messages(app, pool):
    """เลือก FEW_SHOT_N ตัวอย่างจากคลังให้ระดับคุณภาพอากาศไม่ซ้ำกันเท่าที่ทำได้"""
    chosen, seen = [], set()
    for c in sorted(pool, key=lambda c: c["case_id"]):
        status = app.pm25_status(c["daily_avg_pm25"])
        if status in seen or not c["reference_text"]:
            continue
        seen.add(status)
        chosen.append(c)
        if len(chosen) == FEW_SHOT_N:
            break
    msgs = []
    for c in chosen:
        _, prompt = build_prompt(app, c)
        msgs += [{"role": "user", "content": prompt}, {"role": "assistant", "content": c["reference_text"]}]
    return msgs


# ---------- ตัวชี้วัดอัตโนมัติ ----------

def text_flags(text, daily_avg):
    if not text:
        return {}
    latin = [w for w in _LATIN_WORD_RE.findall(text) if w not in _ALLOWED_LATIN]
    return {
        "flag_jargon": bool(_JARGON_RE.search(text)),
        "flag_than": "ท่าน" in text,
        "flag_no_krap": not text.rstrip().rstrip(".!").endswith("ครับ"),
        "flag_repeat_avg": f"{daily_avg:g}" in text,
        "flag_latin": bool(latin),
        "flag_cjk": bool(_CJK_RE.search(text)),
        "chars": len(text),
    }


def run_case(app, name, cfg, case, few_shot_msgs):
    status, prompt = build_prompt(app, case)
    row = {"candidate": name, "case_id": case["case_id"], "set": case["set"], "status": status,
           "risk_group": case["risk_group"], "trend": f"{case['trend'][0]}:{case['trend'][1]}",
           "daily_avg_pm25": case["daily_avg_pm25"]}
    final_valid = False
    for attempt in range(1 + app.NLG_REGENERATE_ON_INVALID):
        if cfg["provider"] == "gemini":
            text, latency, err = call_gemini(app, prompt)
        else:
            text, latency, err = call_ollama(cfg, app, prompt, attempt, few_shot_msgs)
        valid, final_text = False, None
        if text:
            valid, _, final_text = app.validate_health_message(text, case["daily_avg_pm25"], case["risk_group"],
                                                               case["trend"])
        p = f"a{attempt + 1}_"
        row.update({p + "text": text, p + "valid": valid, p + "latency_s": round(latency, 2), p + "error": err})
        row.update({p + k: v for k, v in text_flags(final_text if valid else text, case["daily_avg_pm25"]).items()})
        if valid:
            final_valid = True
            row["final_text"] = final_text
            break
        if not text:
            break  # ระบบจริงไม่ขอใหม่เมื่อโมเดลไม่ตอบ
    row["final_valid"] = final_valid
    return row


def cmd_run(names):
    app = load_app()
    cases, pool = build_cases(app)
    fs_msgs = few_shot_messages(app, pool)
    names = names or list(CANDIDATES)
    done = set()
    for f in glob.glob(CACHE_GLOB):
        prev = pd.read_csv(f, usecols=["candidate", "case_id"])
        done |= set(zip(prev["candidate"], prev["case_id"]))
    print(f"เคส: {len(cases)} (real {sum(c['set'] == 'real' for c in cases)}, stress "
          f"{sum(c['set'] == 'stress' for c in cases)}), คลัง few-shot {len(pool)}, ใช้ {len(fs_msgs) // 2} ตัวอย่าง")
    for name in names:
        cfg = CANDIDATES[name]
        if cfg["provider"] == "gemini" and app._gemini_client is None:
            print(f"[{name}] ข้าม: ไม่มี Gemini client")
            continue
        todo = [c for c in cases if (name, c["case_id"]) not in done]
        print(f"[{name}] เหลือ {len(todo)} เคส")
        consecutive_fail = 0
        for i, case in enumerate(todo, 1):
            row = run_case(app, name, cfg, case, fs_msgs if cfg.get("few_shot") else [])
            # บริการล่มชั่วคราว (เจอกับ Gemini 10 ธ.ค.) ไม่บันทึกเป็นผล หยุดไว้รันต่อทีหลัง ไม่งั้นนับเป็น "ไม่ผ่าน" ไม่ยุติธรรม
            consecutive_fail = consecutive_fail + 1 if row.get("a1_error") else 0
            if consecutive_fail >= MAX_CONSECUTIVE_NO_REPLY:
                print(f"[{name}] ไม่ตอบติดกัน {consecutive_fail} ครั้ง หยุดไว้ก่อน (แถวที่ไม่ตอบไม่บันทึก รันต่อได้)")
                break
            if row.get("a1_error"):
                continue
            row["run_at_utc"] = pd.Timestamp.now(tz="UTC").isoformat()
            path = cache_path(name)
            write_header = not os.path.exists(path)
            pd.DataFrame([row]).reindex(columns=CACHE_COLUMNS).to_csv(path, mode="a", header=write_header, index=False,
                                       encoding="utf-8", quoting=csv.QUOTE_NONNUMERIC)
            if i % 10 == 0 or i == len(todo):
                print(f"  {i}/{len(todo)} last={row['a1_latency_s']}s valid={row['final_valid']}")


def cmd_summary():
    ts = pd.Timestamp.now().strftime("%Y%m%d_%H%M%S")
    df = read_all_cache()
    # ระหว่างรันระบบจริงสร้างแถว daily_nlg_log เพิ่ม ตัวเลือกที่รันทีหลังจึงมีเคสจริงมากกว่า เทียบเฉพาะเคสที่ทุกตัวมี
    common = set.intersection(*[set(g["case_id"]) for _, g in df.groupby("candidate")])
    print(f"เคสที่ทุกตัวเลือกมีครบ: {len(common)} (ตัดออก {df['case_id'].nunique() - len(common)} เคส)")
    df = df[df["case_id"].isin(common)].copy()
    for col in ["a1_valid", "final_valid"]:
        df[col] = df[col].astype(str).str.lower().eq("true")
    lat = df[["a1_latency_s"] + (["a2_latency_s"] if "a2_latency_s" in df else [])]
    df["latency_total_s"] = lat.sum(axis=1, min_count=1)
    out = []
    for (cand, s), g in df.groupby(["candidate", "set"]):
        rec = {"candidate": cand, "set": s, "n": len(g),
               "pass_first_pct": round(100 * g["a1_valid"].mean(), 1),
               "pass_after_retry_pct": round(100 * g["final_valid"].mean(), 1),
               "no_reply_pct": round(100 * g["a1_error"].notna().mean(), 1),
               "latency_a1_p50_s": round(g["a1_latency_s"].median(), 2),
               "latency_a1_p95_s": round(g["a1_latency_s"].quantile(0.95), 2),
               "latency_total_p95_s": round(g["latency_total_s"].quantile(0.95), 2)}
        for flag in ["jargon", "than", "no_krap", "repeat_avg", "latin", "cjk"]:
            col = f"a1_flag_{flag}"
            if col in g:
                rec[f"{flag}_pct"] = round(100 * g[col].astype(str).str.lower().eq("true").mean(), 1)
        if "a1_chars" in g:
            rec["chars_median"] = g["a1_chars"].median()
        out.append(rec)
    summary = pd.DataFrame(out).sort_values(["set", "candidate"])
    detail_path = os.path.join(MODELS_DIR, f"local_llm_nlg_compare_detail_{ts}.csv")
    summary_path = os.path.join(MODELS_DIR, f"local_llm_nlg_compare_summary_{ts}.csv")
    df.to_csv(detail_path, index=False, encoding="utf-8-sig")
    summary.to_csv(summary_path, index=False, encoding="utf-8-sig")
    pd.set_option("display.width", 250)
    pd.set_option("display.max_columns", 30)
    print(summary.to_string(index=False))
    print(f"\n-> {summary_path}\n-> {detail_path}")


_RATING_HTML = """<!doctype html>
<html lang="th"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>ให้คะแนนสรุปวันนี้</title>
<style>
:root{--bg:#f6f7f9;--card:#fff;--fg:#1d2430;--muted:#5b6575;--line:#dde2ea;--accent:#2563eb;--accent-bg:#e8efff;--up:#b42318;--down:#067647;--none:#6b7280}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.7 "Leelawadee UI","Sarabun",Tahoma,sans-serif}
.wrap{max-width:1100px;margin:0 auto;padding:20px 16px 60px}
header{display:flex;gap:12px;align-items:center;flex-wrap:wrap;margin-bottom:12px}
h1{font-size:20px;margin:0;flex:1}
.progress{flex-basis:100%;height:8px;background:var(--line);border-radius:99px;overflow:hidden}
.progress>div{height:100%;background:var(--accent);transition:width .2s}
button{font:inherit;border:1px solid var(--line);background:var(--card);border-radius:8px;padding:6px 14px;cursor:pointer}
button.primary{background:var(--accent);color:#fff;border-color:var(--accent)}
details{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:8px 14px;margin-bottom:14px}
summary{cursor:pointer;font-weight:600}
.facts{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px 18px;margin-bottom:14px}
.facts .row{display:flex;gap:18px;flex-wrap:wrap;margin-bottom:6px}
.tag{background:var(--accent-bg);color:var(--accent);border-radius:6px;padding:1px 10px;font-weight:600}
.fgroup{margin-top:6px}.fgroup b{display:block;font-size:14px}
.fgroup.up b{color:var(--up)}.fgroup.down b{color:var(--down)}.fgroup.none b{color:var(--none)}
.fgroup ul{margin:2px 0 0 20px;padding:0}
.pair{display:grid;grid-template-columns:1fr 1fr;gap:14px}
@media(max-width:800px){.pair{grid-template-columns:1fr}}
.text{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px 18px;display:flex;flex-direction:column}
.text h2{font-size:16px;margin:0 0 6px;color:var(--muted)}
.text p{margin:0 0 12px;flex:1;font-size:17px}
.crit{display:flex;align-items:center;gap:8px;margin:4px 0;flex-wrap:wrap}
.crit span{width:130px;font-size:14px;color:var(--muted)}
.crit button{width:38px;padding:4px 0}
.crit button.on{background:var(--accent);color:#fff;border-color:var(--accent)}
textarea{grid-column:1/-1;width:100%;font:inherit;border:1px solid var(--line);border-radius:8px;padding:8px;margin-top:12px;min-height:44px}
nav{display:flex;justify-content:space-between;align-items:center;margin-top:14px;gap:10px;flex-wrap:wrap}
.missing{color:var(--up);font-size:14px}
</style></head><body><div class="wrap">
<header><h1>ให้คะแนนสรุปวันนี้ <span id="pos"></span></h1>
<button id="export" class="primary">บันทึกผล (ดาวน์โหลด CSV)</button>
<div class="progress"><div id="bar"></div></div></header>
<details><summary>เกณฑ์ให้คะแนน (1 = แย่มาก, 5 = ดีมาก)</summary>
<p><b>ตรงข้อเท็จจริง</b>: พูดระดับและแนวโน้มตรงกับข้อมูลด้านบน ใช้ปัจจัยถูกทิศ (ปัจจัยที่ทำให้ฝุ่นสูงขึ้น ต้องไม่ถูกเอาไปอธิบายว่าฝุ่นลดลง) และไม่แต่งเหตุผลที่ไม่มีในข้อมูล<br>
<b>เป็นธรรมชาติ</b>: อ่านลื่น เหมือนคนเขียน ไม่วกวน ไม่ลอกหัวข้อจากข้อมูลมาทั้งประโยค<br>
<b>มีประโยชน์</b>: คำแนะนำชัด ทำตามได้ และเหมาะกับระดับฝุ่นและกลุ่มเสี่ยง</p>
<p>ข้อความ A และ B สลับมาแบบสุ่ม ไม่ต้องเดาว่ามาจากโมเดลไหน ผลจะถูกจำไว้ในเบราว์เซอร์นี้ ปิดแล้วกลับมาทำต่อได้ ทำเสร็จแล้วกด "บันทึกผล" ด้านบน</p></details>
<section class="facts" id="facts"></section>
<section class="pair" id="pair"></section>
<nav><button id="prev">&larr; ข้อก่อนหน้า</button><span class="missing" id="missing"></span><button id="next" class="primary">ข้อถัดไป &rarr;</button></nav>
</div>
<script>
const DATA = __DATA__;
const KEY = "nlg-rating-__TS__";
const CRITS = [["fact","ตรงข้อเท็จจริง"],["natural","เป็นธรรมชาติ"],["useful","มีประโยชน์"]];
let st = {}; try { st = JSON.parse(localStorage.getItem(KEY) || "{}"); } catch (e) {}
let i = Math.min(st._pos || 0, DATA.length - 1);
const save = () => { st._pos = i; try { localStorage.setItem(KEY, JSON.stringify(st)); } catch (e) {} };
const esc = s => String(s ?? "").replace(/[&<>]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;"}[c]));
function factorsHtml(t){const out=[];let cur=null;for(const line of String(t).split("\\n")){if(!line.trim())continue;
 if(line.startsWith("- ")){if(cur)cur.items.push(line.slice(2));}else{const cls=line.includes("ไม่ได้บอก")?"none":line.includes("สูงขึ้น:")?"up":line.includes("ต่ำลง:")?"down":"none";cur={h:line.replace(/:$/,""),cls,items:[]};out.push(cur);}}
 return out.map(g=>`<div class="fgroup ${g.cls}"><b>${esc(g.h)}</b><ul>${g.items.map(x=>`<li>${esc(x)}</li>`).join("")}</ul></div>`).join("");}
function done(p){const r=st[p]||{};return ["1","2"].every(s=>CRITS.every(([c])=>r[c+"_"+s]));}
function render(){const d=DATA[i];const r=st[d.pair]||(st[d.pair]={});
 document.getElementById("pos").textContent=`ข้อ ${i+1} / ${DATA.length}`;
 const n=DATA.filter(x=>done(x.pair)).length;document.getElementById("bar").style.width=(100*n/DATA.length)+"%";
 document.getElementById("facts").innerHTML=`<div class="row"><span>ระดับ <span class="tag">${esc(d.status)}</span></span><span>กลุ่ม <span class="tag">${esc(d.risk_group)}</span></span></div><div>แนวโน้ม: ${esc(d.trend_fact)}</div>${factorsHtml(d.factors)}`;
 document.getElementById("pair").innerHTML=["1","2"].map((s,k)=>`<div class="text"><h2>ข้อความ ${k?"B":"A"}</h2><p>${esc(d["text_"+s])}</p>${CRITS.map(([c,l])=>`<div class="crit"><span>${l}</span>${[1,2,3,4,5].map(v=>`<button data-k="${c}_${s}" data-v="${v}" class="${r[c+"_"+s]==v?"on":""}">${v}</button>`).join("")}</div>`).join("")}</div>`).join("")+`<textarea id="note" placeholder="หมายเหตุ (ไม่บังคับ)">${esc(r.note||"")}</textarea>`;
 document.querySelectorAll(".crit button").forEach(b=>b.onclick=()=>{r[b.dataset.k]=b.dataset.v;save();render();});
 document.getElementById("note").oninput=e=>{r.note=e.target.value;save();};
 document.getElementById("missing").textContent=done(d.pair)?"":"ข้อนี้ยังให้คะแนนไม่ครบ";
 document.getElementById("prev").disabled=i===0;document.getElementById("next").textContent=i===DATA.length-1?"ข้อสุดท้ายแล้ว":"ข้อถัดไป →";save();}
document.getElementById("prev").onclick=()=>{if(i>0){i--;render();scrollTo(0,0);}};
document.getElementById("next").onclick=()=>{if(i<DATA.length-1){i++;render();scrollTo(0,0);}};
document.getElementById("export").onclick=()=>{const left=DATA.filter(x=>!done(x.pair)).length;
 if(left&&!window.__warned){window.__warned=true;document.getElementById("missing").textContent=`ยังให้คะแนนไม่ครบ ${left} ข้อ กด "บันทึกผล" อีกครั้งถ้าจะบันทึกเท่าที่มี`;return;}
 const cols=["pair","fact_1","natural_1","useful_1","fact_2","natural_2","useful_2","note"];
 const q=v=>'"'+String(v??"").replace(/"/g,'""')+'"';
 const csv="\\ufeff"+cols.join(",")+"\\n"+DATA.map(d=>{const r=st[d.pair]||{};return [d.pair,...cols.slice(1).map(c=>r[c]??"")].map(q).join(",");}).join("\\n");
 const a=document.createElement("a");a.href=URL.createObjectURL(new Blob([csv],{type:"text/csv"}));a.download="local_llm_nlg_rating_filled___TS__.csv";a.click();};
render();
</script></body></html>
"""


def write_rating_html(rows, ts):
    """หน้าให้คะแนนทีละคู่ (เปิดในเบราว์เซอร์) อ่านง่ายกว่า CSV ผลดาวน์โหลดเป็น CSV คอลัมน์เดียวกับ rating sheet"""
    data = [{k: r[k] for k in ("pair", "status", "risk_group", "trend_fact", "factors", "text_1", "text_2")}
            for r in rows]
    html = _RATING_HTML.replace("__DATA__", json.dumps(data, ensure_ascii=False)).replace("__TS__", ts)
    path = os.path.join(MODELS_DIR, f"local_llm_nlg_rating_{ts}.html")
    with open(path, "w", encoding="utf-8") as f:
        f.write(html)
    return path


def cmd_rating(a, b, n=30):
    ts = pd.Timestamp.now().strftime("%Y%m%d_%H%M%S")
    df = read_all_cache()
    df["final_valid"] = df["final_valid"].astype(str).str.lower().eq("true")
    da = df[(df["candidate"] == a) & df["final_valid"]].set_index("case_id")
    db = df[(df["candidate"] == b) & df["final_valid"]].set_index("case_id")
    common = sorted(set(da.index) & set(db.index))
    rng = np.random.default_rng(SEED)
    # สุ่มแบบกระจายระดับ: เอาเคสจริงเป็นหลัก ผสม stress ไม่เกิน 1/3
    real_ids = [c for c in common if c.startswith("real")]
    stress_ids = [c for c in common if c.startswith("stress")]
    n_stress = min(len(stress_ids), n // 3)
    pick = list(rng.choice(real_ids, size=min(len(real_ids), n - n_stress), replace=False)) + \
        list(rng.choice(stress_ids, size=n_stress, replace=False))
    rng.shuffle(pick)
    # ผู้ให้คะแนนต้องเห็นข้อเท็จจริงที่ส่งให้โมเดล (ระดับ แนวโน้ม ปัจจัยแยกตามทิศ) ถึงจะตัดสินได้ว่าข้อความถูกไหม
    app = load_app()
    cases, _ = build_cases(app)
    facts = {c["case_id"]: (app._trend_fact_th(c["trend"]), app._format_shap_factor_lines(c["shap_pairs"]))
             for c in cases}
    rows, key = [], []
    for i, cid in enumerate(pick, 1):
        swap = bool(rng.integers(2))
        left, right = (b, a) if swap else (a, b)
        ra = da.loc[cid]
        rows.append({"pair": i, "status": ra["status"], "trend": ra["trend"], "risk_group": ra["risk_group"],
                     "trend_fact": facts[cid][0], "factors": facts[cid][1], "text_1": (db if swap else da).loc[cid, "final_text"],
                     "text_2": (da if swap else db).loc[cid, "final_text"],
                     "fact_1": "", "natural_1": "", "useful_1": "",
                     "fact_2": "", "natural_2": "", "useful_2": "", "note": ""})
        key.append({"pair": i, "case_id": cid, "text_1_is": left, "text_2_is": right})
    sheet = os.path.join(MODELS_DIR, f"local_llm_nlg_rating_sheet_{ts}.csv")
    keyf = os.path.join(MODELS_DIR, f"local_llm_nlg_rating_key_{ts}.csv")
    pd.DataFrame(rows).to_csv(sheet, index=False, encoding="utf-8-sig")
    pd.DataFrame(key).to_csv(keyf, index=False, encoding="utf-8-sig")
    html = write_rating_html(rows, ts)
    print(f"-> {html} (เปิดในเบราว์เซอร์เพื่อให้คะแนน)\n-> {sheet}\n-> {keyf} (เฉลย อย่าเปิดก่อนให้คะแนนเสร็จ)")


def cmd_score(sheet_path):
    # รับได้ทั้ง rating sheet ที่กรอกใน Excel และ CSV ที่ดาวน์โหลดจากหน้า HTML (..._rating_filled_<ts>.csv)
    ts = re.search(r"(\d{8}_\d{6})", os.path.basename(sheet_path)).group(1)
    key_path = os.path.join(MODELS_DIR, f"local_llm_nlg_rating_key_{ts}.csv")
    s = pd.read_csv(sheet_path, encoding="utf-8-sig")
    k = pd.read_csv(key_path, encoding="utf-8-sig")
    m = s.merge(k, on="pair")
    recs = []
    for side in ("1", "2"):
        for _, r in m.iterrows():
            recs.append({"candidate": r[f"text_{side}_is"], "fact": r[f"fact_{side}"],
                         "natural": r[f"natural_{side}"], "useful": r[f"useful_{side}"]})
    out = pd.DataFrame(recs).apply(pd.to_numeric, errors="ignore").groupby("candidate").agg(["mean", "count"])
    print(out.round(2).to_string())


def cmd_examples():
    app = load_app()
    _, pool = build_cases(app)
    msgs = few_shot_messages(app, pool)
    for i in range(0, len(msgs), 2):
        print("=" * 80)
        print(msgs[i]["content"][:400], "...")
        print("--- ตอบ ---")
        print(msgs[i + 1]["content"])


def cmd_export_fewshot():
    """เขียนตัวอย่าง few-shot ชุดที่ใช้ในการทดลอง (typhoon2-8b-fewshot) เป็น JSON ให้ app.py โหลด
    ใช้ชุดเดียวกับการทดลองทุกตัวอักษร ผลที่วัดไว้จึงใช้กับระบบจริงได้"""
    app = load_app()
    _, pool = build_cases(app)
    msgs = few_shot_messages(app, pool)
    pairs = [{"prompt": msgs[i]["content"], "answer": msgs[i + 1]["content"]} for i in range(0, len(msgs), 2)]
    ts = pd.Timestamp.now().strftime("%Y%m%d")
    out = os.path.join(MODELS_DIR, f"nlg_few_shot_examples_{ts}.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump({"source": "scripts/experiments/local_llm_nlg_compare.py export-fewshot",
                   "created_at_utc": pd.Timestamp.now(tz="UTC").isoformat(), "examples": pairs},
                  f, ensure_ascii=False, indent=1)
    print(f"{len(pairs)} ตัวอย่าง -> {out}")


if __name__ == "__main__":
    args = sys.argv[1:]
    if not args or args[0] == "run":
        cmd_run(args[1:])
    elif args[0] == "summary":
        cmd_summary()
    elif args[0] == "rating":
        cmd_rating(args[1], args[2], int(args[3]) if len(args) > 3 else 30)
    elif args[0] == "score":
        cmd_score(args[1])
    elif args[0] == "examples":
        cmd_examples()
    elif args[0] == "export-fewshot":
        cmd_export_fewshot()
    else:
        print(__doc__)
