<div align="center">
  <img src="assets/logo-badge.svg" alt="Linux AI Builder Logo" width="132" height="132" />

  <h1>Linux AI Builder</h1>

  <p>
    <strong>Autonomous Local-LLM Vibe Coding IDE built natively for Linux</strong><br />
    Connect to LM Studio, Ollama, vLLM, or llama.cpp and build, edit, preview, compile, and debug projects across all programming languages — 100% locally.
  </p>

  <p>
    <img src="https://img.shields.io/badge/Platform-Linux%20x86__64-0284c7?style=flat-square&logo=linux&logoColor=white" alt="Linux" />
    <img src="https://img.shields.io/badge/UI-PyQt6%20%2B%20QScintilla%20%2B%20QWebEngine-10b981?style=flat-square&logo=qt&logoColor=white" alt="PyQt6" />
    <img src="https://img.shields.io/badge/Local%20AI-LM%20Studio%20%7C%20Ollama%20%7C%20vLLM%20%7C%20llama.cpp-7c3aed?style=flat-square&logoColor=white" alt="Local LLM" />
    <img src="https://img.shields.io/badge/License-MIT-f59e0b?style=flat-square" alt="MIT License" />
  </p>
</div>

---

## Overview

**Linux AI Builder** is a lightweight, native Linux desktop IDE designed specifically for **local LLM vibe coding**. Built with **PyQt6**, **QScintilla**, **QWebEngine**, and a **native Linux PTY Bash shell**, it combines an autonomous multi-turn engineering agent with live code streaming, surgical diffs, and instant preview — tailored for local inference servers.

---

## Key Features

### Autonomous Local AI Agent
- **Multi-Provider Local & OpenAI-Compatible LLM Support:** Works with **LM Studio**, **Ollama**, **vLLM**, and **llama.cpp** endpoints (plus optional Bearer **API Key** support for authenticated remote servers), featuring a live server health indicator and one-click model switcher right in the chat bar.
- **Dual Tool-Calling Protocol:** Switch between **OpenAI Native Tool Calling** (`tools` schema) and **Hybrid Live Stream** mode with automatic fallback for models without native tool or vision support, plus chunk-boundary-safe `<think>` reasoning streaming.
- **KV-Cache Friendly Execution Strategies & Context Budgeting:** Choose how the agent reads your workspace across turns (`Batch + Final Audit`, `Incremental Sync`, `Full Rescan`) with smart lockfile skipping and token-budget prioritization so local GPU prefill stays fast.
- **Built-in Loop Guard, Security Shield & Self-Healing:** Enforces strict workspace path confinement, safe `shell=False` package/Git execution, optional command/package confirmation gates, repeated-failure loop detection, and string/comment-aware diagnostics.
- **5-Phase Autonomous Workflow:** Automatically initializes clean project folders (`initialize_project`), maintains an interactive `plan.md` roadmap, downloads local Google Fonts, images, `.wav` audio effects, and CDN libraries, streams live code, and runs syntax checks.
- **Vision & Media Perception:** Attach images or preview screenshots (web **or** native desktop GUI!) directly to chat — or let the agent call `inspect_media_file` on images, audio, and video keyframes — to inspect visuals and extract dominant HEX color palettes.

### Native Code Editor & Live Surgical Diffs
- **Live Streaming Code & Word-Level Red/Green Surgical Diffs:** Watch new files stream line-by-line into **QScintilla** (`SCI_APPENDTEXT`) and watch surgical edits highlight replaced lines in red, incoming lines in green, and exact changed tokens with intra-line word diff indicators plus non-blocking `▲ / ▼` change navigation.
- **Split Diff Review & Diagnostics:** Inspect original vs. modified code side-by-side, see real-time red squiggly underlines with hover error tooltips directly in the editor, and spot issues instantly via the live error count badge on the Console tab.
- **Hover Color Swatch & Multi-Format Picker:** Hover over any `#HEX`, `#RGBA`, `rgb()`, `rgba()`, `hsl()`, or `hsla()` color literal to preview the live swatch and update it in-place with one click (or `Ctrl+Click`).
- **Developer Essentials:** Code minimap with diff indicators, symbol outline jump, Quick Open (`Ctrl+P`), Global Project Search (`Ctrl+Shift+F`), Inline AI editing (`Ctrl+K`), Multi-Cursor next match (`Ctrl+D`), Move/Duplicate lines (`Alt+↑/↓`, `Ctrl+Shift+D`), draggable tabs with middle-click & right-click menu, Git branch indicator, Find/Replace (`Ctrl+F`), and 6 syntax themes (*VS Code Dark+*, *Monokai Pro*, *One Dark*, *Dracula Pro*, *Tokyo Night*, *GitHub Light*).

