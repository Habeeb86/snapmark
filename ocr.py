"""
Multi-engine OCR integration for SnapMark (Thai + English built-in + Windows OCR).

Primary engine:
  - RapidOCR (PP-OCRv5 ONNX Runtime) with `LangRec.TH` — reads BOTH Thai and
    English + numbers out of the box with no Windows language pack required.

Secondary / fallback engine:
  - Windows 10/11 built-in WinRT OCR (`Windows.Media.Ocr.OcrEngine`) via
    `scripts/win_ocr.ps1`.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from PyQt6.QtCore import QThread, pyqtSignal
from PyQt6.QtGui import QImage

DEFAULT_OCR_LANGUAGE = "th+en"

_ENGINE_CACHE: dict[str, Any] = {}
_ENGINE_LOCK = threading.Lock()


@dataclass
class OcrResultData:
    text: str
    lines: list[str] = field(default_factory=list)
    language: str = ""
    available_languages: list[dict[str, str]] = field(default_factory=list)


def has_rapidocr() -> bool:
    """Return True if rapidocr and onnxruntime are importable."""
    try:
        import onnxruntime  # noqa: F401
        import rapidocr  # noqa: F401

        return True
    except Exception:
        return False


def _get_rapidocr_engine(mode: str) -> Any:
    """Lazily initialize and cache a RapidOCR ONNX engine for `mode` ('th+en' or 'en')."""
    with _ENGINE_LOCK:
        cached = _ENGINE_CACHE.get(mode)
        if cached is not None:
            return cached

        from rapidocr import EngineType, LangRec, ModelType, OCRVersion, RapidOCR

        lang_rec = LangRec.EN if mode == "en" else LangRec.TH
        engine = RapidOCR(
            params={
                # Screen captures are right-side up; disabling the Chinese 180-deg
                # classifier prevents Thai diacritics from being misclassified as upside-down.
                "Global.use_cls": False,
                "Det.engine_type": EngineType.ONNXRUNTIME,
                "Det.ocr_version": OCRVersion.PPOCRV5,
                "Det.model_type": ModelType.MOBILE,
                "Det.unclip_ratio": 1.8,
                "Rec.engine_type": EngineType.ONNXRUNTIME,
                "Rec.lang_type": lang_rec,
                "Rec.ocr_version": OCRVersion.PPOCRV5,
                "Rec.model_type": ModelType.MOBILE,
            }
        )
        _ENGINE_CACHE[mode] = engine
        return engine


def group_boxes_into_lines(boxes: Any, txts: Any) -> list[str]:
    """
    Sort OCR text boxes top-to-bottom and merge boxes lying on the same horizontal
    baseline left-to-right so multi-column/spaced words stay on one natural line.
    """
    if txts is None:
        return []
    txt_list = [str(t).strip() for t in txts]
    if not txt_list:
        return []

    if boxes is None or len(boxes) != len(txt_list):
        return [t for t in txt_list if t]

    items: list[tuple[float, float, float, str]] = []
    for box, txt in zip(boxes, txt_list):
        if not txt:
            continue
        xs = [float(pt[0]) for pt in box]
        ys = [float(pt[1]) for pt in box]
        x_left = min(xs)
        y_center = (min(ys) + max(ys)) / 2.0
        height = max(1.0, max(ys) - min(ys))
        items.append((y_center, x_left, height, txt))

    if not items:
        return []

    # Sort primarily top-to-bottom, then left-to-right
    items.sort(key=lambda it: (it[0], it[1]))

    grouped: list[list[tuple[float, float, float, str]]] = []
    for item in items:
        y_c, _x, h, _txt = item
        placed = False
        for row in grouped:
            row_y = sum(r[0] for r in row) / len(row)
            row_h = min(h, sum(r[2] for r in row) / len(row))
            if abs(y_c - row_y) <= row_h * 0.6:
                row.append(item)
                placed = True
                break
        if not placed:
            grouped.append([item])

    lines: list[str] = []
    for row in grouped:
        row.sort(key=lambda it: it[1])
        lines.append(" ".join(it[3] for it in row))
    return lines


def _recognize_with_rapidocr(image: QImage, mode: str) -> OcrResultData:
    fd, tmp_name = tempfile.mkstemp(prefix="snapmark_ocr_", suffix=".png")
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        norm = image.convertToFormat(QImage.Format.Format_ARGB32)
        if not norm.save(str(tmp_path), "PNG"):
            raise RuntimeError("Failed to prepare temporary image for OCR.")

        engine = _get_rapidocr_engine(mode)
        res = engine(str(tmp_path))
        lines = group_boxes_into_lines(
            getattr(res, "boxes", None),
            getattr(res, "txts", None),
        )
        label = "Thai + English (PP-OCRv5)" if mode != "en" else "English (PP-OCRv5)"
        return OcrResultData(
            text="\n".join(lines),
            lines=lines,
            language=label,
        )
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


# ---- Windows Built-in WinRT OCR helpers ----


def _ocr_script_path() -> Path:
    return Path(__file__).resolve().parent / "scripts" / "win_ocr.ps1"


def _run_ps_json(args: list[str], timeout: float = 30.0) -> dict[str, Any]:
    if sys.platform != "win32":
        raise RuntimeError("Built-in Windows OCR is only available on Windows 10/11.")

    script = _ocr_script_path()
    if not script.is_file():
        raise RuntimeError(f"OCR helper script missing: {script}")

    creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    cmd = [
        "powershell",
        "-NoProfile",
        "-ExecutionPolicy",
        "Bypass",
        "-File",
        str(script),
        *args,
    ]
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        creationflags=creation_flags,
    )
    stdout = (proc.stdout or "").strip()
    if not stdout:
        err = (proc.stderr or "").strip() or f"PowerShell exited with code {proc.returncode}"
        raise RuntimeError(err)

    data = json.loads(stdout.splitlines()[-1])
    if not data.get("ok"):
        raise RuntimeError(str(data.get("error") or "OCR failed"))
    return data


def list_windows_ocr_languages() -> list[dict[str, str]]:
    """Return available Windows OCR languages as [{'tag': 'en-US', 'name': '...'}]."""
    try:
        data = _run_ps_json(["-ListLanguagesOnly"], timeout=15.0)
        langs = data.get("available_languages")
        if isinstance(langs, list):
            return langs
    except Exception:
        pass
    return []


def list_ocr_languages() -> list[dict[str, str]]:
    """
    Return the full list of OCR modes/languages for the UI dropdown.
    Always puts built-in Thai + English (RapidOCR) first when available.
    """
    entries: list[dict[str, str]] = []
    if has_rapidocr():
        entries.append({"tag": "th+en", "name": "Thai + English (Built-in AI)"})
        entries.append({"tag": "rapid:en", "name": "English Only (Built-in AI)"})

    win_langs = list_windows_ocr_languages()
    if win_langs:
        entries.append({"tag": "win:auto", "name": "Windows OCR (Auto)"})
        for wl in win_langs:
            tag = str(wl.get("tag", ""))
            name = str(wl.get("name", tag))
            if tag:
                entries.append({"tag": f"win:{tag}", "name": f"Windows OCR — {name}"})

    if not entries:
        entries.append({"tag": "th+en", "name": "Thai + English (Built-in AI)"})
    return entries


def _recognize_with_windows_ocr(image: QImage, win_lang_tag: str = "auto") -> OcrResultData:
    fd, tmp_name = tempfile.mkstemp(prefix="snapmark_ocr_", suffix=".png")
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        norm = image.convertToFormat(QImage.Format.Format_ARGB32)
        if not norm.save(str(tmp_path), "PNG"):
            raise RuntimeError("Failed to prepare temporary image for OCR.")

        data = _run_ps_json(
            ["-ImagePath", str(tmp_path), "-LanguageTag", win_lang_tag or "auto"],
            timeout=30.0,
        )
        lines = data.get("lines") or []
        if isinstance(lines, str):
            lines = [lines]
        return OcrResultData(
            text=str(data.get("text") or ""),
            lines=list(lines),
            language=f"Windows OCR ({data.get('language') or win_lang_tag})",
            available_languages=list(data.get("available_languages") or []),
        )
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


def recognize_image_text(
    image: QImage, language_tag: str = DEFAULT_OCR_LANGUAGE
) -> OcrResultData:
    """
    Extract text from a QImage using the requested engine/language:
      - 'th+en' or 'auto' -> RapidOCR Thai+English (falls back to Windows OCR if unavailable)
      - 'rapid:en'        -> RapidOCR English
      - 'win:<tag>'       -> Windows built-in WinRT OCR
    """
    if image.isNull():
        raise RuntimeError("No image loaded to extract text from.")

    tag = (language_tag or DEFAULT_OCR_LANGUAGE).strip()

    if tag.startswith("win:"):
        return _recognize_with_windows_ocr(image, tag[4:] or "auto")

    if tag == "rapid:en":
        if has_rapidocr():
            return _recognize_with_rapidocr(image, "en")
        return _recognize_with_windows_ocr(image, "en-US")

    # Default ('th+en', 'th', 'auto', etc.) -> prefer built-in Thai+English RapidOCR
    if has_rapidocr():
        return _recognize_with_rapidocr(image, "th+en")

    # Fallback to Windows OCR if rapidocr isn't installed
    return _recognize_with_windows_ocr(image, "auto" if tag in ("th+en", "auto") else tag)


class OcrWorker(QThread):
    """Background QThread worker for non-blocking OCR text extraction."""

    finishedOk = pyqtSignal(object)  # OcrResultData
    failed = pyqtSignal(str)

    def __init__(
        self,
        image: QImage,
        language_tag: str = DEFAULT_OCR_LANGUAGE,
        parent: Any = None,
    ) -> None:
        super().__init__(parent)
        self._image = QImage(image)
        self._language_tag = language_tag

    def run(self) -> None:
        try:
            res = recognize_image_text(self._image, self._language_tag)
            self.finishedOk.emit(res)
        except Exception as exc:
            self.failed.emit(str(exc))
