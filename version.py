"""
Application version and GitHub repository metadata for SnapMark.
Bump APP_VERSION before pushing a new update or GitHub Release.
"""

from __future__ import annotations

APP_NAME = "SnapMark"
APP_VERSION = "1.3.0"

GITHUB_OWNER = "Habeeb86"
GITHUB_REPO = "snapmark"
GITHUB_REPO_URL = f"https://github.com/{GITHUB_OWNER}/{GITHUB_REPO}"
GITHUB_API_LATEST_RELEASE = (
    f"https://api.github.com/repos/{GITHUB_OWNER}/{GITHUB_REPO}/releases/latest"
)
GITHUB_RAW_VERSION_URL = (
    f"https://raw.githubusercontent.com/{GITHUB_OWNER}/{GITHUB_REPO}/main/version.py"
)
GITHUB_MAIN_ZIP_URL = (
    f"https://github.com/{GITHUB_OWNER}/{GITHUB_REPO}/archive/refs/heads/main.zip"
)
