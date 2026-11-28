import os
import pty
import select
import signal
import re
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QTextEdit, QStackedWidget, QFrame
)
from PyQt6.QtCore import QSocketNotifier, Qt, pyqtSignal
from PyQt6.QtGui import QFont, QTextCursor
from core.settings_manager import settings
from core.i18n import i18n
from ui.icons import get_svg_icon


class TerminalSession(QWidget):
    error_detected = pyqtSignal(str)

    def __init__(self, start_dir, font_size, parent=None):
        super().__init__(parent)
        self._cleaned_up = False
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

    def cleanup(self):
        if self._cleaned_up:
            return
        self._cleaned_up = True
        try:
            if hasattr(self, "notifier") and self.notifier:
                self.notifier.setEnabled(False)
        except Exception:
            pass
        try:
            if getattr(self, "master_fd", None) is not None:
                os.close(self.master_fd)
                self.master_fd = None
        except OSError:
            pass
        try:
            if getattr(self, "pid", 0) > 0:
                os.killpg(self.pid, signal.SIGTERM)
                os.waitpid(self.pid, os.WNOHANG)
                self.pid = 0
        except Exception:
            try:
                if getattr(self, "pid", 0) > 0:
                    os.kill(self.pid, signal.SIGTERM)
                    os.waitpid(self.pid, os.WNOHANG)
                    self.pid = 0
            except Exception:
                pass

    def set_font_size(self, size):
        self.font_size = size
        font = QFont("DejaVu Sans Mono", size)
        self.terminal_view.setFont(font)
        self.terminal_view.document().setDefaultFont(font)
        self.update_ui_theme(settings.get_effective_theme())

    def update_ui_theme(self, theme_mode):
        is_light = (theme_mode == "light")
        bg = "#f8fafc" if is_light else "#09090b"
        fg = "#0f172a" if is_light else "#4ade80"
        sel = "#bfdbfe" if is_light else "#1e3a8a"
        self.terminal_view.setStyleSheet(f"""
            QTextEdit {{
                background-color: {bg};
                color: {fg};
                border: none;
                padding: 6px;
                font-family: 'DejaVu Sans Mono', monospace;
                font-size: {self.font_size}px;
                selection-background-color: {sel};
            }}
        """)

    def _read_output(self):
        if self._cleaned_up or self.master_fd is None:
            return
        r, _, _ = select.select([self.master_fd], [], [], 0.02)
        if self.master_fd in r:
            try:
                data = os.read(self.master_fd, 4096)
                if data:
                    text = data.decode("utf-8", errors="replace")
                    self._append_ansi(text)
                    self._inspect_terminal_errors(text)
            except OSError:
                pass

    def _inspect_terminal_errors(self, text):
        error_patterns = [
            "Traceback (most recent call last):",
            "ModuleNotFoundError:",
            "ImportError:",
            "SyntaxError:",
            "fatal error:",
            "error: ",
            "undefined reference to",
            "Command not found",
            "FAILED:"
        ]
        if any(pat in text for pat in error_patterns):
            recent_text = self.terminal_view.toPlainText()[-1200:]
            self.error_detected.emit(recent_text)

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
        if self._cleaned_up or self.master_fd is None:
            return
        if not cmd_str.endswith("\n"):
            cmd_str += "\n"
        try:
            os.write(self.master_fd, cmd_str.encode("utf-8"))
        except OSError:
            pass

    def eventFilter(self, source, event):
        if source == self.terminal_view and event.type() == event.Type.KeyPress and not self._cleaned_up and self.master_fd is not None:
            text = event.text()
            key = event.key()
            try:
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
            except OSError:
                pass
        return super().eventFilter(source, event)


