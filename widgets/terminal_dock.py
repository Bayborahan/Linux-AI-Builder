import collections
import fcntl
import os
import pty
import select
import signal
import subprocess
import termios
import re
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QTextEdit, QStackedWidget, QFrame, QApplication
)
from PyQt6.QtCore import QSocketNotifier, Qt, pyqtSignal, QTimer
from PyQt6.QtGui import QFont, QTextCursor
from core.env_utils import clean_subprocess_env
from core.error_parser import UniversalErrorParser
from core.settings_manager import settings
from core.i18n import i18n
from ui.icons import get_svg_icon


class TerminalSession(QWidget):
    error_detected = pyqtSignal(str)
    console_error_detected = pyqtSignal(str, str, str, int)  # level, message, file_path, line

    def __init__(self, start_dir, font_size, parent=None):
        super().__init__(parent)
        self._cleaned_up = False
        self._recent_chunks = collections.deque(maxlen=60)
        self._pending_error_buf = ""
        self.project_dir = start_dir or ""
        self.master_fd = None
        self.proc = None
        self.pid = 0
        self.notifier = None

        self._err_flush_timer = QTimer(self)
        self._err_flush_timer.setSingleShot(True)
        self._err_flush_timer.setInterval(260)
        self._err_flush_timer.timeout.connect(self._flush_terminal_errors)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self.terminal_view = QTextEdit()
        self.terminal_view.setReadOnly(True)
        self.terminal_view.document().setMaximumBlockCount(4000)
        layout.addWidget(self.terminal_view)

        self.font_size = font_size
        self.set_font_size(font_size)

        self.master_fd, slave_fd = pty.openpty()
        env = clean_subprocess_env(strip_ide_venv=True, project_dir=start_dir)
        env["TERM"] = "xterm-256color"
        env["COLORTERM"] = "truecolor"
        cwd = start_dir if (start_dir and os.path.isdir(start_dir)) else os.path.expanduser("~")

        def _setup_pty_child():
            os.setsid()
            try:
                fcntl.ioctl(slave_fd, termios.TIOCSCTTY, 0)
            except OSError:
                pass

        try:
            self.proc = subprocess.Popen(
                ["bash", "--login"],
                stdin=slave_fd,
                stdout=slave_fd,
                stderr=slave_fd,
                cwd=cwd,
                env=env,
                close_fds=True,
                preexec_fn=_setup_pty_child,
            )
            self.pid = self.proc.pid
        finally:
            try:
                os.close(slave_fd)
            except OSError:
                pass

        if self.proc is not None:
            self.notifier = QSocketNotifier(self.master_fd, QSocketNotifier.Type.Read, self)
            self.notifier.activated.connect(self._read_output)

        self.terminal_view.installEventFilter(self)

    def _disable_pty_stream(self):
        try:
            if self.notifier is not None:
                self.notifier.setEnabled(False)
        except Exception:
            pass
        if self.master_fd is not None:
            try:
                os.close(self.master_fd)
            except OSError:
                pass
            self.master_fd = None

    def cleanup(self):
        if self._cleaned_up:
            return
        self._cleaned_up = True
        try:
            self._err_flush_timer.stop()
        except Exception:
            pass
        self._disable_pty_stream()

        proc = self.proc
        self.proc = None
        pid = self.pid
        self.pid = 0

        if proc is not None and proc.poll() is None:
            own_pgid = os.getpgrp()
            for sig in (signal.SIGHUP, signal.SIGTERM):
                try:
                    pgid = os.getpgid(proc.pid)
                    if pgid != own_pgid:
                        os.killpg(pgid, sig)
                    else:
                        proc.send_signal(sig)
                except Exception:
                    pass
            try:
                proc.wait(timeout=0.4)
            except subprocess.TimeoutExpired:
                try:
                    pgid = os.getpgid(proc.pid)
                    if pgid != own_pgid:
                        os.killpg(pgid, signal.SIGKILL)
                    else:
                        proc.kill()
                except Exception:
                    pass
                try:
                    proc.wait(timeout=0.3)
                except Exception:
                    pass
        elif pid > 0:
            try:
                os.waitpid(pid, os.WNOHANG)
            except OSError:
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
        try:
            r, _, _ = select.select([self.master_fd], [], [], 0.02)
        except (OSError, ValueError):
            self._disable_pty_stream()
            return
        if self.master_fd in r:
            try:
                data = os.read(self.master_fd, 4096)
                if not data:
                    # Kabuk kapandı (exit / Ctrl+D): %100 CPU döngüsünü önlemek için notifier'ı kapat
                    self._disable_pty_stream()
                    if self.proc is not None:
                        try:
                            self.proc.poll()
                        except Exception:
                            pass
                    self._append_ansi("\n[Terminal oturumu sonlandı]\n")
                    return
                text = data.decode("utf-8", errors="replace")
                cleaned = self._append_ansi(text)
                if cleaned:
                    self._inspect_terminal_errors(cleaned)
            except OSError:
                self._disable_pty_stream()
                if self.proc is not None:
                    try:
                        self.proc.poll()
                    except Exception:
                        pass
                self._append_ansi("\n[Terminal oturumu sonlandı]\n")

    def _inspect_terminal_errors(self, cleaned_text):
        if not cleaned_text:
            return
        self._pending_error_buf = (self._pending_error_buf + cleaned_text)[-8000:]
        if UniversalErrorParser.is_error_or_warn(cleaned_text) or self._err_flush_timer.isActive():
            self._err_flush_timer.start()

    def _flush_terminal_errors(self):
        buf = self._pending_error_buf
        self._pending_error_buf = ""
        if not buf or not buf.strip():
            return
        proj_dir = self.project_dir or settings.get("last_project_path", "")
        parsed = UniversalErrorParser.extract_errors_from_output(buf, project_dir=proj_dir, source_tag="TERMINAL")
        if not parsed:
            return
        has_err = any(item["level"] == "error" for item in parsed)
        if has_err:
            recent_text = "".join(self._recent_chunks)[-1600:]
            self.error_detected.emit(recent_text)
        for item in parsed[:10]:
            self.console_error_detected.emit(item["level"], item["message"], item["file"], item["line"])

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
            return ""

        self._recent_chunks.append(cleaned)
        cursor = self.terminal_view.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        cursor.insertText(cleaned)
        self.terminal_view.setTextCursor(cursor)
        self.terminal_view.ensureCursorVisible()
        return cleaned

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
            mods = event.modifiers()
            ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
            shift = bool(mods & Qt.KeyboardModifier.ShiftModifier)
            try:
                if ctrl and key == Qt.Key.Key_C:
                    if shift or self.terminal_view.textCursor().hasSelection():
                        self.terminal_view.copy()
                        return True
                    os.write(self.master_fd, b"\x03")
                    return True
                elif ctrl and key == Qt.Key.Key_V:
                    clip = QApplication.clipboard().text()
                    if clip:
                        os.write(self.master_fd, clip.encode("utf-8"))
                    return True
                elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                    os.write(self.master_fd, b"\n")
                    return True
                elif key == Qt.Key.Key_Backspace:
                    os.write(self.master_fd, b"\x7f")
                    return True
                elif key == Qt.Key.Key_Tab:
                    os.write(self.master_fd, b"\t")
                    return True
                elif key == Qt.Key.Key_Up:
                    os.write(self.master_fd, b"\x1b[A")
                    return True
                elif key == Qt.Key.Key_Down:
                    os.write(self.master_fd, b"\x1b[B")
                    return True
                elif key == Qt.Key.Key_Right:
                    os.write(self.master_fd, b"\x1b[C")
                    return True
                elif key == Qt.Key.Key_Left:
                    os.write(self.master_fd, b"\x1b[D")
                    return True
                elif key == Qt.Key.Key_Home:
                    os.write(self.master_fd, b"\x1b[H")
                    return True
                elif key == Qt.Key.Key_End:
                    os.write(self.master_fd, b"\x1b[F")
                    return True
                elif key == Qt.Key.Key_Delete:
                    os.write(self.master_fd, b"\x1b[3~")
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
    console_error_detected = pyqtSignal(str, str, str, int)  # level, message, file_path, line

    def __init__(self, parent=None):
        super().__init__(parent)
        self.sessions = []
        self.tab_widgets = []
        self._session_counter = 0
        self.last_detected_error_text = ""
        self.current_project_dir = ""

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
        if self.current_project_dir and os.path.exists(self.current_project_dir):
            return self.current_project_dir
        last_proj = settings.get("last_project_path", "")
        return last_proj if (last_proj and os.path.exists(last_proj)) else os.path.expanduser("~")

    def set_project_dir(self, path):
        self.current_project_dir = os.path.abspath(path) if (path and os.path.exists(path)) else ""
        for s in self.sessions:
            s.project_dir = self.current_project_dir

    def add_session(self):
        self._session_counter += 1
        session = TerminalSession(self._get_start_dir(), self.font_size, self)
        session.error_detected.connect(self._on_error_detected)
        session.console_error_detected.connect(self.console_error_detected.emit)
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
            is_en = (i18n.current_lang == "en")
            header = (
                "The following error occurred in the terminal. Analyze the relevant files and fix this error:"
                if is_en else
                "Terminalde aşağıdaki hata oluştu. İlgili dosyaları analiz edip bu hatayı çöz:"
            )
            prompt = f"{header}\n```text\n{self.last_detected_error_text.strip()}\n```"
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
