"""Çoklu kalıcı terminal oturumları.

Her oturum ayrı bir kabuk işlemidir (PowerShell, cmd, bash veya WSL). Oturumlar birbirinden
bağımsız ve eşzamanlı çalışır; aynı oturumdaki komutlar sırayla çalışır, durum (cd, değişkenler,
sanal ortam) korunur. Okuma iş parçacığıyla yapılır; böylece hangi asyncio döngüsü kullanılırsa
kullanılsın Windows'ta sorunsuz çalışır.
"""

from __future__ import annotations

import asyncio
import base64
import os
import re
import shutil
import subprocess
import sys
import threading
import uuid
from collections import deque
from dataclasses import dataclass
from pathlib import Path

import psutil

from ..events import EventBus
from ..safety import classify_command, command_scope
from .base import Describe, ToolOutput, ToolRegistry, ToolSpec, obj_schema, truncate_middle

IS_WIN = sys.platform == "win32"
MARKER_PREFIX = "__AJAN_DONE_"
ANSI_RE = re.compile(r"\x1b(\[[0-?]*[ -/]*[@-~]|\][^\x07]*\x07|[@-Z\\-_])")


def resolve_shell(kind: str) -> tuple[str, list[str]]:
    """(tür, argv) döndürür."""
    kind = (kind or "auto").lower()
    if kind == "auto":
        if IS_WIN:
            kind = "pwsh" if shutil.which("pwsh") else "powershell"
        else:
            kind = "bash"
    if kind in ("pwsh", "powershell"):
        exe = shutil.which(kind) or shutil.which("powershell") or shutil.which("pwsh")
        if not exe:
            raise RuntimeError("PowerShell bulunamadı")
        return kind, [exe, "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", "-"]
    if kind == "cmd":
        return "cmd", [os.environ.get("COMSPEC", "cmd.exe"), "/Q", "/V:ON"]
    if kind == "wsl":
        if not shutil.which("wsl"):
            raise RuntimeError("WSL kurulu değil")
        return "wsl", ["wsl.exe", "-e", "bash", "--noprofile", "--norc"]
    if kind == "bash":
        exe = shutil.which("bash")
        if not exe:
            raise RuntimeError("bash bulunamadı")
        return "bash", [exe, "--noprofile", "--norc"]
    raise ValueError(f"Bilinmeyen kabuk: {kind}")


@dataclass
class CommandResult:
    output: str
    exit_code: int | None
    timed_out: bool


