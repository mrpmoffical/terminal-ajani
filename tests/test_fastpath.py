import pytest

from terminal_ajani.agents.fastpath import parse
from terminal_ajani.tools.apps import AppLauncher, normalize_url, search_url


@pytest.fixture
def launcher():
    return AppLauncher({"oyun": "C:/Games/game.exe"}, "chrome")


@pytest.mark.parametrize("text,tool,args", [
    ("chrome aç", "open_app", {"name": "chrome"}),
    ("chrome a gir", "open_app", {"name": "chrome"}),
    ("Chrome'u aç", "open_app", {"name": "chrome"}),
    ("google chrome aç", "open_app", {"name": "chrome"}),
    ("spotify'ı başlat", "open_app", {"name": "spotify"}),
    ("not defteri aç", "open_app", {"name": "notepad"}),
    ("görev yöneticisi aç", "open_app", {"name": "taskmgr"}),
    ("oyun aç", "open_app", {"name": "oyun"}),
    ("internete gir", "open_app", {"name": "chrome"}),
    ("youtube aç", "open_url", {"url": "https://www.youtube.com"}),
    ("github.com'a git", "open_url", {"url": "github.com"}),
    ("youtube'da lofi müzik aç", "open_web_search", {"query": "lofi müzik", "engine": "youtube"}),
    ("google'da hava durumu ara", "open_web_search", {"query": "hava durumu", "engine": "google"}),
])
def test_parse(launcher, text, tool, args):
    cmd = parse(text, launcher)
    assert cmd is not None, text
    assert cmd.tool == tool
    assert cmd.args == args


@pytest.mark.parametrize("text", [
    "projeyi derle ve testleri çalıştır",
    "masaüstündeki rapor dosyasını aç",
    "GPU sıcaklığı kaç",
    "aç",
])
def test_no_parse(launcher, text):
    assert parse(text, launcher) is None


def test_urls():
    assert normalize_url("github.com") == "https://github.com"
    assert normalize_url("gmail") == "https://mail.google.com"
    with pytest.raises(ValueError):
        normalize_url("file:///etc/passwd")
    assert search_url("a b", "youtube").endswith("search_query=a+b")
