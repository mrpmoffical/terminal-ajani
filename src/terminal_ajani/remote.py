"""Telefonun bilgisayarı bulması: aynı Wi-Fi'da doğrudan, dışarıda Cloudflare hızlı tüneli ile.

- Yerel ağ: telefon sunucusu ev ağında dinler; telefon aynı Wi-Fi'daysa doğrudan bağlanır.
- İnternet: `cloudflared tunnel --url ...` (Cloudflare hızlı tüneli; hesap ve alan adı gerekmez, ücretsiz).
  Bilgisayar Cloudflare'e dışarı doğru bağlanır; modemde port açılmaz. Tünel adresi her açılışta değişir.
- Buluşma noktası: güncel adresler, her eşleşmiş telefonun anahtarıyla şifrelenip ntfy.sh'ta o telefona özel,
  anahtardan türetilmiş bir konuya yazılır. Telefon adres değişince oradan okur. ntfy yalnızca şifreli veri görür.

Tüm trafik ayrıca uçtan uca şifrelidir (securechannel.py); Cloudflare ve ntfy içeriği okuyamaz.
"""

from __future__ import annotations

import asyncio
import hashlib
import ipaddress
import json
import logging
import platform
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Callable

from .securechannel import rendezvous_topic, seal_rendezvous

log = logging.getLogger(__name__)
IS_WIN = sys.platform == "win32"
URL_RE = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")
_SCHEMES: tuple[str, ...] = ("https://",)  # testler yerel http sunucusu için genişletir
RELEASE_API = "https://api.github.com/repos/cloudflare/cloudflared/releases/latest"


# ---- yerel ağ adresleri ----------------------------------------------------------------
def lan_addresses(limit: int = 3) -> list[str]:
    """Bu bilgisayarın özel (ev/ofis ağı) IPv4 adresleri; birincil arayüz önce."""
    found: list[str] = []
    try:  # birincil arayüz: dışarı giden yolun kaynak adresi (paket gönderilmez)
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        found.append(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    try:
        import psutil

        for addrs in psutil.net_if_addrs().values():
            for a in addrs:
                if a.family == socket.AF_INET:
                    found.append(a.address)
    except Exception:
        pass
    out: list[str] = []
    for ip in found:
        try:
            addr = ipaddress.ip_address(ip)
        except ValueError:
            continue
        cgnat = addr in ipaddress.ip_network("100.64.0.0/10")
        if addr.is_private and not addr.is_loopback and not addr.is_link_local and not cgnat and ip not in out:
            out.append(ip)
    return out[:limit]


# ---- cloudflared --------------------------------------------------------------------
def _asset_name() -> str | None:
    arch = platform.machine().lower()
    if IS_WIN:
        return "cloudflared-windows-amd64.exe" if arch in ("amd64", "x86_64") else "cloudflared-windows-386.exe"
    if sys.platform.startswith("linux"):
        return {"x86_64": "cloudflared-linux-amd64", "aarch64": "cloudflared-linux-arm64"}.get(arch)
    return None


def find_cloudflared(config) -> str | None:
    custom = config.get("mobile.cloudflared_path")
    if custom and Path(custom).is_file():
        return str(custom)
    found = shutil.which("cloudflared")
    if found:
        return found
    local = config.home / "bin" / ("cloudflared.exe" if IS_WIN else "cloudflared")
    return str(local) if local.is_file() else None


def _release_info(name: str, api: str = RELEASE_API) -> tuple[str, str, str]:
    """(sürüm, indirme adresi, beklenen SHA-256) döndürür.

    Özet, GitHub'ın sürüm dosyaları için hesapladığı `digest` alanından; yoksa Cloudflare'in sürüm
    notlarına yazdığı "SHA256" listesinden alınır. İkisi de yoksa indirme yapılmaz.
    """
    req = urllib.request.Request(api, headers={"Accept": "application/vnd.github+json",
                                               "User-Agent": "terminal-ajani"})
    with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310
        rel = json.load(resp)
    asset = next((a for a in rel.get("assets", []) if a.get("name") == name), None)
    if not asset:
        raise RuntimeError(f"Sürümde {name} bulunamadı.")
    digest = str(asset.get("digest") or "")
    sha = digest.split(":", 1)[1].lower() if digest.lower().startswith("sha256:") else ""
    if not sha:
        m = re.search(re.escape(name) + r"\s*:\s*([0-9a-fA-F]{64})", rel.get("body") or "")
        sha = m.group(1).lower() if m else ""
    if not re.fullmatch(r"[0-9a-f]{64}", sha):
        raise RuntimeError("cloudflared için SHA-256 özeti bulunamadı; güvenlik için indirilmedi. Elle kurun.")
    url = str(asset.get("browser_download_url") or "")
    if not url.startswith(_SCHEMES):
        raise RuntimeError("Geçersiz indirme adresi.")
    return str(rel.get("tag_name") or "?"), url, sha


def download_cloudflared(config, api: str = RELEASE_API) -> str:
    """Cloudflare'in GitHub sürüm sayfasından resmi cloudflared dosyasını indirir ve SHA-256 ile doğrular."""
    name = _asset_name()
    if not name:
        raise RuntimeError("Bu işletim sistemi için cloudflared indirilemiyor; elle kurun.")
    version, url, expected = _release_info(name, api)
    dest = config.home / "bin" / ("cloudflared.exe" if IS_WIN else "cloudflared")
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".part")
    h = hashlib.sha256()
    req = urllib.request.Request(url, headers={"User-Agent": "terminal-ajani"})
    with urllib.request.urlopen(req, timeout=180) as resp, open(tmp, "wb") as f:  # noqa: S310
        while chunk := resp.read(1 << 16):
            h.update(chunk)
            f.write(chunk)
    if h.hexdigest() != expected:
        tmp.unlink(missing_ok=True)
        raise RuntimeError("cloudflared dosyasının SHA-256 özeti tutmadı; dosya silindi.")
    tmp.replace(dest)
    if not IS_WIN:
        dest.chmod(0o755)
    log.info("cloudflared %s indirildi ve doğrulandı (sha256 %s)", version, expected)
    return str(dest)


