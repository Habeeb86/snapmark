"""
Native Windows OCR integration for SnapMark.

Uses Windows 10/11's built-in WinRT OCR engine (`Windows.Media.Ocr.OcrEngine`)
via `scripts/win_ocr.ps1` with zero extra Python package dependencies.
Runs asynchronously on a QThread so the UI stays smooth and responsive.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from PyQt6.QtCore import QThread, pyqtSignal
from PyQt6.QtGui import QImage


@dataclass
class OcrResultData:
    text: str
    lines: list[str] = field(default_factory=list)
    language: str = ""
    available_languages: list[dict[str, str]] = field(default_factory=list)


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

    # Parse last JSON object line in case anything preceded it
    data = json.loads(stdout.splitlines()[-1])
    if not data.get("ok"):
        raise RuntimeError(str(data.get("error") or "OCR failed"))
    return data


def list_ocr_languages() -> list[dict[str, str]]:
    """Return available Windows OCR languages as [{'tag': 'en-US', 'name': '...'}]."""
    try:
        data = _run_ps_json(["-ListLanguagesOnly"], timeout=15.0)
        langs = data.get("available_languages")
        if isinstance(langs, list):
            return langs
    except Exception:
        pass
    return []


def recognize_image_text(image: QImage, language_tag: str = "auto") -> OcrResultData:
    """
    Extract text from a QImage using Windows native WinRT OCR.
    Saves the image temporarily as a crisp PNG, runs OCR, and cleans up.
    """
    if image.isNull():
        raise RuntimeError("No image loaded to extract text from.")

    fd, tmp_name = tempfile.mkstemp(prefix="snapmark_ocr_", suffix=".png")
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        norm = image.convertToFormat(QImage.Format.Format_ARGB32)
        if not norm.save(str(tmp_path), "PNG"):
            raise RuntimeError("Failed to prepare temporary image for OCR.")

        data = _run_ps_json(
            ["-ImagePath", str(tmp_path), "-LanguageTag", language_tag or "auto"],
            timeout=30.0,
        )
        lines = data.get("lines") or []
        if isinstance(lines, str):
            lines = [lines]
        return OcrResultData(
            text=str(data.get("text") or ""),
            lines=list(lines),
            language=str(data.get("language") or ""),
            available_languages=list(data.get("available_languages") or []),
        )
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


class OcrWorker(QThread):
    """Background QThread worker for non-blocking OCR text extraction."""

    finishedOk = pyqtSignal(object)  # OcrResultData
    failed = pyqtSignal(str)

    def __init__(
        self,
        image: QImage,
        language_tag: str = "auto",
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
