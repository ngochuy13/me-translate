"""Cuts a stream of 32 ms frames into utterances with Silero VAD."""
import collections

import numpy as np
import torch
from silero_vad import load_silero_vad

from .audio import FRAME, SAMPLE_RATE


class Segmenter:
    """feed() frames; on_segment(audio) fires when a sentence ends.

    A sentence ends after `min_silence` seconds of silence, or is cut at
    `max_speech` seconds so long monologues still show up on screen.
    """

    def __init__(self, on_segment, threshold=0.5, min_silence=0.6, min_speech=0.4,
                 max_speech=12.0, pre_roll=0.25, on_partial=None, partial_every=0.7):
        self.on_segment = on_segment
        # on_partial(audio) fires every `partial_every` s while someone is still talking,
        # so the UI can show words before the sentence ends.
        self.on_partial = on_partial
        self.partial_frames = max(1, int(partial_every * SAMPLE_RATE / FRAME))
        self._since_partial = 0
        self.threshold = threshold
        self.min_silence_frames = int(min_silence * SAMPLE_RATE / FRAME)
        self.min_speech_frames = int(min_speech * SAMPLE_RATE / FRAME)
        self.max_frames = int(max_speech * SAMPLE_RATE / FRAME)
        self._model = load_silero_vad()
        self._pre = collections.deque(maxlen=max(1, int(pre_roll * SAMPLE_RATE / FRAME)))
        self._buf = []
        self._speech_frames = 0
        self._silence = 0
        self._speaking = False
        self.level = 0.0  # last speech probability, for the UI meter

    def feed(self, frame):
        with torch.no_grad():
            p = self._model(torch.from_numpy(frame), SAMPLE_RATE).item()
        self.level = p
        if p >= self.threshold:
            if not self._speaking:
                self._speaking = True
                self._buf = list(self._pre)
                self._pre.clear()
            self._buf.append(frame)
            self._speech_frames += 1
            self._silence = 0
            self._since_partial += 1
            if (self.on_partial and self._since_partial >= self.partial_frames
                    and self._speech_frames >= self.min_speech_frames):
                self._since_partial = 0
                self.on_partial(np.concatenate(self._buf))
        elif self._speaking:
            self._buf.append(frame)
            self._silence += 1
            if self._silence >= self.min_silence_frames:
                self._emit()
                return
        else:
            self._pre.append(frame)
            return
        if len(self._buf) >= self.max_frames:
            self._emit()

    def _emit(self):
        speech_frames = self._speech_frames
        # keep ~0.2 s of the trailing silence, drop the rest
        keep_tail = min(self._silence, int(0.2 * SAMPLE_RATE / FRAME))
        frames = self._buf[: len(self._buf) - self._silence + keep_tail]
        self._buf, self._speech_frames, self._silence, self._speaking = [], 0, 0, False
        self._since_partial = 0
        self._model.reset_states()
        if speech_frames >= self.min_speech_frames and frames:
            self.on_segment(np.concatenate(frames))
