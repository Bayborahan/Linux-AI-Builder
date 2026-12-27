import re
from PyQt6.QtWidgets import QWidget
from PyQt6.QtGui import QColor, QPainter, QPen
from PyQt6.QtCore import Qt, QRect, QTimer
from PyQt6.Qsci import QsciScintilla
from core.settings_manager import settings
from widgets.editor.themes import EDITOR_THEMES, KEYWORDS_SET

class CodeMinimap(QWidget):
    def __init__(self, editor, parent=None):
        super().__init__(parent)
        self.editor = editor
        self.setFixedWidth(88)
        self.setMouseTracking(True)
        self.is_hovered = False
        self.is_dragging = False
        self.is_streaming_mode = False
        self.line_tokens_cache = []
        self.matched_word_lines = set()

        # Monaco Piksel Oranı: 2px çizgi yüksekliği + 2px boşluk = 4px satır adımı
        self.line_pitch = 4
        self.bar_height = 2
        self.current_filename = ""
        self.current_theme = settings.get("editor_theme", "vscode_dark")

        # Canlı kod akışında (30+ t/s) CPU'yu yormamak için 50ms Debounce Timer
        self._rebuild_timer = QTimer(self)
        self._rebuild_timer.setSingleShot(True)
        self._rebuild_timer.setInterval(50)
        self._rebuild_timer.timeout.connect(self._rebuild_cache)

        self.editor.textChanged.connect(lambda: self._rebuild_timer.start())
        self.editor.verticalScrollBar().valueChanged.connect(lambda _: self.update())
        self.editor.cursorPositionChanged.connect(lambda _l, _c: self._on_cursor_or_selection_changed())
        self.editor.selectionChanged.connect(self._on_cursor_or_selection_changed)

    def set_filename(self, filename):
        self.current_filename = filename
        self._rebuild_cache()

    def set_streaming_mode(self, active: bool):
        self.is_streaming_mode = active
        self._rebuild_timer.setInterval(180 if active else 50)
        if not active:
            self._rebuild_timer.start()

    def update_theme(self, theme_name):
        self.current_theme = theme_name
        self.update()

    def _on_cursor_or_selection_changed(self):
        if self.is_streaming_mode:
            return
        self.matched_word_lines.clear()
        word = self.editor.selectedText().strip()
        if not word:
            line, col = self.editor.getCursorPosition()
            word = self.editor.wordAtLineIndex(line, col).strip()

        if word and len(word) >= 2 and re.match(r'^[a-zA-Z_$][a-zA-Z0-9_$]*$', word):
            raw_text = self.editor.text()
            if len(raw_text) < 100000:
                pat = re.compile(rf'(?<![a-zA-Z0-9_$]){re.escape(word)}(?![a-zA-Z0-9_$])')
                for idx, l_str in enumerate(raw_text.splitlines()[:3500]):
                    if pat.search(l_str):
                        self.matched_word_lines.add(idx)
        self.update()

    def _rebuild_cache(self):
        text = self.editor.text()
        lines = text.splitlines()
        self.line_tokens_cache = []

        ext = self.current_filename.split('.')[-1].lower() if '.' in self.current_filename else ''
        token_regex = re.compile(r'([a-zA-Z_$][a-zA-Z0-9_$-]*|0x[0-9a-fA-F]+|\d+|"[^"]*"|\'[^\']*\'|`[^`]*`|<\/?[a-zA-Z0-9_-]+|\S)')

        for line in lines[:3500]:
            if not line.strip():
                self.line_tokens_cache.append([])
                continue

            stripped = line.strip()
            is_line_comment = stripped.startswith(("//", "/*", "*", "#", "<!--", "--"))
            indent = len(line) - len(line.lstrip(' '))
            base_x = min(18, int(indent * 1.2))

            line_items = []
            prev_end_x = base_x

            for match in token_regex.finditer(line):
                token = match.group(0)
                start_col = match.start()

                calc_x = base_x + int((start_col - indent) * 0.95)
                actual_x = max(calc_x, prev_end_x + 3)
                bar_w = max(2, min(22, int(len(token) * 1.05)))
                prev_end_x = actual_x + bar_w

                if is_line_comment:
                    t_type = "comment"
                elif token.startswith(('"', "'", "`")):
                    t_type = "string"
                elif token.isdigit() or token.startswith("0x"):
                    t_type = "number"
                elif ext in ("html", "htm", "php", "xml") and (token.startswith("<") or token.startswith("</")):
                    t_type = "tag"
                elif ext in ("html", "htm", "php") and "=" in line and token in line.split("=")[0]:
                    t_type = "attribute"
                elif ext == "css" and ":" in line and token in line.split(":")[0]:
                    t_type = "css_property"
                elif token in KEYWORDS_SET or token.startswith("<?"):
                    t_type = "keyword"
                elif token.startswith("$"):
                    t_type = "variable"
                elif token[0].isupper() and len(token) > 1:
                    t_type = "class"
                else:
                    t_type = "default"

                line_items.append((actual_x, bar_w, t_type))

            self.line_tokens_cache.append(line_items)

        self.update()

    def enterEvent(self, event):
        self.is_hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.is_hovered = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.is_dragging = True
            self._scroll_editor_to_pos(event.pos().y())

    def mouseMoveEvent(self, event):
        if self.is_dragging:
            self._scroll_editor_to_pos(event.pos().y())
        else:
            self.update()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.is_dragging = False
            self.update()

    def _scroll_editor_to_pos(self, mouse_y):
        total_lines = max(1, self.editor.lines())
        h = max(1, self.height())
        content_h = total_lines * self.line_pitch
        lines_screen = max(1, self.editor.SendScintilla(QsciScintilla.SCI_LINESONSCREEN))
        max_first_line = max(0, total_lines - lines_screen)

        if content_h <= h:
            target_line = int(mouse_y / self.line_pitch) - (lines_screen // 2)
        else:
            ratio = max(0.0, min(1.0, mouse_y / h))
            target_line = int(ratio * max_first_line)

        target_line = max(0, min(target_line, total_lines - 1))
        self.editor.SendScintilla(QsciScintilla.SCI_SETFIRSTVISIBLELINE, target_line)
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)

        w = self.width()
        h = self.height()

        theme_name = self.current_theme or settings.get("editor_theme", "vscode_dark")
        palette = EDITOR_THEMES.get(theme_name, EDITOR_THEMES["vscode_dark"])

        bg_col = QColor(palette["paper"])
        painter.fillRect(0, 0, w, h, bg_col)

        painter.setPen(QPen(QColor(palette["margin_fg"]).darker(170), 1))
        painter.drawLine(0, 0, 0, h)

        total_lines = max(1, self.editor.lines())
        content_h = total_lines * self.line_pitch
        first_vis = self.editor.firstVisibleLine()
        lines_screen = max(1, self.editor.SendScintilla(QsciScintilla.SCI_LINESONSCREEN))
        max_scroll_line = max(1, total_lines - lines_screen)
        cur_line, _ = self.editor.getCursorPosition()

        offset_y = min(1.0, max(0.0, first_vis / max_scroll_line)) * (content_h - h) if content_h > h else 0.0

        color_map = {
            "comment": QColor(palette["comment"]),
            "keyword": QColor(palette["keyword"]),
            "string": QColor(palette["string"]),
            "number": QColor(palette["number"]),
            "variable": QColor(palette["identifier"]),
            "class": QColor(palette["class"]),
            "tag": QColor(palette["tag"]),
            "attribute": QColor(palette["attribute"]),
            "css_property": QColor(palette["css_property"]),
            "default": QColor(palette["color"]).darker(120)
        }

        start_line = max(0, int(offset_y // self.line_pitch))
        end_line = min(len(self.line_tokens_cache), int((offset_y + h) // self.line_pitch) + 2)

        for line_idx in range(start_line, end_line):
            tokens = self.line_tokens_cache[line_idx]
            y_pos = int((line_idx * self.line_pitch) - offset_y)
            if y_pos < -self.bar_height or y_pos > h:
                continue

            # Aktif İmleç Satırı Vurgusu
            if line_idx == cur_line:
                painter.fillRect(0, y_pos, w, self.line_pitch, QColor(56, 189, 248, 40))

            # Seçili Kelime Eşleşme İşaretçisi (Sol Kenarda Parlak Mavi Nokta)
            if line_idx in self.matched_word_lines:
                painter.fillRect(1, y_pos, 3, self.line_pitch - 1, QColor("#38bdf8"))

            # Sağ kenar Git / Canlı Diff Göstergesi
            mask = self.editor.SendScintilla(QsciScintilla.SCI_MARKERGET, line_idx)
            if mask & (1 << 1) or mask & (1 << 3):  # Yeşil (Eklenen/Yeni)
                painter.fillRect(0, y_pos, w, self.line_pitch, QColor(16, 185, 129, 38))
                painter.fillRect(w - 4, y_pos, 3, self.line_pitch, QColor("#10b981"))
            elif mask & (1 << 2) or mask & (1 << 4):  # Kırmızı (Silinen/Düzenlenen)
                painter.fillRect(0, y_pos, w, self.line_pitch, QColor(239, 68, 68, 48))
                painter.fillRect(w - 4, y_pos, 3, self.line_pitch, QColor("#ef4444"))

            if not tokens:
                continue

            for actual_x, bar_w, t_type in tokens:
                if actual_x >= w - 8:
                    continue
                clamped_w = max(2, min(bar_w, (w - 8) - actual_x))
                painter.fillRect(actual_x, y_pos, clamped_w, self.bar_height, color_map.get(t_type, color_map["default"]))

        # Monaco Viewport Slider (gerçek görünür satır aralığına hizalı)
        slider_h = max(20, min(h, int(lines_screen * self.line_pitch)))
        slider_y = int((first_vis * self.line_pitch) - offset_y)
        slider_y = max(0, min(max(0, h - slider_h), slider_y))

        is_light_paper = bg_col.lightness() > 128
        slider_alpha = 42 if (self.is_hovered or self.is_dragging) else 22
        border_alpha = 110 if (self.is_hovered or self.is_dragging) else 55
        base_rgb = (15, 23, 42) if is_light_paper else (255, 255, 255)

        painter.fillRect(QRect(1, slider_y, w - 2, slider_h), QColor(*base_rgb, slider_alpha))
        painter.setPen(QPen(QColor(*base_rgb, border_alpha), 1))
        painter.drawRect(QRect(1, slider_y, w - 3, slider_h - 1))

        painter.end()
