"""Çekirdek: araçları, ajanları ve izin sistemini bir araya getirir. Tüm arayüzler buraya bağlanır."""

from __future__ import annotations

import asyncio
from typing import Any

from .audit import AuditLog
from .config import CATEGORIES, Config
from .context import Channel, current_agent, current_channel
from .events import EventBus
from .permissions import PermissionManager
from .tools import AppLauncher, TerminalManager, ToolRegistry, register_all
from .tools.base import Describe, ToolOutput, ToolSpec, obj_schema
from .tools.terminal import resolve_shell

HELP = """Komutlar:
  /yeni          konuşmayı sıfırla
  /dur           süren tüm görevleri iptal et
  /kilit         acil kilit: tüm yeni işlemleri reddet  (/kilitac ile kaldır)
  /izinler       izin ayarlarını ve oturum izinlerini göster
  /izinsifirla   bu oturumda verilen "oturum boyunca izin"leri geri al
  /terminaller   açık terminalleri listele
  /yardim        bu yardım
Hızlı komut örnekleri (LLM'e gitmez, anında): "chrome aç", "youtube'da lofi aç", "github.com'a git"
Diğer her şey ajanlara gider: "projeyi derle ve testleri çalıştır, aynı anda GPU sıcaklığını söyle" gibi."""


