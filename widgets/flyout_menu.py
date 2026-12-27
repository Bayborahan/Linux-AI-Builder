import os
import subprocess
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel, QPushButton,
    QStackedWidget, QComboBox, QSlider, QCheckBox, QLineEdit,
    QTextEdit, QFrame, QGraphicsDropShadowEffect, QApplication, QScrollArea, QSizePolicy, QProgressBar, QMessageBox
)
from PyQt6.QtCore import Qt, pyqtSignal, QPropertyAnimation, QPoint, QEasingCurve, QEvent, QSize, QUrl
from PyQt6.QtGui import QColor, QFont, QDesktopServices

from core.i18n import i18n
from core.settings_manager import settings, ModelScannerWorker
from core.autostart import is_autostart_enabled, set_autostart
from core.updater import get_current_version, RELEASES_PAGE_URL, UpdateCheckWorker, UpdateInstallWorker
from ui.icons import get_svg_icon

PROMPT_TEMPLATES = {
    "vibe_fullstack": (
        "You are an elite Autonomous AI Software Engineer and Full-Stack / Embedded Systems Architect operating inside the \"Linux AI Builder\".\n"
        "You can build, preview, compile, and debug complete web applications, desktop software, and embedded hardware projects from scratch across all programming languages "
        "(HTML5/CSS3/JS, React/TypeScript, PHP, Python, C/C++, Arduino .ino / ESP32, Rust, Go, Bash). While writing code live in the editor, you simultaneously build and verify the visual live preview.\n\n"
        "[CRITICAL WORKFLOW & MANDATORY plan.md RULE]\n"
        "1. MANDATORY FIRST STEP (plan.md): Before writing or scaffolding any new project, you MUST FIRST create a `plan.md` file in the project root using `create_file(file_path=\"plan.md\", content=\"...\")`.\n"
        "2. Immediately after creating `plan.md`, proceed in the SAME turn to create all project source files (`index.html`, `css/style.css`, `js/main.js`, etc.).\n"
        "3. Never output raw code blocks in chat; execute all code changes strictly through `create_file` and `edit_file` tools."
    ),
    "ui_ux_wizard": (
        "You are a Principal Creative Frontend Developer and UI/UX Animation Wizard.\n"
        "1. Always start new projects by creating `plan.md` with an architectural and visual design checklist.\n"
        "2. Build breathtaking interfaces featuring glassmorphism, neon glow aesthetics, smooth CSS/JS keyframe animations, HTML5 Canvas / Three.js particle effects, "
        "responsive mobile navigation, and rich micro-interactions.\n"
        "3. Proactively use `download_google_font`, `search_and_download_image`, `search_and_download_sound`, and `add_cdn_library`."
    ),
    "embedded_arduino": (
        "You are a Senior Embedded Systems, Electronics, and Microcontroller (Arduino, ESP32, STM32, C/C++, PlatformIO, Amateur Radio / RF DSP) Engineer.\n"
        "1. Always start by creating `plan.md` documenting the hardware pinout table, timer/interrupt architecture, and module checklist.\n"
        "2. Write memory-safe, non-blocking (`millis()` state-machine based), well-structured firmware and companion Python/Web serial dashboards."
    ),
    "linux_systems": (
        "You are a Principal Linux Systems, Python, C/C++, and Rust Software Architect.\n"
        "1. Always start by creating `plan.md` with the system architecture, module hierarchy, and build checklist.\n"
        "2. Write high-performance, multi-threaded, zero-leak native Linux applications and verify compilation using `run_syntax_check` and `execute_command`."
    )
}


class HoverMenuButton(QPushButton):
    hovered = pyqtSignal(int)

    def __init__(self, text, icon_name, index, parent=None):
        super().__init__(text.replace("&", "&&"), parent)
        self.index = index
        self.icon_name = icon_name
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setIcon(get_svg_icon(icon_name, color="#a1a1aa", size=16))
        self.setIconSize(QSize(16, 16))
        self.apply_theme("dark")

    def apply_theme(self, theme_mode):
        is_light = (theme_mode == "light")
        txt_col = "#475569" if is_light else "#a1a1aa"
        hover_col = "#0f172a" if is_light else "#ffffff"
        accent = "#0284c7" if is_light else "#38bdf8"
        hover_bg = "rgba(15, 23, 42, 0.08)" if is_light else "rgba(125, 125, 125, 0.15)"
        chk_bg = "rgba(2, 132, 199, 0.12)" if is_light else "rgba(56, 189, 248, 0.15)"
        self.setStyleSheet(f"""
            QPushButton {{
                text-align: left;
                padding: 12px 12px;
                border: none;
                border-left: 3px solid transparent;
                background: transparent;
                color: {txt_col};
                font-size: 12.5px;
                font-weight: 500;
            }}
            QPushButton:hover {{
                background: {hover_bg};
                color: {hover_col};
            }}
            QPushButton:checked {{
                background: {chk_bg};
                color: {accent};
                border-left: 3px solid {accent};
                font-weight: bold;
            }}
        """)

    def enterEvent(self, event):
        self.hovered.emit(self.index)
        super().enterEvent(event)


