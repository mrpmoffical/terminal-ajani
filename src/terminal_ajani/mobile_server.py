"""Telefon sunucusu: Android uygulamasıyla uçtan uca şifreli canlı bağlantı (WebSocket).

Bağlantı yolları (remote.py):
- Aynı Wi-Fi: telefon doğrudan http://<bilgisayar-ip>:47822 adresine bağlanır.
- Ev dışı: Cloudflare hızlı tüneli (https://xxx.trycloudflare.com). Modemde port açılmaz.

Güvenlik:
- Eşleştirme bilgisayar ekranındaki QR ile yapılır; QR 256 bitlik bir anahtar taşır ve tek kullanımlıktır.
- Her mesaj bu anahtardan türetilen oturum anahtarlarıyla AES-256-GCM ile şifrelenir (securechannel.py).
  Anahtarı olmayan biri (aynı ağdaki biri, Cloudflare, ntfy) mesajları okuyamaz, değiştiremez, tekrar oynatamaz.
- Telefondan gelen her işlem yine onay sisteminden geçer; onay kartı telefonda çıkar.
"""

from __future__ import annotations

import asyncio
import base64
import io
import json
import logging
import os
import tempfile
import time
from collections import deque
from pathlib import Path
from typing import Any

from aiohttp import WSMsgType, web

from .config import CATEGORIES
from .context import Channel
from .core import Core
from .devices import DeviceStore
from .permissions import ActionRequest, FutureApprover
from .remote import RemoteAccess
from .safety import classify_command, command_scope
from .securechannel import PROTOCOL, CryptoError, Session, b64d, b64e, encode_qr
from .tools import hardware

log = logging.getLogger(__name__)
FORWARDED = {
    "agent_start", "agent_end", "agent_text", "tool_call", "tool_result", "approval_resolved",
    "terminal_created", "terminal_closed", "terminal_output", "terminal_command", "grants_changed",
    "user_message", "assistant_message",
}
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "Cache-Control": "no-store",
}
HANDSHAKE_TIMEOUT = 10


class MobileClient:
    def __init__(self, ws: web.WebSocketResponse, device, session: Session) -> None:
        self.ws = ws
        self.device = device
        self.session = session
        self.hardware = False
        self._lock = asyncio.Lock()

    async def send(self, obj: dict[str, Any]) -> None:
        if self.ws.closed:
            return
        async with self._lock:  # şifreleme sayacı sırayla artmalı
            try:
                await self.ws.send_str(self.session.seal(obj))
            except (ConnectionError, RuntimeError):
                pass


