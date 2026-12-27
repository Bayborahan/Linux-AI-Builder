import re
import difflib
from PyQt6.QtWidgets import (
    QColorDialog, QFrame, QHBoxLayout, QLabel, QPushButton, QToolTip
)
from PyQt6.QtGui import QFont, QColor, QCursor
from PyQt6.QtCore import pyqtSignal, Qt, QTimer, QPoint
from PyQt6.Qsci import (
    QsciScintilla, QsciLexerPython, QsciLexerCPP,
    QsciLexerHTML, QsciLexerCSS, QsciLexerJavaScript, QsciLexerJSON, QsciLexerBash,
    QsciLexerSQL, QsciLexerYAML, QsciLexerMarkdown, QsciAPIs
)
from core.settings_manager import settings
from core.i18n import i18n
from widgets.editor.themes import EDITOR_THEMES, KEYWORDS_SET

COLOR_LITERAL_RE = re.compile(
    r'(?P<hex>#[0-9a-fA-F]{8}\b|#[0-9a-fA-F]{6}\b|#[0-9a-fA-F]{4}\b|#[0-9a-fA-F]{3}\b)'
    r'|(?P<rgba>rgba\(\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*([0-9]*\.?[0-9]+%?)\s*\))'
    r'|(?P<rgb>rgb\(\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})\s*\))'
    r'|(?P<hsla>hsla\(\s*(\d{1,3})\s*,\s*(\d{1,3})%\s*,\s*(\d{1,3})%\s*,\s*([0-9]*\.?[0-9]+%?)\s*\))'
    r'|(?P<hsl>hsl\(\s*(\d{1,3})\s*,\s*(\d{1,3})%\s*,\s*(\d{1,3})%\s*\))',
    re.IGNORECASE,
)


def parse_color_literal(raw_text):
    """CSS/HTML/JS renk kodunu (HEX/RGB/RGBA/HSL/HSLA) (QColor, format_kind, has_alpha) olarak ayrıştırır."""
    if not raw_text:
        return None, None, False
    m = COLOR_LITERAL_RE.fullmatch(raw_text.strip())
    if not m:
        return None, None, False

    if m.group("hex"):
        h = m.group("hex")
        if len(h) == 4:  # #RGB
            r, g, b = int(h[1] * 2, 16), int(h[2] * 2, 16), int(h[3] * 2, 16)
            return QColor(r, g, b), "hex3", False
        if len(h) == 5:  # #RGBA
            r, g, b, a = int(h[1] * 2, 16), int(h[2] * 2, 16), int(h[3] * 2, 16), int(h[4] * 2, 16)
            return QColor(r, g, b, a), "hex4", True
        if len(h) == 7:  # #RRGGBB
            return QColor(h), "hex6", False
        if len(h) == 9:  # #RRGGBBAA
            r, g, b, a = int(h[1:3], 16), int(h[3:5], 16), int(h[5:7], 16), int(h[7:9], 16)
            return QColor(r, g, b, a), "hex8", True

    if m.group("rgba"):
        r, g, b = min(255, int(m.group(3))), min(255, int(m.group(4))), min(255, int(m.group(5)))
        a_str = m.group(6)
        a_f = (float(a_str[:-1]) / 100.0) if a_str.endswith("%") else float(a_str)
        a = max(0, min(255, int(round(a_f * 255))))
        return QColor(r, g, b, a), "rgba", True

    if m.group("rgb"):
        r, g, b = min(255, int(m.group(8))), min(255, int(m.group(9))), min(255, int(m.group(10)))
        return QColor(r, g, b), "rgb", False

    if m.group("hsla"):
        h_v, s_v, l_v = int(m.group(12)) % 360, min(100, int(m.group(13))), min(100, int(m.group(14)))
        a_str = m.group(15)
        a_f = (float(a_str[:-1]) / 100.0) if a_str.endswith("%") else float(a_str)
        a = max(0, min(255, int(round(a_f * 255))))
        c = QColor.fromHsl(h_v, int(round(s_v * 2.55)), int(round(l_v * 2.55)), a)
        return c, "hsla", True

    if m.group("hsl"):
        h_v, s_v, l_v = int(m.group(17)) % 360, min(100, int(m.group(18))), min(100, int(m.group(19)))
        c = QColor.fromHsl(h_v, int(round(s_v * 2.55)), int(round(l_v * 2.55)))
        return c, "hsl", False

    return None, None, False


