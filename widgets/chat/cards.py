import time
from datetime import datetime
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QTextEdit, QFrame, QSizePolicy
)
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QFont, QTextCursor
from core.i18n import i18n
from core.settings_manager import settings
from ui.icons import get_svg_icon


class LiveFloatingThoughtBar(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.hide()
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        self.font_size = settings.get("font_size_chat", 13)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 4)
        layout.setSpacing(0)

        self.box = QFrame()
        self.box.setMinimumWidth(0)
        self.box.setStyleSheet("background-color: #120e17; border: 1px solid rgba(168, 85, 247, 0.45); border-radius: 8px;")
        b_layout = QVBoxLayout(self.box)
        b_layout.setContentsMargins(8, 6, 8, 6)
        b_layout.setSpacing(4)

        top_h = QHBoxLayout()
        icon_lbl = QLabel()
        icon_lbl.setFixedSize(13, 13)
        icon_lbl.setPixmap(get_svg_icon("brain", color="#c084fc", size=13).pixmap(13, 13))
        icon_lbl.setStyleSheet("border:none; background:transparent;")
        top_h.addWidget(icon_lbl)

        self.lbl_head = QLabel(i18n.t("thought_bar_title"))
        self.lbl_head.setMinimumWidth(0)
        self.lbl_head.setStyleSheet("color: #d8b4fe; font-size: 11px; font-weight: bold; border: none; background: transparent;")
        top_h.addWidget(self.lbl_head, 1)
        b_layout.addLayout(top_h)

        self.txt_content = QTextEdit()
        self.txt_content.setReadOnly(True)
        self.txt_content.setFixedHeight(75)
        self.txt_content.setMinimumWidth(0)
        self.set_font_size(self.font_size)
        b_layout.addWidget(self.txt_content)
        layout.addWidget(self.box)

    def update_ui_theme(self, theme_mode):
        is_light = (theme_mode == "light")
        bg = "#f3e8ff" if is_light else "#120e17"
        border = "rgba(147, 51, 234, 0.35)" if is_light else "rgba(168, 85, 247, 0.45)"
        head_c = "#6b21a8" if is_light else "#d8b4fe"
        txt_c = "#3b0764" if is_light else "#e9d5ff"
        self.box.setStyleSheet(f"background-color: {bg}; border: 1px solid {border}; border-radius: 8px;")
        self.lbl_head.setStyleSheet(f"color: {head_c}; font-size: 11px; font-weight: bold; border: none; background: transparent;")
        f = max(9, self.font_size - 2)
        self.txt_content.setStyleSheet(f"background: transparent; color: {txt_c}; border: none; font-size: {f}px;")

    def retranslate_ui(self):
        self.lbl_head.setText(i18n.t("thought_bar_title"))

    def set_font_size(self, size):
        self.font_size = size
        f = max(9, size - 2)
        self.txt_content.setFont(QFont("DejaVu Sans Mono", f))
        is_light = (settings.get_effective_theme() == "light")
        txt_c = "#3b0764" if is_light else "#e9d5ff"
        self.txt_content.setStyleSheet(f"background: transparent; color: {txt_c}; border: none; font-size: {f}px;")

    def start_thinking(self):
        self.lbl_head.setText(i18n.t("thought_bar_title"))
        self.txt_content.clear()
        self.show()

    def append_chunk(self, text):
        if not self.isVisible():
            self.show()
        cursor = self.txt_content.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        cursor.insertText(text)
        self.txt_content.setTextCursor(cursor)
        self.txt_content.ensureCursorVisible()

    def finish_thinking(self):
        self.hide()


