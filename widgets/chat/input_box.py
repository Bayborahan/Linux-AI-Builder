import os
import re
import tempfile
import time
from PyQt6.QtWidgets import QTextEdit, QListWidget, QApplication
from PyQt6.QtCore import Qt, pyqtSignal, QPoint
from PyQt6.QtGui import QTextCursor
from core.settings_manager import settings

_MENTION_IGNORED_DIRS = frozenset({
    ".git", "venv", ".venv", "env", "node_modules", "__pycache__",
    ".snapshots", "dist", "build", "target", ".idea", ".vscode",
})

class ExpandingInputTextEdit(QTextEdit):
    submit_requested = pyqtSignal()
    files_dropped = pyqtSignal(list)
    image_pasted = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(38)
        self.font_size = 13
        self.setAcceptDrops(True)
        self.textChanged.connect(self._on_text_changed)

        self.popup = QListWidget(self)
        self.popup.setWindowFlags(Qt.WindowType.ToolTip | Qt.WindowType.FramelessWindowHint)
        self.popup.itemClicked.connect(self._on_item_selected)
        self.popup.hide()
        self.update_ui_theme(settings.get_effective_theme())

    def update_ui_theme(self, theme_mode):
        is_light = (theme_mode == "light")
        txt_col = "#0f172a" if is_light else "#e2e8f0"
        pop_bg = "#ffffff" if is_light else "#1e1e24"
        pop_bdr = "#0284c7" if is_light else "#38bdf8"
        self.setStyleSheet(f"background: transparent; border: none; color: {txt_col}; font-size: {self.font_size}px; padding: 4px;")
        self.popup.setStyleSheet(f"""
            QListWidget {{
                background-color: {pop_bg};
                border: 1px solid {pop_bdr};
                border-radius: 6px;
                color: {txt_col};
                font-family: monospace;
                font-size: 11px;
                padding: 4px;
            }}
            QListWidget::item {{ padding: 4px 8px; border-radius: 4px; }}
            QListWidget::item:selected {{ background-color: #2563eb; color: #fff; }}
        """)

    def set_font_size(self, size):
        self.font_size = size
        is_light = (settings.get_effective_theme() == "light")
        txt_col = "#0f172a" if is_light else "#e2e8f0"
        self.setStyleSheet(f"background: transparent; border: none; color: {txt_col}; font-size: {size}px; padding: 4px;")

    def focusOutEvent(self, event):
        if self.popup.isVisible() and not self.popup.hasFocus():
            self.popup.hide()
        super().focusOutEvent(event)

    def _on_text_changed(self):
        doc_height = int(self.document().size().height()) + 10
        self.setFixedHeight(max(38, min(doc_height, 160)))

        cursor = self.textCursor()
        pos = cursor.position()
        text_before = self.toPlainText()[:pos]

        match = re.search(r'@([a-zA-Z0-9_\-\./]*)$', text_before)
        if match:
            query = match.group(1).lower()
            self._show_mention_popup(query)
        else:
            self.popup.hide()

    def _show_mention_popup(self, query):
        main_win = self.window()
        workspace = getattr(main_win, "workspace", None)
        proj_dir = workspace.file_explorer.current_project_dir if workspace else ""

        if not proj_dir or not os.path.exists(proj_dir):
            self.popup.hide()
            return

        files = []
        for root, dirs, fnames in os.walk(proj_dir):
            dirs[:] = sorted(d for d in dirs if d not in _MENTION_IGNORED_DIRS)
            for f in sorted(fnames):
                rel = os.path.relpath(os.path.join(root, f), proj_dir)
                if not query or query in rel.lower():
                    files.append(rel)
                    if len(files) >= 24:
                        break
            if len(files) >= 24:
                break

        if not files:
            self.popup.hide()
            return

        self.popup.clear()
        for f in files[:8]:
            self.popup.addItem(f"📄 {f}")

        self.popup.setCurrentRow(0)
        cursor_rect = self.cursorRect()
        global_pos = self.mapToGlobal(QPoint(cursor_rect.left(), -min(180, len(files) * 28 + 10)))
        self.popup.move(global_pos)
        self.popup.resize(260, min(180, len(files) * 28 + 10))
        self.popup.show()

    def _on_item_selected(self, item):
        filename = item.text().replace("📄 ", "")
        cursor = self.textCursor()
        pos = cursor.position()
        text_before = self.toPlainText()[:pos]
        match = re.search(r'@([a-zA-Z0-9_\-\./]*)$', text_before)
        if match:
            start = match.start()
            cursor.setPosition(start)
            cursor.setPosition(pos, QTextCursor.MoveMode.KeepAnchor)
            cursor.insertText(f"@{filename} ")
        self.popup.hide()
        self.setFocus()

    def keyPressEvent(self, event):
        if self.popup.isVisible():
            if event.key() == Qt.Key.Key_Escape:
                self.popup.hide()
                return
            if event.key() == Qt.Key.Key_Down:
                cur = self.popup.currentRow()
                if cur < self.popup.count() - 1:
                    self.popup.setCurrentRow(cur + 1)
                return
            elif event.key() == Qt.Key.Key_Up:
                cur = self.popup.currentRow()
                if cur > 0:
                    self.popup.setCurrentRow(cur - 1)
                return
            elif event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Tab):
                item = self.popup.currentItem()
                if item:
                    self._on_item_selected(item)
                    return

        if event.key() == Qt.Key.Key_V and (event.modifiers() & Qt.KeyboardModifier.ControlModifier):
            clipboard = QApplication.clipboard()
            mime = clipboard.mimeData()
            if mime and mime.hasImage():
                img = clipboard.image()
                if not img.isNull():
                    temp_dir = tempfile.gettempdir()
                    img_path = os.path.join(temp_dir, f"mockup_{int(time.time() * 1000)}.png")
                    img.save(img_path, "PNG")
                    self.image_pasted.emit(img_path)
                    return

        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                super().keyPressEvent(event)
            else:
                self.submit_requested.emit()
        else:
            super().keyPressEvent(event)

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dropEvent(self, event):
        if event.mimeData().hasUrls():
            file_paths = [url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()]
            if file_paths:
                self.files_dropped.emit(file_paths)
                event.acceptProposedAction()
                return
        super().dropEvent(event)
