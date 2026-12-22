"""Gemini istemcisini gerçek google-genai SDK'sı ve yerel sahte bir sunucuyla dener."""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

pytest.importorskip("google.genai")

from terminal_ajani.agents.llm import GeminiLLM, LLMError  # noqa: E402
from terminal_ajani.context import Channel  # noqa: E402
from terminal_ajani.core import Core  # noqa: E402

CAPTURED = []
SCRIPT = []
MODELS = ["gemini-3.6-flash"]


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, obj):
        out = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def do_GET(self):  # models.list
        self._send(200, {"models": [
            {"name": f"models/{m}", "supportedActions": ["generateContent"]} for m in MODELS
        ] + [{"name": "models/gemini-embedding-2", "supportedActions": ["embedContent"]}]})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        CAPTURED.append({"path": self.path, "body": body})
        code, obj = SCRIPT.pop(0)
        self._send(code, obj)

    def log_message(self, *a):
        pass


@pytest.fixture
def server(monkeypatch):
    CAPTURED.clear()
    SCRIPT.clear()
    MODELS[:] = ["gemini-3.6-flash"]
    srv = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


def make_core(config, base_url, monkeypatch):
    from google import genai
    from google.genai import types

    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    real = genai.Client
    monkeypatch.setattr(genai, "Client", lambda **kw: real(**kw, http_options=types.HttpOptions(base_url=base_url)))
    return Core(config)


def model_turn(parts, finish="STOP"):
    return 200, {"candidates": [{"content": {"role": "model", "parts": parts}, "finishReason": finish}]}


async def test_tool_loop_with_thought_signature(config, server, monkeypatch, scripted):
    core = make_core(config, server, monkeypatch)
    SCRIPT.extend([
        model_turn([{"text": "Bakıyorum"},
                    {"functionCall": {"id": "c1", "name": "list_terminals", "args": {}}, "thoughtSignature": "c2lnbmF0dXJl"}]),
        model_turn([{"text": "Açık terminal yok."}]),
    ])
    reply = await core.handle("terminaller?", Channel("t", scripted()))
    assert reply == "Açık terminal yok."
    first, second = CAPTURED
    # Yapılandırılan gemini-3.8-flash listede yok -> listedeki gemini-3.6-flash seçildi
    assert first["path"].endswith("/models/gemini-3.6-flash:generateContent")
    cfg = first["body"]["generationConfig"]
    tc = cfg["thinkingConfig"]
    assert (tc.get("thinkingLevel") or tc.get("thinking_level")) == "LOW"
    decl_names = [d["name"] for d in first["body"]["tools"][0]["functionDeclarations"]]
    assert "delegate_tasks" in decl_names and "run_command" not in decl_names
    decl = first["body"]["tools"][0]["functionDeclarations"][0]
    assert "parametersJsonSchema" in decl or "parameters_json_schema" in decl
    contents = second["body"]["contents"]
    assert [c["role"] for c in contents] == ["user", "model", "user"]
    assert contents[1]["parts"][1]["thoughtSignature"] == "c2lnbmF0dXJl"  # imza geri gönderildi
    fr = contents[2]["parts"][0]["functionResponse"]
    assert fr["id"] == "c1" and fr["name"] == "list_terminals" and "output" in fr["response"]
    await core.shutdown()


async def test_denied_and_refusal(config, server, monkeypatch, scripted):
    core = make_core(config, server, monkeypatch)
    SCRIPT.extend([
        model_turn([{"functionCall": {"name": "get_hardware_info", "args": {"sections": ["gpu"]}}}]),
        model_turn([{"text": "İzin verilmedi."}]),
        (200, {"candidates": [], "promptFeedback": {"blockReason": "SAFETY"}}),
    ])
    assert await core.handle("gpu?", Channel("t", scripted("deny"))) == "İzin verilmedi."
    fr = CAPTURED[1]["body"]["contents"][2]["parts"][0]["functionResponse"]
    assert "error" in fr["response"] and "İZİN VERİLMEDİ" in fr["response"]["error"]
    assert "id" not in fr  # model id vermediyse biz de göndermeyiz
    assert "güvenlik" in await core.handle("başka", Channel("t", scripted()))
    await core.shutdown()


