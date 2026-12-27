import os
import re
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QProgressBar, QScrollArea, QFrame, QCheckBox
)
from PyQt6.QtCore import Qt, pyqtSignal
from core.i18n import i18n
from core.settings_manager import settings
from ui.icons import get_svg_icon

class PlanViewWidget(QWidget):
    generate_plan_requested = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.current_project_dir = ""

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)

        header = QWidget()
        h_layout = QHBoxLayout(header)
        h_layout.setContentsMargins(0, 0, 0, 0)
        h_layout.setSpacing(6)

        icon_lbl = QLabel()
        icon_lbl.setPixmap(get_svg_icon("plan", color="#38bdf8", size=15).pixmap(15, 15))
        icon_lbl.setStyleSheet("border:none; background:transparent;")
        h_layout.addWidget(icon_lbl)

        self.title_lbl = QLabel(i18n.t("plan_title"))
        self.title_lbl.setStyleSheet("color: #38bdf8; font-size: 13px; font-weight: bold;")
        h_layout.addWidget(self.title_lbl)
        h_layout.addStretch()

        self.btn_refresh = QPushButton(f" {i18n.t('plan_btn_refresh')}")
        self.btn_refresh.setIcon(get_svg_icon("refresh", color="#e2e8f0", size=12))
        self.btn_refresh.setStyleSheet("background: #27272a; color: #eee; border: 1px solid #333; border-radius: 4px; padding: 3px 8px; font-size: 11px;")
        self.btn_refresh.clicked.connect(self.reload_plan)
        h_layout.addWidget(self.btn_refresh)

        layout.addWidget(header)

        self.prog_box = QFrame()
        self.prog_box.setStyleSheet("background: #18181b; border: 1px solid #27272a; border-radius: 8px; padding: 10px;")
        pb_layout = QVBoxLayout(self.prog_box)
        pb_layout.setSpacing(6)

        self.lbl_progress_status = QLabel(i18n.t("plan_progress_none"))
        self.lbl_progress_status.setStyleSheet("color: #a1a1aa; font-size: 11px; font-weight: bold;")
        pb_layout.addWidget(self.lbl_progress_status)

        self.progress_bar = QProgressBar()
        self.progress_bar.setFixedHeight(8)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setStyleSheet("""
            QProgressBar { background: #27272a; border-radius: 4px; }
            QProgressBar::chunk { background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #3b82f6, stop:1 #10b981); border-radius: 4px; }
        """)
        pb_layout.addWidget(self.progress_bar)

        layout.addWidget(self.prog_box)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setStyleSheet("QScrollArea { border: 1px solid #27272a; border-radius: 8px; background: #0c0c0e; }")

        self.tasks_container = QWidget()
        self.tasks_layout = QVBoxLayout(self.tasks_container)
        self.tasks_layout.setContentsMargins(12, 12, 12, 12)
        self.tasks_layout.setSpacing(6)
        self.tasks_layout.addStretch()

        self.scroll.setWidget(self.tasks_container)
        layout.addWidget(self.scroll, 1)

        i18n.language_changed.connect(self.retranslate_ui)

    def update_ui_theme(self, theme_mode):
        is_light = (theme_mode == "light")
        accent = "#0284c7" if is_light else "#38bdf8"
        card_bg = "#ffffff" if is_light else "#18181b"
        scroll_bg = "#f8fafc" if is_light else "#0c0c0e"
        bdr = "#cbd5e1" if is_light else "#27272a"
        btn_bg = "#e2e8f0" if is_light else "#27272a"
        btn_fg = "#0f172a" if is_light else "#eeeeee"
        muted = "#475569" if is_light else "#a1a1aa"
        self.title_lbl.setStyleSheet(f"color: {accent}; font-size: 13px; font-weight: bold;")
        self.btn_refresh.setIcon(get_svg_icon("refresh", color=btn_fg, size=12))
        self.btn_refresh.setStyleSheet(f"background: {btn_bg}; color: {btn_fg}; border: 1px solid {bdr}; border-radius: 4px; padding: 3px 8px; font-size: 11px;")
        self.prog_box.setStyleSheet(f"background: {card_bg}; border: 1px solid {bdr}; border-radius: 8px; padding: 10px;")
        self.lbl_progress_status.setStyleSheet(f"color: {muted}; font-size: 11px; font-weight: bold;")
        self.progress_bar.setStyleSheet(f"""
            QProgressBar {{ background: {'#e2e8f0' if is_light else '#27272a'}; border-radius: 4px; }}
            QProgressBar::chunk {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #3b82f6, stop:1 #10b981); border-radius: 4px; }}
        """)
        self.scroll.setStyleSheet(f"QScrollArea {{ border: 1px solid {bdr}; border-radius: 8px; background: {scroll_bg}; }}")
        self.tasks_container.setStyleSheet(f"background: {scroll_bg};")
        self.reload_plan()

    def retranslate_ui(self):
        self.title_lbl.setText(i18n.t("plan_title"))
        self.btn_refresh.setText(f" {i18n.t('plan_btn_refresh')}")
        self.reload_plan()

    def set_project_dir(self, p_dir):
        self.current_project_dir = p_dir or ""
        self.reload_plan()

    def reload_plan(self):
        while self.tasks_layout.count() > 1:
            item = self.tasks_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        is_light = (settings.get_effective_theme() == "light")
        txt_active = "#0f172a" if is_light else "#f1f5f9"
        txt_done = "#64748b" if is_light else "#94a3b8"
        h1_col = "#0284c7" if is_light else "#38bdf8"
        h3_col = "#2563eb" if is_light else "#93c5fd"

        if not self.current_project_dir or not os.path.exists(self.current_project_dir):
            self.progress_bar.setValue(0)
            self.lbl_progress_status.setText(i18n.t("plan_progress_none"))
            return

        plan_path = os.path.join(self.current_project_dir, "plan.md")
        if not os.path.exists(plan_path):
            empty_box = QWidget()
            eb_layout = QVBoxLayout(empty_box)
            eb_layout.setSpacing(12)

            empty_lbl = QLabel(i18n.t("plan_empty_desc"))
            empty_lbl.setStyleSheet(f"color: {txt_done}; font-size: 12px; line-height: 1.5;")
            eb_layout.addWidget(empty_lbl)

            btn_make_plan = QPushButton(f" {i18n.t('plan_btn_generate')}")
            btn_make_plan.setIcon(get_svg_icon("zap", color="#ffffff", size=14))
            btn_make_plan.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_make_plan.setStyleSheet("""
                QPushButton { background: #2563eb; color: #fff; border-radius: 6px; padding: 8px 16px; font-size: 12px; font-weight: bold; }
                QPushButton:hover { background: #1d4ed8; }
            """)
            btn_make_plan.clicked.connect(self.generate_plan_requested.emit)
            eb_layout.addWidget(btn_make_plan, alignment=Qt.AlignmentFlag.AlignLeft)

            self.tasks_layout.insertWidget(0, empty_box)
            self.progress_bar.setValue(0)
            self.lbl_progress_status.setText(i18n.t("plan_progress_none"))
            return

        try:
            with open(plan_path, "r", encoding="utf-8") as f:
                lines = f.readlines()

            total_tasks = 0
            completed_tasks = 0

            for line_idx, line in enumerate(lines):
                line_str = line.strip()
                if not line_str:
                    continue

                if line_str.startswith("#"):
                    level = len(line_str.split()[0])
                    text = line_str.lstrip("#").strip()
                    h_card = QLabel(text)
                    size = 14 if level <= 2 else 12
                    color = h1_col if level <= 2 else h3_col
                    h_card.setStyleSheet(f"color: {color}; font-size: {size}px; font-weight: bold; margin-top: 8px;")
                    self.tasks_layout.insertWidget(self.tasks_layout.count() - 1, h_card)

                elif line_str.startswith("- ["):
                    is_done = line_str.startswith("- [x]") or line_str.startswith("- [X]")
                    task_text = re.sub(r'^- \[[ xX]\]', '', line_str).strip()
                    total_tasks += 1
                    if is_done:
                        completed_tasks += 1

                    # '&' karakterinin Qt kısayol (mnemonic) alt çizgisine dönüşmesini önle
                    cb = QCheckBox(task_text.replace("&", "&&"))
                    cb.setChecked(is_done)
                    cb.setStyleSheet(f"QCheckBox {{ color: {txt_done if is_done else txt_active}; font-size: 12px; {'text-decoration: line-through;' if is_done else ''} }}")
                    cb.toggled.connect(lambda checked, idx=line_idx: self._on_task_toggled(idx, checked))
                    self.tasks_layout.insertWidget(self.tasks_layout.count() - 1, cb)

            if total_tasks > 0:
                percent = int((completed_tasks / total_tasks) * 100)
                self.progress_bar.setValue(percent)
                status_text = (
                    i18n.t("plan_progress_status")
                    .replace("{percent}", str(percent))
                    .replace("{done}", str(completed_tasks))
                    .replace("{total}", str(total_tasks))
                )
                self.lbl_progress_status.setText(status_text)
            else:
                self.progress_bar.setValue(0)
                self.lbl_progress_status.setText(i18n.t("plan_progress_none"))

        except Exception as e:
            err_lbl = QLabel(f"⚠️ {str(e)}")
            err_lbl.setStyleSheet("color: #ef4444; font-size: 11px;")
            self.tasks_layout.insertWidget(0, err_lbl)

    def _on_task_toggled(self, line_idx, checked):
        if not self.current_project_dir:
            return
        plan_path = os.path.join(self.current_project_dir, "plan.md")
        if not os.path.exists(plan_path):
            return
        try:
            with open(plan_path, "r", encoding="utf-8") as f:
                lines = f.readlines()
            if 0 <= line_idx < len(lines) and lines[line_idx].strip().startswith("- ["):
                prefix = "- [x] " if checked else "- [ ] "
                lines[line_idx] = re.sub(r'^(\s*)- \[[ xX]\]\s*', rf'\1{prefix}', lines[line_idx])
                with open(plan_path, "w", encoding="utf-8") as f:
                    f.writelines(lines)
            self.reload_plan()
        except Exception:
            pass
