import json
import os
import sys
from PyQt6.QtCore import QObject, pyqtSignal

KNOWN_LANG_NAMES = {
    "tr": "Türkçe (TR)",
    "en": "English (EN)",
    "de": "Deutsch (DE)",
    "fr": "Français (FR)",
    "es": "Español (ES)",
    "ru": "Русский (RU)",
    "it": "Italiano (IT)",
    "zh": "中文 (ZH)",
    "ja": "日本語 (JA)",
    "pt": "Português (PT)",
    "az": "Azərbaycan (AZ)",
    "ar": "العربية (AR)",
    "nl": "Nederlands (NL)",
    "pl": "Polski (PL)"
}

class I18n(QObject):
    language_changed = pyqtSignal(str)

    def __init__(self, default_lang="tr"):
        super().__init__()
        self.current_lang = default_lang
        self.translations = {}
        self.load_translations()

    def load_translations(self):
        if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
            base_dir = sys._MEIPASS
        else:
            base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        lang_dir = os.path.join(base_dir, "lang")
        if os.path.exists(lang_dir) and os.path.isdir(lang_dir):
            for fname in os.listdir(lang_dir):
                if fname.endswith(".json"):
                    code = fname[:-5].lower()
                    path = os.path.join(lang_dir, fname)
                    try:
                        with open(path, "r", encoding="utf-8") as f:
                            self.translations[code] = json.load(f)
                    except Exception as e:
                        print(f"Dil dosyası okunamadı ({fname}):", e)

    def get_available_languages(self):
        """lang/ klasöründeki tüm geçerli dilleri dinamik olarak listeler."""
        self.load_translations()
        langs = []
        for code in sorted(self.translations.keys()):
            name = KNOWN_LANG_NAMES.get(code, f"{code.upper()} ({code})")
            langs.append((code, name))
        return langs

    def set_language(self, lang_code):
        if lang_code in self.translations and self.current_lang != lang_code:
            self.current_lang = lang_code
            self.language_changed.emit(lang_code)

    def t(self, key, fallback=""):
        return self.translations.get(self.current_lang, {}).get(key, fallback or key)

i18n = I18n()