class MobileServer:
    def __init__(self, core: Core) -> None:
        self.core = core
        self.config = core.config
        self.host = "0.0.0.0" if self.config.get("mobile.lan", True) else "127.0.0.1"
        self.port = int(self.config.get("mobile.port", 47822))
        self.devices = DeviceStore(self.config.devices_path)
        self.clients: set[MobileClient] = set()
        self.approver = FutureApprover(self._broadcast_approval)
        self.channel = Channel("mobile", self.approver, conversation_id="mobile", send_file=self._send_image)
        self._pending_approvals: dict[str, dict] = {}
        self._recent_replies: deque[dict] = deque(maxlen=20)
        self._runner: web.AppRunner | None = None
        self._tasks: list[asyncio.Task] = []
        self._transcriber = None
        self.on_shutdown = None  # Runtime ayarlar: telefondan "tüm sistemi kapat"
        self.remote: RemoteAccess | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self.app = self._build_app()

    # ---- uygulama ----------------------------------------------------------------
    def _build_app(self) -> web.Application:
        app = web.Application(middlewares=[self._headers_mw])
        app.router.add_get("/api/ws", self.handle_ws)
        app.router.add_get("/", self.handle_root)
        return app

    @web.middleware
    async def _headers_mw(self, request, handler):
        resp = await handler(request)
        for k, v in SECURITY_HEADERS.items():
            resp.headers.setdefault(k, v)
        return resp

    async def handle_root(self, request: web.Request) -> web.Response:
        return web.Response(text="Terminal Ajani: telefon uygulamasıyla bağlanın.")

    async def start(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._runner = web.AppRunner(self.app, access_log=None)
        await self._runner.setup()
        site = web.TCPSite(self._runner, self.host, self.port)
        await site.start()
        if self.port == 0:  # testler için
            self.port = site._server.sockets[0].getsockname()[1]  # type: ignore[union-attr]
        self._tasks = [asyncio.create_task(self._forward_events()), asyncio.create_task(self._hardware_loop())]
        self.remote = RemoteAccess(self.config, self.port, lambda: self.devices.keys(include_pending=True),
                                   on_change=lambda: self.core.bus.publish("remote_changed", **self.remote_status()))
        await self.remote.start()

    async def stop(self) -> None:
        if self.remote:
            await self.remote.stop()
        for t in self._tasks:
            t.cancel()
        self.approver.cancel_all()
        for c in list(self.clients):
            await c.ws.close()
        if self._runner:
            await self._runner.cleanup()

    # ---- yardımcılar ---------------------------------------------------------------
    async def broadcast(self, obj: dict[str, Any]) -> None:
        await asyncio.gather(*(c.send(obj) for c in list(self.clients)), return_exceptions=True)

    async def _broadcast_approval(self, req) -> None:
        data = req.to_dict()
        data["timeout"] = int(self.config.get("permissions.approval_timeout_seconds", 120))
        data["created"] = time.time()
        self._pending_approvals[req.id] = data
        await self.broadcast({"type": "approval_request", "request": data})

    async def _send_image(self, path: str, caption: str) -> None:
        raw = Path(path).read_bytes()
        mime = "image/png"
        try:  # telefona daha küçük JPEG gönder
            from PIL import Image

            img = Image.open(io.BytesIO(raw)).convert("RGB")
            buf = io.BytesIO()
            img.save(buf, "JPEG", quality=80)
            raw, mime = buf.getvalue(), "image/jpeg"
        except Exception:
            pass
        data = f"data:{mime};base64," + base64.b64encode(raw).decode("ascii")
        await self.broadcast({"type": "image", "data": data, "caption": caption})

    def state(self) -> dict[str, Any]:
        perms = self.core.permissions
        return {
            "machine": self.config.get("machine") or {},
            "provider": self.config.get("llm.provider", "gemini"),
            "locked": perms.paused,
            "policies": [{"category": c, "label": l, "policy": perms.policy_for(c)} for c, l in CATEGORIES.items()],
            "grants": perms.list_session_grants(),
            "terminals": [dict(t, tail=self.core.terminals.get(t["id"]).tail(150)) for t in self.core.terminals.list()],
            "voice": self._voice_available(),
            "approvals": list(self._pending_approvals.values()),
            "recent_replies": list(self._recent_replies),
        }

    def _voice_available(self) -> bool:
        import importlib.util

        return importlib.util.find_spec("faster_whisper") is not None

    # ---- ses ----------------------------------------------------------------------
    async def _transcribe(self, data: bytes, mime: str) -> str:
        if not self._voice_available():
            raise RuntimeError('Ses tanıma kurulu değil (pip install -e ".[voice]")')
        ext = ".webm" if "webm" in mime else ".ogg" if "ogg" in mime else ".m4a" if "mp4" in mime else ".wav"
        if self._transcriber is None:
            from .interfaces.voice import Transcriber

            self._transcriber = Transcriber(self.config)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / f"ses{ext}"
            path.write_bytes(data)
            return await self._transcriber.transcribe(str(path))

    # ---- canlı bağlantı ------------------------------------------------------------
    async def _handshake(self, ws: web.WebSocketResponse):
        """Düz metin selamlaşma, ardından şifreli ilk mesaj. (cihaz, oturum, ilk mesaj) ya da None döndürür."""
        try:
            first = await ws.receive(timeout=HANDSHAKE_TIMEOUT)
            hello = json.loads(first.data) if first.type == WSMsgType.TEXT else {}
            cn = b64d(str(hello.get("cn", "")))
        except (asyncio.TimeoutError, ValueError, TypeError):
            return None
        if hello.get("t") != "hello" or hello.get("v") != PROTOCOL or len(cn) != 16:
            await ws.send_str(json.dumps({"t": "error", "code": "protocol", "message": "Uygulama sürümü uyumsuz"}))
            return None
        dev = self.devices.get(hello.get("dev")) if hello.get("dev") else None
        pending = self.devices.pending(str(hello.get("pid"))) if hello.get("pid") else None
        if dev is None and pending is None:
            code = "unknown_device" if hello.get("dev") else "pairing_expired"
            await ws.send_str(json.dumps({"t": "error", "code": code}))
            return None
        sn = os.urandom(16)
        await ws.send_str(json.dumps({"t": "challenge", "v": PROTOCOL, "sn": b64e(sn)}))
        session = Session(dev.key if dev else pending.key, cn, sn, is_server=True)
        try:
            msg = await ws.receive(timeout=HANDSHAKE_TIMEOUT)
            if msg.type != WSMsgType.TEXT:
                return None
            body = session.open(msg.data)
        except (asyncio.TimeoutError, CryptoError, ValueError):
            if pending is not None:
                self.devices.pairing_failed(pending.pid)
            self.core.audit.write("mobile_auth_failed", device=dev.id if dev else None, pairing=bool(pending))
            await asyncio.sleep(1.0)  # deneme yavaşlatma
            return None
        if pending is not None:
            if body.get("t") != "pair":
                return None
            dev = self.devices.complete_pairing(pending.pid, str(body.get("name", "Telefon")))
            if dev is None:
                return None
            self.core.audit.write("device_paired", device=dev.public())
            self.core.bus.publish("devices_changed", devices=self.devices.list())
            if self.remote:
                self.remote.republish()
        elif body.get("t") != "auth":
            return None
        return dev, session

    async def handle_ws(self, request: web.Request) -> web.StreamResponse:
        ws = web.WebSocketResponse(heartbeat=25, max_msg_size=24 * 1024 * 1024)
        await ws.prepare(request)
        result = await self._handshake(ws)
        if result is None:
            await ws.close()
            return ws
        dev, session = result
        client = MobileClient(ws, dev, session)
        self.clients.add(client)
        self.devices.touch(dev.id)
        await client.send({"type": "hello", "device": dev.public(), "addresses": self._addresses(), **self.state()})
        tasks: set[asyncio.Task] = set()
        try:
            async for msg in ws:
                if msg.type != WSMsgType.TEXT:
                    continue
                if self.devices.get(dev.id) is None:  # cihaz bu arada kaldırıldıysa
                    await client.send({"type": "unauthorized"})
                    break
                try:
                    data = session.open(msg.data)
                except (CryptoError, ValueError):
                    self.core.audit.write("mobile_bad_frame", device=dev.id)
                    break  # bozuk/tekrar edilmiş mesaj: bağlantıyı kes
                t = asyncio.create_task(self._dispatch(client, data))
                tasks.add(t)
                t.add_done_callback(tasks.discard)
        finally:
            # Süren istekler bağlantı kopsa da devam eder; yanıt, telefon yeniden bağlanınca "hello" ile gelir.
            self.clients.discard(client)
        return ws

    async def _dispatch(self, client: MobileClient, data: dict[str, Any]) -> None:
        kind = data.get("type")
        core = self.core
        if kind == "prompt":
            text = str(data.get("text", "")).strip()
            if not text:
                return
            reply = await core.handle(text, self.channel)
            item = {"type": "reply", "id": data.get("id"), "text": reply}
            self._recent_replies.append(item)
            await self.broadcast(item)
        elif kind == "approval_response":
            rid = str(data.get("id"))
            if self.approver.resolve(rid, str(data.get("decision", "deny"))):
                self._pending_approvals.pop(rid, None)
                await self.broadcast({"type": "approval_closed", "id": rid, "decision": data.get("decision")})
        elif kind == "command":  # /dur, /kilit, /kilitac, /izinsifirla, /yeni
            reply = await core.command(str(data.get("text", "")), self.channel)
            await client.send({"type": "notice", "text": reply})
            await self.broadcast({"type": "state", **self.state()})
        elif kind == "set_policy":
            # Telefondan izinler yalnızca sıkılaştırılabilir (Sor / Kapalı). "İzinli" yalnızca bilgisayardan
            # verilir; böylece ele geçirilmiş bir telefon onay adımını kapatamaz.
            if str(data.get("policy")) == "allow":
                await client.send({"type": "notice", "level": "error",
                                   "text": "'İzinli' yalnızca bilgisayardan ayarlanabilir. Telefondan Sor veya Kapalı seçebilirsiniz."})
                await client.send({"type": "state", **self.state()})
                return
            try:
                core.permissions.set_policy(str(data.get("category")), str(data.get("policy")))
            except ValueError as exc:
                await client.send({"type": "notice", "text": str(exc)})
                return
            core.config.save()
            core.audit.write("policy_changed", category=data.get("category"), policy=data.get("policy"),
                             by=f"mobile:{client.device.name}")
            await self.broadcast({"type": "state", **self.state()})
        elif kind == "terminal_command":  # telefondan yazılan komut: ajan komutlarıyla aynı izin kurallarından geçer
            tid, cmd = str(data.get("terminal_id")), str(data.get("command", "")).strip()
            if not cmd:
                return
            core.audit.write("user_terminal_command", terminal_id=tid, command=cmd, by=f"mobile:{client.device.name}")
            if self.config.get("mobile.terminal_approval", True):
                risk, reason = classify_command(cmd)
                req = ActionRequest(tool="phone_terminal", category="terminal.execute",
                                    summary=f"[{tid}] {cmd}", scope=command_scope(cmd), risk=risk,
                                    details=f"{reason} (telefondan elle yazıldı)", channel=self.channel.name,
                                    agent=f"telefon: {client.device.name}")
                auth = await core.permissions.authorize(req, self.approver)
                if not auth.allowed:
                    core.bus.publish("terminal_output", terminal_id=tid, line=f"[izin verilmedi] {auth.reason}")
                    return
            try:
                session = core.terminals.get(tid)
                await session.run(cmd, float(self.config.get("terminal.command_timeout_seconds", 120)))
            except Exception as exc:
                core.bus.publish("terminal_output", terminal_id=tid, line=f"[hata] {exc}")
        elif kind == "terminal_create":
            try:
                core.terminals.create(name=str(data.get("name") or "") or None)
            except Exception as exc:
                await client.send({"type": "notice", "text": str(exc)})
        elif kind == "terminal_close":
            try:
                core.terminals.close(str(data.get("terminal_id")))
            except KeyError:
                pass
        elif kind == "hardware":
            client.hardware = bool(data.get("on"))
            if client.hardware:
                await client.send({"type": "hardware", "data": await asyncio.to_thread(hardware.quick_snapshot)})
        elif kind == "voice":
            try:
                text = await self._transcribe(b64d(str(data.get("data", ""))), str(data.get("mime", "")))
                await client.send({"type": "voice_text", "id": data.get("id"), "text": text})
            except Exception as exc:
                await client.send({"type": "voice_text", "id": data.get("id"), "error": f"Ses çözülemedi: {exc}"})
        elif kind == "shutdown":
            core.audit.write("system_shutdown", device=client.device.public(), by="mobile")
            if not self.on_shutdown:
                await client.send({"type": "notice", "level": "error", "text": "Bu modda uzaktan kapatma yok."})
                return
            await self.broadcast({"type": "shutdown", "by": client.device.name})
            asyncio.get_running_loop().call_later(0.5, self.on_shutdown)
        elif kind == "unpair":
            self.devices.revoke(client.device.id)
            core.audit.write("device_revoked", device=client.device.public(), by="self")
            core.bus.publish("devices_changed", devices=self.devices.list())
            await client.ws.close()

    async def _forward_events(self) -> None:
        q = self.core.bus.subscribe()
        try:
            while True:
                ev = await q.get()
                if ev.type == "approval_resolved":
                    rid = ev.data["request"]["id"]
                    if self._pending_approvals.pop(rid, None) is not None:
                        await self.broadcast({"type": "approval_closed", "id": rid,
                                              "decision": ev.data.get("decision")})
                    continue
                if ev.type == "devices_changed":
                    await self._drop_revoked()
                    continue
                if ev.type in FORWARDED and self.clients:
                    if ev.type in ("user_message", "assistant_message") and ev.data.get("channel") == "mobile":
                        continue  # telefonun kendi mesajları zaten ekranda
                    await self.broadcast({"type": "event", "event": ev.to_dict()})
        finally:
            self.core.bus.unsubscribe(q)

    async def _drop_revoked(self) -> None:
        ids = {d["id"] for d in self.devices.list()}
        for c in list(self.clients):
            if c.device.id not in ids:
                await c.send({"type": "unauthorized"})
                await c.ws.close()

    async def _hardware_loop(self) -> None:
        while True:
            await asyncio.sleep(2.5)
            watchers = [c for c in self.clients if c.hardware]
            if not watchers:
                continue
            try:
                snap = await asyncio.to_thread(hardware.quick_snapshot)
            except Exception:
                continue
            await asyncio.gather(*(c.send({"type": "hardware", "data": snap}) for c in watchers))

    # ---- masaüstünden / CLI'dan çağrılanlar --------------------------------------------
    def _addresses(self) -> dict[str, Any]:
        if self.remote:
            return self.remote.addresses()
        from .remote import lan_addresses

        return {"lan": [f"http://{ip}:{self.port}" for ip in lan_addresses()], "tunnel": ""}

    def remote_status(self) -> dict[str, Any]:
        r = self.remote
        return {"lan": self._addresses()["lan"] if self.host != "127.0.0.1" else [],
                "tunnel": r.tunnel_url if r else "", "tunnel_status": r.status if r else "kapalı",
                "rendezvous": r.ntfy if r and r.enabled else ""}

    def pairing_info(self) -> dict[str, Any]:
        """Yeni tek kullanımlık eşleştirme QR'ı üretir (anahtar + bilgisayarın adresleri)."""
        minutes = float(self.config.get("mobile.pairing_code_minutes", 10))
        pending = self.devices.new_pairing(minutes)
        st = self.remote_status()
        payload = {"v": PROTOCOL, "p": pending.pid, "k": b64e(pending.key), "l": st["lan"], "t": st["tunnel"],
                   "r": st["rendezvous"], "n": (self.config.get("machine.model") or "")[:40]}
        self.core.audit.write("pairing_code_created")
        if self.remote:
            self.call_soon(self.remote.republish)
        return {"qr": encode_qr(payload), "minutes": minutes, **st}

    def call_soon(self, fn) -> None:
        """pairing_info masaüstünün iş parçacığından da çağrılabilir: asyncio işini döngüye aktar."""
        loop = self._loop
        if loop is None:
            return
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is loop:
            fn()
        else:
            loop.call_soon_threadsafe(fn)

    def revoke_device(self, device_id: str) -> None:
        if self.devices.revoke(device_id):
            self.core.audit.write("device_revoked", device_id=device_id, by="desktop")
            self.core.bus.publish("devices_changed", devices=self.devices.list())
