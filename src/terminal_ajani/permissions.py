"""Onay / izin sistemi.

Kural: hiçbir araç, sizin onayınız (ya da sizin önceden yazdığınız kalıcı bir izin kuralı)
olmadan bilgisayar üzerinde işlem yapamaz. Onay isteği, komutun geldiği kanala gider
(CLI -> terminal sorusu, masaüstü -> diyalog, telefon -> onay kartı). Zaman aşımında cevap
"hayır" sayılır.
"""

from __future__ import annotations

import asyncio
import re
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Protocol

from .audit import AuditLog
from .config import CATEGORIES, Config
from .events import EventBus

RISK_LABELS = {"low": "düşük", "medium": "orta", "high": "yüksek", "critical": "KRİTİK"}


class Decision(str, Enum):
    ALLOW_ONCE = "once"
    ALLOW_SESSION = "session"  # bu oturum boyunca aynı kapsam için tekrar sorma
    DENY = "deny"


@dataclass
class ActionRequest:
    tool: str
    category: str
    summary: str  # kullanıcıya gösterilecek tek satır
    scope: str  # oturum izni anahtarı (ör. 'git', 'chrome', 'github.com')
    risk: str = "medium"
    details: str = ""
    channel: str = "?"
    agent: str = "?"
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:10])

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "tool": self.tool,
            "category": self.category,
            "category_label": CATEGORIES.get(self.category, self.category),
            "summary": self.summary,
            "scope": self.scope,
            "risk": self.risk,
            "risk_label": RISK_LABELS.get(self.risk, self.risk),
            "details": self.details,
            "channel": self.channel,
            "agent": self.agent,
        }


class Approver(Protocol):
    async def request_approval(self, req: ActionRequest) -> Decision: ...


class DenyAllApprover:
    """Onay kanalı olmayan durumlar için: her şeyi reddeder."""

    async def request_approval(self, req: ActionRequest) -> Decision:
        return Decision.DENY


@dataclass
class AuthResult:
    allowed: bool
    reason: str


class PermissionManager:
    def __init__(self, config: Config, audit: AuditLog, bus: EventBus) -> None:
        self.config = config
        self.audit = audit
        self.bus = bus
        self.session_grants: set[tuple[str, str]] = set()
        self.paused = False  # acil durdurma: tüm yeni işlemleri reddet

    # ---- politika ---------------------------------------------------------
    def policy_for(self, category: str) -> str:
        policy = (self.config.get("permissions.categories") or {}).get(category, "ask")
        return policy if policy in ("ask", "allow", "deny") else "ask"

    def set_policy(self, category: str, policy: str) -> None:
        if category not in CATEGORIES or policy not in ("ask", "allow", "deny"):
            raise ValueError("Geçersiz kategori veya politika")
        self.config.data["permissions"]["categories"][category] = policy

    def _matches_allow_pattern(self, req: ActionRequest) -> bool:
        patterns = (self.config.get("permissions.allow_patterns") or {}).get(req.category, [])
        for pattern in patterns:
            try:
                if re.search(pattern, req.summary, flags=re.IGNORECASE):
                    return True
            except re.error:
                continue
        return False

    def revoke_session_grants(self) -> None:
        self.session_grants.clear()
        self.bus.publish("grants_changed", grants=[])

    def list_session_grants(self) -> list[dict]:
        return [{"category": c, "scope": s} for c, s in sorted(self.session_grants)]

    # ---- yetkilendirme ----------------------------------------------------
    async def authorize(self, req: ActionRequest, approver: Approver | None) -> AuthResult:
        result = await self._authorize(req, approver)
        self.audit.write(
            "authorization",
            request=req.to_dict(),
            allowed=result.allowed,
            reason=result.reason,
        )
        self.bus.publish("authorization", request=req.to_dict(), allowed=result.allowed, reason=result.reason)
        return result

    async def _authorize(self, req: ActionRequest, approver: Approver | None) -> AuthResult:
        if self.paused:
            return AuthResult(False, "Ajan duraklatıldı (acil durdurma aktif).")
        if req.category == "internal":
            return AuthResult(True, "Dahili işlem (bilgisayara erişmez)")

        policy = self.policy_for(req.category)
        if policy == "deny":
            return AuthResult(False, f"'{req.category}' kategorisi ayarlarda kapalı.")

        if req.risk == "critical":
            if not self.config.get("permissions.allow_critical", False):
                return AuthResult(
                    False,
                    "Kritik (geri dönüşsüz) işlem engellendi. Gerekirse kendiniz çalıştırın "
                    "veya ayarlarda allow_critical'ı açın.",
                )
            # Kritik işlem: politika 'allow' olsa da her seferinde sorulur, oturum izni verilmez.
            decision = await self._ask(req, approver)
            if decision == Decision.DENY:
                return AuthResult(False, "Kullanıcı reddetti.")
            return AuthResult(True, "Kullanıcı bu seferlik onayladı (kritik).")

        if policy == "allow":
            return AuthResult(True, "Kategori ayarlarda önceden izinli.")
        if self._matches_allow_pattern(req):
            return AuthResult(True, "Kalıcı izin kuralıyla eşleşti.")
        if (req.category, req.scope) in self.session_grants:
            return AuthResult(True, f"Bu oturumda '{req.scope}' için izin verilmişti.")

        decision = await self._ask(req, approver)
        if decision == Decision.DENY:
            return AuthResult(False, "Kullanıcı reddetti veya süre doldu.")
        if decision == Decision.ALLOW_SESSION and req.scope:
            self.session_grants.add((req.category, req.scope))
            self.bus.publish("grants_changed", grants=self.list_session_grants())
            return AuthResult(True, f"Kullanıcı oturum boyunca '{req.scope}' için onayladı.")
        return AuthResult(True, "Kullanıcı onayladı.")

    async def _ask(self, req: ActionRequest, approver: Approver | None) -> Decision:
        if approver is None:
            return Decision.DENY
        timeout = float(self.config.get("permissions.approval_timeout_seconds", 120))
        self.bus.publish("approval_pending", request=req.to_dict())
        try:
            decision = await asyncio.wait_for(approver.request_approval(req), timeout=timeout)
        except asyncio.TimeoutError:
            decision = Decision.DENY
        except Exception as exc:  # onay kanalı hatası -> güvenli taraf: reddet
            self.audit.write("approval_error", request=req.to_dict(), error=repr(exc))
            decision = Decision.DENY
        self.bus.publish("approval_resolved", request=req.to_dict(), decision=decision.value)
        if req.risk == "critical" and decision == Decision.ALLOW_SESSION:
            decision = Decision.ALLOW_ONCE
        return decision


class FutureApprover:
    """Onayları bir dış arayüze (GUI, IPC istemcisi, telefon) ileten genel yardımcı.

    `on_request` çağrılır; arayüz kararı `resolve(id, decision)` ile verir.
    """

    def __init__(self, on_request) -> None:
        self._on_request = on_request
        self._pending: dict[str, asyncio.Future[Decision]] = {}

    async def request_approval(self, req: ActionRequest) -> Decision:
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[Decision] = loop.create_future()
        self._pending[req.id] = fut
        try:
            await self._on_request(req)
            return await fut
        finally:
            self._pending.pop(req.id, None)

    def resolve(self, request_id: str, decision: Decision | str) -> bool:
        fut = self._pending.get(request_id)
        if fut is None or fut.done():
            return False
        fut.set_result(Decision(decision))
        return True

    def cancel_all(self) -> None:
        for fut in list(self._pending.values()):
            if not fut.done():
                fut.set_result(Decision.DENY)
