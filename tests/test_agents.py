import asyncio
import shutil

import pytest

from conftest import FakeLLM, text_block, tool_block
from terminal_ajani.context import Channel
from terminal_ajani.core import Core

pytestmark = pytest.mark.skipif(not shutil.which("bash"), reason="bash gerekli")


@pytest.fixture
async def core(config):
    config.data["terminal"]["default_shell"] = "bash"
    c = Core(config)
    yield c
    await c.shutdown()


async def test_orchestrator_runs_approved_command(core, scripted):
    llm = FakeLLM([
        ("tool_use", [text_block("Çalıştırıyorum"), tool_block("t1", "delegate_tasks",
                                                               {"tasks": [{"agent": "terminal", "task": "echo yaz"}]})]),
        # terminal ajanı
        ("tool_use", [tool_block("t2", "run_command", {"command": "echo merhaba"})]),
        ("end_turn", [text_block("echo çalıştı: merhaba")]),
        # orkestratör son yanıt
        ("end_turn", [text_block("Tamamlandı: merhaba")]),
    ])
    core._llm = llm
    ap = scripted("once")
    reply = await core.handle("terminalde merhaba yaz", Channel("test", ap))
    assert reply == "Tamamlandı: merhaba"
    assert [r.summary for r in ap.seen] == ["[ana] echo merhaba"]
    # terminal ajanına giden 2. istekte araç sonucu var
    tool_result = llm.calls[2]["messages"][-1]["content"][0]
    assert tool_result["type"] == "tool_result" and "merhaba" in tool_result["content"][0]["text"]
    assert "run_command" in llm.calls[1]["tools"] and "run_command" not in llm.calls[0]["tools"]


async def test_denied_tool_is_reported_to_model(core, scripted):
    llm = FakeLLM([
        ("tool_use", [tool_block("t1", "get_hardware_info", {"sections": ["gpu"]})]),
        ("end_turn", [text_block("İzin verilmedi.")]),
    ])
    core._llm = llm
    reply = await core.handle("gpu durumu", Channel("test", scripted("deny")))
    assert reply == "İzin verilmedi."
    result = llm.calls[1]["messages"][-1]["content"][0]
    assert result["is_error"] is True and "İZİN VERİLMEDİ" in result["content"][0]["text"]


async def test_parallel_delegation(core, scripted):
    # İki uzman aynı anda çalışır; FakeLLM çağrı sırasını sabitlemek için her uzmanın yanıtı tek adım
    llm = FakeLLM([
        ("tool_use", [tool_block("t1", "delegate_tasks", {"tasks": [
            {"agent": "terminal", "task": "görev A"}, {"agent": "files", "task": "görev B"}]})]),
        ("end_turn", [text_block("A bitti")]),
        ("end_turn", [text_block("B bitti")]),
        ("end_turn", [text_block("İkisi de bitti")]),
    ])
    core._llm = llm
    reply = await core.handle("iki iş", Channel("test", scripted()))
    assert reply == "İkisi de bitti"
    combined = llm.calls[3]["messages"][-1]["content"][0]["content"][0]["text"]
    assert "A bitti" in combined and "B bitti" in combined


async def test_invalid_tool_input(core, scripted):
    llm = FakeLLM([
        ("tool_use", [tool_block("t1", "run_command", {"cmd": "x"})]),
        ("end_turn", [text_block("tamam")]),
    ])
    core._llm = llm
    core._agents.clear()
    # orkestratörün run_command'ı yok -> bilinmeyen değil, şema hatası beklenmez; doğrudan kayıttan dene
    out = await core.registry.execute("run_command", {"cmd": "x"})
    assert out.is_error and "Geçersiz girdi" in out.text


async def test_fastpath_skips_llm(core, scripted, monkeypatch):
    opened = []
    monkeypatch.setattr(core.launcher, "open_url", lambda url, browser=None: opened.append(url) or "chrome")
    core._llm = FakeLLM([])
    ap = scripted("once")
    reply = await core.handle("youtube aç", Channel("test", ap))
    assert reply.startswith("✓") and opened == ["https://www.youtube.com"]
    assert core._llm.calls == []


async def test_commands_and_lock(core, scripted):
    ch = Channel("test", scripted("once"))
    assert "Acil kilit aktif" in await core.handle("/kilit", ch)
    out = await core.registry.execute("list_processes", {})
    assert out.is_error  # kilitliyken onaylı bile olsa çalışmaz
    assert "kaldırıldı" in await core.handle("/kilitac", ch)
    assert "terminal.execute" in await core.handle("/izinler", ch)


async def test_cancel(core, scripted):
    llm = FakeLLM([])

    async def slow(**kw):
        await asyncio.sleep(10)

    llm._create = slow
    core._llm = llm
    ch = Channel("test", scripted())
    task = asyncio.create_task(core.handle("uzun iş", ch))
    await asyncio.sleep(0.05)
    assert core.cancel_all() == 1
    assert await task == "Görev iptal edildi."
