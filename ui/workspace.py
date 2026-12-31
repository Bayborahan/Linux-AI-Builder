import html
import os
import shlex
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QSplitter, QLabel, QPushButton, QStackedWidget, QLineEdit
)
from PyQt6.QtCore import Qt, QUrl, pyqtSignal, QTimer, QThread
from PyQt6.QtGui import QColor
from PyQt6.QtWebEngineWidgets import QWebEngineView
from PyQt6.QtWebEngineCore import QWebEnginePage, QWebEngineSettings

from widgets.code_editor import EditorTabContainer
from widgets.terminal_dock import NativeTerminalDock
from widgets.file_explorer import FileExplorerWidget
from widgets.console_view import ConsoleViewWidget
from widgets.plan_view import PlanViewWidget
from widgets.timeline_view import TimelineViewWidget
from widgets.native_preview_widget import NativePreviewWidget
from core.bundler import PreviewBundler
from core.native_preview import detect_native_gui_project
from core.preview_server import preview_server
from core.embedded_php import download_embedded_php
from core.settings_manager import settings
from core.i18n import i18n
from core.diagnostics import ProjectDiagnosticsEngine
from core.error_parser import UniversalErrorParser
from ui.icons import get_svg_icon

INSPECTOR_JS = """
(function() {
    if (window.__inspector_installed) return;
    window.__inspector_installed = true;

    let overlay = document.createElement('div');
    overlay.style.position = 'fixed';
    overlay.style.pointerEvents = 'none';
    overlay.style.zIndex = '9999999';
    overlay.style.backgroundColor = 'rgba(56, 189, 248, 0.25)';
    overlay.style.border = '2px solid #38bdf8';
    overlay.style.borderRadius = '4px';
    overlay.style.display = 'none';
    document.body.appendChild(overlay);

    let inspecting = false;
    window.__toggleInspector = function(active) {
        inspecting = active;
        if (!inspecting) overlay.style.display = 'none';
    };

    document.addEventListener('mousemove', (e) => {
        if (!inspecting) return;
        const target = document.elementFromPoint(e.clientX, e.clientY);
        if (target && target !== overlay) {
            const rect = target.getBoundingClientRect();
            overlay.style.top = rect.top + 'px';
            overlay.style.left = rect.left + 'px';
            overlay.style.width = rect.width + 'px';
            overlay.style.height = rect.height + 'px';
            overlay.style.display = 'block';
        }
    }, true);

    document.addEventListener('click', (e) => {
        if (!inspecting) return;
        e.preventDefault();
        e.stopPropagation();
        const target = document.elementFromPoint(e.clientX, e.clientY);
        if (target && target !== overlay) {
            console.log("__INSPECTED_ELEMENT__:" + target.outerHTML.substring(0, 800));
            window.__toggleInspector(false);
        }
    }, true);
})();
"""

class ConsoleWebEnginePage(QWebEnginePage):
    console_message_signal = pyqtSignal(str, str, int)

    def javaScriptConsoleMessage(self, level, message, lineNumber, sourceID):
        lvl_str = "info"
        if level == QWebEnginePage.JavaScriptConsoleMessageLevel.ErrorMessageLevel:
            lvl_str = "error"
        elif level == QWebEnginePage.JavaScriptConsoleMessageLevel.WarningMessageLevel:
            lvl_str = "warn"
        self.console_message_signal.emit(lvl_str, message, lineNumber)

class _EmbeddedPhpDownloadWorker(QThread):
    finished_signal = pyqtSignal(bool, str)

    def run(self):
        try:
            php_path, ver_line = download_embedded_php()
            self.finished_signal.emit(True, f"{php_path} ({ver_line})" if ver_line else php_path)
        except Exception as e:
            self.finished_signal.emit(False, str(e))


class _ProjectDiagnosticsWorker(QThread):
    finished_signal = pyqtSignal(int, str, list)

    def __init__(self, gen_id, project_dir, parent=None):
        super().__init__(parent)
        self.gen_id = gen_id
        self.project_dir = project_dir

    def run(self):
        try:
            issues = ProjectDiagnosticsEngine.audit_entire_project(self.project_dir)
        except Exception:
            issues = []
        self.finished_signal.emit(self.gen_id, self.project_dir, issues)


