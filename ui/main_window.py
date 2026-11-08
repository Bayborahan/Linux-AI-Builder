from PyQt6.QtWidgets import (
    QMainWindow, QWidget, QHBoxLayout, QVBoxLayout, QSplitter,
    QLabel, QPushButton, QFrame, QApplication
)
from PyQt6.QtCore import Qt, QPoint, QSize

from core.i18n import i18n
from core.settings_manager import settings
from core.system_monitor import SystemMonitor
from core.project_runner import ProjectRunner
from ui.workspace import WorkspaceArea
from ui.icons import get_svg_icon
from ui.theme import generate_theme
from widgets.segmented_tabs import SegmentedTabs
from widgets.flyout_menu import FlyoutMenu
from widgets.chat_sidebar import ChatSidebarWidget

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(i18n.t("app_title"))
        self.resize(1650, 960)

        self.monitor = SystemMonitor()
        self.monitor.stats_updated.connect(self._update_ram_hud)

        root_widget = QWidget()
        self.setCentralWidget(root_widget)
        root_layout = QVBoxLayout(root_widget)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        self.workspace = WorkspaceArea()
        self.chat_panel = ChatSidebarWidget()
        self.workspace.inspect_element_selected.connect(self._on_element_inspected)
        self.workspace.fix_error_requested.connect(self._on_fix_error_requested)
        self.workspace.terminal_dock.fix_terminal_error_requested.connect(self._on_fix_error_requested)
        self.workspace.generate_plan_signal.connect(self._on_generate_plan_requested)
        self.workspace.preview_errors_detected.connect(self.chat_panel.handle_preview_errors)

        root_layout.addWidget(self._create_header_toolbar())

        # Ana Splitter (Sohbet & Çalışma Alanı)
        self.main_splitter = QSplitter(Qt.Orientation.Horizontal)
        self.main_splitter.setChildrenCollapsible(False)
        root_layout.addWidget(self.main_splitter, 1)

        self.main_splitter.addWidget(self.chat_panel)
        self.main_splitter.addWidget(self.workspace)

        # Kaydedilen Splitter Boyutlarını Geri Yükle
        saved_main_sizes = settings.get("splitter_main_sizes", [360, 1290])
        self.main_splitter.setSizes(saved_main_sizes)
        self.main_splitter.splitterMoved.connect(self._save_splitter_sizes)

        self.flyout_menu = FlyoutMenu(self)
        self.flyout_menu.hide()
        self.flyout_menu.theme_changed_signal.connect(self.apply_theme_and_fonts)

        settings.font_sizes_changed.connect(self.apply_theme_and_fonts)
        i18n.language_changed.connect(self.retranslate_ui)

        self.apply_theme_and_fonts()

    def _save_splitter_sizes(self):
        sizes = self.main_splitter.sizes()
        if len(sizes) >= 2 and sizes[0] >= 160 and sizes[1] >= 300:
            settings.set("splitter_main_sizes", sizes)

    def closeEvent(self, event):
        self._save_splitter_sizes()
        super().closeEvent(event)

    def _on_generate_plan_requested(self):
        prompt = "Bu projenin mevcut dosya yapısını ve kodlarını analiz ederek kapsamlı bir plan.md yol haritası dosyası oluştur ve kaydet."
        self.chat_panel.txt_input.setText(prompt)
        self.chat_panel.send_message()

    def _on_save_project_clicked(self):
        self.workspace.editor_tabs.save_all_open_files()
        try:
            self.workspace.timeline_view.take_snapshot()
        except Exception:
            pass
        self.workspace.reload_preview()
        self.btn_save.setText(" ✓ Kaydedildi!")
        from PyQt6.QtCore import QTimer
        QTimer.singleShot(1500, lambda: self.btn_save.setText(f" {i18n.t('btn_save_project')}"))

    def _on_run_clicked(self):
        p_dir = self.workspace.file_explorer.current_project_dir
        action_type, command = ProjectRunner.detect_run_action(p_dir)

        if action_type == "preview":
            self.workspace.reload_preview()
            if not self.workspace.is_split_view:
                self.workspace.toggle_split_view()
        else:
            if not self.workspace.is_terminal_open:
                self.workspace.toggle_terminal()
            self.workspace.terminal_dock.send_command(f"{command}\n")

    def _on_fix_error_requested(self, prompt_text):
        self.chat_panel.txt_input.setText(prompt_text)
        self.chat_panel.send_message()

    def _on_element_inspected(self, html_snippet):
        clean_html = html_snippet.strip()[:600]
        prompt = f"🎯 [Önizlemede Seçilen Bileşen]:\n```html\n{clean_html}\n```\nBu bileşeni incele ve şu değişikliği yap: "
        self.chat_panel.txt_input.setText(prompt)
        self.chat_panel.txt_input.setFocus()
        cursor = self.chat_panel.txt_input.textCursor()
        from PyQt6.QtGui import QTextCursor
        cursor.movePosition(QTextCursor.MoveOperation.End)
        self.chat_panel.txt_input.setTextCursor(cursor)

    def retranslate_ui(self, lang_code=None):
        self.setWindowTitle(i18n.t("app_title"))
        self.btn_split.setText(f" {i18n.t('btn_split')}")
        self.btn_terminal.setText(f" {i18n.t('btn_terminal')}")
        self.btn_run.setText(f" {i18n.t('btn_run')}")
        self.btn_save.setText(f" {i18n.t('btn_save_project')}")

    def apply_theme_and_fonts(self):
        theme_mode = settings.get_effective_theme()
        ui_font = settings.get("font_size_ui", 12)
        qApp = QApplication.instance()
        if qApp:
            qApp.setStyleSheet(generate_theme(theme_mode, ui_font))

        term_font = settings.get("font_size_terminal", 10)
        self.workspace.terminal_dock.set_font_size(term_font)

    def _create_header_toolbar(self):
        bar = QWidget()
        bar.setObjectName("headerToolbar")
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(10, 6, 12, 6)
        layout.setSpacing(10)

        self.btn_hamburger = QPushButton()
        self.btn_hamburger.setIcon(get_svg_icon("menu", color="#e2e8f0", size=18))
        self.btn_hamburger.setIconSize(QSize(18, 18))
        self.btn_hamburger.setProperty("class", "iconOnlyBtn")
        self.btn_hamburger.setToolTip("Ayarlar Menüsü")
        self.btn_hamburger.clicked.connect(self._toggle_flyout_menu)
        layout.addWidget(self.btn_hamburger)

        self.btn_toggle_sidebar = QPushButton()
        self.btn_toggle_sidebar.setIcon(get_svg_icon("sidebar", color="#94a3b8", size=17))
        self.btn_toggle_sidebar.setIconSize(QSize(17, 17))
        self.btn_toggle_sidebar.setProperty("class", "iconOnlyBtn")
        self.btn_toggle_sidebar.setToolTip("Sohbet Panelini Gizle / Göster")
        self.btn_toggle_sidebar.clicked.connect(self._toggle_sidebar)
        layout.addWidget(self.btn_toggle_sidebar)

        lbl_brand = QLabel("<b>AI Builder</b> <span style='color:#71717a;font-size:11px;'>Native IDE</span>")
        layout.addWidget(lbl_brand)
        layout.addSpacing(6)

        self.segmented_tabs = SegmentedTabs()
        self.segmented_tabs.tab_changed.connect(self._on_segmented_tab_changed)
        layout.addWidget(self.segmented_tabs)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.VLine)
        sep.setStyleSheet("color: #383838;")
        layout.addWidget(sep)

        self.btn_split = QPushButton(f" {i18n.t('btn_split')}")
        self.btn_split.setIcon(get_svg_icon("split", color="#38bdf8", size=16))
        self.btn_split.setIconSize(QSize(16, 16))
        self.btn_split.setProperty("class", "actionBtn")
        self.btn_split.clicked.connect(self.workspace.toggle_split_view)
        layout.addWidget(self.btn_split)

        self.btn_terminal = QPushButton(f" {i18n.t('btn_terminal')}")
        self.btn_terminal.setIcon(get_svg_icon("terminal", color="#4ade80", size=16))
        self.btn_terminal.setIconSize(QSize(16, 16))
        self.btn_terminal.setProperty("class", "actionBtn")
        self.btn_terminal.clicked.connect(self.workspace.toggle_terminal)
        layout.addWidget(self.btn_terminal)

        layout.addStretch()

        self.btn_run = QPushButton(f" {i18n.t('btn_run')}")
        self.btn_run.setObjectName("btnRun")
        self.btn_run.setIcon(get_svg_icon("play", color="#ffffff", size=13))
        self.btn_run.setIconSize(QSize(13, 13))
        self.btn_run.clicked.connect(self._on_run_clicked)
        layout.addWidget(self.btn_run)

        self.btn_save = QPushButton(f" {i18n.t('btn_save_project')}")
        self.btn_save.setObjectName("btnSave")
        self.btn_save.setIcon(get_svg_icon("save", color="#ffffff", size=15))
        self.btn_save.setIconSize(QSize(15, 15))
        self.btn_save.clicked.connect(self._on_save_project_clicked)
        layout.addWidget(self.btn_save)

        self.ram_hud = QLabel("RAM: --/--GB (--%)")
        self.ram_hud.setObjectName("ramBadge")
        layout.addWidget(self.ram_hud)

        return bar

    def _toggle_flyout_menu(self):
        btn_pos = self.btn_hamburger.mapTo(self, QPoint(0, self.btn_hamburger.height() + 8))
        self.flyout_menu.toggle_menu(btn_pos)

    def _toggle_sidebar(self):
        self.chat_panel.setVisible(not self.chat_panel.isVisible())

    def _on_segmented_tab_changed(self, index):
        tabs = ["code", "preview", "console", "plan", "timeline"]
        if index < len(tabs):
            self.workspace.set_active_tab(tabs[index])

    def _update_ram_hud(self, used_gb, total_gb, percent):
        self.ram_hud.setText(f"RAM: {used_gb}/{total_gb}GB ({percent}%)")
