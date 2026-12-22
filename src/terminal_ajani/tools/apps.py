"""Uygulama ve web açma.

Uygulama çözümleme sırası:
  1) config.yaml içindeki kendi takma adlarınız (apps.aliases)
  2) yerleşik takma adlar (chrome, vscode, spotify, ...)
  3) Windows "App Paths" kayıt defteri girdileri
  4) PATH üzerindeki çalıştırılabilirler
  5) Başlat Menüsü kısayolları (.lnk) üzerinde bulanık arama -> kurulu hemen her uygulama
"""

from __future__ import annotations

import difflib
import glob
import os
import re
import shutil
import subprocess
import sys
import urllib.parse
import webbrowser
from dataclasses import dataclass
from pathlib import Path

from .base import Describe, ToolOutput, ToolRegistry, ToolSpec, obj_schema

IS_WIN = sys.platform == "win32"


@dataclass
class Launch:
    kind: str  # exe | uri | lnk | shell
    target: str
    label: str


# Yerleşik takma adlar: değer listesi sırayla denenir.
BUILTIN_ALIASES: dict[str, list[str]] = {
    "chrome": ["apppath:chrome.exe", r"%ProgramFiles%\Google\Chrome\Application\chrome.exe",
               r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe",
               r"%LocalAppData%\Google\Chrome\Application\chrome.exe", "which:google-chrome", "which:chromium"],
    "edge": ["apppath:msedge.exe", r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe", "which:microsoft-edge"],
    "firefox": ["apppath:firefox.exe", r"%ProgramFiles%\Mozilla Firefox\firefox.exe", "which:firefox"],
    "brave": ["apppath:brave.exe", r"%ProgramFiles%\BraveSoftware\Brave-Browser\Application\brave.exe"],
    "opera": [r"%LocalAppData%\Programs\Opera\opera.exe", r"%LocalAppData%\Programs\Opera GX\opera.exe"],
    "vscode": ["which:code", r"%LocalAppData%\Programs\Microsoft VS Code\Code.exe"],
    "cursor": [r"%LocalAppData%\Programs\cursor\Cursor.exe", "which:cursor"],
    "notepad": ["which:notepad.exe", "which:gedit"],
    "notepad++": ["apppath:notepad++.exe", r"%ProgramFiles%\Notepad++\notepad++.exe"],
    "calculator": ["which:calc.exe", "which:gnome-calculator"],
    "explorer": ["which:explorer.exe", "which:xdg-open"],
    "terminal": ["which:wt.exe", "which:gnome-terminal", "which:konsole"],
    "powershell": ["which:pwsh.exe", "which:powershell.exe"],
    "cmd": ["which:cmd.exe"],
    "taskmgr": ["which:taskmgr.exe"],
    "paint": ["which:mspaint.exe"],
    "settings": ["uri:ms-settings:"],
    "spotify": ["uri:spotify:"],
    "steam": ["uri:steam://open/main"],
    "discord": [r"%LocalAppData%\Discord\Update.exe|--processStart Discord.exe", "uri:discord:"],
    "whatsapp": ["uri:whatsapp:"],
    "telegram": [r"%AppData%\Telegram Desktop\Telegram.exe", "uri:tg:"],
    "word": ["apppath:winword.exe"],
    "excel": ["apppath:excel.exe"],
    "powerpoint": ["apppath:powerpnt.exe"],
    "outlook": ["apppath:outlook.exe"],
    "obs": [r"%ProgramFiles%\obs-studio\bin\64bit\obs64.exe"],
    "vlc": ["apppath:vlc.exe", r"%ProgramFiles%\VideoLAN\VLC\vlc.exe", "which:vlc"],
    "msi center": ["lnk:msi center"],
    "nvidia app": [r"%ProgramFiles%\NVIDIA Corporation\NVIDIA app\CEF\NVIDIA app.exe", "lnk:nvidia app"],
}

# Türkçe / gündelik eş anlamlılar -> takma ad
SYNONYMS = {
    "google chrome": "chrome", "krom": "chrome", "microsoft edge": "edge", "visual studio code": "vscode",
    "vs code": "vscode", "code": "vscode", "not defteri": "notepad", "hesap makinesi": "calculator",
    "calc": "calculator", "dosya gezgini": "explorer", "gezgin": "explorer", "dosyalar": "explorer",
    "windows terminal": "terminal", "görev yöneticisi": "taskmgr", "gorev yoneticisi": "taskmgr",
    "task manager": "taskmgr", "ayarlar": "settings", "boya": "paint", "msi": "msi center",
    "nvidia": "nvidia app", "geforce": "nvidia app",
}

BROWSERS = {"chrome", "edge", "firefox", "brave", "opera"}

SEARCH_ENGINES = {
    "google": "https://www.google.com/search?q={q}",
    "youtube": "https://www.youtube.com/results?search_query={q}",
    "bing": "https://www.bing.com/search?q={q}",
    "duckduckgo": "https://duckduckgo.com/?q={q}",
    "github": "https://github.com/search?q={q}",
    "wikipedia": "https://tr.wikipedia.org/w/index.php?search={q}",
    "maps": "https://www.google.com/maps/search/{q}",
}

KNOWN_SITES = {
    "youtube": "https://www.youtube.com", "google": "https://www.google.com", "gmail": "https://mail.google.com",
    "github": "https://github.com", "chatgpt": "https://chatgpt.com", "claude": "https://claude.ai",
    "whatsapp web": "https://web.whatsapp.com", "twitter": "https://x.com", "x": "https://x.com",
    "instagram": "https://www.instagram.com", "linkedin": "https://www.linkedin.com",
    "netflix": "https://www.netflix.com", "reddit": "https://www.reddit.com", "haritalar": "https://maps.google.com",
    "maps": "https://maps.google.com", "drive": "https://drive.google.com", "twitch": "https://www.twitch.tv",
}


def _app_path_from_registry(exe: str) -> str | None:
    if not IS_WIN:
        return None
    import winreg

    sub = rf"Software\Microsoft\Windows\CurrentVersion\App Paths\{exe}"
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(hive, sub) as key:
                value, _ = winreg.QueryValueEx(key, "")
                if value and Path(value.strip('"')).exists():
                    return value.strip('"')
        except OSError:
            continue
    return None


def start_menu_shortcuts() -> dict[str, Path]:
    """Başlat Menüsü kısayolları: küçük harfli ad -> .lnk yolu."""
    if not IS_WIN:
        return {}
    roots = [
        Path(os.environ.get("ProgramData", r"C:\ProgramData")) / r"Microsoft\Windows\Start Menu\Programs",
        Path(os.environ.get("AppData", "")) / r"Microsoft\Windows\Start Menu\Programs",
    ]
    found: dict[str, Path] = {}
    for root in roots:
        if not root.exists():
            continue
        for lnk in root.rglob("*.lnk"):
            name = lnk.stem.lower()
            if "uninstall" in name or "kaldır" in name:
                continue
            found.setdefault(name, lnk)
    return found


class AppLauncher:
    def __init__(self, user_aliases: dict[str, str] | None = None, default_browser: str = "chrome") -> None:
        self.user_aliases = {k.lower(): v for k, v in (user_aliases or {}).items()}
        self.default_browser = default_browser
        self._shortcuts: dict[str, Path] | None = None

    @property
    def shortcuts(self) -> dict[str, Path]:
        if self._shortcuts is None:
            self._shortcuts = start_menu_shortcuts()
        return self._shortcuts

    def normalize(self, name: str) -> str:
        key = name.strip().lower()
        return SYNONYMS.get(key, key)

    def known_names(self) -> list[str]:
        return sorted(set(self.user_aliases) | set(BUILTIN_ALIASES) | set(SYNONYMS))

    def _try_candidate(self, cand: str, label: str) -> Launch | None:
        if cand.startswith("uri:"):
            return Launch("uri", cand[4:], label)
        if cand.startswith("which:"):
            path = shutil.which(cand[6:])
            return Launch("exe", path, label) if path else None
        if cand.startswith("apppath:"):
            path = _app_path_from_registry(cand[8:])
            return Launch("exe", path, label) if path else None
        if cand.startswith("lnk:"):
            hit = self.shortcuts.get(cand[4:].lower())
            return Launch("lnk", str(hit), label) if hit else None
        exe, _, extra = cand.partition("|")
        expanded = os.path.expandvars(exe)
        if "*" in expanded:
            matches = sorted(glob.glob(expanded))
            return Launch("exe", matches[-1], label) if matches else None
        if Path(expanded).exists():
            return Launch("exe", expanded + (f"|{extra}" if extra else ""), label)
        return None

    def resolve(self, name: str) -> Launch | None:
        key = self.normalize(name)
        if key in self.user_aliases:
            target = os.path.expandvars(self.user_aliases[key])
            if re.match(r"^[a-z][a-z0-9+.-]*:(?!\\)", target, re.I) and not Path(target).exists():
                return Launch("uri", target, key)
            return Launch("exe", target, key)
        for cand in BUILTIN_ALIASES.get(key, []):
            hit = self._try_candidate(cand, key)
            if hit:
                return hit
        for exe in (key, f"{key}.exe"):
            reg = _app_path_from_registry(exe if exe.endswith(".exe") else exe + ".exe")
            if reg:
                return Launch("exe", reg, key)
            path = shutil.which(exe)
            if path:
                return Launch("exe", path, key)
        # Başlat Menüsü bulanık eşleşme
        names = list(self.shortcuts)
        if key in self.shortcuts:
            return Launch("lnk", str(self.shortcuts[key]), key)
        contains = [n for n in names if key in n]
        if contains:
            best = min(contains, key=len)
            return Launch("lnk", str(self.shortcuts[best]), best)
        close = difflib.get_close_matches(key, names, n=1, cutoff=0.75)
        if close:
            return Launch("lnk", str(self.shortcuts[close[0]]), close[0])
        return None

    def launch(self, launch: Launch, args: list[str] | None = None) -> None:
        args = args or []
        if launch.kind in ("uri", "lnk"):
            if IS_WIN:
                os.startfile(launch.target)  # type: ignore[attr-defined]
            else:
                subprocess.Popen(["xdg-open", launch.target], start_new_session=True)
            return
        exe, _, extra = launch.target.partition("|")
        argv = [exe] + (extra.split() if extra else []) + args
        kwargs = {"creationflags": subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP} if IS_WIN \
            else {"start_new_session": True}
        subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, close_fds=True, **kwargs)

    def open_url(self, url: str, browser: str | None = None) -> str:
        browser = self.normalize(browser or self.default_browser)
        if browser not in ("default", "varsayılan"):
            launch = self.resolve(browser)
            if launch and launch.kind == "exe":
                self.launch(launch, [url])
                return launch.label
        webbrowser.open(url, new=2)
        return "varsayılan tarayıcı"


