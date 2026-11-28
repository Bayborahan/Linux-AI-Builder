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
- **Multi-Provider Local LLM Support:** Works with **LM Studio**, **Ollama**, **vLLM**, and **llama.cpp** OpenAI-compatible endpoints, featuring a live server health indicator and one-click model switcher right in the chat bar.
- **Dual Tool-Calling Protocol:** Switch between **OpenAI Native Tool Calling** (`tools` schema) and **Hybrid Live Stream** mode with automatic fallback for models without native tool or vision support.
- **KV-Cache Friendly Execution Strategies:** Choose how the agent reads your workspace across turns:
  - **Batch Generation + Final Audit:** Keeps the system prompt frozen to preserve GPU KV-Cache, generates files rapidly, then runs a full-project audit and repair pass.
  - **Incremental Sync:** Preserves KV-Cache while forwarding modified file summaries between turns.
  - **Full Codebase Rescan:** Re-reads the entire codebase with line numbers on every turn for maximum accuracy.
- **Built-in Loop Guard & Self-Healing:** Detects repeated identical failing tool calls to stop infinite retry loops, and automatically diagnoses and repairs syntax, 404 resource, network, and UI layout anomalies.
- **5-Phase Autonomous Workflow:** Automatically initializes clean project folders (`initialize_project`), maintains an interactive `plan.md` roadmap, downloads local Google Fonts, images, `.wav` audio effects, and CDN libraries, streams live code, and runs syntax checks.
- **Vision & Media Perception:** Attach images or preview screenshots directly to chat — or let the agent call `inspect_media_file` on images, audio, and video keyframes — to inspect visuals and extract dominant HEX color palettes.

### Native Code Editor & Live Surgical Diffs
- **Live Streaming Code & Red/Green Surgical Diffs:** Watch new files stream line-by-line into **QScintilla** (`SCI_APPENDTEXT`) and watch surgical edits highlight replaced lines in red and incoming lines in green — even in OpenAI Native tool-calling mode.
- **Split Diff Review:** Inspect original vs. modified code side-by-side and accept or reject changes in one click.
- **Developer Essentials:** Code minimap with diff indicators, symbol outline jump, Quick Open (`Ctrl+P`), Inline AI editing (`Ctrl+K`), Find/Replace (`Ctrl+F`), `Ctrl+Click` HEX color picker, and 6 syntax themes (*VS Code Dark+*, *Monokai Pro*, *One Dark*, *Dracula Pro*, *Tokyo Night*, *GitHub Light*).

### Instant Live Preview & Multi-Language Execution
- **Zero-Config Web, React/TSX & PHP Preview:** Built-in local preview server with in-browser Babel + `esm.sh` bundling for React/TypeScript/Three.js, native PHP router support, responsive device modes (Desktop / Tablet / Mobile + rotate), AI Element Inspector, and deep DOM/network/404 telemetry.
- **Multi-Language Runner & Diagnostics:** Detects and runs **Python**, **C / C++**, **Rust (Cargo)**, **Go**, **Arduino / PlatformIO (`.ino` / `platformio.ini`)**, **PHP**, **JavaScript/Node**, and **Web** projects directly in the integrated multi-tab PTY Bash terminal.
- **Diagnostics, Plan & Timeline:** Dedicated **Console & Problems** panel (with one-click AI Fix / Deep Fix), interactive **`plan.md` Roadmap** progress tracker, project-scoped chat history, and automatic **Timeline Snapshots** with instant rollback.

### Native Linux Desktop Integration
- **System Tray & Autostart:** Monolithic symbolic Tux-Owl tray icon with quick show/hide menu, minimize-to-tray option, and `~/.config/autostart` login integration.
- **Dark & Light Studio Themes + Live Font Scaling:** Independently scale UI, Editor, Terminal, and Chat font sizes in real time.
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
# Ubuntu / Debian system libraries (if needed)
sudo apt-get install -y libgl1 libxkbcommon-x11-0 libxcb-cursor0 libegl1 libdbus-1-3 libfontconfig1 libnss3 libasound2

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
| `Ctrl + K` | Inline AI edit for selected code / current line |
| `Ctrl + F` | Find & Replace in active file |
| `Ctrl + G` | Go to line number |
| `Ctrl + /` | Toggle line / block comment |
| `Ctrl + S` | Save current file & reload preview |
| `Ctrl + Space` | Trigger code autocompletion |
| `Ctrl + Click` | Open live color picker on any `#HEX` color |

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
│   ├── preview_server.py       # Local threaded HTTP & PHP preview server
│   ├── diagnostics.py          # Python, JS (Node), PHP, C/C++, JSON & bracket auditor
│   ├── project_runner.py       # Multi-language run/compile command detector
│   ├── autostart.py            # Linux .desktop launcher & autostart manager
│   ├── settings_manager.py     # Persistent settings & local model scanner
│   ├── system_monitor.py       # Live Linux RAM telemetry (/proc/meminfo & psutil)
│   └── i18n.py                 # Dynamic JSON localization engine
├── ui/
│   ├── main_window.py          # Main IDE window, toolbar & Linux System Tray
│   ├── workspace.py            # Split editor, QWebEngine preview, console, plan & timeline
│   ├── icons.py                # Vector SVG & monolithic app logo renderer
│   └── theme.py                # Live Dark / Light Studio QSS generator
└── widgets/
    ├── chat/                   # Project-scoped chat sidebar, trace cards & @-mention input
    ├── editor/                 # QScintilla editor, Monaco-style minimap & inline AI bar
    ├── terminal_dock.py        # Multi-tab native Linux PTY Bash terminal with error fix
    ├── file_explorer.py        # Project tree, filter, ZIP export & workspace cleanup
    ├── flyout_menu.py          # Animated settings drawer & Linux hardware summary
    ├── console_view.py         # Categorized diagnostics & one-click AI repair cards
    ├── plan_view.py            # Interactive plan.md roadmap & progress tracker
    └── timeline_view.py        # Automatic & manual project snapshot milestones
```

---

## Roadmap

- [ ] **Native Desktop GUI Live Preview (`v1.1`):** Sandboxed live preview for Python (PyQt/GTK/Tkinter), Rust (`egui`/`iced`), and C/C++ (Qt/GTK/SDL2) apps via headless virtual display (`Xvfb` + live stream).
- [ ] **Git Visual Panel:** Built-in branch switcher, staged diff inspector, and commit history viewer.
- [ ] **Custom MCP Tool Plugins:** Extensible user-defined tool servers.

---

## License

Released under the [MIT License](LICENSE).
