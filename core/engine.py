"""Ties the pipeline together: capture -> VAD -> ASR -> translate -> events.

Two sides run at once:
  them: loopback audio (the other person)  -> my language
  me:   microphone (me)                    -> the partner's language
"""
import collections
import itertools
import logging
import queue
import threading
import time
import wave

import numpy as np

from .asr import SenseVoiceASR, WhisperASR
from .audio import SAMPLE_RATE, Capture
import datetime

from .translate import Translator, parse_glossary
from .vad import Segmenter

log = logging.getLogger("me-translate.engine")

SIDES = {"them": "loopback", "me": "mic"}


class Engine:
    def __init__(self, cfg, publish, models_dir, transcripts_dir=None):
        self.cfg = cfg
        self.transcripts_dir = transcripts_dir
        self._transcript = None  # file of the current session, made on the first line
        self._audio_dir = None   # asr.save_audio: folder of this session's mic sentences
        self.publish = publish  # publish(dict) -> sent to every browser
        self.models_dir = models_dir
        self.state = "stopped"
        self._asr = {}  # engine name -> loaded model (kept between runs)
        self._translator = None
        self._captures = []
        self._segmenters = {}
        self._asr_q = queue.Queue()
        self._tl_q = queue.Queue()
        self._ids = itertools.count(1)
        self._context = collections.deque(maxlen=12)
        self._last_partner_lang = None
        self._lock = threading.Lock()
        self._workers_started = False
        # newest in-progress audio per side (older ones are dropped) and a counter that
        # moves on every finished sentence, so a late partial never overwrites a final
        self._partial = {}
        self._gen = collections.Counter()
        # newest partial text per side waiting to be translated while the person still talks
        self._tl_partial = {}

    # ---- lifecycle -------------------------------------------------------
    def start(self):
        with self._lock:
            if self.state != "stopped":
                return
            self._set_state("loading")
            self._transcript = None
            self._audio_dir = None
        threading.Thread(target=self._start, name="engine-start", daemon=True).start()

    def stop(self):
        with self._lock:
            caps, self._captures = self._captures, []
        for c in caps:
            c.stop()
        self._segmenters = {}
        self._set_state("stopped")

    def _set_state(self, state, detail=""):
        self.state = state
        self.publish({"type": "state", "state": state, "detail": detail})

    def _status(self, text):
        log.info(text)
        self.publish({"type": "status", "text": text})

    def _start(self):
        try:
            cfg = self.cfg
            llm = cfg["llm"]
            self._status(f"Kiểm tra LLM {llm['model']} tại {llm['api_base']}…")
            tr = Translator(llm["api_base"], llm["model"], llm.get("api_key"),
                            llm.get("timeout", 30), llm.get("disable_thinking", True),
                            llm.get("keep_alive"))
            tr.check()
            self._status(f"Đang nạp {llm['model']} vào bộ nhớ (lần đầu có thể mất ~1 phút)…")
            tr.warmup()
            self._translator = tr

            for side in SIDES:
                if cfg[side]["enabled"]:
                    self._load_asr(cfg[side]["asr"])

            if not self._workers_started:
                threading.Thread(target=self._asr_worker, name="asr", daemon=True).start()
                threading.Thread(target=self._tl_worker, name="translate", daemon=True).start()
                self._workers_started = True

            vad = cfg["vad"]
            caps = []
            for side, kind in SIDES.items():
                if not cfg[side]["enabled"]:
                    continue
                live = self.cfg["asr"].get("partials", True)
                seg = Segmenter(lambda audio, s=side: self._on_segment(s, audio),
                                threshold=vad["threshold"], min_silence=vad["min_silence"],
                                min_speech=vad["min_speech"], max_speech=vad["max_speech"],
                                on_partial=(lambda audio, s=side: self._on_partial(s, audio))
                                if live else None,
                                partial_every=vad.get("partial_every", 0.7))
                cap = Capture(kind, cfg[side]["device"], seg.feed)
                try:
                    cap.start()
                except Exception as e:
                    # e.g. the Bluetooth headset is off: keep the other side running
                    log.exception("capture %s failed", side)
                    cap.stop()
                    self._status(f"Không mở được {'loa' if kind == 'loopback' else 'mic'}: {e}")
                    continue
                self._segmenters[side] = seg
                caps.append(cap)
                self._status(f"Đang nghe {'loa' if kind == 'loopback' else 'mic'}: {cap.device_name}")
            if not caps:
                raise RuntimeError("Không có nguồn âm thanh nào mở được (loa/mic)")
            with self._lock:
                self._captures = caps
            self._set_state("running")
        except Exception as e:
            log.exception("start failed")
            self.stop()
            self._set_state("stopped", f"Lỗi: {e}")

    def _load_asr(self, name):
        if name in self._asr:
            return
        a = self.cfg["asr"]
        if name == "sensevoice":
            self._status("Đang nạp SenseVoice (lần đầu sẽ tải ~900 MB)…")
            self._asr[name] = SenseVoiceASR(a["sensevoice_model"], a["device"])
        elif name == "whisper":
            dev = a.get("whisper_device", a["device"])
            root = str(self.models_dir / "whisper")
            self._status(f"Đang nạp Whisper {a['whisper_model']} trên {dev} (lần đầu sẽ tải model)…")
            try:
                self._asr[name] = WhisperASR(a["whisper_model"], dev, a["whisper_compute_type"], root)
            except Exception as e:
                if dev == "cpu":
                    raise
                log.exception("Whisper on %s failed", dev)
                self._status(f"Whisper không chạy được trên {dev} ({e}), dùng small trên CPU…")
                self._asr[name] = WhisperASR("small", "cpu", "int8", root)
        else:
            raise ValueError(f"ASR không hỗ trợ: {name}")

    # ---- languages -------------------------------------------------------
    def partner_lang(self):
        p = self.cfg["partner_language"]
        if p == "auto":
            return self._last_partner_lang or self.cfg["fallback_partner_language"]
        return p

    def levels(self):
        return {s: round(seg.level, 2) for s, seg in self._segmenters.items()}

    # ---- pipeline --------------------------------------------------------
    def _on_segment(self, side, audio):
        self._gen[side] += 1
        self._partial.pop(side, None)
        self._asr_q.put((side, audio, time.time()))

    def _on_partial(self, side, audio):
        self._partial[side] = (self._gen[side], audio)

    def _langs(self, side, detected, remember=True):
        if side == "me":
            return self.cfg["my_language"], self.partner_lang()
        hint = self._hint(side)
        src = detected or (hint if hint != "auto" else None)
        if remember and src and src != self.cfg["my_language"]:
            self._last_partner_lang = "zh" if src == "yue" else src
        return src, self.cfg["my_language"]

    def _hint(self, side):
        if side == "me":
            return self.cfg["my_language"]
        p = self.cfg["partner_language"]
        return p if p != "auto" else "auto"

    def _run_partials(self):
        # only when no finished sentence is waiting: finals always go first
        for side in ("me", "them"):
            item = self._partial.pop(side, None)
            if not item or self.state != "running":
                continue
            gen, audio = item
            try:
                text, lang = self._asr[self.cfg[side]["asr"]].transcribe(audio, self._hint(side))
            except Exception:
                log.exception("partial ASR failed")
                continue
            if gen == self._gen[side] and text:
                self.publish({"type": "partial", "side": side, "text": text})
                if self.cfg["llm"].get("translate_partials", True) and len(text) >= 4:
                    src, dst = self._langs(side, lang, remember=False)
                    if src != dst:
                        self._tl_partial[side] = (gen, text, src, dst)

    def _asr_worker(self):
        while True:
            try:
                side, audio, t_end = self._asr_q.get(timeout=0.05)
            except queue.Empty:
                self._run_partials()
                continue
            if self.state != "running":
                continue
            try:
                engine = self._asr[self.cfg[side]["asr"]]
                hint = self._hint(side)
                t0 = time.time()
                text, lang = engine.transcribe(audio, hint)
                asr_ms = int((time.time() - t0) * 1000)
                if side == "me" and self.cfg["asr"].get("save_audio"):
                    self._save_audio(audio, text)
                if not text:
                    continue
                src, dst = self._langs(side, lang)
                seg_id = next(self._ids)
                self.publish({"type": "segment", "id": seg_id, "side": side, "text": text,
                              "src": src, "dst": dst, "asr_ms": asr_ms,
                              "dur": round(len(audio) / SAMPLE_RATE, 1),
                              "backlog": self._asr_q.qsize()})
                self._tl_q.put((seg_id, side, text, src, dst))
            except Exception as e:
                log.exception("ASR failed")
                self._status(f"Lỗi nhận giọng: {e}")

    def _translate_partials(self):
        """Translate what is being said right now, so the meaning shows up before the
        sentence ends. Dropped the moment a finished sentence is waiting."""
        for side in ("them", "me"):
            item = self._tl_partial.pop(side, None)
            if not item or self.state != "running":
                continue
            gen, text, src, dst = item
            stale = lambda: gen != self._gen[side] or not self._tl_q.empty()
            if stale():
                continue
            try:
                n = self.cfg["llm"].get("context_lines", 6)
                self._translator.translate(
                    text, src, dst, list(self._context)[-n:] if n else [],
                    on_delta=lambda t: stale() or self.publish(
                        {"type": "partial_tl", "side": side, "text": t}),
                    glossary=parse_glossary(self.cfg.get("glossary", "")),
                    should_stop=stale)
            except Exception:
                log.exception("partial translate failed")

    def _tl_worker(self):
        while True:
            try:
                seg_id, side, text, src, dst = self._tl_q.get(timeout=0.05)
            except queue.Empty:
                self._translate_partials()
                continue
            who = "Tôi" if side == "me" else "Đối phương"
            if src == dst:
                self.publish({"type": "translation", "id": seg_id, "text": text, "tl_ms": 0})
                self._context.append(f"{who}: {text}")
                self._write_transcript(who, src, dst, text, "")
                continue
            out = ""
            try:
                t0 = time.time()
                n = self.cfg["llm"].get("context_lines", 6)
                ctx = list(self._context)[-n:] if n else []
                out = self._translator.translate(
                    text, src, dst, ctx,
                    on_delta=lambda t: self.publish(
                        {"type": "translation_delta", "id": seg_id, "text": t}),
                    glossary=parse_glossary(self.cfg.get("glossary", "")))
                self.publish({"type": "translation", "id": seg_id, "text": out,
                              "tl_ms": int((time.time() - t0) * 1000)})
            except Exception as e:
                log.exception("translate failed")
                self.publish({"type": "translation", "id": seg_id, "text": "",
                              "error": str(e), "tl_ms": 0})
            self._context.append(f"{who}: {text}")
            self._write_transcript(who, src, dst, text, out)

    def _save_audio(self, audio, text):
        """Keep what Whisper heard from the mic, to find out why a sentence came out
        wrong: transcripts/audio/<session>/NNN.wav + NNN.txt (text and loudness)."""
        if not self.transcripts_dir:
            return
        try:
            if self._audio_dir is None:
                now = datetime.datetime.now()
                self._audio_dir = self.transcripts_dir / "audio" / f"{now:%Y-%m-%d_%H%M%S}"
                self._audio_dir.mkdir(parents=True, exist_ok=True)
                self._audio_n = 0
            self._audio_n += 1
            base = self._audio_dir / f"{self._audio_n:03d}"
            pcm = (np.clip(audio, -1, 1) * 32767).astype("<i2")
            with wave.open(str(base.with_suffix(".wav")), "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(SAMPLE_RATE)
                w.writeframes(pcm.tobytes())
            rms = float(np.sqrt(np.mean(np.square(audio)))) if len(audio) else 0.0
            peak = float(np.max(np.abs(audio))) if len(audio) else 0.0
            base.with_suffix(".txt").write_text(
                f"{text or '(bỏ: im lặng/tiếng ồn hoặc câu bịa)'}\n"
                f"dur={len(audio) / SAMPLE_RATE:.2f}s rms={rms:.4f} peak={peak:.3f}\n",
                encoding="utf-8")
        except Exception:
            log.exception("save audio failed")

    def _write_transcript(self, who, src, dst, text, out):
        if not self.transcripts_dir or not self.cfg.get("save_transcripts", True):
            return
        try:
            now = datetime.datetime.now()
            if self._transcript is None:
                self.transcripts_dir.mkdir(parents=True, exist_ok=True)
                self._transcript = self.transcripts_dir / f"{now:%Y-%m-%d_%H%M%S}.md"
                self._transcript.write_text(f"# Cuộc gọi {now:%d/%m/%Y %H:%M}\n\n", encoding="utf-8")
                self.publish({"type": "transcript", "path": str(self._transcript)})
            body = f"**[{now:%H:%M:%S}] {who}** ({(src or '?').upper()}→{(dst or '?').upper()})  \n"
            body += f"{out}  \n> {text}\n\n" if out and out != text else f"{text}\n\n"
            with self._transcript.open("a", encoding="utf-8") as f:
                f.write(body)
        except Exception:
            log.exception("transcript write failed")
