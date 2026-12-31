import os
from PyQt6.QtWidgets import (
    QMainWindow, QWidget, QHBoxLayout, QVBoxLayout, QSplitter,
    QLabel, QPushButton, QFrame, QApplication, QSystemTrayIcon, QMenu
)
from PyQt6.QtGui import QKeySequence, QShortcut, QAction
from PyQt6.QtCore import Qt, QPoint, QSize, QTimer

from core.i18n import i18n
from core.settings_manager import settings
from core.system_monitor import SystemMonitor
from core.project_runner import ProjectRunner
from core.native_preview import detect_native_gui_project
from core.preview_server import preview_server
from ui.workspace import WorkspaceArea
from ui.icons import get_svg_icon, get_app_logo_icon, get_app_logo_pixmap
from ui.theme import generate_theme
from widgets.segmented_tabs import SegmentedTabs
from widgets.flyout_menu import FlyoutMenu
from widgets.chat_sidebar import ChatSidebarWidget
from widgets.quick_open_dialog import QuickOpenDialog
from widgets.project_search_dialog import ProjectSearchDialog

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self._force_quit = False
        self.tray_icon = None

        self.setWindowTitle(i18n.t("app_title"))
        self.setWindowIcon(get_app_logo_icon())
        self.resize(1650, 960)

        self.monitor = SystemMonitor(parent=self)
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
        self.workspace.editor_tabs.inline_ai_prompt_submitted.connect(self._on_inline_ai_submitted)
        self.workspace.editor_tabs.open_folder_requested.connect(self.workspace.file_explorer.open_project_folder)
        self.workspace.editor_tabs.open_archive_requested.connect(self.workspace.file_explorer.open_project_archive)
        self.workspace.editor_tabs.new_project_requested.connect(self.workspace.file_explorer.new_project)
        self.workspace.file_explorer.project_opened_signal.connect(self.chat_panel.switch_project_history)
        self.workspace.file_explorer.project_closed_signal.connect(lambda: self.chat_panel.switch_project_history(""))

        root_layout.addWidget(self._create_header_toolbar())

        self.main_splitter = QSplitter(Qt.Orientation.Horizontal)
        self.main_splitter.setChildrenCollapsible(False)
        root_layout.addWidget(self.main_splitter, 1)

        self.main_splitter.addWidget(self.chat_panel)
        self.main_splitter.addWidget(self.workspace)

        saved_main_sizes = settings.get("splitter_main_sizes", [360, 1290])
        self.main_splitter.setSizes(saved_main_sizes)
        self.main_splitter.splitterMoved.connect(self._save_splitter_sizes)

        self.flyout_menu = FlyoutMenu(self)
        self.flyout_menu.hide()
        self.flyout_menu.theme_changed_signal.connect(self.apply_theme_and_fonts)
        self.flyout_menu.tray_settings_changed_signal.connect(self.apply_tray_settings)
        self.flyout_menu.update_available_signal.connect(self._on_update_available)
        if settings.get("auto_check_updates", True):
            QTimer.singleShot(4000, lambda: self.flyout_menu.check_for_updates(silent=True))

        self.quick_open_dlg = QuickOpenDialog(self)
        self.quick_open_dlg.file_selected.connect(self.workspace._on_file_opened)
        self.quick_open_shortcut = QShortcut(QKeySequence("Ctrl+P"), self)
        self.quick_open_shortcut.activated.connect(self._open_quick_open_dialog)

        self.project_search_dlg = ProjectSearchDialog(self)
        self.project_search_dlg.match_selected.connect(self._on_global_search_match)
        self.project_search_shortcut = QShortcut(QKeySequence("Ctrl+Shift+F"), self)
        self.project_search_shortcut.activated.connect(self._open_project_search_dialog)

        self.workspace.error_count_changed.connect(self.segmented_tabs.set_console_error_count)

        self._setup_system_tray()
        self.apply_tray_settings()

        settings.font_sizes_changed.connect(self.apply_theme_and_fonts)
        i18n.language_changed.connect(self.retranslate_ui)

        self.apply_theme_and_fonts()
        self.retranslate_ui()

    def _setup_system_tray(self):
        if not QSystemTrayIcon.isSystemTrayAvailable():
            self.tray_icon = None
            return

        self.tray_icon = QSystemTrayIcon(get_app_logo_icon(color="#dfdfdf"), self)
        self.tray_icon.setToolTip(i18n.t("app_title"))

        self.tray_menu = QMenu(self)
        self.act_tray_toggle = QAction(i18n.t("tray_toggle_window"), self)
        self.act_tray_toggle.triggered.connect(self._toggle_window_visibility)
        self.tray_menu.addAction(self.act_tray_toggle)

        self.act_tray_settings = QAction(i18n.t("tooltip_settings"), self)
        self.act_tray_settings.triggered.connect(self._open_settings_from_tray)
        self.tray_menu.addAction(self.act_tray_settings)

        self.act_tray_update = QAction(i18n.t("update_btn_check"), self)
        self.act_tray_update.triggered.connect(self._open_updates_from_anywhere)
        self.tray_menu.addAction(self.act_tray_update)

        self.tray_menu.addSeparator()

        self.act_tray_quit = QAction(i18n.t("tray_quit"), self)
        self.act_tray_quit.triggered.connect(self._quit_application)
        self.tray_menu.addAction(self.act_tray_quit)

        self.tray_icon.setContextMenu(self.tray_menu)
        self.tray_icon.activated.connect(self._on_tray_activated)

    def apply_tray_settings(self):
        if not self.tray_icon:
            return
        enabled = bool(settings.get("tray_icon_enabled", True))
        self.tray_icon.setVisible(enabled)

    def _on_tray_activated(self, reason):
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick
        ):
            self._toggle_window_visibility()

    def _toggle_window_visibility(self):
        if self.isVisible() and not self.isMinimized():
            self.hide()
        else:
            self.showNormal()
            self.raise_()
            self.activateWindow()

    def _open_settings_from_tray(self):
        if not self.isVisible() or self.isMinimized():
            self.showNormal()
        self.raise_()
        self.activateWindow()
        if not self.flyout_menu.isVisible():
            self._toggle_flyout_menu()

    def _on_update_available(self, info):
        ver = info.get("latest_version", "")
        if ver:
            self._latest_update_ver = ver
            self.btn_update_badge.setText(f"⬆ v{ver}")
            self.btn_update_badge.setToolTip(i18n.t("update_badge_tooltip").replace("{ver}", f"v{ver}"))
            self.btn_update_badge.show()

    def _open_updates_from_anywhere(self):
        if not self.isVisible() or self.isMinimized():
            self.showNormal()
        self.raise_()
        self.activateWindow()
        if not self.flyout_menu.isVisible():
            self._toggle_flyout_menu()
        self.flyout_menu._on_category_hover(3)
        if not getattr(self.flyout_menu, "_latest_update_info", None):
            self.flyout_menu.check_for_updates(silent=False)

    def _shutdown_background_resources(self):
        if hasattr(self, "monitor") and self.monitor:
            self.monitor.stop()
        if hasattr(self, "chat_panel") and hasattr(self.chat_panel, "cleanup_workers"):
            self.chat_panel.cleanup_workers()
        if hasattr(self, "flyout_menu") and hasattr(self.flyout_menu, "cleanup_workers"):
            self.flyout_menu.cleanup_workers()
        if hasattr(self, "workspace") and hasattr(self.workspace, "cleanup_workers"):
            self.workspace.cleanup_workers()
        self.workspace.native_preview.stop_preview()
        self.workspace.terminal_dock.close_all_sessions()
        preview_server.stop_server()

    def _quit_application(self):
        self._force_quit = True
        if self.tray_icon:
            self.tray_icon.hide()
        self._save_splitter_sizes()
        self._shutdown_background_resources()
        QApplication.instance().quit()

    def _open_quick_open_dialog(self):
        p_dir = self.workspace.file_explorer.current_project_dir
        self.quick_open_dlg.show_dialog(p_dir, self)

    def _open_project_search_dialog(self):
        p_dir = self.workspace.file_explorer.current_project_dir
        sel = self.workspace.editor_tabs.editor.selectedText().strip()
        if "\n" in sel:
            sel = ""
        self.project_search_dlg.show_dialog(p_dir, self, initial_query=sel)

    def _on_global_search_match(self, file_path, line_no):
        self.workspace.set_active_tab("code")
        if hasattr(self, "segmented_tabs"):
            self.segmented_tabs.set_current_index(0)
        self.workspace.editor_tabs.goto_line(file_path, line_no)

    def _on_inline_ai_submitted(self, file_path, selected_code, prompt):
        clean_f = os.path.basename(file_path) if file_path else ("code" if i18n.current_lang == "en" else "kod")
        if i18n.current_lang == "en":
            ai_query = (
                f"🎯 Inspect the selected code block in `{clean_f}`:\n"
                f"```text\n{selected_code.strip()}\n```\n"
                f"Requested Change: {prompt}\n"
                f"Please use the `edit_file` tool to surgically update only this section."
            )
        else:
            ai_query = (
                f"🎯 `{clean_f}` dosyasındaki seçili kod bloğunu incele:\n"
                f"```text\n{selected_code.strip()}\n```\n"
                f"İstenen Değişiklik: {prompt}\n"
                f"Lütfen `edit_file` aracını kullanarak sadece bu kod parçasını cerrahi olarak düzenle."
            )
        self.chat_panel.txt_input.setText(ai_query)
        self.chat_panel.send_message()

    def _save_splitter_sizes(self):
        sizes = self.main_splitter.sizes()
        if len(sizes) >= 2 and sizes[0] >= 160 and sizes[1] >= 300:
            settings.set("splitter_main_sizes", sizes)

    def closeEvent(self, event):
        self._save_splitter_sizes()
        tray_on = bool(settings.get("tray_icon_enabled", True)) and self.tray_icon and self.tray_icon.isVisible()
        min_to_tray = bool(settings.get("minimize_to_tray", False))

        if not self._force_quit and tray_on and min_to_tray:
            event.ignore()
            self.hide()
            return

        if self.tray_icon:
            self.tray_icon.hide()
        self._shutdown_background_resources()
        super().closeEvent(event)

    def _on_generate_plan_requested(self):
        if i18n.current_lang == "en":
            prompt = "Analyze the current project's file structure and source code, then create and save a comprehensive `plan.md` architectural roadmap."
        else:
            prompt = "Bu projenin mevcut dosya yapısını ve kodlarını analiz ederek kapsamlı bir plan.md yol haritası dosyası oluştur ve kaydet."
        self.chat_panel.txt_input.setText(prompt)
        self.chat_panel.send_message()

    def _on_save_project_clicked(self):
        self.workspace.editor_tabs.save_current_file()
        try:
            self.workspace.timeline_view.take_snapshot(reason_key='timeline_reason_save')
        except Exception:
            pass
        self.workspace.reload_preview()
        self.btn_save.setText(f" {i18n.t('btn_saved')}")
        QTimer.singleShot(1500, lambda: self.btn_save.setText(f" {i18n.t('btn_save_project')}"))

    def _on_undo_clicked(self):
        snaps_dir = self.workspace.timeline_view._get_snapshots_dir(create=False)
        if snaps_dir and os.path.isdir(snaps_dir):
            snaps = sorted(
                [d for d in os.listdir(snaps_dir) if d.startswith("snap_") and os.path.isdir(os.path.join(snaps_dir, d))],
                reverse=True,
            )
            if snaps:
                # En son snapshot AI sonrası / kayıt sonrası durumsa bir önceki yedeğe (snaps[1]) dön
                chosen = snaps[0]
                if len(snaps) >= 2:
                    meta0 = self.workspace.timeline_view._read_snapshot_meta(os.path.join(snaps_dir, snaps[0]), snaps[0])
                    if meta0.get("reason_key") in ("timeline_reason_post_ai", "timeline_reason_save"):
                        chosen = snaps[1]
                target_snap = os.path.join(snaps_dir, chosen)
                meta = self.workspace.timeline_view._read_snapshot_meta(target_snap, chosen)
                self.workspace.timeline_view._restore_snapshot(target_snap, meta.get("timestamp", ""))

    def _on_run_clicked(self):
        p_dir = self.workspace.file_explorer.current_project_dir
        action_type, command = ProjectRunner.detect_run_action(p_dir)
        is_native_gui = (action_type != "preview") and bool(detect_native_gui_project(p_dir))

        if action_type == "preview" or is_native_gui:
            if not self.workspace.is_split_view and not self.workspace.preview_panel.isVisible():
                self.workspace.toggle_split_view()
            self.workspace.reload_preview()
        else:
            if self.workspace.views_stack.currentIndex() != 0 or not self.workspace.center_widget.isVisible():
                self.workspace.set_active_tab("code")
                if hasattr(self, "segmented_tabs"):
                    self.segmented_tabs.set_current_index(0)
            if not self.workspace.is_terminal_open:
                self.workspace.toggle_terminal()
            self.workspace.terminal_dock.send_command(f"{command}\n")

    def _on_fix_error_requested(self, prompt_text):
        self.chat_panel.txt_input.setText(prompt_text)
        self.chat_panel.send_message()

    def _on_element_inspected(self, html_snippet):
        clean_html = html_snippet.strip()[:600]
        if i18n.current_lang == "en":
            prompt = f"🎯 [Selected Preview Element]:\n```html\n{clean_html}\n```\nInspect this component and apply the following change: "
        else:
            prompt = f"🎯 [Önizlemede Seçilen Bileşen]:\n```html\n{clean_html}\n```\nBu bileşeni incele ve şu değişikliği yap: "
        self.chat_panel.txt_input.setText(prompt)
        self.chat_panel.txt_input.setFocus()
        from PyQt6.QtGui import QTextCursor
        cursor = self.chat_panel.txt_input.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        self.chat_panel.txt_input.setTextCursor(cursor)

    def retranslate_ui(self, lang_code=None):
        self.setWindowTitle(i18n.t("app_title"))
        self.btn_hamburger.setToolTip(i18n.t("tooltip_settings"))
        self.btn_toggle_sidebar.setToolTip(i18n.t("tooltip_toggle_sidebar"))
        self.btn_split.setText(f" {i18n.t('btn_split')}")
        self.btn_terminal.setText(f" {i18n.t('btn_terminal')}")
        self.btn_undo.setText(f" {i18n.t('btn_undo')}")
        self.btn_undo.setToolTip(i18n.t("tooltip_undo"))
        self.btn_run.setText(f" {i18n.t('btn_run')}")
        self.btn_save.setText(f" {i18n.t('btn_save_project')}")
        if getattr(self, "_latest_update_ver", ""):
            self.btn_update_badge.setToolTip(
                i18n.t("update_badge_tooltip").replace("{ver}", f"v{self._latest_update_ver}")
            )

        if self.tray_icon:
            self.tray_icon.setToolTip(i18n.t("app_title"))
            self.act_tray_toggle.setText(i18n.t("tray_toggle_window"))
            self.act_tray_settings.setText(i18n.t("tooltip_settings"))
            self.act_tray_update.setText(i18n.t("update_btn_check"))
            self.act_tray_quit.setText(i18n.t("tray_quit"))

    def apply_theme_and_fonts(self):
        theme_mode = settings.get_effective_theme()
        ui_font = settings.get("font_size_ui", 12)
        qApp = QApplication.instance()
        if qApp:
            qApp.setStyleSheet(generate_theme(theme_mode, ui_font))

        term_font = settings.get("font_size_terminal", 10)
        self.workspace.terminal_dock.set_font_size(term_font)

        is_light = (theme_mode == "light")
        logo_col = "#0f172a" if is_light else "#e2e8f0"
        if hasattr(self, "lbl_brand_logo"):
            self.lbl_brand_logo.setPixmap(get_app_logo_pixmap(22, color=logo_col))
        if hasattr(self, "btn_hamburger"):
            self.btn_hamburger.setIcon(get_svg_icon("menu", color=logo_col, size=18))
        if hasattr(self, "btn_toggle_sidebar"):
            self.btn_toggle_sidebar.setIcon(get_svg_icon("sidebar", color="#475569" if is_light else "#94a3b8", size=17))
        if hasattr(self, "header_sep"):
            self.header_sep.setStyleSheet(f"color: {'#cbd5e1' if is_light else '#383838'};")
        if hasattr(self, "btn_update_badge"):
            badge_fg = "#047857" if is_light else "#4ade80"
            badge_bg = "rgba(16, 185, 129, 0.14)" if is_light else "rgba(16, 185, 129, 0.18)"
            self.btn_update_badge.setStyleSheet(f"""
                QPushButton {{
                    background: {badge_bg};
                    color: {badge_fg};
                    border: 1px solid #10b981;
                    border-radius: 6px;
                    padding: 4px 10px;
                    font-size: 11px;
                    font-weight: bold;
                }}
                QPushButton:hover {{ background: #10b981; color: #ffffff; }}
            """)
        self.workspace.terminal_dock.update_ui_theme(theme_mode)

        chat_font = settings.get("font_size_chat", 13)
        self.chat_panel.set_chat_font_size(chat_font)
        self.chat_panel.update_ui_theme(theme_mode)
        self.workspace.editor_tabs.update_ui_theme(theme_mode)
        self.workspace.file_explorer.update_ui_theme(theme_mode)
        self.workspace.update_ui_theme(theme_mode)
        if hasattr(self, "flyout_menu"):
            self.flyout_menu.update_ui_theme(theme_mode)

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
        self.btn_hamburger.clicked.connect(self._toggle_flyout_menu)
        layout.addWidget(self.btn_hamburger)

        self.btn_toggle_sidebar = QPushButton()
        self.btn_toggle_sidebar.setIcon(get_svg_icon("sidebar", color="#94a3b8", size=17))
        self.btn_toggle_sidebar.setIconSize(QSize(17, 17))
        self.btn_toggle_sidebar.setProperty("class", "iconOnlyBtn")
        self.btn_toggle_sidebar.clicked.connect(self._toggle_sidebar)
        layout.addWidget(self.btn_toggle_sidebar)

        # Tux-Baykuş SVG Marka Logosu + Uygulama Adı
        brand_box = QWidget()
        brand_box.setStyleSheet("background: transparent; border: none;")
        brand_layout = QHBoxLayout(brand_box)
        brand_layout.setContentsMargins(2, 0, 4, 0)
        brand_layout.setSpacing(7)

        self.lbl_brand_logo = QLabel()
        self.lbl_brand_logo.setFixedSize(22, 22)
        self.lbl_brand_logo.setPixmap(get_app_logo_pixmap(22, color="#e2e8f0"))
        self.lbl_brand_logo.setStyleSheet("background: transparent; border: none;")
        brand_layout.addWidget(self.lbl_brand_logo)

        lbl_brand = QLabel("<b>Linux AI Builder</b>")
        lbl_brand.setStyleSheet("background: transparent; border: none;")
        brand_layout.addWidget(lbl_brand)
        layout.addWidget(brand_box)
        layout.addSpacing(4)

        self.segmented_tabs = SegmentedTabs()
        self.segmented_tabs.tab_changed.connect(self._on_segmented_tab_changed)
        layout.addWidget(self.segmented_tabs)

        self.header_sep = QFrame()
        self.header_sep.setFrameShape(QFrame.Shape.VLine)
        self.header_sep.setStyleSheet("color: #383838;")
        layout.addWidget(self.header_sep)

        self.btn_split = QPushButton()
        self.btn_split.setIcon(get_svg_icon("split", color="#38bdf8", size=16))
        self.btn_split.setIconSize(QSize(16, 16))
        self.btn_split.setProperty("class", "actionBtn")
        self.btn_split.clicked.connect(self.workspace.toggle_split_view)
        layout.addWidget(self.btn_split)

        self.btn_terminal = QPushButton()
        self.btn_terminal.setIcon(get_svg_icon("terminal", color="#4ade80", size=16))
        self.btn_terminal.setIconSize(QSize(16, 16))
        self.btn_terminal.setProperty("class", "actionBtn")
        self.btn_terminal.clicked.connect(self.workspace.toggle_terminal)
        layout.addWidget(self.btn_terminal)

        self.btn_undo = QPushButton()
        self.btn_undo.setIcon(get_svg_icon("undo", color="#fbbf24", size=15))
        self.btn_undo.setIconSize(QSize(15, 15))
        self.btn_undo.setProperty("class", "actionBtn")
        self.btn_undo.clicked.connect(self._on_undo_clicked)
        layout.addWidget(self.btn_undo)

        layout.addStretch()

        self.btn_run = QPushButton()
        self.btn_run.setObjectName("btnRun")
        self.btn_run.setIcon(get_svg_icon("play", color="#ffffff", size=13))
        self.btn_run.setIconSize(QSize(13, 13))
        self.btn_run.clicked.connect(self._on_run_clicked)
        layout.addWidget(self.btn_run)

        self.btn_save = QPushButton()
        self.btn_save.setObjectName("btnSave")
        self.btn_save.setIcon(get_svg_icon("save", color="#ffffff", size=15))
        self.btn_save.setIconSize(QSize(15, 15))
        self.btn_save.clicked.connect(self._on_save_project_clicked)
        layout.addWidget(self.btn_save)

        self.btn_update_badge = QPushButton()
        self.btn_update_badge.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_update_badge.setStyleSheet("""
            QPushButton {
                background: rgba(16, 185, 129, 0.18);
                color: #4ade80;
                border: 1px solid #10b981;
                border-radius: 6px;
                padding: 4px 10px;
                font-size: 11px;
                font-weight: bold;
            }
            QPushButton:hover { background: #10b981; color: #ffffff; }
        """)
        self.btn_update_badge.clicked.connect(self._open_updates_from_anywhere)
        self.btn_update_badge.hide()
        layout.addWidget(self.btn_update_badge)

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