class AgentExecutionTraceCard(QFrame):
    file_open_requested = pyqtSignal(str)
    delete_requested = pyqtSignal(object)
    size_changed = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.is_expanded = True
        self.thought_expanded = False
        self.start_time = time.time()
        self.final_duration = None
        self.current_overall_status = "running"
        self.font_size = settings.get("font_size_chat", 13)
        self.steps_map = {}
        self.setObjectName("agentTraceCard")

        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)

        self.setStyleSheet("""
            QFrame#agentTraceCard {
                background-color: #18181b;
                border: 1px solid #3f3f46;
                border-left: 3px solid #38bdf8;
                border-radius: 8px;
                margin: 0px;
            }
        """)

        self.main_layout = QVBoxLayout(self)
        self.main_layout.setContentsMargins(10, 8, 10, 8)
        self.main_layout.setSpacing(6)

        top_h = QHBoxLayout()
        top_h.setContentsMargins(0, 0, 0, 2)
        top_h.setSpacing(6)

        icon_lbl = QLabel()
        icon_lbl.setFixedSize(14, 14)
        icon_lbl.setPixmap(get_svg_icon("zap", color="#38bdf8", size=14).pixmap(14, 14))
        icon_lbl.setStyleSheet("border:none; background:transparent;")
        top_h.addWidget(icon_lbl)

        self.lbl_title = QLabel(i18n.t("trace_title"))
        self.lbl_title.setMinimumWidth(0)
        self.lbl_title.setWordWrap(True)
        self.lbl_title.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.lbl_title.setStyleSheet("color: #f1f5f9; font-size: 11.5px; font-weight: bold; border:none; background:transparent;")
        top_h.addWidget(self.lbl_title, 1)

        self.lbl_status_badge = QLabel(i18n.t("trace_running"))
        self.lbl_status_badge.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.lbl_status_badge.setStyleSheet("color: #38bdf8; background: rgba(56, 189, 248, 0.15); border: 1px solid rgba(56, 189, 248, 0.4); padding: 2px 6px; border-radius: 8px; font-size: 9.5px; font-weight: bold;")
        top_h.addWidget(self.lbl_status_badge)

        self.btn_toggle = QPushButton("▲")
        self.btn_toggle.setFixedSize(18, 18)
        self.btn_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_toggle.setStyleSheet("background: transparent; border: none; color: #a1a1aa; font-size: 10px; font-weight: bold;")
        self.btn_toggle.clicked.connect(self._toggle_expand)
        top_h.addWidget(self.btn_toggle)

        btn_del = QPushButton()
        btn_del.setFixedSize(16, 16)
        btn_del.setIcon(get_svg_icon("x", color="#71717a", size=10))
        btn_del.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_del.setStyleSheet("background: transparent; border: none;")
        btn_del.clicked.connect(lambda: self.delete_requested.emit(self))
        top_h.addWidget(btn_del)
        self.main_layout.addLayout(top_h)

        self.steps_container = QWidget()
        self.steps_container.setMinimumWidth(0)
        self.steps_container.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.steps_layout = QVBoxLayout(self.steps_container)
        self.steps_layout.setContentsMargins(0, 2, 0, 2)
        self.steps_layout.setSpacing(5)
        self.main_layout.addWidget(self.steps_container)

        self.thought_box = QFrame()
        self.thought_box.setMinimumWidth(0)
        self.thought_box.setStyleSheet("background: #110e17; border: 1px solid rgba(168, 85, 247, 0.3); border-radius: 6px; padding: 4px;")
        tb_layout = QVBoxLayout(self.thought_box)
        tb_layout.setContentsMargins(6, 4, 6, 4)
        tb_layout.setSpacing(2)

        self.txt_thought = QTextEdit()
        self.txt_thought.setReadOnly(True)
        self.txt_thought.setFixedHeight(65)
        self.txt_thought.setMinimumWidth(0)
        self.txt_thought.setFont(QFont("DejaVu Sans Mono", 10))
        self.txt_thought.setStyleSheet("background: transparent; color: #e9d5ff; border: none; font-size: 10px;")
        tb_layout.addWidget(self.txt_thought)
        self.thought_box.hide()
        self.main_layout.addWidget(self.thought_box)

    def retranslate_ui(self):
        self.lbl_title.setText(i18n.t("trace_title"))
        if self.current_overall_status == "completed" and self.final_duration is not None:
            self.lbl_status_badge.setText(f"✓ {self.final_duration}s")
        elif self.current_overall_status == "failed":
            self.lbl_status_badge.setText(f"✕ {i18n.t('trace_failed')}")
        else:
            self.lbl_status_badge.setText(i18n.t("trace_running"))

        for step in self.steps_map.values():
            btn = step.get("btn_action")
            s_type = step.get("step_type")
            if btn:
                if s_type == "thought":
                    btn.setText(f"🧠 {i18n.t('trace_toggle_thought')}")
                else:
                    btn.setText(f"📄 {i18n.t('chat_btn_open')}")

    def update_ui_theme(self, theme_mode):
        is_light = (theme_mode == "light")
        bg = "#ffffff" if is_light else "#18181b"
        border = "#cbd5e1" if is_light else "#3f3f46"
        accent = "#0284c7" if is_light else "#38bdf8"
        title_c = "#0f172a" if is_light else "#f1f5f9"
        row_bg = "#f8fafc" if is_light else "rgba(39, 39, 42, 0.45)"
        row_b = "#e2e8f0" if is_light else "rgba(63, 63, 70, 0.5)"
        detail_c = "#475569" if is_light else "#94a3b8"
        tb_bg = "#f3e8ff" if is_light else "#110e17"
        tb_txt = "#3b0764" if is_light else "#e9d5ff"

        self.setStyleSheet(f"""
            QFrame#agentTraceCard {{
                background-color: {bg};
                border: 1px solid {border};
                border-left: 3px solid {accent};
                border-radius: 8px;
                margin: 0px;
            }}
        """)
        self.lbl_title.setStyleSheet(f"color: {title_c}; font-size: 11.5px; font-weight: bold; border:none; background:transparent;")
        self.thought_box.setStyleSheet(f"background: {tb_bg}; border: 1px solid rgba(168, 85, 247, 0.3); border-radius: 6px; padding: 4px;")
        f = max(9, getattr(self, "font_size", 13) - 2)
        self.txt_thought.setStyleSheet(f"background: transparent; color: {tb_txt}; border: none; font-size: {f}px;")
        for step in self.steps_map.values():
            step["widget"].setStyleSheet(f"QFrame {{ background: {row_bg}; border: 1px solid {row_b}; border-radius: 6px; }}")
            step["title"].setStyleSheet(f"color: {title_c}; font-size: 10.5px; font-weight: 600; border:none; background:transparent; padding-bottom: 1px;")
            step["detail"].setStyleSheet(f"color: {detail_c}; font-size: 9.5px; font-family: monospace; border:none; background:transparent;")

    def set_font_size(self, size):
        self.font_size = size
        f = max(9, size - 2)
        self.txt_thought.setFont(QFont("DejaVu Sans Mono", f))
        is_light = (settings.get_effective_theme() == "light")
        tb_txt = "#3b0764" if is_light else "#e9d5ff"
        self.txt_thought.setStyleSheet(f"background: transparent; color: {tb_txt}; border: none; font-size: {f}px;")

    def _toggle_expand(self):
        self.is_expanded = not self.is_expanded
        self.steps_container.setVisible(self.is_expanded)
        self.btn_toggle.setText("▲" if self.is_expanded else "▼")
        self.steps_container.updateGeometry()
        self.updateGeometry()
        self.size_changed.emit()

    def toggle_thought_box(self):
        self.thought_expanded = not self.thought_expanded
        self.thought_box.setVisible(self.thought_expanded)
        self.updateGeometry()
        self.size_changed.emit()

    def append_thought(self, chunk):
        cursor = self.txt_thought.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        cursor.insertText(chunk)
        self.txt_thought.setTextCursor(cursor)
        self.txt_thought.ensureCursorVisible()
        doc_h = int(self.txt_thought.document().size().height()) + 8
        new_h = max(50, min(doc_h, 150))
        if self.txt_thought.height() != new_h:
            self.txt_thought.setFixedHeight(new_h)
            if self.thought_expanded:
                self.size_changed.emit()

    def update_stage(self, step_id, step_type, title, detail, status, target_file=""):
        if step_id not in self.steps_map:
            is_light = (settings.get_effective_theme() == "light")
            row_bg = "#f8fafc" if is_light else "rgba(39, 39, 42, 0.45)"
            row_b = "#e2e8f0" if is_light else "rgba(63, 63, 70, 0.5)"
            title_c = "#0f172a" if is_light else "#e2e8f0"
            detail_c = "#475569" if is_light else "#94a3b8"

            row = QFrame()
            row.setMinimumWidth(0)
            row.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            row.setStyleSheet(f"QFrame {{ background: {row_bg}; border: 1px solid {row_b}; border-radius: 6px; }}")
            r_layout = QHBoxLayout(row)
            r_layout.setContentsMargins(6, 5, 6, 5)
            r_layout.setSpacing(6)

            lbl_icon = QLabel()
            lbl_icon.setStyleSheet("border:none; background:transparent;")
            lbl_icon.setFixedSize(14, 14)
            r_layout.addWidget(lbl_icon, 0, Qt.AlignmentFlag.AlignTop)

            info_layout = QVBoxLayout()
            info_layout.setSpacing(2)
            info_layout.setContentsMargins(0, 0, 0, 0)

            lbl_step_title = QLabel(title)
            lbl_step_title.setMinimumWidth(0)
            lbl_step_title.setWordWrap(True)
            lbl_step_title.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            lbl_step_title.setStyleSheet(f"color: {title_c}; font-size: 10.5px; font-weight: 600; border:none; background:transparent; padding-bottom: 1px;")

            lbl_step_detail = QLabel(detail)
            lbl_step_detail.setMinimumWidth(0)
            lbl_step_detail.setWordWrap(True)
            lbl_step_detail.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            lbl_step_detail.setStyleSheet(f"color: {detail_c}; font-size: 9.5px; font-family: monospace; border:none; background:transparent;")

            info_layout.addWidget(lbl_step_title)
            info_layout.addWidget(lbl_step_detail)
            r_layout.addLayout(info_layout, 1)

            btn_action = None
            if step_type == "thought":
                btn_action = QPushButton(f"🧠 {i18n.t('trace_toggle_thought')}")
                btn_action.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
                btn_action.setCursor(Qt.CursorShape.PointingHandCursor)
                btn_action.setStyleSheet("background: rgba(168, 85, 247, 0.15); color: #d8b4fe; border: 1px solid rgba(168, 85, 247, 0.4); border-radius: 4px; padding: 2px 6px; font-size: 9px; font-weight: bold;")
                btn_action.clicked.connect(self.toggle_thought_box)
                r_layout.addWidget(btn_action, 0, Qt.AlignmentFlag.AlignVCenter)

            elif target_file:
                btn_action = QPushButton(f"📄 {i18n.t('chat_btn_open')}")
                btn_action.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
                btn_action.setCursor(Qt.CursorShape.PointingHandCursor)
                btn_action.setStyleSheet("background: rgba(56, 189, 248, 0.15); color: #38bdf8; border: 1px solid rgba(56, 189, 248, 0.4); border-radius: 4px; padding: 2px 6px; font-size: 9px; font-weight: bold;")
                btn_action.clicked.connect(lambda _, f=target_file: self.file_open_requested.emit(f))
                r_layout.addWidget(btn_action, 0, Qt.AlignmentFlag.AlignVCenter)

            lbl_status_icon = QLabel()
            lbl_status_icon.setStyleSheet("border:none; background:transparent;")
            lbl_status_icon.setFixedSize(14, 14)
            r_layout.addWidget(lbl_status_icon, 0, Qt.AlignmentFlag.AlignVCenter)

            self.steps_layout.addWidget(row)
            self.steps_map[step_id] = {
                "widget": row,
                "step_type": step_type,
                "icon": lbl_icon,
                "title": lbl_step_title,
                "detail": lbl_step_detail,
                "status_icon": lbl_status_icon,
                "btn_action": btn_action,
                "status": status,
                "target_file": target_file or "",
            }

        step = self.steps_map[step_id]
        step["status"] = status
        if target_file:
            step["target_file"] = target_file
        step["title"].setText(title)
        step["detail"].setText(detail)
        step["detail"].setVisible(bool(detail))

        type_icon_map = {
            "context": ("folder", "#38bdf8"),
            "memory": ("menu", "#94a3b8"),
            "llm": ("cpu", "#38bdf8"),
            "thought": ("brain", "#c084fc"),
            "tool": ("tools", "#facc15"),
            "diagnostics": ("check_circle", "#4ade80"),
            "done": ("check", "#4ade80"),
            "error": ("alert_circle", "#ef4444")
        }
        icon_name, icon_col = type_icon_map.get(step_type, ("zap", "#38bdf8"))
        step["icon"].setPixmap(get_svg_icon(icon_name, color=icon_col, size=12).pixmap(12, 12))

        if status == "running":
            step["status_icon"].setPixmap(get_svg_icon("refresh", color="#38bdf8", size=10).pixmap(10, 10))
        elif status == "completed":
            step["status_icon"].setPixmap(get_svg_icon("check", color="#4ade80", size=11).pixmap(11, 11))
        elif status == "failed":
            step["status_icon"].setPixmap(get_svg_icon("x", color="#ef4444", size=10).pixmap(10, 10))

        if step_type == "done" and status == "completed":
            self.current_overall_status = "completed"
            self.final_duration = round(time.time() - self.start_time, 1)
            self.lbl_status_badge.setText(f"✓ {self.final_duration}s")
            self.lbl_status_badge.setStyleSheet("color: #4ade80; background: rgba(16, 185, 129, 0.15); border: 1px solid rgba(16, 185, 129, 0.4); padding: 2px 6px; border-radius: 8px; font-size: 9.5px; font-weight: bold;")
        elif step_type == "error" and status == "failed":
            self.current_overall_status = "failed"
            self.lbl_status_badge.setText(f"✕ {i18n.t('trace_failed')}")
            self.lbl_status_badge.setStyleSheet("color: #ef4444; background: rgba(239, 68, 68, 0.15); border: 1px solid rgba(239, 68, 68, 0.4); padding: 2px 6px; border-radius: 8px; font-size: 9.5px; font-weight: bold;")

        step["widget"].updateGeometry()
        self.steps_container.updateGeometry()
        self.updateGeometry()
        self.size_changed.emit()

    def get_completed_tool_summary(self):
        """Bu turda başarıyla tamamlanan araç adımlarının kısa özetini döner."""
        items = []
        for step in self.steps_map.values():
            if step.get("step_type") == "tool" and step.get("status") == "completed":
                t = step["title"].text().strip()
                if t and t not in items:
                    items.append(t)
        return items[:8]