class TerminalSession:
    def __init__(self, session_id: str, name: str, shell: str, cwd: str | None, bus: EventBus) -> None:
        self.id = session_id
        self.name = name
        self.bus = bus
        self.shell_kind, argv = resolve_shell(shell)
        self.cwd = cwd or str(Path.home())
        self.history: deque[str] = deque(maxlen=5000)
        self._partial = ""
        self._capture: list[str] | None = None
        self._pending: tuple[str, asyncio.Future] | None = None
        self._lock = asyncio.Lock()
        self._loop = asyncio.get_running_loop()
        self.busy_with: str | None = None  # zaman aşımına uğrayıp hâlâ süren komut
        self.last_command: str | None = None

        flags = subprocess.CREATE_NO_WINDOW if IS_WIN else 0
        env = os.environ.copy()
        env.setdefault("PYTHONIOENCODING", "utf-8")
        env.setdefault("PYTHONUNBUFFERED", "1")
        self.proc = subprocess.Popen(
            argv,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            cwd=self.cwd,
            env=env,
            creationflags=flags,
            bufsize=0,
        )
        self._reader = threading.Thread(target=self._read_loop, daemon=True, name=f"term-{session_id}")
        self._reader.start()
        self._write(self._init_script())

    # ---- kabuğa özel betikler ------------------------------------------
    def _init_script(self) -> str:
        if self.shell_kind in ("pwsh", "powershell"):
            return (
                "[Console]::OutputEncoding=[Text.Encoding]::UTF8; $OutputEncoding=[Text.Encoding]::UTF8; "
                "$ProgressPreference='SilentlyContinue'; "
                "try { $PSStyle.OutputRendering='PlainText' } catch {}\n"
            )
        if self.shell_kind == "cmd":
            return "chcp 65001 >nul\n"
        return "export TERM=dumb\n"

    def _wrap(self, command: str, token: str) -> str:
        if self.shell_kind in ("pwsh", "powershell"):
            b64 = base64.b64encode(command.encode("utf-8")).decode("ascii")
            # Invoke-Expression hata akışını yutar; nokta-kaynaklı scriptblock hem hataları yakalar hem de
            # durumu (cd, değişkenler) oturumda tutar.
            return (
                "$global:LASTEXITCODE=$null; $__e=$Error.Count; $__ok=$true; "
                f"try {{ . ([scriptblock]::Create([Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{b64}')))) *>&1 "
                "| Out-String -Stream -Width 250 } catch { $_ | Out-String -Stream -Width 250; $__ok=$false }; "
                # Harici program çalıştıysa onun çıkış kodu esas alınır (stderr'e yazan git gibi araçlar hata sayılmaz)
                "$__c = if (-not $__ok) {1} elseif ($LASTEXITCODE -ne $null) {$LASTEXITCODE} "
                "elseif ($Error.Count -gt $__e) {1} else {0}; "
                f"Write-Output ('{MARKER_PREFIX}' + '{token}__ ' + $__c)\n"
            )
        if self.shell_kind == "cmd":
            # Tek satır: komut çalışırken stdin'deki ölçüt satırını tüketmesin. /V:ON -> !errorlevel! çalışma anında okunur.
            joined = " & ".join(line for line in command.replace("\r\n", "\n").split("\n") if line.strip())
            return f"{joined} & echo. & echo {MARKER_PREFIX}{token}__ !errorlevel!\n"
        # bash/wsl: komutu base64 ile tek satırda eval et; böylece sözdizimi hatası da ölçütü engellemez ve
        # stdin'i okuyan programlar (read, etkileşimli araçlar) ölçüt satırını tüketmez.
        b64 = base64.b64encode(command.encode("utf-8")).decode("ascii")
        return (f"eval \"$(printf '%s' '{b64}' | base64 -d)\"; "
                f"printf '\\n{MARKER_PREFIX}%s__ %s\\n' '{token}' \"$?\"\n")

    # ---- G/Ç ------------------------------------------------------------
    def _write(self, text: str) -> None:
        if self.proc.stdin is None or self.proc.poll() is not None:
            raise RuntimeError("Terminal kapalı")
        data = text.replace("\r\n", "\n")
        if IS_WIN and self.shell_kind == "cmd":
            data = data.replace("\n", "\r\n")
        self.proc.stdin.write(data.encode("utf-8"))
        self.proc.stdin.flush()

    def _read_loop(self) -> None:
        stream = self.proc.stdout
        assert stream is not None
        while True:
            try:
                chunk = stream.read(4096) if not hasattr(stream, "read1") else stream.read1(4096)
            except (OSError, ValueError):
                break
            if not chunk:
                break
            text = chunk.decode("utf-8", errors="replace").replace("\r\n", "\n").replace("\r", "\n")
            text = ANSI_RE.sub("", text)
            if not self._post(self._on_text, text):
                return
        self._post(self._on_exit)

    def _post(self, fn, *args) -> bool:
        try:
            self._loop.call_soon_threadsafe(fn, *args)
            return True
        except RuntimeError:  # döngü kapandı (uygulama kapanıyor)
            return False

    def _on_text(self, text: str) -> None:
        buf = self._partial + text
        lines = buf.split("\n")
        self._partial = lines.pop()
        for line in lines:
            self._on_line(line)

    def _on_line(self, line: str) -> None:
        if self._pending:
            token, fut = self._pending
            m = re.search(rf"{MARKER_PREFIX}{token}__ ?(-?\d+)?", line)
            if m:
                before = line[: m.start()]
                if before.strip():
                    self._record(before)
                code = int(m.group(1)) if m.group(1) else None
                self._pending = None
                self.busy_with = None
                if not fut.done():
                    fut.set_result(code)
                self._capture = None
                return
        self._record(line)

    def _record(self, line: str) -> None:
        self.history.append(line)
        if self._capture is not None:
            self._capture.append(line)
        self.bus.publish("terminal_output", terminal_id=self.id, line=line)

    def _on_exit(self) -> None:
        if self._partial:
            self._on_line(self._partial)
            self._partial = ""
        if self._pending:
            _, fut = self._pending
            if not fut.done():
                fut.set_result(None)
            self._pending = None
        self.busy_with = None
        self.bus.publish("terminal_closed", terminal_id=self.id)

    # ---- genel API -------------------------------------------------------
    @property
    def alive(self) -> bool:
        return self.proc.poll() is None

    async def run(self, command: str, timeout: float) -> CommandResult:
        if self.busy_with:
            raise RuntimeError(
                f"Bu terminalde hâlâ süren bir komut var: {self.busy_with!r}. "
                "read_terminal_output ile izleyin, send_terminal_input ile girdi verin ya da close_terminal ile kapatın."
            )
        async with self._lock:
            token = uuid.uuid4().hex[:12]
            fut: asyncio.Future = self._loop.create_future()
            self._capture = []
            capture = self._capture
            self._pending = (token, fut)
            self.last_command = command
            self.bus.publish("terminal_command", terminal_id=self.id, command=command)
            self._write(self._wrap(command, token))
            try:
                code = await asyncio.wait_for(asyncio.shield(fut), timeout=timeout)
            except asyncio.TimeoutError:
                self.busy_with = command
                partial = "\n".join(capture + ([self._partial] if self._partial else []))
                return CommandResult(partial, None, True)
            # Ölçüt satırından önce eklenen boş satırı temizle
            while capture and not capture[-1].strip():
                capture.pop()
            return CommandResult("\n".join(capture), code, False)

    def send_input(self, text: str) -> None:
        self._write(text if text.endswith("\n") else text + "\n")

    def tail(self, lines: int) -> str:
        data = list(self.history)[-lines:]
        if self._partial:
            data.append(self._partial)
        return "\n".join(data)

    def close(self) -> None:
        try:
            parent = psutil.Process(self.proc.pid)
            for child in parent.children(recursive=True):
                child.kill()
            parent.kill()
        except psutil.Error:
            pass
        if self._pending:
            _, fut = self._pending
            if not fut.done():
                fut.set_result(None)

    def info(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "shell": self.shell_kind,
            "cwd": self.cwd,
            "alive": self.alive,
            "busy_with": self.busy_with,
            "last_command": self.last_command,
        }


