"""
In-app GitHub Auto-Updater for SnapMark.

Checks GitHub Releases (and falls back to `main/version.py`) for newer versions
of `Habeeb86/snapmark`, downloads the update archive with live progress, safely
replaces application files without touching `.venv`, updates pip requirements
if needed, and restarts the application cleanly.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PyQt6.QtCore import Qt, QThread, pyqtSignal
from PyQt6.QtWidgets import (
    QApplication,
    QDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from version import (
    APP_NAME,
    APP_VERSION,
    GITHUB_API_LATEST_RELEASE,
    GITHUB_MAIN_ZIP_URL,
    GITHUB_RAW_VERSION_URL,
    GITHUB_REPO_URL,
)

USER_AGENT = f"{APP_NAME}/{APP_VERSION} (+{GITHUB_REPO_URL})"

# Directories/files that are NEVER overwritten or deleted during an in-place update
PRESERVED_NAMES = {".venv", ".git", "dist", "__pycache__"}


@dataclass
class UpdateInfo:
    current_version: str
    latest_version: str
    has_update: bool
    download_url: str
    release_url: str
    release_notes: str
    source: str  # "release" | "main"


def parse_version(version_str: str) -> tuple[int, ...]:
    """Parse a semantic version string like 'v1.2.3' or '1.2.0' into an integer tuple."""
    cleaned = version_str.strip().lstrip("vV")
    nums = [int(n) for n in re.findall(r"\d+", cleaned)]
    return tuple(nums) if nums else (0,)


def is_newer_version(candidate: str, current: str) -> bool:
    """Return True if `candidate` is strictly newer than `current`."""
    c_parts = list(parse_version(candidate))
    cur_parts = list(parse_version(current))
    max_len = max(len(c_parts), len(cur_parts))
    c_parts.extend([0] * (max_len - len(c_parts)))
    cur_parts.extend([0] * (max_len - len(cur_parts)))
    return tuple(c_parts) > tuple(cur_parts)


def extract_version_from_source(source_text: str) -> str | None:
    """Extract APP_VERSION = '...' from raw version.py text."""
    m = re.search(r'APP_VERSION\s*=\s*["\']([^"\']+)["\']', source_text)
    return m.group(1).strip() if m else None


def _http_get_bytes(url: str, timeout: float = 12.0) -> bytes:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/vnd.github+json",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def check_github_for_update(
    current_version: str = APP_VERSION,
    timeout: float = 12.0,
) -> UpdateInfo:
    """
    Query GitHub for the latest version of SnapMark.
    Checks both GitHub Releases (`/releases/latest`) and `main/version.py`,
    picking whichever reports the newest version.
    """
    best: UpdateInfo | None = None
    last_error: Exception | None = None

    # 1. Check latest GitHub Release
    try:
        raw = _http_get_bytes(GITHUB_API_LATEST_RELEASE, timeout=timeout)
        data: dict[str, Any] = json.loads(raw.decode("utf-8"))
        tag = str(data.get("tag_name", "")).strip()
        if tag:
            rel_ver = tag.lstrip("vV")
            download_url = str(data.get("zipball_url") or GITHUB_MAIN_ZIP_URL)
            # Prefer an explicit SnapMark*.zip release asset if uploaded
            for asset in data.get("assets", []) or []:
                name = str(asset.get("name", ""))
                url = str(asset.get("browser_download_url", ""))
                if name.lower().endswith(".zip") and url:
                    download_url = url
                    break
            best = UpdateInfo(
                current_version=current_version,
                latest_version=rel_ver,
                has_update=is_newer_version(rel_ver, current_version),
                download_url=download_url,
                release_url=str(data.get("html_url") or GITHUB_REPO_URL),
                release_notes=str(data.get("body") or f"Release {tag}"),
                source="release",
            )
    except urllib.error.HTTPError as exc:
        if exc.code != 404:
            last_error = exc
    except Exception as exc:
        last_error = exc

    # 2. Check main/version.py (handles direct commits without a Release tag)
    try:
        raw_py = _http_get_bytes(GITHUB_RAW_VERSION_URL, timeout=timeout).decode("utf-8")
        branch_ver = extract_version_from_source(raw_py)
        if branch_ver:
            if best is None or is_newer_version(branch_ver, best.latest_version):
                best = UpdateInfo(
                    current_version=current_version,
                    latest_version=branch_ver,
                    has_update=is_newer_version(branch_ver, current_version),
                    download_url=GITHUB_MAIN_ZIP_URL,
                    release_url=GITHUB_REPO_URL,
                    release_notes=f"Latest update from GitHub main branch (v{branch_ver}).",
                    source="main",
                )
    except Exception as exc:
        if best is None:
            last_error = exc

    if best is None:
        if last_error is not None:
            raise RuntimeError(f"Could not reach GitHub: {last_error}") from last_error
        raise RuntimeError("Could not determine latest version from GitHub.")

    return best


def find_app_root_in_extracted_dir(extracted_dir: Path) -> Path:
    """Locate the directory containing `main.py` inside an extracted update archive."""
    if (extracted_dir / "main.py").is_file():
        return extracted_dir
    for child in extracted_dir.rglob("main.py"):
        if child.is_file():
            return child.parent
    raise RuntimeError("Downloaded archive does not contain main.py.")


def apply_update_from_zip(zip_path: Path, app_dir: Path) -> list[str]:
    """
    Safely extract `zip_path` and copy updated source files into `app_dir`,
    preserving `.venv`, `.git`, and user settings.
    Returns list of updated relative file paths.
    """
    updated_files: list[str] = []
    with tempfile.TemporaryDirectory(prefix="snapmark_upd_") as tmp_str:
        tmp_dir = Path(tmp_str)
        extract_dir = tmp_dir / "extracted"
        extract_dir.mkdir(parents=True, exist_ok=True)

        with zipfile.ZipFile(zip_path, "r") as zf:
            # Zip-slip path traversal check
            base_resolved = extract_dir.resolve()
            for member in zf.infolist():
                target = (extract_dir / member.filename).resolve()
                if not str(target).startswith(str(base_resolved)):
                    raise RuntimeError(f"Unsafe path in archive: {member.filename}")
            zf.extractall(extract_dir)

        src_root = find_app_root_in_extracted_dir(extract_dir)

        for item in src_root.rglob("*"):
            rel = item.relative_to(src_root)
            if any(part in PRESERVED_NAMES for part in rel.parts):
                continue
            dest = app_dir / rel
            if item.is_dir():
                dest.mkdir(parents=True, exist_ok=True)
            elif item.is_file():
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(item, dest)
                updated_files.append(rel.as_posix())

    return updated_files


class UpdateCheckWorker(QThread):
    """Background worker that checks GitHub for a newer version without freezing UI."""

    finishedOk = pyqtSignal(object)  # UpdateInfo
    failed = pyqtSignal(str)

    def __init__(self, current_version: str = APP_VERSION, parent: Any = None) -> None:
        super().__init__(parent)
        self._current_version = current_version

    def run(self) -> None:
        try:
            info = check_github_for_update(self._current_version)
            self.finishedOk.emit(info)
        except Exception as exc:
            self.failed.emit(str(exc))


class UpdateInstallWorker(QThread):
    """Background worker that downloads the update ZIP, applies it, and syncs requirements."""

    progress = pyqtSignal(int, str)
    finishedOk = pyqtSignal(str)  # new version
    failed = pyqtSignal(str)

    def __init__(self, info: UpdateInfo, app_dir: Path, parent: Any = None) -> None:
        super().__init__(parent)
        self._info = info
        self._app_dir = app_dir

    def run(self) -> None:
        tmp_zip: Path | None = None
        try:
            self.progress.emit(10, f"Downloading v{self._info.latest_version} from GitHub...")
            req = urllib.request.Request(
                self._info.download_url,
                headers={"User-Agent": USER_AGENT},
            )
            fd, tmp_name = tempfile.mkstemp(prefix="snapmark_dl_", suffix=".zip")
            os.close(fd)
            tmp_zip = Path(tmp_name)

            with urllib.request.urlopen(req, timeout=45.0) as resp, open(tmp_zip, "wb") as out:
                total = int(resp.headers.get("Content-Length") or 0)
                downloaded = 0
                while True:
                    chunk = resp.read(32768)
                    if not chunk:
                        break
                    out.write(chunk)
                    downloaded += len(chunk)
                    if total > 0:
                        pct = 10 + int((downloaded / total) * 55)
                        self.progress.emit(min(65, pct), f"Downloading... {downloaded // 1024} KB")

            self.progress.emit(72, "Extracting and updating application files...")
            old_req_file = self._app_dir / "requirements.txt"
            old_req_text = old_req_file.read_text(encoding="utf-8") if old_req_file.exists() else ""

            apply_update_from_zip(tmp_zip, self._app_dir)

            self.progress.emit(80, "Refreshing Windows shortcuts and icon cache...")
            refresh_windows_shortcuts_and_icon_cache(self._app_dir)

            new_req_text = old_req_file.read_text(encoding="utf-8") if old_req_file.exists() else ""
            if new_req_text.strip() != old_req_text.strip():
                self.progress.emit(85, "Updating Python dependencies...")
                py_exe = Path(sys.executable)
                # Prefer python.exe over pythonw.exe for pip subprocess
                if py_exe.name.lower() == "pythonw.exe":
                    cand = py_exe.with_name("python.exe")
                    if cand.exists():
                        py_exe = cand
                creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
                subprocess.run(
                    [
                        str(py_exe),
                        "-m",
                        "pip",
                        "install",
                        "--disable-pip-version-check",
                        "-r",
                        str(old_req_file),
                    ],
                    check=True,
                    capture_output=True,
                    text=True,
                    creationflags=creation_flags,
                )

            self.progress.emit(100, f"Updated to v{self._info.latest_version}!")
            self.finishedOk.emit(self._info.latest_version)
        except Exception as exc:
            self.failed.emit(str(exc))
        finally:
            if tmp_zip is not None and tmp_zip.exists():
                try:
                    tmp_zip.unlink()
                except OSError:
                    pass


def refresh_windows_shortcuts_and_icon_cache(app_dir: Path) -> None:
    """
    Refresh Desktop/Start Menu shortcuts (if present) and notify Windows Explorer
    to flush its icon cache so updated `snapmark.ico` displays immediately.
    """
    if sys.platform != "win32":
        return
    try:
        script = app_dir / "scripts" / "manage_shortcuts.ps1"
        if script.is_file():
            creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    str(script),
                    "-Action",
                    "create",
                    "-AppDir",
                    str(app_dir),
                ],
                check=False,
                capture_output=True,
                timeout=15.0,
                creationflags=creation_flags,
            )
    except Exception:
        pass

    try:
        import ctypes

        SHCNE_ASSOCCHANGED = 0x08000000
        SHCNF_IDLIST = 0x0000
        ctypes.windll.shell32.SHChangeNotify(SHCNE_ASSOCCHANGED, SHCNF_IDLIST, None, None)
    except Exception:
        pass


def relaunch_application(app_dir: Path) -> None:
    """Spawn a fresh instance of SnapMark (waiting for lock release) and quit current process."""
    main_py = app_dir / "main.py"
    subprocess.Popen([sys.executable, str(main_py), "--after-update"], cwd=str(app_dir))
    app = QApplication.instance()
    if app is not None:
        app.quit()


class UpdateDialog(QDialog):
    """Interactive dialog for checking, downloading, and installing GitHub updates."""

    def __init__(
        self,
        app_dir: Path,
        initial_info: UpdateInfo | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"{APP_NAME} — Software Update")
        self.setModal(True)
        self.setFixedWidth(480)

        self._app_dir = app_dir
        self._info: UpdateInfo | None = initial_info
        self._check_worker: UpdateCheckWorker | None = None
        self._install_worker: UpdateInstallWorker | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)

        self.lbl_title = QLabel(f"{APP_NAME} Update")
        self.lbl_title.setStyleSheet("font-size: 16px; font-weight: 700; color: #f8fafc;")
        layout.addWidget(self.lbl_title)

        self.lbl_status = QLabel(f"Current version: v{APP_VERSION}")
        self.lbl_status.setWordWrap(True)
        self.lbl_status.setStyleSheet("color: #cbd5e1; font-size: 13px;")
        layout.addWidget(self.lbl_status)

        self.notes_box = QTextBrowser(self)
        self.notes_box.setOpenExternalLinks(True)
        self.notes_box.setFixedHeight(140)
        self.notes_box.setStyleSheet(
            "background-color: #0f172a; color: #cbd5e1; border: 1px solid #1e293b; "
            "border-radius: 6px; padding: 8px; font-size: 12px;"
        )
        layout.addWidget(self.notes_box)

        self.progress_bar = QProgressBar(self)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setVisible(False)
        self.progress_bar.setStyleSheet(
            "QProgressBar { background-color: #1e293b; border: 1px solid #334155; "
            "border-radius: 5px; text-align: center; color: #f8fafc; height: 20px; }"
            "QProgressBar::chunk { background-color: #0284c7; border-radius: 4px; }"
        )
        layout.addWidget(self.progress_bar)

        repo_lbl = QLabel(
            f'Repository: <a href="{GITHUB_REPO_URL}" style="color:#38bdf8;">{GITHUB_REPO_URL}</a>'
        )
        repo_lbl.setOpenExternalLinks(True)
        repo_lbl.setStyleSheet("color: #64748b; font-size: 11px;")
        layout.addWidget(repo_lbl)

        btn_row = QHBoxLayout()
        self.btn_recheck = QPushButton("Check Again", self)
        self.btn_recheck.clicked.connect(self.start_check)
        btn_row.addWidget(self.btn_recheck)

        btn_row.addStretch(1)

        self.btn_close = QPushButton("Close", self)
        self.btn_close.clicked.connect(self.reject)
        btn_row.addWidget(self.btn_close)

        self.btn_update = QPushButton("Update Now", self)
        self.btn_update.setObjectName("PrimaryButton")
        self.btn_update.setVisible(False)
        self.btn_update.clicked.connect(self.start_install)
        btn_row.addWidget(self.btn_update)

        layout.addLayout(btn_row)

        if self._info is not None:
            self._apply_info(self._info)
        else:
            self.start_check()

    def start_check(self) -> None:
        self.btn_recheck.setEnabled(False)
        self.btn_update.setVisible(False)
        self.progress_bar.setVisible(True)
        self.progress_bar.setRange(0, 0)  # indeterminate spinner
        self.lbl_status.setText("Checking GitHub for updates...")
        self.notes_box.setPlainText(f"Contacting {GITHUB_REPO_URL} ...")

        self._check_worker = UpdateCheckWorker(APP_VERSION, self)
        self._check_worker.finishedOk.connect(self._on_check_ok)
        self._check_worker.failed.connect(self._on_check_failed)
        self._check_worker.start()

    def _on_check_ok(self, info: UpdateInfo) -> None:
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setVisible(False)
        self.btn_recheck.setEnabled(True)
        self._info = info
        self._apply_info(info)

    def _on_check_failed(self, err: str) -> None:
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setVisible(False)
        self.btn_recheck.setEnabled(True)
        self.lbl_status.setText("Failed to check for updates.")
        self.notes_box.setPlainText(f"Error: {err}")

    def _apply_info(self, info: UpdateInfo) -> None:
        if info.has_update:
            self.lbl_title.setText(f"New Update Available: v{info.latest_version}")
            self.lbl_status.setText(
                f"Installed: v{info.current_version}  →  Latest on GitHub: v{info.latest_version}"
            )
            self.notes_box.setPlainText(info.release_notes or "New update is ready to install.")
            self.btn_update.setVisible(True)
            self.btn_update.setEnabled(True)
            self.btn_update.setText(f"Update to v{info.latest_version}")
        else:
            self.lbl_title.setText(f"{APP_NAME} is Up to Date")
            self.lbl_status.setText(
                f"You are running the latest version (v{info.current_version})."
            )
            self.notes_box.setPlainText(
                info.release_notes or f"Latest version on GitHub: v{info.latest_version}"
            )
            self.btn_update.setVisible(False)

    def start_install(self) -> None:
        if self._info is None:
            return
        self.btn_update.setEnabled(False)
        self.btn_recheck.setEnabled(False)
        self.btn_close.setEnabled(False)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(5)
        self.progress_bar.setVisible(True)

        self._install_worker = UpdateInstallWorker(self._info, self._app_dir, self)
        self._install_worker.progress.connect(self._on_install_progress)
        self._install_worker.finishedOk.connect(self._on_install_ok)
        self._install_worker.failed.connect(self._on_install_failed)
        self._install_worker.start()

    def _on_install_progress(self, pct: int, message: str) -> None:
        self.progress_bar.setValue(pct)
        self.lbl_status.setText(message)

    def _on_install_ok(self, new_version: str) -> None:
        self.progress_bar.setValue(100)
        self.lbl_status.setText(f"Successfully updated to v{new_version}! Restarting...")
        reply = QMessageBox.information(
            self,
            "Update Installed",
            f"SnapMark has been updated to v{new_version}.\n\nClick OK to restart now.",
        )
        _ = reply
        relaunch_application(self._app_dir)

    def _on_install_failed(self, err: str) -> None:
        self.btn_update.setEnabled(True)
        self.btn_recheck.setEnabled(True)
        self.btn_close.setEnabled(True)
        self.lbl_status.setText("Update failed.")
        QMessageBox.critical(self, "Update Failed", f"Could not apply update:\n{err}")
