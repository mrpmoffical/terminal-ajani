"""Yapılandırma yükleme.

Öncelik: varsayılanlar < config.yaml < ortam değişkenleri.
Gizli bilgiler (API anahtarları) yalnızca ortam değişkeninden / .env'den okunur.
"""

from __future__ import annotations

import copy
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

try:  # .env desteği isteğe bağlı
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover
    load_dotenv = None


def app_dir() -> Path:
    """Kullanıcıya özel yapılandırma/veri klasörü."""
    override = os.environ.get("AJAN_HOME")
    if override:
        return Path(override).expanduser()
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
        return base / "TerminalAjani"
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "terminal-ajani"


# Kategoriler: her araç bir kategoriye aittir; politika kategori bazında uygulanır.
#   ask   -> her seferinde onay istenir (varsayılan)
#   allow -> onaysız çalışır (sadece sizin açıkça izin verdiğiniz kategoriler)
#   deny  -> tamamen kapalı
CATEGORIES = {
    "terminal.execute": "Terminalde komut çalıştırma / girdi gönderme",
    "apps.open": "Uygulama açma",
    "web.open": "Tarayıcıda adres / arama açma",
    "hardware.read": "Donanım bilgisi okuma (CPU, GPU, RAM, disk, pil)",
    "process.read": "Çalışan işlemleri listeleme",
    "process.kill": "İşlem sonlandırma",
    "files.read": "Dosya / klasör okuma",
    "files.write": "Dosya yazma / oluşturma",
    "screen.capture": "Ekran görüntüsü alma",
}

DEFAULTS: dict[str, Any] = {
    "llm": {
        "provider": "gemini",  # gemini | claude
        # Yönetici ajan hızlı yanıt için düşük düşünme seviyesi; uzman ajanlar orta.
        "orchestrator_effort": "low",
        "specialist_effort": "medium",
        "max_iterations": 25,
        "history_limit": 80,  # mesaj sayısı; aşılınca konuşma sıfırlanır
    },
    "gemini": {
        # Hesapta yoksa otomatik olarak kullanılabilir bir Flash modeline geçilir.
        "model": "gemini-3.8-flash",
        "max_output_tokens": 16000,
        # Sunucu yoğun (503) veya kota dolu (429) olunca sırayla denenecek yedek modeller.
        # Boş bırakılırsa hesapta bulunan Flash modelleri kullanılır.
        "fallback_models": [],
        "retries_per_model": 2,      # 5xx hatalarında aynı modelle kaç kez daha denensin
        "retry_base_seconds": 1.5,   # bekleme: 1.5 s, 3 s, ... (+ rastgele pay)
        "cooldown_seconds": 120,     # hata veren model bu süre boyunca sona alınır
    },
    "claude": {
        "model": "claude-opus-5-5",
        "max_tokens": 16000,
        "refusal_fallback": True,
        "web_search": False,
    },
    "permissions": {
        "categories": {name: "ask" for name in CATEGORIES},
        # Kalıcı izin kuralları: {category: [regex, ...]} - eşleşen işlemler onaysız çalışır.
        "allow_patterns": {},
        "approval_timeout_seconds": 120,
        # Kritik (yıkıcı) komutlar: false ise kesin engellenir; true ise her seferinde onay sorulur.
        "allow_critical": False,
    },
    "files": {
        # Dosya araçları yalnızca bu klasörlerin içinde çalışır.
        "allowed_roots": ["~"],
        "max_read_bytes": 200_000,
    },
    "terminal": {
        "default_shell": "auto",  # auto | pwsh | powershell | cmd | bash | wsl
        "command_timeout_seconds": 120,
        "max_sessions": 8,
        "output_limit_chars": 12_000,
    },
    "apps": {
        # Kendi kısayollarınız: ad -> çalıştırılabilir yol, komut veya URI
        "aliases": {},
        "default_browser": "chrome",
    },
    "server": {"host": "127.0.0.1", "port": 47821},
    "mobile": {
        "enabled": True,
        "port": 47822,
        # Aynı Wi-Fi'daki telefon doğrudan bağlanır (ev ağında dinler). false: yalnızca tünel üzerinden.
        "lan": True,
        # Ev dışından (mobil veri) erişim: Cloudflare hızlı tüneli + ntfy.sh adres duyurusu. Hesap gerekmez.
        # Varsayılan kapalı: açmadıkça bilgisayar dışarıya hiçbir bağlantı açmaz, yalnızca aynı Wi-Fi çalışır.
        "internet": False,
        # Telefondan elle yazılan terminal komutları da ajan komutları gibi izin kurallarından ve onaydan geçer.
        "terminal_approval": True,
        # Tünel adresi her açılışta değiştiği için güncel adres şifreli olarak buraya yazılır (telefon okur).
        "rendezvous_url": "https://ntfy.sh",
        "cloudflared_path": "",  # boşsa PATH'te aranır, yoksa ilk açılışta indirilir
        "pairing_code_minutes": 10,
    },
    "voice": {
        "model": "large-v3-turbo",
        "device": "cuda",  # RTX 4070 -> cuda; sorun olursa "cpu"
        "compute_type": "float16",  # cpu için "int8"
        "language": "tr",
    },
    "ui": {"language": "tr", "hardware_refresh_ms": 2000},
    # Ajanların sistem istemine eklenen makine profili
    "machine": {
        "model": "MSI Katana B13V",
        "gpu": "NVIDIA GeForce RTX 4070 Laptop GPU (8 GB VRAM)",
        "ram_gb": 32,
    },
}


def _deep_merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = value
    return out


@dataclass
class Config:
    data: dict[str, Any]
    path: Path | None = None
    home: Path = field(default_factory=app_dir)

    # ---- kısayollar -------------------------------------------------------
    def get(self, dotted: str, default: Any = None) -> Any:
        node: Any = self.data
        for part in dotted.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node

    @property
    def anthropic_api_key(self) -> str | None:
        return os.environ.get("ANTHROPIC_API_KEY")

    @property
    def gemini_api_key(self) -> str | None:
        return os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")


    @property
    def audit_log_path(self) -> Path:
        return self.home / "audit.jsonl"

    @property
    def token_path(self) -> Path:
        return self.home / "ipc_token"

    @property
    def devices_path(self) -> Path:
        return self.home / "devices.json"

    @property
    def screenshots_dir(self) -> Path:
        return self.home / "screenshots"

    def save(self) -> None:
        """Politika değişikliklerini config.yaml'a yazar (GUI'den)."""
        target = self.path or (self.home / "config.yaml")
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(target, "w", encoding="utf-8") as fh:
            yaml.safe_dump(self.data, fh, allow_unicode=True, sort_keys=False)
        self.path = target


def load_config(path: str | Path | None = None) -> Config:
    home = app_dir()
    home.mkdir(parents=True, exist_ok=True)
    if load_dotenv:
        load_dotenv(home / ".env")
        load_dotenv()  # çalışma klasöründeki .env
    cfg_path = Path(path) if path else home / "config.yaml"
    user_data: dict[str, Any] = {}
    if cfg_path.exists():
        with open(cfg_path, encoding="utf-8") as fh:
            user_data = yaml.safe_load(fh) or {}
    data = _deep_merge(DEFAULTS, user_data)
    return Config(data=data, path=cfg_path if cfg_path.exists() else None, home=home)