class TerminalManager:
    def __init__(self, bus: EventBus, default_shell: str = "auto", max_sessions: int = 8) -> None:
        self.bus = bus
        self.default_shell = default_shell
        self.max_sessions = max_sessions
        self.sessions: dict[str, TerminalSession] = {}
        self._counter = 0

    def create(self, name: str | None = None, shell: str | None = None, cwd: str | None = None) -> TerminalSession:
        self._prune()
        if len(self.sessions) >= self.max_sessions:
            raise RuntimeError(f"En fazla {self.max_sessions} terminal açık olabilir; önce birini kapatın.")
        if cwd:
            cwd = str(Path(os.path.expandvars(cwd)).expanduser())
            if not Path(cwd).is_dir():
                raise RuntimeError(f"Klasör yok: {cwd}")
        self._counter += 1
        sid = f"t{self._counter}"
        session = TerminalSession(sid, name or sid, shell or self.default_shell, cwd, self.bus)
        self.sessions[sid] = session
        self.bus.publish("terminal_created", **session.info())
        return session

    def get(self, session_id: str) -> TerminalSession:
        if session_id in self.sessions:
            return self.sessions[session_id]
        for s in self.sessions.values():  # isimle de bulunabilir
            if s.name == session_id:
                return s
        raise KeyError(f"Terminal bulunamadı: {session_id}")

    def get_or_create_default(self) -> TerminalSession:
        self._prune()
        for s in self.sessions.values():
            if s.name == "ana" and s.alive and not s.busy_with:
                return s
        return self.create(name="ana" if all(s.name != "ana" for s in self.sessions.values()) else None)

    def close(self, session_id: str) -> None:
        session = self.get(session_id)
        session.close()
        self.sessions.pop(session.id, None)

    def close_all(self) -> None:
        for sid in list(self.sessions):
            try:
                self.close(sid)
            except KeyError:
                pass

    def _prune(self) -> None:
        for sid, s in list(self.sessions.items()):
            if not s.alive:
                self.sessions.pop(sid, None)

    def list(self) -> list[dict]:
        self._prune()
        return [s.info() for s in self.sessions.values()]


