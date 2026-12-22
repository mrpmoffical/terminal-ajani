"""Donanım bilgisi (salt okunur): CPU, RAM, GPU (NVIDIA NVML), diskler, pil, ağ, sistem modeli.

Not: Windows'ta CPU sıcaklığı standart API ile okunamaz (yönetici yetkisi ve üçüncü parti sürücü
gerekir). GPU sıcaklığı, kullanımı, VRAM, güç ve saat hızları NVML ile okunur.
"""

from __future__ import annotations

import asyncio
import platform
import shutil
import subprocess
import sys
import time
from typing import Any

import psutil

from .base import Describe, ToolOutput, ToolRegistry, ToolSpec, obj_schema

IS_WIN = sys.platform == "win32"
SECTIONS = ["system", "cpu", "memory", "gpu", "disk", "battery", "network"]


def _gb(n: float) -> float:
    return round(n / 1024**3, 1)


def gpu_info() -> list[dict[str, Any]]:
    try:
        import pynvml  # nvidia-ml-py

        pynvml.nvmlInit()
        try:
            out = []
            for i in range(pynvml.nvmlDeviceGetCount()):
                h = pynvml.nvmlDeviceGetHandleByIndex(i)
                name = pynvml.nvmlDeviceGetName(h)
                mem = pynvml.nvmlDeviceGetMemoryInfo(h)
                util = pynvml.nvmlDeviceGetUtilizationRates(h)
                info: dict[str, Any] = {
                    "name": name.decode() if isinstance(name, bytes) else name,
                    "vram_total_gb": _gb(mem.total),
                    "vram_used_gb": _gb(mem.used),
                    "gpu_util_pct": util.gpu,
                    "mem_util_pct": util.memory,
                    "temp_c": pynvml.nvmlDeviceGetTemperature(h, pynvml.NVML_TEMPERATURE_GPU),
                }
                for key, fn in (
                    ("power_w", lambda: pynvml.nvmlDeviceGetPowerUsage(h) / 1000),
                    ("power_limit_w", lambda: pynvml.nvmlDeviceGetEnforcedPowerLimit(h) / 1000),
                    ("core_clock_mhz", lambda: pynvml.nvmlDeviceGetClockInfo(h, pynvml.NVML_CLOCK_GRAPHICS)),
                    ("mem_clock_mhz", lambda: pynvml.nvmlDeviceGetClockInfo(h, pynvml.NVML_CLOCK_MEM)),
                    ("fan_pct", lambda: pynvml.nvmlDeviceGetFanSpeed(h)),
                    ("driver", lambda: pynvml.nvmlSystemGetDriverVersion()),
                ):
                    try:
                        val = fn()
                        info[key] = round(val, 1) if isinstance(val, float) else (
                            val.decode() if isinstance(val, bytes) else val)
                    except Exception:
                        pass
                out.append(info)
            return out
        finally:
            pynvml.nvmlShutdown()
    except Exception:
        pass
    # Yedek: nvidia-smi
    smi = shutil.which("nvidia-smi")
    if not smi:
        return []
    fields = "name,memory.total,memory.used,utilization.gpu,temperature.gpu,power.draw,driver_version"
    try:
        res = subprocess.run([smi, f"--query-gpu={fields}", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=10,
                             creationflags=subprocess.CREATE_NO_WINDOW if IS_WIN else 0)
    except Exception:
        return []
    out = []
    for line in res.stdout.strip().splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) >= 7:
            out.append({
                "name": parts[0], "vram_total_gb": round(float(parts[1]) / 1024, 1),
                "vram_used_gb": round(float(parts[2]) / 1024, 1), "gpu_util_pct": parts[3],
                "temp_c": parts[4], "power_w": parts[5], "driver": parts[6],
            })
    return out


def system_info() -> dict[str, Any]:
    info: dict[str, Any] = {
        "os": f"{platform.system()} {platform.release()} ({platform.version()})",
        "hostname": platform.node(),
        "uptime_hours": round((time.time() - psutil.boot_time()) / 3600, 1),
    }
    if IS_WIN:
        try:
            import wmi  # type: ignore

            c = wmi.WMI()
            cs = c.Win32_ComputerSystem()[0]
            bios = c.Win32_BIOS()[0]
            board = c.Win32_BaseBoard()[0]
            info.update({
                "manufacturer": cs.Manufacturer,
                "model": cs.Model,
                "bios": f"{bios.Manufacturer} {bios.SMBIOSBIOSVersion}",
                "motherboard": f"{board.Manufacturer} {board.Product}",
            })
        except Exception:
            pass
    return info


