import asyncio
import json
import os

import aiohttp
import pytest

from terminal_ajani.core import Core
from terminal_ajani.devices import DeviceStore
from terminal_ajani.mobile_server import MobileServer
from terminal_ajani.securechannel import (
    CryptoError, Session, b64d, b64e, decode_qr, open_rendezvous, rendezvous_topic, seal_rendezvous,
)


def test_device_store_pairing(tmp_path):
    store = DeviceStore(tmp_path / "d.json")
    assert store.pending("yok") is None
    p = store.new_pairing(1)
    assert len(p.key) == 32 and store.pending(p.pid) is p
    dev = store.complete_pairing(p.pid, "Pixel")
    assert dev.name == "Pixel" and dev.key == p.key
    assert store.pending(p.pid) is None and store.complete_pairing(p.pid, "x") is None  # tek kullanımlık
    again = DeviceStore(tmp_path / "d.json")  # diske yazıldı
    assert again.get(dev.id).key == p.key
    assert store.revoke(dev.id) and store.get(dev.id) is None


def test_pairing_attempt_limit_and_old_records(tmp_path):
    store = DeviceStore(tmp_path / "d.json")
    p = store.new_pairing(1)
    for _ in range(5):
        store.pairing_failed(p.pid)
    assert store.pending(p.pid) is None
    (tmp_path / "old.json").write_text(json.dumps({"devices": [
        {"id": "a", "name": "eski", "token_sha256": "x", "created": 1}]}))
    assert DeviceStore(tmp_path / "old.json").list() == []  # Tailscale dönemi kaydı: yeniden eşleştirilmeli


def test_session_crypto():
    key, cn, sn = os.urandom(32), os.urandom(16), os.urandom(16)
    srv, cli = Session(key, cn, sn, is_server=True), Session(key, cn, sn, is_server=False)
    f1 = cli.seal({"a": 1})
    assert srv.open(f1) == {"a": 1}
    with pytest.raises(CryptoError):
        srv.open(f1)  # tekrar oynatma reddedilir
    assert cli.open(srv.seal({"b": "ğ"})) == {"b": "ğ"}
    wrong = Session(os.urandom(32), cn, sn, is_server=False)
    with pytest.raises(CryptoError):
        Session(key, cn, sn, is_server=True).open(wrong.seal({"x": 1}))
    tampered = bytearray(b64d(cli.seal({"c": 3})))
    tampered[-1] ^= 1
    with pytest.raises(CryptoError):
        srv.open(b64e(bytes(tampered)))
    box = seal_rendezvous(key, {"tunnel": "https://x.trycloudflare.com"})
    assert open_rendezvous(key, box)["tunnel"] == "https://x.trycloudflare.com"
    assert "trycloudflare" not in box and rendezvous_topic(key) != rendezvous_topic(os.urandom(32))


class Phone:
    """Test için telefon tarafı protokol istemcisi (uygulamadaki store.tsx ile aynı adımlar)."""

    def __init__(self, ws, key):
        self.ws, self.key, self.session = ws, key, None

    @classmethod
    async def connect(cls, http, ms, *, key, dev=None, pid=None, name="Telefon"):
        ws = await http.ws_connect(f"http://127.0.0.1:{ms.port}/api/ws")
        phone = cls(ws, key)
        cn = os.urandom(16)
        await ws.send_str(json.dumps({"t": "hello", "v": 1, "dev": dev, "pid": pid, "cn": b64e(cn)}))
        ch = json.loads((await ws.receive(timeout=5)).data)
        if ch.get("t") != "challenge":
            await ws.close()
            return ch
        phone.session = Session(key, cn, b64d(ch["sn"]), is_server=False)
        await phone.send({"t": "pair", "name": name} if pid else {"t": "auth"})
        return phone

    async def send(self, obj):
        await self.ws.send_str(self.session.seal(obj))

    async def recv(self, kind, timeout=5):
        while True:
            msg = await asyncio.wait_for(self.ws.receive(), timeout)
            if msg.type != aiohttp.WSMsgType.TEXT:
                raise ConnectionError("kapandı")
            data = self.session.open(msg.data)
            if data["type"] == kind:
                return data


@pytest.fixture
async def mobile(config, monkeypatch):
    config.data["mobile"].update(port=0, lan=False, internet=False, rendezvous_url="http://127.0.0.1:9")
    config.data["terminal"]["default_shell"] = "bash"
    core = Core(config)
    opened = []
    monkeypatch.setattr(core.launcher, "open_url", lambda url, browser=None: opened.append(url) or "chrome")
    ms = MobileServer(core)
    await ms.start()
    ms.opened = opened
    yield ms
    await ms.stop()
    await core.shutdown()


