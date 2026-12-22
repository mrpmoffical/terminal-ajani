"""Yerel kontrol sunucusu (yalnızca 127.0.0.1).

Masaüstü uygulaması veya `ajan daemon` çalışırken, bilgisayar terminalindeki `ajan` komutu bu sunucuya
bağlanır; böylece CLI, masaüstü ve telefon aynı ajan beynini, aynı terminalleri paylaşır.
Bağlantı, kullanıcı klasöründeki rastgele bir belirteçle (token) doğrulanır.
Protokol: satır başına bir JSON nesnesi.
"""

from __future__ import annotations

import asyncio
import hmac
import json
import os
import secrets
from typing import Any

from .context import Channel
from .core import Core
from .permissions import FutureApprover

FORWARDED_EVENTS = {"agent_start", "agent_end", "agent_text", "tool_call", "tool_result", "approval_resolved"}


def write_token(path) -> str:
    token = secrets.token_urlsafe(32)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(token, encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return token


class IPCServer:
    def __init__(self, core: Core) -> None:
        self.core = core
        self.host = core.config.get("server.host", "127.0.0.1")
        self.port = int(core.config.get("server.port", 47821))
        if self.host not in ("127.0.0.1", "localhost", "::1"):
            raise ValueError("Kontrol sunucusu yalnızca yerel adreste dinleyebilir.")
        self.token = write_token(core.config.token_path)
        self._server: asyncio.AbstractServer | None = None
        # Çalışma zamanının eklediği ek istekler (ör. "pair_code" -> telefon eşleştirme kodu)
        self.extra_handlers: dict[str, Any] = {}

    async def start(self) -> None:
        self._server = await asyncio.start_server(self._client, self.host, self.port, limit=2**22)

    async def stop(self) -> None:
        if self._server:
            self._server.close()
            await self._server.wait_closed()

    async def _client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        write_lock = asyncio.Lock()

        async def send(obj: dict[str, Any]) -> None:
            async with write_lock:
                writer.write((json.dumps(obj, ensure_ascii=False, default=str) + "\n").encode("utf-8"))
                await writer.drain()

        try:
            first = json.loads((await asyncio.wait_for(reader.readline(), 10)).decode("utf-8") or "{}")
        except Exception:
            writer.close()
            return
        if first.get("type") != "auth" or not hmac.compare_digest(str(first.get("token", "")), self.token):
            await send({"type": "error", "text": "Kimlik doğrulama başarısız"})
            writer.close()
            return
        await send({"type": "ready"})

        async def on_request(req):
            await send({"type": "approval_request", "request": req.to_dict()})

        approver = FutureApprover(on_request)
        channel = Channel("cli", approver, conversation_id="cli")
        queue = self.core.bus.subscribe()
        tasks: set[asyncio.Task] = set()

        async def forward_events():
            while True:
                ev = await queue.get()
                if ev.type in FORWARDED_EVENTS:
                    await send({"type": "event", "event": ev.to_dict()})

        async def run_prompt(text: str):
            reply = await self.core.handle(text, channel)
            await send({"type": "result", "text": reply})

        fwd = asyncio.create_task(forward_events())
        try:
            while True:
                line = await reader.readline()
                if not line:
                    break
                try:
                    msg = json.loads(line.decode("utf-8"))
                except json.JSONDecodeError:
                    continue
                kind = msg.get("type")
                if kind == "prompt":
                    t = asyncio.create_task(run_prompt(str(msg.get("text", ""))))
                    tasks.add(t)
                    t.add_done_callback(tasks.discard)
                elif kind == "approval_response":
                    approver.resolve(str(msg.get("id")), str(msg.get("decision", "deny")))
                elif kind in self.extra_handlers:
                    try:
                        await send({"type": kind, "data": self.extra_handlers[kind]()})
                    except Exception as exc:
                        await send({"type": "error", "text": str(exc)})
        except (ConnectionError, asyncio.IncompleteReadError):
            pass
        finally:
            approver.cancel_all()
            for t in tasks:
                t.cancel()
            fwd.cancel()
            self.core.bus.unsubscribe(queue)
            writer.close()


class IPCClient:
    def __init__(self, host: str, port: int, token: str) -> None:
        self.host, self.port, self.token = host, port, token
        self.reader: asyncio.StreamReader | None = None
        self.writer: asyncio.StreamWriter | None = None

    async def connect(self) -> None:
        self.reader, self.writer = await asyncio.wait_for(
            asyncio.open_connection(self.host, self.port, limit=2**22), 3
        )
        await self.send({"type": "auth", "token": self.token})
        msg = await self.recv()
        if msg.get("type") != "ready":
            raise ConnectionError(msg.get("text", "Bağlantı reddedildi"))

    async def send(self, obj: dict[str, Any]) -> None:
        assert self.writer
        self.writer.write((json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8"))
        await self.writer.drain()

    async def recv(self) -> dict[str, Any]:
        assert self.reader
        line = await self.reader.readline()
        if not line:
            raise ConnectionError("Sunucu bağlantıyı kapattı")
        return json.loads(line.decode("utf-8"))

    async def close(self) -> None:
        if self.writer:
            self.writer.close()
