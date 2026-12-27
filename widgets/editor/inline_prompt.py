from PyQt6.QtWidgets import (
    QHBoxLayout, QLineEdit, QPushButton, QLabel, QFrame
)
from PyQt6.QtCore import Qt, pyqtSignal
from ui.icons import get_svg_icon
from core.i18n import i18n

class InlineAIPromptBar(QFrame):
    submit_prompt = pyqtSignal(str)
    close_requested = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.hide()
        self.setFixedHeight(36)
        self.setStyleSheet("""
            InlineAIPromptBar {
                background-color: #12101a;
                border: 1px solid #8b5cf6;
                border-radius: 6px;
                padding: 2px 6px;
            }
        """)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(6, 2, 6, 2)
        layout.setSpacing(6)

        icon_lbl = QLabel()
        icon_lbl.setPixmap(get_svg_icon("brain", color="#a78bfa", size=14).pixmap(14, 14))
        icon_lbl.setStyleSheet("border:none; background:transparent;")
        layout.addWidget(icon_lbl)

        self.lbl_head = QLabel(i18n.t("inline_ai_label"))
        self.lbl_head.setStyleSheet("color: #c4b5fd; font-size: 11px; font-weight: bold; border:none; background:transparent;")
        layout.addWidget(self.lbl_head)

        self.txt_input = QLineEdit()
        self.txt_input.setPlaceholderText(i18n.t("inline_ai_placeholder"))
        self.txt_input.setStyleSheet("background: transparent; border: none; color: #ffffff; font-size: 12px;")
        self.txt_input.returnPressed.connect(self._on_submit)
        self.txt_input.installEventFilter(self)
        layout.addWidget(self.txt_input, 1)

        self.btn_run = QPushButton(f" {i18n.t('inline_ai_apply')}")
        self.btn_run.setIcon(get_svg_icon("zap", color="#ffffff", size=11))
        self.btn_run.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_run.setStyleSheet("""
            QPushButton { background: #7c3aed; color: #fff; font-size: 10.5px; font-weight: bold; border:none; border-radius: 4px; padding: 3px 8px; }
            QPushButton:hover { background: #6d28d9; }
        """)
        self.btn_run.clicked.connect(self._on_submit)
        layout.addWidget(self.btn_run)

        btn_close = QPushButton("✕")
        btn_close.setFixedSize(16, 16)
        btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_close.setStyleSheet("background: transparent; border: none; color: #94a3b8; font-size: 10px; font-weight: bold;")
        btn_close.clicked.connect(self.hide_bar)
        layout.addWidget(btn_close)

        i18n.language_changed.connect(self.retranslate_ui)

    def retranslate_ui(self):
        self.lbl_head.setText(i18n.t("inline_ai_label"))
        self.txt_input.setPlaceholderText(i18n.t("inline_ai_placeholder"))
        self.btn_run.setText(f" {i18n.t('inline_ai_apply')}")

    def show_prompt_bar(self):
        self.txt_input.clear()
        self.show()
        self.raise_()
        self.txt_input.setFocus()

    def eventFilter(self, obj, event):
        from PyQt6.QtCore import QEvent
        if obj is self.txt_input and event.type() == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Escape:
            self.hide_bar()
            return True
        return super().eventFilter(obj, event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.hide_bar()
            event.accept()
            return
        super().keyPressEvent(event)

    def hide_bar(self):
        self.hide()
        self.close_requested.emit()

    def _on_submit(self):
        query = self.txt_input.text().strip()
        if query:
            self.submit_prompt.emit(query)
            self.hide()
