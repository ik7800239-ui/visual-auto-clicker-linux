# Visual Auto-Clicker (Image & Color Target)

A lightweight desktop GUI auto-clicker for **Linux** and **Windows** that captures a target under your cursor (both its small image patch and exact RGB pixel color) and clicks wherever that target appears on screen.

## Features

- **Cursor Target Capture**: Hover your mouse over any UI element and press **`F8`** (or click **Capture at Cursor in 3s**).
- **Two Detection Modes**:
  - **Image Match**: Finds a captured icon/button anywhere on screen (or inside a region) using normalized template matching.
  - **Color Match**: Finds a captured RGB pixel color (with adjustable tolerance and background-flood protection) and clicks the center of the matching cluster.
- **Configurable Timing & Clicks**:
  - Scan interval (down to `0.05s`) and click cooldown to avoid accidental multi-clicks.
  - Left, Double, or Right click, plus optional cursor return.
- **Safety Controls**:
  - **`F9`** to Start/Stop, **`ESC`** to Stop immediately.
  - Optional corner failsafe: move the mouse to top-left `(0, 0)` to halt scanning.

## Setup

### 1. Linux (Ubuntu/Debian)
Install Tkinter if not already installed, then create a virtual environment and install dependencies:

```bash
sudo apt install python3-tk python3-venv
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

> **Note for Linux:** Screen capture and global click/hotkey automation work best under an **X11** session. Wayland sessions may restrict global hotkeys or synthetic clicks.

### 2. Windows
```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

## Run

```bash
python app.py
```

## Run Unit Tests

```bash
python -m unittest test_matcher.py
```
