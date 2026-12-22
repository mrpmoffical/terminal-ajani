"""Yapay zekâ sağlayıcıları.

Ajan döngüsü sağlayıcıdan bağımsızdır; her sağlayıcı üç şey yapar:
  user_message(text)        -> geçmişe eklenecek kullanıcı mesajı
  step(...)                 -> modeli bir kez çağırır, model yanıtını geçmişe ekler, StepResult döndürür
  tool_results(...)         -> araç sonuçlarını geçmişe eklenecek tek mesaja çevirir

Varsayılan sağlayıcı: Google Gemini (google-genai SDK). İsteğe bağlı: Anthropic Claude.
"""

from __future__ import annotations

import asyncio
import base64
import logging
import random
import re
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)


class LLMError(Exception):
    """Kullanıcıya gösterilecek açıklamayla sağlayıcı hatası."""


@dataclass
class ToolCall:
    id: str
    name: str
    args: dict[str, Any]


@dataclass
class StepResult:
    stop: str  # end | tool | refusal | max_tokens
    texts: list[str] = field(default_factory=list)
    tool_calls: list[ToolCall] = field(default_factory=list)
    refusal_reason: str = ""


def _image_b64(path: str | None) -> str | None:
    if path and Path(path).exists():
        return base64.standard_b64encode(Path(path).read_bytes()).decode("ascii")
    return None


# =============================================================================
# Google Gemini
# =============================================================================

# Yapılandırılan model hesapta yoksa sırayla denenecek modeller (hepsi ücretsiz katmanda listeli Flash modelleri)
GEMINI_MODEL_PREFERENCE = [
    "gemini-3.8-flash", "gemini-3.7-flash", "gemini-3.6-flash", "gemini-3.5-flash", "gemini-3-flash-preview",
    "gemini-3.5-flash-lite", "gemini-2.5-flash",
]
RETRYABLE_SERVER_CODES = {500, 502, 503, 504}
GEMINI_REFUSAL = {"SAFETY", "BLOCKLIST", "PROHIBITED_CONTENT", "SPII", "RECITATION", "MODEL_ARMOR", "LANGUAGE"}
EFFORT_TO_LEVEL = {"low": "low", "medium": "medium", "high": "high", "minimal": "minimal"}