def register_terminal_tools(registry: ToolRegistry, manager: TerminalManager, config) -> None:
    default_timeout = float(config.get("terminal.command_timeout_seconds", 120))
    limit = int(config.get("terminal.output_limit_chars", 12000))

    async def create_terminal(args):
        s = manager.create(args.get("name"), args.get("shell"), args.get("cwd"))
        return ToolOutput(f"Terminal açıldı: id={s.id} ad={s.name} kabuk={s.shell_kind} klasör={s.cwd}")

    registry.register(ToolSpec(
        name="create_terminal",
        description=(
            "Yeni, bağımsız ve kalıcı bir terminal oturumu açar (boşta bekler; komut çalıştırmaz). "
            "Birden fazla işi eşzamanlı yürütmek için her iş için ayrı terminal açın. "
            "shell: auto (Windows'ta PowerShell), pwsh, powershell, cmd, bash, wsl."
        ),
        input_schema=obj_schema({
            "name": {"type": "string", "description": "Kısa ad, ör. 'build' veya 'sunucu'"},
            "shell": {"type": "string", "enum": ["auto", "pwsh", "powershell", "cmd", "bash", "wsl"]},
            "cwd": {"type": "string", "description": "Başlangıç klasörü"},
        }),
        category="internal",
        handler=create_terminal,
        describe=lambda a: Describe(f"Terminal aç: {a.get('name', '')}", risk="low"),
        tags={"terminal"},
    ))

    async def list_terminals(args):
        items = manager.list()
        if not items:
            return ToolOutput("Açık terminal yok.")
        return ToolOutput("\n".join(
            f"{i['id']} ({i['name']}, {i['shell']}) klasör={i['cwd']} meşgul={i['busy_with'] or '-'}" for i in items
        ))

    registry.register(ToolSpec(
        name="list_terminals",
        description="Açık terminal oturumlarını listeler.",
        input_schema=obj_schema({}),
        category="internal",
        handler=list_terminals,
        describe=lambda a: Describe("Terminalleri listele", risk="low"),
        tags={"terminal", "orchestrator"},
    ))

    def _session_for(args) -> TerminalSession:
        tid = args.get("terminal_id")
        return manager.get(tid) if tid else manager.get_or_create_default()

    async def run_command(args):
        session = _session_for(args)
        timeout = float(args.get("timeout_seconds") or default_timeout)
        result = await session.run(args["command"], timeout)
        body = truncate_middle(result.output, limit) or "(çıktı yok)"
        if result.timed_out:
            return ToolOutput(
                f"[terminal {session.id}] Komut {timeout:.0f} sn içinde bitmedi, arka planda sürüyor.\n"
                f"Şu ana kadarki çıktı:\n{body}"
            )
        return ToolOutput(f"[terminal {session.id}] çıkış kodu={result.exit_code}\n{body}",
                          is_error=bool(result.exit_code))

    def describe_run(args) -> Describe:
        risk, reason = classify_command(args["command"])
        where = args.get("terminal_id") or "ana"
        return Describe(
            summary=f"[{where}] {args['command']}",
            scope=command_scope(args["command"]),
            risk=risk,
            details=reason,
        )

    registry.register(ToolSpec(
        name="run_command",
        description=(
            "Bir terminal oturumunda kabuk komutu çalıştırır ve çıktıyı döndürür. terminal_id verilmezse "
            "'ana' terminal kullanılır. Uzun süren işler (sunucu, derleme, indirme) için ayrı terminal açın ve "
            "kısa timeout verin; komut arka planda sürer. Etkileşimli girdi gerektiren komutlardan kaçının "
            "(ör. -y / --yes bayrakları kullanın). Her çağrı kullanıcı onayından geçer."
        ),
        input_schema=obj_schema({
            "command": {"type": "string", "minLength": 1},
            "terminal_id": {"type": "string"},
            "timeout_seconds": {"type": "number", "minimum": 1, "maximum": 3600},
        }, ["command"]),
        category="terminal.execute",
        handler=run_command,
        describe=describe_run,
        tags={"terminal"},
    ))

    async def send_input(args):
        session = manager.get(args["terminal_id"])
        session.send_input(args["text"])
        await asyncio.sleep(float(args.get("wait_seconds", 1.5)))
        return ToolOutput(f"Girdi gönderildi. Son çıktı:\n{truncate_middle(session.tail(40), limit)}")

    registry.register(ToolSpec(
        name="send_terminal_input",
        description="Sürmekte olan bir komuta (ör. bir soruya cevap) metin girdisi gönderir.",
        input_schema=obj_schema({
            "terminal_id": {"type": "string"},
            "text": {"type": "string"},
            "wait_seconds": {"type": "number", "minimum": 0, "maximum": 60},
        }, ["terminal_id", "text"]),
        category="terminal.execute",
        handler=send_input,
        describe=lambda a: Describe(f"[{a['terminal_id']}] girdi gönder: {a['text']!r}",
                                    scope="input:" + a["terminal_id"], risk="medium"),
        tags={"terminal"},
    ))

    async def read_output(args):
        session = manager.get(args["terminal_id"])
        n = int(args.get("lines", 80))
        state = f"meşgul: {session.busy_with}" if session.busy_with else "boşta"
        return ToolOutput(f"[terminal {session.id}, {state}]\n{truncate_middle(session.tail(n), limit)}")

    registry.register(ToolSpec(
        name="read_terminal_output",
        description="Bir terminalin son çıktı satırlarını okur (arka planda süren işleri izlemek için).",
        input_schema=obj_schema({
            "terminal_id": {"type": "string"},
            "lines": {"type": "integer", "minimum": 1, "maximum": 2000},
        }, ["terminal_id"]),
        category="internal",
        handler=read_output,
        describe=lambda a: Describe(f"Terminal çıktısını oku: {a['terminal_id']}", risk="low"),
        tags={"terminal", "orchestrator"},
    ))

    async def close_terminal(args):
        manager.close(args["terminal_id"])
        return ToolOutput(f"Terminal kapatıldı: {args['terminal_id']}")

    registry.register(ToolSpec(
        name="close_terminal",
        description="Ajanın açtığı bir terminal oturumunu ve içinde süren işlemleri kapatır.",
        input_schema=obj_schema({"terminal_id": {"type": "string"}}, ["terminal_id"]),
        category="internal",
        handler=close_terminal,
        describe=lambda a: Describe(f"Terminal kapat: {a['terminal_id']}", risk="low"),
        tags={"terminal"},
    ))
