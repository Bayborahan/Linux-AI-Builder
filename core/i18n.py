import json
import os
from PyQt6.QtCore import QObject, pyqtSignal

class I18n(QObject):
    language_changed = pyqtSignal(str)

    def __init__(self, default_lang="tr"):
        super().__init__()
        self.current_lang = default_lang
        self.translations = {}
        self.load_translations()

    def load_translations(self):
        base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        lang_dir = os.path.join(base_dir, "lang")
        for lang_file in ["tr.json", "en.json"]:
            path = os.path.join(lang_dir, lang_file)
            code = lang_file.split(".")[0]
            if os.path.exists(path):
                try:
                    with open(path, "r", encoding="utf-8") as f:
                        self.translations[code] = json.load(f)
                except Exception:
                    pass

    def set_language(self, lang_code):
        if lang_code in self.translations and self.current_lang != lang_code:
            self.current_lang = lang_code
            self.language_changed.emit(lang_code)

    def t(self, key, fallback=""):
        return self.translations.get(self.current_lang, {}).get(key, fallback or key)

i18n = I18n()
