"""Turn Amazon Transcribe output into timestamped segments, and flag vague moments.

Transcribe JSON gives word-level `items` with start/end times. We group words into
short segments (split on pauses and sentence punctuation) so the agent sees:

    [00:42.1-00:46.8] अब इसमें थोड़ा सा घी डालो
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, asdict

PAUSE_SPLIT_SECONDS = 0.9
MAX_SEGMENT_SECONDS = 9.0


@dataclass
class Segment:
    start: float
    end: float
    text: str
    language: str | None = None

    def label(self) -> str:
        return f"[{fmt_time(self.start)}-{fmt_time(self.end)}] {self.text}"

    def to_dict(self) -> dict:
        return asdict(self)


def fmt_time(seconds: float) -> str:
    m, s = divmod(max(seconds, 0.0), 60)
    return f"{int(m):02d}:{s:04.1f}"


def parse_transcribe_json(data: dict) -> list[Segment]:
    """Group Transcribe word items into segments."""
    results = data.get("results", {})
    items = results.get("items", [])
    segments: list[Segment] = []
    words: list[str] = []
    seg_start = seg_end = None
    lang = None

    def flush():
        nonlocal words, seg_start, seg_end, lang
        if words and seg_start is not None:
            text = " ".join(words)
            text = re.sub(r"\s+([,.?!।])", r"\1", text)
            segments.append(Segment(round(seg_start, 2), round(seg_end, 2), text, lang))
        words, seg_start, seg_end, lang = [], None, None, None

    for item in items:
        alt = (item.get("alternatives") or [{}])[0]
        content = alt.get("content", "")
        if item.get("type") == "punctuation":
            if words:
                words.append(content)
                if content in {".", "?", "!", "।"}:
                    flush()
            continue
        start = float(item.get("start_time", 0))
        end = float(item.get("end_time", start))
        if seg_start is not None and (
            start - seg_end > PAUSE_SPLIT_SECONDS or end - seg_start > MAX_SEGMENT_SECONDS
        ):
            flush()
        if seg_start is None:
            seg_start = start
            lang = item.get("language_code")
        seg_end = end
        words.append(content)
    flush()

    if not segments:  # e.g. a transcript with only the plain text
        text = " ".join(t.get("transcript", "") for t in results.get("transcripts", []))
        if text.strip():
            segments.append(Segment(0.0, 0.0, text.strip()))
    return segments


def transcript_text(segments: list[Segment]) -> str:
    return "\n".join(s.label() for s in segments)


# Phrases where dadi is relying on her eyes/hands rather than a measurement.
# Both Devanagari (what hi-IN Transcribe returns) and romanised Hinglish.
VAGUE_PATTERNS = [
    r"थोड़[ाीे]", r"ज़रा", r"जरा", r"इतना", r"इतनी", r"इतने", r"अंदा[ज़ज]", r"हल्का", r"हल्की",
    r"जब तक", r"जब .{0,30}(जा[एये]|दिख)", r"स्वाद (अनुसार|के हिसाब)",
    r"ऐसे", r"ये वाला", r"एक मुट्ठी", r"मुट्ठी", r"चुटकी", r"देख (के|कर)", r"देखो", r"रंग",
    r"\bthoda\b", r"\bthodi\b", r"\bzara\b", r"\bitna\b", r"\bitni\b", r"\bandaaz", r"\bandaz",
    r"\bjab tak\b", r"\bhalka\b", r"\bswaad\b", r"\btaste\b", r"\baise\b", r"\bmutthi\b",
    r"\bchutki\b", r"\bpinch\b", r"\bhandful\b", r"\bsome\b", r"\ba little\b", r"\bthis much\b",
    r"\buntil\b", r"\bcolou?r\b", r"\bjust like this\b",
]
def _nfc(s: str) -> str:
    # "ड़" can arrive precomposed or as ड + nukta; normalise both sides the same way.
    return unicodedata.normalize("NFC", s)


_VAGUE_RE = re.compile("|".join(_nfc(p) for p in VAGUE_PATTERNS), re.IGNORECASE)


def find_vague(segments: list[Segment]) -> list[dict]:
    out = []
    for s in segments:
        hits = sorted({m.group(0) for m in _VAGUE_RE.finditer(_nfc(s.text))})
        if hits:
            out.append({"start": s.start, "end": s.end, "text": s.text, "cues": hits,
                        "suggested_look_at": round((s.start + s.end) / 2, 1)})
    return out
