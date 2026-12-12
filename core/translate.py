"""Translation through any OpenAI-compatible endpoint (default: local Ollama)."""
import logging
import re

log = logging.getLogger("me-translate.translate")

LANG_NAMES = {
    "vi": "Vietnamese",
    "en": "English",
    "zh": "Chinese (Simplified)",
    "yue": "Cantonese",
    "ja": "Japanese",
    "ko": "Korean",
    "fr": "French",
    "de": "German",
    "es": "Spanish",
    "th": "Thai",
}
_THINK = re.compile(r"<think>.*?</think>", re.S)


_WEEKDAYS = {"2": "Monday", "hai": "Monday", "3": "Tuesday", "ba": "Tuesday",
             "4": "Wednesday", "tư": "Wednesday", "5": "Thursday", "năm": "Thursday",
             "6": "Friday", "sáu": "Friday", "7": "Saturday", "bảy": "Saturday"}
# "thứ ba" is also the ordinal "third" ("lần thứ ba"), so only tag it as a weekday
# when a time word sits right before or after it.
_BEFORE = {"vào", "hôm", "sáng", "trưa", "chiều", "tối", "đêm", "đến", "tới", "trước", "từ",
           "hẹn", "mỗi", "các", "ngày", "là", "hoặc", "và", "hay"}
_AFTER = {"tuần", "này", "sau", "tới", "trước", "nhé", "nha", "được", "rồi", "hoặc", "và",
          "hay", "lúc", "sáng", "trưa", "chiều", "tối"}
_WEEKDAY_RE = re.compile(r"\bthứ (2|3|4|5|6|7|hai|ba|tư|năm|sáu|bảy)\b", re.I)


def tag_weekdays(text):
    """'thứ 3 tuần sau' -> 'thứ 3 (Tuesday) tuần sau', so small models don't miscount."""
    def repl(m):
        before = text[: m.start()].rstrip()
        after = text[m.end():].lstrip()
        prev_word = before.split()[-1].lower() if before.split() else ""
        next_word = after.split()[0].lower() if after.split() else ""
        is_day = (
            not before or before[-1] in ",.?!" or prev_word in _BEFORE
            or not after or after[0] in ",.?!" or next_word.strip(",.?!") in _AFTER
        )
        if not is_day or prev_word in ("lần", "người", "bước", "điều", "lớp", "hạng", "cái"):
            return m.group(0)
        return f"{m.group(0)} ({_WEEKDAYS[m.group(1).lower()]})"
    return _WEEKDAY_RE.sub(repl, text)


def lang_name(code):
    return LANG_NAMES.get(code, code or "the source language")


class Translator:
    def __init__(self, api_base, model, api_key="ollama", timeout=30, disable_thinking=True,
                 keep_alive=None):
        from openai import OpenAI

        self.model = model
        self.client = OpenAI(base_url=api_base, api_key=api_key or "none", timeout=timeout)
        # Ollama's /v1 turns qwen3 thinking off only with reasoning_effort=none.
        self.extra_body = {"reasoning_effort": "none"} if disable_thinking else {}
        if keep_alive:
            # Ollama unloads an idle model after 5 min; reloading mid-call takes ~1 min
            self.extra_body["keep_alive"] = keep_alive
        self.extra_body = self.extra_body or None

    def check(self):
        """Raise if the endpoint is down or the model is not available."""
        ids = [m.id for m in self.client.models.list().data]
        if ids and self.model not in ids:
            raise RuntimeError(f"Model '{self.model}' chưa có. Đang có: {', '.join(ids[:8])}")

    def warmup(self, timeout=180):
        """Load the model into memory (the first request can take a minute on Ollama)."""
        self.client.with_options(timeout=timeout, max_retries=0).chat.completions.create(
            model=self.model, messages=[{"role": "user", "content": "hi"}], max_tokens=1,
            extra_body=self.extra_body)

    def translate(self, text, src, dst, context=(), on_delta=None, glossary=(), should_stop=None):
        """Translate one utterance. on_delta(text_so_far) is called as tokens stream in.
        If should_stop() turns true mid-stream the request is dropped and None is returned."""
        system = (
            "You are a live interpreter for a voice call. "
            f"Translate the speaker's words from {lang_name(src)} into {lang_name(dst)}. "
            "The input is a speech-recognition transcript and may contain recognition errors: "
            "infer the intended meaning. Use a natural spoken register. "
            "Output only the translation, with no notes, quotes or explanations."
        )
        if src == "vi" and dst != "vi":
            text = tag_weekdays(text)
        if glossary:
            system += ("\n\nGlossary: whenever one side of a pair appears, use the other side "
                       "in the translation, exactly as written:\n")
            system += "\n".join(f"- {a} = {b}" for a, b in glossary)
        if context:
            system += "\n\nRecent conversation, for context only (do not translate it):\n"
            system += "\n".join(context)
        stream = self.client.chat.completions.create(
            model=self.model,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": text}],
            temperature=0,
            # a translation is about as long as its source: cap it so a runaway never stalls
            max_tokens=min(512, 40 + 3 * len(text)),
            extra_body=self.extra_body,
            stream=True,
        )
        out = ""
        for chunk in stream:
            if should_stop and should_stop():
                stream.close()
                return None
            if not chunk.choices:
                continue
            piece = chunk.choices[0].delta.content or ""
            if not piece:
                continue
            out += piece
            if on_delta and "<think>" not in out:
                on_delta(_clean(out))
        return _clean(out)


def _clean(out):
    return _THINK.sub("", out).strip().strip('"“”')


def parse_glossary(text):
    """'Pneumonia = Viêm phổi' per line -> [(a, b)]. Lines without '=' or starting with # are skipped."""
    pairs = []
    for line in (text or "").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        a, b = (x.strip() for x in line.split("=", 1))
        if a and b:
            pairs.append((a, b))
    return pairs
