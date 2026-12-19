"""Speech recognition engines.

* SenseVoice (FunASR): fast, auto-detects zh / en / ja / ko / yue. No Vietnamese.
* faster-whisper: slower on CPU, but handles Vietnamese (used for my mic).
"""
import logging
import os
import re
import sys
from pathlib import Path

import numpy as np


def _add_cuda_dlls():
    """faster-whisper (CTranslate2) needs cuBLAS 12 + cuDNN 9, shipped as pip wheels."""
    base = Path(sys.prefix) / "Lib" / "site-packages" / "nvidia"
    for sub in ("cublas", "cudnn"):
        d = base / sub / "bin"
        if d.is_dir():
            os.add_dll_directory(str(d))
            os.environ["PATH"] = str(d) + os.pathsep + os.environ.get("PATH", "")

log = logging.getLogger("me-translate.asr")

_TAG = re.compile(r"<\|([^|]*)\|>")
SENSEVOICE_LANGS = {"zh", "en", "ja", "ko", "yue"}

# Phrases Whisper invents from noise or silence (YouTube outros it was trained on).
# Measured: pure silence and low noise both come back as one of these, with a
# confident score, so the score filters below do not catch them.
_WHISPER_JUNK = (
    "hãy subscribe", "like và subscribe", "subscribe cho kênh", "hãy đăng ký kênh",
    "ghiền mì gõ", "la la school", "để không bỏ lỡ những video", "hẹn gặp lại các bạn",
    "cảm ơn các bạn đã theo dõi", "cảm ơn mọi người đã theo dõi", "cảm ơn bạn đã theo dõi",
    "thanks for watching", "thank you for watching", "subtitles by", "phụ đề",
)


class SenseVoiceASR:
    name = "sensevoice"

    def __init__(self, model="FunAudioLLM/SenseVoiceSmall", device="cpu"):
        from funasr import AutoModel

        hub = "hf" if "/" in model and not model.startswith("iic/") else "ms"
        self._model = AutoModel(model=model, hub=hub, device=device, disable_update=True)
        log.info("SenseVoice loaded: %s (%s)", model, device)

    def transcribe(self, audio: np.ndarray, language: str = "auto"):
        lang_arg = language if language in SENSEVOICE_LANGS else "auto"
        res = self._model.generate(input=audio, cache={}, language=lang_arg, use_itn=True,
                                   batch_size_s=60)
        raw = res[0]["text"] if res else ""
        tags = _TAG.findall(raw)
        lang = next((t for t in tags if t in SENSEVOICE_LANGS), None)
        text = _TAG.sub("", raw).strip()
        return text, lang


class WhisperASR:
    name = "whisper"

    def __init__(self, model="small", device="cpu", compute_type="int8", download_root=None):
        if device == "cuda":
            _add_cuda_dlls()
        from faster_whisper import WhisperModel

        self._model = WhisperModel(model, device=device, compute_type=compute_type,
                                   download_root=download_root)
        log.info("faster-whisper loaded: %s (%s, %s)", model, device, compute_type)

    def transcribe(self, audio: np.ndarray, language: str = "auto"):
        segments, info = self._model.transcribe(
            audio,
            language=None if language in (None, "auto") else language,
            beam_size=1,
            condition_on_previous_text=False,
            without_timestamps=True,
            vad_filter=False,
        )
        parts = [s.text.strip() for s in segments
                 if s.no_speech_prob < 0.6 and s.avg_logprob > -1.0
                 and s.compression_ratio < 2.4]  # higher = the same words looping
        text = " ".join(p for p in parts if p).strip()
        low = text.lower()
        if any(j in low for j in _WHISPER_JUNK):
            return "", info.language
        return text, info.language
