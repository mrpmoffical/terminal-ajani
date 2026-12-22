"""Sesli komutları yazıya çevirme (faster-whisper, yerel; RTX 4070 üzerinde CUDA ile).

Ses dosyaları hiçbir yere gönderilmez; çeviri bilgisayarınızda yapılır.
GPU başarısız olursa otomatik olarak CPU'ya (int8) düşer.
"""

from __future__ import annotations

import asyncio
import logging
import os
import sys
import threading
from pathlib import Path

log = logging.getLogger(__name__)


def _add_nvidia_dll_dirs() -> None:
    """pip ile kurulan nvidia-cublas-cu12 / nvidia-cudnn-cu12 DLL'lerini Windows'ta bulunur yapar."""
    if sys.platform != "win32":
        return
    try:
        import nvidia  # type: ignore
    except ImportError:
        return
    for base in getattr(nvidia, "__path__", []):
        for sub in ("cublas", "cudnn", "cuda_nvrtc", "cuda_runtime"):
            bin_dir = Path(base) / sub / "bin"
            if bin_dir.is_dir():
                os.add_dll_directory(str(bin_dir))
                os.environ["PATH"] = str(bin_dir) + os.pathsep + os.environ.get("PATH", "")


class Transcriber:
    def __init__(self, config) -> None:
        self.model_name = config.get("voice.model", "large-v3-turbo")
        self.device = config.get("voice.device", "cuda")
        self.compute_type = config.get("voice.compute_type", "float16")
        self.language = config.get("voice.language", "tr")
        self._model = None
        self._lock = threading.Lock()
        self.active_device = None

    def _load(self):
        from faster_whisper import WhisperModel

        _add_nvidia_dll_dirs()
        try:
            model = WhisperModel(self.model_name, device=self.device, compute_type=self.compute_type)
            self.active_device = self.device
        except Exception as exc:
            log.warning("Whisper %s üzerinde açılamadı (%s); CPU'ya geçiliyor.", self.device, exc)
            model = WhisperModel(self.model_name, device="cpu", compute_type="int8")
            self.active_device = "cpu"
        return model

    def transcribe_sync(self, path: str) -> str:
        with self._lock:
            if self._model is None:
                self._model = self._load()
            try:
                segments, _info = self._model.transcribe(path, language=self.language, vad_filter=True, beam_size=5)
                return "".join(s.text for s in segments).strip()
            except RuntimeError as exc:
                # Ör. cuDNN/cuBLAS DLL eksik -> CPU ile tekrar dene
                if self.active_device != "cpu":
                    log.warning("GPU çevirisi başarısız (%s); CPU ile tekrar deneniyor.", exc)
                    from faster_whisper import WhisperModel

                    self._model = WhisperModel(self.model_name, device="cpu", compute_type="int8")
                    self.active_device = "cpu"
                    segments, _info = self._model.transcribe(path, language=self.language, vad_filter=True)
                    return "".join(s.text for s in segments).strip()
                raise

    async def transcribe(self, path: str) -> str:
        return await asyncio.to_thread(self.transcribe_sync, path)
