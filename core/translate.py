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


# Weekday names in the partner's language -> index 0..6 (Monday..Sunday).
# A 4B model often shifts these by a day ("Friday" -> "thứ Năm"), so the source days are
# pinned in the prompt and the Vietnamese output is corrected after translation.
_VI_DAYS = ["thứ Hai", "thứ Ba", "thứ Tư", "thứ Năm", "thứ Sáu", "thứ Bảy", "Chủ nhật"]
_EN_DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
_FR_DAYS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
_DE_DAYS = ["montag", "dienstag", "mittwoch", "donnerstag", "freitag", "samstag", "sonntag"]
_ES_DAYS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
_CJK_NUM = {"一": 0, "二": 1, "三": 2, "四": 3, "五": 4, "六": 5, "日": 6, "天": 6}
_JA_DAYS = {"月": 0, "火": 1, "水": 2, "木": 3, "金": 4, "土": 5, "日": 6}
_KO_DAYS = {"월": 0, "화": 1, "수": 2, "목": 3, "금": 4, "토": 5, "일": 6}


def _word_days(names):
    rx = re.compile(r"\b(" + "|".join(names) + r")\b", re.I)
    return rx, lambda m: names.index(m.group(1).lower())


_SRC_DAY_RX = {
    "en": _word_days(_EN_DAYS),
    "fr": _word_days(_FR_DAYS),
    "de": _word_days(_DE_DAYS),
    "es": _word_days(_ES_DAYS),
    "zh": (re.compile(r"(?:星期|礼拜|禮拜|周|週)([一二三四五六日天])"), lambda m: _CJK_NUM[m.group(1)]),
    "ja": (re.compile(r"([月火水木金土日])曜"), lambda m: _JA_DAYS[m.group(1)]),
    "ko": (re.compile(r"([월화수목금토일])요일"), lambda m: _KO_DAYS[m.group(1)]),
}
_SRC_DAY_RX["yue"] = _SRC_DAY_RX["zh"]
_VI_DAY_RE = re.compile(r"\b(?:thứ (?:hai|ba|tư|năm|sáu|bảy)|chủ nhật)\b", re.I)


def source_weekdays(text, src):
    """Weekdays named in `text`, in order, as indexes 0..6 (Monday..Sunday)."""
    rx = _SRC_DAY_RX.get(src)
    if not rx:
        return []
    pattern, index = rx
    return [index(m) for m in pattern.finditer(text)]


def pin_weekdays(text, src):
    """'before Friday' -> 'before Friday (thứ Sáu)' so the model sees the right day."""
    rx = _SRC_DAY_RX.get(src)
    if not rx:
        return text
    pattern, index = rx
    return pattern.sub(lambda m: f"{m.group(0)} ({_VI_DAYS[index(m)]})", text)


def fix_vi_weekdays(out, days):
    """Rewrite the Vietnamese weekdays in `out` to the ones the speaker actually said.
    Matched in order; done only when the output has no more weekdays than the source,
    so an ordinal like 'lần thứ hai' in an otherwise unrelated sentence is left alone."""
    if not days:
        return out
    found = list(_VI_DAY_RE.finditer(out))
    if not found or len(found) > len(days):
        return out
    pieces, last = [], 0
    for m, d in zip(found, days):
        right = _VI_DAYS[d]
        # keep the model's case on the first letter ("Thứ Sáu" at the start of a sentence)
        first = right[0].upper() if m.group(0)[0].isupper() else right[0].lower()
        right = first + right[1:]
        pieces += [out[last:m.start()], right]
        last = m.end()
    return "".join(pieces) + out[last:]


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
        days = []
        if src == "vi" and dst != "vi":
            text = tag_weekdays(text)
        elif dst == "vi":
            days = source_weekdays(text, src)
            if days:
                text = pin_weekdays(text, src)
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
                on_delta(fix_vi_weekdays(_clean(out), days))
        return fix_vi_weekdays(_clean(out), days)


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