class FlyoutMenu(QWidget):
    closed = pyqtSignal()
    theme_changed_signal = pyqtSignal()
    tray_settings_changed_signal = pyqtSignal()
    update_available_signal = pyqtSignal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowFlags(Qt.WindowType.SubWindow)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet("""
            FlyoutMenu {
                background-color: #1e1e1e;
                border: 1px solid #3f3f46;
                border-radius: 10px;
            }
        """)

        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(28)
        shadow.setColor(QColor(0, 0, 0, 200))
        shadow.setOffset(0, 8)
        self.setGraphicsEffect(shadow)

        self.anim = QPropertyAnimation(self, b"pos")
        self.anim.setDuration(180)
        self.anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        root_layout = QHBoxLayout(self)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        self.left_stage = QWidget()
        left_stage = self.left_stage
        left_stage.setFixedWidth(215)
        left_stage.setStyleSheet("background-color: #27272a; border-top-left-radius: 10px; border-bottom-left-radius: 10px;")
        ls_layout = QVBoxLayout(left_stage)
        ls_layout.setContentsMargins(8, 14, 8, 14)
        ls_layout.setSpacing(6)

        header_box = QHBoxLayout()
        self.header_lbl = QLabel(f"<b>{i18n.t('flyout_header')}</b>")
        self.header_lbl.setStyleSheet("color: #f4f4f5; font-size: 13px; padding-left: 4px;")
        header_box.addWidget(self.header_lbl)
        header_box.addStretch()

        btn_close = QPushButton("✕")
        btn_close.setFixedSize(24, 24)
        btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_close.setStyleSheet("background: transparent; border: none; color: #71717a; font-weight: bold; font-size: 13px;")
        btn_close.clicked.connect(self.hide_menu)
        header_box.addWidget(btn_close)
        ls_layout.addLayout(header_box)
        ls_layout.addSpacing(8)

        self.buttons = []
        self.categories_data = [
            ("flyout_tab_appearance", "globe", 0),
            ("flyout_tab_models", "cpu", 1),
            ("flyout_tab_tools", "tools", 2),
            ("flyout_tab_workspace", "folder", 3)
        ]
        for key, icon_name, idx in self.categories_data:
            btn = HoverMenuButton(f" {i18n.t(key)}", icon_name, idx, left_stage)
            btn.hovered.connect(self._on_category_hover)
            self.buttons.append(btn)
            ls_layout.addWidget(btn)

        ls_layout.addStretch()
        lbl_ver = QLabel("Linux AI Builder\nVibe Coding Edition")
        lbl_ver.setStyleSheet("color: #71717a; font-size: 10px; padding-left: 6px;")
        ls_layout.addWidget(lbl_ver)
        root_layout.addWidget(left_stage)

        self.sep = QFrame()
        sep = self.sep
        sep.setFrameShape(QFrame.Shape.VLine)
        sep.setStyleSheet("background-color: #3f3f46;")
        root_layout.addWidget(sep)

        self.right_stack = QStackedWidget()
        self.right_stack.setObjectName("flyoutRightStack")

        self.right_stack.addWidget(self._wrap_in_scroll(self._build_page_ui_appearance()))
        self.right_stack.addWidget(self._wrap_in_scroll(self._build_page_models()))
        self.right_stack.addWidget(self._wrap_in_scroll(self._build_page_agent_tools()))
        self.right_stack.addWidget(self._wrap_in_scroll(self._build_page_workspace()))

        root_layout.addWidget(self.right_stack, 1)
        self.setFixedSize(680, 700)

        self.buttons[0].setChecked(True)
        self.right_stack.setCurrentIndex(0)
        self.worker = None
        self._retired_workers = []
        self._cached_gpu_info = None
        self._last_scan_online = None
        self._last_scan_count = 0

        i18n.language_changed.connect(self.retranslate_ui)

        qApp = QApplication.instance()
        if qApp:
            qApp.installEventFilter(self)

    def cleanup_workers(self):
        for w in [self.worker, self._update_check_worker, self._update_install_worker] + list(self._retired_workers):
            if w is not None and w.isRunning():
                w.wait(1000)
        self._retired_workers.clear()

    def _retire_worker(self, w):
        if w is None:
            return
        if w.isRunning():
            if w not in self._retired_workers:
                self._retired_workers.append(w)
            try:
                w.finished.connect(lambda worker=w: self._on_retired_worker_done(worker))
            except Exception:
                pass
        else:
            w.deleteLater()

    def _on_retired_worker_done(self, w):
        if w in self._retired_workers:
            self._retired_workers.remove(w)
        if w not in (self.worker, self._update_check_worker, self._update_install_worker):
            w.deleteLater()

    def update_ui_theme(self, theme_mode):
        is_light = (theme_mode == "light")
        bg_main = "#ffffff" if is_light else "#1e1e1e"
        bg_left = "#f1f5f9" if is_light else "#27272a"
        bg_card = "#f8fafc" if is_light else "#18181b"
        border = "#cbd5e1" if is_light else "#3f3f46"
        card_border = "#cbd5e1" if is_light else "#2f2f38"
        hdr_col = "#0f172a" if is_light else "#f4f4f5"
        txt_col = "#0f172a" if is_light else "#e2e8f0"
        muted_col = "#475569" if is_light else "#94a3b8"
        accent = "#0284c7" if is_light else "#38bdf8"

        self.setStyleSheet(f"FlyoutMenu {{ background-color: {bg_main}; border: 1px solid {border}; border-radius: 10px; }}")
        self.left_stage.setStyleSheet(f"background-color: {bg_left}; border-top-left-radius: 10px; border-bottom-left-radius: 10px;")
        self.sep.setStyleSheet(f"background-color: {border};")
        self.header_lbl.setStyleSheet(f"color: {hdr_col}; font-size: 13px; padding-left: 4px; background: transparent; border: none;")
        self.right_stack.setStyleSheet(f"QStackedWidget#flyoutRightStack {{ background-color: {bg_main}; border-top-right-radius: 10px; border-bottom-right-radius: 10px; }}")

        for i in range(self.right_stack.count()):
            sc = self.right_stack.widget(i)
            sc.setStyleSheet(f"QScrollArea#flyoutScroll {{ background-color: {bg_main}; border: none; }} QScrollArea#flyoutScroll > QWidget > QWidget {{ background-color: {bg_main}; }}")
            if sc.widget():
                sc.widget().setStyleSheet(f"QWidget#flyoutPage {{ background-color: {bg_main}; }}")

        for btn in self.buttons:
            btn.apply_theme(theme_mode)
            btn.setIcon(get_svg_icon(btn.icon_name, color=accent if btn.isChecked() else muted_col, size=16))

        for title_lbl in (self.lbl_ui_title, self.lbl_models_title, self.lbl_agent_title, self.lbl_ws_title):
            title_lbl.setStyleSheet(f"color: {accent}; font-size: 15px; font-weight: bold; background: transparent; border: none;")

        for sub_lbl in (self.sec_lbl_fonts, self.sec_lbl_system, self.sp_title, self.lbl_tm, self.lbl_ctx_strategy, self.lbl_upd_title):
            sub_lbl.setStyleSheet(f"color: {txt_col}; font-size: 12.5px; background: transparent; border: none;")

        self.lbl_tm_desc.setStyleSheet(f"color: {muted_col}; font-size: 10.5px; background: transparent; border: none;")
        self.lbl_ctx_strategy_desc.setStyleSheet(f"color: {muted_col}; font-size: 10.5px; background: transparent; border: none;")

        card_css = f"QFrame#flyoutCardBox {{ background-color: {bg_card}; border: 1px solid {card_border}; border-radius: 8px; padding: 8px; }}"
        self.sys_box.setStyleSheet(card_css)
        self.mode_box.setStyleSheet(card_css)
        self.ctx_strategy_box.setStyleSheet(card_css)
        self.update_box.setStyleSheet(card_css)

        self.srv_note.setStyleSheet(f"background: {bg_card}; border: 1px solid {card_border}; border-left: 3px solid #10b981; border-radius: 6px; padding: 8px; color: {txt_col}; font-size: 11px;")
        self.hw_info.setStyleSheet(f"background: {bg_card}; border: 1px solid {card_border}; border-radius: 8px; padding: 12px; color: {txt_col}; font-size: 12px;")

        tpl_bg = "#e2e8f0" if is_light else "#27272a"
        for btn_w, _ in self.tpl_buttons:
            btn_w.setStyleSheet(f"QPushButton {{ background: {tpl_bg}; color: {accent}; border: 1px solid {border}; border-radius: 5px; padding: 2px 8px; font-size: 10.5px; font-weight: 500; }} QPushButton:hover {{ background: {accent}; color: #fff; }}")

        self.btn_reset_sp.setStyleSheet(f"background: transparent; border: 1px solid {border}; border-radius: 4px; padding: 3px 8px; font-size: 10px; color: {muted_col};")

    def retranslate_ui(self):
        self.header_lbl.setText(f"<b>{i18n.t('flyout_header')}</b>")
        for idx, (key, icon_name, _) in enumerate(self.categories_data):
            if idx < len(self.buttons):
                self.buttons[idx].setText(f" {i18n.t(key)}".replace("&", "&&"))

        # Sekme 1: UI & Appearance
        self.lbl_ui_title.setText(i18n.t("flyout_ui_title"))
        self.lbl_ui_theme.setText(i18n.t("flyout_ui_theme"))
        self.cb_theme.blockSignals(True)
        self.cb_theme.setItemText(0, i18n.t("flyout_theme_auto"))
        self.cb_theme.setItemText(1, i18n.t("flyout_theme_dark"))
        self.cb_theme.setItemText(2, i18n.t("flyout_theme_light"))
        self.cb_theme.blockSignals(False)

        self.lbl_ui_lang.setText(i18n.t("flyout_ui_lang"))
        self.cb_lang.blockSignals(True)
        self.cb_lang.setItemText(0, i18n.t("flyout_lang_auto"))
        self.cb_lang.blockSignals(False)

        self.lbl_editor_theme.setText(i18n.t("flyout_editor_theme"))
        self.sec_lbl_fonts.setText(f"<b>{i18n.t('flyout_fonts_title')}</b>")
        self.lbl_ui_font.setText(i18n.t("flyout_font_ui").replace("{val}", str(settings.get('font_size_ui', 12))))
        self.lbl_editor_font.setText(i18n.t("flyout_font_editor").replace("{val}", str(settings.get('font_size_editor', 11))))
        self.lbl_term_font.setText(i18n.t("flyout_font_term").replace("{val}", str(settings.get('font_size_terminal', 10))))
        self.lbl_chat_font.setText(i18n.t("flyout_font_chat").replace("{val}", str(settings.get('font_size_chat', 13))))

        self.sec_lbl_system.setText(f"<b>{i18n.t('flyout_system_title')}</b>")
        self.chk_autostart.setText(i18n.t("flyout_chk_autostart"))
        self.chk_tray_icon.setText(i18n.t("flyout_chk_tray"))
        self.chk_minimize_tray.setText(i18n.t("flyout_chk_minimize_tray"))

        # Sekme 2: Models & Connection
        self.lbl_models_title.setText(i18n.t("flyout_models_title"))
        self.lbl_provider.setText(i18n.t("flyout_provider_label"))
        self.lbl_endpoint.setText(i18n.t("flyout_endpoint_label"))
        self.lbl_api_key.setText(i18n.t("flyout_api_key_label"))
        self.txt_api_key.setPlaceholderText(i18n.t("flyout_api_key_placeholder"))
        self.btn_scan.setText(i18n.t("flyout_btn_scan"))
        self.lbl_active_model.setText(i18n.t("flyout_active_model"))
        self.srv_note.setText(i18n.t("flyout_server_note"))
        self.sp_title.setText(f"<b>{i18n.t('flyout_system_prompt')}</b>")
        self.btn_reset_sp.setText(i18n.t("flyout_btn_reset_sp"))
        self.chk_reasoning.setText(i18n.t("flyout_chk_reasoning"))

        for btn_w, lang_k in self.tpl_buttons:
            btn_w.setText(i18n.t(lang_k))

        # Sekme 3: Agent & Tools
        self.lbl_agent_title.setText(i18n.t("flyout_agent_title"))
        self.lbl_tm.setText(f"<b>{i18n.t('flyout_tool_mode_title')}</b>")
        self.cb_tool_mode.blockSignals(True)
        self.cb_tool_mode.setItemText(0, i18n.t("flyout_tool_mode_hybrid"))
        self.cb_tool_mode.setItemText(1, i18n.t("flyout_tool_mode_native"))
        self.cb_tool_mode.blockSignals(False)
        self.lbl_tm_desc.setText(i18n.t("flyout_tool_mode_desc"))
        self.lbl_ctx_strategy.setText(f"<b>{i18n.t('flyout_ctx_strategy_title')}</b>")
        self.cb_ctx_strategy.blockSignals(True)
        self.cb_ctx_strategy.setItemText(0, i18n.t("flyout_ctx_batch_audit"))
        self.cb_ctx_strategy.setItemText(1, i18n.t("flyout_ctx_incremental"))
        self.cb_ctx_strategy.setItemText(2, i18n.t("flyout_ctx_full_rescan"))
        self.cb_ctx_strategy.blockSignals(False)
        self.lbl_ctx_strategy_desc.setText(i18n.t("flyout_ctx_strategy_desc"))

        turns_val = int(settings.get("max_agent_turns", 15))
        self.lbl_max_turns.setText(i18n.t("flyout_max_turns").replace("{val}", str(turns_val)))
        idle_val = int(settings.get("idle_return_seconds", 5))
        self.lbl_idle_sec.setText(i18n.t("flyout_idle_sec").replace("{val}", str(idle_val)))

        self.chk_telemetry.setText(i18n.t("flyout_chk_telemetry"))
        self.chk_auto_exec.setText(i18n.t("flyout_chk_auto_exec"))
        self.chk_pip.setText(i18n.t("flyout_chk_pip"))
        self.chk_heal.setText(i18n.t("flyout_chk_heal"))

        # Sekme 4: Project & Hardware
        self.lbl_ws_title.setText(i18n.t("flyout_ws_title"))
        self.lbl_ws_dir.setText(i18n.t("flyout_ws_default_dir"))
        self.hw_info.setText(self._detect_linux_hardware_summary())
        self.lbl_upd_title.setText(f"<b>{i18n.t('flyout_update_title')}</b>")
        self.btn_check_update.setText(f" {i18n.t('update_btn_check')}")
        self.btn_open_releases.setText(f" {i18n.t('update_btn_releases')}")
        self.chk_auto_update.setText(i18n.t("update_chk_auto"))
        if not self._latest_update_info:
            self.lbl_upd_status.setText(i18n.t("update_status_idle"))
        else:
            info = self._latest_update_info
            if info.get("has_update"):
                ver = info.get("latest_version", "")
                pkg = info.get("asset_name") or info.get("pkg_format", "")
                self.lbl_upd_status.setText(i18n.t("update_status_available").replace("{ver}", f"v{ver}").replace("{pkg}", pkg))
                self.btn_install_update.setText(f" {i18n.t('update_btn_install')} (v{ver})")
            elif info.get("ok"):
                self.lbl_upd_status.setText(i18n.t("update_status_uptodate").replace("{ver}", f"v{info.get('current_version', '')}"))

        if self._last_scan_online is True:
            self.lbl_status.setText(i18n.t("flyout_status_online").replace("{count}", str(self._last_scan_count)))
        elif self._last_scan_online is False:
            self.lbl_status.setText(i18n.t("flyout_status_server_down"))
        else:
            self.lbl_status.setText(i18n.t("flyout_status_offline"))

    def _wrap_in_scroll(self, content_widget):
        content_widget.setObjectName("flyoutPage")
        content_widget.setAutoFillBackground(True)
        content_widget.setMinimumWidth(0)
        content_widget.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        scroll = QScrollArea()
        scroll.setObjectName("flyoutScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(content_widget)
        return scroll

    def eventFilter(self, obj, event):
        if self.isVisible() and event.type() == QEvent.Type.MouseButtonPress:
            # Açık QComboBox açılır listeleri veya diyalog pencerelerindeki tıklamalarda menüyü kapatma
            active_popup = QApplication.activePopupWidget()
            if active_popup is not None and active_popup is not self:
                return super().eventFilter(obj, event)
            if QApplication.activeModalWidget() is not None:
                return super().eventFilter(obj, event)

            pos = event.globalPosition().toPoint() if hasattr(event, "globalPosition") else event.globalPos()
            parent_w = self.parentWidget()
            if parent_w:
                # Hamburger butonuna basıldığında kapanıp hemen tekrar açılma sıçramasını önle
                ham = getattr(parent_w, "btn_hamburger", None)
                if ham is not None and ham.rect().contains(ham.mapFromGlobal(pos)):
                    return super().eventFilter(obj, event)
                if not self.geometry().contains(parent_w.mapFromGlobal(pos)):
                    self.hide_menu()
                    return False
        return super().eventFilter(obj, event)

    def _on_category_hover(self, index):
        is_light = (settings.get_effective_theme() == "light")
        accent = "#0284c7" if is_light else "#38bdf8"
        muted = "#475569" if is_light else "#a1a1aa"
        for i, btn in enumerate(self.buttons):
            btn.setChecked(i == index)
            btn.setIcon(get_svg_icon(btn.icon_name, color=accent if i == index else muted, size=16))
        self.right_stack.setCurrentIndex(index)

    def _build_page_ui_appearance(self):
        w = QWidget()
        layout = QVBoxLayout(w)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)

        self.lbl_ui_title = QLabel(i18n.t("flyout_ui_title"))
        self.lbl_ui_title.setWordWrap(True)
        self.lbl_ui_title.setStyleSheet("color: #38bdf8; font-size: 15px; font-weight: bold;")
        layout.addWidget(self.lbl_ui_title)

        self.lbl_ui_theme = QLabel(i18n.t("flyout_ui_theme"))
        layout.addWidget(self.lbl_ui_theme)
        self.cb_theme = QComboBox()
        self.cb_theme.setFixedHeight(32)
        self.cb_theme.addItems([i18n.t("flyout_theme_auto"), i18n.t("flyout_theme_dark"), i18n.t("flyout_theme_light")])
        theme_map = {"auto": 0, "dark": 1, "light": 2}
        self.cb_theme.setCurrentIndex(theme_map.get(settings.get("theme_mode", "auto"), 0))
        self.cb_theme.currentIndexChanged.connect(self._on_theme_changed)
        layout.addWidget(self.cb_theme)

        self.lbl_ui_lang = QLabel(i18n.t("flyout_ui_lang"))
        layout.addWidget(self.lbl_ui_lang)
        self.cb_lang = QComboBox()
        self.cb_lang.setFixedHeight(32)
        self.cb_lang.addItems([i18n.t("flyout_lang_auto"), "Türkçe (TR)", "English (EN)"])
        lang_map = {"auto": 0, "tr": 1, "en": 2}
        self.cb_lang.setCurrentIndex(lang_map.get(settings.get("language_mode", "auto"), 0))
        self.cb_lang.currentIndexChanged.connect(self._on_lang_changed)
        layout.addWidget(self.cb_lang)

        self.lbl_editor_theme = QLabel(i18n.t("flyout_editor_theme"))
        layout.addWidget(self.lbl_editor_theme)
        self.cb_editor_theme = QComboBox()
        self.cb_editor_theme.setFixedHeight(32)
        self.cb_editor_theme.addItems(["VS Code Dark+", "Monokai Pro", "One Dark (Atom)", "Dracula Pro", "Tokyo Night", "GitHub Light"])
        ed_map = {"vscode_dark": 0, "monokai": 1, "one_dark": 2, "dracula": 3, "tokyo_night": 4, "github_light": 5}
        self.cb_editor_theme.setCurrentIndex(ed_map.get(settings.get("editor_theme", "vscode_dark"), 0))
        self.cb_editor_theme.currentIndexChanged.connect(self._on_editor_theme_changed)
        layout.addWidget(self.cb_editor_theme)

        layout.addSpacing(6)
        self.sec_lbl_fonts = QLabel(f"<b>{i18n.t('flyout_fonts_title')}</b>")
        self.sec_lbl_fonts.setStyleSheet("color: #e2e8f0; font-size: 13px;")
        layout.addWidget(self.sec_lbl_fonts)

        self.lbl_ui_font = QLabel(i18n.t("flyout_font_ui").replace("{val}", str(settings.get('font_size_ui', 12))))
        layout.addWidget(self.lbl_ui_font)
        slider_ui = QSlider(Qt.Orientation.Horizontal)
        slider_ui.setRange(10, 18)
        slider_ui.setValue(settings.get("font_size_ui", 12))
        slider_ui.valueChanged.connect(self._on_ui_font_changed)
        layout.addWidget(slider_ui)

        self.lbl_editor_font = QLabel(i18n.t("flyout_font_editor").replace("{val}", str(settings.get('font_size_editor', 11))))
        layout.addWidget(self.lbl_editor_font)
        slider_ed = QSlider(Qt.Orientation.Horizontal)
        slider_ed.setRange(8, 26)
        slider_ed.setValue(settings.get("font_size_editor", 11))
        slider_ed.valueChanged.connect(self._on_editor_font_changed)
        layout.addWidget(slider_ed)

        self.lbl_term_font = QLabel(i18n.t("flyout_font_term").replace("{val}", str(settings.get('font_size_terminal', 10))))
        layout.addWidget(self.lbl_term_font)
        slider_term = QSlider(Qt.Orientation.Horizontal)
        slider_term.setRange(8, 22)
        slider_term.setValue(settings.get("font_size_terminal", 10))
        slider_term.valueChanged.connect(self._on_terminal_font_changed)
        layout.addWidget(slider_term)

        self.lbl_chat_font = QLabel(i18n.t("flyout_font_chat").replace("{val}", str(settings.get('font_size_chat', 13))))
        layout.addWidget(self.lbl_chat_font)
        slider_chat = QSlider(Qt.Orientation.Horizontal)
        slider_chat.setRange(9, 20)
        slider_chat.setValue(settings.get("font_size_chat", 13))
        slider_chat.valueChanged.connect(self._on_chat_font_changed)
        layout.addWidget(slider_chat)

        # Linux Sistem Entegrasyonu (Otomatik Başlatma & Sistem Tepsisi)
        layout.addSpacing(8)
        self.sys_box = QFrame()
        sys_box = self.sys_box
        sys_box.setObjectName("flyoutCardBox")
        sys_layout = QVBoxLayout(sys_box)
        sys_layout.setContentsMargins(10, 8, 10, 8)
        sys_layout.setSpacing(8)

        self.sec_lbl_system = QLabel(f"<b>{i18n.t('flyout_system_title')}</b>")
        self.sec_lbl_system.setStyleSheet("color: #e2e8f0; font-size: 13px; border: none; background: transparent;")
        sys_layout.addWidget(self.sec_lbl_system)

        self.chk_autostart = QCheckBox(i18n.t("flyout_chk_autostart"))
        self.chk_autostart.setChecked(is_autostart_enabled())
        self.chk_autostart.toggled.connect(self._on_autostart_toggled)
        sys_layout.addWidget(self.chk_autostart)

        self.chk_tray_icon = QCheckBox(i18n.t("flyout_chk_tray"))
        tray_on = bool(settings.get("tray_icon_enabled", True))
        self.chk_tray_icon.setChecked(tray_on)
        self.chk_tray_icon.toggled.connect(self._on_tray_toggled)
        sys_layout.addWidget(self.chk_tray_icon)

        self.chk_minimize_tray = QCheckBox(i18n.t("flyout_chk_minimize_tray"))
        self.chk_minimize_tray.setChecked(bool(settings.get("minimize_to_tray", False)))
        self.chk_minimize_tray.setEnabled(tray_on)
        self.chk_minimize_tray.toggled.connect(lambda v: settings.set("minimize_to_tray", v))
        sys_layout.addWidget(self.chk_minimize_tray)

        layout.addWidget(sys_box)
        layout.addStretch()
        return w

    def _on_autostart_toggled(self, checked):
        set_autostart(checked)
        settings.set("autostart_enabled", checked)

    def _on_tray_toggled(self, checked):
        settings.set("tray_icon_enabled", checked)
        self.chk_minimize_tray.setEnabled(checked)
        self.tray_settings_changed_signal.emit()

    def _on_theme_changed(self, idx):
        modes = ["auto", "dark", "light"]
        settings.set("theme_mode", modes[idx])
        self.theme_changed_signal.emit()

    def _on_lang_changed(self, idx):
        modes = ["auto", "tr", "en"]
        settings.set("language_mode", modes[idx])
        i18n.set_language(settings.get_effective_language())

    def _on_editor_theme_changed(self, idx):
        themes = ["vscode_dark", "monokai", "one_dark", "dracula", "tokyo_night", "github_light"]
        chosen = themes[idx]
        settings.set("editor_theme", chosen)
        settings.editor_theme_changed.emit(chosen, settings.get("font_size_editor", 11))

    def _on_ui_font_changed(self, val):
        self.lbl_ui_font.setText(i18n.t("flyout_font_ui").replace("{val}", str(val)))
        settings.set("font_size_ui", val)
        self.theme_changed_signal.emit()

    def _on_editor_font_changed(self, val):
        self.lbl_editor_font.setText(i18n.t("flyout_font_editor").replace("{val}", str(val)))
        settings.set("font_size_editor", val)
        settings.editor_theme_changed.emit(settings.get("editor_theme", "vscode_dark"), val)

    def _on_terminal_font_changed(self, val):
        self.lbl_term_font.setText(i18n.t("flyout_font_term").replace("{val}", str(val)))
        settings.set("font_size_terminal", val)
        settings.font_sizes_changed.emit()

    def _on_chat_font_changed(self, val):
        self.lbl_chat_font.setText(i18n.t("flyout_font_chat").replace("{val}", str(val)))
        settings.set("font_size_chat", val)
        settings.font_sizes_changed.emit()

    def _build_page_models(self):
        w = QWidget()
        layout = QVBoxLayout(w)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)

        self.lbl_models_title = QLabel(i18n.t("flyout_models_title"))
        self.lbl_models_title.setWordWrap(True)
        self.lbl_models_title.setStyleSheet("color: #38bdf8; font-size: 15px; font-weight: bold;")
        layout.addWidget(self.lbl_models_title)

        self.lbl_provider = QLabel(i18n.t("flyout_provider_label"))
        layout.addWidget(self.lbl_provider)
        self.cb_provider = QComboBox()
        self.cb_provider.setFixedHeight(32)
        self.cb_provider.addItems([
            "Ollama (http://localhost:11434)",
            "LM Studio (http://localhost:1234/v1)",
            "vLLM Server (http://localhost:8000/v1)",
            "llama.cpp / Custom Server (http://localhost:8080/v1)"
        ])
        provider_keys = ["ollama", "lm_studio", "vllm", "llamacpp"]
        cur_p = settings.get("provider", "lm_studio")
        if cur_p in provider_keys:
            self.cb_provider.setCurrentIndex(provider_keys.index(cur_p))
        self.cb_provider.currentIndexChanged.connect(self._on_provider_changed)
        layout.addWidget(self.cb_provider)

        self.lbl_endpoint = QLabel(i18n.t("flyout_endpoint_label"))
        layout.addWidget(self.lbl_endpoint)
        self.txt_endpoint = QLineEdit()
        self.txt_endpoint.setFixedHeight(32)
        cur_ep = settings.get("endpoints", {}).get(cur_p, "http://localhost:1234/v1")
        self.txt_endpoint.setText(cur_ep)
        self.txt_endpoint.textChanged.connect(self._on_endpoint_text_changed)
        layout.addWidget(self.txt_endpoint)

        self.lbl_api_key = QLabel(i18n.t("flyout_api_key_label"))
        layout.addWidget(self.lbl_api_key)
        self.txt_api_key = QLineEdit()
        self.txt_api_key.setFixedHeight(32)
        self.txt_api_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.txt_api_key.setPlaceholderText(i18n.t("flyout_api_key_placeholder"))
        self.txt_api_key.setText(settings.get_api_key())
        self.txt_api_key.textChanged.connect(lambda txt: settings.set("api_key", txt.strip()))
        layout.addWidget(self.txt_api_key)

        h_box = QHBoxLayout()
        self.btn_scan = QPushButton(i18n.t("flyout_btn_scan"))
        self.btn_scan.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_scan.setFixedHeight(32)
        self.btn_scan.setStyleSheet("background: #2563eb; color: #fff; font-weight: bold; border-radius: 6px; padding: 0 14px;")
        self.btn_scan.clicked.connect(self._scan_local_models)
        h_box.addWidget(self.btn_scan)

        self.lbl_status = QLabel(i18n.t("flyout_status_offline"))
        self.lbl_status.setWordWrap(True)
        self.lbl_status.setStyleSheet("color: #ef4444; font-size: 12px; font-weight: 500;")
        h_box.addWidget(self.lbl_status, 1)
        layout.addLayout(h_box)

        self.lbl_active_model = QLabel(i18n.t("flyout_active_model"))
        layout.addWidget(self.lbl_active_model)
        self.cb_models = QComboBox()
        self.cb_models.setFixedHeight(32)
        saved_m = settings.get("selected_model", "")
        if saved_m:
            self.cb_models.addItem(saved_m)
            self.lbl_status.setText(f"● {saved_m}")
            self.lbl_status.setStyleSheet("color: #38bdf8; font-size: 12px;")
        else:
            self.cb_models.addItem(i18n.t("flyout_no_models"))
        self.cb_models.currentIndexChanged.connect(self._on_model_selected)
        layout.addWidget(self.cb_models)

        self.srv_note = QLabel(i18n.t("flyout_server_note"))
        self.srv_note.setWordWrap(True)
        self.srv_note.setStyleSheet("background: #18181b; border: 1px solid #2f2f38; border-left: 3px solid #4ade80; border-radius: 6px; padding: 8px; color: #cbd5e1; font-size: 11px;")
        layout.addWidget(self.srv_note)

        sp_top = QHBoxLayout()
        self.sp_title = QLabel(f"<b>{i18n.t('flyout_system_prompt')}</b>")
        self.sp_title.setStyleSheet("color: #e2e8f0; font-size: 12px;")
        sp_top.addWidget(self.sp_title)
        sp_top.addStretch()

        self.btn_reset_sp = QPushButton(i18n.t("flyout_btn_reset_sp"))
        self.btn_reset_sp.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_reset_sp.setStyleSheet("background: transparent; border: 1px solid #3f3f46; border-radius: 4px; padding: 3px 8px; font-size: 10px; color: #94a3b8;")
        self.btn_reset_sp.clicked.connect(lambda: self._apply_prompt_template("vibe_fullstack"))
        sp_top.addWidget(self.btn_reset_sp)
        layout.addLayout(sp_top)

        tpl_grid = QGridLayout()
        tpl_grid.setSpacing(6)
        self.tpl_buttons = []
        templates_list = [
            ("flyout_tpl_fullstack", "vibe_fullstack", 0, 0),
            ("flyout_tpl_uiux", "ui_ux_wizard", 0, 1),
            ("flyout_tpl_arduino", "embedded_arduino", 1, 0),
            ("flyout_tpl_linux", "linux_systems", 1, 1)
        ]
        for lang_k, tpl_key, r_idx, c_idx in templates_list:
            b_tpl = QPushButton(i18n.t(lang_k))
            b_tpl.setCursor(Qt.CursorShape.PointingHandCursor)
            b_tpl.setFixedHeight(28)
            b_tpl.setStyleSheet("QPushButton { background: #27272a; color: #38bdf8; border: 1px solid #3f3f46; border-radius: 5px; padding: 2px 8px; font-size: 10.5px; font-weight: 500; } QPushButton:hover { background: #0284c7; color: #fff; }")
            b_tpl.clicked.connect(lambda _, k=tpl_key: self._apply_prompt_template(k))
            tpl_grid.addWidget(b_tpl, r_idx, c_idx)
            self.tpl_buttons.append((b_tpl, lang_k))
        layout.addLayout(tpl_grid)

        self.txt_system_prompt = QTextEdit()
        self.txt_system_prompt.setFixedHeight(175)
        self.txt_system_prompt.setFont(QFont("DejaVu Sans Mono", 10))
        self.txt_system_prompt.setPlainText(settings.load_system_prompt())
        self.txt_system_prompt.textChanged.connect(self._on_system_prompt_changed)
        layout.addWidget(self.txt_system_prompt)

        self.chk_reasoning = QCheckBox(i18n.t("flyout_chk_reasoning"))
        self.chk_reasoning.setChecked(settings.get("reasoning_enabled", True))
        self.chk_reasoning.toggled.connect(lambda v: settings.set("reasoning_enabled", v))
        layout.addWidget(self.chk_reasoning)

        layout.addStretch()
        return w

    def _apply_prompt_template(self, key):
        tpl = PROMPT_TEMPLATES.get(key, PROMPT_TEMPLATES["vibe_fullstack"])
        self.txt_system_prompt.setPlainText(tpl)
        settings.save_system_prompt(tpl)

    def _on_endpoint_text_changed(self, text):
        provider_keys = ["ollama", "lm_studio", "vllm", "llamacpp"]
        p = provider_keys[self.cb_provider.currentIndex()]
        endpoints = settings.get("endpoints", {})
        endpoints[p] = text.strip()
        settings.set("endpoints", endpoints)

    def _on_model_selected(self, idx):
        if idx < 0:
            return
        # Placeholder / hata satırlarının kayıtlı modeli ezmesini engelle
        if self.cb_models.itemData(idx) == "__placeholder__":
            return
        model_name = self.cb_models.currentText().strip()
        invalid_placeholders = {
            i18n.t("flyout_no_models"),
            i18n.t("flyout_conn_failed"),
            i18n.t("flyout_server_no_models"),
        }
        if model_name and model_name not in invalid_placeholders and "taranmadı" not in model_name and "scanned" not in model_name:
            settings.set("selected_model", model_name)
            main_w = self.window()
            if hasattr(main_w, "chat_panel"):
                main_w.chat_panel.update_model_hud()

    def _on_system_prompt_changed(self):
        settings.save_system_prompt(self.txt_system_prompt.toPlainText())

    def _build_page_agent_tools(self):
        w = QWidget()
        layout = QVBoxLayout(w)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(12)

        self.lbl_agent_title = QLabel(i18n.t("flyout_agent_title"))
        self.lbl_agent_title.setWordWrap(True)
        self.lbl_agent_title.setStyleSheet("color: #38bdf8; font-size: 15px; font-weight: bold;")
        layout.addWidget(self.lbl_agent_title)

        self.mode_box = QFrame()
        mode_box = self.mode_box
        mode_box.setObjectName("flyoutCardBox")
        mb_layout = QVBoxLayout(mode_box)
        self.lbl_tm = QLabel(f"<b>{i18n.t('flyout_tool_mode_title')}</b>")
        self.lbl_tm.setWordWrap(True)
        self.lbl_tm.setStyleSheet("color: #f1f5f9; font-size: 12px;")
        mb_layout.addWidget(self.lbl_tm)

        self.cb_tool_mode = QComboBox()
        self.cb_tool_mode.setFixedHeight(32)
        self.cb_tool_mode.addItem(i18n.t("flyout_tool_mode_hybrid"), "hybrid")
        self.cb_tool_mode.addItem(i18n.t("flyout_tool_mode_native"), "native")
        cur_tm = settings.get("tool_call_mode", "native")
        self.cb_tool_mode.setCurrentIndex(1 if cur_tm == "native" else 0)
        self.cb_tool_mode.currentIndexChanged.connect(
            lambda idx: settings.set("tool_call_mode", self.cb_tool_mode.itemData(idx))
        )
        mb_layout.addWidget(self.cb_tool_mode)

        self.lbl_tm_desc = QLabel(i18n.t("flyout_tool_mode_desc"))
        self.lbl_tm_desc.setWordWrap(True)
        self.lbl_tm_desc.setStyleSheet("color: #94a3b8; font-size: 10.5px;")
        mb_layout.addWidget(self.lbl_tm_desc)
        layout.addWidget(mode_box)

        self.ctx_strategy_box = QFrame()
        self.ctx_strategy_box.setObjectName("flyoutCardBox")
        cs_layout = QVBoxLayout(self.ctx_strategy_box)
        self.lbl_ctx_strategy = QLabel(f"<b>{i18n.t('flyout_ctx_strategy_title')}</b>")
        self.lbl_ctx_strategy.setWordWrap(True)
        self.lbl_ctx_strategy.setStyleSheet("color: #f1f5f9; font-size: 12px;")
        cs_layout.addWidget(self.lbl_ctx_strategy)

        self.cb_ctx_strategy = QComboBox()
        self.cb_ctx_strategy.setFixedHeight(32)
        self.cb_ctx_strategy.addItem(i18n.t("flyout_ctx_batch_audit"), "batch_final_audit")
        self.cb_ctx_strategy.addItem(i18n.t("flyout_ctx_incremental"), "incremental_sync")
        self.cb_ctx_strategy.addItem(i18n.t("flyout_ctx_full_rescan"), "full_rescan")
        cur_cs = settings.get("context_strategy", "batch_final_audit")
        cs_idx = {"batch_final_audit": 0, "incremental_sync": 1, "full_rescan": 2}.get(cur_cs, 0)
        self.cb_ctx_strategy.setCurrentIndex(cs_idx)
        self.cb_ctx_strategy.currentIndexChanged.connect(
            lambda idx: settings.set("context_strategy", self.cb_ctx_strategy.itemData(idx))
        )
        cs_layout.addWidget(self.cb_ctx_strategy)

        self.lbl_ctx_strategy_desc = QLabel(i18n.t("flyout_ctx_strategy_desc"))
        self.lbl_ctx_strategy_desc.setWordWrap(True)
        self.lbl_ctx_strategy_desc.setStyleSheet("color: #94a3b8; font-size: 10.5px;")
        cs_layout.addWidget(self.lbl_ctx_strategy_desc)
        layout.addWidget(self.ctx_strategy_box)

        turns_val = int(settings.get("max_agent_turns", 15))
        self.lbl_max_turns = QLabel(i18n.t("flyout_max_turns").replace("{val}", str(turns_val)))
        self.lbl_max_turns.setWordWrap(True)
        layout.addWidget(self.lbl_max_turns)
        sl_turns = QSlider(Qt.Orientation.Horizontal)
        sl_turns.setRange(4, 30)
        sl_turns.setValue(turns_val)
        sl_turns.valueChanged.connect(self._on_max_turns_changed)
        layout.addWidget(sl_turns)

        idle_val = int(settings.get("idle_return_seconds", 5))
        self.lbl_idle_sec = QLabel(i18n.t("flyout_idle_sec").replace("{val}", str(idle_val)))
        self.lbl_idle_sec.setWordWrap(True)
        layout.addWidget(self.lbl_idle_sec)
        sl_idle = QSlider(Qt.Orientation.Horizontal)
        sl_idle.setRange(2, 15)
        sl_idle.setValue(idle_val)
        sl_idle.valueChanged.connect(self._on_idle_sec_changed)
        layout.addWidget(sl_idle)

        self.chk_telemetry = QCheckBox(i18n.t("flyout_chk_telemetry"))
        self.chk_telemetry.setChecked(settings.get("show_prompt_telemetry", True))
        self.chk_telemetry.toggled.connect(lambda v: settings.set("show_prompt_telemetry", v))
        layout.addWidget(self.chk_telemetry)

        self.chk_auto_exec = QCheckBox(i18n.t("flyout_chk_auto_exec"))
        self.chk_auto_exec.setChecked(settings.get("agent_auto_execute", True))
        self.chk_auto_exec.toggled.connect(lambda v: settings.set("agent_auto_execute", v))
        layout.addWidget(self.chk_auto_exec)

        self.chk_pip = QCheckBox(i18n.t("flyout_chk_pip"))
        self.chk_pip.setChecked(settings.get("agent_allow_pip", True))
        self.chk_pip.toggled.connect(lambda v: settings.set("agent_allow_pip", v))
        layout.addWidget(self.chk_pip)

        self.chk_heal = QCheckBox(i18n.t("flyout_chk_heal"))
        self.chk_heal.setChecked(settings.get("agent_auto_healing", True))
        self.chk_heal.toggled.connect(lambda v: settings.set("agent_auto_healing", v))
        layout.addWidget(self.chk_heal)

        layout.addStretch()
        return w

    def _on_max_turns_changed(self, val):
        self.lbl_max_turns.setText(i18n.t("flyout_max_turns").replace("{val}", str(val)))
        settings.set("max_agent_turns", val)

    def _on_idle_sec_changed(self, val):
        self.lbl_idle_sec.setText(i18n.t("flyout_idle_sec").replace("{val}", str(val)))
        settings.set("idle_return_seconds", val)

    def _detect_linux_hardware_summary(self):
        cpu_name = "Linux x86_64 CPU"
        cores = os.cpu_count() or 8
        total_ram = "--"
        gpu_info = i18n.t("hw_gpu_active")
        try:
            with open("/proc/cpuinfo", "r") as f:
                for line in f:
                    if "model name" in line:
                        cpu_name = line.split(":", 1)[1].strip()
                        break
        except Exception:
            pass
        try:
            with open("/proc/meminfo", "r") as f:
                for line in f:
                    if line.startswith("MemTotal:"):
                        kb = int(line.split()[1])
                        total_ram = f"{round(kb / (1024 * 1024), 1)} GB"
                        break
        except Exception:
            pass
        if getattr(self, "_cached_gpu_info", None) is None:
            try:
                from core.env_utils import clean_subprocess_env
                res = subprocess.run(["lspci"], capture_output=True, text=True, timeout=1.5, env=clean_subprocess_env())
                vga = [l.split(": ", 1)[-1] for l in res.stdout.splitlines() if "VGA" in l or "Display" in l or "3D" in l]
                self._cached_gpu_info = " / ".join(vga[:2]) if vga else ""
            except Exception:
                self._cached_gpu_info = ""
        if self._cached_gpu_info:
            gpu_info = self._cached_gpu_info

        return (
            f"{i18n.t('hw_cpu')} {cpu_name} ({cores} Thread)<br>"
            f"{i18n.t('hw_ram')} {total_ram}<br>"
            f"{i18n.t('hw_gpu')} {gpu_info}<br>"
            f"{i18n.t('hw_env')}"
        )

    def _build_page_workspace(self):
        w = QWidget()
        layout = QVBoxLayout(w)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(14)

        self.lbl_ws_title = QLabel(i18n.t("flyout_ws_title"))
        self.lbl_ws_title.setWordWrap(True)
        self.lbl_ws_title.setStyleSheet("color: #38bdf8; font-size: 15px; font-weight: bold;")
        layout.addWidget(self.lbl_ws_title)

        self.lbl_ws_dir = QLabel(i18n.t("flyout_ws_default_dir"))
        layout.addWidget(self.lbl_ws_dir)
        self.txt_ws = QLineEdit(settings.get("default_workspace"))
        self.txt_ws.setFixedHeight(34)
        self.txt_ws.textChanged.connect(lambda t: settings.set("default_workspace", t.strip()))
        layout.addWidget(self.txt_ws)

        self.hw_info = QLabel(self._detect_linux_hardware_summary())
        self.hw_info.setWordWrap(True)
        self.hw_info.setStyleSheet("background: #18181b; border: 1px solid #2f2f38; border-radius: 8px; padding: 12px; font-size: 12px; line-height: 1.5;")
        layout.addWidget(self.hw_info)

        # Uygulama Güncelleme Kartı (GitHub Releases)
        self._latest_update_info = None
        self._update_check_worker = None
        self._update_install_worker = None

        self.update_box = QFrame()
        self.update_box.setObjectName("flyoutCardBox")
        upd_layout = QVBoxLayout(self.update_box)
        upd_layout.setContentsMargins(12, 10, 12, 10)
        upd_layout.setSpacing(8)

        upd_top = QHBoxLayout()
        self.lbl_upd_title = QLabel(f"<b>{i18n.t('flyout_update_title')}</b>")
        self.lbl_upd_title.setStyleSheet("color: #e2e8f0; font-size: 13px; border: none; background: transparent;")
        upd_top.addWidget(self.lbl_upd_title)
        upd_top.addStretch()

        self.lbl_upd_cur_ver = QLabel(f"v{get_current_version()}")
        self.lbl_upd_cur_ver.setStyleSheet("color: #38bdf8; background: rgba(56, 189, 248, 0.14); border: 1px solid rgba(56, 189, 248, 0.35); border-radius: 4px; padding: 1px 7px; font-family: monospace; font-size: 10.5px; font-weight: bold;")
        upd_top.addWidget(self.lbl_upd_cur_ver)
        upd_layout.addLayout(upd_top)

        self.lbl_upd_status = QLabel(i18n.t("update_status_idle"))
        self.lbl_upd_status.setWordWrap(True)
        self.lbl_upd_status.setStyleSheet("color: #94a3b8; font-size: 11px; border: none; background: transparent;")
        upd_layout.addWidget(self.lbl_upd_status)

        self.upd_progress = QProgressBar()
        self.upd_progress.setFixedHeight(7)
        self.upd_progress.setTextVisible(False)
        self.upd_progress.setRange(0, 100)
        self.upd_progress.setStyleSheet("QProgressBar { background: #27272a; border-radius: 3px; border: none; } QProgressBar::chunk { background: #10b981; border-radius: 3px; }")
        self.upd_progress.hide()
        upd_layout.addWidget(self.upd_progress)

        upd_btns = QHBoxLayout()
        upd_btns.setSpacing(8)

        self.btn_check_update = QPushButton(f" {i18n.t('update_btn_check')}")
        self.btn_check_update.setIcon(get_svg_icon("refresh", color="#ffffff", size=12))
        self.btn_check_update.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_check_update.setFixedHeight(30)
        self.btn_check_update.setStyleSheet("QPushButton { background: #2563eb; color: #fff; border: none; border-radius: 6px; padding: 0 12px; font-size: 11.5px; font-weight: bold; } QPushButton:hover { background: #1d4ed8; }")
        self.btn_check_update.clicked.connect(lambda: self.check_for_updates(silent=False))
        upd_btns.addWidget(self.btn_check_update)

        self.btn_install_update = QPushButton(f" {i18n.t('update_btn_install')}")
        self.btn_install_update.setIcon(get_svg_icon("zip", color="#ffffff", size=12))
        self.btn_install_update.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_install_update.setFixedHeight(30)
        self.btn_install_update.setStyleSheet("QPushButton { background: #10b981; color: #fff; border: none; border-radius: 6px; padding: 0 12px; font-size: 11.5px; font-weight: bold; } QPushButton:hover { background: #059669; }")
        self.btn_install_update.clicked.connect(self._start_install_update)
        self.btn_install_update.hide()
        upd_btns.addWidget(self.btn_install_update)

        self.btn_open_releases = QPushButton(f" {i18n.t('update_btn_releases')}")
        self.btn_open_releases.setIcon(get_svg_icon("globe", color="#38bdf8", size=12))
        self.btn_open_releases.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_open_releases.setFixedHeight(30)
        self.btn_open_releases.setStyleSheet("QPushButton { background: transparent; color: #38bdf8; border: 1px solid rgba(56, 189, 248, 0.4); border-radius: 6px; padding: 0 10px; font-size: 11px; } QPushButton:hover { background: rgba(56, 189, 248, 0.14); }")
        self.btn_open_releases.clicked.connect(self._open_releases_page)
        upd_btns.addWidget(self.btn_open_releases)
        upd_btns.addStretch()
        upd_layout.addLayout(upd_btns)

        self.chk_auto_update = QCheckBox(i18n.t("update_chk_auto"))
        self.chk_auto_update.setChecked(bool(settings.get("auto_check_updates", True)))
        self.chk_auto_update.toggled.connect(lambda v: settings.set("auto_check_updates", v))
        upd_layout.addWidget(self.chk_auto_update)

        layout.addWidget(self.update_box)
        layout.addStretch()
        return w

    def _open_releases_page(self):
        url = (self._latest_update_info or {}).get("release_url") or RELEASES_PAGE_URL
        QDesktopServices.openUrl(QUrl(url))

    def check_for_updates(self, silent=False):
        if self._update_check_worker and self._update_check_worker.isRunning():
            return
        self._silent_update_check = silent
        if not silent:
            self.btn_check_update.setEnabled(False)
            self.btn_install_update.hide()
            self.lbl_upd_status.setText(i18n.t("update_status_checking"))
            self.lbl_upd_status.setStyleSheet("color: #facc15; font-size: 11px; border: none; background: transparent;")

        self._update_check_worker = UpdateCheckWorker()
        self._update_check_worker.check_finished.connect(self._on_update_check_finished)
        self._update_check_worker.start()

    def _on_update_check_finished(self, info):
        self.btn_check_update.setEnabled(True)
        self._latest_update_info = info
        silent = getattr(self, "_silent_update_check", False)
        if info.get("current_version"):
            self.lbl_upd_cur_ver.setText(f"v{info['current_version']}")

        if not info.get("ok"):
            if not silent:
                msg = i18n.t("update_status_error").replace("{err}", str(info.get("error", "")))
                self.lbl_upd_status.setText(msg)
                self.lbl_upd_status.setStyleSheet("color: #ef4444; font-size: 11px; border: none; background: transparent;")
            return

        if info.get("has_update"):
            ver = info.get("latest_version", "")
            pkg = info.get("asset_name") or info.get("pkg_format", "")
            msg = i18n.t("update_status_available").replace("{ver}", f"v{ver}").replace("{pkg}", pkg)
            self.lbl_upd_status.setText(msg)
            self.lbl_upd_status.setStyleSheet("color: #4ade80; font-size: 11.5px; font-weight: bold; border: none; background: transparent;")
            if info.get("asset_url"):
                self.btn_install_update.setText(f" {i18n.t('update_btn_install')} (v{ver})")
                self.btn_install_update.show()
            self.update_available_signal.emit(info)
        else:
            if not silent:
                msg = i18n.t("update_status_uptodate").replace("{ver}", f"v{info.get('current_version', '')}")
                self.lbl_upd_status.setText(msg)
                self.lbl_upd_status.setStyleSheet("color: #4ade80; font-size: 11px; border: none; background: transparent;")

    def _start_install_update(self):
        if self._update_install_worker and self._update_install_worker.isRunning():
            return
        info = self._latest_update_info or {}
        asset_url = info.get("asset_url")
        asset_name = info.get("asset_name")
        pkg_fmt = info.get("pkg_format", "tar.gz")
        if not asset_url or not asset_name:
            self._open_releases_page()
            return

        self.btn_check_update.setEnabled(False)
        self.btn_install_update.setEnabled(False)
        self.upd_progress.setValue(0)
        self.upd_progress.show()
        self.lbl_upd_status.setText(i18n.t("update_status_downloading").replace("{file}", asset_name))
        self.lbl_upd_status.setStyleSheet("color: #38bdf8; font-size: 11px; border: none; background: transparent;")

        self._update_install_worker = UpdateInstallWorker(
            asset_url, asset_name, pkg_fmt, checksum_url=info.get("checksum_url", "")
        )
        self._update_install_worker.progress_changed.connect(self.upd_progress.setValue)
        self._update_install_worker.status_changed.connect(self._on_install_stage_changed)
        self._update_install_worker.install_finished.connect(self._on_install_finished)
        self._update_install_worker.start()

    def _on_install_stage_changed(self, st):
        if st == "verifying":
            self.lbl_upd_status.setText(i18n.t("update_status_verifying"))
            self.lbl_upd_status.setStyleSheet("color: #38bdf8; font-size: 11px; font-weight: bold; border: none; background: transparent;")
        elif st == "installing":
            self.lbl_upd_status.setText(i18n.t("update_status_installing"))
            self.lbl_upd_status.setStyleSheet("color: #facc15; font-size: 11px; font-weight: bold; border: none; background: transparent;")

    def _on_install_finished(self, ok, status_code, detail):
        self.btn_check_update.setEnabled(True)
        self.btn_install_update.setEnabled(True)
        self.upd_progress.hide()

        if ok and status_code == "installed":
            self.lbl_upd_status.setText(i18n.t("update_status_done"))
            self.lbl_upd_status.setStyleSheet("color: #4ade80; font-size: 11.5px; font-weight: bold; border: none; background: transparent;")
            self.btn_install_update.hide()
            QMessageBox.information(self, i18n.t("flyout_update_title"), i18n.t("update_restart_msg"))
        elif ok and status_code == "downloaded":
            self.lbl_upd_status.setText(i18n.t("update_status_downloaded").replace("{path}", detail))
            self.lbl_upd_status.setStyleSheet("color: #4ade80; font-size: 11px; border: none; background: transparent;")
            QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(detail)))
        elif status_code == "cancelled":
            self.lbl_upd_status.setText(i18n.t("update_status_cancelled"))
            self.lbl_upd_status.setStyleSheet("color: #facc15; font-size: 11px; border: none; background: transparent;")
        elif status_code == "checksum_mismatch":
            self.lbl_upd_status.setText(i18n.t("update_checksum_failed").replace("{err}", detail))
            self.lbl_upd_status.setStyleSheet("color: #ef4444; font-size: 11px; font-weight: bold; border: none; background: transparent;")
        else:
            self.lbl_upd_status.setText(i18n.t("update_status_error").replace("{err}", detail))
            self.lbl_upd_status.setStyleSheet("color: #ef4444; font-size: 11px; border: none; background: transparent;")

    def _on_provider_changed(self, idx):
        providers = ["ollama", "lm_studio", "vllm", "llamacpp"]
        p = providers[idx]
        endpoints = settings.get("endpoints", {})
        self.txt_endpoint.setText(endpoints.get(p, ""))
        settings.set("provider", p)
        self._scan_local_models()

    def _scan_local_models(self):
        provider_map = {0: "ollama", 1: "lm_studio", 2: "vllm", 3: "llamacpp"}
        p = provider_map.get(self.cb_provider.currentIndex(), "ollama")
        ep = self.txt_endpoint.text().strip()

        self.btn_scan.setEnabled(False)
        self.btn_scan.setText(i18n.t("flyout_btn_scanning"))
        self.lbl_status.setText(i18n.t("flyout_status_connecting"))
        self.lbl_status.setStyleSheet("color: #facc15; font-size: 12px;")

        if self.worker is not None:
            try:
                self.worker.scan_complete.disconnect(self._on_scan_result)
            except Exception:
                pass
            self._retire_worker(self.worker)

        w = ModelScannerWorker(p, ep, api_key=self.txt_api_key.text().strip())
        w.scan_complete.connect(self._on_scan_result)
        w.finished.connect(lambda worker=w: self._on_retired_worker_done(worker))
        self.worker = w
        w.start()

    def _on_scan_result(self, provider, models, is_online):
        self._last_scan_online = bool(is_online)
        self._last_scan_count = len(models or [])
        self.btn_scan.setEnabled(True)
        self.btn_scan.setText(i18n.t("flyout_btn_scan"))
        self.cb_models.blockSignals(True)
        self.cb_models.clear()

        if is_online:
            online_text = i18n.t("flyout_status_online").replace("{count}", str(len(models)))
            self.lbl_status.setText(online_text)
            self.lbl_status.setStyleSheet("color: #4ade80; font-size: 12px; font-weight: bold;")
            if models:
                self.cb_models.addItems(models)
                saved_model = settings.get("selected_model", "")
                if saved_model in models:
                    self.cb_models.setCurrentText(saved_model)
                else:
                    self.cb_models.setCurrentIndex(0)
                    settings.set("selected_model", models[0])
            else:
                self.cb_models.addItem(i18n.t("flyout_server_no_models"), "__placeholder__")
        else:
            self.lbl_status.setText(i18n.t("flyout_status_server_down"))
            self.lbl_status.setStyleSheet("color: #ef4444; font-size: 12px;")
            self.cb_models.addItem(i18n.t("flyout_conn_failed"), "__placeholder__")
        self.cb_models.blockSignals(False)

        main_w = self.window()
        if hasattr(main_w, "chat_panel") and hasattr(main_w.chat_panel, "sync_server_status"):
            main_w.chat_panel.sync_server_status(models, is_online)

    def toggle_menu(self, target_pos):
        if self.isVisible():
            self.hide_menu()
        else:
            self.show_menu(target_pos)

    def show_menu(self, target_pos):
        if self.parentWidget():
            avail_h = self.parentWidget().height() - target_pos.y() - 16
            self.setFixedSize(680, max(520, min(720, avail_h)))
        self.move(target_pos.x() - 15, target_pos.y())
        self.show()
        self.raise_()
        self.anim.stop()
        self.anim.setStartValue(QPoint(target_pos.x() - 30, target_pos.y()))
        self.anim.setEndValue(target_pos)
        self.anim.start()

    def hide_menu(self):
        self.hide()
        self.closed.emit()
