"""Bilgisayar terminalinden kontrol (REPL veya tek seferlik komut).

Masaüstü uygulaması / daemon çalışıyorsa ona bağlanır; çalışmıyorsa çekirdeği kendi içinde başlatır.
"""

from __future__ import annotations

import asyncio
import sys
from typing import Any

from rich.console import Console
from rich.panel import Panel

from ..config import Config
from ..permissions import ActionRequest, Decision

console = Console()
RISK_STYLE = {"low": "green", "medium": "yellow", "high": "red", "critical": "bold white on red"}


def render_event(ev: dict[str, Any]) -> None:
    t, d = ev.get("type"), ev.get("data", {})
    if t == "agent_start":
        console.print(f"[dim]▶ {d.get('agent')} çalışıyor[/dim]")
    elif t == "tool_call":
        console.print(f"[cyan]  ⚙ {d.get('agent')}: {d.get('summary')}[/cyan]")
    elif t == "tool_result":
        mark = "✗" if d.get("is_error") else "✓"
        preview = (d.get("preview") or "").strip().splitlines()
        console.print(f"[dim]  {mark} {d.get('tool')} ({d.get('seconds')} sn) {preview[0][:100] if preview else ''}[/dim]")
    elif t == "agent_text" and d.get("agent") != "orkestratör":
        console.print(f"[dim]  💬 {d.get('agent')}: {d.get('text', '')[:300]}[/dim]")


def ask_approval_sync(req: dict[str, Any]) -> str:
    style = RISK_STYLE.get(req.get("risk", "medium"), "yellow")
    body = f"[bold]{req['summary']}[/bold]\n"
    body += f"Kategori: {req.get('category_label')}   Risk: [{style}]{req.get('risk_label')}[/{style}]   Ajan: {req.get('agent')}"
    if req.get("details"):
        body += f"\n[dim]{req['details'][:800]}[/dim]"
    console.print(Panel(body, title="Onay gerekiyor", border_style=style))
    critical = req.get("risk") == "critical"
    hint = "[e] evet (bir kez)  [h] hayır" if critical else "[e] evet (bir kez)  [o] oturum boyunca (" + \
        f"{req.get('scope')})  [h] hayır"
    while True:
        try:
            ans = input(f"{hint} > ").strip().lower()
        except EOFError:
            return "deny"
        if ans in ("e", "evet", "y", "yes"):
            return "once"
        if ans in ("o", "oturum", "s") and not critical:
            return "session"
        if ans in ("h", "hayır", "hayir", "n", "no", ""):
            return "deny"


class ConsoleApprover:
    """Tek süreçli mod için: onayları sırayla terminalden sorar."""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()

    async def request_approval(self, req: ActionRequest) -> Decision:
        async with self._lock:
            return Decision(await asyncio.to_thread(ask_approval_sync, req.to_dict()))


async def _remote_session(client, prompts: list[str] | None) -> None:
    async def run(text: str) -> None:
        await client.send({"type": "prompt", "text": text})
        while True:
            msg = await client.recv()
            if msg["type"] == "event":
                render_event(msg["event"])
            elif msg["type"] == "approval_request":
                decision = await asyncio.to_thread(ask_approval_sync, msg["request"])
                await client.send({"type": "approval_response", "id": msg["request"]["id"], "decision": decision})
            elif msg["type"] == "result":
                console.print(Panel(msg["text"] or "(boş)", border_style="blue", title="Ajan"))
                return

    await _repl(run, prompts)


async def _local_session(config: Config, prompts: list[str] | None) -> None:
    from ..context import Channel
    from ..core import Core

    core = Core(config)
    channel = Channel("cli", ConsoleApprover(), conversation_id="cli")
    queue = core.bus.subscribe()

    async def printer():
        while True:
            ev = await queue.get()
            render_event(ev.to_dict())

    p = asyncio.create_task(printer())

    async def run(text: str) -> None:
        reply = await core.handle(text, channel)
        await asyncio.sleep(0.05)
        console.print(Panel(reply or "(boş)", border_style="blue", title="Ajan"))

    try:
        await _repl(run, prompts)
    finally:
        p.cancel()
        await core.shutdown()


async def _repl(run, prompts: list[str] | None) -> None:
    if prompts:
        for text in prompts:
            await run(text)
        return
    console.print("[bold]Terminal Ajanı[/bold] — çıkmak için 'çık' yazın, yardım için /yardim\n")
    while True:
        try:
            text = await asyncio.to_thread(input, "› ")
        except (EOFError, KeyboardInterrupt):
            break
        text = text.strip()
        if text.lower() in ("çık", "cik", "exit", "quit"):
            break
        if not text:
            continue
        try:
            await run(text)
        except KeyboardInterrupt:
            console.print("[yellow]İptal edildi[/yellow]")


async def main_async(config: Config, prompts: list[str] | None, standalone: bool) -> None:
    from ..server import IPCClient

    if not standalone and config.token_path.exists():
        client = IPCClient(config.get("server.host"), int(config.get("server.port")),
                           config.token_path.read_text(encoding="utf-8").strip())
        try:
            await client.connect()
        except (OSError, ConnectionError, asyncio.TimeoutError):
            client = None
        if client:
            console.print("[dim]Çalışan ajan servisine (masaüstü uygulaması veya daemon) bağlanıldı.[/dim]")
            try:
                await _remote_session(client, prompts)
            finally:
                await client.close()
            return
    console.print("[dim]Çalışan ajan servisi yok; tek süreçli modda başlatılıyor.[/dim]")
    await _local_session(config, prompts)


def run_cli(config: Config, prompts: list[str] | None = None, standalone: bool = False) -> None:
    if sys.platform == "win32":
        try:
            sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
        except Exception:
            pass
    try:
        asyncio.run(main_async(config, prompts, standalone))
    except KeyboardInterrupt:
        pass
