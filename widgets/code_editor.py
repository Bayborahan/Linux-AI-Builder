import os
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QTabWidget, QApplication
)
from PyQt6.QtGui import QFont, QColor, QKeySequence, QShortcut
from PyQt6.QtCore import pyqtSignal, QTimer
from PyQt6.Qsci import (
    QsciScintilla, QsciLexerPython, QsciLexerCPP,
    QsciLexerHTML, QsciLexerCSS, QsciLexerJavaScript, QsciLexerJSON, QsciLexerBash
)
from core.settings_manager import settings
from core.i18n import i18n

EDITOR_THEMES = {
    "vscode_dark": {
        "paper": "#1e1e1e", "color": "#d4d4d4", "caret": "#38bdf8", "caret_line": "#282828",
        "margin_bg": "#1e1e1e", "margin_fg": "#858585", "keyword": "#569cd6", "string": "#ce9178",
        "comment": "#6a9955", "number": "#b5cea8", "operator": "#d4d4d4", "identifier": "#9cdcfe",
        "function": "#dcdcaa", "class": "#4ec9b0", "decorator": "#dcdcaa", "preprocessor": "#c586c0",
        "tag": "#569cd6", "attribute": "#9cdcfe", "css_property": "#9cdcfe", "css_value": "#ce9178"
    },
    "monokai": {
        "paper": "#272822", "color": "#f8f8f2", "caret": "#f92672", "caret_line": "#3e3d32",
        "margin_bg": "#272822", "margin_fg": "#75715e", "keyword": "#f92672", "string": "#e6db74",
        "comment": "#75715e", "number": "#ae81ff", "operator": "#f92672", "identifier": "#f8f8f2",
        "function": "#a6e22e", "class": "#66d9ef", "decorator": "#a6e22e", "preprocessor": "#66d9ef",
        "tag": "#f92672", "attribute": "#a6e22e", "css_property": "#66d9ef", "css_value": "#e6db74"
    },
    "one_dark": {
        "paper": "#282c34", "color": "#abb2bf", "caret": "#528bff", "caret_line": "#2c313a",
        "margin_bg": "#282c34", "margin_fg": "#5c6370", "keyword": "#c678dd", "string": "#98c379",
        "comment": "#5c6370", "number": "#d19a66", "operator": "#56b6c2", "identifier": "#e06c75",
        "function": "#61afef", "class": "#e5c07b", "decorator": "#61afef", "preprocessor": "#e5c07b",
        "tag": "#e06c75", "attribute": "#d19a66", "css_property": "#61afef", "css_value": "#98c379"
    },
    "github_light": {
        "paper": "#ffffff", "color": "#24292e", "caret": "#0366d6", "caret_line": "#f6f8fa",
        "margin_bg": "#f6f8fa", "margin_fg": "#959da5", "keyword": "#d73a49", "string": "#032f62",
        "comment": "#6a737d", "number": "#005cc5", "operator": "#d73a49", "identifier": "#24292e",
        "function": "#6f42c1", "class": "#6f42c1", "decorator": "#22863a", "preprocessor": "#d73a49",
        "tag": "#22863a", "attribute": "#6f42c1", "css_property": "#005cc5", "css_value": "#032f62"
    }
}