async def paired(ms, http, name="Telefon"):
    """QR'ı 'okutup' eşleşir; (telefon, cihaz kimliği, anahtar) döndürür."""
    qr = decode_qr(ms.pairing_info()["qr"])
    key = b64d(qr["k"])
    phone = await Phone.connect(http, ms, key=key, pid=qr["p"], name=name)
    hello = await phone.recv("hello")
    return phone, hello["device"]["id"], key


async def test_pairing_via_qr_and_reconnect(mobile):
    async with aiohttp.ClientSession() as http:
        info = mobile.pairing_info()
        qr = decode_qr(info["qr"])
        assert qr["v"] == 1 and len(b64d(qr["k"])) == 32 and qr["r"] == ""  # internet kapalı: ntfy yok
        # Yanlış anahtarla eşleşme denemesi reddedilir
        bad = await Phone.connect(http, mobile, key=os.urandom(32), pid=qr["p"])
        with pytest.raises((ConnectionError, asyncio.TimeoutError, CryptoError)):
            await bad.recv("hello", timeout=3)
        phone = await Phone.connect(http, mobile, key=b64d(qr["k"]), pid=qr["p"], name="Pixel")
        hello = await phone.recv("hello")
        assert hello["device"]["name"] == "Pixel" and "policies" in hello
        dev_id = hello["device"]["id"]
        await phone.ws.close()
        # QR tek kullanımlık
        again = await Phone.connect(http, mobile, key=b64d(qr["k"]), pid=qr["p"])
        assert again == {"t": "error", "code": "pairing_expired"}
        # Kayıtlı cihaz anahtarıyla yeniden bağlanma
        p2 = await Phone.connect(http, mobile, key=b64d(qr["k"]), dev=dev_id)
        assert (await p2.recv("hello"))["device"]["id"] == dev_id
        await p2.ws.close()
        # Anahtarı bilmeyen biri cihaz kimliğini bilse de bağlanamaz
        thief = await Phone.connect(http, mobile, key=os.urandom(32), dev=dev_id)
        with pytest.raises((ConnectionError, asyncio.TimeoutError, CryptoError)):
            await thief.recv("hello", timeout=3)
        unknown = await Phone.connect(http, mobile, key=os.urandom(32), dev="yok")
        assert unknown["code"] == "unknown_device"


async def test_prompt_with_approval_over_ws(mobile):
    async with aiohttp.ClientSession() as http:
        phone, _, _ = await paired(mobile, http)
        await phone.send({"type": "prompt", "id": "p1", "text": "youtube aç"})
        req = (await phone.recv("approval_request"))["request"]
        assert req["category"] == "web.open" and req["channel"] == "mobile" and req["timeout"] > 0
        await phone.send({"type": "approval_response", "id": req["id"], "decision": "once"})
        assert (await phone.recv("approval_closed"))["id"] == req["id"]
        reply = await phone.recv("reply")
        assert reply["id"] == "p1" and reply["text"].startswith("✓")
        assert mobile.opened == ["https://www.youtube.com"]
        await phone.ws.close()


async def test_policy_lock_and_terminal(mobile):
    async with aiohttp.ClientSession() as http:
        phone, _, _ = await paired(mobile, http)
        await phone.send({"type": "set_policy", "category": "hardware.read", "policy": "deny"})
        st = await phone.recv("state")
        assert {p["category"]: p["policy"] for p in st["policies"]}["hardware.read"] == "deny"
        mobile.core.permissions.set_policy("terminal.execute", "allow")  # bilgisayardan verilmiş izin
        await phone.send({"type": "command", "text": "/kilit"})
        assert (await phone.recv("state"))["locked"] is True
        await phone.send({"type": "command", "text": "/kilitac"})
        await phone.send({"type": "terminal_create", "name": "tel"})
        while True:
            ev = (await phone.recv("event"))["event"]
            if ev["type"] == "terminal_created":
                break
        tid = ev["data"]["id"]
        await phone.send({"type": "terminal_command", "terminal_id": tid, "command": "echo telefondan"})
        while True:
            ev = (await phone.recv("event"))["event"]
            if ev["type"] == "terminal_output" and ev["data"]["line"] == "telefondan":
                break
        await phone.send({"type": "hardware", "on": True})
        assert "cpu_pct" in (await phone.recv("hardware"))["data"]
        await phone.ws.close()


async def test_revoke_disconnects(mobile):
    async with aiohttp.ClientSession() as http:
        phone, dev_id, key = await paired(mobile, http)
        mobile.revoke_device(dev_id)
        assert await phone.recv("unauthorized")
        again = await Phone.connect(http, mobile, key=key, dev=dev_id)
        assert again["code"] == "unknown_device"


