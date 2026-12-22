"""Araç altyapısı: şema doğrulama, izin kontrolü, denetim kaydı ve olay yayını tek yerde."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

import jsonschema

from ..audit import AuditLog
from ..context import current_agent, current_channel
from ..events import EventBus
from ..permissions import ActionRequest, PermissionManager


@dataclass
class ToolOutput:
    text: str
    is_error: bool = False
    image_path: str | None = None  # ekran görüntüsü vb.


@dataclass
class Describe:
    summary: str
    scope: str = ""
    risk: str = "medium"
    details: str = ""


Handler = Callable[[dict[str, Any]], Awaitable[ToolOutput]]
Describer = Callable[[dict[str, Any]], Describe]


@dataclass
class ToolSpec:
    name: str
    description: str
    input_schema: dict[str, Any]
    category: str  # config.CATEGORIES anahtarı veya "internal"
    handler: Handler
    describe: Describer
    tags: set[str] = field(default_factory=set)  # hangi ajanlar kullanabilir

    def api_definition(self) -> dict[str, Any]:
        return {"name": self.name, "description": self.description, "input_schema": self.input_schema}


def obj_schema(properties: dict[str, Any], required: list[str] | None = None) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": required or [],
        "additionalProperties": False,
    }


class ToolRegistry:
    def __init__(self, permissions: PermissionManager, audit: AuditLog, bus: EventBus) -> None:
        self.permissions = permissions
        self.audit = audit
        self.bus = bus
        self._tools: dict[str, ToolSpec] = {}

    def register(self, spec: ToolSpec) -> None:
        if spec.name in self._tools:
            raise ValueError(f"Araç zaten kayıtlı: {spec.name}")
        self._tools[spec.name] = spec

    def get(self, name: str) -> ToolSpec | None:
        return self._tools.get(name)

    def names(self, tag: str | None = None) -> list[str]:
        return sorted(n for n, t in self._tools.items() if tag is None or tag in t.tags)

    def definitions(self, names: list[str]) -> list[dict[str, Any]]:
        # Deterministik sıra -> prompt önbelleği bozulmaz
        return [self._tools[n].api_definition() for n in sorted(names) if n in self._tools]

    async def execute(self, name: str, args: dict[str, Any]) -> ToolOutput:
        spec = self._tools.get(name)
        if spec is None:
            return ToolOutput(f"Bilinmeyen araç: {name}", is_error=True)
        if not isinstance(args, dict):
            return ToolOutput("Araç girdisi bir JSON nesnesi olmalı.", is_error=True)
        try:
            jsonschema.validate(args, spec.input_schema)
        except jsonschema.ValidationError as exc:
            return ToolOutput(f"Geçersiz girdi: {exc.message}", is_error=True)

        try:
            desc = spec.describe(args)
        except Exception as exc:
            return ToolOutput(f"Girdi değerlendirilemedi: {exc}", is_error=True)

        channel = current_channel.get()
        agent = current_agent.get()
        req = ActionRequest(
            tool=name,
            category=spec.category,
            summary=desc.summary,
            scope=desc.scope,
            risk=desc.risk,
            details=desc.details,
            channel=channel.name if channel else "?",
            agent=agent,
        )
        auth = await self.permissions.authorize(req, channel.approver if channel else None)
        if not auth.allowed:
            return ToolOutput(f"İZİN VERİLMEDİ: {auth.reason} İşlem yapılmadı.", is_error=True)

        conv = channel.conversation_id if channel else "?"
        self.bus.publish("tool_call", agent=agent, tool=name, summary=desc.summary, conversation=conv)
        started = time.monotonic()
        try:
            output = await spec.handler(args)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            output = ToolOutput(f"Hata: {type(exc).__name__}: {exc}", is_error=True)
        elapsed = round(time.monotonic() - started, 2)
        self.audit.write(
            "tool_result",
            tool=name,
            agent=agent,
            summary=desc.summary,
            is_error=output.is_error,
            seconds=elapsed,
            preview=output.text[:500],
        )
        self.bus.publish(
            "tool_result", agent=agent, tool=name, is_error=output.is_error, preview=output.text[:400],
            seconds=elapsed, conversation=conv,
        )
        if output.image_path and channel and channel.send_file:
            try:
                await channel.send_file(output.image_path, desc.summary)
            except Exception:
                pass
        return output


def truncate_middle(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    head = limit * 2 // 5
    tail = limit - head
    return f"{text[:head]}\n... [{len(text) - limit} karakter kısaltıldı] ...\n{text[-tail:]}"