def format_color_like(qcolor, fmt_kind):
    """Seçilen QColor değerini orijinal renk formatına geri çevirir."""
    if not qcolor or not qcolor.isValid():
        return ""
    r, g, b, a = qcolor.red(), qcolor.green(), qcolor.blue(), qcolor.alpha()
    if fmt_kind == "hex8" or fmt_kind == "hex4":
        return f"#{r:02x}{g:02x}{b:02x}{a:02x}"
    if fmt_kind == "rgb":
        return f"rgb({r}, {g}, {b})"
    if fmt_kind == "rgba":
        alpha_f = round(a / 255.0, 2)
        return f"rgba({r}, {g}, {b}, {alpha_f})"
    if fmt_kind == "hsl":
        h = max(0, qcolor.hslHue())
        s = int(round(qcolor.hslSaturation() / 2.55))
        l = int(round(qcolor.lightness() / 2.55))
        return f"hsl({h}, {s}%, {l}%)"
    if fmt_kind == "hsla":
        h = max(0, qcolor.hslHue())
        s = int(round(qcolor.hslSaturation() / 2.55))
        l = int(round(qcolor.lightness() / 2.55))
        alpha_f = round(a / 255.0, 2)
        return f"hsla({h}, {s}%, {l}%, {alpha_f})"
    return qcolor.name()


def find_color_literal_at_col(line_text, col):
    """Satırdaki belirli sütun konumundaki renk kodunu döndürür: (start, end, raw_text, QColor, fmt, has_alpha)."""
    if not line_text or col < 0:
        return None
    for m in COLOR_LITERAL_RE.finditer(line_text):
        if m.start() <= col <= m.end():
            raw = m.group(0)
            qcol, fmt, has_alpha = parse_color_literal(raw)
            if qcol and qcol.isValid():
                return (m.start(), m.end(), raw, qcol, fmt, has_alpha)
    return None


def compute_intraline_diff_ranges(orig_code, new_code):
    """
    Değiştirilen satır çiftleri içinde tam değişen karakter aralıklarını çıkarır.
    Döndürür: (left_ranges, right_ranges) — her biri [(line_idx, start_char, end_char), ...]
    """
    orig_lines = (orig_code or "").replace("\r\n", "\n").splitlines()
    new_lines = (new_code or "").replace("\r\n", "\n").splitlines()
    sm = difflib.SequenceMatcher(None, orig_lines, new_lines)
    left_ranges = []
    right_ranges = []

    for tag, alo, ahi, blo, bhi in sm.get_opcodes():
        if tag == "replace":
            pair_count = min(ahi - alo, bhi - blo)
            for k in range(pair_count):
                l_idx = alo + k
                r_idx = blo + k
                a_line = orig_lines[l_idx]
                b_line = new_lines[r_idx]
                c_sm = difflib.SequenceMatcher(None, a_line, b_line)
                for c_tag, ca1, ca2, cb1, cb2 in c_sm.get_opcodes():
                    if c_tag in ("replace", "delete") and ca2 > ca1:
                        left_ranges.append((l_idx, ca1, ca2))
                    if c_tag in ("replace", "insert") and cb2 > cb1:
                        right_ranges.append((r_idx, cb1, cb2))
    return left_ranges, right_ranges