def normalize_url(url: str) -> str:
    url = url.strip()
    if url.lower() in KNOWN_SITES:
        return KNOWN_SITES[url.lower()]
    if not re.match(r"^[a-z][a-z0-9+.-]*://", url, re.I):
        url = "https://" + url
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise ValueError("Yalnızca http/https adresleri açılabilir")
    if not parsed.netloc or " " in parsed.netloc:
        raise ValueError(f"Geçersiz adres: {url}")
    return url


def search_url(query: str, engine: str = "google") -> str:
    template = SEARCH_ENGINES.get(engine.lower(), SEARCH_ENGINES["google"])
    return template.format(q=urllib.parse.quote_plus(query))


def register_app_tools(registry: ToolRegistry, launcher: AppLauncher) -> None:
    async def open_app(args):
        launch = launcher.resolve(args["name"])
        if not launch:
            return ToolOutput(
                f"'{args['name']}' bulunamadı. Bilinen adlar: {', '.join(launcher.known_names()[:40])}. "
                "config.yaml > apps.aliases altına yolunu ekleyebilirsiniz.",
                is_error=True,
            )
        launcher.launch(launch, args.get("arguments") or [])
        return ToolOutput(f"Açıldı: {launch.label} ({launch.target.split('|')[0]})")

    registry.register(ToolSpec(
        name="open_app",
        description=(
            "Bilgisayardaki bir uygulamayı adıyla açar (ör. chrome, vscode, spotify, discord, steam, not defteri, "
            "görev yöneticisi, ya da Başlat Menüsü'ndeki herhangi bir uygulama adı). İsteğe bağlı argümanlar verilebilir."
        ),
        input_schema=obj_schema({
            "name": {"type": "string", "minLength": 1},
            "arguments": {"type": "array", "items": {"type": "string"}, "maxItems": 20},
        }, ["name"]),
        category="apps.open",
        handler=open_app,
        describe=lambda a: Describe(
            f"Uygulama aç: {a['name']}" + (f" {' '.join(a.get('arguments') or [])}" if a.get("arguments") else ""),
            scope=launcher.normalize(a["name"]),
            risk="low" if not a.get("arguments") else "medium",
        ),
        tags={"system", "orchestrator"},
    ))

    async def open_url(args):
        url = normalize_url(args["url"])
        used = launcher.open_url(url, args.get("browser"))
        return ToolOutput(f"{url} açıldı ({used}).")

    registry.register(ToolSpec(
        name="open_url",
        description="Bir web adresini tarayıcıda açar (varsayılan: Chrome). 'youtube', 'gmail' gibi bilinen site adları da olur.",
        input_schema=obj_schema({
            "url": {"type": "string", "minLength": 1},
            "browser": {"type": "string", "description": "chrome, edge, firefox, brave, opera veya default"},
        }, ["url"]),
        category="web.open",
        handler=open_url,
        describe=lambda a: Describe(
            f"Tarayıcıda aç: {a['url']}",
            scope=urllib.parse.urlparse(normalize_url(a["url"])).netloc,
            risk="low",
        ),
        tags={"system", "orchestrator"},
    ))

    async def web_search(args):
        url = search_url(args["query"], args.get("engine", "google"))
        used = launcher.open_url(url, args.get("browser"))
        return ToolOutput(f"Arama açıldı: {url} ({used}).")

    registry.register(ToolSpec(
        name="open_web_search",
        description="Tarayıcıda arama sonuçlarını açar. engine: google, youtube, bing, duckduckgo, github, wikipedia, maps.",
        input_schema=obj_schema({
            "query": {"type": "string", "minLength": 1},
            "engine": {"type": "string", "enum": sorted(SEARCH_ENGINES)},
            "browser": {"type": "string"},
        }, ["query"]),
        category="web.open",
        handler=web_search,
        describe=lambda a: Describe(
            f"{a.get('engine', 'google')} araması aç: {a['query']}", scope=f"search:{a.get('engine', 'google')}", risk="low"
        ),
        tags={"system", "orchestrator"},
    ))
