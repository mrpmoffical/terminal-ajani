"""İşlem listeleme ve sonlandırma."""

from __future__ import annotations

import asyncio

import psutil

from .base import Describe, ToolOutput, ToolRegistry, ToolSpec, obj_schema

PROTECTED = {"system", "system idle process", "csrss.exe", "wininit.exe", "winlogon.exe", "lsass.exe",
             "services.exe", "smss.exe", "svchost.exe", "dwm.exe", "explorer.exe", "init", "systemd"}


def _list(sort_by: str, limit: int, name_filter: str | None) -> str:
    procs = list(psutil.process_iter(["pid", "name", "memory_info", "username"]))
    for p in procs:
        try:
            p.cpu_percent(None)
        except psutil.Error:
            pass
    import time
    time.sleep(0.5)
    rows = []
    for p in procs:
        try:
            name = p.info["name"] or "?"
            if name_filter and name_filter.lower() not in name.lower():
                continue
            mem = p.info["memory_info"].rss / 1024**2 if p.info["memory_info"] else 0
            rows.append((p.info["pid"], name, p.cpu_percent(None), mem))
        except psutil.Error:
            continue
    key = (lambda r: r[2]) if sort_by == "cpu" else (lambda r: r[3])
    rows.sort(key=key, reverse=True)
    lines = [f"{'PID':>7}  {'CPU%':>6}  {'RAM MB':>8}  AD"]
    lines += [f"{pid:>7}  {cpu:>6.1f}  {mem:>8.0f}  {name}" for pid, name, cpu, mem in rows[:limit]]
    return "\n".join(lines)


def register_process_tools(registry: ToolRegistry) -> None:
    async def list_processes(args):
        text = await asyncio.to_thread(_list, args.get("sort_by", "memory"), int(args.get("limit", 25)),
                                       args.get("name_filter"))
        return ToolOutput(text)

    registry.register(ToolSpec(
        name="list_processes",
        description="Çalışan işlemleri CPU veya RAM kullanımına göre listeler.",
        input_schema=obj_schema({
            "sort_by": {"type": "string", "enum": ["cpu", "memory"]},
            "limit": {"type": "integer", "minimum": 1, "maximum": 200},
            "name_filter": {"type": "string"},
        }),
        category="process.read",
        handler=list_processes,
        describe=lambda a: Describe("Çalışan işlemleri listele", scope="processes", risk="low"),
        tags={"system", "orchestrator"},
    ))

    def describe_kill(args) -> Describe:
        try:
            name = psutil.Process(args["pid"]).name()
        except psutil.Error:
            name = "?"
        return Describe(f"İşlemi sonlandır: PID {args['pid']} ({name})", scope=f"kill:{name.lower()}", risk="high")

    async def kill_process(args):
        proc = psutil.Process(args["pid"])
        name = proc.name()
        if name.lower() in PROTECTED:
            return ToolOutput(f"{name} korumalı bir sistem işlemi; sonlandırılmadı.", is_error=True)
        proc.kill() if args.get("force") else proc.terminate()
        try:
            await asyncio.to_thread(proc.wait, 5)
        except psutil.TimeoutExpired:
            return ToolOutput(f"{name} ({args['pid']}) sonlanma sinyali aldı ama hâlâ çalışıyor.")
        return ToolOutput(f"{name} ({args['pid']}) sonlandırıldı.")

    registry.register(ToolSpec(
        name="kill_process",
        description="PID ile bir işlemi sonlandırır (kritik sistem işlemleri korunur).",
        input_schema=obj_schema({"pid": {"type": "integer", "minimum": 1}, "force": {"type": "boolean"}}, ["pid"]),
        category="process.kill",
        handler=kill_process,
        describe=describe_kill,
        tags={"system"},
    ))