class ColorHoverPopup(QFrame):
    """Fare renk kodunun üzerine geldiğinde açılan şık önizleme ve tek tıkla renk seçici balonu."""
    pick_requested = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(
            parent,
            Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowDoesNotAcceptFocus,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setObjectName("colorHoverPopup")
        self.setStyleSheet("""
            QFrame#colorHoverPopup {
                background: #18181b;
                border: 1px solid #3f3f46;
                border-radius: 7px;
            }
        """)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(6, 4, 6, 4)
        layout.setSpacing(6)

        self.swatch_btn = QPushButton()
        self.swatch_btn.setFixedSize(18, 18)
        self.swatch_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.swatch_btn.clicked.connect(self.pick_requested.emit)
        layout.addWidget(self.swatch_btn)

        self.lbl_code = QLabel()
        self.lbl_code.setStyleSheet("color: #f1f5f9; font-family: monospace; font-size: 11px; font-weight: bold; border: none; background: transparent;")
        layout.addWidget(self.lbl_code)

        self.btn_pick = QPushButton(i18n.t("color_picker_change"))
        self.btn_pick.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_pick.setStyleSheet("""
            QPushButton {
                background: #2563eb; color: #ffffff; border: none;
                border-radius: 4px; padding: 2px 7px; font-size: 10px; font-weight: bold;
            }
            QPushButton:hover { background: #1d4ed8; }
        """)
        self.btn_pick.clicked.connect(self.pick_requested.emit)
        layout.addWidget(self.btn_pick)

    def show_color(self, qcolor, raw_text, global_pos):
        r, g, b, a = qcolor.red(), qcolor.green(), qcolor.blue(), qcolor.alpha()
        self.swatch_btn.setStyleSheet(
            f"background: rgba({r}, {g}, {b}, {a}); border: 1px solid #cbd5e1; border-radius: 4px;"
        )
        self.lbl_code.setText(raw_text)
        self.btn_pick.setText(i18n.t("color_picker_change"))
        self.adjustSize()
        self.move(global_pos.x() + 8, max(8, global_pos.y() - self.height() - 10))
        self.show()


class QScintillaEditor(QsciScintilla):
    color_picked_signal = pyqtSignal()
    cursor_position_changed = pyqtSignal(int, int)
    inline_ai_requested = pyqtSignal()
    find_requested = pyqtSignal()
    goto_line_requested = pyqtSignal()

    WORD_HIGHLIGHT_INDICATOR = 8
    DIFF_ADD_WORD_INDICATOR = 9
    DIFF_DEL_WORD_INDICATOR = 10
    DIAGNOSTIC_INDICATOR = 11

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

        # Satır İçi Kelime Bazlı Diff İndikatörleri (Indicator 9: Yeşil, Indicator 10: Kırmızı)
        self.indicatorDefine(QsciScintilla.IndicatorStyle.StraightBoxIndicator, self.DIFF_ADD_WORD_INDICATOR)
        self.setIndicatorForegroundColor(QColor(16, 185, 129, 130), self.DIFF_ADD_WORD_INDICATOR)
        self.setIndicatorOutlineColor(QColor(52, 211, 153, 190), self.DIFF_ADD_WORD_INDICATOR)
        self.SendScintilla(QsciScintilla.SCI_INDICSETUNDER, self.DIFF_ADD_WORD_INDICATOR, True)

        self.indicatorDefine(QsciScintilla.IndicatorStyle.StraightBoxIndicator, self.DIFF_DEL_WORD_INDICATOR)
        self.setIndicatorForegroundColor(QColor(239, 68, 68, 135), self.DIFF_DEL_WORD_INDICATOR)
        self.setIndicatorOutlineColor(QColor(248, 113, 113, 195), self.DIFF_DEL_WORD_INDICATOR)
        self.SendScintilla(QsciScintilla.SCI_INDICSETUNDER, self.DIFF_DEL_WORD_INDICATOR, True)

        # Teşhis (Sentaks Hatası) Dalgalı Kırmızı Alt Çizgi (Indicator 11)
        self.indicatorDefine(QsciScintilla.IndicatorStyle.SquiggleIndicator, self.DIAGNOSTIC_INDICATOR)
        self.setIndicatorForegroundColor(QColor("#ef4444"), self.DIAGNOSTIC_INDICATOR)

        # Hover Renk Önizleme Balonu & Teşhis Haritası
        self._diagnostic_messages = {}  # line_0based -> list[str]
        self._hovered_color_ctx = None  # (line, start, end, raw, qcol, fmt, has_alpha)
        self._hover_mouse_pos = None
        self._color_popup = ColorHoverPopup(self)
        self._color_popup.pick_requested.connect(self._open_hovered_color_picker)

        self._hover_timer = QTimer(self)
        self._hover_timer.setSingleShot(True)
        self._hover_timer.setInterval(200)
        self._hover_timer.timeout.connect(self._on_hover_timeout)

        self._popup_hide_timer = QTimer(self)
        self._popup_hide_timer.setSingleShot(True)
        self._popup_hide_timer.setInterval(260)
        self._popup_hide_timer.timeout.connect(self._hide_color_popup_if_outside)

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
        self.clear_word_diff_indicators()

    def clear_word_diff_indicators(self):
        total_bytes = self.length()
        if total_bytes <= 0:
            return
        for ind in (self.DIFF_ADD_WORD_INDICATOR, self.DIFF_DEL_WORD_INDICATOR):
            self.SendScintilla(QsciScintilla.SCI_SETINDICATORCURRENT, ind)
            self.SendScintilla(QsciScintilla.SCI_INDICATORCLEARRANGE, 0, total_bytes)

    def highlight_word_diff_ranges(self, ranges, is_added=True):
        """[(line_idx, start_char, end_char), ...] aralıklarını parlak kelime-diff vurgusuyla işaretler."""
        ind = self.DIFF_ADD_WORD_INDICATOR if is_added else self.DIFF_DEL_WORD_INDICATOR
        self.SendScintilla(QsciScintilla.SCI_SETINDICATORCURRENT, ind)
        total_lines = self.lines()
        for line_idx, start_c, end_c in ranges:
            if line_idx < 0 or line_idx >= total_lines or end_c <= start_c:
                continue
            line_text = self.text(line_idx)
            line_pos = self.SendScintilla(QsciScintilla.SCI_POSITIONFROMLINE, line_idx)
            start_byte = line_pos + len(line_text[:start_c].encode("utf-8"))
            len_byte = len(line_text[start_c:end_c].encode("utf-8"))
            if len_byte > 0:
                self.SendScintilla(QsciScintilla.SCI_INDICATORFILLRANGE, start_byte, len_byte)

    def clear_diagnostics(self):
        self._diagnostic_messages.clear()
        total_bytes = self.length()
        if total_bytes > 0:
            self.SendScintilla(QsciScintilla.SCI_SETINDICATORCURRENT, self.DIAGNOSTIC_INDICATOR)
            self.SendScintilla(QsciScintilla.SCI_INDICATORCLEARRANGE, 0, total_bytes)

    def set_diagnostics(self, issues):
        """Sentaks/teşhis hatalarını ilgili satırlarda kırmızı dalgalı alt çizgi olarak gösterir."""
        self.clear_diagnostics()
        if not issues:
            return
        total_lines = self.lines()
        self.SendScintilla(QsciScintilla.SCI_SETINDICATORCURRENT, self.DIAGNOSTIC_INDICATOR)
        for iss in issues:
            line_1based = int(iss.get("line", 1) or 1)
            line_idx = max(0, min(line_1based - 1, max(0, total_lines - 1)))
            msg = str(iss.get("message", "")).strip()
            if msg:
                self._diagnostic_messages.setdefault(line_idx, []).append(msg)
            if line_idx < total_lines:
                raw_line = self.text(line_idx).rstrip("\r\n")
                stripped = raw_line.lstrip(" \t")
                lead_chars = len(raw_line) - len(stripped)
                line_pos = self.SendScintilla(QsciScintilla.SCI_POSITIONFROMLINE, line_idx)
                start_byte = line_pos + len(raw_line[:lead_chars].encode("utf-8"))
                span_bytes = len(stripped.encode("utf-8")) or max(1, len(raw_line.encode("utf-8")))
                self.SendScintilla(QsciScintilla.SCI_INDICATORFILLRANGE, start_byte, span_bytes)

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

        for m in re.finditer(rf'(?<![a-zA-Z0-9_$]){re.escape(word)}(?![a-zA-Z0-9_$])', text):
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

    def _apply_picked_color(self, line, start_col, end_col, old_qcol, fmt_kind, has_alpha):
        opts = QColorDialog.ColorDialogOption.ShowAlphaChannel if has_alpha else QColorDialog.ColorDialogOption(0)
        chosen = QColorDialog.getColor(old_qcol, self, i18n.t("color_picker_title"), opts)
        if chosen.isValid():
            new_str = format_color_like(chosen, fmt_kind)
            if new_str:
                self.setSelection(line, start_col, line, end_col)
                self.replaceSelectedText(new_str)
                self.color_picked_signal.emit()

    def _open_hovered_color_picker(self):
        ctx = self._hovered_color_ctx
        self._color_popup.hide()
        if not ctx or self.isReadOnly():
            return
        line, start_c, end_c, _raw, qcol, fmt, has_alpha = ctx
        self._apply_picked_color(line, start_c, end_c, qcol, fmt, has_alpha)

    def _hide_color_popup_if_outside(self):
        if not self._color_popup.isVisible():
            return
        gpos = QCursor.pos()
        if not self._color_popup.geometry().adjusted(-6, -6, 6, 14).contains(gpos):
            self._color_popup.hide()

    def _line_col_from_point(self, pos):
        """QPoint koordinatını Scintilla (line, col) çiftine güvenle dönüştürür."""
        try:
            byte_pos = self.SendScintilla(QsciScintilla.SCI_POSITIONFROMPOINTCLOSE, int(pos.x()), int(pos.y()))
            if byte_pos is None or byte_pos < 0:
                return -1, -1
            return self.lineIndexFromPosition(byte_pos)
        except Exception:
            return -1, -1

    def _on_hover_timeout(self):
        if self.is_streaming_mode or not self._hover_mouse_pos:
            return
        pos = self._hover_mouse_pos
        line, col = self._line_col_from_point(pos)
        if line < 0:
            self._color_popup.hide()
            return

        # 1. Hatalı satır ise teşhis ipucunu (tooltip) göster
        if line in self._diagnostic_messages:
            msgs = "\n".join(f"• {m}" for m in self._diagnostic_messages[line][:4])
            QToolTip.showText(self.mapToGlobal(pos), msgs, self)

        # 2. Renk kodu üzerindeyse canlı önizleme & seçici balonunu göster
        line_text = self.text(line)
        hit = find_color_literal_at_col(line_text, col)
        if hit:
            start_c, end_c, raw, qcol, fmt, has_alpha = hit
            self._hovered_color_ctx = (line, start_c, end_c, raw, qcol, fmt, has_alpha)
            self._color_popup.show_color(qcol, raw, self.mapToGlobal(pos))
        else:
            self._popup_hide_timer.start()

    def mouseMoveEvent(self, event):
        if not self.is_streaming_mode:
            self._hover_mouse_pos = event.pos()
            self._hover_timer.start()
            if self._color_popup.isVisible():
                line, col = self._line_col_from_point(event.pos())
                if line < 0 or not find_color_literal_at_col(self.text(line), col):
                    self._popup_hide_timer.start()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        self._hover_timer.stop()
        self._popup_hide_timer.start()
        super().leaveEvent(event)

    def wheelEvent(self, event):
        self._color_popup.hide()
        super().wheelEvent(event)

    def mousePressEvent(self, event):
        self._color_popup.hide()
        # Ctrl + Tık ile HEX / RGB / RGBA / HSL renk kodlarını canlı seçiciyle değiştir
        if event.button() == Qt.MouseButton.LeftButton and (event.modifiers() & Qt.KeyboardModifier.ControlModifier):
            line, col = self._line_col_from_point(event.pos())
            if line >= 0 and not self.isReadOnly():
                hit = find_color_literal_at_col(self.text(line), col)
                if hit:
                    start_c, end_c, _raw, qcol, fmt, has_alpha = hit
                    self._apply_picked_color(line, start_c, end_c, qcol, fmt, has_alpha)
                    return
        super().mousePressEvent(event)

    def _select_next_occurrence(self):
        """Ctrl+D: İmleçteki kelimeyi seçer; zaten seçiliyse bir sonraki eşleşmeyi çoklu imlece ekler."""
        if not self.hasSelectedText():
            line, col = self.getCursorPosition()
            word = self.wordAtLineIndex(line, col).strip()
            if not word:
                return
            line_text = self.text(line)
            for m in re.finditer(rf'(?<![a-zA-Z0-9_$]){re.escape(word)}(?![a-zA-Z0-9_$])', line_text):
                if m.start() <= col <= m.end():
                    self.setSelection(line, m.start(), line, m.end())
                    return
            return

        sel_text = self.selectedText()
        if not sel_text or "\n" in sel_text:
            return

        full_text = self.text()
        full_bytes = full_text.encode("utf-8")
        sel_bytes = sel_text.encode("utf-8")
        n_sels = self.SendScintilla(QsciScintilla.SCI_GETSELECTIONS)
        existing = set()
        main_sel = self.SendScintilla(QsciScintilla.SCI_GETMAINSELECTION)
        anchor_end = 0
        for s_idx in range(n_sels):
            a = self.SendScintilla(QsciScintilla.SCI_GETSELECTIONNSTART, s_idx)
            b = self.SendScintilla(QsciScintilla.SCI_GETSELECTIONNEND, s_idx)
            existing.add((a, b))
            if s_idx == main_sel:
                anchor_end = b

        # Ana seçimden ileriye doğru, gerekirse başa sararak henüz seçilmemiş ilk eşleşmeyi bul
        search_pos = anchor_end
        wrapped = False
        while True:
            next_pos = full_bytes.find(sel_bytes, search_pos)
            if next_pos == -1:
                if wrapped:
                    break
                wrapped = True
                search_pos = 0
                continue
            cand = (next_pos, next_pos + len(sel_bytes))
            if cand not in existing:
                self.SendScintilla(QsciScintilla.SCI_ADDSELECTION, cand[1], cand[0])
                break
            search_pos = cand[1]
            if wrapped and search_pos >= anchor_end:
                break

    def _move_selected_lines(self, direction):
        """Alt+Yukarı / Alt+Aşağı: Aktif satırı veya seçili bloğu bir satır yukarı/aşağı taşır."""
        if self.isReadOnly():
            return
        total = self.lines()
        if total < 2:
            return
        if self.hasSelectedText():
            l_from, _, l_to, c_to = self.getSelection()
            if c_to == 0 and l_to > l_from:
                l_to -= 1
        else:
            l_from, _ = self.getCursorPosition()
            l_to = l_from

        if direction < 0 and l_from == 0:
            return
        if direction > 0 and l_to >= total - 1:
            return

        eol = "\r\n" if "\r\n" in self.text(l_from) else "\n"
        first_vis = self.firstVisibleLine()
        block_lines = [self.text(i).rstrip("\r\n") for i in range(l_from, l_to + 1)]

        self.beginUndoAction()
        if direction < 0:
            swap_line = self.text(l_from - 1).rstrip("\r\n")
            replacement = eol.join(block_lines + [swap_line])
            last_len = len(self.text(l_to).rstrip("\r\n"))
            self.setSelection(l_from - 1, 0, l_to, last_len)
            self.replaceSelectedText(replacement)
            new_from, new_to = l_from - 1, l_to - 1
        else:
            swap_line = self.text(l_to + 1).rstrip("\r\n")
            replacement = eol.join([swap_line] + block_lines)
            last_len = len(self.text(l_to + 1).rstrip("\r\n"))
            self.setSelection(l_from, 0, l_to + 1, last_len)
            self.replaceSelectedText(replacement)
            new_from, new_to = l_from + 1, l_to + 1

        self.setSelection(new_from, 0, new_to, len(block_lines[-1]))
        self.endUndoAction()
        self.SendScintilla(QsciScintilla.SCI_SETFIRSTVISIBLELINE, first_vis)

    def _duplicate_selected_lines(self):
        """Ctrl+Shift+D: Aktif satırı veya seçili bloğu hemen altına çoğaltır."""
        if self.isReadOnly():
            return
        if self.hasSelectedText():
            l_from, _, l_to, c_to = self.getSelection()
            if c_to == 0 and l_to > l_from:
                l_to -= 1
        else:
            l_from, _ = self.getCursorPosition()
            l_to = l_from

        eol = "\r\n" if "\r\n" in self.text(l_from) else "\n"
        block_lines = [self.text(i).rstrip("\r\n") for i in range(l_from, l_to + 1)]
        end_col = len(block_lines[-1])

        self.beginUndoAction()
        self.insertAt(eol + eol.join(block_lines), l_to, end_col)
        new_from = l_to + 1
        new_to = new_from + len(block_lines) - 1
        self.setSelection(new_from, 0, new_to, len(block_lines[-1]))
        self.endUndoAction()

    def keyPressEvent(self, event):
        if self._color_popup.isVisible():
            self._color_popup.hide()
            self._hovered_color_ctx = None
        mods = event.modifiers()
        key = event.key()

        if key == Qt.Key.Key_D and (mods & Qt.KeyboardModifier.ControlModifier) and (mods & Qt.KeyboardModifier.ShiftModifier):
            self._duplicate_selected_lines()
            event.accept()
            return

        if key == Qt.Key.Key_D and (mods & Qt.KeyboardModifier.ControlModifier):
            self._select_next_occurrence()
            event.accept()
            return

        if key == Qt.Key.Key_Up and (mods & Qt.KeyboardModifier.AltModifier):
            self._move_selected_lines(-1)
            event.accept()
            return

        if key == Qt.Key.Key_Down and (mods & Qt.KeyboardModifier.AltModifier):
            self._move_selected_lines(1)
            event.accept()
            return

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

        # Otomatik Parantez ve Tırnak Kapatma (yalnızca tek imleçte, tek geri-alma adımıyla)
        ch = event.text()
        pairs = {'(': ')', '{': '}', '[': ']', '"': '"', "'": "'", '`': '`'}
        n_sels = self.SendScintilla(QsciScintilla.SCI_GETSELECTIONS)
        if ch in pairs and not self.isReadOnly() and n_sels <= 1:
            if self.hasSelectedText():
                sel = self.selectedText()
                self.beginUndoAction()
                self.replaceSelectedText(f"{ch}{sel}{pairs[ch]}")
                self.endUndoAction()
                return
            line, col = self.getCursorPosition()
            line_txt = self.text(line)
            next_ch = line_txt[col:col+1] if col < len(line_txt) else ""
            if ch in ('"', "'", '`') and next_ch == ch:
                self.setCursorPosition(line, col + 1)
                return
            if not next_ch or next_ch in " \t\r\n)]};,>":
                self.beginUndoAction()
                super().keyPressEvent(event)
                line_now, col_now = self.getCursorPosition()
                self.insertAt(pairs[ch], line_now, col_now)
                self.setCursorPosition(line_now, col_now)
                self.endUndoAction()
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

        old_lexer = self.lexer()
        if lexer:
            apis = QsciAPIs(lexer)
            for kw in KEYWORDS_SET:
                apis.add(kw)
            apis.prepare()
            self._style_lexer(lexer, palette)
            self.setLexer(lexer)
        else:
            self.setLexer(None)
        if old_lexer is not None and old_lexer is not lexer:
            old_lexer.deleteLater()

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

        elif isinstance(lexer, QsciLexerSQL):
            for i in (1, 2, 3, 15): set_s(i, palette["comment"])
            set_s(4, palette["number"]); set_s(5, palette["keyword"], True)
            for i in (6, 7): set_s(i, palette["string"])
            set_s(10, palette["operator"]); set_s(11, palette["identifier"])
            set_s(16, palette["function"], True); set_s(19, palette["class"], True)

        elif isinstance(lexer, QsciLexerMarkdown):
            for i in (2, 3, 4, 5): set_s(i, palette["keyword"], True)
            for i in (6, 7, 8, 9, 10, 11, 12, 13): set_s(i, palette["tag"], True)
            set_s(14, palette["operator"]); set_s(15, palette["comment"])
            for i in (16, 17, 18): set_s(i, palette["string"])
            for i in (19, 20, 21, 22): set_s(i, palette["function"])
