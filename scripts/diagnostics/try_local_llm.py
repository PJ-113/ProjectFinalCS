import importlib.util
import json
import re
import subprocess
import os
import sys
import time
import unicodedata

import requests

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
APP_PATH = os.path.join(_ROOT, "app.py")


def load_app():
    os.chdir(_ROOT)  # app.py ใช้ path แบบ relative (models/...)
    spec = importlib.util.spec_from_file_location("app_under_test", APP_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def latest_row(app, province=None):
    sql = """SELECT id, date_thai, province, risk_group, daily_avg_pm25, explanation_text, used_fallback, nlg_inputs
             FROM daily_nlg_log WHERE nlg_inputs IS NOT NULL {where} ORDER BY id DESC LIMIT 1"""
    conn = app.get_db_connection()
    try:
        cur = conn.cursor()
        if province:
            cur.execute(sql.format(where="AND province = %s"), (province,))
        else:
            cur.execute(sql.format(where=""))
        r = cur.fetchone()
    finally:
        conn.close()
    if r is None:
        return None
    keys = ["id", "date_thai", "province", "risk_group", "daily_avg_pm25", "explanation_text", "used_fallback",
            "nlg_inputs"]
    row = dict(zip(keys, r))
    if not isinstance(row["nlg_inputs"], dict):
        row["nlg_inputs"] = json.loads(row["nlg_inputs"])
    return row


# โมเดลที่มีโหมดคิด ต้องปิดไม่งั้นใช้ token ไปกับการคิดจนข้อความไม่ทัน num_predict (แบบเดียวกับ local_llm_nlg_compare.py)
THINKING_MODEL_PREFIXES = ("qwen3", "deepseek-r1")


def installed_models(app):
    r = requests.get(f"{app.LOCAL_LLM_URL}/api/tags", timeout=5)
    r.raise_for_status()
    return [m["name"] for m in r.json().get("models") or []]


def is_app_model(app, name):
    return name == app.LOCAL_LLM_MODEL or name.startswith(app.LOCAL_LLM_MODEL + ":")


def loaded_models(app):
    try:
        return [m.get("name") for m in requests.get(f"{app.LOCAL_LLM_URL}/api/ps", timeout=5).json().get("models") or []]
    except (requests.RequestException, ValueError):
        return []


def unload(app, model_name):
    try:
        requests.post(f"{app.LOCAL_LLM_URL}/api/generate", json={"model": model_name, "keep_alive": 0}, timeout=30)
    except requests.RequestException:
        pass
    # Ollama เอาออกแบบ async รอให้หายจาก /api/ps จริง (ไม่เกิน 10 วินาที)
    for _ in range(20):
        if model_name not in loaded_models(app):
            return
        time.sleep(0.5)


def gpu_memory():
    """(ชื่อการ์ด, ใช้อยู่ GB, ทั้งหมด GB) ทั้งการ์ด จาก nvidia-smi ไม่มี nvidia-smi คืน None"""
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.used,memory.total",
                              "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=10)
        name, used, total = [x.strip() for x in out.stdout.strip().splitlines()[0].split(",")]
        return name, float(used) / 1024, float(total) / 1024
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return None


def ram_memory():
    """(ใช้อยู่ GB, ทั้งหมด GB) ของ RAM ทั้งเครื่อง ผ่าน GlobalMemoryStatusEx ของ Windows
    (ไม่ใช้ psutil เพราะไม่ได้อยู่ใน requirements) เครื่องที่ไม่ใช่ Windows คืน None"""
    try:
        import ctypes

        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
        st = MEMORYSTATUSEX()
        st.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
            return None
        gb = 1024 ** 3
        return (st.ullTotalPhys - st.ullAvailPhys) / gb, st.ullTotalPhys / gb
    except (AttributeError, OSError):
        return None


def _same_model(a, b):
    """ชื่อแบบไม่มี tag กับ ":latest" คือโมเดลเดียวกันใน Ollama"""
    def norm(n):
        return n if n and ":" in n.rsplit("/", 1)[-1] else f"{n}:latest"
    return bool(a) and bool(b) and norm(a) == norm(b)


def gpu_status(app, model_name, retries=10):
    """โมเดลอยู่บน GPU กี่ % จาก /api/ps ของ Ollama (แบบเดียวกับคำสั่ง ollama ps)
    บางครั้งหลังสลับโมเดล /api/ps ยังไม่แสดงตัวที่เพิ่งตอบ จึงลองอ่านซ้ำ"""
    for _ in range(retries):
        pct, text = _gpu_status_once(app, model_name)
        if pct is not None:
            return pct, text
        time.sleep(0.5)
    return pct, text


def _gpu_status_once(app, model_name):
    try:
        models = requests.get(f"{app.LOCAL_LLM_URL}/api/ps", timeout=5).json().get("models") or []
    except (requests.RequestException, ValueError):
        return None, "อ่านไม่ได้"
    for m in models:
        if _same_model(m.get("name"), model_name) or _same_model(m.get("model"), model_name):
            size, vram = m.get("size") or 0, m.get("size_vram") or 0
            pct = round(100 * vram / size) if size else 0
            return pct, f"{pct}% GPU (VRAM {vram / 1e9:.1f} GB)"
    # ไม่เจอโมเดลที่เพิ่งตอบ บอกว่าในการ์ดมีอะไรแทน (เช่น แอปที่เปิดอยู่เรียก Typhoon พอดี) ไว้ไล่สาเหตุ
    others = [m.get("name") for m in models]
    return None, f"ไม่ได้โหลดอยู่ (ในการ์ดตอนนั้น: {', '.join(others) or 'ว่าง'})"


def _chat_once(app, model_name, prompt, attempt):
    """เรียก Ollama 1 ครั้งด้วย body แบบเดียวกับแอป (_local_llm_request_body ซึ่งเปลี่ยน seed ตาม attempt)
    เปลี่ยนแค่ชื่อโมเดล คืน (data, เวลาจริง) หรือโยน RequestException"""
    body = app._local_llm_request_body(prompt, attempt)
    body["model"] = model_name
    if not is_app_model(app, model_name):
        body["keep_alive"] = "2m"  # พอให้อ่าน % GPU ได้ แล้วเอาออกเองหลังจบ
    if model_name.startswith(THINKING_MODEL_PREFIXES):
        body["think"] = False
    t0 = time.perf_counter()
    # แอปให้เวลา LOCAL_LLM_TIMEOUT_S (40 s) ที่นี่ให้นานกว่าเพราะรวมเวลาโหลดโมเดลเข้าการ์ดจอครั้งแรกด้วย
    r = requests.post(f"{app.LOCAL_LLM_URL}/api/chat", json=body, timeout=180)
    r.raise_for_status()
    return r.json(), time.perf_counter() - t0


def run_model(app, model_name, prompt, avg, risk_group, trend):
    """ทำแบบเดียวกับ generate_daily_nlg_explanation() ในแอป: ตัดคำทักทายหน้าข้อความ ตรวจด้วย
    validate_health_message ไม่ผ่านขอใหม่ NLG_REGENERATE_ON_INVALID ครั้ง (seed ใหม่) ยังไม่ผ่านใช้ template
    ไม่ได้คำตอบเลยก็ใช้ template (แอปฉบับ local จะไม่บันทึก แล้วลองใหม่รอบหน้า)"""
    for other in loaded_models(app):
        unload(app, other)

    status = app.pm25_status(avg)
    res = {"model": model_name, "error": None, "tries": [], "wall": 0.0, "gen_s": 0.0, "n_out": 0,
           "load_s": 0.0, "prompt_s": 0.0, "prompt_tokens": 0, "final": None, "outcome": None, "level": None}
    for attempt in range(1 + app.NLG_REGENERATE_ON_INVALID):
        try:
            data, wall = _chat_once(app, model_name, prompt, attempt)
        except requests.RequestException as e:
            res["error"] = type(e).__name__
            break
        ns = 1e9
        res["wall"] += wall
        res["gen_s"] += (data.get("eval_duration") or 0) / ns
        res["n_out"] += data.get("eval_count") or 0
        res["load_s"] += (data.get("load_duration") or 0) / ns
        res["prompt_s"] += (data.get("prompt_eval_duration") or 0) / ns
        res["prompt_tokens"] = data.get("prompt_eval_count") or res["prompt_tokens"]
        if attempt == 0:
            # วัดตอนโมเดลยังอยู่ในการ์ด (หลังตอบครั้งแรก) ค่าทั้งการ์ด/ทั้งเครื่องรวมโปรแกรมอื่นด้วย
            res["gpu_pct"], res["gpu_text"] = gpu_status(app, model_name)
            res["gpu_mem"] = gpu_memory()
            res["ram_mem"] = ram_memory()

        text = app._THINK_TAG_RE.sub("", (data.get("message") or {}).get("content") or "").strip()
        if not text:
            res["error"] = "ตอบข้อความว่าง"
            break
        text, greeting = app._strip_leading_greeting(text)
        ok, level, shown = app.validate_health_message(text, avg, risk_group, trend)
        res["level"] = level
        res["tries"].append({"text": text, "ok": ok, "greeting_stripped": greeting,
                             "wrong": [w for w in app._NLG_WRONG_WORDS if w in text]})
        if ok:
            res["final"] = shown  # แก้คำลงท้ายแล้ว แบบที่ผู้ใช้เห็นจริง
            res["outcome"] = "ผ่านครั้งแรก" if attempt == 0 else f"ผ่านครั้งที่ {attempt + 1}"
            break
    if res["final"] is None:
        res["final"] = app._fallback_message(status)
        res["outcome"] = "ไม่ได้คำตอบ -> template" if res["error"] else "ไม่ผ่าน -> template"

    res.setdefault("gpu_pct", None)
    res.setdefault("gpu_mem", None)
    res.setdefault("ram_mem", None)
    res.setdefault("gpu_text", "-")
    res["tps"] = res["n_out"] / res["gen_s"] if res["gen_s"] > 0 else 0
    res["chars"] = len(res["final"])
    if not is_app_model(app, model_name):
        unload(app, model_name)
    return res


# ---------- จัดข้อความภาษาไทยใน terminal ----------
WRAP_WIDTH = 90


def dwidth(text):
    """ความกว้างบนจอ ไม่นับตัวที่วางซ้อนบน/ล่างตัวอื่น"""
    return sum(0 if unicodedata.category(ch) == "Mn" else 1 for ch in str(text))


def pad(text, width, align="<"):
    text = str(text)
    space = " " * max(0, width - dwidth(text))
    return text + space if align == "<" else space + text


def _hard_split(word, width):
    """คำที่ยาวเกินบรรทัด (ภาษาไทยไม่เว้นวรรคระหว่างคำ) ตัดตามความกว้าง ไม่แยกสระ/วรรณยุกต์ออกจากพยัญชนะ"""
    parts, cur = [], ""
    for ch in word:
        if cur and dwidth(cur) >= width and unicodedata.category(ch) != "Mn":
            parts.append(cur)
            cur = ""
        cur += ch
    return parts + [cur] if cur else parts


def wrap(text, indent="", width=WRAP_WIDTH):
    """ตัดบรรทัดที่ช่องว่าง (ภาษาไทยเว้นวรรคระหว่างวลี) คืนสตริงหลายบรรทัด ขึ้นต้นทุกบรรทัดด้วย indent"""
    avail = max(20, width - dwidth(indent))
    lines, cur = [], ""
    for word in str(text).split():
        for chunk in (_hard_split(word, avail) if dwidth(word) > avail else [word]):
            if cur and dwidth(cur) + 1 + dwidth(chunk) > avail:
                lines.append(cur)
                cur = chunk
            else:
                cur = f"{cur} {chunk}" if cur else chunk
    if cur:
        lines.append(cur)
    return "\n".join(indent + line for line in lines) or indent


def print_result(res):
    print("\n" + "-" * 70)
    print(f"[{res['model']}]")
    for k, t in enumerate(res["tries"], 1):
        if t["ok"]:
            continue
        print(f"ครั้งที่ {k} ไม่ผ่านตัวตรวจ (ถูกปัดตก):")
        print(wrap(t["text"], indent="  "))
        if t["wrong"]:
            print(f"  เจอคำผิดที่ดักไว้: {t['wrong']}")
    if res["error"]:
        print(f"เรียกไม่ได้ ({res['error']})")
    if any(t["greeting_stripped"] for t in res["tries"]):
        print("(ตัดคำทักทายหน้าข้อความออกแล้ว แบบเดียวกับแอป)")
    print("ข้อความที่ผู้ใช้จะเห็น:")
    print(wrap(res["final"], indent="  "))
    print(f"\nผล: {res['outcome']}  (ระดับจริง: {res['level']})  เรียกโมเดล {len(res['tries'])} ครั้ง")
    print(f"เวลา: รวม {res['wall']:.2f} s | โหลดโมเดล {res['load_s']:.2f} s | "
          f"อ่าน prompt {res['prompt_s']:.2f} s ({res['prompt_tokens']} token)")
    print(f"      สร้างข้อความ {res['gen_s']:.2f} s ({res['n_out']} token, {res['tps']:.0f} token/s)")
    print(f"ตอนตอบ: โมเดล {res['gpu_text']}")
    print(f"        {_mem_text(res)}")


def _mem_text(res):
    parts = []
    if res.get("gpu_mem"):
        _, used, total = res["gpu_mem"]
        parts.append(f"การ์ดจอทั้งการ์ด {used:.1f}/{total:.1f} GB")
    if res.get("ram_mem"):
        used, total = res["ram_mem"]
        parts.append(f"RAM ทั้งเครื่อง {used:.1f}/{total:.1f} GB")
    return " | ".join(parts) or "อ่านหน่วยความจำไม่ได้"


def print_hardware(title):
    g, r = gpu_memory(), ram_memory()
    gtxt = f"{g[0]} ใช้อยู่ {g[1]:.1f}/{g[2]:.1f} GB" if g else "อ่านการ์ดจอไม่ได้ (ไม่มี nvidia-smi)"
    rtxt = f"RAM ใช้อยู่ {r[0]:.1f}/{r[1]:.1f} GB" if r else "อ่าน RAM ไม่ได้"
    print(f"{title}: {gtxt} | {rtxt}")


def print_summary(results):
    print("\n" + "=" * 70)
    print("สรุป (เวลารวมรวมเวลาโหลดโมเดลเข้าการ์ดจอด้วย ดูเวลาสร้างข้อความแยกในคอลัมน์ gen s)")
    print("VRAM = หน่วยความจำการ์ดที่โมเดลนั้นใช้ (GB, จาก Ollama)")
    head = ["โมเดล", "ผล", "ครั้ง", "รวม s", "gen s", "tok/s", "GPU%", "VRAM"]
    align = ["<", "<", ">", ">", ">", ">", ">", ">"]
    rows = []
    for r in results:
        m = re.search(r"VRAM ([0-9.]+) GB", r.get("gpu_text") or "")
        rows.append([r["model"], r["outcome"], len(r["tries"]), f"{r['wall']:.2f}", f"{r['gen_s']:.2f}",
                     f"{r['tps']:.0f}", "-" if r["gpu_pct"] is None else r["gpu_pct"], m.group(1) if m else "-"])
    # กว้างตามข้อความที่ยาวที่สุดของแต่ละคอลัมน์ นับแบบ dwidth คอลัมน์จึงตรงแม้มีภาษาไทย
    widths = [max(dwidth(x) for x in col) for col in zip(head, *rows)]
    for row in [head, ["-" * w for w in widths]] + rows:
        print("  ".join(pad(x, w, al) for x, w, al in zip(row, widths, align)))


def pick_models(app, wanted):
    installed = installed_models(app)
    if wanted is None:
        chosen = list(installed)
    else:
        chosen = []
        for w in wanted:
            match = w if w in installed else next((m for m in installed if m.startswith(w)), None)
            if match is None:
                print(f"ไม่พบโมเดล '{w}' ใน Ollama (ติดตั้งด้วย: ollama pull {w}) ข้าม")
            elif match not in chosen:
                chosen.append(match)
    # โมเดลของแอปไว้ท้ายสุด ให้ค้างอยู่ในการ์ดจอหลังสคริปต์จบ
    return sorted(chosen, key=lambda m: is_app_model(app, m))


def main():
    args = sys.argv[1:]
    province = next((a for a in args if not a.startswith("--")), None)
    wanted = None
    for a in args:
        if a.startswith("--models="):
            wanted = [m.strip() for m in a.split("=", 1)[1].split(",") if m.strip()]
    print("กำลังโหลด app.py (ใช้เวลาสักครู่ เพราะโหลดโมเดลพยากรณ์ด้วย)...")
    app = load_app()
    if "--typhoon-only" in args:
        wanted = [app.LOCAL_LLM_MODEL]

    try:
        models = pick_models(app, wanted)
    except requests.RequestException as e:
        print(f"เรียก Ollama ไม่ได้ ({type(e).__name__}) เปิด Ollama แล้วหรือยัง? ลอง: ollama ps")
        sys.exit(1)
    if not models:
        print("ไม่มีโมเดลให้ทดลอง")
        sys.exit(1)

    row = latest_row(app, province)
    if row is None:
        print(f"ไม่พบแถวใน daily_nlg_log ที่มี nlg_inputs{' ของ ' + province if province else ''}")
        sys.exit(1)

    inp = row["nlg_inputs"]
    trend_d = inp.get("trend") or {}
    trend = (trend_d.get("direction", "flat"), trend_d.get("period"))
    shap_pairs = [(f["feature"], float(f["shap"])) for f in inp.get("factors", [])]
    avg = float(row["daily_avg_pm25"])
    status = app.pm25_status(avg)
    prompt = app._build_daily_nlg_prompt(avg, status, shap_pairs, row["risk_group"], trend)

    print()
    print("=" * 70)
    print(f"input: แถว id={row['id']}  {row['date_thai']}  {row['province']}  กลุ่ม {row['risk_group']}")
    print(f"       ค่าเฉลี่ย {avg} ({status})  แนวโน้ม {trend[0]}  ปัจจัย {len(shap_pairs)} ตัว")
    print(f"few-shot {len(app._NLG_FEW_SHOT_EXAMPLES)} ตัวอย่าง (ใส่ให้ทุกโมเดล)")
    print(f"โมเดลที่จะลอง ({len(models)}): {', '.join(models)}")
    print("=" * 70)

    print_hardware("เครื่องก่อนเริ่ม")
    app_model_was_loaded = any(is_app_model(app, n) for n in loaded_models(app))
    results = []
    for m in models:
        print(f"\nกำลังเรียก {m} ...", flush=True)
        res = run_model(app, m, prompt, avg, row["risk_group"], trend)
        print_result(res)
        results.append(res)

    print("\n" + "-" * 70)
    print("[Gemini ในแถวเดียวกัน ไว้เทียบ]")
    print(wrap(row["explanation_text"] + ("  (template)" if row["used_fallback"] else ""), indent="  "))

    print_summary(results)
    # ไม่ได้ลอง Typhoon รอบนี้ แต่ตอนเริ่มมันโหลดอยู่ (แอปเปิดอยู่) ใส่กลับเข้าการ์ดจอ แอปจะได้ไม่ต้องรอโหลด
    if app_model_was_loaded and not any(is_app_model(app, n) for n in loaded_models(app)):
        print("\nโหลด Typhoon กลับเข้าการ์ดจอให้แอป...")
        app.warm_up_local_llm()
    print_hardware("\nเครื่องหลังจบ")
    print("\nไม่ได้เขียนอะไรลงฐานข้อมูล")


if __name__ == "__main__":
    main()