class WorkspaceArea(QWidget):
    error_count_changed = pyqtSignal(int)
    inspect_element_selected = pyqtSignal(str)
    fix_error_requested = pyqtSignal(str)
    generate_plan_signal = pyqtSignal()
    preview_errors_detected = pyqtSignal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.total_errors = 0
        self.is_inspecting = False
        self.current_preview_errors = []
        self._static_syntax_issues = []
        self._preview_dirty = True
        self.is_split_view = False
        self.is_terminal_open = True
        self.current_loaded_url = ""
        self._last_preview_proj_dir = ""
        self.preview_mode = "web"
        self._php_dl_worker = None
        self._diag_workers = []
        self._diag_gen = 0

        self._reload_timer = QTimer(self)
        self._reload_timer.setSingleShot(True)
        self._reload_timer.setInterval(250)
        self._reload_timer.timeout.connect(self._do_reload_preview)

        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        self.workspace_splitter = QSplitter(Qt.Orientation.Horizontal)
        self.workspace_splitter.setChildrenCollapsible(False)
        root_layout.addWidget(self.workspace_splitter, 1)

        self.file_explorer = FileExplorerWidget()
        self.file_explorer.file_opened.connect(self._on_file_opened)
        self.file_explorer.project_opened_signal.connect(self._on_project_opened)
        self.file_explorer.project_closed_signal.connect(self._on_project_closed)
        self.workspace_splitter.addWidget(self.file_explorer)

        self.main_content_area = QWidget()
        mc_layout = QVBoxLayout(self.main_content_area)
        mc_layout.setContentsMargins(0, 0, 0, 0)
        mc_layout.setSpacing(0)

        self.views_stack = QStackedWidget()
        mc_layout.addWidget(self.views_stack)
        self.workspace_splitter.addWidget(self.main_content_area)

        self.code_preview_container = QWidget()
        cpc_layout = QVBoxLayout(self.code_preview_container)
        cpc_layout.setContentsMargins(0, 0, 0, 0)
        cpc_layout.setSpacing(0)

        self.code_preview_splitter = QSplitter(Qt.Orientation.Horizontal)
        self.code_preview_splitter.setChildrenCollapsible(False)
        cpc_layout.addWidget(self.code_preview_splitter)

        self.center_widget = QWidget()
        c_layout = QVBoxLayout(self.center_widget)
        c_layout.setContentsMargins(0, 0, 0, 0)
        c_layout.setSpacing(0)

        self.editor_terminal_splitter = QSplitter(Qt.Orientation.Vertical)
        self.editor_tabs = EditorTabContainer()
        self.editor_tabs.file_saved_signal.connect(self._on_editor_file_saved)
        self.file_explorer.file_renamed.connect(self.editor_tabs.handle_file_renamed)
        self.file_explorer.file_deleted.connect(self.editor_tabs.handle_file_deleted)
        self.editor_terminal_splitter.addWidget(self.editor_tabs)

        self.terminal_dock = NativeTerminalDock()
        self.terminal_dock.close_requested.connect(self.toggle_terminal)
        self.terminal_dock.console_error_detected.connect(self._on_structured_console_error)
        self.editor_terminal_splitter.addWidget(self.terminal_dock)

        saved_et = settings.get("splitter_editor_terminal_sizes", [600, 220])
        self.editor_terminal_splitter.setSizes(saved_et)
        self.editor_terminal_splitter.splitterMoved.connect(
            lambda pos, idx: settings.set("splitter_editor_terminal_sizes", self.editor_terminal_splitter.sizes())
        )
        c_layout.addWidget(self.editor_terminal_splitter)
        self.code_preview_splitter.addWidget(self.center_widget)

        self.preview_panel = self._create_preview_panel()
        self.code_preview_splitter.addWidget(self.preview_panel)
        self.preview_panel.hide()

        self.code_preview_splitter.splitterMoved.connect(self._on_code_preview_splitter_moved)
        self.views_stack.addWidget(self.code_preview_container)

        self.console_view = ConsoleViewWidget()
        self.console_view.fix_error_requested.connect(self.fix_error_requested.emit)
        self.console_view.jump_to_location_requested.connect(self._on_jump_to_console_location)
        self.console_view.logs_cleared.connect(self._on_console_cleared)
        self.views_stack.addWidget(self.console_view)

        self.plan_view = PlanViewWidget()
        self.plan_view.generate_plan_requested.connect(self.generate_plan_signal.emit)
        self.views_stack.addWidget(self.plan_view)

        self.timeline_view = TimelineViewWidget()
        self.timeline_view.project_restored_signal.connect(self._on_project_restored)
        self.views_stack.addWidget(self.timeline_view)

        fe_w = self._get_fe_width()
        self.workspace_splitter.setSizes([fe_w, 1200])
        self.workspace_splitter.splitterMoved.connect(self._on_workspace_splitter_moved)
        i18n.language_changed.connect(self.retranslate_ui)

        if self.file_explorer.current_project_dir:
            self.terminal_dock.set_project_dir(self.file_explorer.current_project_dir)
            self.plan_view.set_project_dir(self.file_explorer.current_project_dir)
            self.timeline_view.set_project_dir(self.file_explorer.current_project_dir)
            self.editor_tabs.update_git_branch(self.file_explorer.current_project_dir)
            QTimer.singleShot(350, self.run_project_diagnostics)

        QTimer.singleShot(100, self._warmup_web_engine)

    def _warmup_web_engine(self):
        try:
            self.web_engine.setHtml("<html><body style='background:#0c0c0e;'></body></html>", QUrl("http://127.0.0.1/"))
        except Exception:
            pass

    def retranslate_ui(self):
        self.lbl_preview_title.setText(i18n.t("preview_title"))
        if self.is_inspecting:
            self.btn_inspect_ai.setText(f" {i18n.t('preview_inspecting')}")
            self.btn_inspect_ai.setIcon(get_svg_icon("crosshair", color="#ffffff", size=12))
        else:
            self.btn_inspect_ai.setText(f" {i18n.t('preview_inspect')}")
            self.btn_inspect_ai.setIcon(get_svg_icon("crosshair", color="#38bdf8", size=12))
        self.btn_desktop.setToolTip(i18n.t("preview_device_desktop"))
        self.btn_tablet.setToolTip(i18n.t("preview_device_tablet"))
        self.btn_mobile.setToolTip(i18n.t("preview_device_mobile"))
        self.btn_reload.setToolTip(i18n.t("tooltip_reload_preview"))
        self.btn_nav_back.setToolTip(i18n.t("preview_nav_back"))
        self.btn_nav_forward.setToolTip(i18n.t("preview_nav_forward"))
        self.btn_nav_home.setToolTip(i18n.t("preview_nav_home"))
        self.btn_rotate.setToolTip(i18n.t("preview_rotate"))
        self.btn_snapshot_ai.setToolTip(i18n.t("preview_snap_ai"))
        self.btn_ext_browser.setToolTip(i18n.t("preview_ext_browser"))
        if hasattr(self, "txt_preview_url"):
            self.txt_preview_url.setToolTip(i18n.t("preview_url_tooltip"))
        if not self.file_explorer.current_project_dir and self.preview_mode == "web":
            self.web_engine.setHtml(f"<h3 style='color:#888;text-align:center;margin-top:20%'>{i18n.t('preview_no_project')}</h3>")

    def _get_fe_width(self):
        sizes = self.workspace_splitter.sizes()
        if len(sizes) > 0 and sizes[0] >= 60:
            return sizes[0]
        return settings.get("file_explorer_width", 160)

    def _on_workspace_splitter_moved(self, pos, index):
        sizes = self.workspace_splitter.sizes()
        if len(sizes) > 0 and sizes[0] >= 60:
            settings.set("file_explorer_width", sizes[0])

    def _on_code_preview_splitter_moved(self, pos, index):
        if self.is_split_view:
            sizes = self.code_preview_splitter.sizes()
            if len(sizes) >= 2 and sizes[0] > 50 and sizes[1] > 50:
                settings.set("split_editor_width", sizes[0])
                settings.set("split_preview_width", sizes[1])

    def _create_preview_panel(self):
        panel = QWidget()
        panel.setMinimumWidth(0)
        panel.setStyleSheet("background-color: #0c0c0e;")
        p_layout = QVBoxLayout(panel)
        p_layout.setContentsMargins(0, 0, 0, 0)
        p_layout.setSpacing(0)

        p_toolbar = QWidget()
        self.preview_toolbar = p_toolbar
        p_toolbar.setFixedHeight(36)
        p_toolbar.setStyleSheet("background: #1e1e1e; border-bottom: 1px solid #333; padding: 2px 8px;")
        pt_layout = QHBoxLayout(p_toolbar)
        pt_layout.setContentsMargins(6, 0, 6, 0)
        pt_layout.setSpacing(4)

        # 1. Navigasyon Butonları: Geri, İleri, Anasayfa
        self.btn_nav_back = QPushButton()
        self.btn_nav_back.setIcon(get_svg_icon("arrow_left", color="#a1a1aa", size=12))
        self.btn_nav_back.setFixedSize(22, 22)
        self.btn_nav_back.setToolTip(i18n.t("preview_nav_back"))
        self.btn_nav_back.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_nav_back.setStyleSheet("QPushButton { background: #27272a; border: 1px solid #3f3f46; color: #a1a1aa; border-radius: 4px; font-size: 10px; } QPushButton:hover { color: #fff; background: #3f3f46; }")
        self.btn_nav_back.clicked.connect(lambda: self.web_engine.back())
        pt_layout.addWidget(self.btn_nav_back)

        self.btn_nav_forward = QPushButton()
        self.btn_nav_forward.setIcon(get_svg_icon("arrow_right", color="#a1a1aa", size=12))
        self.btn_nav_forward.setFixedSize(22, 22)
        self.btn_nav_forward.setToolTip(i18n.t("preview_nav_forward"))
        self.btn_nav_forward.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_nav_forward.setStyleSheet("QPushButton { background: #27272a; border: 1px solid #3f3f46; color: #a1a1aa; border-radius: 4px; font-size: 10px; } QPushButton:hover { color: #fff; background: #3f3f46; }")
        self.btn_nav_forward.clicked.connect(lambda: self.web_engine.forward())
        pt_layout.addWidget(self.btn_nav_forward)

        self.btn_nav_home = QPushButton()
        self.btn_nav_home.setIcon(get_svg_icon("home", color="#a1a1aa", size=12))
        self.btn_nav_home.setFixedSize(24, 22)
        self.btn_nav_home.setToolTip(i18n.t("preview_nav_home"))
        self.btn_nav_home.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_nav_home.setStyleSheet("QPushButton { background: #27272a; border: 1px solid #3f3f46; color: #a1a1aa; border-radius: 4px; font-size: 11px; } QPushButton:hover { color: #fff; background: #3f3f46; }")
        self.btn_nav_home.clicked.connect(self._reset_preview_to_root)
        pt_layout.addWidget(self.btn_nav_home)

        pt_layout.addSpacing(6)

        icon_prev = QLabel()
        icon_prev.setPixmap(get_svg_icon("preview", color="#38bdf8", size=14).pixmap(14, 14))
        icon_prev.setStyleSheet("border:none; background:transparent;")
        pt_layout.addWidget(icon_prev)

        self.lbl_preview_title = QLabel(i18n.t("preview_title"))
        self.lbl_preview_title.setStyleSheet("color: #aaa; font-size: 11px; font-weight: bold;")
        pt_layout.addWidget(self.lbl_preview_title)

        self.txt_preview_url = QLineEdit("/")
        self.txt_preview_url.setFixedHeight(22)
        self.txt_preview_url.setMinimumWidth(80)
        self.txt_preview_url.setMaximumWidth(240)
        self.txt_preview_url.setPlaceholderText("/index.html")
        self.txt_preview_url.setToolTip(i18n.t("preview_url_tooltip"))
        self.txt_preview_url.setStyleSheet(
            "background: #141418; color: #94a3b8; border: 1px solid #2e2e36; "
            "border-radius: 4px; padding: 1px 6px; font-family: monospace; font-size: 10.5px;"
        )
        self.txt_preview_url.returnPressed.connect(self._on_preview_url_entered)
        pt_layout.addWidget(self.txt_preview_url, 1)

        pt_layout.addStretch()

        self.btn_inspect_ai = QPushButton(f" {i18n.t('preview_inspect')}")
        self.btn_inspect_ai.setIcon(get_svg_icon("crosshair", color="#38bdf8", size=12))
        self.btn_inspect_ai.setStyleSheet("""
            QPushButton { background: #1e293b; color: #38bdf8; border: 1px solid #0284c7; border-radius: 4px; padding: 2px 8px; font-size: 11px; font-weight: bold; }
            QPushButton:hover { background: #0369a1; color: #fff; }
        """)
        self.btn_inspect_ai.clicked.connect(self._toggle_inspector_mode)
        pt_layout.addWidget(self.btn_inspect_ai)

        self.current_device_mode = "desktop"
        self.is_landscape = False

        self.lbl_viewport_size = QLabel("100%")
        self.lbl_viewport_size.setStyleSheet("color: #71717a; font-family: monospace; font-size: 10px; padding: 0 4px; border: none;")
        pt_layout.addWidget(self.lbl_viewport_size)

        self.btn_desktop = self._create_device_btn("desktop", "preview_device_desktop", lambda: self._set_preview_device("desktop"))
        self.btn_tablet = self._create_device_btn("tablet", "preview_device_tablet", lambda: self._set_preview_device("tablet"))
        self.btn_mobile = self._create_device_btn("mobile", "preview_device_mobile", lambda: self._set_preview_device("mobile"))

        pt_layout.addWidget(self.btn_desktop)
        pt_layout.addWidget(self.btn_tablet)
        pt_layout.addWidget(self.btn_mobile)

        self.btn_rotate = QPushButton()
        self.btn_rotate.setIcon(get_svg_icon("rotate", color="#94a3b8", size=13))
        self.btn_rotate.setFixedSize(22, 22)
        self.btn_rotate.setToolTip(i18n.t("preview_rotate"))
        self.btn_rotate.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_rotate.setStyleSheet("QPushButton { background: transparent; border: none; border-radius: 4px; font-size: 11px; } QPushButton:hover { background: #323233; }")
        self.btn_rotate.clicked.connect(self._rotate_preview_device)
        self.btn_rotate.hide()
        pt_layout.addWidget(self.btn_rotate)

        self.btn_snapshot_ai = QPushButton()
        self.btn_snapshot_ai.setFixedSize(24, 24)
        self.btn_snapshot_ai.setIcon(get_svg_icon("camera", color="#a78bfa", size=14))
        self.btn_snapshot_ai.setToolTip(i18n.t("preview_snap_ai"))
        self.btn_snapshot_ai.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_snapshot_ai.setStyleSheet("QPushButton { background: transparent; border: none; border-radius: 4px; } QPushButton:hover { background: #323233; }")
        self.btn_snapshot_ai.clicked.connect(self._capture_preview_to_chat)
        pt_layout.addWidget(self.btn_snapshot_ai)

        self.btn_ext_browser = QPushButton()
        self.btn_ext_browser.setFixedSize(24, 24)
        self.btn_ext_browser.setIcon(get_svg_icon("globe", color="#38bdf8", size=14))
        self.btn_ext_browser.setToolTip(i18n.t("preview_ext_browser"))
        self.btn_ext_browser.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_ext_browser.setStyleSheet("QPushButton { background: transparent; border: none; border-radius: 4px; } QPushButton:hover { background: #323233; }")
        self.btn_ext_browser.clicked.connect(self._open_in_external_browser)
        pt_layout.addWidget(self.btn_ext_browser)

        self.btn_reload = QPushButton()
        self.btn_reload.setIcon(get_svg_icon("refresh", color="#aaa", size=13))
        self.btn_reload.setToolTip(i18n.t("tooltip_reload_preview"))
        self.btn_reload.setStyleSheet("background: transparent; border: none;")
        self.btn_reload.clicked.connect(self.reload_preview)
        pt_layout.addWidget(self.btn_reload)

        p_layout.addWidget(p_toolbar)

        # Çift Modlu Önizleme Sahnesi (Sayfa 0: Web/React/PHP, Sayfa 1: Native Desktop GUI)
        self.preview_mode_stack = QStackedWidget()

        # Ortalanmış Cihaz Sahnesi (Tablet/Mobil seçildiğinde ortada şık çerçeveyle durur)
        self.preview_stage = QWidget()
        self.preview_stage.setStyleSheet("background-color: #09090b;")
        stage_layout = QHBoxLayout(self.preview_stage)
        stage_layout.setContentsMargins(0, 0, 0, 0)
        stage_layout.setSpacing(0)

        self.web_engine = QWebEngineView()
        self.web_engine.setMinimumWidth(0)
        self.custom_page = ConsoleWebEnginePage(self.web_engine)
        self.custom_page.console_message_signal.connect(self._on_console_message)

        self.custom_page.setBackgroundColor(QColor("#0c0c0e"))
        self.web_engine.setStyleSheet("background-color: #0c0c0e;")
        self.web_engine.setPage(self.custom_page)
        self.web_engine.loadFinished.connect(self._on_preview_loaded)
        self.web_engine.urlChanged.connect(self._on_preview_url_changed)

        we_settings = self.web_engine.settings()
        we_settings.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, True)
        we_settings.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessFileUrls, True)
        we_settings.setAttribute(QWebEngineSettings.WebAttribute.JavascriptEnabled, True)
        we_settings.setAttribute(QWebEngineSettings.WebAttribute.LocalStorageEnabled, True)
        we_settings.setAttribute(QWebEngineSettings.WebAttribute.WebGLEnabled, True)
        we_settings.setAttribute(QWebEngineSettings.WebAttribute.Accelerated2dCanvasEnabled, True)
        we_settings.setAttribute(QWebEngineSettings.WebAttribute.AllowRunningInsecureContent, True)

        stage_layout.addWidget(self.web_engine)
        self.preview_mode_stack.addWidget(self.preview_stage)

        self.native_preview = NativePreviewWidget()
        self.native_preview.runtime_log_signal.connect(self._on_console_message)
        self.native_preview.console_error_detected.connect(self._on_structured_console_error)
        self.native_preview.app_crashed_signal.connect(self._on_native_app_crashed)
        self.preview_mode_stack.addWidget(self.native_preview)

        p_layout.addWidget(self.preview_mode_stack, 1)
        return panel

    def _on_preview_url_changed(self, qurl):
        if not hasattr(self, "txt_preview_url"):
            return
        url_str = qurl.toString() if qurl else ""
        if url_str.startswith("http://127.0.0.1:"):
            path = qurl.path() or "/"
            if qurl.hasQuery():
                path += "?" + qurl.query()
            self.txt_preview_url.setText(path)
        elif url_str and url_str != "about:blank":
            self.txt_preview_url.setText(url_str)

    def _on_preview_url_entered(self):
        raw = self.txt_preview_url.text().strip()
        if not raw:
            return
        if raw.startswith(("http://", "https://")):
            self.web_engine.load(QUrl(raw))
        elif preview_server.is_running:
            route = raw if raw.startswith("/") else f"/{raw}"
            self.web_engine.load(QUrl(f"http://127.0.0.1:{preview_server.port}{route}"))

    def update_ui_theme(self, theme_mode):
        is_light = (theme_mode == "light")
        tb_bg = "#f8fafc" if is_light else "#1e1e1e"
        tb_border = "#cbd5e1" if is_light else "#333333"
        btn_bg = "#e2e8f0" if is_light else "#27272a"
        btn_border = "#94a3b8" if is_light else "#3f3f46"
        txt_col = "#0f172a" if is_light else "#e2e8f0"
        muted_col = "#475569" if is_light else "#94a3b8"
        url_bg = "#ffffff" if is_light else "#141418"

        if hasattr(self, "preview_toolbar"):
            self.preview_toolbar.setStyleSheet(f"background: {tb_bg}; border-bottom: 1px solid {tb_border}; padding: 2px 8px;")
        if hasattr(self, "lbl_preview_title"):
            self.lbl_preview_title.setStyleSheet(f"color: {muted_col}; font-size: 11px; font-weight: bold; background: transparent; border: none;")
        if hasattr(self, "txt_preview_url"):
            self.txt_preview_url.setStyleSheet(
                f"background: {url_bg}; color: {txt_col}; border: 1px solid {btn_border}; "
                f"border-radius: 4px; padding: 1px 6px; font-family: monospace; font-size: 10.5px;"
            )
            self.txt_preview_url.setToolTip(i18n.t("preview_url_tooltip"))
        nav_css = f"QPushButton {{ background: {btn_bg}; border: 1px solid {btn_border}; color: {muted_col}; border-radius: 4px; font-size: 10px; }} QPushButton:hover {{ color: {txt_col}; background: {btn_border}; }}"
        for nb in (self.btn_nav_back, self.btn_nav_forward, self.btn_nav_home):
            nb.setStyleSheet(nav_css)
        if hasattr(self, "preview_stage"):
            self.preview_stage.setStyleSheet(f"background-color: {'#e2e8f0' if is_light else '#0c0c0e'};")
        if hasattr(self, "native_preview"):
            self.native_preview.update_ui_theme(theme_mode)
        if hasattr(self, "console_view"):
            self.console_view.update_ui_theme(theme_mode)
        if hasattr(self, "plan_view"):
            self.plan_view.update_ui_theme(theme_mode)
        if hasattr(self, "timeline_view"):
            self.timeline_view.update_ui_theme(theme_mode)

    def _set_preview_toolbar_mode(self, mode):
        is_web = (mode == "web")
        for w in (
            self.btn_nav_back, self.btn_nav_forward, self.btn_nav_home,
            self.btn_inspect_ai, self.lbl_viewport_size,
            self.btn_desktop, self.btn_tablet, self.btn_mobile, self.btn_ext_browser,
        ):
            w.setVisible(is_web)
        if not is_web:
            self.btn_rotate.hide()
        else:
            self.btn_rotate.setVisible(self.current_device_mode != "desktop")
        if hasattr(self, "txt_preview_url"):
            self.txt_preview_url.setReadOnly(not is_web)

    def _on_native_app_crashed(self, summary):
        if summary and not any(summary[:80] in e for e in self.current_preview_errors):
            proj_dir = self.file_explorer.current_project_dir
            fp, ln = UniversalErrorParser.extract_file_and_line(summary, proj_dir)
            self._on_structured_console_error("error", f"[NATIVE_CRASH] {summary[:400]}", fp, ln)
        if self.current_preview_errors:
            QTimer.singleShot(300, self._broadcast_errors_if_any)

    def _reset_preview_to_root(self):
        """Tarayıcıyı 404'ten kurtarıp projenin kök sayfasına sıfırlar."""
        self._preview_dirty = True
        self.current_loaded_url = ""
        self._do_reload_preview(force_root_navigate=True)

    def _on_preview_loaded(self, ok):
        if ok:
            self.web_engine.page().runJavaScript(INSPECTOR_JS)
            if self.is_inspecting:
                self.web_engine.page().runJavaScript("if (window.__toggleInspector) window.__toggleInspector(true);")
        QTimer.singleShot(700, self._broadcast_errors_if_any)

    def _broadcast_errors_if_any(self):
        if self.current_preview_errors:
            self.preview_errors_detected.emit(list(self.current_preview_errors))

    def _toggle_inspector_mode(self):
        self.is_inspecting = not self.is_inspecting
        if self.is_inspecting:
            self.btn_inspect_ai.setText(f" {i18n.t('preview_inspecting')}")
            self.btn_inspect_ai.setIcon(get_svg_icon("crosshair", color="#ffffff", size=12))
            self.btn_inspect_ai.setStyleSheet("background: #0284c7; color: #fff; font-weight: bold; border-radius: 4px; padding: 2px 8px; font-size: 11px;")
            self.web_engine.page().runJavaScript("if (window.__toggleInspector) window.__toggleInspector(true);")
        else:
            self.btn_inspect_ai.setText(f" {i18n.t('preview_inspect')}")
            self.btn_inspect_ai.setIcon(get_svg_icon("crosshair", color="#38bdf8", size=12))
            self.btn_inspect_ai.setStyleSheet("background: #1e293b; color: #38bdf8; border: 1px solid #0284c7; border-radius: 4px; padding: 2px 8px; font-size: 11px; font-weight: bold;")
            self.web_engine.page().runJavaScript("if (window.__toggleInspector) window.__toggleInspector(false);")

    def _create_device_btn(self, name, tip_key, cb):
        btn = QPushButton()
        btn.setFixedSize(24, 24)
        btn.setIcon(get_svg_icon(name, color="#94a3b8", size=14))
        btn.setToolTip(i18n.t(tip_key))
        btn.setStyleSheet("QPushButton { background: transparent; border: none; border-radius: 4px; } QPushButton:hover { background: #323233; }")
        btn.clicked.connect(cb)
        return btn

    def _set_preview_device(self, device):
        self.current_device_mode = device
        for b, m in ((self.btn_desktop, "desktop"), (self.btn_tablet, "tablet"), (self.btn_mobile, "mobile")):
            if m == device:
                b.setStyleSheet("QPushButton { background: rgba(56, 189, 248, 0.2); border: 1px solid #38bdf8; border-radius: 4px; }")
            else:
                b.setStyleSheet("QPushButton { background: transparent; border: none; border-radius: 4px; } QPushButton:hover { background: #323233; }")

        if device == "desktop":
            self.btn_rotate.hide()
            self.lbl_viewport_size.setText("100%")
            self.preview_stage.layout().setContentsMargins(0, 0, 0, 0)
            self.web_engine.setMinimumSize(0, 0)
            self.web_engine.setMaximumSize(16777215, 16777215)
            self.web_engine.setStyleSheet("background-color: #0c0c0e; border: none;")
        elif device == "tablet":
            self.btn_rotate.show()
            w = 1024 if self.is_landscape else 768
            self.lbl_viewport_size.setText(f"{w}px")
            self.preview_stage.layout().setContentsMargins(12, 8, 12, 8)
            self.web_engine.setMinimumWidth(0)
            self.web_engine.setMaximumWidth(w)
            self.web_engine.setMinimumHeight(0)
            self.web_engine.setMaximumHeight(16777215)
            self.web_engine.setStyleSheet("background-color: #0c0c0e; border: 2px solid #3f3f46; border-radius: 10px;")
        elif device == "mobile":
            self.btn_rotate.show()
            w = 667 if self.is_landscape else 375
            self.lbl_viewport_size.setText(f"{w}px")
            self.preview_stage.layout().setContentsMargins(12, 8, 12, 8)
            self.web_engine.setMinimumWidth(0)
            self.web_engine.setMaximumWidth(w)
            self.web_engine.setMinimumHeight(0)
            self.web_engine.setMaximumHeight(16777215)
            self.web_engine.setStyleSheet("background-color: #0c0c0e; border: 2px solid #3f3f46; border-radius: 14px;")

    def _rotate_preview_device(self):
        self.is_landscape = not self.is_landscape
        self._set_preview_device(self.current_device_mode)

    def _capture_preview_to_chat(self):
        import tempfile, time
        img_path = os.path.join(tempfile.gettempdir(), f"preview_snap_{int(time.time() * 1000)}.png")
        saved = False
        if self.preview_mode == "native" and hasattr(self, "native_preview"):
            saved = self.native_preview.capture_snapshot(img_path)
        else:
            pixmap = self.web_engine.grab()
            if not pixmap.isNull():
                saved = pixmap.save(img_path, "PNG")
        if saved and os.path.exists(img_path):
            main_win = self.window()
            if hasattr(main_win, "chat_panel"):
                main_win.chat_panel._on_image_pasted(img_path)
                main_win.chat_panel.txt_input.setFocus()

    def _open_in_external_browser(self):
        from PyQt6.QtGui import QDesktopServices
        url = self.web_engine.url()
        if url.isValid() and not url.isEmpty():
            QDesktopServices.openUrl(url)

    def _on_console_cleared(self):
        self.total_errors = 0
        self.current_preview_errors = []
        self._static_syntax_issues = []
        self.error_count_changed.emit(0)

    def _on_structured_console_error(self, level, message, file_path="", line=0):
        added = self.console_view.add_log(level, message, line=line, file_path=file_path)
        if added and level in ("error", "warn"):
            self.total_errors += 1
            self.error_count_changed.emit(self.total_errors)
            loc = f"{file_path}:{line} — " if file_path else (f"(Line: {line}) " if line > 0 else "")
            entry = f"{loc}{message}"
            if entry not in self.current_preview_errors:
                self.current_preview_errors.append(entry)
                if len(self.current_preview_errors) > 40:
                    self.current_preview_errors = self.current_preview_errors[-40:]

    def _on_console_message(self, level, message, line):
        if message == "__INSTALL_EMBEDDED_PHP__":
            self._start_embedded_php_download()
            return
        if message.startswith("__INSPECTED_ELEMENT__:"):
            snippet = message.replace("__INSPECTED_ELEMENT__:", "")
            if self.is_inspecting:
                self._toggle_inspector_mode()
            self.inspect_element_selected.emit(snippet)
            return

        proj_dir = self.file_explorer.current_project_dir
        fp, parsed_ln = UniversalErrorParser.extract_file_and_line(message, proj_dir)
        eff_line = line if line > 0 else parsed_ln
        added = self.console_view.add_log(level, message, line=eff_line, file_path=fp)
        if added and level in ("error", "warn"):
            self.total_errors += 1
            self.error_count_changed.emit(self.total_errors)
            loc = f" ({fp}:{eff_line})" if fp else (f" (Line: {eff_line})" if eff_line > 0 else "")
            self.current_preview_errors.append(f"{message}{loc}")

    def _resolve_console_file_path(self, file_path):
        proj_dir = self.file_explorer.current_project_dir
        if file_path:
            if os.path.isabs(file_path) and os.path.isfile(file_path):
                return file_path
            if proj_dir and os.path.isdir(proj_dir):
                cand = os.path.normpath(os.path.join(proj_dir, file_path.lstrip("/")))
                if os.path.isfile(cand):
                    return cand
                base = os.path.basename(file_path)
                found = UniversalErrorParser._find_basename_in_project(os.path.realpath(proj_dir), base)
                if found:
                    return os.path.join(proj_dir, found)
        if self.editor_tabs.current_active_path and os.path.isfile(self.editor_tabs.current_active_path):
            return self.editor_tabs.current_active_path
        if proj_dir and os.path.isdir(proj_dir):
            for f in ("main.py", "app.py", "script.js", "index.html", "App.tsx", "main.cpp", "main.c", "src/main.rs", "main.go"):
                cand = os.path.join(proj_dir, f)
                if os.path.isfile(cand):
                    return cand
        return ""

    def _on_jump_to_console_location(self, file_path, line):
        main_win = self.window()
        if hasattr(main_win, "segmented_tabs"):
            main_win.segmented_tabs.set_current_index(0)
        self.set_active_tab("code")
        target = self._resolve_console_file_path(file_path)
        if target:
            self.editor_tabs.goto_line(target, max(1, line))

    def _on_jump_to_console_line(self, line):
        self._on_jump_to_console_location("", line)

    def run_project_diagnostics(self, project_dir=None, clear_existing=False):
        """Projedeki tüm desteklenen dosyaların statik sentaks denetimini çalıştırır ve Konsol'a yansıtır."""
        proj_dir = project_dir or self.file_explorer.current_project_dir
        if not proj_dir or not os.path.isdir(proj_dir):
            return []
        if clear_existing:
            self.console_view.clear_logs(emit_signal=False)
            self.current_preview_errors = []
            self.total_errors = 0

        issues = ProjectDiagnosticsEngine.audit_entire_project(proj_dir)
        self._static_syntax_issues = list(issues)
        added_cnt = 0
        for iss in issues:
            msg = f"[SYNTAX_ERROR] {iss['file']}: {iss['message']}"
            if self.console_view.add_log(iss["level"], msg, iss["line"], file_path=iss["file"]):
                added_cnt += 1
            entry = f"{iss['file']} (Line {iss['line']}): {iss['message']}"
            if entry not in self.current_preview_errors:
                self.current_preview_errors.append(entry)
        if clear_existing:
            self.total_errors = added_cnt
            self.error_count_changed.emit(self.total_errors)
        elif added_cnt:
            self.total_errors += added_cnt
            self.error_count_changed.emit(self.total_errors)
        return issues

    def start_async_project_diagnostics(self, project_dir=None, clear_existing=False):
        """Proje sentaks denetimini UI iş parçacığını dondurmadan arka planda çalıştırır."""
        proj_dir = project_dir or self.file_explorer.current_project_dir
        if not proj_dir or not os.path.isdir(proj_dir):
            return
        if clear_existing:
            self.console_view.clear_logs(emit_signal=False)
            self.current_preview_errors = []
            self._static_syntax_issues = []
            self.total_errors = 0
            self.error_count_changed.emit(0)

        self._diag_gen += 1
        gen_id = self._diag_gen
        worker = _ProjectDiagnosticsWorker(gen_id, proj_dir, self)
        worker.finished_signal.connect(self._on_async_diagnostics_finished)
        def _release_worker(w=worker):
            try:
                if w in self._diag_workers:
                    self._diag_workers.remove(w)
            except Exception:
                pass
            try:
                w.deleteLater()
            except RuntimeError:
                pass
        worker.finished.connect(_release_worker)
        self._diag_workers.append(worker)
        worker.start()

    def _on_async_diagnostics_finished(self, gen_id, proj_dir, issues):
        if gen_id != self._diag_gen:
            return
        if os.path.abspath(proj_dir) != os.path.abspath(self.file_explorer.current_project_dir or ""):
            return
        self._static_syntax_issues = list(issues)
        added_cnt = 0
        for iss in issues:
            msg = f"[SYNTAX_ERROR] {iss['file']}: {iss['message']}"
            if self.console_view.add_log(iss["level"], msg, iss["line"], file_path=iss["file"]):
                added_cnt += 1
            entry = f"{iss['file']} (Line {iss['line']}): {iss['message']}"
            if entry not in self.current_preview_errors:
                self.current_preview_errors.append(entry)
        if added_cnt:
            self.total_errors += added_cnt
            self.error_count_changed.emit(self.total_errors)

    def _on_editor_file_saved(self, file_path):
        issues = ProjectDiagnosticsEngine.audit_file(file_path)
        self._static_syntax_issues = list(issues)
        added_cnt = 0
        for iss in issues:
            if self.console_view.add_log(
                iss["level"], f"[SYNTAX_ERROR] {iss['file']}: {iss['message']}", iss["line"], file_path=iss["file"]
            ):
                added_cnt += 1
            entry = f"{iss['file']} (Line {iss['line']}): {iss['message']}"
            if entry not in self.current_preview_errors:
                self.current_preview_errors.append(entry)
        if added_cnt:
            self.total_errors += added_cnt
            self.error_count_changed.emit(self.total_errors)

        if file_path.endswith((".html", ".css", ".js", ".jsx", ".tsx", ".ts", ".php", ".py", ".pyw", ".c", ".cpp", ".cc", ".h", ".hpp", ".rs", ".go", ".sh", ".rb")):
            self._preview_dirty = True
            if self.preview_panel.isVisible() or self.is_split_view:
                self.reload_preview()

    def reload_preview(self):
        self._reload_timer.start()

    @staticmethod
    def _has_any_web_sources(project_dir):
        ignored = {".git", "venv", ".venv", "env", "node_modules", "__pycache__", ".snapshots", "dist", "build", "target"}
        for root, dirs, files in os.walk(project_dir):
            dirs[:] = [d for d in dirs if d not in ignored]
            for f in files:
                if f.lower().endswith((".html", ".htm", ".jsx", ".tsx", ".js", ".ts", ".php")):
                    return True
        return False

    def _do_reload_preview(self, force_root_navigate=False):
        if not self.preview_panel.isVisible() and not self.is_split_view:
            self._preview_dirty = True
            return

        self._preview_dirty = False
        proj_dir = self.file_explorer.current_project_dir
        self.console_view.clear_logs(emit_signal=False)
        self.current_preview_errors = []
        self.total_errors = 0
        for iss in list(self._static_syntax_issues):
            if self.console_view.add_log(
                iss["level"], f"[SYNTAX_ERROR] {iss['file']}: {iss['message']}", iss["line"], file_path=iss["file"]
            ):
                self.total_errors += 1
            self.current_preview_errors.append(f"{iss['file']} (Line {iss['line']}): {iss['message']}")
        self.error_count_changed.emit(self.total_errors)
        # Büyük projelerde UI'ı dondurmadan arka planda taze sentaks denetimi başlat
        if proj_dir and os.path.isdir(proj_dir):
            self.start_async_project_diagnostics(proj_dir, clear_existing=False)

        if proj_dir and os.path.exists(proj_dir):
            proj_type = PreviewBundler.detect_project_type(proj_dir)
            has_root_index_html = os.path.isfile(os.path.join(proj_dir, "index.html"))
            native_spec = None if (proj_type in ("php", "react") or has_root_index_html) else detect_native_gui_project(proj_dir)

            if native_spec:
                preview_server.stop_server()
                self.preview_mode = "native"
                self.current_loaded_url = ""
                self._set_preview_toolbar_mode("native")
                self.preview_mode_stack.setCurrentWidget(self.native_preview)
                if hasattr(self, "txt_preview_url"):
                    self.txt_preview_url.setText(f"native://{native_spec.get('entry', '')}")
                self.native_preview.launch_project(proj_dir, native_spec)
                return

            if proj_type == "generic" and not self._has_any_web_sources(proj_dir):
                preview_server.stop_server()
                if self.preview_mode == "native":
                    self.native_preview.stop_preview()
                self.preview_mode = "web"
                self._set_preview_toolbar_mode("web")
                self.preview_mode_stack.setCurrentWidget(self.preview_stage)
                self.preview_stage.show()
                self.web_engine.show()
                if hasattr(self, "txt_preview_url"):
                    self.txt_preview_url.setText("cli://terminal")
                is_en = (i18n.current_lang == "en")
                err_hint = ""
                if self._static_syntax_issues:
                    first_iss = self._static_syntax_issues[0]
                    safe_f = html.escape(str(first_iss.get('file', '')))
                    safe_m = html.escape(str(first_iss.get('message', '')))
                    err_hint = (
                        f"<div style='margin-top:14px;padding:10px 14px;border-radius:8px;background:#450a0a;border:1px solid #dc2626;color:#fca5a5;font-family:monospace;font-size:12px;'>"
                        f"⚠️ {len(self._static_syntax_issues)} {'syntax issue(s) found — check Console & Problems' if is_en else 'sentaks hatası tespit edildi — Konsol & Sorunlar sekmesini kontrol edin'}<br>"
                        f"{safe_f}:{first_iss['line']} — {safe_m}"
                        f"</div>"
                    )
                title = "Terminal / CLI Project" if is_en else "Terminal / CLI Projesi"
                desc = (
                    "This project does not have a web HTML or detected desktop GUI entry point. Click ▶ Run in the top bar to run it in the Terminal (all errors are automatically captured in Console & Problems)."
                    if is_en else
                    "Bu projede web (HTML) veya desteklenen bir masaüstü GUI giriş noktası bulunamadı. Çalıştırmak için üst çubuktaki ▶ Çalıştır düğmesini kullanın (tüm terminal hataları otomatik olarak Konsol & Sorunlar sekmesine düşer)."
                )
                self.web_engine.setHtml(
                    f"<html><body style='background:#0c0c0e;color:#e2e8f0;font-family:sans-serif;display:flex;align-items:center;justify-content:center;height:100vh;margin:0;'>"
                    f"<div style='max-width:480px;text-align:center;padding:24px;border:1px solid #27272a;border-radius:12px;background:#141418;'>"
                    f"<h3 style='margin:0 0 8px 0;color:#38bdf8;'>⚡ {title}</h3>"
                    f"<p style='margin:0;color:#94a3b8;font-size:13px;line-height:1.5;'>{desc}</p>"
                    f"{err_hint}</div></body></html>"
                )
                return

            if self.preview_mode == "native":
                self.native_preview.stop_preview()
            self.preview_mode = "web"
            self._set_preview_toolbar_mode("web")
            self.preview_mode_stack.setCurrentWidget(self.preview_stage)
            self.preview_stage.show()
            self.web_engine.show()

            project_changed = (os.path.abspath(proj_dir) != self._last_preview_proj_dir)
            self._last_preview_proj_dir = os.path.abspath(proj_dir)
            target_url = ""

            if proj_type == "php":
                server_url = preview_server.start_server(proj_dir, mode="php")
                if preview_server.current_mode != "php":
                    is_en = (i18n.current_lang == "en")
                    title = "Embedded PHP 8.3 Runtime Required" if is_en else "Gömülü PHP 8.3 Çalışma Zamanı Gerekli"
                    desc = (
                        "This is a PHP project, and no PHP runtime was found yet. Click the button below to automatically download the zero-dependency embedded PHP 8.3 binary (with built-in SQLite3, PDO_SQLite, mbstring, xml, curl, gd, zip) — no system packages or sudo required!"
                        if is_en else
                        "Bu bir PHP projesi ve henüz aktif bir PHP çalışma zamanı bulunamadı. Aşağıdaki düğmeye tıklayarak sıfır bağımlılıklı gömülü PHP 8.3 sürümünü (SQLite3, PDO_SQLite, mbstring, xml, curl, gd, zip dahil) tek tıkla indirebilir ve projeyi hemen çalıştırabilirsiniz — sistem paketi veya sudo gerekmez!"
                    )
                    btn_label = (
                        "⬇️ Download & Start Embedded PHP 8.3 (SQLite Included)"
                        if is_en else
                        "⬇️ Gömülü PHP 8.3 (SQLite Dahil) İndir & Başlat"
                    )
                    hint = (
                        "Or install system PHP manually and click Reload (↻):"
                        if is_en else
                        "İsterseniz alternatif olarak sistem paketinden de kurup Yenile (↻) düğmesine basabilirsiniz:"
                    )
                    if hasattr(self, "txt_preview_url"):
                        self.txt_preview_url.setText("php://embedded-setup")
                    self._on_structured_console_error(
                        "warn",
                        "[RUNTIME_ERROR] Embedded/system PHP binary is not installed yet. Click 'Download & Start Embedded PHP 8.3' in Preview."
                        if is_en else
                        "[RUNTIME_ERROR] Gömülü veya sistem PHP çalışma zamanı henüz yok. Önizleme ekranındaki 'Gömülü PHP 8.3 İndir & Başlat' düğmesini kullanabilirsiniz.",
                        "",
                        0,
                    )
                    self.web_engine.setHtml(
                        f"<html><body style='background:#0c0c0e;color:#e2e8f0;font-family:sans-serif;display:flex;align-items:center;justify-content:center;height:100vh;margin:0;'>"
                        f"<div style='max-width:580px;padding:26px;border:1px solid #3f3f46;border-top:3px solid #10b981;border-radius:12px;background:#141418;'>"
                        f"<h3 style='margin:0 0 10px 0;color:#34d399;'>🐘 {title}</h3>"
                        f"<p style='margin:0 0 16px 0;color:#cbd5e1;font-size:13px;line-height:1.55;'>{desc}</p>"
                        f"<button onclick=\"this.disabled=true;this.style.opacity='0.6';console.log('__INSTALL_EMBEDDED_PHP__')\" "
                        f"style='width:100%;padding:12px 18px;margin-bottom:18px;border:none;border-radius:8px;background:#10b981;color:#ffffff;font-weight:700;font-size:13.5px;cursor:pointer;'>"
                        f"{btn_label}</button>"
                        f"<p style='margin:0 0 8px 0;color:#94a3b8;font-size:12px;'>{hint}</p>"
                        f"<pre style='background:#09090b;border:1px solid #27272a;border-radius:8px;padding:12px;color:#4ade80;font-size:11.5px;overflow-x:auto;margin:0;'>"
                        f"# Debian / Ubuntu / Linux Mint:\n"
                        f"sudo apt update && sudo apt install -y php-cli php-sqlite3 php-mbstring php-xml php-curl php-gd php-zip\n\n"
                        f"# Fedora / RHEL:\n"
                        f"sudo dnf install -y php-cli php-mbstring php-xml php-gd php-pdo\n\n"
                        f"# Arch / Manjaro:\n"
                        f"sudo pacman -S php php-sqlite php-gd</pre>"
                        f"</div></body></html>"
                    )
                    return
                target_url = f"{server_url}/"
            elif proj_type == "vanilla":
                entry_rel = PreviewBundler.find_vanilla_entry_html(proj_dir)
                entry_abs = os.path.join(proj_dir, entry_rel)
                if os.path.isfile(entry_abs) and os.path.getsize(entry_abs) == 0:
                    # AI dosyayı henüz 0 byte olarak yeni oluşturdu; içerik diske yazıldığında tazelenecek
                    self._preview_dirty = True
                    return
                server_url = preview_server.start_server(proj_dir, mode="static")
                target_url = f"{server_url}/{entry_rel.lstrip('/')}"
            else:
                bundle_html = PreviewBundler.bundle_workspace(proj_dir)
                preview_server.set_dynamic_html(bundle_html)
                server_url = preview_server.start_server(proj_dir, mode="static")
                target_url = f"{server_url}/__preview__.html"

            # 404 & önbellek tuzağını çözen kontrol: proje değiştiyse veya URL farklıysa doğrudan yükle
            browser_actual_url = self.web_engine.url().toString().rstrip('/')
            clean_target = target_url.rstrip('/')

            if force_root_navigate or project_changed or browser_actual_url != clean_target:
                self.current_loaded_url = target_url
                self.web_engine.load(QUrl(target_url))
            else:
                # Önbelleği atlayarak taze yükle (0-byte veya eski sürümün takılı kalmasını önler)
                self.web_engine.triggerPageAction(QWebEnginePage.WebAction.ReloadAndBypassCache)
            self.web_engine.update()
        else:
            self.native_preview.stop_preview()
            self.preview_mode = "web"
            self._set_preview_toolbar_mode("web")
            self.preview_mode_stack.setCurrentWidget(self.preview_stage)
            self.web_engine.setHtml(f"<h3 style='color:#888;text-align:center;margin-top:20%'>{i18n.t('preview_no_project')}</h3>")

    def _on_file_opened(self, file_path):
        self.editor_tabs.open_file(file_path)
        self.set_active_tab("code")
        main_win = self.window()
        if hasattr(main_win, "segmented_tabs"):
            main_win.segmented_tabs.set_current_index(0)

    def _on_project_opened(self, project_path):
        self._preview_dirty = True
        self.current_loaded_url = ""
        self._last_preview_proj_dir = ""
        self._static_syntax_issues = []
        self.terminal_dock.set_project_dir(project_path)
        self.terminal_dock.send_command(f"cd {shlex.quote(project_path)} && clear\n")
        self.plan_view.set_project_dir(project_path)
        self.timeline_view.set_project_dir(project_path)
        self.editor_tabs.update_git_branch(project_path)
        self.start_async_project_diagnostics(project_path, clear_existing=True)
        if self.preview_panel.isVisible() or self.is_split_view:
            self.reload_preview()

    def _on_project_closed(self):
        self.terminal_dock.set_project_dir("")
        self.terminal_dock.send_command('cd ~ && clear\n')
        self.editor_tabs.close_all_tabs()
        self.editor_tabs.update_git_branch("")
        self.plan_view.set_project_dir("")
        self.timeline_view.set_project_dir("")
        self.console_view.clear_logs(emit_signal=False)
        self.current_preview_errors = []
        self._static_syntax_issues = []
        self.total_errors = 0
        self.error_count_changed.emit(0)
        self._preview_dirty = True
        self.current_loaded_url = ""
        self._last_preview_proj_dir = ""
        self.native_preview.stop_preview()
        preview_server.stop_server()
        self.web_engine.setHtml(f"<h3 style='color:#888;text-align:center;margin-top:20%'>{i18n.t('preview_no_project')}</h3>")

    def _on_project_restored(self):
        self._preview_dirty = True
        self.file_explorer.refresh_tree()
        self.reload_preview()
        self.plan_view.reload_plan()
        self.editor_tabs.reload_all_open_tabs_from_disk()

    def set_active_tab(self, tab_name):
        self.is_split_view = False
        if tab_name == "code":
            self.views_stack.setCurrentIndex(0)
            self.preview_panel.hide()
            self.center_widget.show()
        elif tab_name == "preview":
            self.views_stack.setCurrentIndex(0)
            self.center_widget.hide()
            self.preview_panel.show()
            if self._preview_dirty or not self.current_loaded_url:
                self.reload_preview()
        elif tab_name == "console":
            self.views_stack.setCurrentWidget(self.console_view)
        elif tab_name == "plan":
            self.views_stack.setCurrentWidget(self.plan_view)
            self.plan_view.reload_plan()
        elif tab_name == "timeline":
            self.views_stack.setCurrentWidget(self.timeline_view)
            self.timeline_view.reload_snapshots()

    def toggle_split_view(self):
        self.is_split_view = not self.is_split_view
        self.views_stack.setCurrentIndex(0)
        main_win = self.window()
        if hasattr(main_win, "segmented_tabs"):
            main_win.segmented_tabs.set_current_index(0)

        if self.is_split_view:
            self.center_widget.show()
            self.preview_panel.show()

            saved_ed_w = settings.get("split_editor_width", 0)
            saved_prev_w = settings.get("split_preview_width", 0)
            total_w = self.code_preview_splitter.width()
            if saved_ed_w > 50 and saved_prev_w > 50 and (saved_ed_w + saved_prev_w) > 100:
                ratio = saved_ed_w / (saved_ed_w + saved_prev_w)
                w_ed = int(total_w * ratio)
                w_prev = total_w - w_ed
            else:
                w_ed = total_w // 2 if total_w > 100 else 500
                w_prev = total_w - w_ed if total_w > 100 else 500

            self.code_preview_splitter.setSizes([w_ed, w_prev])
            if self._preview_dirty or not self.current_loaded_url:
                self.reload_preview()
        else:
            self.preview_panel.hide()
            self.center_widget.show()

    def _start_embedded_php_download(self):
        if self._php_dl_worker is not None and self._php_dl_worker.isRunning():
            return
        is_en = (i18n.current_lang == "en")
        title = "Downloading Embedded PHP 8.3..." if is_en else "Gömülü PHP 8.3 İndiriliyor..."
        desc = (
            "Fetching static zero-dependency PHP 8.3 (with SQLite3, PDO_SQLite, mbstring, xml, curl, gd, zip). Preview will start automatically once ready."
            if is_en else
            "Sıfır bağımlılıklı statik PHP 8.3 indiriliyor (SQLite3, PDO_SQLite, mbstring, xml, curl, gd, zip dahil). Hazır olduğunda önizleme otomatik başlatılacak."
        )
        self.web_engine.setHtml(
            f"<html><body style='background:#0c0c0e;color:#e2e8f0;font-family:sans-serif;display:flex;align-items:center;justify-content:center;height:100vh;margin:0;'>"
            f"<div style='max-width:480px;text-align:center;padding:26px;border:1px solid #27272a;border-top:3px solid #38bdf8;border-radius:12px;background:#141418;'>"
            f"<h3 style='margin:0 0 10px 0;color:#38bdf8;'>⏳ {title}</h3>"
            f"<p style='margin:0;color:#94a3b8;font-size:13px;line-height:1.55;'>{desc}</p>"
            f"</div></body></html>"
        )
        self._php_dl_worker = _EmbeddedPhpDownloadWorker(self)
        self._php_dl_worker.finished_signal.connect(self._on_embedded_php_download_finished)
        self._php_dl_worker.start()

    def _on_embedded_php_download_finished(self, ok, info):
        if ok:
            self._preview_dirty = True
            self.current_loaded_url = ""
            self._do_reload_preview(force_root_navigate=True)
            return
        is_en = (i18n.current_lang == "en")
        title = "Embedded PHP Download Failed" if is_en else "Gömülü PHP İndirme Hatası"
        retry_lbl = "🔄 Retry Download" if is_en else "🔄 Tekrar Dene"
        safe_err = html.escape(str(info or ""))
        self.web_engine.setHtml(
            f"<html><body style='background:#0c0c0e;color:#e2e8f0;font-family:sans-serif;display:flex;align-items:center;justify-content:center;height:100vh;margin:0;'>"
            f"<div style='max-width:520px;padding:24px;border:1px solid #7f1d1d;border-top:3px solid #ef4444;border-radius:12px;background:#141418;'>"
            f"<h3 style='margin:0 0 10px 0;color:#f87171;'>⚠️ {title}</h3>"
            f"<pre style='background:#09090b;border:1px solid #27272a;border-radius:8px;padding:10px;color:#fca5a5;font-size:12px;white-space:pre-wrap;margin:0 0 14px 0;'>{safe_err}</pre>"
            f"<button onclick=\"console.log('__INSTALL_EMBEDDED_PHP__')\" "
            f"style='padding:9px 16px;border:none;border-radius:6px;background:#2563eb;color:#ffffff;font-weight:700;font-size:12.5px;cursor:pointer;'>{retry_lbl}</button>"
            f"</div></body></html>"
        )

    def cleanup_workers(self):
        self._diag_gen += 1
        workers = [self._php_dl_worker] + list(self._diag_workers)
        for worker in workers:
            try:
                if worker is not None and worker.isRunning():
                    worker.quit()
                    if not worker.wait(1500):
                        worker.terminate()
                        worker.wait(500)
            except RuntimeError:
                pass
        self._diag_workers.clear()

    def toggle_terminal(self):
        self.is_terminal_open = not self.is_terminal_open
        if self.is_terminal_open and (self.views_stack.currentIndex() != 0 or not self.center_widget.isVisible()):
            self.set_active_tab("code")
            main_win = self.window()
            if hasattr(main_win, "segmented_tabs"):
                main_win.segmented_tabs.set_current_index(0)
        self.terminal_dock.setVisible(self.is_terminal_open)
