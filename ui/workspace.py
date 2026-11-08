import os
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QSplitter, QLabel, QPushButton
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

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.workspace_splitter = QSplitter(Qt.Orientation.Horizontal)
        self.workspace_splitter.setChildrenCollapsible(False)
        layout.addWidget(self.workspace_splitter, 1)

        # 1. Dosya Gezgini
        self.file_explorer = FileExplorerWidget()
        self.file_explorer.file_opened.connect(self._on_file_opened)
        self.file_explorer.project_opened_signal.connect(self._on_project_opened)
        self.file_explorer.project_closed_signal.connect(self._on_project_closed)
        self.workspace_splitter.addWidget(self.file_explorer)

        # 2. Orta Alan (Editör + Terminal)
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
        self.workspace_splitter.addWidget(self.center_widget)

        # 3. Canlı Önizleme Paneli
        self.preview_panel = self._create_preview_panel()
        self.workspace_splitter.addWidget(self.preview_panel)

        # 4. Diğer Görünümler
        self.console_view = ConsoleViewWidget()
        self.console_view.fix_error_requested.connect(self.fix_error_requested.emit)
        self.console_view.jump_to_line_requested.connect(self._on_jump_to_console_line)
        self.workspace_splitter.addWidget(self.console_view)

        self.plan_view = PlanViewWidget()
        self.plan_view.generate_plan_requested.connect(self.generate_plan_signal.emit)
        self.workspace_splitter.addWidget(self.plan_view)

        self.timeline_view = TimelineViewWidget()
        self.timeline_view.project_restored_signal.connect(self._on_project_restored)
        self.workspace_splitter.addWidget(self.timeline_view)

        self.is_split_view = False
        self.is_terminal_open = True
        
        self.preview_panel.hide()
        self.console_view.hide()
        self.plan_view.hide()
        self.timeline_view.hide()

        self.workspace_splitter.splitterMoved.connect(self._on_workspace_splitter_moved)

        fe_w = self._get_fe_width()
        self.workspace_splitter.setSizes([fe_w, 1000, 0, 0, 0, 0])

    def _get_workspace_width(self):
        w = self.workspace_splitter.width()
        if w > 300:
            return w
        saved_main = settings.get("splitter_main_sizes", [360, 1290])
        if len(saved_main) > 1 and saved_main[1] > 300:
            return saved_main[1]
        return 1200

    def _get_fe_width(self):
        sizes = self.workspace_splitter.sizes()
        if len(sizes) > 0 and sizes[0] >= 60:
            return sizes[0]
        return settings.get("file_explorer_width", 160)

    def _on_workspace_splitter_moved(self, pos, index):
        sizes = self.workspace_splitter.sizes()
        if len(sizes) > 0 and sizes[0] >= 60:
            settings.set("file_explorer_width", sizes[0])
        if self.is_split_view and len(sizes) > 2 and sizes[1] > 50 and sizes[2] > 50:
            settings.set("split_editor_width", sizes[1])
            settings.set("split_preview_width", sizes[2])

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
        pt_layout.setSpacing(6)

        lbl = QLabel("🖥️ Canlı Önizleme")
        lbl.setStyleSheet("color: #aaa; font-size: 11px; font-weight: bold;")
        pt_layout.addWidget(lbl)
        pt_layout.addStretch()

        self.btn_inspect_ai = QPushButton("🎯 İncele (AI)")
        self.btn_inspect_ai.setStyleSheet("""
            QPushButton { background: #1e293b; color: #38bdf8; border: 1px solid #0284c7; border-radius: 4px; padding: 2px 8px; font-size: 11px; font-weight: bold; }
            QPushButton:hover { background: #0369a1; color: #fff; }
        """)
        self.btn_inspect_ai.clicked.connect(self._toggle_inspector_mode)
        pt_layout.addWidget(self.btn_inspect_ai)

        self.btn_desktop = self._create_device_btn("desktop", "Masaüstü (%100)", lambda: self._set_preview_device("desktop"))
        self.btn_tablet = self._create_device_btn("tablet", "Tablet (768px)", lambda: self._set_preview_device("tablet"))
        self.btn_mobile = self._create_device_btn("mobile", "Mobil (375px)", lambda: self._set_preview_device("mobile"))

        pt_layout.addWidget(self.btn_desktop)
        pt_layout.addWidget(self.btn_tablet)
        pt_layout.addWidget(self.btn_mobile)

        btn_reload = QPushButton("🔄")
        btn_reload.setToolTip("Yeniden Yükle")
        btn_reload.setStyleSheet("background: transparent; color: #aaa; border: none; font-size: 13px;")
        btn_reload.clicked.connect(self.reload_preview)
        pt_layout.addWidget(btn_reload)

        p_layout.addWidget(p_toolbar)

        self.web_engine = QWebEngineView()
        self.web_engine.setMinimumWidth(0)
        self.web_engine.setStyleSheet("background-color: #0c0c0e;")
        self.custom_page = ConsoleWebEnginePage(self.web_engine)
        self.custom_page.console_message_signal.connect(self._on_console_message)
        self.custom_page.setBackgroundColor(QColor("#0c0c0e"))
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

        p_layout.addWidget(self.web_engine, 1)
        return panel

    def _on_preview_loaded(self, ok):
        if ok:
            self.web_engine.page().runJavaScript(INSPECTOR_JS)
        QTimer.singleShot(600, self._broadcast_errors_if_any)

    def _broadcast_errors_if_any(self):
        if self.current_preview_errors:
            self.preview_errors_detected.emit(list(self.current_preview_errors))

    def _toggle_inspector_mode(self):
        self.is_inspecting = not self.is_inspecting
        if self.is_inspecting:
            self.btn_inspect_ai.setText("🔍 Öğe Seçin...")
            self.btn_inspect_ai.setStyleSheet("background: #0284c7; color: #fff; font-weight: bold; border-radius: 4px; padding: 2px 8px; font-size: 11px;")
            self.web_engine.page().runJavaScript("window.__toggleInspector(true);")
        else:
            self.btn_inspect_ai.setText("🎯 İncele (AI)")
            self.btn_inspect_ai.setStyleSheet("background: #1e293b; color: #38bdf8; border: 1px solid #0284c7; border-radius: 4px; padding: 2px 8px; font-size: 11px; font-weight: bold;")
            self.web_engine.page().runJavaScript("window.__toggleInspector(false);")

    def _create_device_btn(self, name, tip, cb):
        btn = QPushButton()
        btn.setFixedSize(24, 24)
        btn.setIcon(get_svg_icon("preview" if name=="desktop" else ("split" if name=="tablet" else "sidebar"), color="#94a3b8", size=14))
        btn.setToolTip(tip)
        btn.setStyleSheet("QPushButton { background: transparent; border: none; border-radius: 4px; } QPushButton:hover { background: #323233; }")
        btn.clicked.connect(cb)
        return btn

    def _set_preview_device(self, device):
        if device == "mobile":
            self.web_engine.setFixedSize(375, 667)
        elif device == "tablet":
            self.web_engine.setFixedSize(768, 800)
        else:
            self.web_engine.setMinimumSize(0, 0)
            self.web_engine.setMaximumSize(16777215, 16777215)

    def _on_console_message(self, level, message, line):
        if message.startswith("__INSPECTED_ELEMENT__:"):
            snippet = message.replace("__INSPECTED_ELEMENT__:", "")
            self._toggle_inspector_mode()
            self.inspect_element_selected.emit(snippet)
            return

        self.console_view.add_log(level, message, line)
        if level == "error":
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
        if file_path.endswith((".html", ".css", ".js", ".jsx", ".tsx", ".ts", ".php")):
            self._preview_dirty = True
            if self.isVisible() and (self.preview_panel.isVisible() or self.is_split_view):
                self.reload_preview()

    def reload_preview(self):
        self._preview_dirty = False
        self.console_view.clear_logs()
        self.current_preview_errors = []
        self.total_errors = 0
        self.error_count_changed.emit(0)

        proj_dir = self.file_explorer.current_project_dir
        if proj_dir and os.path.exists(proj_dir):
            proj_type = PreviewBundler.detect_project_type(proj_dir)
            if proj_type == "php":
                server_url = preview_server.start_server(proj_dir, mode="php")
                self.web_engine.load(QUrl(f"{server_url}/"))
            elif proj_type == "vanilla":
                server_url = preview_server.start_server(proj_dir, mode="static")
                self.web_engine.load(QUrl(f"{server_url}/index.html"))
            else:
                bundle_html = PreviewBundler.bundle_workspace(proj_dir)
                preview_server.set_dynamic_html(bundle_html)
                server_url = preview_server.start_server(proj_dir, mode="static")
                self.web_engine.load(QUrl(f"{server_url}/__preview__.html"))
        else:
            self.web_engine.setHtml("<h3 style='color:#888;text-align:center;margin-top:20%'>Proje klasörü açık değil.</h3>")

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
        preview_server.stop_server()
        self.web_engine.setHtml("<h3 style='color:#888;text-align:center;margin-top:20%'>Proje kapatıldı.</h3>")

    def _on_project_restored(self):
        self._preview_dirty = True
        self.file_explorer.refresh_tree()
        self.reload_preview()
        self.plan_view.reload_plan()

    def set_active_tab(self, tab_name):
        self.setUpdatesEnabled(False)
        try:
            self.is_split_view = False
            self.center_widget.hide()
            self.preview_panel.hide()
            self.console_view.hide()
            self.plan_view.hide()
            self.timeline_view.hide()

            total_w = self._get_workspace_width()
            fe_w = self._get_fe_width()
            content_w = max(200, total_w - fe_w)

            if tab_name == "code":
                self.center_widget.show()
                self.workspace_splitter.setSizes([fe_w, content_w, 0, 0, 0, 0])
            elif tab_name == "preview":
                self.preview_panel.show()
                self.workspace_splitter.setSizes([fe_w, 0, content_w, 0, 0, 0])
                if self._preview_dirty:
                    self.reload_preview()
            elif tab_name == "console":
                self.console_view.show()
                self.workspace_splitter.setSizes([fe_w, 0, 0, content_w, 0, 0])
            elif tab_name == "plan":
                self.plan_view.show()
                self.plan_view.reload_plan()
                self.workspace_splitter.setSizes([fe_w, 0, 0, 0, content_w, 0])
            elif tab_name == "timeline":
                self.timeline_view.show()
                self.timeline_view.reload_snapshots()
                self.workspace_splitter.setSizes([fe_w, 0, 0, 0, 0, content_w])
        finally:
            self.setUpdatesEnabled(True)

    def toggle_split_view(self):
        self.setUpdatesEnabled(False)
        try:
            self.is_split_view = not self.is_split_view
            total_w = self._get_workspace_width()
            fe_w = self._get_fe_width()
            content_w = max(200, total_w - fe_w)

            if self.is_split_view:
                self.console_view.hide()
                self.plan_view.hide()
                self.timeline_view.hide()
                self.center_widget.show()
                self.preview_panel.show()

                saved_ed_w = settings.get("split_editor_width", 0)
                saved_prev_w = settings.get("split_preview_width", 0)
                if saved_ed_w > 50 and saved_prev_w > 50 and (saved_ed_w + saved_prev_w) > 100:
                    ratio = saved_ed_w / (saved_ed_w + saved_prev_w)
                    w_ed = int(content_w * ratio)
                    w_prev = content_w - w_ed
                else:
                    w_ed = content_w // 2
                    w_prev = content_w - w_ed

                self.workspace_splitter.setSizes([fe_w, w_ed, w_prev, 0, 0, 0])
                if self._preview_dirty:
                    self.reload_preview()
            else:
                self.preview_panel.hide()
                self.center_widget.show()
                self.workspace_splitter.setSizes([fe_w, content_w, 0, 0, 0, 0])
        finally:
            self.setUpdatesEnabled(True)

    def toggle_terminal(self):
        self.is_terminal_open = not self.is_terminal_open
        self.terminal_dock.setVisible(self.is_terminal_open)
