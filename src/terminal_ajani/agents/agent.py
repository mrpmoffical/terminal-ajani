"""Ajan döngüsü (elle yazılmış: her araç çağrısı izin kontrolünden geçer). Sağlayıcıdan bağımsızdır."""

from __future__ import annotations

import asyncio
from typing import Any

from ..context import current_agent
from ..events import EventBus
from ..tools.base import ToolOutput, ToolRegistry


class Agent:
    def __init__(
        self,
        name: str,
        system_prompt: str,
        tool_names: list[str],
        registry: ToolRegistry,
        llm,
        bus: EventBus,
        effort: str = "medium",
        max_iterations: int = 25,
        server_tools: list[dict[str, Any]] | None = None,
    ) -> None:
        self.name = name
        self.system_prompt = system_prompt
        self.tool_names = tool_names
        self.registry = registry
        self.llm = llm
        self.bus = bus
        self.effort = effort
        self.max_iterations = max_iterations
        self.server_tools = server_tools or []

    async def run_task(self, task: str) -> str:
        """Bağımsız görev: yeni, boş bir geçmişle çalışır."""
        return await self.run([self.llm.user_message(task)])

    async def run(self, history: list[Any]) -> str:
        """`history` yerinde büyütülür (yalnızca ekleme; geçmiş düzenlenmez)."""
        token = current_agent.set(self.name)
        self.bus.publish("agent_start", agent=self.name)
        try:
            return await self._loop(history)
        finally:
            self.bus.publish("agent_end", agent=self.name)
            current_agent.reset(token)

    async def _loop(self, history: list[Any]) -> str:
        texts: list[str] = []
        tool_defs = self.registry.definitions(self.tool_names)
        for _ in range(self.max_iterations):
            step = await self.llm.step(system=self.system_prompt, tool_defs=tool_defs, history=history,
                                       effort=self.effort, server_tools=self.server_tools)
            texts = step.texts
            if texts:
                self.bus.publish("agent_text", agent=self.name, text="\n".join(texts))
            if step.stop == "refusal":
                return "Model bu isteği güvenlik gerekçesiyle yanıtlamadı" + (
                    f" ({step.refusal_reason})." if step.refusal_reason else ".")
            if not step.tool_calls:
                suffix = "\n(yanıt uzunluk sınırında kesildi)" if step.stop == "max_tokens" else ""
                return "\n".join(texts) + suffix
            if step.stop == "max_tokens":
                # Araç girdisi yarıda kesilmiş olabilir: çalıştırma, hata döndür.
                outputs = [ToolOutput("Araç girdisi kesildi; daha kısa girdiyle tekrar deneyin.", True)
                           for _ in step.tool_calls]
            else:
                outputs = await asyncio.gather(
                    *(self.registry.execute(c.name, c.args) for c in step.tool_calls)
                )
            history.append(self.llm.tool_results(list(zip(step.tool_calls, outputs))))
        return ("\n".join(texts) + "\n" if texts else "") + f"(adım sınırına ulaşıldı: {self.max_iterations})"