### Instant Web & Native Desktop GUI Live Preview
- **Native Desktop GUI Live Preview (Python, Rust & C/C++):** Preview **Python** (`PyQt6`/`PySide6`/`Tkinter`/`CustomTkinter`/`GTK`/`Pygame`/`Kivy`), **Rust** (`egui`/`eframe`/`iced`/`slint`/`gtk4`/`sdl2`), and **C/C++** (`Qt`/`GTK`/`SDL2`/`Raylib`/`GLFW`) desktop GUIs directly inside the Preview tab! Embeds at 60 FPS on **X11** via `Xephyr` and runs safely on **Wayland** via `Xvfb + ffmpeg` live stream or isolated XWayland `Xephyr` window, with automatic background compilation in `/tmp`, live crash/traceback capture, and AI Vision screenshot support.
- **Zero-Config Web, React/TSX & PHP Preview:** Built-in local preview server with in-browser Babel + `esm.sh` bundling for React/TypeScript/Three.js (`index.html` entry detection, `tsconfig.json` `@/` path aliases, UTF-16 & binary `.ts` protection, smart Tailwind injection), native PHP router support, live route URL bar, responsive device modes (Desktop / Tablet / Mobile + rotate), AI Element Inspector, and live DOM JS bridge.
- **Multi-Language Runner & Diagnostics:** Detects and runs **Python**, **C / C++**, **Rust (Cargo)**, **Go**, **Arduino / PlatformIO (`.ino` / `platformio.ini`)**, **PHP**, **JavaScript/Node**, and **Web** projects directly in the integrated multi-tab PTY Bash terminal.
- **Diagnostics, Plan & Timeline:** Dedicated **Console & Problems** panel (with one-click AI Fix / Deep Fix), interactive **`plan.md` Roadmap** progress tracker, project-scoped chat history, and automatic **Timeline Snapshots** with instant rollback.

### Native Linux Desktop Integration
- **System Tray, Autostart & Verified Updates:** Monolithic symbolic Tux-Owl tray icon with quick show/hide menu, minimize-to-tray option, `~/.config/autostart` login integration, and SHA256-verified GitHub Releases auto-updater.
- **Dark & Light Studio Themes + Live Font Scaling:** Full Dark and Light Studio themes across all panels and toolbars, plus real-time UI, Editor, Terminal, and Chat font scaling.
- **Multilingual UI (i18n):** Native **English** and **Turkish** interfaces with live switching (auto-detects system locale).

---

## Installation

### 1. Pre-built Linux Packages (GitHub Releases)

