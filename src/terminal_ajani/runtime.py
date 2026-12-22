"""Çalışma zamanı: çekirdek + yerel kontrol sunucusu (CLI) + telefon sunucusu."""

from __future__ import annotations

import asyncio
import logging

from .config import Config
from .core import Core
from .permissions import Approver
from .server import IPCServer

log = logging.getLogger(__name__)


class Runtime:
    def __init__(self, config: Config, desktop_approver: Approver | None = None, on_shutdown=None) -> None:
        self.config = config
        self.shutdown_requested = asyncio.Event()
        # Telefondan "tüm sistemi kapat" gelince çağrılır; masaüstü uygulaması kendi kapanışını bağlar.
        self.on_shutdown = on_shutdown or self.shutdown_requested.set
        self.core = Core(config)
        self.server = IPCServer(self.core)
        self.desktop_approver = desktop_approver
        self.mobile = None
        self.status: dict[str, str] = {}

    async def start(self) -> None:
        try:
            await self.server.start()
            self.status["cli"] = f"127.0.0.1:{self.server.port}"
        except OSError as exc:
            self.status["cli"] = f"başlatılamadı ({exc}); başka bir örnek çalışıyor olabilir"
        if self.config.get("mobile.enabled", True):
            try:
                from .mobile_server import MobileServer

                self.mobile = MobileServer(self.core)
                self.mobile.on_shutdown = self.on_shutdown
                await self.mobile.start()
                self.server.extra_handlers["pair_code"] = self.mobile.pairing_info
                self.status["telefon"] = f"{self.mobile.host}:{self.mobile.port}"
            except Exception as exc:
                self.mobile = None
                self.status["telefon"] = f"kapalı: {exc}"
                log.warning("Telefon sunucusu başlatılamadı: %s", exc)
        else:
            self.status["telefon"] = "kapalı (config: mobile.enabled)"

    async def stop(self) -> None:
        if self.mobile:
            await self.mobile.stop()
        await self.server.stop()
        await self.core.shutdown()


async def run_daemon(config: Config) -> None:
    runtime = Runtime(config)
    await runtime.start()
    for k, v in runtime.status.items():
        print(f"{k}: {v}")
    print("Ajan arka planda çalışıyor. Onaylar CLI veya telefon üzerinden gelir. Durdurmak için Ctrl+C.")
    try:
        await runtime.shutdown_requested.wait()
        print("Telefondan kapatma isteği geldi; kapanıyor.")
    finally:
        await runtime.stop()
