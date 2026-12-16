"""
วัดการใช้ทรัพยากรฮาร์ดแวร์ของ Local LLM แต่ละตัว (ส่วนหนึ่งของการทดลอง local_llm_nlg_compare.py)

ทำทีละโมเดล:
1. สั่ง Ollama ปล่อยโมเดลทุกตัวออกจาก VRAM แล้ววัด VRAM ตั้งต้น (โปรแกรมอื่นบนเครื่องใช้อยู่เท่าไร)
2. โหลดโมเดล วัดเวลาโหลด, ขนาดที่ Ollama รายงาน (size / size_vram), VRAM, RAM ของ process Ollama
3. สร้างข้อความ N_PROMPTS ครั้งด้วย prompt จริงชุดเดียวกับ local_llm_nlg_compare.py
   ระหว่างนั้นอ่าน nvidia-smi ทุก SAMPLE_INTERVAL_S วินาที (VRAM, % GPU, กำลังไฟ)
   และเก็บ token/s จาก eval_count / eval_duration ที่ Ollama ส่งกลับมา
4. ปล่อยโมเดลออกก่อนไปตัวถัดไป ตัวเลขแต่ละโมเดลจะได้ไม่ปนกัน

ผล: models/local_llm_hw_usage_{summary,samples}_<ts>.csv
ตัวเลข VRAM เป็นของทั้งการ์ด (nvidia-smi) จึงรายงานทั้งค่าดิบและค่าที่ลบ VRAM ตั้งต้นแล้ว
"""
import importlib.util
import os
import subprocess
import sys
import threading
import time

sys.stdout.reconfigure(encoding="utf-8")

import numpy as np
import pandas as pd
import requests

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MODELS_DIR = os.path.join(_ROOT, "models")
OLLAMA_URL = "http://127.0.0.1:11434"
N_PROMPTS = 20
SAMPLE_INTERVAL_S = 0.5
OPTIONS = {"temperature": 0.3, "seed": 42, "num_ctx": 8192, "num_predict": 400}

LOCAL_MODELS = {
    "typhoon2-8b": {"model": "scb10x/llama3.1-typhoon2-8b-instruct"},
    "qwen3-8b": {"model": "qwen3:8b", "think": False},
    "gemma3-4b": {"model": "gemma3:4b"},
}


def load_compare_module():
    path = os.path.join(_ROOT, "scripts", "experiments", "local_llm_nlg_compare.py")
    spec = importlib.util.spec_from_file_location("local_llm_nlg_compare", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def gpu_now():
    out = subprocess.run(
        ["nvidia-smi", "--query-gpu=memory.used,memory.total,utilization.gpu,power.draw",
         "--format=csv,noheader,nounits"], capture_output=True, text=True, check=True).stdout.strip()
    used, total, util, power = [float(x) for x in out.split(",")]
    return {"vram_used_mb": used, "vram_total_mb": total, "gpu_util_pct": util, "power_w": power}


def ollama_ram_mb():
    """RAM (working set) รวมของ process Ollama ทั้งหมด (ตัว server + runner ที่โหลดโมเดล)
    runner ที่โหลดโมเดลจริงชื่อ llama-server ไม่ได้ขึ้นต้นด้วย ollama ต้องรวมด้วย (รอบแรกลืม ได้แค่ ~140 MB)"""
    cmd = ("(Get-Process -Name 'ollama*','llama-server' -ErrorAction SilentlyContinue | "
           "Measure-Object WorkingSet64 -Sum).Sum")
    out = subprocess.run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True, text=True).stdout.strip()
    return round(float(out) / 2**20, 1) if out else None


def unload_all():
    for m in requests.get(f"{OLLAMA_URL}/api/ps", timeout=10).json().get("models", []):
        requests.post(f"{OLLAMA_URL}/api/generate", json={"model": m["name"], "keep_alive": 0}, timeout=60)
    for _ in range(30):
        if not requests.get(f"{OLLAMA_URL}/api/ps", timeout=10).json().get("models"):
            return
        time.sleep(1)


def disk_size_gb(model):
    for m in requests.get(f"{OLLAMA_URL}/api/tags", timeout=10).json().get("models", []):
        if m["name"] in (model, model + ":latest"):
            return round(m["size"] / 1e9, 2)
    return None


class GpuSampler(threading.Thread):
    def __init__(self):
        super().__init__(daemon=True)
        self.samples, self._halt = [], threading.Event()

    def run(self):
        while not self._halt.is_set():
            s = gpu_now()
            s["t"] = time.monotonic()
            self.samples.append(s)
            self._halt.wait(SAMPLE_INTERVAL_S)

    def stop(self):
        self._halt.set()
        self.join()