Download the latest release package for your distribution from the [Releases](https://github.com/Bayborahan/Linux-AI-Builder/releases) page:

- **Debian / Ubuntu / Linux Mint / Pop!_OS (`.deb`):**
```bash
sudo apt install ./linux-ai-builder_*_amd64.deb
```

- **Fedora / RHEL / openSUSE (`.rpm`):**
```bash
sudo dnf install ./linux-ai-builder-*.x86_64.rpm
```

- **Portable Archive (`.tar.gz`):**
```bash
tar -xzvf Linux-AI-Builder-*-linux-x64.tar.gz
cd Linux-AI-Builder
./Linux-AI-Builder
```

### 2. Run from Source

**Prerequisites:** Python 3.10+ and Qt6/XCB runtime libraries on Linux.

```bash
# Ubuntu / Debian system libraries (if needed; xserver-xephyr / xvfb enable embedded Native GUI preview)
sudo apt-get install -y libgl1 libxkbcommon-x11-0 libxcb-cursor0 libegl1 libdbus-1-3 libfontconfig1 libnss3 libasound2 xserver-xephyr xvfb

# Clone & set up virtual environment
git clone https://github.com/Bayborahan/Linux-AI-Builder.git
cd Linux-AI-Builder
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt

# Launch the IDE
./run.sh
```

---

## Quick Start

1. Start your preferred local LLM server (**LM Studio**, **Ollama**, **vLLM**, or **llama.cpp**) and load a coding-capable model.
2. Launch **Linux AI Builder**.
3. Open **Settings (☰) → Models & Connection**, select your provider, click **Scan Models**, and choose your active model (or click the model selector at the top-left of the chat sidebar).
4. Describe what you want to build in the chat box — the agent will create the project folder, draft `plan.md`, stream code live into the editor, and launch the preview automatically.

---

## Keyboard Shortcuts

| Shortcut | Action |
| :--- | :--- |
| `Ctrl + P` | Quick Open project file |
| `Ctrl + Shift + F` | Global Project Search (text & regex across all files) |
| `Ctrl + K` | Inline AI edit for selected code / current line |
| `Ctrl + F` | Find & Replace in active file |
| `Ctrl + G` | Go to line number |
| `Ctrl + D` | Select word / add next occurrence to multi-cursor |
| `Alt + ↑ / ↓` | Move current line or selected block up / down |
| `Ctrl + Shift + D` | Duplicate current line or selected block |
| `Ctrl + /` | Toggle line / block comment |
| `Ctrl + S` | Save current file & reload preview |
| `Ctrl + Space` | Trigger code autocompletion |
| `Hover` / `Ctrl + Click` | Live color preview swatch & picker on `#HEX`, `rgb()`, `rgba()`, `hsl()` |

---

## Project Architecture

```text
.
├── main.py                     # Application entry point & Linux desktop sync
├── run.sh                      # Virtualenv-aware launcher script
├── system_prompt.txt           # Default 5-phase autonomous engineering prompt
├── assets/                     # Monolithic Tux-Owl SVG logos
├── lang/                       # i18n translations (en.json, tr.json)
├── core/
│   ├── agent_engine.py         # Multi-turn autonomous worker, KV-Cache modes & loop guard
│   ├── llm_client.py           # OpenAI-compatible streaming, native/hybrid tools & Vision
│   ├── code_parser.py          # Multi-format tool & live single/split diff parser
│   ├── tools.py                # 28 autonomous tools (files, media, web, git, shell, hardware)
│   ├── bundler.py              # Vanilla/React/Three.js/PHP bundler & DOM telemetry injector
│   ├── native_preview.py       # Python/Rust/C++ Native GUI detector, builder & X11/Wayland backend
│   ├── preview_server.py       # Local threaded HTTP & PHP preview server
│   ├── diagnostics.py          # Python, JS (Node), PHP, C/C++, JSON & lexer-aware bracket auditor
│   ├── project_runner.py       # Multi-language run/compile command detector
│   ├── autostart.py            # Linux .desktop launcher & autostart manager
│   ├── settings_manager.py     # Persistent settings, API key & local model scanner
│   ├── system_monitor.py       # Live Linux RAM telemetry (/proc/meminfo & psutil)
│   ├── updater.py              # SHA256-verified GitHub Releases auto-updater
│   └── i18n.py                 # Dynamic JSON localization engine
├── ui/
│   ├── main_window.py          # Main IDE window, toolbar & Linux System Tray
│   ├── workspace.py            # Split editor, Web + Native GUI preview, console, plan & timeline
│   ├── icons.py                # Vector SVG & monolithic app logo renderer
│   └── theme.py                # Live Dark / Light Studio QSS generator
├── widgets/
│   ├── chat/                   # Project-scoped chat sidebar, trace cards & @-mention input
│   ├── editor/                 # QScintilla editor, hover color picker, word diff, minimap & inline AI
│   ├── native_preview_widget.py # Embedded Xephyr / Xvfb live stream Native GUI preview widget
│   ├── project_search_dialog.py # Global project search dialog (Ctrl+Shift+F)
│   ├── terminal_dock.py        # Multi-tab native Linux PTY Bash terminal with error fix
│   ├── file_explorer.py        # Project tree, filter, ZIP export & workspace cleanup
│   ├── flyout_menu.py          # Animated settings drawer & Linux hardware summary
│   ├── console_view.py         # Categorized diagnostics & one-click AI repair cards
│   ├── plan_view.py            # Interactive plan.md roadmap & progress tracker
│   └── timeline_view.py        # Automatic & manual project snapshot milestones
└── tests/
    └── test_core_suite.py      # Automated unit tests for security, parser, bundler & native preview
```

---

## Roadmap

- [x] **Native Desktop GUI Live Preview (`v1.1`):** Sandboxed live preview for Python (PyQt/PySide/GTK/Tkinter/Pygame), Rust (`egui`/`iced`/`slint`/`gtk4`), and C/C++ (Qt/GTK/SDL2/Raylib) apps via embedded `Xephyr` on X11 and `Xvfb`/XWayland fallback on Wayland.
- [ ] **Git Visual Panel:** Built-in branch switcher, staged diff inspector, and commit history viewer.
- [ ] **Custom MCP Tool Plugins:** Extensible user-defined tool servers.

---

## License

Released under the [MIT License](LICENSE).
