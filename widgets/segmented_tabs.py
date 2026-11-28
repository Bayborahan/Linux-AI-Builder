from PyQt6.QtWidgets import QWidget, QHBoxLayout, QPushButton, QButtonGroup
from PyQt6.QtCore import pyqtSignal, Qt, QSize
from ui.icons import get_svg_icon
from core.i18n import i18n

class SegmentedTabs(QWidget):
    tab_changed = pyqtSignal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("segmentedTabsContainer")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(3, 3, 3, 3)
        layout.setSpacing(2)

        self.button_group = QButtonGroup(self)
        self.button_group.setExclusive(True)

        self.tab_keys = [
            ("code", "tab_code"),
            ("preview", "tab_preview"),
            ("console", "tab_console"),
            ("plan", "tab_plan"),
            ("timeline", "tab_timeline")
        ]

        self.buttons = []
        for idx, (icon_name, lang_key) in enumerate(self.tab_keys):
            btn = QPushButton(i18n.t(lang_key).replace("&", "&&"))
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setIcon(get_svg_icon(icon_name, color="#94a3b8", size=15))
            btn.setIconSize(QSize(15, 15))
            btn.setObjectName("segmentedTabBtn")

            self.button_group.addButton(btn, idx)
            layout.addWidget(btn)
            self.buttons.append(btn)

        self.button_group.idClicked.connect(self._on_btn_clicked)
        self.buttons[0].setChecked(True)
        self._update_icon_colors(0)

        # Dil değişimini canlı dinle
        i18n.language_changed.connect(self.retranslate_ui)

    def retranslate_ui(self):
        for idx, (_, lang_key) in enumerate(self.tab_keys):
            self.buttons[idx].setText(i18n.t(lang_key).replace("&", "&&"))

    def _on_btn_clicked(self, idx):
        self._update_icon_colors(idx)
        self.tab_changed.emit(idx)

    def _update_icon_colors(self, active_idx):
        for i, btn in enumerate(self.buttons):
            icon_name = self.tab_keys[i][0]
            if i == active_idx:
                btn.setIcon(get_svg_icon(icon_name, color="#38bdf8", size=15))
            else:
                btn.setIcon(get_svg_icon(icon_name, color="#94a3b8", size=15))

    def set_current_index(self, index):
        if 0 <= index < len(self.buttons):
            self.buttons[index].setChecked(True)
            self._update_icon_colors(index)