async def test_tampered_frame_drops_connection(mobile):
    async with aiohttp.ClientSession() as http:
        phone, _, _ = await paired(mobile, http)
        frame = phone.session.seal({"type": "command", "text": "/kilit"})
        await phone.ws.send_str(frame)
        await phone.recv("state")
        await phone.ws.send_str(frame)  # aynı mesajı tekrar gönderme (tekrar oynatma saldırısı)
        msg = await phone.ws.receive(timeout=5)
        assert msg.type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.CLOSING)


async def test_no_static_files_or_plain_api(mobile):
    base = f"http://127.0.0.1:{mobile.port}"
    async with aiohttp.ClientSession() as http:
        async with http.get(f"{base}/") as r:
            assert r.status == 200 and r.headers["X-Content-Type-Options"] == "nosniff"
        for path in ("/api/status", "/api/pair", "/index.html", "/../devices.json"):
            async with http.get(base + path) as r:
                assert r.status in (404, 405)


async def test_pair_code_via_cli_ipc(config):
    from terminal_ajani.runtime import Runtime
    from terminal_ajani.server import IPCClient

    config.data["mobile"].update(port=0, lan=False, internet=False, rendezvous_url="http://127.0.0.1:9")
    config.data["server"]["port"] = 0
    rt = Runtime(config)
    await rt.start()
    try:
        port = rt.server._server.sockets[0].getsockname()[1]
        c = IPCClient("127.0.0.1", port, config.token_path.read_text())
        await c.connect()
        await c.send({"type": "pair_code"})
        msg = await c.recv()
        await c.close()
        qr = decode_qr(msg["data"]["qr"])
        assert rt.mobile.devices.pending(qr["p"]).key == b64d(qr["k"])
    finally:
        await rt.stop()


def _sleeper(tmp_path, url="https://deneme-abc-123.trycloudflare.com"):
    import sys

    fake = tmp_path / "cloudflared"
    fake.write_text(f"#!{sys.executable}\nimport sys, time\n"
                    f"sys.stderr.write('INF |  {url}  |\\n'); sys.stderr.flush()\n"
                    "time.sleep(60)\n")
    fake.chmod(0o755)
    return str(fake)


async def test_rendezvous_published_encrypted(config, aiohttp_ntfy, tmp_path):
    config.data["mobile"].update(port=0, lan=False, internet=True, cloudflared_path=_sleeper(tmp_path),
                                 rendezvous_url=aiohttp_ntfy.url)
    core = Core(config)
    ms = MobileServer(core)
    await ms.start()
    try:
        async with aiohttp.ClientSession() as http:
            _, _, key = await paired(ms, http)
        ms.remote.tunnel_url = "https://ornek.trycloudflare.com"
        ms.remote.republish()
        topic = rendezvous_topic(key)
        for _ in range(100):
            if topic in aiohttp_ntfy.posts:
                break
            await asyncio.sleep(0.1)
        body = aiohttp_ntfy.posts[topic][-1]
        assert "trycloudflare" not in body
        assert open_rendezvous(key, body)["tunnel"] in ("", "https://ornek.trycloudflare.com",
                                                        "https://deneme-abc-123.trycloudflare.com")
    finally:
        await ms.stop()
        await core.shutdown()


@pytest.fixture
async def aiohttp_ntfy():
    from aiohttp import web

    posts: dict[str, list[str]] = {}

    async def post(request):
        posts.setdefault(request.match_info["topic"], []).append(await request.text())
        return web.json_response({"id": "x"})

    app = web.Application()
    app.router.add_post("/{topic}", post)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]

    class Box:
        pass

    box = Box()
    box.url, box.posts = f"http://127.0.0.1:{port}", posts
    yield box
    await runner.cleanup()


async def test_remote_shutdown(mobile):
    called = asyncio.Event()
    mobile.on_shutdown = called.set
    async with aiohttp.ClientSession() as http:
        phone, _, _ = await paired(mobile, http)
        await phone.send({"type": "shutdown"})
        assert (await phone.recv("shutdown"))["by"] == "Telefon"
        await asyncio.wait_for(called.wait(), 3)
    assert any(r["kind"] == "system_shutdown" for r in mobile.core.audit.tail(20))


async def test_daemon_runtime_shutdown_event(config):
    from terminal_ajani.runtime import Runtime

    config.data["mobile"].update(port=0, lan=False, internet=False, rendezvous_url="http://127.0.0.1:9")
    config.data["server"]["port"] = 0
    rt = Runtime(config)
    await rt.start()
    rt.mobile.on_shutdown()
    assert rt.shutdown_requested.is_set()
    await rt.stop()


