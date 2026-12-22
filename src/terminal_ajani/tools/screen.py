"""Ekran görüntüsü (görsel olarak Claude'a gönderilir; ekranda ne olduğunu anlamak için)."""

from __future__ import annotations

import asyncio
import time
from pathlib import Path

from .base import Describe, ToolOutput, ToolRegistry, ToolSpec, obj_schema


def _capture(out_dir: Path, monitor: int) -> Path:
    import mss
    from PIL import Image

    out_dir.mkdir(parents=True, exist_ok=True)
    with mss.mss() as sct:
        mon = sct.monitors[min(monitor, len(sct.monitors) - 1)]
        shot = sct.grab(mon)
        img = Image.frombytes("RGB", shot.size, shot.rgb)
    img.thumbnail((1568, 1568))  # görsel giriş için önerilen üst sınır
    path = out_dir / f"ekran_{time.strftime('%Y%m%d_%H%M%S')}.png"
    img.save(path)
    return path


def register_screen_tools(registry: ToolRegistry, out_dir: Path) -> None:
    async def take_screenshot(args):
        path = await asyncio.to_thread(_capture, out_dir, int(args.get("monitor", 1)))
        return ToolOutput(f"Ekran görüntüsü alındı: {path}", image_path=str(path))

    registry.register(ToolSpec(
        name="take_screenshot",
        description="Ekranın görüntüsünü alır ve görsel olarak inceler. monitor: 1 = ana ekran, 0 = tüm ekranlar.",
        input_schema=obj_schema({"monitor": {"type": "integer", "minimum": 0, "maximum": 8}}),
        category="screen.capture",
        handler=take_screenshot,
        describe=lambda a: Describe("Ekran görüntüsü al", scope="screen", risk="medium"),
        tags={"system", "orchestrator"},
    ))
