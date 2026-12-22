import asyncio
from types import SimpleNamespace

import pytest

from terminal_ajani.config import load_config
from terminal_ajani.permissions import Decision


@pytest.fixture
def config(tmp_path, monkeypatch):
    monkeypatch.setenv("AJAN_HOME", str(tmp_path / "home"))
    cfg = load_config(tmp_path / "none.yaml")
    cfg.data["files"]["allowed_roots"] = [str(tmp_path)]
    cfg.data["permissions"]["approval_timeout_seconds"] = 2
    return cfg


class ScriptedApprover:
    """Önceden belirlenmiş cevaplar veren sahte onaylayıcı."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.seen = []

    async def request_approval(self, req):
        self.seen.append(req)
        if not self.answers:
            return Decision.DENY
        ans = self.answers.pop(0)
        if ans == "hang":
            await asyncio.sleep(3600)
        return Decision(ans)


def text_block(text):
    return SimpleNamespace(type="text", text=text)


def tool_block(id_, name, input_):
    return SimpleNamespace(type="tool_use", id=id_, name=name, input=input_)


from terminal_ajani.agents.llm import AnthropicLLM  # noqa: E402


class FakeLLM(AnthropicLLM):
    """Senaryolu sahte model (Anthropic mesaj biçimi): her çağrıda sıradaki yanıtı döndürür."""

    provider = "fake"

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    async def _create(self, *, system, tools, messages, effort):
        self.calls.append({"system": system, "tools": [t["name"] for t in tools], "messages": list(messages)})
        stop, content = self.responses.pop(0)
        return SimpleNamespace(stop_reason=stop, content=content)


@pytest.fixture
def scripted():
    return ScriptedApprover
