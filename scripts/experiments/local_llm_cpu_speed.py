"""
วัดความเร็ว Typhoon 2 8B เมื่อรันบน CPU อย่างเดียว (num_gpu=0) ด้วย prompt จริงชุดเดียวกับการทดลอง local_llm_nlg_compare.py
ตอบคำถาม: ถ้า deploy บนเซิร์ฟเวอร์ที่ไม่มี GPU สรุปวันนี้ (สร้างเบื้องหลังวันละ ≤60 ข้อความ) ยังใช้ได้ไหม

ผล: models/local_llm_cpu_speed_<ts>.csv (รายข้อความ) และสรุปที่พิมพ์ออกมา
หมายเหตุ: CPU ของเครื่องพัฒนา (Core Ultra 7 255HX) แรงกว่า VPS ทั่วไปมาก ตัวเลขนี้จึงเป็นขอบล่างของเวลา
"""
import importlib.util
import os
import subprocess
import sys
import time

sys.stdout.reconfigure(encoding="utf-8")

import numpy as np
import pandas as pd
import requests

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OLLAMA_URL = "http://127.0.0.1:11434"
MODEL = "scb10x/llama3.1-typhoon2-8b-instruct"
N_PROMPTS = 8
OPTIONS = {"temperature": 0.3, "seed": 42, "num_ctx": 8192, "num_predict": 400, "num_gpu": 0}


def load_module(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def runner_ram_gb():
    cmd = "(Get-Process -Name 'llama-server' -ErrorAction SilentlyContinue | Measure-Object WorkingSet64 -Sum).Sum"
    out = subprocess.run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True, text=True).stdout.strip()
    return round(float(out) / 2**30, 2) if out else None


def main():
    cmp = load_module(os.path.join(_ROOT, "scripts", "experiments", "local_llm_nlg_compare.py"), "cmp")
    app = cmp.load_app()
    cases, pool = cmp.build_cases(app)
    real = [c for c in cases if c["set"] == "real"]
    rng = np.random.default_rng(cmp.SEED)
    picked = [real[i] for i in rng.choice(len(real), size=N_PROMPTS, replace=False)]
    few = cmp.few_shot_messages(app, pool)  # ตั้งค่าเดียวกับที่ใช้ในระบบ (few-shot)

    rows = []
    for i, c in enumerate(picked, 1):
        status, prompt = cmp.build_prompt(app, c)
        body = {"model": MODEL, "stream": False, "options": OPTIONS, "keep_alive": "5m",
                "messages": [{"role": "system", "content": app._NLG_SYSTEM_PROMPT}] + few
                            + [{"role": "user", "content": prompt}]}
        t0 = time.monotonic()
        r = requests.post(f"{OLLAMA_URL}/api/chat", json=body, timeout=900).json()
        total = time.monotonic() - t0
        text = (r.get("message") or {}).get("content", "")
        ok = app.validate_health_message(text, c["daily_avg_pm25"], c["risk_group"], c["trend"])[0]
        rows.append({
            "i": i, "case_id": c["case_id"], "total_s": round(total, 1),
            "load_s": round(r.get("load_duration", 0) / 1e9, 1),
            "prompt_tokens": r.get("prompt_eval_count"), "prompt_eval_s": round(r.get("prompt_eval_duration", 0) / 1e9, 1),
            "output_tokens": r.get("eval_count"), "gen_s": round(r.get("eval_duration", 0) / 1e9, 1),
            "gen_tok_per_s": round(r["eval_count"] / (r["eval_duration"] / 1e9), 1) if r.get("eval_duration") else None,
            "valid": ok, "runner_ram_gb": runner_ram_gb(),
        })
        print(rows[-1])
    df = pd.DataFrame(rows)
    ts = pd.Timestamp.now().strftime("%Y%m%d_%H%M%S")
    out = os.path.join(_ROOT, "models", f"local_llm_cpu_speed_{ts}.csv")
    df.to_csv(out, index=False, encoding="utf-8-sig")
    warm = df.iloc[1:]  # ข้อความแรกรวมเวลาโหลดโมเดลเข้า RAM
    print(f"\nโหลดโมเดล (ครั้งแรก): {df.load_s.iloc[0]} s")
    print(f"ต่อข้อความ (ไม่นับครั้งแรก): median {warm.total_s.median()} s, max {warm.total_s.max()} s")
    print(f"สร้างข้อความ: {warm.gen_tok_per_s.median()} token/s, อ่าน prompt {warm.prompt_eval_s.median()} s")
    print(f"ผ่านตัวตรวจ: {df.valid.mean():.0%}, RAM ของ runner: {df.runner_ram_gb.max()} GB")
    print(f"60 ข้อความ/วัน ≈ {round(warm.total_s.median() * 60 / 60, 1)} นาที")
    print(f"-> {out}")


if __name__ == "__main__":
    main()