class RemoteAccess:
    """Cloudflare tünelini açık tutar ve güncel adresleri telefonlara (şifreli) duyurur."""

    def __init__(self, config, port: int, keys: Callable[[], list[bytes]],
                 on_change: Callable[[], None] | None = None) -> None:
        self.config = config
        self.port = port
        self.keys = keys
        self.on_change = on_change
        self.enabled = bool(config.get("mobile.internet", False))
        self.ntfy = (config.get("mobile.rendezvous_url") or "https://ntfy.sh").rstrip("/")
        self.tunnel_url = ""
        self.status = "kapalı (config: mobile.internet)" if not self.enabled else "başlatılıyor"
        self._proc: subprocess.Popen | None = None
        self._tasks: list[asyncio.Task] = []
        self._stopping = False
        self._published: dict[str, tuple[str, float]] = {}
        self._wake: asyncio.Event | None = None

    # ---- yaşam döngüsü ---------------------------------------------------------------
    async def start(self) -> None:
        self._wake = asyncio.Event()
        if self.enabled:  # internet kapalıysa dışarıya (Cloudflare, ntfy) hiç bağlanılmaz
            self._tasks.append(asyncio.create_task(self._publish_loop()))
            self._tasks.append(asyncio.create_task(self._tunnel_loop()))

    async def stop(self) -> None:
        self._stopping = True
        for t in self._tasks:
            t.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self._kill()

    def _kill(self) -> None:
        if self._proc and self._proc.poll() is None:
            self._proc.terminate()
            try:
                self._proc.wait(5)
            except subprocess.TimeoutExpired:
                self._proc.kill()
        self._proc = None

    def addresses(self) -> dict:
        return {"lan": [f"http://{ip}:{self.port}" for ip in lan_addresses()], "tunnel": self.tunnel_url}

    def _set(self, status: str, url: str | None = None) -> None:
        changed = url is not None and url != self.tunnel_url
        self.status = status
        if url is not None:
            self.tunnel_url = url
        if changed:
            self.republish()  # yeni adres: hemen yeniden duyur
        if self.on_change:
            self.on_change()

    async def _tunnel_loop(self) -> None:
        delay = 5
        while not self._stopping:
            exe = find_cloudflared(self.config)
            if not exe:
                self._set("cloudflared indiriliyor (yalnızca ilk sefer, ~40 MB)")
                try:
                    exe = await asyncio.to_thread(download_cloudflared, self.config)
                except Exception as exc:
                    self._set(f"cloudflared indirilemedi: {exc}")
                    await asyncio.sleep(min(delay, 300))
                    delay *= 2
                    continue
            self._set("tünel açılıyor")
            started = time.monotonic()
            try:
                url = await self._run_tunnel(exe)
            except Exception as exc:
                log.warning("Tünel hatası: %s", exc)
                url = None
            if self._stopping:
                return
            self._set("tünel koptu, yeniden açılıyor" if url else "tünel açılamadı, tekrar denenecek", "")
            if time.monotonic() - started > 600:
                delay = 5
            await asyncio.sleep(min(delay, 300))
            delay = min(delay * 2, 300)

    async def _run_tunnel(self, exe: str) -> str | None:
        args = [exe, "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{self.port}"]
        flags = subprocess.CREATE_NO_WINDOW if IS_WIN else 0
        self._proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True,
                                      encoding="utf-8", errors="replace", creationflags=flags)
        loop = asyncio.get_running_loop()
        url: str | None = None
        proc = self._proc
        while True:
            line = await loop.run_in_executor(None, proc.stderr.readline)
            if not line:
                break
            m = URL_RE.search(line)
            if m and not url:
                url = m.group(0)
                self._set("açık", url)
        await loop.run_in_executor(None, proc.wait)
        return url

    # ---- buluşma noktası -------------------------------------------------------------
    async def _publish_loop(self) -> None:
        import aiohttp

        last_lan: list[str] = []
        async with aiohttp.ClientSession() as http:
            while True:
                addrs = self.addresses()
                if addrs["lan"] != last_lan:
                    last_lan = addrs["lan"]
                    self._published.clear()
                payload = {**addrs, "ts": int(time.time())}
                for key in self.keys():
                    topic = rendezvous_topic(key)
                    sig = f"{addrs['tunnel']}|{','.join(addrs['lan'])}"
                    prev = self._published.get(topic)
                    if prev and prev[0] == sig and time.time() - prev[1] < 3600:  # ntfy önbelleği saatler sürer
                        continue
                    try:
                        async with http.post(f"{self.ntfy}/{topic}", data=seal_rendezvous(key, payload),
                                             headers={"Cache": "yes"}, timeout=aiohttp.ClientTimeout(total=15)) as r:
                            if r.status < 300:
                                self._published[topic] = (sig, time.time())
                    except Exception as exc:
                        log.debug("Buluşma noktasına yazılamadı: %s", exc)
                try:
                    await asyncio.wait_for(self._wake.wait(), 20)
                except asyncio.TimeoutError:
                    pass
                self._wake.clear()

    def republish(self) -> None:
        """Adresleri hemen yeniden duyur (yeni eşleşme veya adres değişikliği)."""
        self._published.clear()
        if self._wake is not None:
            self._wake.set()

