"""Telefon ile bilgisayar arasındaki uçtan uca şifreleme.

Anahtar: eşleştirmede bilgisayar ekranındaki QR kodun içindeki 256 bitlik rastgele anahtar (K).
QR yalnızca bilgisayar ekranında görünür; anahtar ağdan hiç geçmez.

Her bağlantıda:
  telefon -> {"t":"hello", "cn": 16 bayt rastgele}      (düz metin)
  bilgisayar -> {"t":"challenge", "sn": 16 bayt rastgele} (düz metin)
  oturum anahtarları = HKDF-SHA256(K, tuz = cn||sn, bilgi = "ta1 c2s" / "ta1 s2c")
Sonraki her mesaj AES-256-GCM ile şifrelenir; nonce = yön başına artan sayaç. Sayaç sırası dışındaki,
tekrar gönderilen veya değiştirilmiş mesajlar reddedilir. Aradaki sunucular (Cloudflare tüneli, ntfy)
yalnızca şifreli veri görür.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
from typing import Any

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

PROTOCOL = 1
QR_PREFIX = "TA1."


class CryptoError(Exception):
    pass


def b64e(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def b64d(text: str) -> bytes:
    return base64.b64decode(text.encode("ascii"), validate=True)


def b64url_e(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def b64url_d(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def hkdf(key: bytes, salt: bytes, info: str, length: int = 32) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=length, salt=salt, info=info.encode()).derive(key)


def new_key() -> bytes:
    return os.urandom(32)


class Session:
    """Bir bağlantının iki yönlü şifreli kanalı."""

    def __init__(self, key: bytes, client_nonce: bytes, server_nonce: bytes, *, is_server: bool) -> None:
        if len(key) != 32 or len(client_nonce) != 16 or len(server_nonce) != 16:
            raise CryptoError("geçersiz anahtar/nonce uzunluğu")
        salt = client_nonce + server_nonce
        c2s = AESGCM(hkdf(key, salt, "ta1 c2s"))
        s2c = AESGCM(hkdf(key, salt, "ta1 s2c"))
        self._send, self._recv = (s2c, c2s) if is_server else (c2s, s2c)
        self._send_ctr = 0
        self._recv_ctr = 0

    @staticmethod
    def _nonce(ctr: int) -> bytes:
        return b"\x00\x00\x00\x00" + ctr.to_bytes(8, "big")

    def seal(self, obj: Any) -> str:
        data = json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8")
        nonce = self._nonce(self._send_ctr)
        self._send_ctr += 1
        return b64e(nonce + self._send.encrypt(nonce, data, None))

    def open(self, frame: str) -> Any:
        try:
            raw = b64d(frame)
        except Exception as exc:
            raise CryptoError("bozuk mesaj") from exc
        if len(raw) < 12 + 16:
            raise CryptoError("kısa mesaj")
        nonce, ct = raw[:12], raw[12:]
        if nonce != self._nonce(self._recv_ctr):
            raise CryptoError("sıra dışı veya tekrar edilmiş mesaj")
        try:
            data = self._recv.decrypt(nonce, ct, None)
        except Exception as exc:
            raise CryptoError("doğrulanamayan mesaj (yanlış anahtar veya değiştirilmiş veri)") from exc
        self._recv_ctr += 1
        return json.loads(data.decode("utf-8"))


# ---- buluşma noktası (ntfy) -------------------------------------------------------
def rendezvous_topic(key: bytes) -> str:
    """Anahtardan türetilen, tahmin edilemeyen konu adı. Konu adı anahtarı açığa çıkarmaz."""
    return "ta1-" + hmac.new(key, b"ta1 rendezvous topic", hashlib.sha256).hexdigest()[:40]


def seal_rendezvous(key: bytes, payload: dict) -> str:
    k = AESGCM(hkdf(key, b"", "ta1 rendezvous"))
    nonce = os.urandom(12)
    return b64e(nonce + k.encrypt(nonce, json.dumps(payload).encode(), b"ta1-rdv"))


def open_rendezvous(key: bytes, text: str) -> dict:
    raw = b64d(text)
    k = AESGCM(hkdf(key, b"", "ta1 rendezvous"))
    return json.loads(k.decrypt(raw[:12], raw[12:], b"ta1-rdv"))


# ---- QR içeriği ---------------------------------------------------------------------
def encode_qr(payload: dict) -> str:
    return QR_PREFIX + b64url_e(json.dumps(payload, separators=(",", ":")).encode())


def decode_qr(text: str) -> dict:
    if not text.startswith(QR_PREFIX):
        raise CryptoError("Terminal Ajanı QR kodu değil")
    return json.loads(b64url_d(text[len(QR_PREFIX):]))
