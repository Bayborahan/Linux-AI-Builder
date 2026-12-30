import os
import re
from datetime import datetime
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QLineEdit, QScrollArea, QFrame, QSizePolicy
)
from PyQt6.QtCore import Qt, pyqtSignal
from core.i18n import i18n
from core.settings_manager import settings
from ui.icons import get_svg_icon

class ConsoleLogCard(QFrame):
    fix_requested = pyqtSignal(str)
    goto_line_requested = pyqtSignal(int)
    goto_location_requested = pyqtSignal(str, int)

    def __init__(self, level, message, line=0, timestamp="", count=1, file_path="", parent=None):
        super().__init__(parent)
        self.level = level
        self.raw_message = message
        self.file_path = str(file_path or "").strip()
        self.line = line
        self.count = count
        self.timestamp = timestamp or datetime.now().strftime("%H:%M:%S")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        # Teşhis Kategori Ayrıştırması
        clean_msg = message
        self.tag_key = "console_tag_error"
        self.border_col = "#ef4444"
        self.bg_col_dark = "rgba(69, 10, 10, 0.4)"
        self.bg_col_light = "#fef2f2"
        self.icon_name = "alert_circle"
        self.icon_color = "#ef4444"
        self.tag_style_dark = "background: #7f1d1d; color: #fca5a5;"
        self.tag_style_light = "background: #fee2e2; color: #b91c1c;"

        if level == "info":
            self.tag_key = "console_tag_info"
            self.border_col = "#0284c7"
            self.bg_col_dark = "rgba(12, 74, 110, 0.28)"
            self.bg_col_light = "#f0f9ff"
            self.icon_name = "info"
            self.icon_color = "#38bdf8"
            self.tag_style_dark = "background: #0c4a6e; color: #bae6fd;"
            self.tag_style_light = "background: #e0f2fe; color: #0369a1;"
        elif level == "warn":
            self.tag_key = "console_tag_warn"
            self.border_col = "#f59e0b"
            self.bg_col_dark = "rgba(120, 53, 15, 0.28)"
            self.bg_col_light = "#fffbeb"
            self.icon_name = "alert_triangle"
            self.icon_color = "#f59e0b"
            self.tag_style_dark = "background: #78350f; color: #fde68a;"
            self.tag_style_light = "background: #fef3c7; color: #b45309;"

        if "[RESOURCE_404]" in message:
            self.tag_key = "console_tag_404"
            self.border_col = "#f43f5e"
            self.bg_col_dark = "rgba(136, 19, 55, 0.35)"
            self.bg_col_light = "#fff1f2"
            self.icon_name = "alert_circle"
            self.icon_color = "#fb7185"
            self.tag_style_dark = "background: #881337; color: #fecdd3;"
            self.tag_style_light = "background: #ffe4e6; color: #be123c;"
            clean_msg = message.replace("[RESOURCE_404]", "").strip()
        elif "[UI_OVERFLOW]" in message or "[UI_ANOMALY]" in message or "[UI_EMPTY_BUTTON]" in message:
            self.tag_key = "console_tag_anomaly"
            self.border_col = "#f59e0b"
            self.bg_col_dark = "rgba(120, 53, 15, 0.3)"
            self.bg_col_light = "#fffbeb"
            self.icon_name = "alert_triangle"
            self.icon_color = "#fbbf24"
            self.tag_style_dark = "background: #78350f; color: #fde68a;"
            self.tag_style_light = "background: #fef3c7; color: #b45309;"
            clean_msg = re.sub(r'\[UI_[A-Z_]+\]', '', message).strip()
        elif "[NETWORK_ERROR]" in message or "[FETCH_FAILED]" in message:
            self.tag_key = "console_tag_network"
            self.border_col = "#d946ef"
            self.bg_col_dark = "rgba(112, 26, 117, 0.3)"
            self.bg_col_light = "#fdf4ff"
            self.icon_name = "alert_circle"
            self.icon_color = "#e879f9"
            self.tag_style_dark = "background: #701a75; color: #f5d0fe;"
            self.tag_style_light = "background: #fae8ff; color: #86198f;"
            clean_msg = re.sub(r'\[[A-Z_]+\]', '', message).strip()
        elif "[SYNTAX_ERROR]" in message:
            self.tag_key = "console_tag_syntax"
            self.border_col = "#dc2626"
            self.bg_col_dark = "rgba(127, 29, 29, 0.4)"
            self.bg_col_light = "#fef2f2"
            self.icon_name = "alert_circle"
            self.icon_color = "#f87171"
            self.tag_style_dark = "background: #991b1b; color: #fecaca;"
            self.tag_style_light = "background: #fee2e2; color: #991b1b;"
            clean_msg = message.replace("[SYNTAX_ERROR]", "").strip()
        elif "[TERMINAL]" in message:
            self.tag_key = "console_tag_terminal"
            if level == "warn":
                self.border_col = "#f59e0b"
                self.bg_col_dark = "rgba(120, 53, 15, 0.28)"
                self.bg_col_light = "#fffbeb"
                self.icon_name = "alert_triangle"
                self.icon_color = "#f59e0b"
                self.tag_style_dark = "background: #78350f; color: #fde68a;"
                self.tag_style_light = "background: #fef3c7; color: #b45309;"
            else:
                self.border_col = "#ea580c"
                self.bg_col_dark = "rgba(124, 45, 18, 0.35)"
                self.bg_col_light = "#fff7ed"
                self.icon_name = "terminal"
                self.icon_color = "#fb923c"
                self.tag_style_dark = "background: #9a3412; color: #fed7aa;"
                self.tag_style_light = "background: #ffedd5; color: #9a3412;"
            clean_msg = message.replace("[TERMINAL]", "").strip()
        elif "[NATIVE_BUILD_ERROR]" in message:
            self.tag_key = "console_tag_build"
            self.border_col = "#dc2626"
            self.bg_col_dark = "rgba(127, 29, 29, 0.4)"
            self.bg_col_light = "#fef2f2"
            self.icon_name = "alert_circle"
            self.icon_color = "#f87171"
            self.tag_style_dark = "background: #991b1b; color: #fecaca;"
            self.tag_style_light = "background: #fee2e2; color: #991b1b;"
            clean_msg = message.replace("[NATIVE_BUILD_ERROR]", "").strip()
        elif "[RUNTIME_ERROR]" in message or "[NATIVE_CRASH]" in message:
            self.tag_key = "console_tag_runtime"
            if level != "warn":
                self.border_col = "#ef4444"
                self.bg_col_dark = "rgba(69, 10, 10, 0.42)"
                self.bg_col_light = "#fef2f2"
                self.icon_name = "alert_circle"
                self.icon_color = "#f87171"
                self.tag_style_dark = "background: #7f1d1d; color: #fecaca;"
                self.tag_style_light = "background: #fee2e2; color: #b91c1c;"
            clean_msg = re.sub(r'\[(?:RUNTIME_ERROR|NATIVE_CRASH)\]', '', message).strip()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 6, 8, 6)
        layout.setSpacing(4)

        top_h = QHBoxLayout()
        top_h.setSpacing(6)

        self.lbl_time = QLabel(self.timestamp)
        self.lbl_time.setStyleSheet("color: #71717a; font-family: monospace; font-size: 10px; border:none; background:transparent;")
        top_h.addWidget(self.lbl_time)

        lbl_icon = QLabel()
        lbl_icon.setPixmap(get_svg_icon(self.icon_name, color=self.icon_color, size=13).pixmap(13, 13))
        lbl_icon.setStyleSheet("border:none; background:transparent;")
        top_h.addWidget(lbl_icon)

        self.lbl_tag = QLabel(f" {i18n.t(self.tag_key)} ")
        top_h.addWidget(self.lbl_tag)

        self.lbl_count = QLabel(f"x{self.count}")
        self.lbl_count.setStyleSheet("background: #27272a; color: #fbbf24; font-size: 9px; font-weight: bold; padding: 1px 4px; border-radius: 3px; border:none;")
        self.lbl_count.setVisible(self.count > 1)
        top_h.addWidget(self.lbl_count)

        self.btn_goto = None
        if line > 0 or self.file_path:
            btn_goto_text = self._format_goto_label()
            self.btn_goto = QPushButton(btn_goto_text)
            if self.file_path:
                self.btn_goto.setToolTip(f"{self.file_path}:{max(1, line)}")
            self.btn_goto.setCursor(Qt.CursorShape.PointingHandCursor)
            self.btn_goto.setStyleSheet("background: transparent; color: #0284c7; font-size: 10.5px; font-family: monospace; border: none; text-decoration: underline;")
            self.btn_goto.clicked.connect(self._on_goto_clicked)
            top_h.addWidget(self.btn_goto)

        top_h.addStretch()

        self.btn_fix = None
        self.btn_deep_fix = None
        if level in ("error", "warn"):
            self.btn_fix = QPushButton(f" {i18n.t('console_btn_fix')}")
            self.btn_fix.setIcon(get_svg_icon("zap", color="#ffffff", size=11))
            self.btn_fix.setCursor(Qt.CursorShape.PointingHandCursor)
            self.btn_fix.setStyleSheet("""
                QPushButton { background: #dc2626; color: #fff; font-size: 10px; font-weight: bold; border: none; border-radius: 4px; padding: 2px 7px; }
                QPushButton:hover { background: #b91c1c; }
            """)
            self.btn_fix.clicked.connect(self._on_fix_clicked)
            top_h.addWidget(self.btn_fix)

            self.btn_deep_fix = QPushButton(f" {i18n.t('console_btn_deep_fix')}")
            self.btn_deep_fix.setIcon(get_svg_icon("brain", color="#d8b4fe", size=11))
            self.btn_deep_fix.setCursor(Qt.CursorShape.PointingHandCursor)
            self.btn_deep_fix.setStyleSheet("""
                QPushButton { background: #581c87; color: #d8b4fe; border: 1px solid #7e22ce; font-size: 10px; font-weight: bold; border-radius: 4px; padding: 2px 7px; }
                QPushButton:hover { background: #6b21a8; color: #fff; }
            """)
            self.btn_deep_fix.clicked.connect(self._on_deep_fix_clicked)
            top_h.addWidget(self.btn_deep_fix)

        layout.addLayout(top_h)

        self.lbl_msg = QLabel(clean_msg)
        self.lbl_msg.setWordWrap(True)
        self.lbl_msg.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.lbl_msg)

        self.update_ui_theme(settings.get_effective_theme())

    def update_ui_theme(self, theme_mode):
        is_light = (theme_mode == "light")
        bg_col = self.bg_col_light if is_light else self.bg_col_dark
        tag_style = self.tag_style_light if is_light else self.tag_style_dark
        msg_fg = "#0f172a" if is_light else "#f1f5f9"
        goto_fg = "#0284c7" if is_light else "#38bdf8"
        self.setStyleSheet(f"""
            ConsoleLogCard {{
                background-color: {bg_col};
                border: 1px solid {self.border_col};
                border-left: 4px solid {self.border_col};
                border-radius: 6px;
                padding: 6px;
                margin-bottom: 4px;
            }}
        """)
        self.lbl_tag.setStyleSheet(f"{tag_style} font-size: 10px; font-weight: bold; border-radius: 3px; padding: 1px 4px; border:none;")
        self.lbl_msg.setStyleSheet(f"color: {msg_fg}; font-family: monospace; font-size: 11px; border:none; background:transparent;")
        if self.btn_goto:
            self.btn_goto.setStyleSheet(f"background: transparent; color: {goto_fg}; font-size: 10.5px; font-family: monospace; border: none; text-decoration: underline;")

    def _format_goto_label(self):
        if self.file_path:
            base = os.path.basename(self.file_path)
            return f"{base}:{self.line} ↗" if self.line > 0 else f"{base} ↗"
        return i18n.t("console_btn_goto").replace("{line}", str(self.line))

    def _on_goto_clicked(self):
        target_line = max(1, self.line)
        self.goto_location_requested.emit(self.file_path, target_line)
        self.goto_line_requested.emit(target_line)

    def retranslate_ui(self):
        self.lbl_tag.setText(f" {i18n.t(self.tag_key)} ")
        if self.btn_goto:
            self.btn_goto.setText(self._format_goto_label())
        if self.btn_fix:
            self.btn_fix.setText(f" {i18n.t('console_btn_fix')}")
        if self.btn_deep_fix:
            self.btn_deep_fix.setText(f" {i18n.t('console_btn_deep_fix')}")

    def increment_count(self):
        self.count += 1
        self.lbl_count.setText(f"x{self.count}")
        self.lbl_count.show()

    def _on_fix_clicked(self):
        loc_en = f"\nFile: {self.file_path}\nLine: {self.line}" if self.file_path else f"\nLine: {self.line}"
        loc_tr = f"\nDosya: {self.file_path}\nSatır: {self.line}" if self.file_path else f"\nSatır: {self.line}"
        if i18n.current_lang == "en":
            prompt = f"Analyze and fix the following error/issue in the project:\n```text\n{self.raw_message}{loc_en}\n```"
        else:
            prompt = f"Aşağıdaki sorunu/hatayı incele ve projeyi düzelterek çöz:\n```text\n{self.raw_message}{loc_tr}\n```"
        self.fix_requested.emit(prompt)

    def _on_deep_fix_clicked(self):
        loc_en = f"\nFile: {self.file_path}\nLine: {self.line}" if self.file_path else f"\nLine: {self.line}"
        loc_tr = f"\nDosya: {self.file_path}\nSatır: {self.line}" if self.file_path else f"\nSatır: {self.line}"
        if i18n.current_lang == "en":
            prompt = (
                f"Perform a deep root-cause analysis and fix the following issue architecturally:\n```text\n{self.raw_message}{loc_en}\n```\n"
                "Fix the underlying data flow, styling, and references cleanly instead of applying a temporary band-aid."
            )
        else:
            prompt = (
                f"Aşağıdaki sorunu derinlemesine analiz et ve mimari düzeyde sağlamlaştır:\n```text\n{self.raw_message}{loc_tr}\n```\n"
                "Geçici bir yama yerine bileşenin veri akışını, stilini ve referanslarını kökten düzelt."
            )
        self.fix_requested.emit(prompt)


