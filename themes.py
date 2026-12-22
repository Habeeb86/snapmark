"""
Light and Dark theme definitions for SnapMark.
"""

from __future__ import annotations

DARK_STYLESHEET = """
QMainWindow, QDialog, QWidget {
    background-color: #0b1120;
    color: #e2e8f0;
    font-family: "Segoe UI", "Inter", sans-serif;
    font-size: 13px;
}
QFrame#TopBar, QFrame#StyleBar {
    background-color: #111827;
    border-bottom: 1px solid #1e293b;
}
QFrame#ToolRail {
    background-color: #111827;
    border-right: 1px solid #1e293b;
}
QFrame#OcrPanel {
    background-color: #111827;
    border-left: 1px solid #1e293b;
}
QFrame#Divider {
    background-color: #1e293b;
}
QFrame#WelcomeCard {
    background-color: #111827;
    border: 1px solid #1e293b;
    border-radius: 16px;
}
QLabel {
    background: transparent;
    color: #e2e8f0;
}
QLabel#SectionTitle {
    color: #f8fafc;
    font-size: 14px;
    font-weight: 700;
}
QLabel#SubSectionTitle {
    color: #f8fafc;
    font-size: 13px;
    font-weight: 700;
}
QLabel#HeroTitle {
    color: #f8fafc;
    font-size: 24px;
    font-weight: 700;
}
QLabel#DialogTitle {
    color: #f8fafc;
    font-size: 16px;
    font-weight: 700;
}
QLabel#MutedLabel {
    color: #94a3b8;
    font-weight: 600;
}
QLabel#StatusText {
    color: #94a3b8;
    font-size: 11px;
}
QLabel#SubtleHint {
    color: #64748b;
    font-size: 11px;
}
QLabel#BarMetric {
    color: #cbd5e1;
    padding: 0 10px;
}
QLabel#WelcomeSubtitle {
    color: #94a3b8;
    font-size: 13px;
}
QCheckBox {
    color: #cbd5e1;
    background: transparent;
}
QPlainTextEdit#OcrTextEdit, QPlainTextEdit#TranslateTextEdit, QTextBrowser#ReleaseNotes {
    background-color: #0f172a;
    color: #f1f5f9;
    border: 1px solid #1e293b;
    border-radius: 8px;
    padding: 8px;
    font-family: "Segoe UI", "Consolas", sans-serif;
    font-size: 13px;
}
QLineEdit#CustomEmojiInput {
    background-color: #0f172a;
    color: #f8fafc;
    border: 1px solid #334155;
    border-radius: 6px;
    padding: 4px 8px;
    font-family: "Segoe UI Emoji", "Segoe UI";
    font-size: 13px;
}
QKeySequenceEdit {
    background-color: #1e293b;
    color: #f8fafc;
    border: 1px solid #38bdf8;
    border-radius: 6px;
    padding: 8px 10px;
    font-size: 14px;
    font-weight: 600;
}
QPushButton {
    background-color: #1e293b;
    color: #e2e8f0;
    border: 1px solid #334155;
    border-radius: 6px;
    padding: 6px 12px;
    font-weight: 500;
}
QPushButton:hover {
    background-color: #293548;
    border-color: #475569;
}
QPushButton:pressed {
    background-color: #0f172a;
}
QPushButton:disabled {
    background-color: #111827;
    color: #475569;
    border-color: #1e293b;
}
QPushButton::menu-indicator {
    image: none;
    width: 0px;
}
QPushButton#PrimaryButton {
    background-color: #0284c7;
    color: #ffffff;
    border: 1px solid #38bdf8;
    font-weight: 600;
}
QPushButton#PrimaryButton:hover {
    background-color: #0369a1;
}
QPushButton#SuccessButton {
    background-color: #059669;
    color: #ffffff;
    border: 1px solid #34d399;
    font-weight: 600;
}
QPushButton#SuccessButton:hover {
    background-color: #047857;
}
QPushButton#DangerButton {
    background-color: #1e293b;
    color: #fca5a5;
    border: 1px solid #7f1d1d;
}
QPushButton#DangerButton:hover {
    background-color: #7f1d1d;
    color: #ffffff;
}
QPushButton#EmojiCell {
    font-family: "Segoe UI Emoji";
    font-size: 18px;
    background-color: #1e293b;
    border: 1px solid #334155;
    border-radius: 6px;
    padding: 0;
}
QPushButton#EmojiCell:hover {
    background-color: #0c4a6e;
    border-color: #38bdf8;
}
QToolButton.toolBtn {
    background-color: transparent;
    color: #cbd5e1;
    border: 1px solid transparent;
    border-radius: 8px;
    padding: 5px 4px;
    font-size: 11px;
    font-weight: 500;
}
QToolButton.toolBtn:hover {
    background-color: #1e293b;
    color: #f8fafc;
}
QToolButton.toolBtn:checked {
    background-color: #0c4a6e;
    color: #38bdf8;
    border: 1px solid #38bdf8;
}
QToolButton.toolBtn::menu-indicator {
    image: none;
    width: 0px;
}
QMenu {
    background-color: #111827;
    color: #e2e8f0;
    border: 1px solid #334155;
    border-radius: 8px;
    padding: 4px;
}
QMenu::item {
    padding: 7px 14px 7px 10px;
    border-radius: 5px;
}
QMenu::item:selected {
    background-color: #0c4a6e;
    color: #38bdf8;
}
QSlider::groove:horizontal {
    height: 5px;
    background: #1e293b;
    border-radius: 3px;
}
QSlider::sub-page:horizontal {
    background: #38bdf8;
    border-radius: 3px;
}
QSlider::handle:horizontal {
    background: #f8fafc;
    border: 2px solid #0284c7;
    width: 14px;
    height: 14px;
    margin: -5px 0;
    border-radius: 7px;
}
QComboBox {
    background-color: #1e293b;
    color: #e2e8f0;
    border: 1px solid #334155;
    border-radius: 6px;
    padding: 4px 10px;
}
QComboBox QAbstractItemView {
    background-color: #1e293b;
    color: #e2e8f0;
    selection-background-color: #0284c7;
}
QProgressBar {
    background-color: #1e293b;
    border: 1px solid #334155;
    border-radius: 5px;
    text-align: center;
    color: #f8fafc;
    height: 20px;
}
QProgressBar::chunk {
    background-color: #0284c7;
    border-radius: 4px;
}
QStatusBar {
    background-color: #0f172a;
    color: #94a3b8;
    border-top: 1px solid #1e293b;
}
"""

