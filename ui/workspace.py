import os
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QSplitter, QLabel, QPushButton, QStackedWidget
)
from PyQt6.QtCore import Qt, QUrl, pyqtSignal, QTimer
from PyQt6.QtGui import QColor
from PyQt6.QtWebEngineWidgets import QWebEngineView
from PyQt6.QtWebEngineCore import QWebEnginePage, QWebEngineSettings

from widgets.code_editor import EditorTabContainer
from widgets.terminal_dock import NativeTerminalDock
from widgets.file_explorer import FileExplorerWidget
from widgets.console_view import ConsoleViewWidget
from widgets.plan_view import PlanViewWidget
from widgets.timeline_view import TimelineViewWidget
from core.bundler import PreviewBundler
from core.preview_server import preview_server
from core.settings_manager import settings
from core.i18n import i18n
from core.diagnostics import ProjectDiagnosticsEngine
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
        self._preview_dirty = True
        self.is_split_view = False
        self.is_terminal_open = True
        self.current_loaded_url = ""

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
        self.editor_terminal_splitter.addWidget(self.editor_tabs)

        self.terminal_dock = NativeTerminalDock()
        self.terminal_dock.close_requested.connect(self.toggle_terminal)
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
        self.console_view.jump_to_line_requested.connect(self._on_jump_to_console_line)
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
            self.plan_view.set_project_dir(self.file_explorer.current_project_dir)
            self.timeline_view.set_project_dir(self.file_explorer.current_project_dir)

        QTimer.singleShot(100, self._warmup_web_engine)

    def _warmup_web_engine(self):
        try:
            self.web_engine.setHtml("<html><body style='background:#0c0c0e;'></body></html>", QUrl("http://127.0.0.1/"))
        except Exception:
            pass

    def retranslate_ui(self):
        self.lbl_preview_title.setText(i18n.t("preview_title"))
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

        we_settings = self.web_engine.settings()
        we_settings.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, True)
        we_settings.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessFileUrls, True)
        we_settings.setAttribute(QWebEngineSettings.WebAttribute.JavascriptEnabled, True)
        we_settings.setAttribute(QWebEngineSettings.WebAttribute.LocalStorageEnabled, True)
        we_settings.setAttribute(QWebEngineSettings.WebAttribute.WebGLEnabled, True)
        we_settings.setAttribute(QWebEngineSettings.WebAttribute.Accelerated2dCanvasEnabled, True)
        we_settings.setAttribute(QWebEngineSettings.WebAttribute.AllowRunningInsecureContent, True)

        stage_layout.addWidget(self.web_engine)
        p_layout.addWidget(self.preview_stage, 1)
        return panel

    def _reset_preview_to_root(self):
        """Tarayıcıyı 404'ten kurtarıp projenin kök sayfasına sıfırlar."""
        self._preview_dirty = True
        self.current_loaded_url = ""
        self._do_reload_preview(force_root_navigate=True)

    def _on_preview_loaded(self, ok):
        if ok:
            self.web_engine.page().runJavaScript(INSPECTOR_JS)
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
            self.web_engine.page().runJavaScript("window.__toggleInspector(true);")
        else:
            self.btn_inspect_ai.setText(f" {i18n.t('preview_inspect')}")
            self.btn_inspect_ai.setIcon(get_svg_icon("crosshair", color="#38bdf8", size=12))
            self.btn_inspect_ai.setStyleSheet("background: #1e293b; color: #38bdf8; border: 1px solid #0284c7; border-radius: 4px; padding: 2px 8px; font-size: 11px; font-weight: bold;")
            self.web_engine.page().runJavaScript("window.__toggleInspector(false);")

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
            self.web_engine.setMinimumWidth(w)
            self.web_engine.setMaximumWidth(w)
            self.web_engine.setMinimumHeight(0)
            self.web_engine.setMaximumHeight(16777215)
            self.web_engine.setStyleSheet("background-color: #0c0c0e; border: 2px solid #3f3f46; border-radius: 10px;")
        elif device == "mobile":
            self.btn_rotate.show()
            w = 667 if self.is_landscape else 375
            self.lbl_viewport_size.setText(f"{w}px")
            self.preview_stage.layout().setContentsMargins(12, 8, 12, 8)
            self.web_engine.setMinimumWidth(w)
            self.web_engine.setMaximumWidth(w)
            self.web_engine.setMinimumHeight(0)
            self.web_engine.setMaximumHeight(16777215)
            self.web_engine.setStyleSheet("background-color: #0c0c0e; border: 2px solid #3f3f46; border-radius: 14px;")

    def _rotate_preview_device(self):
        self.is_landscape = not self.is_landscape
        self._set_preview_device(self.current_device_mode)

    def _capture_preview_to_chat(self):
        import tempfile, time
        pixmap = self.web_engine.grab()
        if not pixmap.isNull():
            img_path = os.path.join(tempfile.gettempdir(), f"preview_snap_{int(time.time())}.png")
            pixmap.save(img_path, "PNG")
            main_win = self.window()
            if hasattr(main_win, "chat_panel"):
                main_win.chat_panel._on_image_pasted(img_path)
                main_win.chat_panel.txt_input.setFocus()

    def _open_in_external_browser(self):
        from PyQt6.QtGui import QDesktopServices
        url = self.web_engine.url()
        if url.isValid() and not url.isEmpty():
            QDesktopServices.openUrl(url)

    def _on_console_message(self, level, message, line):
        if message.startswith("__INSPECTED_ELEMENT__:"):
            snippet = message.replace("__INSPECTED_ELEMENT__:", "")
            self._toggle_inspector_mode()
            self.inspect_element_selected.emit(snippet)
            return

        self.console_view.add_log(level, message, line)
        if level in ("error", "warn"):
            self.total_errors += 1
            self.error_count_changed.emit(self.total_errors)
            self.current_preview_errors.append(f"{message} (Satır: {line})")

    def _on_jump_to_console_line(self, line):
        main_win = self.window()
        if hasattr(main_win, "segmented_tabs"):
            main_win.segmented_tabs.set_current_index(0)
        self.set_active_tab("code")

        active_f = self.editor_tabs.current_active_path
        if not active_f:
            proj_dir = self.file_explorer.current_project_dir
            for f in ["script.js", "index.html", "App.tsx", "main.py"]:
                cand = os.path.join(proj_dir, f)
                if os.path.exists(cand):
                    active_f = cand
                    break
        self.editor_tabs.goto_line(active_f, line)

    def _on_editor_file_saved(self, file_path):
        issues = ProjectDiagnosticsEngine.audit_file(file_path)
        for iss in issues:
            self.console_view.add_log(iss["level"], f"[SYNTAX_ERROR] {iss['file']}: {iss['message']}", iss["line"])
            self.current_preview_errors.append(f"{iss['file']} (Satır {iss['line']}): {iss['message']}")

        if file_path.endswith((".html", ".css", ".js", ".jsx", ".tsx", ".ts", ".php")):
            self._preview_dirty = True
            if self.preview_panel.isVisible() or self.is_split_view:
                self.reload_preview()

    def reload_preview(self):
        self._reload_timer.start()

    def _do_reload_preview(self, force_root_navigate=False):
        if not self.preview_panel.isVisible() and not self.is_split_view:
            self._preview_dirty = True
            return

        self._preview_dirty = False
        self.console_view.clear_logs()
        self.current_preview_errors = []
        self.total_errors = 0
        self.error_count_changed.emit(0)

        proj_dir = self.file_explorer.current_project_dir
        if proj_dir and os.path.exists(proj_dir):
            proj_type = PreviewBundler.detect_project_type(proj_dir)
            target_url = ""

            if proj_type == "php":
                server_url = preview_server.start_server(proj_dir, mode="php")
                target_url = f"{server_url}/"
            elif proj_type == "vanilla":
                server_url = preview_server.start_server(proj_dir, mode="static")
                target_url = f"{server_url}/index.html"
            else:
                bundle_html = PreviewBundler.bundle_workspace(proj_dir)
                preview_server.set_dynamic_html(bundle_html)
                server_url = preview_server.start_server(proj_dir, mode="static")
                target_url = f"{server_url}/__preview__.html"

            # 404 TUZAĞINI ÇÖZEN KONTROL: Tarayıcının gerçek anlık URL'sini kontrol et!
            browser_actual_url = self.web_engine.url().toString().rstrip('/')
            clean_target = target_url.rstrip('/')

            # Eğer zorla anasayfa istendiyse veya tarayıcı başka/bozuk URL'deyse doğrudan köke git
            if force_root_navigate or browser_actual_url != clean_target:
                self.current_loaded_url = target_url
                self.web_engine.load(QUrl(target_url))
            else:
                # Gerçekten kökteyse arayüzü titretmeden tazele
                self.web_engine.page().runJavaScript("window.location.reload();")
        else:
            self.web_engine.setHtml(f"<h3 style='color:#888;text-align:center;margin-top:20%'>{i18n.t('preview_no_project')}</h3>")

    def _on_file_opened(self, file_path):
        self.editor_tabs.open_file(file_path)
        self.set_active_tab("code")
        main_win = self.window()
        if hasattr(main_win, "segmented_tabs"):
            main_win.segmented_tabs.set_current_index(0)

    def _on_project_opened(self, project_path):
        self._preview_dirty = True
        self.terminal_dock.send_command(f'cd "{project_path}" && clear\n')
        self.plan_view.set_project_dir(project_path)
        self.timeline_view.set_project_dir(project_path)
        if self.preview_panel.isVisible() or self.is_split_view:
            self.reload_preview()

    def _on_project_closed(self):
        self.terminal_dock.send_command('cd ~ && clear\n')
        self.editor_tabs.close_all_tabs()
        self.console_view.clear_logs()
        self.current_preview_errors = []
        self._preview_dirty = True
        self.current_loaded_url = ""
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

    def toggle_terminal(self):
        self.is_terminal_open = not self.is_terminal_open
        self.terminal_dock.setVisible(self.is_terminal_open)