class ConsoleViewWidget(QWidget):
    fix_error_requested = pyqtSignal(str)
    jump_to_line_requested = pyqtSignal(int)
    jump_to_location_requested = pyqtSignal(str, int)
    logs_cleared = pyqtSignal()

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

    def update_ui_theme(self, theme_mode):
        is_light = (theme_mode == "light")
        bg_scroll = "#f8fafc" if is_light else "#0c0c0e"
        bdr = "#cbd5e1" if is_light else "#27272a"
        in_bg = "#ffffff" if is_light else "#18181b"
        in_fg = "#0f172a" if is_light else "#eeeeee"
        btn_bg = "#e2e8f0" if is_light else "#27272a"
        btn_fg = "#475569" if is_light else "#94a3b8"
        self.txt_search.setStyleSheet(f"background: {in_bg}; color: {in_fg}; border: 1px solid {bdr}; border-radius: 4px; padding: 3px 6px; font-size: 11px;")
        self.btn_clear.setStyleSheet(f"background: {btn_bg}; color: {btn_fg}; border: none; border-radius: 4px; padding: 4px 10px; font-size: 11px;")
        self.scroll.setStyleSheet(f"QScrollArea {{ border: 1px solid {bdr}; border-radius: 8px; background: {bg_scroll}; }}")
        self.container.setStyleSheet(f"background: {bg_scroll};")
        self._set_filter(self.current_filter)
        for log in self.logs:
            log["card"].update_ui_theme(theme_mode)

    def retranslate_ui(self):
        self.txt_search.setPlaceholderText(i18n.t("console_search"))
        self.btn_fix_all.setText(f" {i18n.t('console_fix_all')}")
        self.btn_clear.setText(f" {i18n.t('console_clear')}")
        for log in self.logs:
            log["card"].retranslate_ui()
        self._update_counts()

    def _create_filter_btn(self, text, filter_type, icon_name, is_active=False, icon_color=None):
        btn = QPushButton(f" {text}")
        btn.setIcon(get_svg_icon(icon_name, color=icon_color or ("#ffffff" if is_active else "#94a3b8"), size=12))
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._style_filter_btn(btn, is_active)
        btn.clicked.connect(lambda: self._set_filter(filter_type))
        return btn

    def _style_filter_btn(self, btn, is_active):
        is_light = (settings.get_effective_theme() == "light")
        if is_active:
            btn.setStyleSheet("background: #2563eb; color: #ffffff; font-weight: bold; border-radius: 4px; padding: 3px 8px; font-size: 11px;")
        else:
            bg = "#e2e8f0" if is_light else "#27272a"
            fg = "#475569" if is_light else "#94a3b8"
            bdr = "#cbd5e1" if is_light else "#3f3f46"
            btn.setStyleSheet(f"background: {bg}; color: {fg}; border: 1px solid {bdr}; border-radius: 4px; padding: 3px 8px; font-size: 11px;")

    def _set_filter(self, f_type):
        self.current_filter = f_type
        self._style_filter_btn(self.btn_all, f_type == "all")
        self._style_filter_btn(self.btn_err, f_type == "error")
        self._style_filter_btn(self.btn_warn, f_type == "warn")
        self._style_filter_btn(self.btn_info, f_type == "info")
        self._apply_filter()

    def add_log(self, level, message, line=0, file_path=""):
        raw_msg = str(message or "")
        stripped = raw_msg.strip()
        if not stripped:
            return False
        msg_lines = stripped.splitlines()
        first_line = msg_lines[0]
        last_line = msg_lines[-1] if len(msg_lines) > 1 else ""
        norm_fp = str(file_path or "").strip()
        err_key = f"{level}_{norm_fp}_{line}_{first_line}_{last_line}"
        if level in ("error", "warn") and err_key in self.seen_error_map:
            self.seen_error_map[err_key]["card"].increment_count()
            return False

        ts = datetime.now().strftime("%H:%M:%S")
        card = ConsoleLogCard(level, raw_msg, line, timestamp=ts, file_path=norm_fp)
        card.fix_requested.connect(self.fix_error_requested.emit)
        card.goto_line_requested.connect(self.jump_to_line_requested.emit)
        card.goto_location_requested.connect(self.jump_to_location_requested.emit)

        log_item = {"level": level, "message": raw_msg, "line": line, "file": norm_fp, "card": card}
        if level in ("error", "warn"):
            self.seen_error_map[err_key] = log_item

        self.logs.append(log_item)
        self.list_layout.insertWidget(self.list_layout.count() - 1, card)
        self._update_counts()
        self._apply_filter()
        return True

    def clear_logs(self, emit_signal=True):
        for log in self.logs:
            log["card"].deleteLater()
        self.logs.clear()
        self.seen_error_map.clear()
        self._update_counts()
        if emit_signal:
            self.logs_cleared.emit()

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
        criticals = []
        for l in self.logs:
            if l["level"] in ("error", "warn"):
                loc = f" ({l['file']}:{l['line']})" if l.get("file") else (f" (Line: {l['line']})" if l["line"] > 0 else "")
                criticals.append(f"- {l['message']}{loc}")
        if not criticals:
            return
        if i18n.current_lang == "en":
            prompt = "The following diagnostic and runtime issues were detected in the project. Analyze and fix all of them:\n" + "\n".join(criticals[:6])
        else:
            prompt = "Projede aşağıdaki teşhis ve çalışma zamanı sorunları tespit edildi. Tümünü analiz edip düzelt:\n" + "\n".join(criticals[:6])
        self.fix_error_requested.emit(prompt)