class QScintillaEditor(QsciScintilla):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._current_lexer = None  # C++ bellek temizliği (Garbage Collection) kalkanı
        self.current_theme = settings.get("editor_theme", "vscode_dark")
        self.font_size = settings.get("font_size_editor", 11)
        self.current_filename = ""

        self.setUtf8(True)
        self.setMarginType(0, QsciScintilla.MarginType.NumberMargin)
        self.setMarginWidth(0, "0000")
        self.setFolding(QsciScintilla.FoldStyle.BoxedTreeFoldStyle)
        self.setBraceMatching(QsciScintilla.BraceMatch.StrictBraceMatch)
        self.setAutoIndent(True)
        self.setIndentationsUseTabs(False)
        self.setTabWidth(4)

        self.indicatorDefine(QsciScintilla.IndicatorStyle.SquiggleIndicator, 0)
        self.setIndicatorForegroundColor(QColor("#ef4444"), 0)
        self.apply_theme(self.current_theme, self.font_size)

    def apply_theme(self, theme_name, font_size=None):
        if font_size:
            self.font_size = font_size
        self.current_theme = theme_name
        palette = EDITOR_THEMES.get(theme_name, EDITOR_THEMES["vscode_dark"])

        font = QFont("DejaVu Sans Mono", self.font_size)
        self.setFont(font)

        paper_col = QColor(palette["paper"])
        text_col = QColor(palette["color"])
        margin_bg = QColor(palette["margin_bg"])
        margin_fg = QColor(palette["margin_fg"])

        self.setPaper(paper_col)
        self.setColor(text_col)
        self.setCaretForegroundColor(QColor(palette["caret"]))
        self.setCaretWidth(2)
        self.setCaretLineVisible(True)
        self.setCaretLineBackgroundColor(QColor(palette["caret_line"]))
        self.setFoldMarginColors(margin_bg, margin_bg)
        self.setMarginsForegroundColor(margin_fg)
        self.setMarginsBackgroundColor(margin_bg)

        # SADECE var olan lexer renklendirilir; ASLA set_language_by_filename çağrılmaz!
        if self.lexer():
            self._style_lexer(self.lexer(), palette)

    def set_language_by_filename(self, filename):
        self.current_filename = filename
        ext = filename.split(".")[-1].lower() if "." in filename else ""
        font = QFont("DejaVu Sans Mono", self.font_size)
        palette = EDITOR_THEMES.get(self.current_theme, EDITOR_THEMES["vscode_dark"])

        lexer = None
        if ext in ("py", "pyw"):
            lexer = QsciLexerPython(self)
        elif ext in ("c", "cpp", "h", "hpp", "ino", "cs"):
            lexer = QsciLexerCPP(self)
        elif ext in ("html", "htm", "php", "phtml", "php3", "php4", "php5"):
            # PHP dosyaları QsciLexerHTML ile gömülü PHP blokları dahil renklendirilir
            lexer = QsciLexerHTML(self)
        elif ext == "css":
            lexer = QsciLexerCSS(self)
        elif ext in ("js", "ts", "jsx", "tsx"):
            lexer = QsciLexerJavaScript(self)
        elif ext == "json":
            lexer = QsciLexerJSON(self)
        elif ext in ("sh", "bash"):
            lexer = QsciLexerBash(self)

        self._current_lexer = lexer
        if lexer:
            lexer.setFont(font)
            self._style_lexer(lexer, palette)
            self.setLexer(lexer)
        else:
            self.setLexer(None)
            # ASLA apply_theme çağrılmaz! Döngü imkansız kılındı.

    def _style_lexer(self, lexer, palette):
        paper = QColor(palette["paper"])
        text = QColor(palette["color"])
        lexer.setDefaultPaper(paper)
        lexer.setDefaultColor(text)

        def set_s(style_id, hex_col):
            lexer.setColor(QColor(hex_col), style_id)
            lexer.setPaper(paper, style_id)

        if isinstance(lexer, QsciLexerPython):
            set_s(1, palette["comment"]); set_s(2, palette["number"]); set_s(3, palette["string"])
            set_s(4, palette["string"]); set_s(5, palette["keyword"]); set_s(8, palette["class"])
            set_s(9, palette["function"]); set_s(10, palette["operator"]); set_s(11, palette["identifier"])
        elif isinstance(lexer, (QsciLexerCPP, QsciLexerJavaScript)):
            set_s(1, palette["comment"]); set_s(2, palette["comment"]); set_s(4, palette["number"])
            set_s(5, palette["keyword"]); set_s(6, palette["string"]); set_s(9, palette["preprocessor"])
            set_s(10, palette["operator"]); set_s(11, palette["identifier"]); set_s(16, palette["class"])
        elif isinstance(lexer, QsciLexerHTML):
            set_s(1, palette["tag"]); set_s(3, palette["attribute"]); set_s(5, palette["number"])
            set_s(6, palette["string"]); set_s(9, palette["comment"])
            # Gömülü PHP / JS
            set_s(45, palette["number"]); set_s(47, palette["keyword"]); set_s(48, palette["string"])
        elif isinstance(lexer, QsciLexerCSS):
            set_s(1, palette["tag"]); set_s(2, palette["class"]); set_s(6, palette["attribute"])
            set_s(8, palette["string"]); set_s(9, palette["comment"])


