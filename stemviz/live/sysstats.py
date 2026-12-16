"""CPU / RAM / GPU (nvidia-smi si disponible)."""
from __future__ import annotations

import shutil
import subprocess

import psutil


def gpu_stats() -> dict | None:
    if not shutil.which("nvidia-smi"):
        return None
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu",
                              "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=3).stdout
        name, util, used, total, temp = [x.strip() for x in out.splitlines()[0].split(",")]
        return {"name": name, "util": float(util), "mem_used": float(used), "mem_total": float(total), "temp": float(temp)}
    except Exception:
        return None


def snapshot() -> dict:
    vm = psutil.virtual_memory()
    proc = psutil.Process()
    return {
        "cpu": psutil.cpu_percent(interval=None),
        "ram_used_gb": round(vm.used / 1e9, 2), "ram_total_gb": round(vm.total / 1e9, 2), "ram_pct": vm.percent,
        "server_rss_mb": round(proc.memory_info().rss / 1e6, 1),
        "gpu": gpu_stats(),
    }
