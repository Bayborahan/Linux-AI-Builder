import os
import pty
import select
import re
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QTextEdit, QStackedWidget
)
from PyQt6.QtCore import QSocketNotifier, Qt, pyqtSignal
from PyQt6.QtGui import QFont, QTextCursor
from core.settings_manager import settings

class TerminalSession(QWidget):
    def __init__(self, start_dir, font_size, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self.terminal_view = QTextEdit()
        self.terminal_view.setReadOnly(True)
        layout.addWidget(self.terminal_view)

        self.font_size = font_size
        self.set_font_size(font_size)

        self.master_fd, slave_fd = pty.openpty()
        self.pid = os.fork()

        if self.pid == 0:
            os.setsid()
            os.dup2(slave_fd, 0)
            os.dup2(slave_fd, 1)
            os.dup2(slave_fd, 2)
            os.close(slave_fd)
            os.close(self.master_fd)

            try:
                os.chdir(start_dir)
            except Exception:
                pass

            os.environ["TERM"] = "xterm-256color"
            os.environ["COLORTERM"] = "truecolor"
            os.execlp("bash", "bash", "--login")
        else:
            os.close(slave_fd)
            self.notifier = QSocketNotifier(self.master_fd, QSocketNotifier.Type.Read, self)
            self.notifier.activated.connect(self._read_output)

        self.terminal_view.installEventFilter(self)

    def set_font_size(self, size):
        self.font_size = size
        font = QFont("DejaVu Sans Mono", size)
        self.terminal_view.setFont(font)
        self.terminal_view.document().setDefaultFont(font)
        self.terminal_view.setStyleSheet(f"""
            QTextEdit {{
                background-color: #09090b;
                color: #4ade80;
                border: none;
                padding: 6px;
                font-family: 'DejaVu Sans Mono', monospace;
                font-size: {size}px;
                selection-background-color: #1e3a8a;
            }}
        """)

    def _read_output(self):
        r, _, _ = select.select([self.master_fd], [], [], 0.02)
        if self.master_fd in r:
            try:
                data = os.read(self.master_fd, 4096)
                if data:
                    text = data.decode("utf-8", errors="replace")
                    self._append_ansi(text)
            except OSError:
                pass

    def _append_ansi(self, text):
        cleaned = re.sub(r'\x1b\]133;[^\x07\x1b]*(\x07|\x1b\\)?', '', text)
        cleaned = re.sub(r'\[\]133;[A-Za-z0-9;]*\\?', '', cleaned)
        cleaned = re.sub(r'\x1b\]7;file://[^\x07\x1b]*(\x07|\x1b\\)?', '', cleaned)
        cleaned = re.sub(r'\x1b\]0;[^\x07\x1b]*(\x07|\x1b\\)?', '', cleaned)
        cleaned = re.sub(r'\x1b\][0-9]+;[^\x07\x1b]*(\x07|\x1b\\)?', '', cleaned)
        cleaned = re.sub(r'\x1b\[\??[0-9;]*[a-zA-Z]', '', cleaned)
        cleaned = re.sub(r'\x1b\([B0]', '', cleaned)
        cleaned = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f]', '', cleaned)

        if not cleaned:
            return

        cursor = self.terminal_view.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        cursor.insertText(cleaned)
        self.terminal_view.setTextCursor(cursor)
        self.terminal_view.ensureCursorVisible()

    def send_command(self, cmd_str):
        if not cmd_str.endswith("\n"):
            cmd_str += "\n"
        os.write(self.master_fd, cmd_str.encode("utf-8"))

    def eventFilter(self, source, event):
        if source == self.terminal_view and event.type() == event.Type.KeyPress:
            text = event.text()
            key = event.key()
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                os.write(self.master_fd, b"\n")
                return True
            elif key == Qt.Key.Key_Backspace:
                os.write(self.master_fd, b"\b")
                return True
            elif key == Qt.Key.Key_C and (event.modifiers() & Qt.KeyboardModifier.ControlModifier):
                os.write(self.master_fd, b"\x03")
                return True
            elif key == Qt.Key.Key_Tab:
                os.write(self.master_fd, b"\t")
                return True
            elif text:
                os.write(self.master_fd, text.encode("utf-8"))
                return True
        return super().eventFilter(source, event)


class NativeTerminalDock(QWidget):
    close_requested = pyqtSignal()
    fix_terminal_error_requested = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.sessions = []
        self.tab_buttons = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Üst Sekme Başlığı
        header = QWidget()
        header.setFixedHeight(28)
        header.setStyleSheet("background-color: #18181b; border-top: 1px solid #27272a; border-bottom: 1px solid #27272a;")
        self.h_layout = QHBoxLayout(header)
        self.h_layout.setContentsMargins(8, 0, 8, 0)
        self.h_layout.setSpacing(4)

        self.btn_add_tab = QPushButton("+")
        self.btn_add_tab.setFixedSize(20, 20)
        self.btn_add_tab.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_add_tab.setToolTip("Yeni Terminal Sekmesi Aç")
        self.btn_add_tab.setStyleSheet("background: #27272a; color: #fff; border: 1px solid #3f3f46; border-radius: 4px; font-weight: bold; font-size: 11px;")
        self.btn_add_tab.clicked.connect(self.add_session)
        self.h_layout.addWidget(self.btn_add_tab)

        self.h_layout.addStretch()

        btn_clear = QPushButton("Temizle")
        btn_clear.setStyleSheet("background: transparent; color: #888; border: none; font-size: 11px;")
        btn_clear.clicked.connect(self.clear_screen)
        self.h_layout.addWidget(btn_clear)

        btn_close = QPushButton("✕")
        btn_close.setStyleSheet("background: transparent; color: #888; border: none; font-size: 11px; font-weight: bold;")
        btn_close.clicked.connect(self.close_requested.emit)
        self.h_layout.addWidget(btn_close)
        layout.addWidget(header)

        self.stack = QStackedWidget()
        layout.addWidget(self.stack, 1)

        self.font_size = settings.get("font_size_terminal", 10)
        self.add_session()

    def _get_start_dir(self):
        last_proj = settings.get("last_project_path", "")
        return last_proj if (last_proj and os.path.exists(last_proj)) else os.path.expanduser("~")

    def add_session(self):
        idx = len(self.sessions)
        session = TerminalSession(self._get_start_dir(), self.font_size, self)
        self.sessions.append(session)
        self.stack.addWidget(session)

        btn_tab = QPushButton(f"💻 Bash #{idx + 1}")
        btn_tab.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_tab.clicked.connect(lambda _, i=idx: self.switch_session(i))
        self.tab_buttons.append(btn_tab)
        self.h_layout.insertWidget(idx, btn_tab)
        self.switch_session(idx)

    def switch_session(self, index):
        if 0 <= index < len(self.sessions):
            self.stack.setCurrentIndex(index)
            for i, btn in enumerate(self.tab_buttons):
                if i == index:
                    btn.setStyleSheet("background: #09090b; color: #4ade80; border: 1px solid #3f3f46; border-radius: 4px; padding: 2px 8px; font-size: 11px; font-weight: bold; font-family: monospace;")
                else:
                    btn.setStyleSheet("background: transparent; color: #71717a; border: none; padding: 2px 6px; font-size: 11px; font-family: monospace;")

    def set_font_size(self, size):
        self.font_size = size
        for s in self.sessions:
            s.set_font_size(size)

    def send_command(self, cmd_str):
        cur = self.stack.currentWidget()
        if cur:
            cur.send_command(cmd_str)

    def clear_screen(self):
        cur = self.stack.currentWidget()
        if cur:
            cur.terminal_view.clear()