class NativeTerminalDock(QWidget):
    close_requested = pyqtSignal()
    fix_terminal_error_requested = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.sessions = []
        self.tab_widgets = []
        self._session_counter = 0
        self.last_detected_error_text = ""

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.header = QWidget()
        self.header.setObjectName("terminalHeader")
        self.header.setFixedHeight(28)
        self.h_layout = QHBoxLayout(self.header)
        self.h_layout.setContentsMargins(8, 0, 8, 0)
        self.h_layout.setSpacing(4)

        self.tabs_layout = QHBoxLayout()
        self.tabs_layout.setContentsMargins(0, 0, 0, 0)
        self.tabs_layout.setSpacing(4)
        self.h_layout.addLayout(self.tabs_layout)

        self.btn_add_tab = QPushButton("+")
        self.btn_add_tab.setFixedSize(20, 20)
        self.btn_add_tab.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_add_tab.setToolTip(i18n.t("term_new_tab"))
        self.btn_add_tab.setStyleSheet("background: #27272a; color: #fff; border: 1px solid #3f3f46; border-radius: 4px; font-weight: bold; font-size: 11px;")
        self.btn_add_tab.clicked.connect(self.add_session)
        self.h_layout.addWidget(self.btn_add_tab)

        self.h_layout.addStretch()

        self.btn_fix_terminal = QPushButton(f" {i18n.t('term_fix_btn')}")
        self.btn_fix_terminal.setIcon(get_svg_icon("zap", color="#d8b4fe", size=11))
        self.btn_fix_terminal.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_fix_terminal.setStyleSheet("""
            QPushButton {
                background: #581c87; color: #d8b4fe; border: 1px solid #7e22ce;
                border-radius: 4px; padding: 2px 8px; font-size: 10px; font-weight: bold;
            }
            QPushButton:hover { background: #6b21a8; color: #fff; }
        """)
        self.btn_fix_terminal.clicked.connect(self._on_fix_terminal_clicked)
        self.btn_fix_terminal.hide()
        self.h_layout.addWidget(self.btn_fix_terminal)

        self.btn_clear = QPushButton(i18n.t("term_clear"))
        self.btn_clear.setStyleSheet("background: transparent; color: #888; border: none; font-size: 11px;")
        self.btn_clear.clicked.connect(self.clear_screen)
        self.h_layout.addWidget(self.btn_clear)

        btn_close = QPushButton("✕")
        btn_close.setStyleSheet("background: transparent; color: #888; border: none; font-size: 11px; font-weight: bold;")
        btn_close.clicked.connect(self.close_requested.emit)
        self.h_layout.addWidget(btn_close)
        layout.addWidget(self.header)

        self.stack = QStackedWidget()
        layout.addWidget(self.stack, 1)

        self.font_size = settings.get("font_size_terminal", 10)
        self.add_session()
        i18n.language_changed.connect(self.retranslate_ui)

    def retranslate_ui(self):
        self.btn_add_tab.setToolTip(i18n.t("term_new_tab"))
        self.btn_fix_terminal.setText(f" {i18n.t('term_fix_btn')}")
        self.btn_clear.setText(i18n.t("term_clear"))
        for _, _, btn_x in self.tab_widgets:
            btn_x.setToolTip(i18n.t("term_close_tab"))

    def _get_start_dir(self):
        last_proj = settings.get("last_project_path", "")
        return last_proj if (last_proj and os.path.exists(last_proj)) else os.path.expanduser("~")

    def add_session(self):
        self._session_counter += 1
        session = TerminalSession(self._get_start_dir(), self.font_size, self)
        session.error_detected.connect(self._on_error_detected)
        self.sessions.append(session)
        self.stack.addWidget(session)

        tab_box = QFrame()
        tb_layout = QHBoxLayout(tab_box)
        tb_layout.setContentsMargins(6, 1, 4, 1)
        tb_layout.setSpacing(4)

        btn_tab = QPushButton(f" Bash #{self._session_counter}")
        btn_tab.setIcon(get_svg_icon("terminal", color="#4ade80", size=12))
        btn_tab.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_tab.setStyleSheet("background: transparent; border: none; font-size: 11px; font-family: monospace;")
        btn_tab.clicked.connect(lambda _, s=session: self.switch_to_session(s))
        tb_layout.addWidget(btn_tab)

        btn_x = QPushButton("✕")
        btn_x.setFixedSize(14, 14)
        btn_x.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_x.setToolTip(i18n.t("term_close_tab"))
        btn_x.setStyleSheet("""
            QPushButton { background: transparent; color: #71717a; border: none; font-size: 9px; font-weight: bold; border-radius: 7px; }
            QPushButton:hover { background: rgba(239, 68, 68, 0.35); color: #ffffff; }
        """)
        btn_x.clicked.connect(lambda _, s=session: self.close_session(s))
        tb_layout.addWidget(btn_x)

        self.tab_widgets.append((tab_box, btn_tab, btn_x))
        self.tabs_layout.addWidget(tab_box)
        self.switch_to_session(session)

    def close_session(self, session):
        if session not in self.sessions:
            return
        idx = self.sessions.index(session)
        session.cleanup()
        self.sessions.pop(idx)
        self.stack.removeWidget(session)
        session.deleteLater()

        tab_box, _, _ = self.tab_widgets.pop(idx)
        self.tabs_layout.removeWidget(tab_box)
        tab_box.deleteLater()

        if not self.sessions:
            self.add_session()
        else:
            next_idx = max(0, min(idx, len(self.sessions) - 1))
            self.switch_session(next_idx)

    def close_all_sessions(self):
        for s in list(self.sessions):
            s.cleanup()

    def _on_error_detected(self, err_snippet):
        self.last_detected_error_text = err_snippet
        self.btn_fix_terminal.show()

    def _on_fix_terminal_clicked(self):
        if self.last_detected_error_text:
            prompt = (
                f"Terminalde aşağıdaki hata oluştu. İlgili dosyaları analiz edip bu hatayı çöz:\n"
                f"```text\n{self.last_detected_error_text.strip()}\n```"
            )
            self.fix_terminal_error_requested.emit(prompt)
            self.btn_fix_terminal.hide()

    def switch_to_session(self, session):
        if session in self.sessions:
            self.switch_session(self.sessions.index(session))

    def switch_session(self, index):
        if 0 <= index < len(self.sessions):
            self.stack.setCurrentIndex(index)
            is_light = (settings.get_effective_theme() == "light")
            act_bg = "#e2e8f0" if is_light else "#09090b"
            act_bdr = "#94a3b8" if is_light else "#3f3f46"
            act_fg = "#047857" if is_light else "#4ade80"
            inact_fg = "#64748b" if is_light else "#71717a"
            for i, (tab_box, btn_tab, _btn_x) in enumerate(self.tab_widgets):
                if i == index:
                    tab_box.setStyleSheet(f"QFrame {{ background: {act_bg}; border: 1px solid {act_bdr}; border-radius: 4px; }}")
                    btn_tab.setStyleSheet(f"background: transparent; color: {act_fg}; border: none; font-size: 11px; font-weight: bold; font-family: monospace;")
                else:
                    tab_box.setStyleSheet("QFrame { background: transparent; border: 1px solid transparent; border-radius: 4px; }")
                    btn_tab.setStyleSheet(f"background: transparent; color: {inact_fg}; border: none; font-size: 11px; font-family: monospace;")

    def update_ui_theme(self, theme_mode):
        is_light = (theme_mode == "light")
        add_bg = "#e2e8f0" if is_light else "#27272a"
        add_fg = "#0f172a" if is_light else "#ffffff"
        add_bdr = "#cbd5e1" if is_light else "#3f3f46"
        self.btn_add_tab.setStyleSheet(f"background: {add_bg}; color: {add_fg}; border: 1px solid {add_bdr}; border-radius: 4px; font-weight: bold; font-size: 11px;")
        for s in self.sessions:
            s.update_ui_theme(theme_mode)
        self.switch_session(self.stack.currentIndex())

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
        self.btn_fix_terminal.hide()