def cpu_info() -> dict[str, Any]:
    freq = psutil.cpu_freq()
    info: dict[str, Any] = {
        "model": platform.processor() or "?",
        "physical_cores": psutil.cpu_count(logical=False),
        "logical_cores": psutil.cpu_count(logical=True),
        "usage_pct": psutil.cpu_percent(interval=0.5),
        "per_core_pct": psutil.cpu_percent(interval=None, percpu=True),
        "freq_mhz": round(freq.current) if freq else None,
    }
    if IS_WIN:
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as k:
                info["model"] = winreg.QueryValueEx(k, "ProcessorNameString")[0].strip()
        except OSError:
            pass
    temps = getattr(psutil, "sensors_temperatures", None)
    if temps:
        try:
            t = temps()
            if t:
                info["temps_c"] = {k: [round(x.current) for x in v] for k, v in t.items()}
        except Exception:
            pass
    return info


def memory_info() -> dict[str, Any]:
    vm, sw = psutil.virtual_memory(), psutil.swap_memory()
    return {"total_gb": _gb(vm.total), "used_gb": _gb(vm.used), "available_gb": _gb(vm.available),
            "usage_pct": vm.percent, "swap_total_gb": _gb(sw.total), "swap_used_gb": _gb(sw.used)}


def disk_info() -> list[dict[str, Any]]:
    out = []
    for part in psutil.disk_partitions(all=False):
        try:
            u = psutil.disk_usage(part.mountpoint)
        except (PermissionError, OSError):
            continue
        out.append({"mount": part.mountpoint, "fs": part.fstype, "total_gb": _gb(u.total),
                    "used_gb": _gb(u.used), "free_gb": _gb(u.free), "usage_pct": u.percent})
    return out


def battery_info() -> dict[str, Any] | None:
    try:
        b = psutil.sensors_battery()
    except Exception:
        return None
    if not b:
        return None
    left = None
    if b.secsleft not in (psutil.POWER_TIME_UNLIMITED, psutil.POWER_TIME_UNKNOWN):
        left = round(b.secsleft / 60)
    return {"percent": round(b.percent), "plugged_in": b.power_plugged, "minutes_left": left}


def network_info() -> dict[str, Any]:
    io = psutil.net_io_counters()
    up = [name for name, s in psutil.net_if_stats().items() if s.isup]
    return {"interfaces_up": up, "sent_gb": _gb(io.bytes_sent), "recv_gb": _gb(io.bytes_recv)}


def collect(sections: list[str]) -> dict[str, Any]:
    fns = {"system": system_info, "cpu": cpu_info, "memory": memory_info, "gpu": gpu_info,
           "disk": disk_info, "battery": battery_info, "network": network_info}
    result: dict[str, Any] = {}
    for s in sections:
        try:
            result[s] = fns[s]()
        except Exception as exc:
            result[s] = f"okunamadı: {exc}"
    return result


def quick_snapshot() -> dict[str, Any]:
    """GUI panosu için hızlı ölçüm (onay gerektirmeyen yerel görüntü; ajan araçlarından ayrı)."""
    vm = psutil.virtual_memory()
    gpus = gpu_info()
    return {"cpu_pct": psutil.cpu_percent(interval=None), "ram_pct": vm.percent,
            "ram_used_gb": _gb(vm.used), "ram_total_gb": _gb(vm.total), "gpu": gpus[0] if gpus else None,
            "battery": battery_info()}


def format_report(data: dict[str, Any]) -> str:
    lines = []
    for section, value in data.items():
        lines.append(f"## {section}")
        if isinstance(value, list):
            for item in value:
                lines.append("  - " + ", ".join(f"{k}={v}" for k, v in item.items()) if isinstance(item, dict) else f"  - {item}")
            if not value:
                lines.append("  (bulunamadı)")
        elif isinstance(value, dict):
            for k, v in value.items():
                lines.append(f"  {k}: {v}")
        else:
            lines.append(f"  {value}")
    return "\n".join(lines)


def register_hardware_tools(registry: ToolRegistry) -> None:
    async def get_hardware_info(args):
        sections = args.get("sections") or SECTIONS
        data = await asyncio.to_thread(collect, sections)
        return ToolOutput(format_report(data))

    registry.register(ToolSpec(
        name="get_hardware_info",
        description=(
            "Donanım durumunu okur (salt okunur): system (model, BIOS), cpu (kullanım, frekans), memory, "
            "gpu (NVIDIA: kullanım, sıcaklık, VRAM, güç, saat), disk, battery, network."
        ),
        input_schema=obj_schema({
            "sections": {"type": "array", "items": {"type": "string", "enum": SECTIONS}, "uniqueItems": True},
        }),
        category="hardware.read",
        handler=get_hardware_info,
        describe=lambda a: Describe(
            "Donanım bilgisi oku: " + ", ".join(a.get("sections") or SECTIONS), scope="hardware", risk="low"
        ),
        tags={"system", "orchestrator"},
    ))
