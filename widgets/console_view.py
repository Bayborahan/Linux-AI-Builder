import re
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QLineEdit, QScrollArea, QFrame, QSizePolicy
)
from PyQt6.QtCore import Qt, pyqtSignal

class ConsoleLogCard(QFrame):
    fix_requested = pyqtSignal(str)
    goto_line_requested = pyqtSignal(int)

    def __init__(self, level, message, line=0, parent=None):
        super().__init__(parent)
        self.level = level
        self.raw_message = message
        self.line = line
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        if level == "error":
            border_col = "#ef4444"
            bg_col = "rgba(69, 10, 10, 0.4)"
            icon = "❌"
            tag_text = "HATA"
            tag_style = "background: #7f1d1d; color: #fca5a5;"
        elif level == "warn":
            border_col = "#f59e0b"
            bg_col = "rgba(66, 32, 6, 0.3)"
            icon = "⚠️"
            tag_text = "UYARI"
            tag_style = "background: #78350f; color: #fde68a;"
        else:
            border_col = "#38bdf8"
            bg_col = "rgba(12, 74, 110, 0.2)"
            icon = "ℹ️"
            tag_text = "BİLGİ"
            tag_style = "background: #075985; color: #bae6fd;"

        self.setStyleSheet(f"""
            ConsoleLogCard {{
                background-color: {bg_col};
                border: 1px solid {border_col};
                border-left: 4px solid {border_col};
                border-radius: 6px;
                padding: 6px;
                margin-bottom: 4px;
            }}
        """)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 6, 8, 6)
        layout.setSpacing(4)

        top_h = QHBoxLayout()
        top_h.setSpacing(6)

        lbl_icon = QLabel(icon)
        lbl_icon.setStyleSheet("border:none;background:transparent;")
        top_h.addWidget(lbl_icon)

        lbl_tag = QLabel(f" {tag_text} ")
        lbl_tag.setStyleSheet(f"{tag_style} font-size: 10px; font-weight: bold; border-radius: 3px; padding: 1px 4px; border:none;")
        top_h.addWidget(lbl_tag)

        if line > 0:
            btn_goto = QPushButton(f"Satır: {line} ↗")
            btn_goto.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_goto.setToolTip("Editörde bu satıra odaklan")
            btn_goto.setStyleSheet("background: transparent; color: #38bdf8; font-size: 10.5px; font-family: monospace; border: none; text-decoration: underline;")
            btn_goto.clicked.connect(lambda: self.goto_line_requested.emit(self.line))
            top_h.addWidget(btn_goto)

        top_h.addStretch()

        if level == "error":
            btn_fix = QPushButton("⚡ AI ile Düzelt")
            btn_fix.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_fix.setStyleSheet("""
                QPushButton {
                    background: #dc2626; color: #ffffff; font-size: 10px; font-weight: bold;
                    border: none; border-radius: 4px; padding: 2px 8px;
                }
                QPushButton:hover { background: #b91c1c; }
            """)
            btn_fix.clicked.connect(self._on_fix_clicked)
            top_h.addWidget(btn_fix)

        layout.addLayout(top_h)

        lbl_msg = QLabel(message)
        lbl_msg.setWordWrap(True)
        lbl_msg.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lbl_msg.setStyleSheet("color: #f1f5f9; font-family: monospace; font-size: 11px; border:none; background:transparent;")
        layout.addWidget(lbl_msg)

    def _on_fix_clicked(self):
        prompt = f"Aşağıdaki konsol çalışma zamanı hatasını incele ve ilgili dosyayı düzelterek çöz:\n```text\n{self.raw_message}\nSatır: {self.line}\n```"
        self.fix_requested.emit(prompt)


