"""
Lightweight multilingual text translator for SnapMark (zero extra dependencies).

Auto-detects the source language and translates extracted OCR text (or any user
text) into the chosen target language on a background QThread.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any

from PyQt6.QtCore import QThread, pyqtSignal

from version import APP_NAME, APP_VERSION

DEFAULT_TARGET_LANGUAGE = "th"

TARGET_LANGUAGES: list[tuple[str, str]] = [
    ("th", "Thai (ไทย)"),
    ("en", "English"),
    ("ja", "Japanese (日本語)"),
    ("zh-CN", "Chinese Simplified (简体中文)"),
    ("zh-TW", "Chinese Traditional (繁體中文)"),
    ("ko", "Korean (한국어)"),
    ("vi", "Vietnamese (Tiếng Việt)"),
    ("id", "Indonesian (Bahasa Indonesia)"),
    ("ms", "Malay (Bahasa Melayu)"),
    ("lo", "Lao (ລາວ)"),
    ("km", "Khmer (ខ្មែរ)"),
    ("my", "Burmese (မြန်မာ)"),
    ("fr", "French (Français)"),
    ("de", "German (Deutsch)"),
    ("es", "Spanish (Español)"),
    ("pt", "Portuguese (Português)"),
    ("ru", "Russian (Русский)"),
    ("ar", "Arabic (العربية)"),
    ("hi", "Hindi (हिन्दी)"),
]

TRANSLATE_ENDPOINT = "https://translate.googleapis.com/translate_a/single"
MAX_CHUNK_CHARS = 3800


@dataclass
class TranslateResult:
    translated_text: str
    source_lang: str
    target_lang: str


def split_text_chunks(text: str, max_chars: int = MAX_CHUNK_CHARS) -> list[str]:
    """Split long text on newline boundaries into chunks under `max_chars`."""
    if len(text) <= max_chars:
        return [text]

    chunks: list[str] = []
    current_lines: list[str] = []
    current_len = 0

    for line in text.splitlines(keepends=True):
        if len(line) > max_chars:
            if current_lines:
                chunks.append("".join(current_lines))
                current_lines = []
                current_len = 0
            for i in range(0, len(line), max_chars):
                chunks.append(line[i : i + max_chars])
            continue

        if current_len + len(line) > max_chars and current_lines:
            chunks.append("".join(current_lines))
            current_lines = [line]
            current_len = len(line)
        else:
            current_lines.append(line)
            current_len += len(line)

    if current_lines:
        chunks.append("".join(current_lines))
    return chunks


def _translate_chunk(
    chunk: str,
    target_lang: str,
    source_lang: str = "auto",
    timeout: float = 12.0,
) -> tuple[str, str]:
    params = urllib.parse.urlencode(
        {
            "client": "gtx",
            "sl": source_lang,
            "tl": target_lang,
            "dt": "t",
            "q": chunk,
        }
    )
    url = f"{TRANSLATE_ENDPOINT}?{params}"
    req = urllib.request.Request(
        url,
        headers={"User-Agent": f"{APP_NAME}/{APP_VERSION}"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Network error during translation: {exc}") from exc
    except Exception as exc:
        raise RuntimeError(f"Translation failed: {exc}") from exc

    segments = payload[0] if isinstance(payload, list) and len(payload) > 0 else []
    translated = "".join(
        str(seg[0]) for seg in (segments or []) if isinstance(seg, list) and seg and seg[0]
    )
    detected = (
        str(payload[2])
        if isinstance(payload, list) and len(payload) > 2 and payload[2]
        else source_lang
    )
    return translated, detected


def translate_text(
    text: str,
    target_lang: str = DEFAULT_TARGET_LANGUAGE,
    source_lang: str = "auto",
    timeout: float = 12.0,
) -> TranslateResult:
    """Translate `text` into `target_lang`, preserving line breaks cleanly."""
    if not text or not text.strip():
        return TranslateResult(translated_text="", source_lang=source_lang, target_lang=target_lang)

    chunks = split_text_chunks(text)
    out_parts: list[str] = []
    detected_lang = source_lang

    for idx, chunk in enumerate(chunks):
        part, det = _translate_chunk(
            chunk, target_lang=target_lang, source_lang=source_lang, timeout=timeout
        )
        out_parts.append(part)
        if idx == 0 and det:
            detected_lang = det

    return TranslateResult(
        translated_text="".join(out_parts),
        source_lang=detected_lang,
        target_lang=target_lang,
    )


class TranslateWorker(QThread):
    """Background QThread worker for non-blocking text translation."""

    finishedOk = pyqtSignal(object)  # TranslateResult
    failed = pyqtSignal(str)

    def __init__(
        self,
        text: str,
        target_lang: str = DEFAULT_TARGET_LANGUAGE,
        source_lang: str = "auto",
        parent: Any = None,
    ) -> None:
        super().__init__(parent)
        self._text = text
        self._target_lang = target_lang
        self._source_lang = source_lang

    def run(self) -> None:
        try:
            res = translate_text(self._text, self._target_lang, self._source_lang)
            self.finishedOk.emit(res)
        except Exception as exc:
            self.failed.emit(str(exc))