async def test_errors_are_user_friendly(config, server, monkeypatch, scripted):
    core = make_core(config, server, monkeypatch)
    SCRIPT.append((429, {"error": {"code": 429, "message": "quota", "status": "RESOURCE_EXHAUSTED"}}))
    reply = await core.handle("merhaba", Channel("t", scripted()))
    assert "kota" in reply
    assert core.histories.get("default") is None  # yarım geçmiş temizlendi
    await core.shutdown()


async def test_missing_key(config, monkeypatch, scripted):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    with pytest.raises(LLMError):
        GeminiLLM(config)
    core = Core(config)
    assert "aistudio" in await core.handle("projeyi derle", Channel("t", scripted()))
    await core.shutdown()


def busy():
    return 503, {"error": {"code": 503, "message": "The model is overloaded.", "status": "UNAVAILABLE"}}


def quota():
    return 429, {"error": {"code": 429, "message": "quota", "status": "RESOURCE_EXHAUSTED"}}


def used_model(i):
    return CAPTURED[i]["path"].split("models/")[1].split(":")[0]


async def no_sleep(_s):
    return None


async def test_503_retried_on_same_model(config, server, monkeypatch, scripted):
    core = make_core(config, server, monkeypatch)
    core.llm._sleep = no_sleep
    SCRIPT.extend([busy(), busy(), model_turn([{"text": "Tamam."}])])
    assert await core.handle("merhaba", Channel("t", scripted())) == "Tamam."
    assert [used_model(i) for i in range(3)] == ["gemini-3.6-flash"] * 3
    await core.shutdown()


async def test_503_falls_back_to_next_model_and_sticks(config, server, monkeypatch, scripted):
    MODELS[:] = ["gemini-3.8-flash", "gemini-3.7-flash", "gemini-2.5-flash"]
    core = make_core(config, server, monkeypatch)
    core.llm._sleep = no_sleep
    SCRIPT.extend([busy(), busy(), busy(), model_turn([{"text": "Yedekten yanıt."}]),
                   model_turn([{"text": "İkinci."}])])
    assert await core.handle("merhaba", Channel("t", scripted())) == "Yedekten yanıt."
    assert [used_model(i) for i in range(4)] == ["gemini-3.8-flash"] * 3 + ["gemini-3.7-flash"]
    # Hata veren model bir süre sona alınır: sonraki istek doğrudan yedeğe gider
    assert await core.handle("tekrar", Channel("t", scripted())) == "İkinci."
    assert used_model(4) == "gemini-3.7-flash"
    await core.shutdown()


async def test_429_switches_model_immediately(config, server, monkeypatch, scripted):
    MODELS[:] = ["gemini-3.8-flash", "gemini-2.5-flash"]
    core = make_core(config, server, monkeypatch)
    core.llm._sleep = no_sleep
    SCRIPT.extend([quota(), model_turn([{"text": "Oldu."}])])
    assert await core.handle("merhaba", Channel("t", scripted())) == "Oldu."
    assert [used_model(i) for i in range(2)] == ["gemini-3.8-flash", "gemini-2.5-flash"]
    await core.shutdown()


async def test_all_models_busy_gives_clear_message(config, server, monkeypatch, scripted):
    MODELS[:] = ["gemini-3.8-flash", "gemini-2.5-flash"]
    config.data["gemini"]["retries_per_model"] = 1
    core = make_core(config, server, monkeypatch)
    core.llm._sleep = no_sleep
    SCRIPT.extend([busy()] * 4)
    reply = await core.handle("merhaba", Channel("t", scripted()))
    assert "yanıt vermiyor" in reply and "gemini-2.5-flash" in reply
    assert len(CAPTURED) == 4
    await core.shutdown()
