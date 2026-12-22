"""İsteğin hangi kanaldan (CLI, masaüstü, telefon) geldiğini taşıyan bağlam."""

from __future__ import annotations

import contextvars
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Awaitable, Callable, Optional

if TYPE_CHECKING:
    from .permissions import Approver


@dataclass
class Channel:
    name: str  # "cli", "desktop", "mobile"
    approver: "Approver"
    conversation_id: str = "default"
    # Ekran görüntüsü gibi dosyaları kanala iletmek için (ör. telefona ekran görüntüsü)
    send_file: Optional[Callable[[str, str], Awaitable[None]]] = None
    meta: dict[str, Any] = field(default_factory=dict)


current_channel: contextvars.ContextVar[Optional[Channel]] = contextvars.ContextVar(
    "current_channel", default=None
)
current_agent: contextvars.ContextVar[str] = contextvars.ContextVar("current_agent", default="?")