class GeminiLLM:
    provider = "gemini"

    def __init__(self, config) -> None:
        from google import genai

        self.config = config
        api_key = config.gemini_api_key
        if not api_key:
            raise LLMError(
                "Gemini API anahtarı yok. https://aistudio.google.com/apikey adresinden ücretsiz anahtar alıp "
                "%APPDATA%\\TerminalAjani\\.env içine GEMINI_API_KEY=... yazın."
            )
        self.client = genai.Client(api_key=api_key)
        self.model = config.get("gemini.model", GEMINI_MODEL_PREFERENCE[0])
        self.max_tokens = int(config.get("gemini.max_output_tokens", 16000))
        self._no_thinking: set[str] = set()   # thinking_level desteklemeyen modeller
        self._model_checked = False
        self._available: set[str] | None = None  # hesapta generateContent destekleyen modeller
        self._cooldown: dict[str, float] = {}    # model -> bu zamana kadar sona al (time.monotonic)
        self.retries = max(0, int(config.get("gemini.retries_per_model", 2)))
        self.retry_base = float(config.get("gemini.retry_base_seconds", 1.5))
        self.cooldown_s = float(config.get("gemini.cooldown_seconds", 120))
        self._sleep = asyncio.sleep  # testlerde değiştirilebilir

    # ---- geçmiş biçimi ---------------------------------------------------
    def user_message(self, text: str):
        from google.genai import types

        return types.Content(role="user", parts=[types.Part(text=text)])

    def tool_results(self, results: list[tuple[ToolCall, Any]]):
        from google.genai import types

        parts = []
        for call, out in results:
            payload = {"error": out.text} if out.is_error else {"output": out.text}
            fr_kwargs: dict[str, Any] = {"name": call.name, "response": payload}
            if not call.id.startswith("local-"):
                fr_kwargs["id"] = call.id
            img = out.image_path and Path(out.image_path).exists()
            if img:
                fr_kwargs["parts"] = [types.FunctionResponsePart(
                    inline_data=types.FunctionResponseBlob(mime_type="image/png",
                                                           data=Path(out.image_path).read_bytes()))]
            parts.append(types.Part(function_response=types.FunctionResponse(**fr_kwargs)))
        return types.Content(role="user", parts=parts)

    def _declarations(self, tool_defs: list[dict[str, Any]]):
        from google.genai import types

        decls = [
            types.FunctionDeclaration(name=t["name"], description=t["description"],
                                      parameters_json_schema=t["input_schema"])
            for t in tool_defs
        ]
        return [types.Tool(function_declarations=decls)] if decls else None

    # ---- çağrı -----------------------------------------------------------
    async def _ensure_model(self) -> None:
        """Yapılandırılan model hesapta yoksa listeden kullanılabilir bir Flash modeline geç."""
        if self._model_checked:
            return
        self._model_checked = True
        try:
            names = set()
            async for m in await self.client.aio.models.list():
                actions = getattr(m, "supported_actions", None) or []
                if not actions or "generateContent" in actions:
                    names.add((m.name or "").removeprefix("models/"))
        except Exception as exc:  # liste alınamazsa yapılandırılan modelle devam
            log.debug("Model listesi alınamadı: %s", exc)
            return
        self._available = names
        if self.model in names:
            return
        for cand in GEMINI_MODEL_PREFERENCE:
            if cand in names:
                log.warning("'%s' bulunamadı; '%s' kullanılıyor.", self.model, cand)
                self.model = cand
                return

    def _model_chain(self) -> list[str]:
        """Denenecek modeller: ayarlı model, sonra yedekler; yakın zamanda hata verenler sona alınır."""
        extra = list(self.config.get("gemini.fallback_models") or []) or GEMINI_MODEL_PREFERENCE
        chain: list[str] = []
        for m in [self.model, *extra]:
            if m and m not in chain and (self._available is None or m in self._available or m == self.model):
                chain.append(m)
        if self._available is None:  # liste alınamadıysa bilinmeyen yedekleri deneme: yalnızca ayarlı model
            chain = [m for m in chain if m == self.model or m in (self.config.get("gemini.fallback_models") or [])]
        now = time.monotonic()
        ready = [m for m in chain if self._cooldown.get(m, 0) <= now]
        cooling = sorted((m for m in chain if self._cooldown.get(m, 0) > now), key=lambda m: self._cooldown[m])
        return ready + cooling

    def _config_for(self, model: str, base: dict[str, Any], effort: str):
        from google.genai import types

        cfg = dict(base)
        if model not in self._no_thinking and effort in EFFORT_TO_LEVEL:
            cfg["thinking_config"] = types.ThinkingConfig(thinking_level=EFFORT_TO_LEVEL[effort])
        return types.GenerateContentConfig(**cfg)

    @staticmethod
    def _retry_after(exc) -> float | None:
        """429 yanıtındaki 'retryDelay: 12s' bilgisini okur."""
        m = re.search(r"retry(?:Delay|_delay)?['\"]?\s*[:=]\s*['\"]?(\d+(?:\.\d+)?)s", str(exc), re.IGNORECASE)
        return float(m.group(1)) if m else None

    async def _generate(self, history: list, base_cfg: dict[str, Any], effort: str):
        """Yeniden deneme + yedek model. Başarılı yanıtı döndürür ya da LLMError fırlatır."""
        from google.genai import errors

        chain = self._model_chain()
        failures: list[str] = []
        quota_only = True
        for model in chain:
            attempt = 0
            while True:
                try:
                    resp = await self.client.aio.models.generate_content(
                        model=model, contents=history, config=self._config_for(model, base_cfg, effort))
                except errors.ClientError as exc:
                    msg = str(exc)
                    if exc.code == 400 and "thinking" in msg.lower() and model not in self._no_thinking:
                        self._no_thinking.add(model)  # eski modeller thinking_level desteklemiyor: onsuz tekrar
                        continue
                    if exc.code in (401, 403) or "API key" in msg:
                        raise LLMError("Gemini API anahtarı geçersiz veya yetkisiz (GEMINI_API_KEY).") from exc
                    if exc.code == 429:
                        wait = self._retry_after(exc)
                        self._cooldown[model] = time.monotonic() + max(self.cooldown_s, wait or 0)
                        failures.append(f"{model}: kota")
                        log.warning("Gemini %s kota/hız sınırı (429); sıradaki model deneniyor.", model)
                        break
                    if exc.code == 404 and model != self.model:
                        failures.append(f"{model}: yok")
                        break
                    if exc.code == 404:
                        raise LLMError(f"Model bulunamadı: {model}. config.yaml > gemini.model ayarını kontrol edin "
                                       "(ajan doctor kullanılabilir modelleri listeler).") from exc
                    if exc.code == 400 and model != self.model and "signature" in msg.lower():
                        # Konuşmanın ortasında başka modele geçiş, önceki modelin düşünce imzalarını kabul etmeyebilir
                        failures.append(f"{model}: geçmiş uyumsuz")
                        break
                    raise LLMError(f"Gemini isteği reddedildi ({exc.code}): {msg[:300]}") from exc
                except errors.ServerError as exc:
                    quota_only = False
                    if exc.code in RETRYABLE_SERVER_CODES and attempt < self.retries:
                        delay = self.retry_base * (2 ** attempt) * (1 + random.random() * 0.3)
                        log.warning("Gemini %s sunucu hatası (%s); %.1f sn sonra yeniden deneniyor.", model, exc.code, delay)
                        attempt += 1
                        await self._sleep(delay)
                        continue
                    self._cooldown[model] = time.monotonic() + self.cooldown_s
                    failures.append(f"{model}: {exc.code}")
                    break
                except errors.APIError as exc:
                    raise LLMError(f"Gemini API hatası ({exc.code}): {str(exc)[:300]}") from exc
                except (OSError, TimeoutError) as exc:
                    raise LLMError("Gemini API'ye bağlanılamadı (internet bağlantısını kontrol edin).") from exc
                except Exception as exc:  # httpx bağlantı hataları vb.
                    if "httpx" in type(exc).__module__:
                        raise LLMError("Gemini API'ye bağlanılamadı (internet bağlantısını kontrol edin).") from exc
                    raise
                if model != self.model:
                    log.warning("Gemini yedek model kullanıldı: %s (%s)", model, ", ".join(failures))
                self._cooldown.pop(model, None)
                return resp
        tried = ", ".join(failures) or "yok"
        if quota_only:
            raise LLMError("Gemini kota/hız sınırına takıldı (ücretsiz katmanda dakikalık/günlük istek sınırı var). "
                           f"Denenen modeller: {tried}. Biraz sonra tekrar deneyin; sınırlar: "
                           "https://aistudio.google.com/rate-limit")
        raise LLMError(f"Gemini sunucuları şu an yanıt vermiyor; her model birkaç kez denendi ({tried}). "
                       "Bu Google tarafında geçici bir yoğunluk; birkaç dakika sonra tekrar deneyin.")

    async def step(self, *, system: str, tool_defs, history: list, effort: str, server_tools=None) -> StepResult:
        from google.genai import types

        await self._ensure_model()
        base_cfg: dict[str, Any] = dict(
            system_instruction=system,
            tools=self._declarations(tool_defs),
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
            max_output_tokens=self.max_tokens,
        )
        resp = await self._generate(history, base_cfg, effort)

        if not resp.candidates:
            reason = getattr(resp.prompt_feedback, "block_reason", None) if resp.prompt_feedback else None
            return StepResult("refusal", refusal_reason=str(reason or "boş yanıt"))
        cand = resp.candidates[0]
        content = cand.content or types.Content(role="model", parts=[])
        if not content.role:
            content.role = "model"
        history.append(content)  # düşünce imzaları (thought_signature) dahil olduğu gibi geri gönderilir

        texts, calls = [], []
        for part in content.parts or []:
            if part.function_call:
                fc = part.function_call
                calls.append(ToolCall(fc.id or f"local-{uuid.uuid4().hex[:8]}", fc.name, dict(fc.args or {})))
            elif part.text and not part.thought and part.text.strip():
                texts.append(part.text)
        finish = cand.finish_reason.name if cand.finish_reason else "STOP"
        if finish in GEMINI_REFUSAL and not calls:
            return StepResult("refusal", texts, refusal_reason=finish)
        if calls:
            return StepResult("max_tokens" if finish == "MAX_TOKENS" else "tool", texts, calls)
        if finish == "MAX_TOKENS":
            return StepResult("max_tokens", texts)
        if finish == "MALFORMED_FUNCTION_CALL":
            texts.append("(model hatalı biçimde araç çağırdı; isteği farklı ifade edin)")
        return StepResult("end", texts)