LIGHT_STYLESHEET = """
QMainWindow, QDialog, QWidget {
    background-color: #f1f5f9;
    color: #0f172a;
    font-family: "Segoe UI", "Inter", sans-serif;
    font-size: 13px;
}
QFrame#TopBar, QFrame#StyleBar {
    background-color: #ffffff;
    border-bottom: 1px solid #e2e8f0;
}
QFrame#ToolRail {
    background-color: #ffffff;
    border-right: 1px solid #e2e8f0;
}
QFrame#OcrPanel {
    background-color: #ffffff;
    border-left: 1px solid #e2e8f0;
}
QFrame#Divider {
    background-color: #cbd5e1;
}
QFrame#WelcomeCard {
    background-color: #ffffff;
    border: 1px solid #cbd5e1;
    border-radius: 16px;
}
QLabel {
    background: transparent;
    color: #0f172a;
}
QLabel#SectionTitle {
    color: #0f172a;
    font-size: 14px;
    font-weight: 700;
}
QLabel#SubSectionTitle {
    color: #0f172a;
    font-size: 13px;
    font-weight: 700;
}
QLabel#HeroTitle {
    color: #0f172a;
    font-size: 24px;
    font-weight: 700;
}
QLabel#DialogTitle {
    color: #0f172a;
    font-size: 16px;
    font-weight: 700;
}
QLabel#MutedLabel {
    color: #475569;
    font-weight: 600;
}
QLabel#StatusText {
    color: #475569;
    font-size: 11px;
}
QLabel#SubtleHint {
    color: #64748b;
    font-size: 11px;
}
QLabel#BarMetric {
    color: #334155;
    padding: 0 10px;
}
QLabel#WelcomeSubtitle {
    color: #475569;
    font-size: 13px;
}
QCheckBox {
    color: #334155;
    background: transparent;
}
QPlainTextEdit#OcrTextEdit, QPlainTextEdit#TranslateTextEdit, QTextBrowser#ReleaseNotes {
    background-color: #f8fafc;
    color: #0f172a;
    border: 1px solid #cbd5e1;
    border-radius: 8px;
    padding: 8px;
    font-family: "Segoe UI", "Consolas", sans-serif;
    font-size: 13px;
}
QLineEdit#CustomEmojiInput {
    background-color: #f8fafc;
    color: #0f172a;
    border: 1px solid #cbd5e1;
    border-radius: 6px;
    padding: 4px 8px;
    font-family: "Segoe UI Emoji", "Segoe UI";
    font-size: 13px;
}
QKeySequenceEdit {
    background-color: #f8fafc;
    color: #0f172a;
    border: 1px solid #0284c7;
    border-radius: 6px;
    padding: 8px 10px;
    font-size: 14px;
    font-weight: 600;
}
QPushButton {
    background-color: #f8fafc;
    color: #1e293b;
    border: 1px solid #cbd5e1;
    border-radius: 6px;
    padding: 6px 12px;
    font-weight: 500;
}
QPushButton:hover {
    background-color: #e2e8f0;
    border-color: #94a3b8;
}
QPushButton:pressed {
    background-color: #cbd5e1;
}
QPushButton:disabled {
    background-color: #f1f5f9;
    color: #94a3b8;
    border-color: #e2e8f0;
}
QPushButton::menu-indicator {
    image: none;
    width: 0px;
}
QPushButton#PrimaryButton {
    background-color: #0284c7;
    color: #ffffff;
    border: 1px solid #0369a1;
    font-weight: 600;
}
QPushButton#PrimaryButton:hover {
    background-color: #0369a1;
}
QPushButton#SuccessButton {
    background-color: #059669;
    color: #ffffff;
    border: 1px solid #047857;
    font-weight: 600;
}
QPushButton#SuccessButton:hover {
    background-color: #047857;
}
QPushButton#DangerButton {
    background-color: #fef2f2;
    color: #b91c1c;
    border: 1px solid #fca5a5;
}
QPushButton#DangerButton:hover {
    background-color: #dc2626;
    color: #ffffff;
    border-color: #b91c1c;
}
QPushButton#EmojiCell {
    font-family: "Segoe UI Emoji";
    font-size: 18px;
    background-color: #f8fafc;
    border: 1px solid #e2e8f0;
    border-radius: 6px;
    padding: 0;
}
QPushButton#EmojiCell:hover {
    background-color: #e0f2fe;
    border-color: #0284c7;
}
QToolButton.toolBtn {
    background-color: transparent;
    color: #334155;
    border: 1px solid transparent;
    border-radius: 8px;
    padding: 5px 4px;
    font-size: 11px;
    font-weight: 500;
}
QToolButton.toolBtn:hover {
    background-color: #f1f5f9;
    color: #0f172a;
}
QToolButton.toolBtn:checked {
    background-color: #e0f2fe;
    color: #0284c7;
    border: 1px solid #0284c7;
}
QToolButton.toolBtn::menu-indicator {
    image: none;
    width: 0px;
}
QMenu {
    background-color: #ffffff;
    color: #0f172a;
    border: 1px solid #cbd5e1;
    border-radius: 8px;
    padding: 4px;
}
QMenu::item {
    padding: 7px 14px 7px 10px;
    border-radius: 5px;
}
QMenu::item:selected {
    background-color: #e0f2fe;
    color: #0284c7;
}
QSlider::groove:horizontal {
    height: 5px;
    background: #cbd5e1;
    border-radius: 3px;
}
QSlider::sub-page:horizontal {
    background: #0284c7;
    border-radius: 3px;
}
QSlider::handle:horizontal {
    background: #ffffff;
    border: 2px solid #0284c7;
    width: 14px;
    height: 14px;
    margin: -5px 0;
    border-radius: 7px;
}
QComboBox {
    background-color: #f8fafc;
    color: #0f172a;
    border: 1px solid #cbd5e1;
    border-radius: 6px;
    padding: 4px 10px;
}
QComboBox QAbstractItemView {
    background-color: #ffffff;
    color: #0f172a;
    selection-background-color: #e0f2fe;
    selection-color: #0284c7;
}
QProgressBar {
    background-color: #e2e8f0;
    border: 1px solid #cbd5e1;
    border-radius: 5px;
    text-align: center;
    color: #0f172a;
    height: 20px;
}
QProgressBar::chunk {
    background-color: #0284c7;
    border-radius: 4px;
}
QStatusBar {
    background-color: #ffffff;
    color: #475569;
    border-top: 1px solid #e2e8f0;
}
"""


def get_stylesheet(theme: str) -> str:
    return LIGHT_STYLESHEET if theme == "light" else DARK_STYLESHEET


def get_theme_colors(theme: str) -> dict[str, str]:
    if theme == "light":
        return {
            "icon": "#334155",
            "canvas_bg": "#e2e8f0",
            "canvas_border": "#94a3b8",
            "canvas_shadow_alpha": "45",
        }
    return {
        "icon": "#e2e8f0",
        "canvas_bg": "#0f172a",
        "canvas_border": "#334155",
        "canvas_shadow_alpha": "100",
    }
