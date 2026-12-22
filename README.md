# SnapMark — Screen Capture & Object-Based Image Annotator (Python + PyQt6)

A native desktop screen capture and non-destructive, object-based image annotation application built with **Python** and **PyQt6**.

## Features

1. **OS-Level Screen Capture & Interactive Cropping**
   - Multi-monitor & HiDPI-aware virtual desktop capture.
   - Full-screen dimming overlay with hairline crosshairs, crisp selection frame, and live pixel-dimension badge (`W × H px`).
   - Also supports 1-click **Full Screen** capture and **Open Image…** for existing PNG/JPG/WebP files.

2. **Object-Based Canvas (`QGraphicsScene` / `QGraphicsView`)**
   - Every annotation is an independent interactive object rather than flattened pixels.
   - **Select / Move (`V`)**: Click or rubber-band select any annotation, drag to move, drag 8-point resize handles (or 2 endpoint handles on arrows), and press `Delete` / `Backspace` to remove.

3. **Annotation & Privacy Suite**
   - **Shapes & Lines**: Dedicated 1-click buttons for transparent-fill **Rectangle (`R`)**, **Ellipse / Circle (`E`)**, directional **Arrow (`A`)**, and plain **Straight Line (`L`)** (no arrowhead) with live drag preview (hold `Shift` for perfect squares/circles or 15° line/arrow snapping).
   - **Editable Text (`T`)**: Click anywhere to type inline immediately; double-click existing text to re-edit; drag to reposition.
   - **Emoji Stickers (`M`)**: Categorized full-color Emoji Picker (`🔥 ▾`) with 32 curated status/pointer/reaction/tech emojis plus custom emoji input (`Win + .`). Click to stamp or drag to size; move, resize via 8 handles, or delete anytime.
   - **Dynamic Privacy Blur (`B`)**: Drag over sensitive areas for **Pixelate (Mosaic)** or **Gaussian Blur**. Moving or resizing a blur box dynamically recalculates pixels from the underlying base screenshot in real time.
   - **Styling & History**: Quick color swatches + custom color picker, stroke width / font size / blur intensity sliders (live-updates selected objects), plus full undoable **Undo (`Ctrl+Z`)**, **Redo (`Ctrl+Y`)**, **Delete**, and **Clear All**.

4. **Auto-Save History, Instant Auto-Copy & Clean PNG Export**
   - Every captured screenshot (Region or Full Screen) is **automatically copied to the clipboard** (`Ctrl+V` ready!) AND **automatically saved** as a timestamped PNG in `Pictures\SnapMark` (customizable via **`History ▾`**).
   - Click **`History ▾`** in the top bar (or right-click the System Tray icon → **Open Captures Folder**) to browse saved captures, open any of the 8 most recent captures right back onto the canvas, toggle Auto-Save on/off, or change the folder.
   - If you add annotations and click **Copy to Clipboard (`Ctrl+C`)**, SnapMark also saves a companion `*_annotated.png` alongside the original capture.
   - Automatically commits active inline text edits and deselects all selection bounding boxes and resize handles before rendering.
   - **Save PNG (`Ctrl+S`)** with a pre-filled timestamped filename (`screenshot_YYYY-MM-DD_HH-MM-SS.png`).

5. **In-App Thai + English OCR & Multilingual Translation**
   - Built-in **Thai + English OCR** powered by **RapidOCR (PP-OCRv5 ONNX)** — reads mixed Thai, English, and numbers out of the box without requiring any Windows language pack!
   - Built-in **Translate Text** section right inside the side panel (`Ctrl+E`): auto-detects source language and translates into 19+ selectable target languages (Thai, English, Japanese, Chinese, Korean, Vietnamese, French, German, Spanish, etc.) with optional **Auto-translate**, **Copy Translation**, and **Save `.txt…`**.

6. **Windows System Tray & Background Mode**
   - Lives in the Windows System Tray (Notification Area `^`) with quick actions: Capture Region, Capture Full Screen, Open Window, Check for Updates, and Quit.
   - Clicking the window close button (`×`) hides SnapMark to the System Tray while keeping the app and global hotkey (`Alt+S`) running in the background. Right-click the tray icon → **Quit SnapMark** to exit completely.

7. **Light & Dark Theme Switching**
   - 1-click **☀ Light / 🌙 Dark** theme toggle in the top bar that switches the entire UI, canvas backdrop, vector tool icons, OCR/Translate panel, and dialogs in real time and persists your preference.

8. **In-App GitHub Auto-Update**
   - Automatically checks [`Habeeb86/snapmark`](https://github.com/Habeeb86/snapmark) on startup and via the **Update** button in the top bar.
   - Downloads the latest release (or `main` branch update), updates app files cleanly while preserving `.venv` and user settings, installs any new dependencies, and restarts automatically.
   - **Publishing an update:** bump `APP_VERSION` in `version.py`, push to `main` (and optionally create a GitHub Release tag like `v1.0.1`).

## Setup & Run

### Option 1: Using the included virtual environment (Windows PowerShell)

```powershell
cd C:\Users\Admin\.gemini\antigravity\scratch\screen-annotator-pyqt6
.\.venv\Scripts\python.exe main.py
```

### Option 2: Fresh setup in any Python 3.10+ environment

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python main.py
```

## Keyboard Shortcuts

| Shortcut | Action |
|---|---|
| `Print Screen` (`Print`, customizable via **Hotkey** button) | Replace Windows Print Screen to capture region globally! |
| `Ctrl+O` | Open Image File |
| `V` / `R` / `E` / `A` / `L` / `T` / `M` / `B` | Select / Rectangle / Ellipse / Arrow / Line / Text / Emoji / Blur |
| `Shift` (while drawing) | Constrain square/circle or snap arrow to 15° |
| `Delete` / `Backspace` | Delete selected annotation(s) |
| `Ctrl+Z` / `Ctrl+Y` | Undo / Redo |
| `Ctrl+C` | Copy clean PNG to Clipboard |
| `Ctrl+S` | Save timestamped PNG |
| `Ctrl + Scroll` / `Ctrl+0` | Zoom In/Out / Fit to Window |
| `Space + Drag` or `Middle Drag` | Pan canvas |

## Running Automated Tests

```powershell
$env:QT_QPA_PLATFORM="offscreen"
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```
