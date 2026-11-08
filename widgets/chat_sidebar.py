import os
import json
import tempfile
import time
import re
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QTextEdit, QScrollArea, QFrame, QFileDialog, QApplication,
    QSizePolicy, QListWidget, QMessageBox
)
from PyQt6.QtCore import Qt, pyqtSignal, QTimer, QPoint
from PyQt6.QtGui import QFont, QTextCursor

from ui.icons import get_svg_icon
from core.settings_manager import settings
from core.agent_engine import AutonomousAgentWorker

CHAT_HISTORY_FILE = os.path.expanduser("~/.config/ai-builder-qt6/chat_history.json")

class ExpandingInputTextEdit(QTextEdit):
    submit_requested = pyqtSignal()
    files_dropped = pyqtSignal(list)
    image_pasted = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(38)
        self.setPlaceholderText("Bir istek yazın (@ ile dosya etiketleyebilirsiniz)...")
        self.setAcceptDrops(True)
        self.setStyleSheet("background: transparent; border: none; color: #e2e8f0; font-size: 13px; padding: 4px;")
        self.textChanged.connect(self._on_text_changed)

        self.popup = QListWidget()
        self.popup.setWindowFlags(Qt.WindowType.ToolTip | Qt.WindowType.FramelessWindowHint)
        self.popup.setStyleSheet("""
            QListWidget {
                background-color: #1e1e24;
                border: 1px solid #38bdf8;
                border-radius: 6px;
                color: #e2e8f0;
                font-family: monospace;
                font-size: 11px;
                padding: 4px;
            }
            QListWidget::item { padding: 4px 8px; border-radius: 4px; }
            QListWidget::item:selected { background-color: #2563eb; color: #fff; }
        """)
        self.popup.itemClicked.connect(self._on_item_selected)
        self.popup.hide()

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
        for root, _, fnames in os.walk(proj_dir):
            if any(ign in root for ign in [".git", "venv", "node_modules", "__pycache__", ".snapshots"]):
                continue
            for f in fnames:
                rel = os.path.relpath(os.path.join(root, f), proj_dir)
                if not query or query in rel.lower():
                    files.append(rel)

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
                    img_path = os.path.join(temp_dir, f"mockup_{int(time.time())}.png")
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


class LiveFloatingThoughtBar(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.hide()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 4)
        layout.setSpacing(0)

        self.box = QFrame()
        self.box.setStyleSheet("background-color: #120e17; border: 1px solid rgba(168, 85, 247, 0.4); border-radius: 8px;")
        b_layout = QVBoxLayout(self.box)
        b_layout.setContentsMargins(8, 6, 8, 6)
        b_layout.setSpacing(4)

        top_h = QHBoxLayout()
        lbl_head = QLabel("🧠 Model Akıl Yürütüyor (Canlı)...")
        lbl_head.setStyleSheet("color: #d8b4fe; font-size: 11px; font-weight: bold; border: none; background: transparent;")
        top_h.addWidget(lbl_head)
        top_h.addStretch()
        b_layout.addLayout(top_h)

        self.txt_content = QTextEdit()
        self.txt_content.setReadOnly(True)
        self.txt_content.setFixedHeight(80)
        self.txt_content.setFont(QFont("DejaVu Sans Mono", 10))
        self.txt_content.setStyleSheet("background: transparent; color: #e9d5ff; border: none; font-size: 10.5px;")
        b_layout.addWidget(self.txt_content)
        layout.addWidget(self.box)

    def start_thinking(self):
        self.txt_content.clear()
        self.show()

    def append_chunk(self, text):
        cursor = self.txt_content.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        cursor.insertText(text)
        self.txt_content.setTextCursor(cursor)
        self.txt_content.ensureCursorVisible()

    def finish_thinking(self):
        self.hide()