class EditorTabContainer(QWidget):
    file_saved_signal = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.tab_bar = QTabWidget()
        self.tab_bar.setTabsClosable(True)
        self.tab_bar.setStyleSheet("""
            QTabBar::tab {
                background: #18181b; color: #94a3b8; padding: 6px 14px;
                border-right: 1px solid #27272a; border-top: 2px solid transparent;
            }
            QTabBar::tab:selected {
                background: #1e1e1e; color: #38bdf8;
                border-top: 2px solid #38bdf8; font-weight: bold;
            }
            QTabBar::tab:hover { background: #222226; color: #f1f5f9; }
        """)
        self.tab_bar.tabCloseRequested.connect(self._close_tab)
        self.tab_bar.currentChanged.connect(self._on_tab_changed)
        layout.addWidget(self.tab_bar)

        self.breadcrumb_bar = QWidget()
        self.breadcrumb_bar.setFixedHeight(28)
        self.breadcrumb_bar.setStyleSheet("background-color: #18181b; border-bottom: 1px solid #27272a; padding: 0 8px;")
        bc_layout = QHBoxLayout(self.breadcrumb_bar)
        bc_layout.setContentsMargins(8, 0, 8, 0)

        self.lbl_filepath = QLabel(i18n.t("no_file_selected"))
        self.lbl_filepath.setStyleSheet("color: #94a3b8; font-size: 11px; font-family: monospace;")
        bc_layout.addWidget(self.lbl_filepath)
        bc_layout.addStretch()

        self.btn_copy = QPushButton("📋 " + i18n.t("copy_code"))
        self.btn_copy.setStyleSheet("QPushButton { background: #252526; color: #e2e8f0; border: 1px solid #383838; border-radius: 4px; padding: 2px 8px; font-size: 10px; } QPushButton:hover { background: #323233; color: #fff; }")
        self.btn_copy.clicked.connect(self._copy_current_code)
        bc_layout.addWidget(self.btn_copy)
        layout.addWidget(self.breadcrumb_bar)

        self.editor = QScintillaEditor()
        layout.addWidget(self.editor, 1)

        self.open_files = {}
        self.current_active_path = ""

        self.save_shortcut = QShortcut(QKeySequence("Ctrl+S"), self)
        self.save_shortcut.activated.connect(self.save_current_file)

        settings.editor_theme_changed.connect(self.editor.apply_theme)
        i18n.language_changed.connect(self.retranslate_ui)

    def retranslate_ui(self):
        self.btn_copy.setText("📋 " + i18n.t("copy_code"))
        if not self.current_active_path:
            self.lbl_filepath.setText(i18n.t("no_file_selected"))

    def save_all_open_files(self):
        if self.current_active_path:
            self.save_current_file()

    def save_current_file(self):
        if self.current_active_path and os.path.exists(os.path.dirname(self.current_active_path)):
            content = self.editor.text()
            try:
                with open(self.current_active_path, "w", encoding="utf-8") as f:
                    f.write(content)
                self.file_saved_signal.emit(self.current_active_path)
            except Exception as e:
                print("Dosya kaydedilemedi:", e)

    def open_file(self, file_path):
        filename = os.path.basename(file_path)
        self.current_active_path = file_path
        self.lbl_filepath.setText(file_path)

        if file_path not in self.open_files:
            try:
                with open(file_path, "r", encoding="utf-8") as f:
                    content = f.read()
            except Exception as e:
                content = f"Dosya açılamadı: {e}"

            self.tab_bar.blockSignals(True)
            tab_idx = self.tab_bar.addTab(QWidget(), filename)
            self.open_files[file_path] = tab_idx
            self.tab_bar.setCurrentIndex(tab_idx)
            self.tab_bar.blockSignals(False)

            self.editor.setText(content)
            self.editor.set_language_by_filename(filename)
        else:
            self.tab_bar.setCurrentIndex(self.open_files[file_path])

    def update_live_stream_content(self, file_path, partial_content):
        filename = os.path.basename(file_path)
        self.current_active_path = file_path
        self.lbl_filepath.setText(f"⚡ Canlı Yazılıyor: {file_path}")

        if file_path not in self.open_files:
            self.tab_bar.blockSignals(True)
            tab_idx = self.tab_bar.addTab(QWidget(), filename)
            self.open_files[file_path] = tab_idx
            self.tab_bar.setCurrentIndex(tab_idx)
            self.tab_bar.blockSignals(False)
            self.editor.set_language_by_filename(filename)
        else:
            idx = self.open_files[file_path]
            if self.tab_bar.currentIndex() != idx:
                self.tab_bar.blockSignals(True)
                self.tab_bar.setCurrentIndex(idx)
                self.tab_bar.blockSignals(False)
                self.editor.set_language_by_filename(filename)

        self.editor.setText(partial_content)
        last_line = max(0, self.editor.lines() - 1)
        self.editor.setCursorPosition(last_line, 0)
        self.editor.ensureLineVisible(last_line)

    def goto_line(self, file_path, line_number):
        if file_path:
            self.open_file(file_path)
        if line_number > 0:
            target_line = line_number - 1
            self.editor.setCursorPosition(target_line, 0)
            self.editor.ensureLineVisible(target_line)
            self.editor.setCaretLineBackgroundColor(QColor("#1e3a8a"))
            QTimer.singleShot(1500, lambda: self.editor.setCaretLineBackgroundColor(QColor("#282828")))
            self.editor.setFocus()

    def _on_tab_changed(self, index):
        for path, idx in self.open_files.items():
            if idx == index:
                self.current_active_path = path
                self.lbl_filepath.setText(path)
                try:
                    with open(path, "r", encoding="utf-8") as f:
                        self.editor.setText(f.read())
                    self.editor.set_language_by_filename(os.path.basename(path))
                except Exception:
                    pass
                break

    def _close_tab(self, index):
        for path, idx in list(self.open_files.items()):
            if idx == index:
                del self.open_files[path]
                self.tab_bar.removeTab(index)
                break
        if self.tab_bar.count() == 0:
            self.close_all_tabs()

    def close_all_tabs(self):
        self.tab_bar.clear()
        self.open_files.clear()
        self.editor.clear()
        self.current_active_path = ""
        self.lbl_filepath.setText(i18n.t("no_file_selected"))

    def _copy_current_code(self):
        text = self.editor.text()
        if text:
            QApplication.clipboard().setText(text)
