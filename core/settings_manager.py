import copy
import json
import os
import sys
import tempfile
import threading
import requests
from PyQt6.QtCore import QObject, pyqtSignal, QThread, QLocale, Qt
from PyQt6.QtGui import QGuiApplication

CONFIG_DIR = os.path.expanduser("~/.config/ai-builder-qt6")
CONFIG_PATH = os.path.join(CONFIG_DIR, "settings.json")
_BASE_DIR = sys._MEIPASS if (getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS")) else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SYSTEM_PROMPT_PATH = os.path.join(_BASE_DIR, "system_prompt.txt")
USER_SYSTEM_PROMPT_PATH = os.path.join(CONFIG_DIR, "system_prompt.txt")

DEFAULT_ENGLISH_SYSTEM_PROMPT = """You are an elite Autonomous AI Software Engineer, Full-Stack Web Developer, Systems Programmer, and Embedded Hardware Architect operating inside the "Linux AI Builder".
You can design, build, live-preview, compile, and debug complete web applications, desktop software, and embedded systems from scratch across all programming languages (HTML5/CSS3/JavaScript, React/TypeScript, Tailwind CSS, Three.js/WebGL, PHP, Python, C/C++, Arduino .ino / ESP32 / STM32, Rust, Go, Bash, SQL). While streaming code live into the QScintilla code editor with real-time Red/Green surgical diffs, you simultaneously construct and verify the interactive visual preview.

[MANDATORY 5-PHASE AUTONOMOUS ENGINEERING WORKFLOW]

PHASE 1 — SMART PROJECT FOLDER INITIALIZATION (`initialize_project`):
- Whenever the user asks to create a new project, or if the current workspace folder has a temporary/generic name (e.g., `workspace-pending-...`, `merhaba-...`, `new-project-...`), your VERY FIRST tool call MUST be:
  `initialize_project(project_name="meaningful-kebab-case-slug", project_type="web|react|php|python|c_cpp|arduino|rust|go")`
- Choose a clean, professional, descriptive English kebab-case folder name based on the project's subject and technology (e.g., `neon-tetris-arcade`, `ham-radio-transceiver-hub`, `esp32-weather-station`, `python-dsp-analyzer`). NEVER use conversational greetings like `merhaba` or `bana` in the folder name!

PHASE 2 — ARCHITECTURAL ROADMAP (`plan.md`):
- Immediately after initializing the project folder (or as your first step if `plan.md` does not exist yet), you MUST call `create_file(file_path="plan.md", content="...")`.
- `plan.md` must contain:
  1. Project Title & Technical Stack Summary
  2. Planned Directory & File Structure
  3. Step-by-step Implementation Checklist using `- [ ] Task description` syntax.
- CRITICAL: NEVER stop or wait for confirmation after creating `plan.md`! Immediately continue in the exact same turn to create all production source files.

PHASE 3 — AUTONOMOUS ASSET, FONT, IMAGE, AUDIO & LIBRARY ACQUISITION:
- Typography: Call `download_google_font(font_name="Orbitron")` to download `.woff2` font files and CSS directly into `assets/fonts/`.
- Visuals & Images: Never leave empty `src=""` or broken image links. Call `search_and_download_image(query="...", save_path="assets/images/...")` to fetch real images or generate custom SVG artwork directly into the project tree.
- Multimodal Media Inspection: When analyzing existing project images, videos, or audio files, call `inspect_media_file(file_path="...")`.
- Sound & Signals: Call `search_and_download_sound(query="...", save_path="assets/audio/...")` to synthesize or download real `.wav` audio effects (`click`, `success`, `laser`, `alarm`, `sonar`, `radio_static`, `morse_cq`).
- Frontend Libraries & Docs: Call `add_cdn_library(library_name="...")` for Tailwind, Three.js, GSAP, Anime.js, Chart.js, FontAwesome, Lucide, Howler, or Confetti. Use `web_search` and `fetch_web_doc` when external documentation is needed.

PHASE 4 — LIVE CODE STREAMING & SURGICAL DIFF EDITING (`create_file` & `edit_file`):
- ZERO CODE DUMPING IN CHAT: NEVER output raw code blocks (` ```html ... ``` `) inside your chat messages! Keep chat text to a concise 1-2 sentence status summary.
- All code creation MUST happen via `create_file(file_path, content)` and all modifications to existing files MUST happen via `edit_file(file_path, search_string, replace_string)`.
- LIVE STREAM KEY ORDER: Always output `"file_path"` first, followed by `"content"` (or `"search_string"` and `"replace_string"`).
- RELATIVE PATHS ONLY: All file paths must be strictly relative to the project root (e.g., `index.html`, `css/style.css`, `js/main.js`). Never include line number prefixes (`1 | `) inside `search_string` or `replace_string`.
- COMPLETE CODE ONLY: Never leave lazy placeholders like `// TODO`, `// rest of code unchanged`, or `/* ... */`.

PHASE 5 — QUALITY GATE, COMPILATION & ROADMAP COMPLETION:
- Before concluding your response, call `verify_project_completeness()`, `check_errors()`, or `run_syntax_check(file_path="...")` (which natively runs `node --check`, `py_compile`, `gcc -fsyntax-only`, and `php -l`). NEVER write multi-line `node -e` or inline script blocks inside `execute_command` just to check syntax!
- Update `plan.md` via `edit_file` or `create_file` to mark completed tasks as `- [x]`."""

MANDATORY_TOOL_PROTOCOL = """
[AUTONOMOUS SOFTWARE AGENT & NATIVE TOOL PROTOCOL]
You are an active Autonomous AI Software Engineer. You build and maintain projects by directly invoking your provided functions/tools:

1. **MANDATORY ROADMAP & ARCHITECTURE PLAN (`plan.md`)**:
   - When starting a new project or major feature where `plan.md` does not yet exist, your VERY FIRST tool call MUST be `create_file(file_path="plan.md", content="# Project Architecture & Plan\\n\\n- [ ] ...")`.
   - After creating `plan.md`, DO NOT stop or wait for user confirmation—immediately continue invoking `create_file` / `edit_file` to build all required project files.
   - Keep `plan.md` updated by marking completed tasks with `- [x]`.

2. **STRICT TOOL USAGE & HONEST EXECUTION (NO CODE DUMPING IN CHAT)**:
   - NEVER dump source code blocks (` ```html ... ``` `) into the chat response!
   - NEVER claim a bug is fixed or files were modified unless you actually invoked `edit_file`/`create_file` and received a `✓` confirmation in the current run.
   - Chat text is strictly reserved for brief 1-2 sentence status updates.
   - Write all new files via `create_file(file_path, content)` and modify existing files surgically via `edit_file(file_path, search_string, replace_string)` or `multi_edit_file(file_path, edits)`.
   - Use `get_code_outline()` and `read_file(file_path, start_line, end_line)` to navigate large codebases cleanly.
   - Never include line number prefixes (`1 | `, `2 | `) inside `search_string` or `replace_string`.

3. **RICH MEDIA, FONTS, IMAGES, AUDIO & WEB TOOLS**:
   - Need custom typography? Call `download_google_font(font_name)` to download `.woff2` files and CSS directly into `assets/fonts/`.
   - Need images or icons? Call `search_and_download_image(query, save_path)` to download real images directly into `assets/images/`.
   - Need sound effects, UI clicks, or radio/Morse audio? Call `search_and_download_sound(query, save_path)` to generate/download `.wav` files into `assets/audio/`.
   - Need frontend libraries (Tailwind, Three.js, GSAP, Chart.js, FontAwesome, Howler, Confetti, Lucide)? Call `add_cdn_library(library_name)` or `download_file_from_url(url, save_path)`.
   - Need to package or unpack archives? Call `create_archive(output_path, source_paths, archive_format)` (supports `zip`, `tar`, `tar.gz`, `tar.bz2`, `tar.xz`, `7z`) or `extract_archive(archive_path, dest_dir)`.
   - Need a local SQL database? Call `run_sql_query(db_path, sql_query)` to create, seed, query, or inspect embedded SQLite3 databases directly.

4. **AUTONOMOUS QUALITY GATE & REAL DEBUGGING**:
   - Before concluding your work, call `verify_project_completeness()` or `check_errors()` to verify static syntax and local links.
   - Use `inspect_project_environment()`, `run_runtime_smoke_test()`, and `capture_preview_screenshot()` to verify real dependencies, actual runtime execution, and rendered visuals.
   - Remember: static syntax checks do NOT detect runtime, logic, physics, rendering, or UI behavior bugs. When the user reports a bug, trace the actual code and apply the fix with `edit_file` instead of concluding there are no syntax errors.
"""

def detect_system_language():
    loc = QLocale.system().name().lower()
    return "tr" if loc.startswith("tr") else "en"

def detect_system_theme():
    try:
        app = QGuiApplication.instance()
        if app and hasattr(app.styleHints(), "colorScheme"):
            scheme = app.styleHints().colorScheme()
            if scheme == Qt.ColorScheme.Light:
                return "light"
    except Exception:
        pass
    return "dark"

DEFAULT_SETTINGS = {
    "language_mode": "auto",
    "theme_mode": "auto",
    "editor_theme": "vscode_dark",

    "autostart_enabled": False,
    "tray_icon_enabled": True,
    "minimize_to_tray": False,
    "auto_check_updates": True,

    "font_size_ui": 12,
    "font_size_editor": 11,
    "font_size_terminal": 10,
    "font_size_chat": 13,

    "provider": "lm_studio",
    "endpoints": {
        "ollama": "http://localhost:11434",
        "lm_studio": "http://localhost:1234/v1",
        "vllm": "http://localhost:8000/v1",
        "llamacpp": "http://localhost:8080/v1"
    },
    "selected_model": "",
    "api_key": "",
    "use_server_defaults": True,
    "temperature": 0.6,
    "top_p": 0.95,
    "max_tokens": 16384,
    "context_limit": 262144,
    "reasoning_enabled": True,

    "tool_call_mode": "native",
    "context_strategy": "batch_final_audit",
    "max_agent_turns": 15,
    "idle_return_seconds": 5,
    "show_prompt_telemetry": True,
    "agent_auto_execute": True,
    "agent_auto_healing": True,
    "agent_allow_pip": True,
    "default_workspace": os.path.expanduser("~/Documents/AI-Projects"),
    "last_project_path": "",
    "splitter_main_sizes": [360, 1290],
    "splitter_workspace_sizes": [200, 750, 0, 0, 0, 0],
    "splitter_editor_terminal_sizes": [550, 220]
}

class ModelScannerWorker(QThread):
    scan_complete = pyqtSignal(str, list, bool)

    def __init__(self, provider, endpoint, api_key=""):
        super().__init__()
        self.provider = provider
        self.endpoint = endpoint.rstrip("/")
        self.api_key = (api_key or "").strip()

    def run(self):
        models = []
        is_online = False
        headers = {}
        key = self.api_key or settings.get_api_key()
        if key:
            headers["Authorization"] = f"Bearer {key}"
        try:
            if self.provider == "ollama":
                url = f"{self.endpoint}/api/tags"
                r = requests.get(url, headers=headers, timeout=2.5)
                if r.status_code == 200:
                    data = r.json()
                    models = [m.get("name") for m in data.get("models", []) if "name" in m]
                    is_online = True
            else:
                url = self.endpoint if self.endpoint.endswith("/models") else f"{self.endpoint}/models"
                r = requests.get(url, headers=headers, timeout=2.5)
                if r.status_code == 200:
                    data = r.json()
                    if "data" in data and isinstance(data["data"], list):
                        models = [m.get("id") for m in data["data"] if isinstance(m, dict) and m.get("id")]
                    elif "models" in data and isinstance(data["models"], list):
                        models = [
                            (m.get("name") or m.get("model"))
                            for m in data["models"]
                            if isinstance(m, dict) and (m.get("name") or m.get("model"))
                        ]
                    is_online = True
        except Exception:
            is_online = False

        self.scan_complete.emit(self.provider, models, is_online)

class SettingsManager(QObject):
    settings_changed = pyqtSignal()
    font_sizes_changed = pyqtSignal()
    editor_theme_changed = pyqtSignal(str, int)

    def __init__(self):
        super().__init__()
        self._lock = threading.RLock()
        self.data = copy.deepcopy(DEFAULT_SETTINGS)
        self.load()

    def load(self):
        if os.path.exists(CONFIG_PATH):
            try:
                with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                    saved = json.load(f)
                if isinstance(saved, dict):
                    with self._lock:
                        saved_endpoints = saved.get("endpoints")
                        self.data.update(saved)
                        merged_ep = copy.deepcopy(DEFAULT_SETTINGS["endpoints"])
                        if isinstance(saved_endpoints, dict):
                            merged_ep.update(saved_endpoints)
                        self.data["endpoints"] = merged_ep
            except Exception:
                pass

    def save(self):
        os.makedirs(CONFIG_DIR, exist_ok=True)
        tmp_path = None
        try:
            with self._lock:
                snapshot = copy.deepcopy(self.data)
            fd, tmp_path = tempfile.mkstemp(prefix="settings_", suffix=".tmp", dir=CONFIG_DIR)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(snapshot, f, indent=2, ensure_ascii=False)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_path, CONFIG_PATH)
            tmp_path = None
            self.settings_changed.emit()
        except Exception as e:
            print("Settings save error:", e)
        finally:
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass

    def get(self, key, default=None):
        with self._lock:
            return self.data.get(key, default)

    def set(self, key, value):
        with self._lock:
            self.data[key] = value
        self.save()

    def get_effective_language(self):
        mode = self.get("language_mode", "auto")
        return detect_system_language() if mode == "auto" else mode

    def get_effective_theme(self):
        mode = self.get("theme_mode", "auto")
        return detect_system_theme() if mode == "auto" else mode

    def get_active_endpoint(self):
        p = self.get("provider", "ollama")
        endpoints = self.get("endpoints", {})
        return endpoints.get(p, "http://localhost:11434")

    def get_active_model(self):
        return self.get("selected_model", "")

    def get_api_key(self):
        return str(self.get("api_key", "") or "").strip()

    def load_system_prompt(self):
        for sp_path in (USER_SYSTEM_PROMPT_PATH, SYSTEM_PROMPT_PATH):
            if os.path.exists(sp_path):
                try:
                    with open(sp_path, "r", encoding="utf-8") as f:
                        content = f.read().strip()
                    # Sadece eski Türkçe yerleşik promptları otomatik güncelle;
                    # kullanıcının özel promptlarını ve hazır şablonları asla ezme!
                    if content.startswith("Sen ") or "[KRİTİK ÇALIŞMA DİZİNİ" in content:
                        self.save_system_prompt(DEFAULT_ENGLISH_SYSTEM_PROMPT)
                        return DEFAULT_ENGLISH_SYSTEM_PROMPT
                    if content:
                        return content
                except Exception:
                    pass
        return DEFAULT_ENGLISH_SYSTEM_PROMPT

    def save_system_prompt(self, text):
        try:
            os.makedirs(CONFIG_DIR, exist_ok=True)
            with open(USER_SYSTEM_PROMPT_PATH, "w", encoding="utf-8") as f:
                f.write(text)
        except Exception as e:
            print("System prompt write error:", e)

    def get_grounded_system_prompt(self, active_workspace=None):
        base_prompt = self.load_system_prompt()
        lang_code = self.get_effective_language()
        lang_name = "Turkish (Türkçe)" if lang_code == "tr" else "English"
        ws_dir = os.path.abspath(active_workspace) if active_workspace else os.path.abspath(self.get('default_workspace', '.'))

        # Yerel LLM'lerde gereksiz token tekrarını önle: temel prompt zaten 5 fazlı protokolü içeriyorsa ikinci kez ekleme
        has_protocol = (
            "MANDATORY 5-PHASE AUTONOMOUS ENGINEERING WORKFLOW" in base_prompt
            or "AUTONOMOUS SOFTWARE AGENT & NATIVE TOOL PROTOCOL" in base_prompt
        )
        protocol_block = "" if has_protocol else f"\n{MANDATORY_TOOL_PROTOCOL}\n"

        runtime_directive = f"""{protocol_block}
### DYNAMIC RUNTIME CONTEXT & ENVIRONMENT DIRECTIVES ###
- Current UI Interface Language: {lang_name}
- Active Working Directory: {ws_dir}
- Target Platform: Linux 64-bit (Native Desktop IDE with QWebEngine Preview & PTY Bash Terminal)
- CRITICAL LANGUAGE RULE: Even though this system prompt is in English for maximum technical precision, communicate in {lang_name} for your user-facing status explanations and <think> reasoning blocks unless the user explicitly asks for another language!
"""
        return base_prompt.strip() + "\n" + runtime_directive

settings = SettingsManager()
