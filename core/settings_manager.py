import json
import os
import requests
from PyQt6.QtCore import QObject, pyqtSignal, QThread, QLocale
from PyQt6.QtGui import QGuiApplication
from PyQt6.QtCore import Qt

CONFIG_DIR = os.path.expanduser("~/.config/ai-builder-qt6")
CONFIG_PATH = os.path.join(CONFIG_DIR, "settings.json")
SYSTEM_PROMPT_PATH = os.path.abspath("system_prompt.txt")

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
    
    # Yazi Boyutlari
    "font_size_ui": 12,
    "font_size_editor": 11,
    "font_size_terminal": 10,
    "font_size_chat": 13,

    # Model ve Uretim Parametreleri
    "provider": "ollama",
    "endpoints": {
        "ollama": "http://localhost:11434",
        "lm_studio": "http://localhost:1234/v1",
        "vllm": "http://localhost:8000/v1",
        "llamacpp": "http://localhost:8080/v1"
    },
    "selected_model": "",
    "temperature": 0.7,
    "top_p": 0.95,
    "max_tokens": 4096,
    "reasoning_enabled": True,

    # Ajan Izinleri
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

    def __init__(self, provider, endpoint):
        super().__init__()
        self.provider = provider
        self.endpoint = endpoint.rstrip("/")

    def run(self):
        models = []
        is_online = False
        try:
            if self.provider == "ollama":
                url = f"{self.endpoint}/api/tags"
                r = requests.get(url, timeout=2.5)
                if r.status_code == 200:
                    data = r.json()
                    models = [m.get("name") for m in data.get("models", []) if "name" in m]
                    is_online = True
            else:
                url = self.endpoint if self.endpoint.endswith("/models") else f"{self.endpoint}/models"
                r = requests.get(url, timeout=2.5)
                if r.status_code == 200:
                    data = r.json()
                    if "data" in data and isinstance(data["data"], list):
                        models = [m.get("id") for m in data["data"] if "id" in m]
                    elif "models" in data and isinstance(data["models"], list):
                        models = [m.get("name") or m.get("model") for m in data["models"]]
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
        self.data = DEFAULT_SETTINGS.copy()
        self.load()

    def load(self):
        if os.path.exists(CONFIG_PATH):
            try:
                with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                    saved = json.load(f)
                    self.data.update(saved)
            except Exception:
                pass

    def save(self):
        os.makedirs(CONFIG_DIR, exist_ok=True)
        try:
            with open(CONFIG_PATH, "w", encoding="utf-8") as f:
                json.dump(self.data, f, indent=2, ensure_ascii=False)
                f.flush()
                os.fsync(f.fileno())
            self.settings_changed.emit()
        except Exception as e:
            print("Ayar kaydedilemedi:", e)

    def get(self, key, default=None):
        return self.data.get(key, default)

    def set(self, key, value):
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

    def load_system_prompt(self):
        if os.path.exists(SYSTEM_PROMPT_PATH):
            try:
                with open(SYSTEM_PROMPT_PATH, "r", encoding="utf-8") as f:
                    return f.read()
            except Exception:
                pass
        return "You are an expert AI software engineer."

    def save_system_prompt(self, text):
        try:
            with open(SYSTEM_PROMPT_PATH, "w", encoding="utf-8") as f:
                f.write(text)
        except Exception as e:
            print("Sistem promptu diske yazilamadi:", e)

    def get_grounded_system_prompt(self, active_workspace=None):
        base_prompt = self.load_system_prompt()
        lang_code = self.get_effective_language()
        lang_name = "Turkish (Türkçe)" if lang_code == "tr" else "English"
        ws_dir = os.path.abspath(active_workspace) if active_workspace else os.path.abspath(self.get('default_workspace', '.'))

        runtime_directive = f"""

### DYNAMIC RUNTIME CONTEXT & ENVIRONMENT DIRECTIVES ###
- Current UI Interface Language: {lang_name}
- Active Working Directory: {ws_dir}
- Target Platform: Linux 64-bit (Native Desktop IDE with QWebEngine Preview & PTY Bash Terminal)
- CRITICAL: Communicate in {lang_name} for all thoughts, explanations, and answers unless the user explicitly requests another language!
"""
        return base_prompt.strip() + runtime_directive

settings = SettingsManager()
