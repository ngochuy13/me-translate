"""Audio capture on Windows via WASAPI (PyAudioWPatch).

Two kinds of source:
  * "loopback": what the speakers/headphones play = the other side of the call.
  * "mic": the microphone = me.

Each Capture converts its stream to 16 kHz mono float32 and hands fixed-size
frames (512 samples = 32 ms, what Silero VAD expects) to a callback.
"""
import logging
import queue
import threading
from math import gcd

import numpy as np
import pyaudiowpatch as pyaudio
from scipy.signal import resample_poly

log = logging.getLogger("me-translate.audio")

SAMPLE_RATE = 16000
FRAME = 512  # samples per frame at 16 kHz (32 ms)
# Loopback only delivers data while something is playing. When the stream goes
# quiet we feed this many silent frames so a sentence in progress gets closed.
IDLE_FLUSH_FRAMES = 8


def _wasapi(pa):
    return pa.get_host_api_info_by_type(pyaudio.paWASAPI)


def list_devices():
    """Names of loopback (speaker) and input (mic) devices, plus the defaults."""
    pa = pyaudio.PyAudio()
    try:
        api = _wasapi(pa)
        loopbacks, mics = [], []
        for i in range(pa.get_device_count()):
            d = pa.get_device_info_by_index(i)
            if d["hostApi"] != api["index"]:
                continue
            if d.get("isLoopbackDevice"):
                loopbacks.append(d["name"])
            elif d["maxInputChannels"] > 0:
                mics.append(d["name"])
        try:
            default_loopback = pa.get_default_wasapi_loopback()["name"]
        except Exception:
            default_loopback = loopbacks[0] if loopbacks else None
        default_mic = None
        if api["defaultInputDevice"] >= 0:
            default_mic = pa.get_device_info_by_index(api["defaultInputDevice"])["name"]
        return {
            "loopback": loopbacks,
            "mic": mics,
            "default_loopback": default_loopback,
            "default_mic": default_mic,
        }
    finally:
        pa.terminate()


class Capture:
    """Captures one device and calls on_frame(np.ndarray[FRAME]) from a worker thread."""

    def __init__(self, kind, device, on_frame):
        assert kind in ("loopback", "mic")
        self.kind = kind
        self.device = device or "default"
        self.on_frame = on_frame
        self.device_name = None
        self._pa = None
        self._stream = None
        self._q = queue.Queue(maxsize=200)
        self._running = False
        self._thread = None

    def _find_device(self):
        api = _wasapi(self._pa)
        if self.device == "default":
            if self.kind == "loopback":
                return self._pa.get_default_wasapi_loopback()
            return self._pa.get_device_info_by_index(api["defaultInputDevice"])
        for i in range(self._pa.get_device_count()):
            d = self._pa.get_device_info_by_index(i)
            if d["hostApi"] != api["index"] or d["name"] != self.device:
                continue
            if bool(d.get("isLoopbackDevice")) == (self.kind == "loopback"):
                return d
        raise RuntimeError(f"Không tìm thấy thiết bị {self.kind}: {self.device}")

    def start(self):
        self._pa = pyaudio.PyAudio()
        dev = self._find_device()
        self.device_name = dev["name"]
        self._rate = int(dev["defaultSampleRate"])
        self._channels = max(1, int(dev["maxInputChannels"]))
        g = gcd(SAMPLE_RATE, self._rate)
        self._up, self._down = SAMPLE_RATE // g, self._rate // g
        self._running = True
        self._stream = self._pa.open(
            format=pyaudio.paFloat32,
            channels=self._channels,
            rate=self._rate,
            input=True,
            input_device_index=dev["index"],
            frames_per_buffer=int(self._rate * 0.05),
            stream_callback=self._callback,
        )
        self._thread = threading.Thread(target=self._loop, name=f"capture-{self.kind}", daemon=True)
        self._thread.start()
        log.info("%s: %s (%d Hz, %d ch)", self.kind, self.device_name, self._rate, self._channels)

    def _callback(self, data, frame_count, time_info, status):
        try:
            self._q.put_nowait(data)
        except queue.Full:
            pass  # processing fell behind; drop rather than block the audio thread
        return (None, pyaudio.paContinue)

    def _loop(self):
        buf = np.zeros(0, dtype=np.float32)
        silence = np.zeros(FRAME, dtype=np.float32)
        while self._running:
            try:
                data = self._q.get(timeout=0.25)
            except queue.Empty:
                for _ in range(IDLE_FLUSH_FRAMES):
                    self.on_frame(silence)
                continue
            x = np.frombuffer(data, dtype=np.float32)
            if self._channels > 1:
                x = x.reshape(-1, self._channels).mean(axis=1)
            if self._rate != SAMPLE_RATE:
                x = resample_poly(x, self._up, self._down).astype(np.float32)
            buf = np.concatenate([buf, x])
            while len(buf) >= FRAME:
                self.on_frame(buf[:FRAME].copy())
                buf = buf[FRAME:]

    def stop(self):
        self._running = False
        if self._stream is not None:
            try:
                self._stream.stop_stream()
                self._stream.close()
            except Exception:
                pass
            self._stream = None
        if self._thread is not None:
            self._thread.join(timeout=2)
        if self._pa is not None:
            self._pa.terminate()
            self._pa = None
