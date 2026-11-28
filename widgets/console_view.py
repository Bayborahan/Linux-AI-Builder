import re
from datetime import datetime
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QLineEdit, QScrollArea, QFrame, QSizePolicy
)
from PyQt6.QtCore import Qt, pyqtSignal
from core.i18n import i18n
from ui.icons import get_svg_icon

class ConsoleLogCard(QFrame):
    fix_requested = pyqtSignal(str)
    goto_line_requested = pyqtSignal(int)

    def __init__(self, level, message, line=0, timestamp="", count=1, parent=None):
        super().__init__(parent)
        self.level = level
        self.raw_message = message
        self.line = line
        self.count = count
        self.timestamp = timestamp or datetime.now().strftime("%H:%M:%S")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        # Teşhis Kategori Ayrıştırması
        clean_msg = message
        category_tag = i18n.t("console_tag_error") if level == "error" else i18n.t("console_tag_warn")
        border_col = "#ef4444"
        bg_col = "rgba(69, 10, 10, 0.4)"
        icon_name = "alert_circle"
        icon_color = "#ef4444"
        tag_style = "background: #7f1d1d; color: #fca5a5;"

        if "[RESOURCE_404]" in message:
            category_tag = i18n.t("console_tag_404")
            border_col = "#f43f5e"
            bg_col = "rgba(136, 19, 55, 0.35)"
            icon_name = "alert_circle"
            icon_color = "#fb7185"
            tag_style = "background: #881337; color: #fecdd3;"
            clean_msg = message.replace("[RESOURCE_404]", "").strip()
        elif "[UI_OVERFLOW]" in message or "[UI_ANOMALY]" in message or "[UI_EMPTY_BUTTON]" in message:
            category_tag = i18n.t("console_tag_anomaly")
            border_col = "#f59e0b"
            bg_col = "rgba(120, 53, 15, 0.3)"
            icon_name = "alert_triangle"
            icon_color = "#fbbf24"
            tag_style = "background: #78350f; color: #fde68a;"
            clean_msg = re.sub(r'\[UI_[A-Z_]+\]', '', message).strip()
        elif "[NETWORK_ERROR]" in message or "[FETCH_FAILED]" in message:
            category_tag = i18n.t("console_tag_network")
            border_col = "#d946ef"
            bg_col = "rgba(112, 26, 117, 0.3)"
            icon_name = "alert_circle"
            icon_color = "#e879f9"
            tag_style = "background: #701a75; color: #f5d0fe;"
            clean_msg = re.sub(r'\[[A-Z_]+\]', '', message).strip()
        elif "[SYNTAX_ERROR]" in message:
            category_tag = i18n.t("console_tag_syntax")
            border_col = "#dc2626"
            bg_col = "rgba(127, 29, 29, 0.4)"
            icon_name = "alert_circle"
            icon_color = "#f87171"
            tag_style = "background: #991b1b; color: #fecaca;"
            clean_msg = message.replace("[SYNTAX_ERROR]", "").strip()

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

        lbl_time = QLabel(self.timestamp)
        lbl_time.setStyleSheet("color: #71717a; font-family: monospace; font-size: 10px; border:none; background:transparent;")
        top_h.addWidget(lbl_time)

        lbl_icon = QLabel()
        lbl_icon.setPixmap(get_svg_icon(icon_name, color=icon_color, size=13).pixmap(13, 13))
        lbl_icon.setStyleSheet("border:none; background:transparent;")
        top_h.addWidget(lbl_icon)

        lbl_tag = QLabel(f" {category_tag} ")
        lbl_tag.setStyleSheet(f"{tag_style} font-size: 10px; font-weight: bold; border-radius: 3px; padding: 1px 4px; border:none;")
        top_h.addWidget(lbl_tag)

        self.lbl_count = QLabel(f"x{self.count}")
        self.lbl_count.setStyleSheet("background: #27272a; color: #fbbf24; font-size: 9px; font-weight: bold; padding: 1px 4px; border-radius: 3px; border:none;")
        self.lbl_count.setVisible(self.count > 1)
        top_h.addWidget(self.lbl_count)

        if line > 0:
            btn_goto_text = i18n.t("console_btn_goto").replace("{line}", str(line))
            btn_goto = QPushButton(btn_goto_text)
            btn_goto.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_goto.setStyleSheet("background: transparent; color: #38bdf8; font-size: 10.5px; font-family: monospace; border: none; text-decoration: underline;")
            btn_goto.clicked.connect(lambda: self.goto_line_requested.emit(self.line))
            top_h.addWidget(btn_goto)

        top_h.addStretch()

        if level in ("error", "warn"):
            btn_fix = QPushButton(f" {i18n.t('console_btn_fix')}")
            btn_fix.setIcon(get_svg_icon("zap", color="#ffffff", size=11))
            btn_fix.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_fix.setStyleSheet("""
                QPushButton { background: #dc2626; color: #fff; font-size: 10px; font-weight: bold; border: none; border-radius: 4px; padding: 2px 7px; }
                QPushButton:hover { background: #b91c1c; }
            """)
            btn_fix.clicked.connect(self._on_fix_clicked)
            top_h.addWidget(btn_fix)

            btn_deep_fix = QPushButton(f" {i18n.t('console_btn_deep_fix')}")
            btn_deep_fix.setIcon(get_svg_icon("brain", color="#d8b4fe", size=11))
            btn_deep_fix.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_deep_fix.setStyleSheet("""
                QPushButton { background: #581c87; color: #d8b4fe; border: 1px solid #7e22ce; font-size: 10px; font-weight: bold; border-radius: 4px; padding: 2px 7px; }
                QPushButton:hover { background: #6b21a8; color: #fff; }
            """)
            btn_deep_fix.clicked.connect(self._on_deep_fix_clicked)
            top_h.addWidget(btn_deep_fix)

        layout.addLayout(top_h)

        self.lbl_msg = QLabel(clean_msg)
        self.lbl_msg.setWordWrap(True)
        self.lbl_msg.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.lbl_msg.setStyleSheet("color: #f1f5f9; font-family: monospace; font-size: 11px; border:none; background:transparent;")
        layout.addWidget(self.lbl_msg)

    def increment_count(self):
        self.count += 1
        self.lbl_count.setText(f"x{self.count}")
        self.lbl_count.show()

    def _on_fix_clicked(self):
        prompt = f"Aşağıdaki sorunu/hatayı incele ve projeyi düzelterek çöz:\n```text\n{self.raw_message}\nSatır: {self.line}\n```"
        self.fix_requested.emit(prompt)

    def _on_deep_fix_clicked(self):
        prompt = (
            f"Aşağıdaki sorunu derinlemesine analiz et ve mimari düzeyde sağlamlaştır:\n```text\n{self.raw_message}\nSatır: {self.line}\n```\n"
            "Geçici bir yama yerine bileşenin veri akışını, stilini ve referanslarını kökten düzelt."
        )
        self.fix_requested.emit(prompt)


