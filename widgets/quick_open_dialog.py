import os
from PyQt6.QtWidgets import (
    QDialog, QWidget, QVBoxLayout, QHBoxLayout, QLineEdit, QListWidget,
    QListWidgetItem, QLabel, QGraphicsDropShadowEffect, QApplication
)
from PyQt6.QtCore import Qt, pyqtSignal, QPoint
from PyQt6.QtGui import QColor
from ui.icons import get_svg_icon
from core.i18n import i18n
from core.settings_manager import settings

_QUICK_OPEN_IGNORED = {
    ".git", "venv", ".venv", "env", "node_modules", "__pycache__",
    ".snapshots", "dist", "build", "target", ".idea", ".vscode",
}

class QuickOpenDialog(QDialog):
    file_selected = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.Popup)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFixedWidth(540)
        self.all_files = []

        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(25)
        shadow.setColor(QColor(0, 0, 0, 180))
        shadow.setOffset(0, 8)
        self.setGraphicsEffect(shadow)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)

        self.container = QWidget()
        c_layout = QVBoxLayout(self.container)
        c_layout.setContentsMargins(8, 8, 8, 8)
        c_layout.setSpacing(6)

        search_box = QHBoxLayout()
        icon_lbl = QLabel()
        icon_lbl.setPixmap(get_svg_icon("search", color="#38bdf8", size=14).pixmap(14, 14))
        icon_lbl.setStyleSheet("border:none; background:transparent;")
        search_box.addWidget(icon_lbl)

        self.txt_search = QLineEdit()
        self.txt_search.setPlaceholderText(i18n.t("filter_files") or "Dosya ara (Ctrl+P)...")
        self.txt_search.textChanged.connect(self._filter_list)
        search_box.addWidget(self.txt_search, 1)
        c_layout.addLayout(search_box)

        self.list_widget = QListWidget()
        self.list_widget.setFixedHeight(220)
        self.list_widget.itemClicked.connect(self._on_item_clicked)
        self.list_widget.itemActivated.connect(self._on_item_clicked)
        c_layout.addWidget(self.list_widget)

        layout.addWidget(self.container)
        self._apply_theme()

    def _apply_theme(self):
        is_light = (settings.get_effective_theme() == "light")
        bg = "#ffffff" if is_light else "#1e1e1e"
        bg_list = "#f8fafc" if is_light else "#18181b"
        bdr_list = "#cbd5e1" if is_light else "#27272a"
        txt = "#0f172a" if is_light else "#e2e8f0"
        accent = "#0284c7" if is_light else "#38bdf8"
        self.container.setStyleSheet(f"""
            QWidget {{
                background-color: {bg};
                border: 1px solid {accent};
                border-radius: 8px;
            }}
        """)
        self.txt_search.setStyleSheet(f"background: transparent; border: none; color: {txt}; font-size: 13px; padding: 2px;")
        self.list_widget.setStyleSheet(f"""
            QListWidget {{
                background: {bg_list};
                border: 1px solid {bdr_list};
                border-radius: 6px;
                color: {txt};
                font-family: monospace;
                font-size: 11.5px;
            }}
            QListWidget::item {{
                padding: 6px 8px;
                border-radius: 4px;
            }}
            QListWidget::item:selected {{
                background-color: #2563eb;
                color: #ffffff;
            }}
        """)

    def show_dialog(self, project_dir, parent_window):
        self._apply_theme()
        self.txt_search.setPlaceholderText(i18n.t("filter_files") or "Dosya ara (Ctrl+P)...")
        self.all_files.clear()
        self.list_widget.clear()
        self.txt_search.clear()

        if project_dir and os.path.exists(project_dir):
            for root, dirs, files in os.walk(project_dir):
                dirs[:] = sorted(d for d in dirs if d not in _QUICK_OPEN_IGNORED)
                for f in sorted(files):
                    full_p = os.path.join(root, f)
                    rel_p = os.path.relpath(full_p, project_dir)
                    self.all_files.append((rel_p, full_p))

        self._filter_list("")

        if parent_window:
            geo = parent_window.geometry()
            x = geo.x() + (geo.width() - self.width()) // 2
            y = geo.y() + 65
            self.move(QPoint(x, y))

        self.show()
        self.raise_()
        self.txt_search.setFocus()

    def _filter_list(self, query):
        q = query.lower().strip()
        self.list_widget.clear()
        for rel_p, full_p in self.all_files:
            if not q or q in rel_p.lower():
                item = QListWidgetItem(f"📄  {rel_p}")
                item.setData(Qt.ItemDataRole.UserRole, full_p)
                self.list_widget.addItem(item)
        if self.list_widget.count() > 0:
            self.list_widget.setCurrentRow(0)

    def _on_item_clicked(self, item):
        full_p = item.data(Qt.ItemDataRole.UserRole)
        if full_p:
            self.file_selected.emit(full_p)
            self.close()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Down:
            cur = self.list_widget.currentRow()
            if cur < self.list_widget.count() - 1:
                self.list_widget.setCurrentRow(cur + 1)
        elif event.key() == Qt.Key.Key_Up:
            cur = self.list_widget.currentRow()
            if cur > 0:
                self.list_widget.setCurrentRow(cur - 1)
        elif event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            cur_item = self.list_widget.currentItem()
            if cur_item:
                self._on_item_clicked(cur_item)
        elif event.key() == Qt.Key.Key_Escape:
            self.close()
        else:
            super().keyPressEvent(event)