class ConsoleViewWidget(QWidget):
    fix_error_requested = pyqtSignal(str)
    jump_to_line_requested = pyqtSignal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.logs = []
        self.current_filter = "all"

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)

        toolbar = QWidget()
        tb_layout = QHBoxLayout(toolbar)
        tb_layout.setContentsMargins(0, 0, 0, 0)
        tb_layout.setSpacing(6)

        self.btn_all = self._create_filter_btn("Tümü (0)", "all", True)
        self.btn_err = self._create_filter_btn("❌ Hatalar (0)", "error")
        self.btn_warn = self._create_filter_btn("⚠️ Uyarılar (0)", "warn")
        self.btn_info = self._create_filter_btn("ℹ️ Loglar (0)", "info")

        tb_layout.addWidget(self.btn_all)
        tb_layout.addWidget(self.btn_err)
        tb_layout.addWidget(self.btn_warn)
        tb_layout.addWidget(self.btn_info)
        tb_layout.addStretch()

        self.txt_search = QLineEdit()
        self.txt_search.setPlaceholderText("Konsol çıktılarında filtrele...")
        self.txt_search.setFixedWidth(200)
        self.txt_search.setStyleSheet("background: #18181b; color: #eee; border: 1px solid #333; border-radius: 4px; padding: 3px 6px; font-size: 11px;")
        self.txt_search.textChanged.connect(self._apply_filter)
        tb_layout.addWidget(self.txt_search)

        btn_fix_all = QPushButton("⚡ Tüm Hataları Düzelt")
        btn_fix_all.setStyleSheet("background: #450a0a; color: #f87171; border: 1px solid #dc2626; border-radius: 4px; padding: 4px 10px; font-size: 11px; font-weight: bold;")
        btn_fix_all.clicked.connect(self._fix_all_errors)
        tb_layout.addWidget(btn_fix_all)

        btn_clear = QPushButton("Temizle")
        btn_clear.setStyleSheet("background: #27272a; color: #94a3b8; border: none; border-radius: 4px; padding: 4px 10px; font-size: 11px;")
        btn_clear.clicked.connect(self.clear_logs)
        tb_layout.addWidget(btn_clear)

        layout.addWidget(toolbar)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setStyleSheet("QScrollArea { border: 1px solid #27272a; border-radius: 8px; background: #0c0c0e; }")

        self.container = QWidget()
        self.list_layout = QVBoxLayout(self.container)
        self.list_layout.setContentsMargins(8, 8, 8, 8)
        self.list_layout.setSpacing(4)
        self.list_layout.addStretch()

        self.scroll.setWidget(self.container)
        layout.addWidget(self.scroll, 1)

    def _create_filter_btn(self, text, filter_type, is_active=False):
        btn = QPushButton(text)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._style_filter_btn(btn, is_active)
        btn.clicked.connect(lambda: self._set_filter(filter_type))
        return btn

    def _style_filter_btn(self, btn, is_active):
        if is_active:
            btn.setStyleSheet("background: #2563eb; color: #ffffff; font-weight: bold; border-radius: 4px; padding: 3px 10px; font-size: 11px;")
        else:
            btn.setStyleSheet("background: #27272a; color: #94a3b8; border: 1px solid #3f3f46; border-radius: 4px; padding: 3px 10px; font-size: 11px;")

    def _set_filter(self, f_type):
        self.current_filter = f_type
        self._style_filter_btn(self.btn_all, f_type == "all")
        self._style_filter_btn(self.btn_err, f_type == "error")
        self._style_filter_btn(self.btn_warn, f_type == "warn")
        self._style_filter_btn(self.btn_info, f_type == "info")
        self._apply_filter()

    def add_log(self, level, message, line=0):
        card = ConsoleLogCard(level, message, line)
        card.fix_requested.connect(self.fix_error_requested.emit)
        card.goto_line_requested.connect(self.jump_to_line_requested.emit)

        self.logs.append({"level": level, "message": message, "line": line, "card": card})
        self.list_layout.insertWidget(self.list_layout.count() - 1, card)
        self._update_counts()
        self._apply_filter()

    def clear_logs(self):
        for log in self.logs:
            log["card"].deleteLater()
        self.logs.clear()
        self._update_counts()

    def _update_counts(self):
        total = len(self.logs)
        errs = sum(1 for l in self.logs if l["level"] == "error")
        warns = sum(1 for l in self.logs if l["level"] == "warn")
        infos = sum(1 for l in self.logs if l["level"] == "info")

        self.btn_all.setText(f"Tümü ({total})")
        self.btn_err.setText(f"❌ Hatalar ({errs})")
        self.btn_warn.setText(f"⚠️ Uyarılar ({warns})")
        self.btn_info.setText(f"ℹ️ Loglar ({infos})")

    def _apply_filter(self):
        query = self.txt_search.text().lower().strip()
        for log in self.logs:
            matches_level = (self.current_filter == "all" or log["level"] == self.current_filter)
            matches_query = (not query or query in log["message"].lower())
            log["card"].setVisible(matches_level and matches_query)

    def _fix_all_errors(self):
        errors = [f"- {l['message']} (Satır: {l['line']})" for l in self.logs if l["level"] == "error"]
        if not errors:
            return
        prompt = "Konsolda aşağıdaki hatalar tespit edildi. Tümünü analiz edip projeyi düzelt:\n" + "\n".join(errors[:5])
        self.fix_error_requested.emit(prompt)