class MessageBubble(QWidget):
    delete_requested = pyqtSignal(object)

    def __init__(self, role, text="", timestamp="", font_size=None, parent=None):
        super().__init__(parent)
        self.role = role
        self.timestamp = timestamp or datetime.now().strftime("%H:%M")
        self.font_size = font_size or settings.get("font_size_chat", 13)
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)

        main_layout = QHBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(4)

        self.bubble_box = QFrame()
        self.bubble_box.setMinimumWidth(0)
        self.bubble_box.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)

        box_layout = QVBoxLayout(self.bubble_box)
        box_layout.setContentsMargins(10, 8, 10, 10)
        box_layout.setSpacing(4)

        top_h = QHBoxLayout()
        top_h.setContentsMargins(0, 0, 0, 0)
        self.lbl_role = QLabel(i18n.t("chat_role_user") if role == "user" else i18n.t("chat_role_assistant"))
        self.lbl_role.setMinimumWidth(0)
        self.lbl_role.setStyleSheet(f"font-size: 10.5px; font-weight: bold; border:none; background:transparent; color: {'#bfdbfe' if role=='user' else '#38bdf8'};")
        top_h.addWidget(self.lbl_role)

        lbl_time = QLabel(self.timestamp)
        lbl_time.setMinimumWidth(0)
        lbl_time.setStyleSheet("font-size: 9.5px; color: rgba(255,255,255,0.45); border:none; background:transparent; margin-left: 4px;")
        top_h.addWidget(lbl_time)
        top_h.addStretch()

        btn_del = QPushButton()
        btn_del.setFixedSize(16, 16)
        btn_del.setIcon(get_svg_icon("x", color="#94a3b8", size=10))
        btn_del.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_del.setStyleSheet("background: transparent; border: none;")
        btn_del.clicked.connect(lambda: self.delete_requested.emit(self))
        top_h.addWidget(btn_del)
        box_layout.addLayout(top_h)

        self.content_lbl = QLabel(text)
        self.content_lbl.setMinimumWidth(0)
        self.content_lbl.setWordWrap(True)
        self.content_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.content_lbl.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)

        main_layout.addWidget(self.bubble_box)
        self.lbl_time = lbl_time
        self.update_ui_theme(settings.get_effective_theme())
        box_layout.addWidget(self.content_lbl)

    def retranslate_ui(self):
        self.lbl_role.setText(i18n.t("chat_role_user") if self.role == "user" else i18n.t("chat_role_assistant"))

    def update_ui_theme(self, theme_mode):
        is_light = (theme_mode == "light")
        if self.role == "user":
            self.bubble_box.setStyleSheet("QFrame { background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #1d4ed8, stop:1 #2563eb); border: none; border-radius: 10px; border-bottom-right-radius: 2px; }")
            self.lbl_role.setStyleSheet("font-size: 10.5px; font-weight: bold; border:none; background:transparent; color: #dbeafe;")
            self.lbl_time.setStyleSheet("font-size: 9.5px; color: rgba(255,255,255,0.65); border:none; background:transparent; margin-left: 4px;")
        else:
            bg = "#ffffff" if is_light else "#1e1e24"
            bdr = "#cbd5e1" if is_light else "#2f2f38"
            role_c = "#0284c7" if is_light else "#38bdf8"
            time_c = "#64748b" if is_light else "rgba(255,255,255,0.45)"
            self.bubble_box.setStyleSheet(f"QFrame {{ background-color: {bg}; border: 1px solid {bdr}; border-radius: 10px; border-bottom-left-radius: 2px; }}")
            self.lbl_role.setStyleSheet(f"font-size: 10.5px; font-weight: bold; border:none; background:transparent; color: {role_c};")
            self.lbl_time.setStyleSheet(f"font-size: 9.5px; color: {time_c}; border:none; background:transparent; margin-left: 4px;")
        self.set_font_size(self.font_size)

    def set_font_size(self, size):
        self.font_size = size
        is_light = (settings.get_effective_theme() == "light")
        color = "#ffffff" if self.role == "user" else ("#0f172a" if is_light else "#e2e8f0")
        self.content_lbl.setStyleSheet(f"color: {color}; font-size: {size}px; padding-bottom: 2px; border: none; background: transparent;")
        self.content_lbl.updateGeometry()
        self.bubble_box.updateGeometry()
        self.updateGeometry()

    def append_text(self, new_chunk):
        current = self.content_lbl.text()
        self.content_lbl.setText(current + new_chunk)
        self.content_lbl.updateGeometry()
        self.bubble_box.updateGeometry()
        self.updateGeometry()

    def set_turn_text(self, turn_idx, clean_text):
        if not hasattr(self, "_turns_dict"):
            self._turns_dict = {}
        self._turns_dict[turn_idx] = clean_text.strip()
        combined = "\n\n".join([txt for _, txt in sorted(self._turns_dict.items()) if txt])
        self.content_lbl.setText(combined)
        self.content_lbl.updateGeometry()
        self.bubble_box.updateGeometry()
        self.updateGeometry()