class ConsoleViewWidget(QWidget):
    fix_error_requested = pyqtSignal(str)
    jump_to_line_requested = pyqtSignal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.logs = []
        self.current_filter = "all"
        self.seen_error_map = {}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)

        toolbar = QWidget()
        tb_layout = QHBoxLayout(toolbar)
        tb_layout.setContentsMargins(0, 0, 0, 0)
        tb_layout.setSpacing(6)

        self.btn_all = self._create_filter_btn(f"{i18n.t('console_filter_all')} (0)", "all", "filter", True)
        self.btn_err = self._create_filter_btn(f"{i18n.t('console_filter_errors')} (0)", "error", "alert_circle", False, "#ef4444")
        self.btn_warn = self._create_filter_btn(f"{i18n.t('console_filter_warns')} (0)", "warn", "alert_triangle", False, "#f59e0b")
        self.btn_info = self._create_filter_btn(f"{i18n.t('console_filter_logs')} (0)", "info", "info", False, "#38bdf8")

        tb_layout.addWidget(self.btn_all)
        tb_layout.addWidget(self.btn_err)
        tb_layout.addWidget(self.btn_warn)
        tb_layout.addWidget(self.btn_info)
        tb_layout.addStretch()

        self.txt_search = QLineEdit()
        self.txt_search.setPlaceholderText(i18n.t("console_search"))
        self.txt_search.setFixedWidth(180)
        self.txt_search.setStyleSheet("background: #18181b; color: #eee; border: 1px solid #333; border-radius: 4px; padding: 3px 6px; font-size: 11px;")
        self.txt_search.textChanged.connect(self._apply_filter)
        tb_layout.addWidget(self.txt_search)

        self.btn_fix_all = QPushButton(f" {i18n.t('console_fix_all')}")
        self.btn_fix_all.setIcon(get_svg_icon("zap", color="#f87171", size=12))
        self.btn_fix_all.setStyleSheet("background: #450a0a; color: #f87171; border: 1px solid #dc2626; border-radius: 4px; padding: 4px 10px; font-size: 11px; font-weight: bold;")
        self.btn_fix_all.clicked.connect(self._fix_all_errors)
        self.btn_fix_all.hide()
        tb_layout.addWidget(self.btn_fix_all)

        self.btn_clear = QPushButton(f" {i18n.t('console_clear')}")
        self.btn_clear.setIcon(get_svg_icon("trash", color="#94a3b8", size=12))
        self.btn_clear.setStyleSheet("background: #27272a; color: #94a3b8; border: none; border-radius: 4px; padding: 4px 10px; font-size: 11px;")
        self.btn_clear.clicked.connect(self.clear_logs)
        tb_layout.addWidget(self.btn_clear)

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

        i18n.language_changed.connect(self.retranslate_ui)

    def retranslate_ui(self):
        self.txt_search.setPlaceholderText(i18n.t("console_search"))
        self.btn_fix_all.setText(f" {i18n.t('console_fix_all')}")
        self.btn_clear.setText(f" {i18n.t('console_clear')}")
        self._update_counts()

    def _create_filter_btn(self, text, filter_type, icon_name, is_active=False, icon_color=None):
        btn = QPushButton(f" {text}")
        btn.setIcon(get_svg_icon(icon_name, color=icon_color or ("#ffffff" if is_active else "#94a3b8"), size=12))
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._style_filter_btn(btn, is_active)
        btn.clicked.connect(lambda: self._set_filter(filter_type))
        return btn

    def _style_filter_btn(self, btn, is_active):
        if is_active:
            btn.setStyleSheet("background: #2563eb; color: #ffffff; font-weight: bold; border-radius: 4px; padding: 3px 8px; font-size: 11px;")
        else:
            btn.setStyleSheet("background: #27272a; color: #94a3b8; border: 1px solid #3f3f46; border-radius: 4px; padding: 3px 8px; font-size: 11px;")

    def _set_filter(self, f_type):
        self.current_filter = f_type
        self._style_filter_btn(self.btn_all, f_type == "all")
        self._style_filter_btn(self.btn_err, f_type == "error")
        self._style_filter_btn(self.btn_warn, f_type == "warn")
        self._style_filter_btn(self.btn_info, f_type == "info")
        self._apply_filter()

    def add_log(self, level, message, line=0):
        err_key = f"{level}_{message.strip().splitlines()[0]}_{line}"
        if level in ("error", "warn") and err_key in self.seen_error_map:
            self.seen_error_map[err_key]["card"].increment_count()
            return

        ts = datetime.now().strftime("%H:%M:%S")
        card = ConsoleLogCard(level, message, line, timestamp=ts)
        card.fix_requested.connect(self.fix_error_requested.emit)
        card.goto_line_requested.connect(self.jump_to_line_requested.emit)

        log_item = {"level": level, "message": message, "line": line, "card": card}
        if level in ("error", "warn"):
            self.seen_error_map[err_key] = log_item

        self.logs.append(log_item)
        self.list_layout.insertWidget(self.list_layout.count() - 1, card)
        self._update_counts()
        self._apply_filter()

    def clear_logs(self):
        for log in self.logs:
            log["card"].deleteLater()
        self.logs.clear()
        self.seen_error_map.clear()
        self._update_counts()

    def _update_counts(self):
        total = len(self.logs)
        errs = sum(1 for l in self.logs if l["level"] == "error")
        warns = sum(1 for l in self.logs if l["level"] == "warn")
        infos = sum(1 for l in self.logs if l["level"] == "info")

        self.btn_all.setText(f" {i18n.t('console_filter_all')} ({total})")
        self.btn_err.setText(f" {i18n.t('console_filter_errors')} ({errs})")
        self.btn_warn.setText(f" {i18n.t('console_filter_warns')} ({warns})")
        self.btn_info.setText(f" {i18n.t('console_filter_logs')} ({infos})")
        self.btn_fix_all.setVisible((errs + warns) > 1)

    def _apply_filter(self):
        query = self.txt_search.text().lower().strip()
        for log in self.logs:
            matches_level = (self.current_filter == "all" or log["level"] == self.current_filter)
            matches_query = (not query or query in log["message"].lower())
            log["card"].setVisible(matches_level and matches_query)

    def _fix_all_errors(self):
        criticals = [f"- {l['message']} (Satır: {l['line']})" for l in self.logs if l["level"] in ("error", "warn")]
        if not criticals:
            return
        prompt = "Projede aşağıdaki teşhis ve çalışma zamanı sorunları tespit edildi. Tümünü analiz edip düzelt:\n" + "\n".join(criticals[:6])
        self.fix_error_requested.emit(prompt)
