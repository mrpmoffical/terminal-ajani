"""Telefon eşleştirme ve cihaz anahtarları.

- Eşleştirme yalnızca siz bilgisayarda "Yeni eşleştirme kodu" dediğinizde başlar. QR kodun içinde
  256 bitlik rastgele bir anahtar vardır; QR tek kullanımlıktır, birkaç dakikada geçersiz olur ve
  yanlış anahtarla 5 denemeden sonra iptal edilir.
- Eşleşen telefon bu anahtarı saklar; bilgisayar da cihaz kaydında saklar (`devices.json`, kullanıcı
  klasörünüzde). Her bağlantı bu anahtarla uçtan uca şifrelenir; anahtar ağdan hiç geçmez.
- Cihazlar masaüstü uygulamasından tek tek kaldırılabilir; kaldırılan cihazın bağlantısı anında kesilir.
"""

from __future__ import annotations

import json
import secrets
import threading
import time
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path

from .securechannel import b64d, b64e, new_key

MAX_PAIR_ATTEMPTS = 5


@dataclass
class Device:
    id: str
    name: str
    key_b64: str
    created: float
    last_seen: float = 0.0

    @property
    def key(self) -> bytes:
        return b64d(self.key_b64)

    def public(self) -> dict:
        return {"id": self.id, "name": self.name, "created": self.created, "last_seen": self.last_seen}


@dataclass
class PendingPairing:
    pid: str
    key: bytes
    expires: float
    attempts: int = 0


class DeviceStore:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.Lock()
        self._devices: dict[str, Device] = {}
        self._pending: PendingPairing | None = None
        self._load()

    # ---- kalıcılık -----------------------------------------------------------
    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        for d in data.get("devices", []):
            try:
                dev = Device(**d)  # eski sürüm kayıtlarında anahtar yok: atlanır, yeniden eşleştirilir
                dev.key  # noqa: B018 - geçerli base64 mi
            except (TypeError, ValueError):
                continue
            self._devices[dev.id] = dev

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"devices": [asdict(d) for d in self._devices.values()]}, indent=2),
                       encoding="utf-8")
        tmp.replace(self.path)

    # ---- eşleştirme -------------------------------------------------------------
    def new_pairing(self, minutes: float = 10) -> PendingPairing:
        """Yeni tek kullanımlık eşleştirme: rastgele kimlik + 256 bit anahtar. Öncekini iptal eder."""
        with self._lock:
            self._pending = PendingPairing(pid=secrets.token_hex(6), key=new_key(),
                                           expires=time.time() + minutes * 60)
            return self._pending

    def pending(self, pid: str) -> PendingPairing | None:
        with self._lock:
            p = self._pending
            if p and p.expires <= time.time():
                self._pending = p = None
            return p if p and secrets.compare_digest(p.pid, str(pid)) else None

    def pairing_failed(self, pid: str) -> None:
        with self._lock:
            p = self._pending
            if p and p.pid == pid:
                p.attempts += 1
                if p.attempts >= MAX_PAIR_ATTEMPTS:
                    self._pending = None

    def cancel_pairing(self) -> None:
        with self._lock:
            self._pending = None

    def complete_pairing(self, pid: str, name: str) -> Device | None:
        """Şifreli el sıkışması başarılı olduktan sonra çağrılır: QR'daki anahtarla cihazı kaydeder."""
        with self._lock:
            p = self._pending
            if not p or p.pid != pid or p.expires <= time.time():
                return None
            self._pending = None  # tek kullanımlık
            dev = Device(id=uuid.uuid4().hex[:12], name=(name or "Telefon").strip()[:40],
                         key_b64=b64e(p.key), created=time.time(), last_seen=time.time())
            self._devices[dev.id] = dev
            self._save()
            return dev

    # ---- cihazlar -------------------------------------------------------------
    def get(self, device_id: str | None) -> Device | None:
        with self._lock:
            return self._devices.get(str(device_id)) if device_id else None

    def keys(self, include_pending: bool = False) -> list[bytes]:
        """Adres duyurusu yapılacak anahtarlar (bekleyen eşleştirme dahil: telefon tünel adresini oradan bulur)."""
        with self._lock:
            out = [d.key for d in self._devices.values()]
            p = self._pending
            if include_pending and p and p.expires > time.time():
                out.append(p.key)
            return out

    def touch(self, device_id: str) -> None:
        with self._lock:
            dev = self._devices.get(device_id)
            if dev:
                dev.last_seen = time.time()
                self._save()

    def list(self) -> list[dict]:
        with self._lock:
            return [d.public() for d in sorted(self._devices.values(), key=lambda d: d.created)]

    def revoke(self, device_id: str) -> bool:
        with self._lock:
            if self._devices.pop(device_id, None) is None:
                return False
            self._save()
            return True