class ThoughtBubbleCard(QWidget):
    delete_requested = pyqtSignal(object)

    def __init__(self, thought_text="", parent=None):
        super().__init__(parent)
        self.is_expanded = True
        self.start_time = time.time()
        self.thought_text = thought_text
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)

        main_layout = QHBoxLayout(self)
        main_layout.setContentsMargins(4, 2, 4, 2)
        main_layout.setSpacing(0)

        self.card_box = QFrame()
        self.card_box.setObjectName("thoughtCard")
        self.card_box.setMaximumWidth(460)
        self.card_box.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.card_box.setStyleSheet("QFrame#thoughtCard { background-color: rgba(24, 18, 32, 0.7); border: 1px solid rgba(168, 85, 247, 0.3); border-radius: 8px; }")

        self.card_layout = QVBoxLayout(self.card_box)
        self.card_layout.setContentsMargins(8, 6, 8, 6)
        self.card_layout.setSpacing(4)

        top_h = QHBoxLayout()
        self.lbl_title = QLabel("🧠 Düşünce Süreci (Canlı Akıyor...)")
        self.lbl_title.setStyleSheet("color: #d8b4fe; font-size: 11px; font-weight: bold; border: none; background: transparent;")
        top_h.addWidget(self.lbl_title)
        top_h.addStretch()

        self.btn_toggle = QPushButton("▲")
        self.btn_toggle.setFixedSize(18, 18)
        self.btn_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_toggle.setStyleSheet("background: transparent; border: none; color: #c084fc; font-weight: bold; font-size: 9px;")
        self.btn_toggle.clicked.connect(self._toggle)
        top_h.addWidget(self.btn_toggle)

        btn_del = QPushButton("✕")
        btn_del.setFixedSize(18, 18)
        btn_del.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_del.setStyleSheet("background: transparent; border: none; color: #71717a; font-weight: bold; font-size: 10px;")
        btn_del.clicked.connect(lambda: self.delete_requested.emit(self))
        top_h.addWidget(btn_del)

        self.card_layout.addLayout(top_h)

        self.txt_thought = QTextEdit()
        self.txt_thought.setReadOnly(True)
        self.txt_thought.setFixedHeight(45)
        self.txt_thought.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.txt_thought.setFont(QFont("DejaVu Sans Mono", 10))
        self.txt_thought.setStyleSheet("background: #110e17; color: #e9d5ff; border: 1px solid rgba(168, 85, 247, 0.2); border-radius: 6px; padding: 4px; font-size: 10.5px;")
        if thought_text:
            self.txt_thought.setPlainText(thought_text)
        self.card_layout.addWidget(self.txt_thought)

        main_layout.addWidget(self.card_box, alignment=Qt.AlignmentFlag.AlignTop)
        main_layout.addStretch()

    def append_chunk(self, chunk):
        cursor = self.txt_thought.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        cursor.insertText(chunk)
        self.txt_thought.setTextCursor(cursor)
        self.txt_thought.ensureCursorVisible()

        doc_height = int(self.txt_thought.document().size().height()) + 10
        self.txt_thought.setFixedHeight(max(40, min(doc_height, 140)))
        self.card_box.adjustSize()
        self.adjustSize()

    def mark_completed(self, duration=None):
        dur = duration if duration is not None else round(time.time() - self.start_time, 1)
        self.lbl_title.setText(f"🧠 Düşünce Süreci ({dur} sn)")
        self.lbl_title.setStyleSheet("color: #c084fc; font-size: 11px; font-weight: normal; border: none; background: transparent;")
        self._set_collapsed(True)

    def _set_collapsed(self, collapsed):
        self.is_expanded = not collapsed
        self.txt_thought.setVisible(self.is_expanded)
        self.btn_toggle.setText("▲" if self.is_expanded else "▼")
        self.card_box.adjustSize()
        self.adjustSize()

    def _toggle(self):
        self._set_collapsed(self.is_expanded)


class MessageBubble(QWidget):
    delete_requested = pyqtSignal(object)

    def __init__(self, role, text="", parent=None):
        super().__init__(parent)
        self.role = role
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        main_layout = QHBoxLayout(self)
        main_layout.setContentsMargins(4, 2, 4, 2)
        main_layout.setSpacing(6)

        self.bubble_box = QFrame()
        self.bubble_box.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        self.bubble_box.setMaximumWidth(460)

        box_layout = QVBoxLayout(self.bubble_box)
        box_layout.setContentsMargins(10, 8, 10, 8)
        box_layout.setSpacing(2)

        top_h = QHBoxLayout()
        top_h.setContentsMargins(0, 0, 0, 0)
        lbl_role = QLabel("👤 Siz" if role == "user" else "⚡ Asistan")
        lbl_role.setStyleSheet(f"font-size: 10px; font-weight: bold; border:none; background:transparent; color: {'#bfdbfe' if role=='user' else '#38bdf8'};")
        top_h.addWidget(lbl_role)
        top_h.addStretch()

        btn_del = QPushButton("✕")
        btn_del.setFixedSize(14, 14)
        btn_del.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_del.setStyleSheet("background: transparent; border: none; color: rgba(255,255,255,0.4); font-size: 9px; font-weight: bold;")
        btn_del.clicked.connect(lambda: self.delete_requested.emit(self))
        top_h.addWidget(btn_del)
        box_layout.addLayout(top_h)

        self.content_lbl = QLabel(text)
        self.content_lbl.setWordWrap(True)
        self.content_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

        if role == "user":
            main_layout.addStretch()
            main_layout.addWidget(self.bubble_box)
            self.bubble_box.setStyleSheet("QFrame { background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #1d4ed8, stop:1 #2563eb); border: none; border-radius: 12px; border-bottom-right-radius: 2px; }")
            self.content_lbl.setStyleSheet("color: #ffffff; font-size: 13px; line-height: 1.45; border: none; background: transparent;")
        else:
            main_layout.addWidget(self.bubble_box)
            main_layout.addStretch()
            self.bubble_box.setStyleSheet("QFrame { background-color: #1e1e24; border: 1px solid #2f2f38; border-radius: 12px; border-bottom-left-radius: 2px; }")
            self.content_lbl.setStyleSheet("color: #e2e8f0; font-size: 13px; line-height: 1.45; border: none; background: transparent;")

        box_layout.addWidget(self.content_lbl)

    def append_text(self, new_chunk):
        current = self.content_lbl.text()
        self.content_lbl.setText(current + new_chunk)