async def test_tunnel_url_from_cloudflared(config, tmp_path):
    from terminal_ajani.remote import RemoteAccess

    config.data["mobile"].update(internet=True, cloudflared_path=_sleeper(tmp_path), rendezvous_url="http://127.0.0.1:9")
    changes = []
    ra = RemoteAccess(config, 1234, lambda: [], on_change=lambda: changes.append(1))
    await ra.start()
    try:
        for _ in range(100):
            if ra.tunnel_url:
                break
            await asyncio.sleep(0.05)
        assert ra.tunnel_url == "https://deneme-abc-123.trycloudflare.com" and ra.status == "açık" and changes
        assert ra.addresses()["tunnel"] == ra.tunnel_url
    finally:
        await ra.stop()
    assert ra._proc is None


async def test_internet_off_by_default_contacts_nothing(config, aiohttp_ntfy):
    from terminal_ajani.config import DEFAULTS

    assert DEFAULTS["mobile"]["internet"] is False
    config.data["mobile"].update(port=0, lan=False, rendezvous_url=aiohttp_ntfy.url)
    config.data["mobile"].pop("internet", None)
    core = Core(config)
    ms = MobileServer(core)
    await ms.start()
    try:
        async with aiohttp.ClientSession() as http:
            await paired(ms, http)
        ms.remote.republish()
        await asyncio.sleep(0.5)
        assert aiohttp_ntfy.posts == {}
        assert ms.remote._proc is None and ms.remote_status()["rendezvous"] == ""
        assert decode_qr(ms.pairing_info()["qr"])["r"] == ""
    finally:
        await ms.stop()
        await core.shutdown()


async def test_phone_terminal_command_needs_approval(mobile):
    async with aiohttp.ClientSession() as http:
        phone, _, _ = await paired(mobile, http)
        await phone.send({"type": "terminal_create", "name": "t1"})
        while True:
            ev = (await phone.recv("event"))["event"]
            if ev["type"] == "terminal_created":
                break
        tid = ev["data"]["id"]
        await phone.send({"type": "terminal_command", "terminal_id": tid, "command": "echo merhaba-onay"})
        req = (await phone.recv("approval_request"))
        assert "echo merhaba-onay" in str(req)
        rid = req.get("id") or req.get("request", {}).get("id")
        await phone.send({"type": "approval_response", "id": rid, "decision": "deny"})
        for _ in range(50):
            recs = mobile.core.audit.tail(50)
            if any(r["kind"] == "authorization" and not r["allowed"] for r in recs):
                break
            await asyncio.sleep(0.05)
        assert any(r["kind"] == "authorization" and not r["allowed"]
                   and r["request"]["tool"] == "phone_terminal" for r in mobile.core.audit.tail(50))


async def test_phone_cannot_set_allow_policy(mobile):
    async with aiohttp.ClientSession() as http:
        phone, _, _ = await paired(mobile, http)
        await phone.send({"type": "set_policy", "category": "terminal.execute", "policy": "allow"})
        note = await phone.recv("notice")
        assert "bilgisayardan" in note["text"]
        assert mobile.core.permissions.policy_for("terminal.execute") == "ask"
        await phone.send({"type": "set_policy", "category": "terminal.execute", "policy": "deny"})
        for _ in range(50):
            if mobile.core.permissions.policy_for("terminal.execute") == "deny":
                break
            await asyncio.sleep(0.05)
        assert mobile.core.permissions.policy_for("terminal.execute") == "deny"


def test_cloudflared_download_verified(config, monkeypatch):
    import hashlib
    import http.server
    import json as _json
    import threading

    from terminal_ajani import remote

    payload = b"\x7fELF" + b"x" * 1000
    good = hashlib.sha256(payload).hexdigest()
    name = "cloudflared-linux-amd64"
    monkeypatch.setattr(remote, "_asset_name", lambda: name)
    monkeypatch.setattr(remote, "_SCHEMES", ("https://", "http://127.0.0.1:"))
    state = {"digest": "sha256:" + good, "body": ""}

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            port = self.server.server_address[1]
            data = _json.dumps({"tag_name": "2026.1.0", "body": state["body"], "assets": [{
                "name": name, "digest": state["digest"],
                "browser_download_url": f"http://127.0.0.1:{port}/bin"}]}).encode() if self.path == "/rel" else payload
            self.send_response(200)
            self.end_headers()
            self.wfile.write(data)

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    api = f"http://127.0.0.1:{srv.server_address[1]}/rel"
    try:
        path = remote.download_cloudflared(config, api)
        assert open(path, "rb").read() == payload
        state["digest"] = "sha256:" + "0" * 64  # bozuk dosya
        with pytest.raises(RuntimeError, match="tutmadı"):
            remote.download_cloudflared(config, api)
        state["digest"], state["body"] = "", f"SHA256 Checksums:\n{name}: {good}\n"  # sürüm notundan
        assert remote.download_cloudflared(config, api)
        state["body"] = ""  # özet yok -> indirme yok
        with pytest.raises(RuntimeError, match="özeti bulunamadı"):
            remote.download_cloudflared(config, api)
    finally:
        srv.shutdown()
