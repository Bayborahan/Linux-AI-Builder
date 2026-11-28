import re
from PyQt6.QtWidgets import QColorDialog
from PyQt6.QtGui import QFont, QColor
from PyQt6.QtCore import pyqtSignal, Qt
from PyQt6.Qsci import (
    QsciScintilla, QsciLexerPython, QsciLexerCPP,
    QsciLexerHTML, QsciLexerCSS, QsciLexerJavaScript, QsciLexerJSON, QsciLexerBash,
    QsciLexerSQL, QsciLexerYAML, QsciLexerMarkdown, QsciAPIs
)
from core.settings_manager import settings
from widgets.editor.themes import EDITOR_THEMES, KEYWORDS_SET

class QScintillaEditor(QsciScintilla):
    color_picked_signal = pyqtSignal()
    cursor_position_changed = pyqtSignal(int, int)
    inline_ai_requested = pyqtSignal()
    find_requested = pyqtSignal()
    goto_line_requested = pyqtSignal()

    WORD_HIGHLIGHT_INDICATOR = 8

    def __init__(self, parent=None):
        super().__init__(parent)
        self.current_theme = settings.get("editor_theme", "vscode_dark")
        self.font_size = settings.get("font_size_editor", 11)
        self.current_filename = ""
        self.is_streaming_mode = False

        self.setUtf8(True)
        self.setAutoIndent(True)
        self.setIndentationsUseTabs(False)
        self.setTabWidth(4)
        self.setBackspaceUnindents(True)

        self.setIndentationGuides(True)
        self.setBraceMatching(QsciScintilla.BraceMatch.StrictBraceMatch)
        self.setMatchedBraceBackgroundColor(QColor("#0284c7"))
        self.setMatchedBraceForegroundColor(QColor("#ffffff"))
        self.setUnmatchedBraceBackgroundColor(QColor("#991b1b"))
        self.setUnmatchedBraceForegroundColor(QColor("#ffffff"))

        # Çoklu imleç desteği
        self.SendScintilla(2563, 1)
        self.SendScintilla(2565, 1)
        self.SendScintilla(2567, 1)
        self.SendScintilla(2608, 1)

        self.setAutoCompletionSource(QsciScintilla.AutoCompletionSource.AcsAll)
        self.setAutoCompletionThreshold(2)
        self.setAutoCompletionCaseSensitivity(False)
        self.setAutoCompletionReplaceWord(True)

        # =========================================================================
        # CANLI DIFF MARKER SİSTEMİ (KENARLIK + TAM SATIR ARKA PLANI)
        # =========================================================================
        self.setMarginType(1, QsciScintilla.MarginType.SymbolMargin)
        self.setMarginWidth(1, 12)
        self.setMarginSensitivity(1, False)
        # Margin 1 sadece Marker 1 ve Marker 2'yi (sol dikey şerit) gösterir (mask=6)
        self.SendScintilla(QsciScintilla.SCI_SETMARGINMASKN, 1, 6)

        # Marker 1: Sol Kenarlık Yeşil Şerit (Eklenen/Değişen)
        self.markerDefine(QsciScintilla.MarkerSymbol.FullRectangle, 1)
        self.setMarkerBackgroundColor(QColor("#10b981"), 1)
        self.setMarkerForegroundColor(QColor("#10b981"), 1)

        # Marker 2: Sol Kenarlık Kırmızı Şerit (Silinen/Eski)
        self.markerDefine(QsciScintilla.MarkerSymbol.FullRectangle, 2)
        self.setMarkerBackgroundColor(QColor("#ef4444"), 2)
        self.setMarkerForegroundColor(QColor("#ef4444"), 2)

        # Marker 3: Tam Satır Yeşil Arka Plan (Background - tüm kod satırını boyar)
        self.markerDefine(QsciScintilla.MarkerSymbol.Background, 3)
        self.setMarkerBackgroundColor(QColor("#065f46"), 3)
        self.SendScintilla(QsciScintilla.SCI_MARKERSETALPHA, 3, 70)

        # Marker 4: Tam Satır Kırmızı Arka Plan (Background - tüm kod satırını boyar)
        self.markerDefine(QsciScintilla.MarkerSymbol.Background, 4)
        self.setMarkerBackgroundColor(QColor("#7f1d1d"), 4)
        self.SendScintilla(QsciScintilla.SCI_MARKERSETALPHA, 4, 80)

        # Seçilen Kelime Eşleşmelerini Vurgulama İndikatörü (Indicator 8)
        self.indicatorDefine(QsciScintilla.IndicatorStyle.StraightBoxIndicator, self.WORD_HIGHLIGHT_INDICATOR)
        self.setIndicatorForegroundColor(QColor(56, 189, 248, 80), self.WORD_HIGHLIGHT_INDICATOR)
        self.setIndicatorOutlineColor(QColor(56, 189, 248, 180), self.WORD_HIGHLIGHT_INDICATOR)
        self.SendScintilla(QsciScintilla.SCI_INDICSETUNDER, self.WORD_HIGHLIGHT_INDICATOR, True)

        self.setFolding(QsciScintilla.FoldStyle.BoxedTreeFoldStyle)
        self.setMouseTracking(True)
        self.cursorPositionChanged.connect(self._on_pos_changed)
        self.selectionChanged.connect(self._highlight_word_occurrences)
        self.apply_theme(self.current_theme, self.font_size)

    def set_streaming_mode(self, active: bool):
        if self.is_streaming_mode == active:
            return
        self.is_streaming_mode = active
        if not active:
            self._highlight_word_occurrences()

    def append_stream_text(self, delta_text: str):
        if not delta_text:
            return
        raw = delta_text.encode("utf-8")
        self.SendScintilla(QsciScintilla.SCI_APPENDTEXT, len(raw), raw)

    def clear_diff_markers(self):
        for m in (1, 2, 3, 4):
            self.markerDeleteAll(m)

    def mark_line_added(self, line_idx):
        if line_idx >= 0:
            self.markerAdd(line_idx, 1)
            self.markerAdd(line_idx, 3)

    def mark_line_deleted(self, line_idx):
        if line_idx >= 0:
            self.markerAdd(line_idx, 2)
            self.markerAdd(line_idx, 4)

    def center_line(self, line_idx):
        """Belirtilen satıra sıçrar ve satırı editör ekranının ortasına hizalar."""
        total = max(1, self.lines())
        target = max(0, min(line_idx, total - 1))
        self.setCursorPosition(target, 0)
        lines_on_screen = max(1, self.SendScintilla(QsciScintilla.SCI_LINESONSCREEN))
        first_vis = max(0, target - (lines_on_screen // 2))
        self.SendScintilla(QsciScintilla.SCI_SETFIRSTVISIBLELINE, first_vis)
        self.ensureLineVisible(target)

    def _on_pos_changed(self, line, col):
        self.cursor_position_changed.emit(line + 1, col + 1)
        self._highlight_word_occurrences()

    def _highlight_word_occurrences(self):
        if self.is_streaming_mode:
            return
        text = self.text()
        total_bytes = len(text.encode("utf-8"))
        self.SendScintilla(QsciScintilla.SCI_SETINDICATORCURRENT, self.WORD_HIGHLIGHT_INDICATOR)
        self.SendScintilla(QsciScintilla.SCI_INDICATORCLEARRANGE, 0, total_bytes)

        word = self.selectedText().strip()
        if not word:
            line, col = self.getCursorPosition()
            word = self.wordAtLineIndex(line, col).strip()

        if not word or len(word) < 2 or not re.match(r'^[a-zA-Z_$][a-zA-Z0-9_$]*$', word):
            return

        if len(text) > 120000:
            return

        for m in re.finditer(rf'\b{re.escape(word)}\b', text):
            start_byte = len(text[:m.start()].encode("utf-8"))
            len_byte = len(word.encode("utf-8"))
            self.SendScintilla(QsciScintilla.SCI_INDICATORFILLRANGE, start_byte, len_byte)

    def toggle_comment_selection(self):
        """Ctrl + / ile seçili satırları veya aktif satırı yorum satırı yapar / kaldırır."""
        ext = self.current_filename.split(".")[-1].lower() if "." in self.current_filename else ""
        prefix = "#" if ext in ("py", "pyw", "sh", "bash", "yaml", "yml", "toml") else "//"

        if self.hasSelectedText():
            l_from, _, l_to, c_to = self.getSelection()
            if c_to == 0 and l_to > l_from:
                l_to -= 1
        else:
            l_from, _ = self.getCursorPosition()
            l_to = l_from

        self.beginUndoAction()
        all_commented = True
        for l in range(l_from, l_to + 1):
            line_txt = self.text(l).strip()
            if line_txt and not line_txt.startswith(prefix):
                all_commented = False
                break

        for l in range(l_from, l_to + 1):
            raw_line = self.text(l)
            if not raw_line.strip():
                continue
            if all_commented:
                idx = raw_line.find(prefix)
                if idx != -1:
                    rem_len = len(prefix) + (1 if raw_line[idx+len(prefix):idx+len(prefix)+1] == " " else 0)
                    self.setSelection(l, idx, l, idx + rem_len)
                    self.replaceSelectedText("")
            else:
                indent = len(raw_line) - len(raw_line.lstrip(" \t"))
                self.insertAt(f"{prefix} ", l, indent)
        self.endUndoAction()

    def mousePressEvent(self, event):
        # Ctrl + Tık ile #RRGGBB Hex renk kodlarını canlı seçiciyle değiştir
        if event.button() == Qt.MouseButton.LeftButton and (event.modifiers() & Qt.KeyboardModifier.ControlModifier):
            line, col = self.lineIndexFromPoint(event.pos())
            if line >= 0:
                line_text = self.text(line)
                for m in re.finditer(r'#[0-9a-fA-F]{3,6}\b', line_text):
                    if m.start() <= col <= m.end():
                        old_hex = m.group(0)
                        chosen = QColorDialog.getColor(QColor(old_hex), self, "Renk Seçici")
                        if chosen.isValid():
                            new_hex = chosen.name()
                            self.setSelection(line, m.start(), line, m.end())
                            self.replaceSelectedText(new_hex)
                            self.color_picked_signal.emit()
                        return
        super().mousePressEvent(event)

    def keyPressEvent(self, event):
        mods = event.modifiers()
        key = event.key()

        if key == Qt.Key.Key_K and (mods & Qt.KeyboardModifier.ControlModifier):
            self.inline_ai_requested.emit()
            event.accept()
            return

        if key == Qt.Key.Key_F and (mods & Qt.KeyboardModifier.ControlModifier):
            self.find_requested.emit()
            event.accept()
            return

        if key == Qt.Key.Key_G and (mods & Qt.KeyboardModifier.ControlModifier):
            self.goto_line_requested.emit()
            event.accept()
            return

        if key == Qt.Key.Key_Slash and (mods & Qt.KeyboardModifier.ControlModifier):
            self.toggle_comment_selection()
            event.accept()
            return

        if key == Qt.Key.Key_Space and (mods & Qt.KeyboardModifier.ControlModifier):
            self.autoCompleteFromAll()
            event.accept()
            return

        # Otomatik Parantez ve Tırnak Kapatma
        ch = event.text()
        pairs = {'(': ')', '{': '}', '[': ']', '"': '"', "'": "'", '`': '`'}
        if ch in pairs and not self.isReadOnly():
            if self.hasSelectedText():
                sel = self.selectedText()
                self.replaceSelectedText(f"{ch}{sel}{pairs[ch]}")
                return
            line, col = self.getCursorPosition()
            line_txt = self.text(line)
            next_ch = line_txt[col:col+1] if col < len(line_txt) else ""
            if ch in ('"', "'", '`') and next_ch == ch:
                self.setCursorPosition(line, col + 1)
                return
            if not next_ch or next_ch in " \t\r\n)]};,>":
                super().keyPressEvent(event)
                line_now, col_now = self.getCursorPosition()
                self.insertAt(pairs[ch], line_now, col_now)
                self.setCursorPosition(line_now, col_now)
                return

        super().keyPressEvent(event)

    def apply_theme(self, theme_name, font_size=None):
        if font_size is not None and font_size > 0:
            self.font_size = font_size
        self.current_theme = theme_name
        palette = EDITOR_THEMES.get(theme_name, EDITOR_THEMES["vscode_dark"])

        font = QFont("DejaVu Sans Mono", self.font_size)
        self.setFont(font)
        self.setMarginsFont(font)

        paper = QColor(palette["paper"])
        text = QColor(palette["color"])
        self.setPaper(paper)
        self.setColor(text)

        self.setCaretForegroundColor(QColor(palette["caret"]))
        self.setCaretWidth(2)
        self.setCaretLineVisible(True)
        self.setCaretLineBackgroundColor(QColor(palette["caret_line"]))

        guide_col = QColor(palette.get("indent_guide", "#333333"))
        self.setIndentationGuidesForegroundColor(guide_col)
        self.setIndentationGuidesBackgroundColor(paper)

        if self.lexer():
            self._style_lexer(self.lexer(), palette)
        elif self.current_filename:
            self.set_language_by_filename(self.current_filename)

        self._enforce_margin_colors(palette)

    def _enforce_margin_colors(self, palette):
        margin_bg = QColor(palette["margin_bg"])
        margin_fg = QColor(palette["margin_fg"])

        self.setMarginType(0, QsciScintilla.MarginType.NumberMargin)
        self.setMarginWidth(0, " 00000 ")
        self.setMarginsForegroundColor(margin_fg)
        self.setMarginsBackgroundColor(margin_bg)
        self.setFoldMarginColors(margin_bg, margin_bg)

        self.setMarginType(1, QsciScintilla.MarginType.SymbolMargin)
        self.setMarginWidth(1, 12)
        self.SendScintilla(QsciScintilla.SCI_SETMARGINMASKN, 1, 6)

        # Katlama (Fold) marjininden diff marker bitlerini temizle (sadece katlama ikonları görünsün)
        fold_mask = self.SendScintilla(QsciScintilla.SCI_GETMARGINMASKN, 2)
        self.SendScintilla(QsciScintilla.SCI_SETMARGINMASKN, 2, fold_mask & ~0x1E)

        col_ref_bg = margin_bg.red() | (margin_bg.green() << 8) | (margin_bg.blue() << 16)
        col_ref_fg = margin_fg.red() | (margin_fg.green() << 8) | (margin_fg.blue() << 16)
        self.SendScintilla(QsciScintilla.SCI_STYLESETBACK, QsciScintilla.STYLE_LINENUMBER, col_ref_bg)
        self.SendScintilla(QsciScintilla.SCI_STYLESETFORE, QsciScintilla.STYLE_LINENUMBER, col_ref_fg)

    def set_language_by_filename(self, filename):
        self.current_filename = filename
        ext = filename.split(".")[-1].lower() if "." in filename else ""
        palette = EDITOR_THEMES.get(self.current_theme, EDITOR_THEMES["vscode_dark"])

        lexer = None
        if ext in ("py", "pyw"): lexer = QsciLexerPython(self)
        elif ext in ("c", "cpp", "h", "hpp", "ino", "cs", "rs", "go"): lexer = QsciLexerCPP(self)
        elif ext in ("html", "htm", "php", "vue", "svelte"): lexer = QsciLexerHTML(self)
        elif ext in ("css", "scss", "less"): lexer = QsciLexerCSS(self)
        elif ext in ("js", "ts", "jsx", "tsx", "mjs"): lexer = QsciLexerJavaScript(self)
        elif ext == "json": lexer = QsciLexerJSON(self)
        elif ext in ("sh", "bash", "zsh"): lexer = QsciLexerBash(self)
        elif ext in ("yaml", "yml"): lexer = QsciLexerYAML(self)
        elif ext in ("md", "markdown"): lexer = QsciLexerMarkdown(self)
        elif ext == "sql": lexer = QsciLexerSQL(self)

        if lexer:
            apis = QsciAPIs(lexer)
            for kw in KEYWORDS_SET:
                apis.add(kw)
            apis.prepare()
            self._style_lexer(lexer, palette)
            self.setLexer(lexer)
        else:
            self.setLexer(None)

        self._enforce_margin_colors(palette)

    def _style_lexer(self, lexer, palette):
        paper = QColor(palette["paper"])
        text = QColor(palette["color"])
        font = QFont("DejaVu Sans Mono", self.font_size)
        bold_font = QFont("DejaVu Sans Mono", self.font_size, QFont.Weight.Bold)

        lexer.setDefaultPaper(paper)
        lexer.setDefaultColor(text)
        lexer.setDefaultFont(font)

        for i in range(135):
            lexer.setPaper(paper, i)
            lexer.setColor(text, i)
            lexer.setFont(font, i)

        def set_s(style_id, hex_col, is_bold=False):
            lexer.setColor(QColor(hex_col), style_id)
            lexer.setFont(bold_font if is_bold else font, style_id)

        if isinstance(lexer, QsciLexerJSON):
            set_s(0, palette["color"]); set_s(1, palette["number"]); set_s(2, palette["string"])
            set_s(3, palette["string"]); set_s(4, palette["identifier"], True); set_s(5, palette["decorator"])
            set_s(6, palette["comment"]); set_s(7, palette["comment"]); set_s(8, palette["operator"])
            set_s(11, palette["keyword"], True)

        elif isinstance(lexer, QsciLexerHTML):
            set_s(0, palette["color"]); set_s(1, palette["tag"], True); set_s(2, palette["tag"], True)
            set_s(3, palette["attribute"]); set_s(4, palette["attribute"]); set_s(5, palette["number"])
            set_s(6, palette["string"]); set_s(7, palette["string"]); set_s(8, palette["operator"])
            set_s(9, palette["comment"]); set_s(10, palette["keyword"], True); set_s(11, palette["tag"])
            set_s(12, palette["tag"]); set_s(13, palette["tag"]); set_s(18, palette["preprocessor"])
            set_s(19, palette["string"]); set_s(40, palette["keyword"], True); set_s(41, palette["identifier"])
            set_s(42, palette["comment"]); set_s(45, palette["string"]); set_s(47, palette["keyword"], True)
            set_s(55, palette["tag"]); set_s(56, palette["css_property"]); set_s(57, palette["css_value"])
            set_s(118, palette["keyword"], True); set_s(121, palette["keyword"], True); set_s(122, palette["identifier"])
            set_s(123, palette["string"]); set_s(124, palette["string"]); set_s(125, palette["number"])
            set_s(126, palette["comment"]); set_s(127, palette["comment"])

        elif isinstance(lexer, QsciLexerJavaScript):
            for i in (1, 2, 3, 15): set_s(i, palette["comment"])
            set_s(4, palette["number"]); set_s(5, palette["keyword"], True)
            for i in (6, 7, 12, 13, 14, 18): set_s(i, palette["string"])
            set_s(9, palette["preprocessor"]); set_s(10, palette["operator"])
            set_s(11, palette["identifier"]); set_s(16, palette["class"], True)
            set_s(19, palette["function"])

        elif isinstance(lexer, QsciLexerCPP):
            for i in (1, 2, 3, 15): set_s(i, palette["comment"])
            set_s(4, palette["number"]); set_s(5, palette["keyword"], True)
            for i in (6, 7): set_s(i, palette["string"])
            set_s(9, palette["preprocessor"], True); set_s(10, palette["operator"])
            set_s(11, palette["identifier"]); set_s(16, palette["class"], True)

        elif isinstance(lexer, QsciLexerPython):
            set_s(1, palette["comment"]); set_s(2, palette["number"])
            for i in (3, 4, 6, 7, 12, 13): set_s(i, palette["string"])
            set_s(5, palette["keyword"], True); set_s(8, palette["class"], True)
            set_s(9, palette["function"], True); set_s(10, palette["operator"])
            set_s(11, palette["identifier"]); set_s(14, palette["decorator"])

        elif isinstance(lexer, QsciLexerCSS):
            set_s(1, palette["tag"], True)
            for i in (2, 3): set_s(i, palette["class"], True)
            set_s(4, palette["operator"]); set_s(5, palette["identifier"])
            set_s(6, palette["css_property"]); set_s(7, palette["css_value"])
            set_s(8, palette["comment"]); set_s(9, palette["string"])
            for i in (13, 14): set_s(i, palette["string"])

        elif isinstance(lexer, QsciLexerBash):
            set_s(1, palette["operator"]); set_s(2, palette["comment"])
            set_s(3, palette["number"]); set_s(4, palette["keyword"], True)
            for i in (5, 6): set_s(i, palette["string"])
            set_s(7, palette["identifier"])

        elif isinstance(lexer, QsciLexerYAML):
            set_s(1, palette["comment"]); set_s(2, palette["identifier"], True)
            set_s(3, palette["number"]); set_s(4, palette["preprocessor"])
            set_s(5, palette["string"]); set_s(7, palette["keyword"], True)
            set_s(8, palette["operator"])