class AgentActionCard(QFrame):
    file_open_requested = pyqtSignal(str)
    delete_requested = pyqtSignal(object)

    def __init__(self, tool_name, human_title, target_file="", parent=None):
        super().__init__(parent)
        self.target_file = target_file
        self.tool_name = tool_name
        self.human_title = human_title
        self.setObjectName("actionCard")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        self.setStyleSheet("""
            QFrame#actionCard {
                background-color: rgba(30, 41, 59, 0.5);
                border: 1px solid rgba(56, 189, 248, 0.3);
                border-left: 3px solid #38bdf8;
                border-radius: 6px;
                margin: 2px 4px;
            }
        """)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 6, 8, 6)
        layout.setSpacing(6)

        self.text_lbl = QLabel(human_title)
        self.text_lbl.setWordWrap(True)
        self.text_lbl.setStyleSheet("color: #f1f5f9; font-size: 11px; font-weight: 500; border: none; background: transparent;")
        layout.addWidget(self.text_lbl, 1)

        self.btn_open = QPushButton("Aç ↗")
        self.btn_open.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_open.setStyleSheet("QPushButton { background: rgba(56, 189, 248, 0.15); color: #38bdf8; border: 1px solid rgba(56, 189, 248, 0.4); border-radius: 4px; padding: 2px 6px; font-size: 10px; font-weight: bold; } QPushButton:hover { background: #0284c7; color: #fff; }")
        self.btn_open.clicked.connect(lambda: self.file_open_requested.emit(self.target_file))
        self.btn_open.setVisible(bool(self.target_file))
        layout.addWidget(self.btn_open)

        self.status_lbl = QLabel("Çalışıyor...")
        self.status_lbl.setStyleSheet("color: #38bdf8; font-size: 10px; font-weight: bold; background: #0f172a; padding: 2px 6px; border-radius: 4px; border: none;")
        layout.addWidget(self.status_lbl)

        btn_del = QPushButton("✕")
        btn_del.setFixedSize(14, 14)
        btn_del.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_del.setStyleSheet("background: transparent; border: none; color: #71717a; font-size: 9px; font-weight: bold;")
        btn_del.clicked.connect(lambda: self.delete_requested.emit(self))
        layout.addWidget(btn_del)

    def update_title_and_file(self, human_title, target_file=""):
        self.human_title = human_title
        self.target_file = target_file
        self.text_lbl.setText(human_title)
        self.btn_open.setVisible(bool(target_file))

    def set_completed(self, success=True, detail=""):
        if success:
            self.status_lbl.setText("✓ Tamamlandı")
            self.status_lbl.setStyleSheet("color: #4ade80; font-size: 10px; font-weight: bold; background: #064e3b; padding: 2px 6px; border-radius: 4px; border: none;")
        else:
            self.status_lbl.setText("✕ Hata")
            self.status_lbl.setStyleSheet("color: #ef4444; font-size: 10px; font-weight: bold; background: #450a0a; padding: 2px 6px; border-radius: 4px; border: none;")


class ErrorAlertCard(QFrame):
    fix_all_requested = pyqtSignal(str)
    delete_requested = pyqtSignal(object)

    def __init__(self, errors_list, parent=None):
        super().__init__(parent)
        self.errors = errors_list
        self.setObjectName("errorAlertCard")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        self.setStyleSheet("QFrame#errorAlertCard { background: rgba(69, 10, 10, 0.45); border: 1px solid #dc2626; border-left: 4px solid #ef4444; border-radius: 6px; margin: 4px 4px; }")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 6, 8, 6)
        layout.setSpacing(4)

        top_h = QHBoxLayout()
        lbl_title = QLabel(f"⚠️ Önizlemede {len(errors_list)} Hata")
        lbl_title.setStyleSheet("color: #fca5a5; font-size: 11px; font-weight: bold; border:none; background:transparent;")
        top_h.addWidget(lbl_title)
        top_h.addStretch()

        btn_auto_fix = QPushButton("⚡ AI Onar")
        btn_auto_fix.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_auto_fix.setStyleSheet("QPushButton { background: #dc2626; color: #fff; font-size: 10px; font-weight: bold; border: none; border-radius: 4px; padding: 2px 6px; } QPushButton:hover { background: #b91c1c; }")
        btn_auto_fix.clicked.connect(self._on_fix_clicked)
        top_h.addWidget(btn_auto_fix)

        btn_del = QPushButton("✕")
        btn_del.setFixedSize(14, 14)
        btn_del.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_del.setStyleSheet("background: transparent; border: none; color: #71717a; font-size: 9px; font-weight: bold;")
        btn_del.clicked.connect(lambda: self.delete_requested.emit(self))
        top_h.addWidget(btn_del)
        layout.addLayout(top_h)

        sample = errors_list[:2]
        text_body = "\n".join([f"• {e}" for e in sample])
        lbl_desc = QLabel(text_body)
        lbl_desc.setWordWrap(True)
        lbl_desc.setStyleSheet("color: #fecaca; font-size: 10.5px; font-family: monospace; border:none; background:transparent;")
        layout.addWidget(lbl_desc)

    def _on_fix_clicked(self):
        err_msg = "\n".join(self.errors[:3])
        prompt = f"Önizleme konsolundaki hatayı düzelt:\n```text\n{err_msg}\n```"
        self.fix_all_requested.emit(prompt)


class ChatSidebarWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("chatSidebar")
        self.setMinimumWidth(180)

        self.agent_worker = None
        self.current_thought_card = None
        self.current_assistant_bubble = None
        self.current_action_card = None
        self.attached_files = []
        self.auto_heal_attempts = 0
        self.chat_items = []
        self.user_scrolled_up = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(6)

        # Üst Panel
        status_bar = QWidget()
        status_bar.setStyleSheet("background-color: #252526; border: 1px solid #333; border-radius: 6px; padding: 2px 6px;")
        sb_layout = QHBoxLayout(status_bar)
        sb_layout.setContentsMargins(4, 2, 4, 2)
        sb_layout.setSpacing(4)

        cur_model = settings.get_active_model() or "Model"
        self.lbl_status = QLabel(f"🤖 <b>{cur_model}</b>")
        self.lbl_status.setStyleSheet("border: none; background: transparent; font-size: 11px; color: #38bdf8;")
        sb_layout.addWidget(self.lbl_status)
        sb_layout.addStretch()

        self.lbl_token_hud = QLabel("0 tokens | ⚡ 0 t/s")
        self.lbl_token_hud.setStyleSheet("font-family: monospace; font-size: 10px; color: #a1a1aa; background: #18181b; padding: 2px 5px; border-radius: 4px; border: none;")
        sb_layout.addWidget(self.lbl_token_hud)

        self.btn_clear_chat = QPushButton("🗑️")
        self.btn_clear_chat.setFixedSize(22, 22)
        self.btn_clear_chat.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_clear_chat.setToolTip("Sohbet Geçmişini Temizle")
        self.btn_clear_chat.setStyleSheet("QPushButton { background: transparent; border: none; border-radius: 4px; font-size: 11px; } QPushButton:hover { background: #3f3f46; }")
        self.btn_clear_chat.clicked.connect(self.clear_all_chat)
        sb_layout.addWidget(self.btn_clear_chat)

        layout.addWidget(status_bar)

        # Mesaj Akışı ve Scroll Alanı
        self.scroll_container = QWidget()
        sc_layout = QVBoxLayout(self.scroll_container)
        sc_layout.setContentsMargins(0, 0, 0, 0)
        sc_layout.setSpacing(0)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setStyleSheet("QScrollArea { border: none; background: transparent; }")

        self.messages_container = QWidget()
        self.messages_layout = QVBoxLayout(self.messages_container)
        self.messages_layout.setContentsMargins(2, 2, 2, 2)
        self.messages_layout.setSpacing(6)
        self.messages_layout.addStretch()
        self.scroll.setWidget(self.messages_container)
        sc_layout.addWidget(self.scroll, 1)

        # AKILLI KAYDIRMA: Kullanıcı yukarı kaydırdığında aşağı zorlamayı engelleyen buton
        self.scroll.verticalScrollBar().valueChanged.connect(self._on_scroll_changed)

        self.btn_jump_bottom = QPushButton("↓ Canlı Akışa Dön")
        self.btn_jump_bottom.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_jump_bottom.setStyleSheet("""
            QPushButton {
                background: #2563eb; color: #fff; font-size: 11px; font-weight: bold;
                border-radius: 12px; padding: 4px 12px; border: 1px solid #38bdf8;
            }
            QPushButton:hover { background: #1d4ed8; }
        """)
        self.btn_jump_bottom.clicked.connect(lambda: self._scroll_to_bottom(force=True))
        self.btn_jump_bottom.hide()
        sc_layout.addWidget(self.btn_jump_bottom, alignment=Qt.AlignmentFlag.AlignCenter)

        layout.addWidget(self.scroll_container, 1)

        # Yatay Kaydırılabilir Hızlı Prompt Çipleri
        chips_scroll = QScrollArea()
        chips_scroll.setFixedHeight(30)
        chips_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        chips_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        chips_scroll.setWidgetResizable(True)
        chips_scroll.setStyleSheet("QScrollArea { border: none; background: transparent; }")

        chips_widget = QWidget()
        chips_layout = QHBoxLayout(chips_widget)
        chips_layout.setContentsMargins(0, 0, 0, 0)
        chips_layout.setSpacing(4)

        chips_data = [
            ("🔍 Web'de Ara", "DuckDuckGo'da bu konu hakkında araştırma yap: "),
            ("📦 CDN Ekle", "index.html dosyasına three.js ve tailwind kütüphanelerini ekle."),
            ("⚡ Derleme", "Tüm proje dosyalarında derleme denetimi yap."),
            ("🌿 Git Kaydet", "Mevcut durumu yerel Git geçmişine kaydet.")
        ]
        for label, prompt_text in chips_data:
            btn = QPushButton(label)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setStyleSheet("QPushButton { background: #27272a; color: #94a3b8; border: 1px solid #3f3f46; border-radius: 10px; padding: 2px 6px; font-size: 10px; } QPushButton:hover { background: #323233; color: #ffffff; }")
            btn.clicked.connect(lambda _, t=prompt_text: self.txt_input.setText(t))
            chips_layout.addWidget(btn)
        chips_layout.addStretch()
        chips_scroll.setWidget(chips_widget)
        layout.addWidget(chips_scroll)

        self.live_thought_dock = LiveFloatingThoughtBar()
        layout.addWidget(self.live_thought_dock)

        self.attachments_bar = QWidget()
        self.attachments_bar.hide()
        self.att_layout = QHBoxLayout(self.attachments_bar)
        self.att_layout.setContentsMargins(2, 2, 2, 2)
        self.att_layout.setSpacing(4)
        layout.addWidget(self.attachments_bar)

        input_container = QWidget()
        input_container.setStyleSheet("background-color: #252526; border: 1px solid #3f3f46; border-radius: 8px; padding: 2px;")
        ic_layout = QHBoxLayout(input_container)
        ic_layout.setContentsMargins(4, 2, 4, 2)
        ic_layout.setSpacing(4)

        self.btn_attach = QPushButton()
        self.btn_attach.setFixedSize(26, 26)
        self.btn_attach.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_attach.setIcon(get_svg_icon("paperclip", color="#94a3b8", size=15))
        self.btn_attach.setStyleSheet("QPushButton { background: transparent; border: none; border-radius: 4px; } QPushButton:hover { background: #323233; }")
        self.btn_attach.clicked.connect(self._on_attach_clicked)
        ic_layout.addWidget(self.btn_attach)

        self.txt_input = ExpandingInputTextEdit()
        self.txt_input.submit_requested.connect(self.send_message)
        self.txt_input.files_dropped.connect(self._on_files_dropped)
        self.txt_input.image_pasted.connect(self._on_image_pasted)
        ic_layout.addWidget(self.txt_input, 1)

        self.btn_send = QPushButton()
        self.btn_send.setFixedSize(28, 28)
        self.btn_send.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_send.setIcon(get_svg_icon("play", color="#ffffff", size=13))
        self.btn_send.setStyleSheet("background: #2563eb; border: none; border-radius: 6px;")
        self.btn_send.clicked.connect(self.send_message)
        ic_layout.addWidget(self.btn_send)

        self.btn_stop = QPushButton("■")
        self.btn_stop.setFixedSize(28, 28)
        self.btn_stop.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_stop.setStyleSheet("background: #ef4444; color: #fff; font-weight: bold; border: none; border-radius: 6px;")
        self.btn_stop.clicked.connect(self.abort_generation)
        self.btn_stop.hide()
        ic_layout.addWidget(self.btn_stop)

        layout.addWidget(input_container)

        QTimer.singleShot(200, self._load_chat_history)

    def _on_scroll_changed(self, value):
        vbar = self.scroll.verticalScrollBar()
        # Eğer kullanıcı en alttan 40px yukarıdaysa, yukarı çıkmış sayılır
        is_up = (vbar.maximum() - value > 40)
        self.user_scrolled_up = is_up
        self.btn_jump_bottom.setVisible(is_up and self.agent_worker is not None and self.agent_worker.isRunning())

    def _scroll_to_bottom(self, force=False):
        if force:
            self.user_scrolled_up = False
            self.btn_jump_bottom.hide()

        if not self.user_scrolled_up:
            QTimer.singleShot(15, lambda: self.scroll.verticalScrollBar().setValue(
                self.scroll.verticalScrollBar().maximum()
            ))

    def handle_preview_errors(self, error_list):
        if not error_list:
            return

        err_key = str(error_list[0])
        if getattr(self, "_last_handled_error", "") == err_key:
            return
        self._last_handled_error = err_key

        card = ErrorAlertCard(error_list)
        card.fix_all_requested.connect(lambda p: self.start_healing(p))
        card.delete_requested.connect(self._delete_chat_widget)
        self.chat_items.append(card)
        self.messages_layout.insertWidget(self.messages_layout.count() - 1, card)
        self._scroll_to_bottom()
        self._save_chat_history()

        if settings.get("agent_auto_healing", True) and (self.agent_worker is None or not self.agent_worker.isRunning()):
            if self.auto_heal_attempts < 2:
                self.auto_heal_attempts += 1
                prompt = f"Önizleme konsolundaki hatayı düzelt:\n```text\n{error_list[0]}\n```"
                QTimer.singleShot(800, lambda: self.start_healing(prompt))

    def start_healing(self, prompt_text):
        self.txt_input.setText(prompt_text)
        self.send_message()

    def _save_chat_history(self):
        items_data = []
        for w in self.chat_items:
            try:
                if isinstance(w, MessageBubble):
                    items_data.append({"type": w.role, "text": w.content_lbl.text()})
                elif isinstance(w, ThoughtBubbleCard):
                    items_data.append({"type": "thought", "text": w.txt_thought.toPlainText()})
                elif isinstance(w, AgentActionCard):
                    items_data.append({"type": "action", "tool": w.tool_name, "title": w.human_title, "file": w.target_file})
            except Exception:
                pass
        try:
            os.makedirs(os.path.dirname(CHAT_HISTORY_FILE), exist_ok=True)
            with open(CHAT_HISTORY_FILE, "w", encoding="utf-8") as f:
                json.dump(items_data, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    def _load_chat_history(self):
        if not os.path.exists(CHAT_HISTORY_FILE):
            return
        try:
            with open(CHAT_HISTORY_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, list):
                return
            for item in data:
                t = item.get("type")
                if t in ("user", "assistant"):
                    b = MessageBubble(t, item.get("text", ""))
                    b.delete_requested.connect(self._delete_chat_widget)
                    self.chat_items.append(b)
                    self.messages_layout.insertWidget(self.messages_layout.count() - 1, b)
                elif t == "thought":
                    tc = ThoughtBubbleCard(item.get("text", ""))
                    tc.mark_completed(0.0)
                    tc.delete_requested.connect(self._delete_chat_widget)
                    self.chat_items.append(tc)
                    self.messages_layout.insertWidget(self.messages_layout.count() - 1, tc)
                elif t == "action":
                    ac = AgentActionCard(item.get("tool", ""), item.get("title", ""), item.get("file", ""))
                    ac.set_completed(True)
                    ac.file_open_requested.connect(self._open_target_file)
                    ac.delete_requested.connect(self._delete_chat_widget)
                    self.chat_items.append(ac)
                    self.messages_layout.insertWidget(self.messages_layout.count() - 1, ac)
            self._scroll_to_bottom(force=True)
        except Exception as e:
            print("Sohbet geçmişi yüklenemedi:", e)

    def _delete_chat_widget(self, widget):
        if widget in self.chat_items:
            self.chat_items.remove(widget)
        self.messages_layout.removeWidget(widget)
        widget.deleteLater()
        self._save_chat_history()

    def clear_all_chat(self):
        reply = QMessageBox.question(
            self, "Sohbeti Temizle",
            "Tüm sohbet geçmişi silinecek. Emin misiniz?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        if reply == QMessageBox.StandardButton.Yes:
            for w in list(self.chat_items):
                self.messages_layout.removeWidget(w)
                w.deleteLater()
            self.chat_items.clear()
            self.current_thought_card = None
            self.current_assistant_bubble = None
            self.current_action_card = None
            self._save_chat_history()

    def update_model_hud(self):
        m_name = settings.get_active_model() or "Model"
        self.lbl_status.setText(f"🤖 <b>{m_name}</b>")

    def _derive_project_name(self, text):
        clean = re.sub(r'[^\w\s-]', '', text.lower()).strip()
        words = clean.split()[:3]
        slug = "-".join(words) if words else "app"
        return f"{slug}-{int(time.time()) % 10000}"

    def _on_attach_clicked(self):
        files, _ = QFileDialog.getOpenFileNames(self, "Dosya Seç", "", "Tüm Dosyalar (*)")
        if files:
            self._on_files_dropped(files)

    def _on_files_dropped(self, file_paths):
        for f in file_paths:
            if f not in self.attached_files and os.path.exists(f):
                self.attached_files.append(f)
        self._refresh_attachments_ui()

    def _on_image_pasted(self, img_path):
        if img_path not in self.attached_files:
            self.attached_files.append(img_path)
            self._refresh_attachments_ui()

    def _refresh_attachments_ui(self):
        while self.att_layout.count():
            item = self.att_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        if not self.attached_files:
            self.attachments_bar.hide()
            return

        self.attachments_bar.show()
        for f in self.attached_files:
            fname = os.path.basename(f)
            chip = QFrame()
            chip.setStyleSheet("background: #18181b; border: 1px solid #38bdf8; border-radius: 6px; padding: 2px 6px;")
            c_layout = QHBoxLayout(chip)
            c_layout.setContentsMargins(4, 2, 4, 2)
            c_layout.setSpacing(4)

            lbl = QLabel(f"📎 {fname}")
            lbl.setStyleSheet("color: #38bdf8; font-size: 11px; border: none; background: transparent;")
            c_layout.addWidget(lbl)

            btn_del = QPushButton("✕")
            btn_del.setFixedSize(14, 14)
            btn_del.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_del.setStyleSheet("background: transparent; border: none; color: #ef4444; font-size: 10px; font-weight: bold;")
            btn_del.clicked.connect(lambda _, path=f: self._remove_attachment(path))
            c_layout.addWidget(btn_del)

            self.att_layout.addWidget(chip)
        self.att_layout.addStretch()

    def _remove_attachment(self, path):
        if path in self.attached_files:
            self.attached_files.remove(path)
            self._refresh_attachments_ui()

    def _build_conversation_history(self):
        history = []
        for w in self.chat_items:
            if isinstance(w, MessageBubble):
                txt = w.content_lbl.text().strip()
                if txt:
                    history.append({"role": w.role, "content": txt})
        return history

    def _on_file_creation_started(self, rel_path):
        """Model dosya adını ürettiği İLK SANİYEDE ağaçta oluşturur ve editörde sekme açar!"""
        main_win = self.window()
        workspace = getattr(main_win, "workspace", None)
        if workspace and rel_path:
            p_dir = workspace.file_explorer.current_project_dir
            full_path = os.path.abspath(os.path.join(p_dir, rel_path.lstrip("/")))

            os.makedirs(os.path.dirname(full_path), exist_ok=True)
            if not os.path.exists(full_path):
                with open(full_path, "w", encoding="utf-8") as f:
                    f.write("")

            workspace.file_explorer.refresh_tree()

            if not workspace.center_widget.isVisible() and not workspace.is_split_view:
                workspace.set_active_tab("code")
                if hasattr(main_win, "segmented_tabs"):
                    main_win.segmented_tabs.set_current_index(0)

            workspace.editor_tabs.open_file(full_path)
            m_name = settings.get_active_model() or "Model"
            self.lbl_status.setText(f"🤖 <b>{m_name}</b> <span style='color:#38bdf8;'>✍️ {os.path.basename(rel_path)} yazılıyor...</span>")

    def _on_live_code_stream(self, rel_path, partial_code):
        """Kod satırları geldikçe QScintilla editöründe canlı akıtır."""
        main_win = self.window()
        workspace = getattr(main_win, "workspace", None)
        if workspace and rel_path:
            p_dir = workspace.file_explorer.current_project_dir
            full_path = os.path.abspath(os.path.join(p_dir, rel_path.lstrip("/")))
            workspace.editor_tabs.update_live_stream_content(full_path, partial_code)

    def send_message(self):
        text = self.txt_input.toPlainText().strip()
        if not text and not self.attached_files:
            return

        self.txt_input.clear()
        self.txt_input.setFixedHeight(38)

        main_win = self.window()
        workspace = getattr(main_win, "workspace", None)
        active_project = workspace.file_explorer.current_project_dir if workspace else ""

        if not active_project or os.path.abspath(active_project) == os.path.abspath("."):
            base_ws = os.path.expanduser(settings.get("default_workspace", "~/Documents/AI-Projects"))
            proj_name = self._derive_project_name(text)
            active_project = os.path.join(base_ws, proj_name)
            os.makedirs(active_project, exist_ok=True)
            if workspace:
                workspace.file_explorer.set_root_directory(active_project, trigger_sync=True)

        display_text = text
        if self.attached_files:
            names = [os.path.basename(f) for f in self.attached_files]
            display_text += f"\n\n📎 <i>Ekler: {', '.join(names)}</i>"

        self._add_message("user", display_text)

        self.btn_send.hide()
        self.btn_stop.show()
        m_name = settings.get_active_model() or "Model"
        self.lbl_status.setText(f"🤖 <b>{m_name} (İşleniyor...)</b>")

        self.current_thought_card = None
        self.current_assistant_bubble = None
        self.current_action_card = None

        self.live_thought_dock.start_thinking()

        terminal_cb = workspace.terminal_dock.send_command if workspace else None
        conv_history = self._build_conversation_history()

        self.agent_worker = AutonomousAgentWorker(
            prompt=text,
            workspace_dir=active_project,
            terminal_callback=terminal_cb,
            attachments=list(self.attached_files),
            history_messages=conv_history
        )
        self.agent_worker.thought_received.connect(self._on_thought)
        self.agent_worker.thought_finished.connect(self._on_thought_finished)
        self.agent_worker.chunk_received.connect(self._on_chunk)
        self.agent_worker.stats_updated.connect(lambda t, tps: self.lbl_token_hud.setText(f"~{t} tokens | ⚡ {tps} t/s"))
        self.agent_worker.file_creation_started.connect(self._on_file_creation_started)
        self.agent_worker.live_code_stream_signal.connect(self._on_live_code_stream)
        self.agent_worker.action_started.connect(self._on_action_started)
        self.agent_worker.action_finished.connect(self._on_action_finished)
        self.agent_worker.file_modified_signal.connect(self._on_file_modified)
        self.agent_worker.error_occurred.connect(self._on_error)
        self.agent_worker.agent_finished.connect(self._on_agent_finished)
        self.agent_worker.start()

        self.attached_files = []
        self._refresh_attachments_ui()

    def _on_thought(self, chunk):
        self.live_thought_dock.append_chunk(chunk)

        if not self.current_thought_card:
            self.current_thought_card = ThoughtBubbleCard()
            self.current_thought_card.delete_requested.connect(self._delete_chat_widget)
            self.chat_items.append(self.current_thought_card)
            self.messages_layout.insertWidget(self.messages_layout.count() - 1, self.current_thought_card)

        self.current_thought_card.append_chunk(chunk)
        self._scroll_to_bottom()

    def _on_thought_finished(self):
        self.live_thought_dock.finish_thinking()
        if self.current_thought_card:
            self.current_thought_card.mark_completed()
        self._save_chat_history()

    def _on_chunk(self, text):
        self.live_thought_dock.finish_thinking()
        if self.current_thought_card:
            self.current_thought_card.mark_completed()

        if text.startswith("__FULL_REPLACE__:"):
            clean_txt = text[len("__FULL_REPLACE__:"):].strip()
            if not clean_txt:
                return
            if not self.current_assistant_bubble:
                self.current_assistant_bubble = self._add_message("assistant", clean_txt)
            else:
                self.current_assistant_bubble.content_lbl.setText(clean_txt)
        else:
            if not self.current_assistant_bubble:
                self.current_assistant_bubble = self._add_message("assistant", "")
            self.current_assistant_bubble.append_text(text)
        self._scroll_to_bottom()

    def _on_action_started(self, tool_name, human_title, target_file):
        # TEKİL KART KORUMASI: Eğer çalışan bir kart varsa başlığını güncelle, 15 tane kart basma!
        if self.current_action_card and "Çalışıyor" in self.current_action_card.status_lbl.text():
            self.current_action_card.update_title_and_file(human_title, target_file)
            return

        self.current_action_card = AgentActionCard(tool_name, human_title, target_file)
        self.current_action_card.file_open_requested.connect(self._open_target_file)
        self.current_action_card.delete_requested.connect(self._delete_chat_widget)
        self.chat_items.append(self.current_action_card)
        self.messages_layout.insertWidget(self.messages_layout.count() - 1, self.current_action_card)
        self._scroll_to_bottom()

    def _on_action_finished(self, success, result):
        if self.current_action_card:
            self.current_action_card.set_completed(success, result)
        self.current_action_card = None
        self.current_assistant_bubble = None
        self._scroll_to_bottom()
        self._save_chat_history()

    def _open_target_file(self, rel_path):
        main_win = self.window()
        workspace = getattr(main_win, "workspace", None)
        if workspace and rel_path:
            p_dir = workspace.file_explorer.current_project_dir
            full_path = os.path.abspath(os.path.join(p_dir, rel_path.lstrip("/")))
            if os.path.exists(full_path):
                workspace.editor_tabs.open_file(full_path)
                workspace.set_active_tab("code")
                if hasattr(main_win, "segmented_tabs"):
                    main_win.segmented_tabs.set_current_index(0)

    def _on_file_modified(self, rel_path):
        main_win = self.window()
        workspace = getattr(main_win, "workspace", None)
        if workspace:
            p_dir = workspace.file_explorer.current_project_dir
            full_path = os.path.abspath(os.path.join(p_dir, rel_path.lstrip("/"))) if rel_path else p_dir

            workspace.file_explorer.refresh_tree()

            if rel_path and os.path.exists(full_path) and os.path.isfile(full_path):
                workspace.editor_tabs.open_file(full_path)
                workspace.set_active_tab("code")
                if hasattr(main_win, "segmented_tabs"):
                    main_win.segmented_tabs.set_current_index(0)

            workspace.reload_preview()
            try:
                workspace.timeline_view.take_snapshot()
            except Exception:
                pass

    def _on_error(self, err_msg):
        self.live_thought_dock.finish_thinking()
        if not self.current_assistant_bubble:
            self.current_assistant_bubble = self._add_message("assistant", "")
        self.current_assistant_bubble.append_text(f"\n\n<span style='color:#ef4444;'>{err_msg}</span>")
        self._scroll_to_bottom()
        self._save_chat_history()

    def _on_agent_finished(self):
        self.live_thought_dock.finish_thinking()
        self.btn_stop.hide()
        self.btn_send.show()
        if self.current_thought_card:
            self.current_thought_card.mark_completed()
        self.update_model_hud()
        self._save_chat_history()

    def abort_generation(self):
        if self.agent_worker:
            self.agent_worker.abort()
            self.live_thought_dock.finish_thinking()
            self.lbl_status.setText("🤖 <b>Durduruldu</b>")
            self.btn_stop.hide()
            self.btn_send.show()

    def _add_message(self, role, text):
        bubble = MessageBubble(role, text)
        bubble.delete_requested.connect(self._delete_chat_widget)
        self.chat_items.append(bubble)
        self.messages_layout.insertWidget(self.messages_layout.count() - 1, bubble)
        self._scroll_to_bottom()
        self._save_chat_history()
        return bubble