class Core:
    def __init__(self, config: Config) -> None:
        self.config = config
        self.bus = EventBus()
        self.audit = AuditLog(config.audit_log_path)
        self.permissions = PermissionManager(config, self.audit, self.bus)
        self.terminals = TerminalManager(
            self.bus, config.get("terminal.default_shell", "auto"), int(config.get("terminal.max_sessions", 8))
        )
        self.launcher = AppLauncher(config.get("apps.aliases") or {}, config.get("apps.default_browser", "chrome"))
        self.registry = ToolRegistry(self.permissions, self.audit, self.bus)
        register_all(self.registry, config, self.terminals, self.launcher)
        self._register_delegate_tool()
        self._llm = None
        self._agents: dict[str, Any] = {}
        self.histories: dict[str, list[Any]] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self._tasks: set[asyncio.Task] = set()

    # ---- ajanlar (LLM istemcisi gerektiğinde kurulur) ---------------------
    @property
    def llm(self):
        if self._llm is None:
            from .agents.llm import make_llm

            self._llm = make_llm(self.config)
        return self._llm

    def _shell_name(self) -> str:
        try:
            return resolve_shell(self.config.get("terminal.default_shell", "auto"))[0]
        except Exception:
            return "?"

    def agent(self, name: str):
        if name in self._agents:
            return self._agents[name]
        from .agents.agent import Agent
        from .agents.prompts import ORCHESTRATOR, SPECIALISTS, render

        max_iter = int(self.config.get("llm.max_iterations", 25))
        if name == "orchestrator":
            server_tools = []
            if self.config.get("claude.web_search", False) and self.llm.provider == "claude":
                server_tools.append({"type": "web_search_20260318", "name": "web_search", "max_uses": 5})
            agent = Agent(
                "orkestratör", render(ORCHESTRATOR, self.config, self._shell_name()),
                self.registry.names("orchestrator"), self.registry, self.llm, self.bus,
                effort=self.config.get("llm.orchestrator_effort", "low"), max_iterations=max_iter,
                server_tools=server_tools,
            )
        elif name in ("terminal", "system", "files"):
            agent = Agent(
                f"{name}-ajanı", render(SPECIALISTS[name], self.config, self._shell_name()),
                self.registry.names(name), self.registry, self.llm, self.bus,
                effort=self.config.get("llm.specialist_effort", "medium"), max_iterations=max_iter,
            )
        else:
            raise KeyError(name)
        self._agents[name] = agent
        return agent

    def _register_delegate_tool(self) -> None:
        async def delegate(args):
            jobs = args["tasks"]

            async def run_one(job):
                agent = self.agent(job["agent"])
                try:
                    result = await agent.run_task(job["task"])
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    result = f"Ajan hatası: {type(exc).__name__}: {exc}"
                return f"### {job['agent']} — {job['task'][:80]}\n{result}"

            results = await asyncio.gather(*(run_one(j) for j in jobs))
            return ToolOutput("\n\n".join(results))

        self.registry.register(ToolSpec(
            name="delegate_tasks",
            description=(
                "İşleri uzman ajanlara devreder. Aynı çağrıdaki görevler PARALEL çalışır. "
                "agent: terminal | system | files. task: uzmanın tek başına anlayacağı eksiksiz talimat."
            ),
            input_schema=obj_schema({
                "tasks": {
                    "type": "array", "minItems": 1, "maxItems": 6,
                    "items": obj_schema({
                        "agent": {"type": "string", "enum": ["terminal", "system", "files"]},
                        "task": {"type": "string", "minLength": 3},
                    }, ["agent", "task"]),
                },
            }, ["tasks"]),
            category="internal",
            handler=delegate,
            describe=lambda a: Describe(f"{len(a['tasks'])} görev devrediliyor", risk="low"),
            tags={"orchestrator"},
        ))

    # ---- giriş noktası -----------------------------------------------------
    async def handle(self, text: str, channel: Channel) -> str:
        task = asyncio.current_task()
        if task:
            self._tasks.add(task)
        token = current_channel.set(channel)
        try:
            self.audit.write("user_message", channel=channel.name, text=text)
            self.bus.publish("user_message", channel=channel.name, text=text)
            reply = await self._handle(text.strip(), channel)
        except asyncio.CancelledError:
            self.histories.pop(channel.conversation_id, None)
            reply = "Görev iptal edildi."
        finally:
            current_channel.reset(token)
            if task:
                self._tasks.discard(task)
        self.bus.publish("assistant_message", channel=channel.name, text=reply)
        self.audit.write("assistant_message", channel=channel.name, text=reply[:2000])
        return reply

    async def _handle(self, text: str, channel: Channel) -> str:
        if not text:
            return ""
        if text.startswith("/"):
            return await self.command(text, channel)

        from .agents.fastpath import parse

        fast = parse(text, self.launcher)
        if fast:
            token = current_agent.set("hızlı-komut")
            try:
                out = await self.registry.execute(fast.tool, fast.args)
            finally:
                current_agent.reset(token)
            return out.text if out.is_error else f"✓ {out.text}"

        return await self._run_orchestrator(text, channel)

    async def _run_orchestrator(self, text: str, channel: Channel) -> str:
        from .agents.llm import LLMError

        conv = channel.conversation_id
        lock = self._locks.setdefault(conv, asyncio.Lock())
        async with lock:
            try:
                llm = self.llm
            except LLMError as exc:
                return str(exc)
            history = self.histories.setdefault(conv, [])
            note = ""
            if len(history) > int(self.config.get("llm.history_limit", 80)):
                history.clear()
                note = "(Konuşma uzadığı için bağlam sıfırlandı.)\n"
            history.append(llm.user_message(text))
            try:
                return note + await self.agent("orchestrator").run(history)
            except LLMError as exc:
                # Yarım kalan geçmiş bir sonraki isteği bozmasın diye konuşma sıfırlanır
                self.histories.pop(conv, None)
                return str(exc)

    # ---- eğik çizgi komutları ---------------------------------------------
    async def command(self, text: str, channel: Channel) -> str:
        cmd = text.split()[0].lower()
        if cmd in ("/yardim", "/help", "/start"):
            return HELP
        if cmd in ("/yeni", "/new", "/reset"):
            self.histories.pop(channel.conversation_id, None)
            return "Yeni konuşma başlatıldı."
        if cmd in ("/dur", "/stop"):
            n = self.cancel_all(exclude=asyncio.current_task())
            return f"{n} görev iptal edildi."
        if cmd in ("/kilit", "/lock"):
            self.permissions.paused = True
            self.cancel_all(exclude=asyncio.current_task())
            return "Acil kilit aktif: hiçbir işlem çalıştırılmayacak. Kaldırmak için /kilitac"
        if cmd in ("/kilitac", "/unlock"):
            self.permissions.paused = False
            return "Kilit kaldırıldı."
        if cmd in ("/izinsifirla",):
            self.permissions.revoke_session_grants()
            return "Oturum izinleri geri alındı."
        if cmd in ("/izinler", "/permissions"):
            return self.permissions_report()
        if cmd in ("/terminaller", "/terminals"):
            items = self.terminals.list()
            return "\n".join(f"{i['id']} {i['name']} ({i['shell']}) {i['cwd']}" for i in items) or "Açık terminal yok."
        return f"Bilinmeyen komut: {cmd}\n\n{HELP}"

    def permissions_report(self) -> str:
        names = {"ask": "her seferinde sor", "allow": "izinli", "deny": "kapalı"}
        lines = ["İzin ayarları:"]
        for cat, label in CATEGORIES.items():
            lines.append(f"  {cat:<18} {names[self.permissions.policy_for(cat)]:<18} {label}")
        grants = self.permissions.list_session_grants()
        lines.append("Oturum izinleri: " + (", ".join(f"{g['category']}:{g['scope']}" for g in grants) or "yok"))
        lines.append("Acil kilit: " + ("AKTİF" if self.permissions.paused else "kapalı"))
        return "\n".join(lines)

    def cancel_all(self, exclude: asyncio.Task | None = None) -> int:
        n = 0
        for t in list(self._tasks):
            if t is not exclude and not t.done():
                t.cancel()
                n += 1
        return n

    async def shutdown(self) -> None:
        self.cancel_all(exclude=asyncio.current_task())
        self.terminals.close_all()