def main():
    ts = pd.Timestamp.now().strftime("%Y%m%d_%H%M%S")
    cmp = load_compare_module()
    app = cmp.load_app()
    cases, _ = cmp.build_cases(app)
    real = [c for c in cases if c["set"] == "real"]
    rng = np.random.default_rng(cmp.SEED)
    picked = [real[i] for i in rng.choice(len(real), size=N_PROMPTS, replace=False)]
    prompts = [cmp.build_prompt(app, c)[1] for c in picked]

    summary, all_samples = [], []
    for name, cfg in LOCAL_MODELS.items():
        print(f"== {name}")
        unload_all()
        time.sleep(2)
        base = gpu_now()
        base_ram = ollama_ram_mb()

        t0 = time.monotonic()
        requests.post(f"{OLLAMA_URL}/api/generate", json={"model": cfg["model"], "prompt": "", "keep_alive": "10m"},
                      timeout=300).raise_for_status()
        load_s = time.monotonic() - t0
        ps = next(m for m in requests.get(f"{OLLAMA_URL}/api/ps", timeout=10).json()["models"]
                  if m["name"].startswith(cfg["model"]))
        loaded = gpu_now()
        loaded_ram = ollama_ram_mb()

        sampler = GpuSampler()
        sampler.start()
        tok_s, prompt_tok, out_tok, lat = [], [], [], []
        for p in prompts:
            body = {"model": cfg["model"], "stream": False, "options": OPTIONS, "keep_alive": "10m",
                    "messages": [{"role": "system", "content": app._NLG_SYSTEM_PROMPT}, {"role": "user", "content": p}]}
            if "think" in cfg:
                body["think"] = cfg["think"]
            t1 = time.monotonic()
            r = requests.post(f"{OLLAMA_URL}/api/chat", json=body, timeout=300).json()
            lat.append(time.monotonic() - t1)
            prompt_tok.append(r.get("prompt_eval_count", 0))
            out_tok.append(r.get("eval_count", 0))
            if r.get("eval_duration"):
                tok_s.append(r["eval_count"] / (r["eval_duration"] / 1e9))
        peak_ram = ollama_ram_mb()
        sampler.stop()
        smp = pd.DataFrame(sampler.samples)
        smp["candidate"] = name
        all_samples.append(smp)

        summary.append({
            "candidate": name, "model": cfg["model"], "disk_gb": disk_size_gb(cfg["model"]),
            "load_s": round(load_s, 1),
            "ollama_size_gb": round(ps["size"] / 1e9, 2), "ollama_size_vram_gb": round(ps["size_vram"] / 1e9, 2),
            "on_gpu_pct": round(100 * ps["size_vram"] / ps["size"], 1),
            "vram_baseline_mb": base["vram_used_mb"], "vram_total_mb": base["vram_total_mb"],
            "vram_loaded_mb": loaded["vram_used_mb"],
            "vram_model_mb": loaded["vram_used_mb"] - base["vram_used_mb"],
            "vram_peak_during_gen_mb": smp["vram_used_mb"].max(),
            "vram_peak_model_mb": smp["vram_used_mb"].max() - base["vram_used_mb"],
            "gpu_util_mean_pct": round(smp["gpu_util_pct"].mean(), 1),
            "gpu_util_max_pct": smp["gpu_util_pct"].max(),
            "power_mean_w": round(smp["power_w"].mean(), 1), "power_max_w": smp["power_w"].max(),
            "power_idle_w": base["power_w"],
            "ollama_ram_before_mb": base_ram, "ollama_ram_loaded_mb": loaded_ram, "ollama_ram_after_gen_mb": peak_ram,
            "n_prompts": len(prompts),
            "prompt_tokens_mean": round(float(np.mean(prompt_tok)), 1),
            "output_tokens_mean": round(float(np.mean(out_tok)), 1),
            "gen_tokens_per_s": round(float(np.mean(tok_s)), 1) if tok_s else None,
            "latency_p50_s": round(float(np.median(lat)), 2),
            "latency_p95_s": round(float(np.quantile(lat, 0.95)), 2),
            # พลังงานต่อข้อความโดยประมาณ = กำลังไฟเฉลี่ยของการ์ด x เวลาต่อข้อความ (ไม่รวม CPU/จอ)
            "energy_wh_per_msg": round(smp["power_w"].mean() * float(np.mean(lat)) / 3600, 4),
        })
        print({k: summary[-1][k] for k in ("vram_model_mb", "vram_peak_model_mb", "gpu_util_mean_pct",
                                            "gen_tokens_per_s", "latency_p50_s", "power_mean_w")})
    unload_all()

    out_s = os.path.join(MODELS_DIR, f"local_llm_hw_usage_summary_{ts}.csv")
    out_m = os.path.join(MODELS_DIR, f"local_llm_hw_usage_samples_{ts}.csv")
    pd.DataFrame(summary).to_csv(out_s, index=False, encoding="utf-8-sig")
    pd.concat(all_samples, ignore_index=True).to_csv(out_m, index=False, encoding="utf-8-sig")
    pd.set_option("display.width", 250)
    pd.set_option("display.max_columns", 40)
    print(pd.DataFrame(summary).T.to_string())
    print(f"-> {out_s}\n-> {out_m}")


if __name__ == "__main__":
    main()
