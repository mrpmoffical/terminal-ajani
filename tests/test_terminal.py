import asyncio
import shutil
import time

import pytest

from terminal_ajani.events import EventBus
from terminal_ajani.tools.terminal import TerminalManager

pytestmark = pytest.mark.skipif(not shutil.which("bash"), reason="bash gerekli")


@pytest.fixture
async def manager():
    m = TerminalManager(EventBus(), "bash", 4)
    yield m
    m.close_all()


async def test_state_persists(manager, tmp_path):
    s = manager.create("a")
    await s.run(f"cd {tmp_path} && export X=42", 5)
    r = await s.run("pwd; echo $X", 5)
    assert r.output.splitlines() == [str(tmp_path), "42"]
    assert r.exit_code == 0


async def test_exit_code_and_no_trailing_newline(manager):
    s = manager.create()
    assert (await s.run("exit_code_test() { return 3; }; exit_code_test", 5)).exit_code == 3
    r = await s.run("printf abc", 5)
    assert r.output == "abc"


async def test_parallel_sessions(manager):
    a, b = manager.create(), manager.create()
    t = time.monotonic()
    r1, r2 = await asyncio.gather(a.run("sleep 1; echo A", 5), b.run("sleep 1; echo B", 5))
    assert (r1.output, r2.output) == ("A", "B")
    assert time.monotonic() - t < 1.8


async def test_timeout_then_background(manager):
    s = manager.create()
    r = await s.run("echo start; sleep 1.5; echo end", 0.5)
    assert r.timed_out and "start" in r.output
    with pytest.raises(RuntimeError):
        await s.run("echo x", 1)
    await asyncio.sleep(1.5)
    assert s.busy_with is None
    assert "end" in s.tail(5)
    assert (await s.run("echo ok", 2)).output == "ok"


async def test_send_input(manager):
    s = manager.create()
    r = await s.run("read v; echo got:$v", 0.3)
    assert r.timed_out
    s.send_input("merhaba")
    await asyncio.sleep(0.3)
    assert "got:merhaba" in s.tail(3)


async def test_max_sessions(manager):
    for _ in range(4):
        manager.create()
    with pytest.raises(RuntimeError):
        manager.create()


async def test_bash_syntax_error_still_returns(manager):
    s = manager.create()
    r = await s.run("if then fi (", 3)
    assert not r.timed_out and r.exit_code != 0


@pytest.mark.skipif(not shutil.which("pwsh"), reason="pwsh gerekli")
async def test_powershell_session(tmp_path):
    m = TerminalManager(EventBus(), "pwsh", 2)
    try:
        s = m.create()
        await s.run(f"Set-Location '{tmp_path}'; $x = 5", 20)
        r = await s.run('(Get-Location).Path; "x=$x"', 20)
        assert r.output.splitlines()[-2:] == [str(tmp_path), "x=5"] and r.exit_code == 0
        r = await s.run("Get-ChildItem /yok_boyle_bir_yer", 20)
        assert r.exit_code == 1 and "yok_boyle_bir_yer" in r.output
        r = await s.run('throw "boom"', 20)
        assert r.exit_code == 1 and "boom" in r.output
        r = await s.run("Write-Output 'çğşöüı'\n1..2 | ForEach-Object {\n  $_ * 2\n}", 20)
        assert r.output.splitlines() == ["çğşöüı", "2", "4"]
        assert "\x1b" not in s.tail(50)
    finally:
        m.close_all()