# =============================================================================
# Anthropic Claude (isteğe bağlı: llm.provider: claude)
# =============================================================================

FALLBACK_BETA = "server-side-fallback-2026-07-01"


class AnthropicLLM:
    provider = "claude"

    def __init__(self, config) -> None:
        import anthropic

        self.config = config
        self.client = anthropic.AsyncAnthropic(max_retries=3)
        self.model = config.get("claude.model", "claude-opus-5-5")
        self.max_tokens = int(config.get("claude.max_tokens", 16000))
        self.fallback = bool(config.get("claude.refusal_fallback", True))

    def user_message(self, text: str):
        return {"role": "user", "content": text}

    def tool_results(self, results):
        blocks = []
        for call, out in results:
            content: list[dict[str, Any]] = [{"type": "text", "text": out.text or "(boş)"}]
            data = _image_b64(out.image_path)
            if data:
                content.append({"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": data}})
            block: dict[str, Any] = {"type": "tool_result", "tool_use_id": call.id, "content": content}
            if out.is_error:
                block["is_error"] = True
            blocks.append(block)
        # Tüm sonuçlar tek kullanıcı mesajında (paralel araç kullanımı için)
        return {"role": "user", "content": blocks}

    async def _create(self, *, system, tools, messages, effort):
        kwargs: dict[str, Any] = dict(
            model=self.model, max_tokens=self.max_tokens, system=system, tools=tools, messages=messages,
            thinking={"type": "adaptive"}, output_config={"effort": effort},
            cache_control={"type": "ephemeral"},
        )
        if self.fallback:
            kwargs["betas"] = [FALLBACK_BETA]
            kwargs["fallbacks"] = "default"
        return await self.client.beta.messages.create(**kwargs)

    async def step(self, *, system: str, tool_defs, history: list, effort: str, server_tools=None) -> StepResult:
        import anthropic

        tools = list(tool_defs) + list(server_tools or [])
        while True:
            try:
                resp = await self._create(system=system, tools=tools, messages=history, effort=effort)
            except anthropic.AuthenticationError as exc:
                raise LLMError("Claude API kimlik bilgisi yok veya geçersiz (ANTHROPIC_API_KEY / ant auth login).") from exc
            except anthropic.RateLimitError as exc:
                raise LLMError("Claude API hız sınırına takıldı; biraz sonra tekrar deneyin.") from exc
            except anthropic.APIConnectionError as exc:
                raise LLMError("Claude API'ye bağlanılamadı.") from exc
            except anthropic.APIStatusError as exc:
                raise LLMError(f"Claude API hatası ({exc.status_code}): {exc.message}") from exc
            history.append({"role": "assistant", "content": resp.content})
            if resp.stop_reason == "pause_turn":  # sunucu aracı (web araması) devam ediyor
                continue
            break
        texts = [b.text for b in resp.content if b.type == "text" and b.text.strip()]
        if resp.stop_reason == "refusal":
            return StepResult("refusal", texts, refusal_reason="refusal")
        calls = [ToolCall(b.id, b.name, b.input if isinstance(b.input, dict) else {})
                 for b in resp.content if b.type == "tool_use"]
        if calls:
            return StepResult("max_tokens" if resp.stop_reason == "max_tokens" else "tool", texts, calls)
        return StepResult("max_tokens" if resp.stop_reason == "max_tokens" else "end", texts)


def make_llm(config):
    provider = (config.get("llm.provider") or "gemini").lower()
    if provider in ("claude", "anthropic"):
        return AnthropicLLM(config)
    if provider == "gemini":
        return GeminiLLM(config)
    raise LLMError(f"Bilinmeyen llm.provider: {provider} (gemini veya claude)")
