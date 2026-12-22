import asyncio

import pytest

from terminal_ajani.context import Channel, current_channel
from terminal_ajani.core import Core
from terminal_ajani.server import IPCClient, IPCServer
from terminal_ajani.tools.files import PathPolicy


def test_path_policy(tmp_path):
    p = PathPolicy([str(tmp_path)])
    assert p.check(str(tmp_path / "a.txt")) == (tmp_path / "a.txt").resolve()
    with pytest.raises(PermissionError):
        p.check("/etc/passwd")
    with pytest.raises(PermissionError):
        p.check(str(tmp_path / ".." / "x"))
    with pytest.raises(PermissionError):
        p.check(str(tmp_path / ".ssh" / "id_rsa"))


async def test_file_tools_with_approval(config, scripted, tmp_path):
    core = Core(config)
    ap = scripted("once", "once", "deny")
    token = current_channel.set(Channel("test", ap))
    try:
        target = tmp_path / "not.txt"
        assert not (await core.registry.execute("write_text_file", {"path": str(target), "content": "selam"})).is_error
        out = await core.registry.execute("read_text_file", {"path": str(target)})
        assert out.text == "selam"
        out = await core.registry.execute("write_text_file", {"path": str(target), "content": "x", "overwrite": True})
        assert out.is_error and "İZİN VERİLMEDİ" in out.text
        out = await core.registry.execute("read_text_file", {"path": "/etc/hostname"})
        assert out.is_error and "izinli klasörlerin dışında" in out.text
        assert len(ap.seen) == 3  # izin dışı yol onaya bile gelmez
    finally:
        current_channel.reset(token)
        await core.shutdown()


async def test_ipc_roundtrip_with_approval(config, monkeypatch):
    config.data["server"]["port"] = 0
    core = Core(config)
    opened = []
    monkeypatch.setattr(core.launcher, "open_url", lambda url, browser=None: opened.append(url) or "chrome")
    server = IPCServer(core)
    await server.start()
    port = server._server.sockets[0].getsockname()[1]
    try:
        bad = IPCClient("127.0.0.1", port, "yanlis")
        with pytest.raises(ConnectionError):
            await bad.connect()

        client = IPCClient("127.0.0.1", port, config.token_path.read_text())
        await client.connect()
        await client.send({"type": "prompt", "text": "github aç"})
        got_approval = False
        while True:
            msg = await asyncio.wait_for(client.recv(), 5)
            if msg["type"] == "approval_request":
                got_approval = True
                assert msg["request"]["category"] == "web.open"
                await client.send({"type": "approval_response", "id": msg["request"]["id"], "decision": "once"})
            elif msg["type"] == "result":
                break
        assert got_approval and opened == ["https://github.com"]
        assert msg["text"].startswith("✓")
        await client.close()
    finally:
        await server.stop()
        await core.shutdown()