class ErrorAlertCard(QFrame):
    fix_all_requested = pyqtSignal(str)
    delete_requested = pyqtSignal(object)

    def __init__(self, errors_list, parent=None):
        super().__init__(parent)
        self.errors = errors_list
        self.setObjectName("errorAlertCard")
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.setStyleSheet("QFrame#errorAlertCard { background: rgba(69, 10, 10, 0.45); border: 1px solid #dc2626; border-left: 3px solid #ef4444; border-radius: 6px; margin: 0px; }")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 6, 8, 6)
        layout.setSpacing(4)

        top_h = QHBoxLayout()
        top_h.setSpacing(4)

        icon_lbl = QLabel()
        icon_lbl.setFixedSize(13, 13)
        icon_lbl.setPixmap(get_svg_icon("alert_triangle", color="#ef4444", size=13).pixmap(13, 13))
        icon_lbl.setStyleSheet("border:none; background:transparent;")
        top_h.addWidget(icon_lbl)

        title_msg = i18n.t("chat_error_card_title").replace("{count}", str(len(errors_list)))
        self.lbl_title = QLabel(title_msg)
        self.lbl_title.setMinimumWidth(0)
        self.lbl_title.setWordWrap(True)
        self.lbl_title.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.lbl_title.setStyleSheet("color: #fca5a5; font-size: 10.5px; font-weight: bold; border:none; background:transparent;")
        top_h.addWidget(self.lbl_title, 1)

        self.btn_auto_fix = QPushButton(f" {i18n.t('chat_btn_repair')}")
        self.btn_auto_fix.setIcon(get_svg_icon("zap", color="#ffffff", size=10))
        self.btn_auto_fix.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_auto_fix.setStyleSheet("QPushButton { background: #dc2626; color: #fff; font-size: 9.5px; font-weight: bold; border: none; border-radius: 3px; padding: 2px 5px; } QPushButton:hover { background: #b91c1c; }")
        self.btn_auto_fix.clicked.connect(self._on_fix_clicked)
        top_h.addWidget(self.btn_auto_fix)

        btn_del = QPushButton()
        btn_del.setFixedSize(14, 14)
        btn_del.setIcon(get_svg_icon("x", color="#71717a", size=9))
        btn_del.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_del.setStyleSheet("background: transparent; border: none;")
        btn_del.clicked.connect(lambda: self.delete_requested.emit(self))
        top_h.addWidget(btn_del)
        layout.addLayout(top_h)

        sample = errors_list[:2]
        text_body = "\n".join([f"• {e}" for e in sample])
        self.lbl_desc = QLabel(text_body)
        self.lbl_desc.setMinimumWidth(0)
        self.lbl_desc.setWordWrap(True)
        self.lbl_desc.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        layout.addWidget(self.lbl_desc)
        self.update_ui_theme(settings.get_effective_theme())

    def update_ui_theme(self, theme_mode):
        is_light = (theme_mode == "light")
        bg = "#fef2f2" if is_light else "rgba(69, 10, 10, 0.45)"
        title_c = "#b91c1c" if is_light else "#fca5a5"
        desc_c = "#7f1d1d" if is_light else "#fecaca"
        self.setStyleSheet(f"QFrame#errorAlertCard {{ background: {bg}; border: 1px solid #dc2626; border-left: 3px solid #ef4444; border-radius: 6px; margin: 0px; }}")
        self.lbl_title.setStyleSheet(f"color: {title_c}; font-size: 10.5px; font-weight: bold; border:none; background:transparent;")
        self.lbl_desc.setStyleSheet(f"color: {desc_c}; font-size: 10px; font-family: monospace; border:none; background:transparent;")

    def retranslate_ui(self):
        self.lbl_title.setText(i18n.t("chat_error_card_title").replace("{count}", str(len(self.errors))))
        self.btn_auto_fix.setText(f" {i18n.t('chat_btn_repair')}")

    def _on_fix_clicked(self):
        err_msg = "\n".join(self.errors[:3])
        if i18n.current_lang == "en":
            prompt = f"Fix the following preview and diagnostic errors:\n```text\n{err_msg}\n```"
        else:
            prompt = f"Aşağıdaki önizleme ve teşhis hatalarını çöz:\n```text\n{err_msg}\n```"
        self.fix_all_requested.emit(prompt)


class ThoughtBubbleCard(QWidget):
    delete_requested = pyqtSignal(object)
    def __init__(self, thought_text="", parent=None):
        super().__init__(parent); self.hide()
    def append_chunk(self, chunk): pass
    def mark_completed(self, duration=None): pass
    def set_font_size(self, size): pass

AgentActivityGroupCard = AgentExecutionTraceCard
AgentActionCard = AgentExecutionTraceCard
