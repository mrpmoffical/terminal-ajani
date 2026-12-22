"""LLM'e gitmeden anında çalışan basit komutlar ("chrome aç", "youtube'da lofi aç", "github.com'a git").

Bu yol da araç kaydından geçer: yani onay sistemi aynen uygulanır. Eşleşmeyen her şey
orkestratör ajana gider.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from ..tools.apps import BROWSERS, KNOWN_SITES, SEARCH_ENGINES, AppLauncher

OPEN_VERBS = {"aç", "ac", "başlat", "baslat", "çalıştır", "calistir", "open", "launch", "start", "gir", "git"}
SEARCH_VERBS = {"ara", "search", "bul", "aç", "ac", "oynat", "çal", "cal"}
# Türkçe ekler: "chrome'u", "chrome a", "spotify'ı", "youtube'da"
SUFFIX_TOKENS = {"a", "e", "ı", "i", "u", "ü", "ya", "ye", "yı", "yi", "yu", "yü", "da", "de", "ta", "te",
                 "ı'", "uygulamasını", "programını", "uygulaması", "sitesine", "sitesini", "sayfasını", "adresine"}
DOMAIN_RE = re.compile(r"^(https?://)?([a-z0-9-]+\.)+[a-z]{2,}(/\S*)?$", re.I)


@dataclass
class FastCommand:
    tool: str
    args: dict[str, Any]
    label: str


def _strip_suffix(word: str) -> str:
    word = word.strip().strip(".,!?").lower()
    word = re.split(r"['’]", word, maxsplit=1)[0]
    return word


def _clean_target(tokens: list[str]) -> str:
    while tokens and tokens[-1].lower() in SUFFIX_TOKENS:
        tokens = tokens[:-1]
    if tokens:
        tokens[-1] = _strip_suffix(tokens[-1])
    return " ".join(t.lower() for t in tokens).strip()


def parse(text: str, launcher: AppLauncher) -> FastCommand | None:
    raw = text.strip().rstrip(".!")
    if not raw or len(raw) > 120 or "\n" in raw:
        return None
    tokens = raw.split()
    verb = tokens[-1].lower()

    # "<motor>'da <sorgu> ara/aç"  ör: "youtube'da lofi müzik aç", "google'da hava durumu ara"
    m = re.match(r"^(\S+?)['’]?(da|de|ta|te|dan|den)?\s+(.+)\s+(\S+)$", raw, re.I)
    if m and verb in SEARCH_VERBS and m.group(2):
        engine = _strip_suffix(m.group(1))
        query = m.group(3).strip()
        if engine in SEARCH_ENGINES:
            return FastCommand("open_web_search", {"query": query, "engine": engine}, f"{engine} araması: {query}")
        if engine in BROWSERS:
            return FastCommand("open_web_search", {"query": query, "engine": "google", "browser": engine},
                               f"{engine} ile arama: {query}")

    if verb not in OPEN_VERBS or len(tokens) < 2:
        return None
    target = _clean_target(tokens[:-1])
    if not target:
        return None

    if target in ("internet", "internete", "tarayıcı", "tarayıcıyı", "browser"):
        return FastCommand("open_app", {"name": launcher.default_browser}, f"{launcher.default_browser} açılıyor")
    if target in KNOWN_SITES:
        return FastCommand("open_url", {"url": KNOWN_SITES[target]}, f"{target} açılıyor")
    if DOMAIN_RE.match(target):
        return FastCommand("open_url", {"url": target}, f"{target} açılıyor")
    key = launcher.normalize(target)
    if key in launcher.known_names():
        return FastCommand("open_app", {"name": key}, f"{key} açılıyor")
    return None
