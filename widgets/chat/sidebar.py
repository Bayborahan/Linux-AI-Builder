import os
import json
import time
import hashlib
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QScrollArea, QFrame, QFileDialog, QMessageBox, QSizePolicy, QMenu
)
from PyQt6.QtCore import Qt, QTimer, QEvent, QSize, QPoint
from ui.icons import get_svg_icon
from core.settings_manager import settings, ModelScannerWorker
from core.i18n import i18n
from core.diagnostics import ProjectDiagnosticsEngine
from core.agent_engine import AutonomousAgentWorker
from widgets.chat.cards import (
    AgentExecutionTraceCard, MessageBubble, ErrorAlertCard, LiveFloatingThoughtBar
)
from widgets.chat.input_box import ExpandingInputTextEdit

CHAT_HISTORY_FILE = os.path.expanduser("~/.config/ai-builder-qt6/chat_history.json")
CHAT_HISTORY_DIR = os.path.expanduser("~/.config/ai-builder-qt6/chats")


class ChatMessagesContainer(QWidget):
    """QScrollArea içinde word-wrap kartların gerçek yüksekliğini viewport genişliğinde tam hesaplar.

    Böylece uzun sohbetlerde kartlar daralıp yazıyı kesmez ve altta hayalet boşluk oluşmaz.
    """
    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        lay = self.layout()
        if lay and width > 20:
            h = lay.heightForWidth(width)
            if h > 0:
                return h
        return super().sizeHint().height()

    def sizeHint(self):
        w = self.width()
        if w <= 20 and self.parentWidget():
            w = self.parentWidget().width()
        if w > 20:
            return QSize(w, self.heightForWidth(w))
        return super().sizeHint()

    def minimumSizeHint(self):
        w = self.width()
        if w <= 20 and self.parentWidget():
            w = self.parentWidget().width()
        if w > 20:
            return QSize(0, self.heightForWidth(w))
        s = super().minimumSizeHint()
        return QSize(0, s.height())


class ChatSidebarWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("chatSidebar")
        self.setMinimumWidth(180)

        self.agent_worker = None
        self._retired_workers = []
        self.current_trace_card = None
        self.current_assistant_bubble = None
        self.attached_files = []
        self.auto_heal_attempts = 0
        self._last_handled_error = ""
        self.chat_items = []
        self.user_scrolled_up = False
        self._programmatic_scroll = False
        self._last_used_tokens = 0
        self._last_file_count = 0

        self.cached_models = []
        self.is_model_server_online = False
        self._quick_scanner = None

        last_proj = settings.get("last_project_path", "")
        self.current_project_dir = os.path.abspath(last_proj) if (last_proj and os.path.exists(last_proj)) else ""

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(6)

        # ÜST MODEL & TELEMETRİ ÇUBUĞU
        self.status_bar = QWidget()
        self.status_bar.setObjectName("chatStatusBar")
        self.status_bar.setMinimumWidth(0)
        sb_vlayout = QVBoxLayout(self.status_bar)
        sb_vlayout.setContentsMargins(8, 5, 8, 5)
        sb_vlayout.setSpacing(3)

        sb_top = QHBoxLayout()
        sb_top.setContentsMargins(0, 0, 0, 0)
        sb_top.setSpacing(4)

        self.lbl_server_dot = QLabel("●")
        self.lbl_server_dot.setFixedWidth(12)
        self.lbl_server_dot.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_server_dot.setToolTip(i18n.t("server_health_checking"))
        self.lbl_server_dot.setStyleSheet("color: #facc15; font-size: 11px; border: none; background: transparent;")
        sb_top.addWidget(self.lbl_server_dot)

        cur_model = settings.get_active_model() or "Model"
        self.btn_model_switcher = QPushButton(f"{cur_model} ▾")
        self.btn_model_switcher.setMinimumWidth(0)
        self.btn_model_switcher.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_model_switcher.setToolTip(i18n.t("flyout_active_model"))
        self.btn_model_switcher.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.btn_model_switcher.setStyleSheet("""
            QPushButton {
                text-align: left;
                border: none;
                background: transparent;
                font-size: 11px;
                font-weight: bold;
                color: #38bdf8;
                padding: 1px 4px;
                border-radius: 4px;
            }
            QPushButton:hover { background: rgba(56, 189, 248, 0.14); }
        """)
        self.btn_model_switcher.clicked.connect(self._show_quick_model_menu)
        sb_top.addWidget(self.btn_model_switcher, 1)

        self.lbl_token_hud = QLabel("0 t/s")
        self.lbl_token_hud.setStyleSheet("font-family: monospace; font-size: 9.5px; color: #4ade80; background: rgba(0,0,0,0.25); padding: 2px 5px; border-radius: 3px; border: none;")
        sb_top.addWidget(self.lbl_token_hud)

        self.btn_new_project_chat = QPushButton()
        self.btn_new_project_chat.setFixedSize(20, 20)
        self.btn_new_project_chat.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_new_project_chat.setToolTip(i18n.t("chat_new_project_tooltip"))
        self.btn_new_project_chat.setIcon(get_svg_icon("folder_new", color="#38bdf8", size=12))
        self.btn_new_project_chat.setStyleSheet("QPushButton { background: transparent; border: none; border-radius: 3px; } QPushButton:hover { background: rgba(56,189,248,0.2); }")
        self.btn_new_project_chat.clicked.connect(self.start_new_project_session)
        sb_top.addWidget(self.btn_new_project_chat)

        self.btn_clear_chat = QPushButton()
        self.btn_clear_chat.setFixedSize(20, 20)
        self.btn_clear_chat.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_clear_chat.setToolTip(i18n.t("chat_clear_title"))
        self.btn_clear_chat.setIcon(get_svg_icon("trash", color="#a1a1aa", size=12))
        self.btn_clear_chat.setStyleSheet("QPushButton { background: transparent; border: none; border-radius: 3px; } QPushButton:hover { background: rgba(125,125,125,0.25); }")
        self.btn_clear_chat.clicked.connect(self.clear_all_chat)
        sb_top.addWidget(self.btn_clear_chat)
        sb_vlayout.addLayout(sb_top)

        sb_bottom = QHBoxLayout()
        sb_bottom.setContentsMargins(0, 0, 0, 0)
        sb_bottom.setSpacing(4)

        self.lbl_live_activity = QLabel(i18n.t("chat_process_ready"))
        self.lbl_live_activity.setMinimumWidth(0)
        self.lbl_live_activity.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.lbl_live_activity.setStyleSheet("color: #94a3b8; font-size: 9.5px; font-family: monospace; border: none; background: transparent;")
        sb_bottom.addWidget(self.lbl_live_activity, 1)

        self.lbl_context_hud = QLabel(i18n.t("chat_ctx_badge").replace("{tok}", "0").replace("{files}", "0"))
        self.lbl_context_hud.setStyleSheet("font-family: monospace; font-size: 9px; color: #c084fc; background: rgba(0,0,0,0.25); padding: 1px 5px; border-radius: 3px; border: none;")
        sb_bottom.addWidget(self.lbl_context_hud)
        sb_vlayout.addLayout(sb_bottom)

        layout.addWidget(self.status_bar)

        # SOHBET MESAJLARI VE KARTLAR ALANI
        self.scroll_container = QWidget()
        self.scroll_container.setMinimumWidth(0)
        sc_layout = QVBoxLayout(self.scroll_container)
        sc_layout.setContentsMargins(0, 0, 0, 0)
        sc_layout.setSpacing(0)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setStyleSheet("QScrollArea { border: none; background: transparent; }")

        self.messages_container = ChatMessagesContainer()
        self.messages_container.setMinimumWidth(0)
        self.messages_container.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        self.messages_layout = QVBoxLayout(self.messages_container)
        self.messages_layout.setContentsMargins(2, 4, 4, 10)
        self.messages_layout.setSpacing(8)
        self.scroll.setWidget(self.messages_container)
        self.scroll.viewport().installEventFilter(self)
        sc_layout.addWidget(self.scroll, 1)

        self._relayout_timer = QTimer(self)
        self._relayout_timer.setSingleShot(True)
        self._relayout_timer.setInterval(16)
        self._relayout_timer.timeout.connect(self._do_relayout_messages)

        self._scroll_timer = QTimer(self)
        self._scroll_timer.setSingleShot(True)
        self._scroll_timer.setInterval(24)
        self._scroll_timer.timeout.connect(self._do_scroll_bottom)

        vbar = self.scroll.verticalScrollBar()
        vbar.valueChanged.connect(self._on_scroll_changed)
        vbar.rangeChanged.connect(self._on_scroll_range_changed)

        self.btn_jump_bottom = QPushButton(i18n.t("chat_jump_bottom"))
        self.btn_jump_bottom.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_jump_bottom.setStyleSheet("""
            QPushButton { background: #2563eb; color: #fff; font-size: 10px; font-weight: bold; border-radius: 10px; padding: 2px 8px; border: 1px solid #38bdf8; }
            QPushButton:hover { background: #1d4ed8; }
        """)
        self.btn_jump_bottom.clicked.connect(lambda: self._scroll_to_bottom(force=True))
        self.btn_jump_bottom.hide()
        sc_layout.addWidget(self.btn_jump_bottom, alignment=Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.scroll_container, 1)

        # CANLI DÜŞÜNCE PENCERESİ
        self.live_thought_dock = LiveFloatingThoughtBar(self)
        layout.addWidget(self.live_thought_dock)

        # EKLENEN DOSYALAR ÇUBUĞU
        self.attachments_bar = QWidget()
        self.attachments_bar.hide()
        self.att_layout = QHBoxLayout(self.attachments_bar)
        self.att_layout.setContentsMargins(2, 2, 2, 2)
        self.att_layout.setSpacing(4)
        layout.addWidget(self.attachments_bar)

        # KULLANICI GİRİŞ ALANI
        self.input_container = QWidget()
        self.input_container.setObjectName("chatInputContainer")
        self.input_container.setMinimumWidth(0)
        ic_layout = QHBoxLayout(self.input_container)
        ic_layout.setContentsMargins(3, 2, 3, 2)
        ic_layout.setSpacing(3)

        self.btn_attach = QPushButton()
        self.btn_attach.setFixedSize(24, 24)
        self.btn_attach.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_attach.setIcon(get_svg_icon("paperclip", color="#94a3b8", size=14))
        self.btn_attach.setStyleSheet("QPushButton { background: transparent; border: none; border-radius: 4px; } QPushButton:hover { background: rgba(125,125,125,0.2); }")
        self.btn_attach.clicked.connect(self._on_attach_clicked)
        ic_layout.addWidget(self.btn_attach)

        self.txt_input = ExpandingInputTextEdit()
        self.txt_input.setMinimumWidth(0)
        self.txt_input.setPlaceholderText(i18n.t("chat_placeholder"))
        self.txt_input.submit_requested.connect(self.send_message)
        self.txt_input.files_dropped.connect(self._on_files_dropped)
        self.txt_input.image_pasted.connect(self._on_image_pasted)
        ic_layout.addWidget(self.txt_input, 1)

        self.btn_send = QPushButton()
        self.btn_send.setFixedSize(26, 26)
        self.btn_send.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_send.setIcon(get_svg_icon("play", color="#ffffff", size=12))
        self.btn_send.setStyleSheet("background: #2563eb; border: none; border-radius: 5px;")
        self.btn_send.clicked.connect(self.send_message)
        ic_layout.addWidget(self.btn_send)

        self.btn_stop = QPushButton("■")
        self.btn_stop.setFixedSize(26, 26)
        self.btn_stop.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_stop.setStyleSheet("background: #ef4444; color: #fff; font-weight: bold; border: none; border-radius: 5px;")
        self.btn_stop.clicked.connect(self.abort_generation)
        self.btn_stop.hide()
        ic_layout.addWidget(self.btn_stop)

        layout.addWidget(self.input_container)

        QTimer.singleShot(200, self._load_chat_history)
        QTimer.singleShot(700, self._scan_models_silently)
        self._health_timer = QTimer(self)
        self._health_timer.setInterval(20000)
        self._health_timer.timeout.connect(self._periodic_health_check)
        self._health_timer.start()
        i18n.language_changed.connect(self.retranslate_ui)
        settings.font_sizes_changed.connect(self._on_font_sizes_changed)

    # =========================================================================
    # HIZLI MODEL DEĞİŞTİRİCİ (SOL ÜST MENÜ)
    # =========================================================================
    def _scan_models_silently(self, reopen_menu=False):
        if self._quick_scanner and self._quick_scanner.isRunning():
            return
        provider = settings.get("provider", "lm_studio")
        endpoint = settings.get_active_endpoint()
        self._reopen_after_scan = reopen_menu
        self._quick_scanner = ModelScannerWorker(provider, endpoint)
        self._quick_scanner.scan_complete.connect(self._on_quick_scan_done)
        self._quick_scanner.start()

    def _periodic_health_check(self):
        if not self.isVisible():
            return
        if self.agent_worker is not None and self.agent_worker.isRunning():
            return
        self._scan_models_silently(reopen_menu=False)

    def sync_server_status(self, models, is_online):
        self.is_model_server_online = bool(is_online)
        if models is not None:
            self.cached_models = list(models)
        ep = settings.get_active_endpoint()
        if is_online:
            self.lbl_server_dot.setStyleSheet("color: #4ade80; font-size: 11px; border: none; background: transparent;")
            tip = i18n.t("server_health_online").replace("{ep}", ep).replace("{count}", str(len(self.cached_models)))
            self.lbl_server_dot.setToolTip(tip)
        else:
            self.lbl_server_dot.setStyleSheet("color: #ef4444; font-size: 11px; border: none; background: transparent;")
            tip = i18n.t("server_health_offline").replace("{ep}", ep)
            self.lbl_server_dot.setToolTip(tip)

    def _on_quick_scan_done(self, provider, models, is_online):
        self.sync_server_status(models, is_online)
        if is_online and models and not settings.get_active_model():
            settings.set("selected_model", models[0])
            self.update_model_hud()
        if getattr(self, "_reopen_after_scan", False):
            self._reopen_after_scan = False
            self._show_quick_model_menu()

    def start_new_project_session(self):
        if self.agent_worker is not None and self.agent_worker.isRunning():
            self.abort_generation()
        self._save_chat_history()

        main_win = self.window()
        workspace = getattr(main_win, "workspace", None)
        if workspace and hasattr(workspace, "file_explorer"):
            workspace.file_explorer.close_current_project()

        self.current_project_dir = ""
        for w in list(self.chat_items):
            self.messages_layout.removeWidget(w)
            w.deleteLater()
        self.chat_items.clear()
        self.current_trace_card = None
        self.current_assistant_bubble = None
        self.auto_heal_attempts = 0
        self._last_handled_error = ""
        self.attached_files = []
        self._refresh_attachments_ui()
        self._update_context_hud(0, 0)
        self._update_live_status_text(i18n.t("chat_new_project_ready"))
        self.txt_input.clear()
        self.txt_input.setFocus()
        self._sync_container_width()

    def _show_quick_model_menu(self):
        menu = QMenu(self)
        cur_model = settings.get_active_model()

        if self.cached_models:
            for m_name in self.cached_models:
                prefix = "✓ " if m_name == cur_model else "   "
                act = menu.addAction(f"{prefix}{m_name}")
                act.triggered.connect(lambda _, mn=m_name: self._select_quick_model(mn))
        else:
            empty_act = menu.addAction(i18n.t("model_menu_no_models"))
            empty_act.setEnabled(False)

        menu.addSeparator()
        act_refresh = menu.addAction(f"🔄 {i18n.t('model_menu_refresh')}")
        act_refresh.triggered.connect(lambda: self._scan_models_silently(reopen_menu=True))

        act_settings = menu.addAction(f"⚙️ {i18n.t('model_menu_settings')}")
        act_settings.triggered.connect(self._open_model_settings)

        pos = self.btn_model_switcher.mapToGlobal(QPoint(0, self.btn_model_switcher.height() + 4))
        menu.exec(pos)

    def _select_quick_model(self, model_name):
        settings.set("selected_model", model_name)
        self.update_model_hud()
        main_win = self.window()
        if hasattr(main_win, "flyout_menu") and hasattr(main_win.flyout_menu, "cb_models"):
            cb = main_win.flyout_menu.cb_models
            cb.blockSignals(True)
            if cb.findText(model_name) == -1:
                cb.addItem(model_name)
            cb.setCurrentText(model_name)
            cb.blockSignals(False)

    def _open_model_settings(self):
        main_win = self.window()
        if hasattr(main_win, "_toggle_flyout_menu"):
            if not main_win.flyout_menu.isVisible():
                main_win._toggle_flyout_menu()
            main_win.flyout_menu._on_category_hover(1)

    # =========================================================================
    # PROJE BAZLI SOHBET GEÇMİŞİ
    # =========================================================================
    def _get_history_file_path(self, project_dir=None):
        p_dir = project_dir if project_dir is not None else self.current_project_dir
        if p_dir and os.path.exists(p_dir):
            norm = os.path.abspath(p_dir)
            slug = hashlib.md5(norm.encode("utf-8")).hexdigest()[:12]
            os.makedirs(CHAT_HISTORY_DIR, exist_ok=True)
            return os.path.join(CHAT_HISTORY_DIR, f"chat_{slug}.json")
        return CHAT_HISTORY_FILE

    def switch_project_history(self, project_dir):
        new_dir = os.path.abspath(project_dir) if (project_dir and os.path.exists(project_dir)) else ""
        if new_dir == self.current_project_dir:
            return

        # Ajan aktifken klasör adı değiştiyse (initialize_project) sohbeti silme, yeni proje dosyasına taşı
        if self.agent_worker is not None and self.agent_worker.isRunning():
            self.current_project_dir = new_dir
            self._save_chat_history()
            return

        self._save_chat_history()
        self.current_project_dir = new_dir

        for w in list(self.chat_items):
            self.messages_layout.removeWidget(w)
            w.deleteLater()
        self.chat_items.clear()
        self.current_trace_card = None
        self.current_assistant_bubble = None
        self.auto_heal_attempts = 0
        self._last_handled_error = ""
        self._load_chat_history()

    def cleanup_workers(self):
        if hasattr(self, "_health_timer") and self._health_timer:
            self._health_timer.stop()
        if self._quick_scanner and self._quick_scanner.isRunning():
            self._quick_scanner.wait(800)
        if self.agent_worker and self.agent_worker.isRunning():
            self.agent_worker.abort()
            self.agent_worker.wait(1500)
        for w in list(self._retired_workers):
            if w.isRunning():
                if hasattr(w, "abort"):
                    w.abort()
                w.wait(800)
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
        if w is not self.agent_worker and w is not self._quick_scanner:
            w.deleteLater()

    def _update_context_hud(self, used_tokens, file_count):
        self._last_used_tokens = used_tokens
        self._last_file_count = file_count
        used_k = round(used_tokens / 1000, 1)
        badge_txt = i18n.t("chat_ctx_badge").replace("{tok}", str(used_k)).replace("{files}", str(file_count))
        self.lbl_context_hud.setText(badge_txt)

    def _update_live_status_text(self, status_text):
        self.lbl_live_activity.setText(status_text)
        is_light = (settings.get_effective_theme() == "light")
        if "⏳" in status_text:
            col = "#b45309" if is_light else "#facc15"
            self.lbl_live_activity.setStyleSheet(f"color: {col}; font-size: 9.5px; font-weight: bold; font-family: monospace; border: none; background: transparent;")
        elif "✍️" in status_text or "⚡" in status_text:
            col = "#0284c7" if is_light else "#38bdf8"
            self.lbl_live_activity.setStyleSheet(f"color: {col}; font-size: 9.5px; font-weight: bold; font-family: monospace; border: none; background: transparent;")
        else:
            col = "#475569" if is_light else "#94a3b8"
            self.lbl_live_activity.setStyleSheet(f"color: {col}; font-size: 9.5px; font-family: monospace; border: none; background: transparent;")

    def eventFilter(self, obj, event):
        if obj == self.scroll.viewport():
            if event.type() == QEvent.Type.Resize:
                self._sync_container_width()
            elif event.type() == QEvent.Type.Wheel:
                vbar = self.scroll.verticalScrollBar()
                if event.angleDelta().y() > 0 and vbar.maximum() > 0:
                    self.user_scrolled_up = True
                    self.btn_jump_bottom.setVisible(self.agent_worker is not None and self.agent_worker.isRunning())
        return super().eventFilter(obj, event)

    def _sync_container_width(self):
        self._do_relayout_messages()

    def _schedule_relayout(self):
        if not self._relayout_timer.isActive():
            self._relayout_timer.start()

    def _do_relayout_messages(self):
        vw = self.scroll.viewport().width()
        if vw <= 20:
            return
        self.messages_container.setMinimumHeight(0)
        self.messages_container.setMaximumHeight(16777215)
        self.messages_layout.invalidate()
        self.messages_layout.activate()
        h = self.messages_container.heightForWidth(vw)
        if h > 0:
            self.messages_container.setFixedHeight(h)
        self.messages_container.updateGeometry()
        if not self.user_scrolled_up and not self._scroll_timer.isActive():
            self._scroll_timer.start()

    def _do_scroll_bottom(self):
        if self.user_scrolled_up:
            return
        self._programmatic_scroll = True
        vbar = self.scroll.verticalScrollBar()
        vbar.setValue(vbar.maximum())
        self._programmatic_scroll = False

    def set_chat_font_size(self, size):
        if hasattr(self, "txt_input") and hasattr(self.txt_input, "set_font_size"):
            self.txt_input.set_font_size(size)
        if hasattr(self, "live_thought_dock"):
            self.live_thought_dock.set_font_size(size)
        for item in self.chat_items:
            if hasattr(item, "set_font_size"):
                item.set_font_size(size)
        self._sync_container_width()

    def update_ui_theme(self, theme_mode):
        is_light = (theme_mode == "light")
        bg_main = "#f1f5f9" if is_light else "#1e1e1e"
        txt_col = "#0f172a" if is_light else "#e2e8f0"
        accent = "#0284c7" if is_light else "#38bdf8"
        badge_bg = "#e2e8f0" if is_light else "rgba(0,0,0,0.25)"
        tok_col = "#059669" if is_light else "#4ade80"
        ctx_col = "#7c3aed" if is_light else "#c084fc"

        self.setStyleSheet(f"QWidget#chatSidebar {{ background-color: {bg_main}; }}")
        self.scroll.setStyleSheet(f"QScrollArea {{ border: none; background-color: {bg_main}; }} QScrollArea > QWidget > QWidget {{ background-color: {bg_main}; }}")
        self.messages_container.setStyleSheet(f"background-color: {bg_main};")
        self.lbl_token_hud.setStyleSheet(f"font-family: monospace; font-size: 9.5px; color: {tok_col}; background: {badge_bg}; padding: 2px 5px; border-radius: 3px; border: none;")
        self.lbl_context_hud.setStyleSheet(f"font-family: monospace; font-size: 9px; color: {ctx_col}; background: {badge_bg}; padding: 1px 5px; border-radius: 3px; border: none;")
        self.btn_model_switcher.setStyleSheet(f"""
            QPushButton {{
                text-align: left; border: none; background: transparent;
                font-size: 11px; font-weight: bold; color: {accent};
                padding: 1px 4px; border-radius: 4px;
            }}
            QPushButton:hover {{ background: rgba(56, 189, 248, 0.14); }}
        """)
        self.txt_input.setStyleSheet(f"background: transparent; border: none; color: {txt_col}; font-size: {self.txt_input.font_size}px; padding: 4px;")
        if hasattr(self.txt_input, "update_ui_theme"):
            self.txt_input.update_ui_theme(theme_mode)
        self._update_live_status_text(self.lbl_live_activity.text())
        self._refresh_attachments_ui()
        if hasattr(self, "live_thought_dock"):
            self.live_thought_dock.update_ui_theme(theme_mode)
        for item in self.chat_items:
            if hasattr(item, "update_ui_theme"):
                item.update_ui_theme(theme_mode)

    def _on_font_sizes_changed(self):
        size = settings.get("font_size_chat", 13)
        self.set_chat_font_size(size)

    def retranslate_ui(self):
        self.btn_clear_chat.setToolTip(i18n.t("chat_clear_title"))
        self.btn_new_project_chat.setToolTip(i18n.t("chat_new_project_tooltip"))
        self.btn_model_switcher.setToolTip(i18n.t("flyout_active_model"))
        self.btn_jump_bottom.setText(i18n.t("chat_jump_bottom"))
        self.txt_input.setPlaceholderText(i18n.t("chat_placeholder"))
        self.sync_server_status(self.cached_models, self.is_model_server_online)
        if self.agent_worker is None or not self.agent_worker.isRunning():
            self.lbl_live_activity.setText(i18n.t("chat_process_ready"))
        self._update_context_hud(self._last_used_tokens, self._last_file_count)
        if hasattr(self, "live_thought_dock"):
            self.live_thought_dock.retranslate_ui()
        for item in self.chat_items:
            if hasattr(item, "retranslate_ui"):
                item.retranslate_ui()
        self._sync_container_width()

    def _on_scroll_range_changed(self, min_val, max_val):
        if not self.user_scrolled_up:
            self._programmatic_scroll = True
            self.scroll.verticalScrollBar().setValue(max_val)
            self._programmatic_scroll = False

    def _on_scroll_changed(self, value):
        if self._programmatic_scroll:
            return
        vbar = self.scroll.verticalScrollBar()
        if vbar.maximum() - value <= 15:
            self.user_scrolled_up = False
            self.btn_jump_bottom.hide()
        elif vbar.isSliderDown():
            self.user_scrolled_up = True
            self.btn_jump_bottom.setVisible(self.agent_worker is not None and self.agent_worker.isRunning())

    def _scroll_to_bottom(self, force=False):
        if force:
            self.user_scrolled_up = False
            self.btn_jump_bottom.hide()
        self._schedule_relayout()
        if not self.user_scrolled_up:
            self._scroll_timer.start()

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
        self.messages_layout.addWidget(card)
        card.show()
        self._scroll_to_bottom(force=True)
        self._save_chat_history()

        if settings.get("agent_auto_healing", True) and (self.agent_worker is None or not self.agent_worker.isRunning()):
            if self.auto_heal_attempts < 2:
                self.auto_heal_attempts += 1
                if i18n.current_lang == "en":
                    prompt = f"Automated Diagnostics Result: The following error occurred, please fix the project:\n```text\n{error_list[0]}\n```"
                else:
                    prompt = f"Otomatik Teşhis Sonucu: Aşağıdaki hatalar oluştu, projeyi düzelt:\n```text\n{error_list[0]}\n```"
                QTimer.singleShot(800, lambda p=prompt: self.start_healing(p, is_auto_heal=True))

    def start_healing(self, prompt_text, is_auto_heal=False):
        if self.agent_worker is not None and self.agent_worker.isRunning():
            return
        self.txt_input.setText(prompt_text)
        self.send_message(is_auto_heal=is_auto_heal)

    def _save_chat_history(self):
        items_data = []
        for w in self.chat_items:
            try:
                if isinstance(w, MessageBubble):
                    items_data.append({"type": w.role, "text": w.content_lbl.text(), "time": getattr(w, "timestamp", "")})
            except Exception:
                pass
        history_path = self._get_history_file_path()
        try:
            os.makedirs(os.path.dirname(history_path), exist_ok=True)
            with open(history_path, "w", encoding="utf-8") as f:
                json.dump(items_data, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    def _load_chat_history(self):
        history_path = self._get_history_file_path()
        if not os.path.exists(history_path):
            return
        try:
            with open(history_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, list):
                return
            chat_font = settings.get("font_size_chat", 13)
            for item in data:
                t = item.get("type")
                if t in ("user", "assistant"):
                    raw_txt = item.get("text", "")
                    from core.code_parser import HybridCodeParser
                    clean_txt = HybridCodeParser.strip_tools_and_code_for_chat(raw_txt) if t == "assistant" else raw_txt
                    if not clean_txt and t == "assistant":
                        continue
                    b = MessageBubble(t, clean_txt, timestamp=item.get("time", ""), font_size=chat_font)
                    b.delete_requested.connect(self._delete_chat_widget)
                    self.chat_items.append(b)
                    self.messages_layout.addWidget(b)
            self._scroll_to_bottom(force=True)
        except Exception as e:
            print("Sohbet geçmişi yüklenemedi:", e)

    def _delete_chat_widget(self, widget):
        if widget is self.current_trace_card:
            self.current_trace_card = None
        if widget is self.current_assistant_bubble:
            self.current_assistant_bubble = None
        if widget in self.chat_items:
            self.chat_items.remove(widget)
        self.messages_layout.removeWidget(widget)
        widget.deleteLater()
        self._sync_container_width()
        self._save_chat_history()

    def clear_all_chat(self):
        reply = QMessageBox.question(
            self, i18n.t("chat_clear_title"),
            i18n.t("chat_clear_msg"),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        if reply == QMessageBox.StandardButton.Yes:
            if self.agent_worker is not None and self.agent_worker.isRunning():
                self.abort_generation()
            for w in list(self.chat_items):
                self.messages_layout.removeWidget(w)
                w.deleteLater()
            self.chat_items.clear()
            self.current_trace_card = None
            self.current_assistant_bubble = None
            self._sync_container_width()
            self._save_chat_history()

    def update_model_hud(self):
        m_name = settings.get_active_model() or "Model"
        self.btn_model_switcher.setText(f"{m_name} ▾")

    def _derive_project_name(self, text):
        return f"workspace-pending-{int(time.time()) % 10000}"

    def _on_attach_clicked(self):
        title = "Select Files" if i18n.current_lang == "en" else "Dosya Seç"
        flt = "All Files (*)" if i18n.current_lang == "en" else "Tüm Dosyalar (*)"
        files, _ = QFileDialog.getOpenFileNames(self, title, "", flt)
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
        is_light = (settings.get_effective_theme() == "light")
        chip_bg = "#e0f2fe" if is_light else "#18181b"
        chip_fg = "#0369a1" if is_light else "#38bdf8"
        for f in self.attached_files:
            fname = os.path.basename(f)
            chip = QFrame()
            chip.setStyleSheet(f"background: {chip_bg}; border: 1px solid {chip_fg}; border-radius: 6px; padding: 2px 6px;")
            c_layout = QHBoxLayout(chip)
            c_layout.setContentsMargins(4, 2, 4, 2)
            c_layout.setSpacing(4)

            lbl = QLabel(f"📎 {fname}")
            lbl.setStyleSheet(f"color: {chip_fg}; font-size: 10px; border: none; background: transparent;")
            c_layout.addWidget(lbl)

            btn_del = QPushButton()
            btn_del.setFixedSize(14, 14)
            btn_del.setIcon(get_svg_icon("x", color="#ef4444", size=9))
            btn_del.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_del.setStyleSheet("background: transparent; border: none;")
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
        pending_tools = []
        for w in self.chat_items:
            if isinstance(w, AgentExecutionTraceCard):
                if hasattr(w, "get_completed_tool_summary"):
                    pending_tools = w.get_completed_tool_summary()
            elif isinstance(w, MessageBubble):
                txt = w.content_lbl.text().strip()
                if txt:
                    if w.role == "assistant" and pending_tools:
                        summary = ", ".join(pending_tools)
                        txt = f"[Executed tools in this turn: {summary}]\n{txt}"
                    history.append({"role": w.role, "content": txt})
                pending_tools = []
        return history

    def _on_project_dir_changed(self, old_dir, new_dir):
        main_win = self.window()
        workspace = getattr(main_win, "workspace", None)
        if workspace and new_dir and os.path.exists(new_dir):
            self.current_project_dir = os.path.abspath(new_dir)
            self._save_chat_history()
            workspace.editor_tabs.remap_workspace_paths(old_dir, new_dir)
            workspace.file_explorer.set_root_directory(new_dir, trigger_sync=True)

    @staticmethod
    def _safe_workspace_path(project_dir, rel_path):
        if not project_dir or not rel_path:
            return None
        ws_real = os.path.realpath(project_dir)
        clean = str(rel_path).strip().replace("\\", "/").lstrip("/")
        cand_real = os.path.realpath(os.path.join(ws_real, clean))
        try:
            if os.path.commonpath([ws_real, cand_real]) != ws_real:
                return None
        except ValueError:
            return None
        return cand_real

    def _on_command_confirm_requested(self, req_id, kind, detail):
        worker = self.agent_worker
        if not worker:
            return
        title = i18n.t("confirm_pkg_title") if kind == "install_package" else i18n.t("confirm_cmd_title")
        msg_tpl = i18n.t("confirm_pkg_msg") if kind == "install_package" else i18n.t("confirm_cmd_msg")
        reply = QMessageBox.question(
            self,
            title,
            msg_tpl.replace("{cmd}", detail),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        worker.resolve_command_confirmation(req_id, reply == QMessageBox.StandardButton.Yes)

    def _on_preview_js_requested(self, req_id, js_code):
        worker = self.agent_worker
        if not worker:
            return
        main_win = self.window()
        workspace = getattr(main_win, "workspace", None)
        web_engine = getattr(workspace, "web_engine", None) if workspace else None
        if web_engine and getattr(workspace, "current_loaded_url", ""):
            try:
                web_engine.page().runJavaScript(
                    js_code,
                    lambda result, w=worker, rid=req_id: w.resolve_preview_js(rid, result),
                )
                return
            except Exception:
                pass
        worker.resolve_preview_js(req_id, None)

    def _on_preview_screenshot_requested(self, req_id):
        worker = self.agent_worker
        if not worker:
            return
        main_win = self.window()
        workspace = getattr(main_win, "workspace", None)
        snap_path = None
        if workspace:
            try:
                snap_dir = os.path.expanduser("~/.cache/linux-ai-builder/previews")
                os.makedirs(snap_dir, mode=0o700, exist_ok=True)
                out_file = os.path.join(snap_dir, f"agent_snap_{int(time.time() * 1000)}.png")
                saved = False
                if getattr(workspace, "preview_mode", "web") == "native" and hasattr(workspace, "native_preview"):
                    saved = bool(workspace.native_preview.capture_snapshot(out_file))
                elif hasattr(workspace, "web_engine") and workspace.web_engine.isVisible():
                    pix = workspace.web_engine.grab()
                    if not pix.isNull():
                        saved = bool(pix.save(out_file, "PNG"))
                if saved and os.path.isfile(out_file) and os.path.getsize(out_file) > 0:
                    snap_path = out_file
            except Exception:
                snap_path = None
        worker.resolve_preview_screenshot(req_id, snap_path)

    def _on_file_creation_started(self, rel_path):
        main_win = self.window()
        workspace = getattr(main_win, "workspace", None)
        if workspace and rel_path:
            p_dir = workspace.file_explorer.current_project_dir
            full_path = self._safe_workspace_path(p_dir, rel_path)
            if not full_path:
                return
            os.makedirs(os.path.dirname(full_path), exist_ok=True)
            if not os.path.exists(full_path):
                with open(full_path, "w", encoding="utf-8") as f:
                    f.write("")
            workspace.file_explorer.refresh_tree()

            if not workspace.center_widget.isVisible() and not workspace.is_split_view:
                workspace.set_active_tab("code")
                if hasattr(main_win, "segmented_tabs"):
                    main_win.segmented_tabs.set_current_index(0)
            if workspace.editor_tabs.user_is_scrolled_up:
                workspace.editor_tabs._register_tab_quietly(full_path)
            else:
                workspace.editor_tabs.open_file(full_path, user_initiated=False)

    def _on_live_code_stream(self, rel_path, partial_code):
        main_win = self.window()
        workspace = getattr(main_win, "workspace", None)
        if workspace and rel_path:
            p_dir = workspace.file_explorer.current_project_dir
            full_path = self._safe_workspace_path(p_dir, rel_path)
            if not full_path:
                return
            workspace.editor_tabs.update_live_stream_content(full_path, partial_code)

    def _on_live_edit_started(self, rel_path, search_str):
        main_win = self.window()
        workspace = getattr(main_win, "workspace", None)
        if workspace and rel_path:
            p_dir = workspace.file_explorer.current_project_dir
            full_path = self._safe_workspace_path(p_dir, rel_path)
            if not full_path:
                return
            if not workspace.center_widget.isVisible() and not workspace.is_split_view:
                workspace.set_active_tab("code")
                if hasattr(main_win, "segmented_tabs"):
                    main_win.segmented_tabs.set_current_index(0)
            workspace.editor_tabs.on_live_edit_started(full_path, search_str)

    def _on_live_edit_stream(self, rel_path, search_str, partial_replace):
        main_win = self.window()
        workspace = getattr(main_win, "workspace", None)
        if workspace and rel_path:
            p_dir = workspace.file_explorer.current_project_dir
            full_path = self._safe_workspace_path(p_dir, rel_path)
            if not full_path:
                return
            workspace.editor_tabs.on_live_edit_stream(full_path, search_str, partial_replace)

    def send_message(self, is_auto_heal=False):
        if self.agent_worker is not None and self.agent_worker.isRunning():
            return

        text = self.txt_input.toPlainText().strip()
        if not text and not self.attached_files:
            return

        if not is_auto_heal:
            self.auto_heal_attempts = 0
            self._last_handled_error = ""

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
            self.current_project_dir = os.path.abspath(active_project)
            if workspace:
                workspace.file_explorer.set_root_directory(active_project, trigger_sync=True)

        display_text = text
        if self.attached_files:
            names = [os.path.basename(f) for f in self.attached_files]
            display_text += f"\n\n📎 {i18n.t('chat_attachments_label')}: {', '.join(names)}"

        chat_font = settings.get("font_size_chat", 13)
        self._add_message("user", display_text, font_size=chat_font)
        self.btn_send.hide()
        self.btn_stop.show()

        if workspace and hasattr(workspace, "editor_tabs"):
            workspace.editor_tabs.clear_turn_baseline_for_new_run()
        if workspace and hasattr(workspace, "timeline_view"):
            try:
                workspace.timeline_view.set_project_dir(active_project)
                workspace.timeline_view.take_snapshot(reason_key="timeline_reason_pre_ai", note=text[:60])
            except Exception:
                pass

        self.current_trace_card = AgentExecutionTraceCard()
        self.current_trace_card.update_ui_theme(settings.get_effective_theme())
        self.current_trace_card.file_open_requested.connect(self._open_target_file)
        self.current_trace_card.delete_requested.connect(self._delete_chat_widget)
        self.current_trace_card.size_changed.connect(self._schedule_relayout)
        self.chat_items.append(self.current_trace_card)
        self.messages_layout.addWidget(self.current_trace_card)
        self.current_trace_card.show()

        self.current_assistant_bubble = None
        if settings.get("reasoning_enabled", True):
            self.live_thought_dock.start_thinking()
        else:
            self.live_thought_dock.finish_thinking()
        self._scroll_to_bottom(force=True)

        conv_history = self._build_conversation_history()
        active_editor_path = workspace.editor_tabs.current_active_path if workspace else ""
        live_preview_errors = list(getattr(workspace, "current_preview_errors", []) or []) if workspace else []

        self._retire_worker(self.agent_worker)
        worker = AutonomousAgentWorker(
            prompt=text,
            workspace_dir=active_project,
            terminal_callback=None,
            attachments=list(self.attached_files),
            history_messages=conv_history,
            active_editor_file=active_editor_path,
            preview_errors=live_preview_errors,
        )
        self.agent_worker = worker
        worker.stage_updated.connect(self._on_stage_updated)
        worker.status_changed.connect(self._update_live_status_text)
        worker.context_usage_updated.connect(self._update_context_hud)
        worker.thought_received.connect(self._on_thought)
        worker.thought_finished.connect(self._on_thought_finished)
        worker.chunk_received.connect(self._on_chunk)
        worker.turn_text_updated.connect(self._on_turn_text_updated)
        worker.stats_updated.connect(lambda t, tps: self.lbl_token_hud.setText(f"~{t}t | ⚡{tps}t/s"))
        worker.project_dir_changed_signal.connect(self._on_project_dir_changed)
        worker.file_creation_started.connect(self._on_file_creation_started)
        worker.live_code_stream_signal.connect(self._on_live_code_stream)
        worker.live_edit_started_signal.connect(self._on_live_edit_started)
        worker.live_edit_stream_signal.connect(self._on_live_edit_stream)
        worker.file_modified_signal.connect(self._on_file_modified)
        worker.command_confirm_requested.connect(self._on_command_confirm_requested)
        worker.preview_js_requested.connect(self._on_preview_js_requested)
        worker.preview_screenshot_requested.connect(self._on_preview_screenshot_requested)
        if workspace and hasattr(workspace, "terminal_dock"):
            worker.terminal_command_requested.connect(workspace.terminal_dock.send_command)
        worker.error_occurred.connect(self._on_error)
        worker.agent_finished.connect(self._on_agent_finished)
        worker.finished.connect(lambda w=worker: self._on_retired_worker_done(w))
        worker.start()

        self.attached_files = []
        self._refresh_attachments_ui()

    def _on_stage_updated(self, step_id, step_type, title, detail, status, target_file):
        if self.current_trace_card:
            self.current_trace_card.update_stage(step_id, step_type, title, detail, status, target_file)
            self._scroll_to_bottom()

    def _on_thought(self, chunk):
        if settings.get("reasoning_enabled", True):
            self.live_thought_dock.append_chunk(chunk)
        if self.current_trace_card:
            self.current_trace_card.append_thought(chunk)
            self._scroll_to_bottom()

    def _on_thought_finished(self):
        self.live_thought_dock.finish_thinking()
        self._scroll_to_bottom()

    def _on_turn_text_updated(self, turn_idx, clean_text):
        self.live_thought_dock.finish_thinking()
        if not clean_text.strip():
            if self.current_assistant_bubble:
                self.current_assistant_bubble.set_turn_text(turn_idx, "")
            return
        if not self.current_assistant_bubble:
            chat_font = settings.get("font_size_chat", 13)
            self.current_assistant_bubble = self._add_message("assistant", "", font_size=chat_font)
        self.current_assistant_bubble.set_turn_text(turn_idx, clean_text)
        self._scroll_to_bottom()

    def _on_chunk(self, text):
        self.live_thought_dock.finish_thinking()
        if not self.current_assistant_bubble:
            chat_font = settings.get("font_size_chat", 13)
            self.current_assistant_bubble = self._add_message("assistant", "", font_size=chat_font)
        self.current_assistant_bubble.append_text(text)
        self._scroll_to_bottom()

    def _open_target_file(self, rel_path):
        main_win = self.window()
        workspace = getattr(main_win, "workspace", None)
        if workspace and rel_path:
            p_dir = workspace.file_explorer.current_project_dir
            full_path = self._safe_workspace_path(p_dir, rel_path)
            if full_path and os.path.exists(full_path):
                workspace.editor_tabs.open_file(full_path)
                workspace.set_active_tab("code")
                if hasattr(main_win, "segmented_tabs"):
                    main_win.segmented_tabs.set_current_index(0)

    def _on_file_modified(self, rel_path):
        main_win = self.window()
        workspace = getattr(main_win, "workspace", None)
        if workspace:
            p_dir = workspace.file_explorer.current_project_dir
            full_path = self._safe_workspace_path(p_dir, rel_path) if rel_path else p_dir
            workspace.file_explorer.refresh_tree()
            if hasattr(workspace, 'plan_view'):
                workspace.plan_view.reload_plan()

            if rel_path and full_path and os.path.exists(full_path) and os.path.isfile(full_path):
                workspace.editor_tabs.on_disk_file_modified(full_path)

            workspace.reload_preview()

    def _on_error(self, err_msg):
        self.live_thought_dock.finish_thinking()
        self.btn_stop.hide()
        self.btn_send.show()
        self._update_live_status_text(i18n.t("status_error"))
        if not self.current_assistant_bubble:
            chat_font = settings.get("font_size_chat", 13)
            self.current_assistant_bubble = self._add_message("assistant", "", font_size=chat_font)
        self.current_assistant_bubble.append_text(f"\n\n⚠️ {err_msg}")
        self._scroll_to_bottom()
        self._save_chat_history()

    def _on_agent_finished(self):
        self.live_thought_dock.finish_thinking()
        self.btn_stop.hide()
        self.btn_send.show()
        self._update_live_status_text(i18n.t("chat_process_ready"))

        main_win = self.window()
        workspace = getattr(main_win, "workspace", None)
        if workspace:
            workspace.editor_tabs.set_streaming_finished()

            p_dir = workspace.file_explorer.current_project_dir
            if p_dir:
                try:
                    workspace.timeline_view.set_project_dir(p_dir)
                    workspace.timeline_view.take_snapshot(reason_key="timeline_reason_post_ai")
                except Exception:
                    pass

                issues = ProjectDiagnosticsEngine.audit_entire_project(p_dir)
                added_cnt = 0
                for iss in issues:
                    if workspace.console_view.add_log(
                        iss["level"], f"[SYNTAX_ERROR] {iss['file']}: {iss['message']}", iss["line"], file_path=iss["file"]
                    ):
                        added_cnt += 1
                    workspace.current_preview_errors.append(f"{iss['file']} (Line {iss['line']}): {iss['message']}")
                if added_cnt:
                    workspace.total_errors += added_cnt
                    workspace.error_count_changed.emit(workspace.total_errors)

                if workspace.current_preview_errors and settings.get("agent_auto_healing", True):
                    QTimer.singleShot(700, lambda: self.handle_preview_errors(workspace.current_preview_errors))

        self.update_model_hud()
        self._scroll_to_bottom()
        self._save_chat_history()

    def abort_generation(self):
        if self.agent_worker:
            worker = self.agent_worker
            worker.abort()
            self._retire_worker(worker)
            self.agent_worker = None
            self.live_thought_dock.finish_thinking()
            self.btn_model_switcher.setText(f"{i18n.t('agent_status_stopped')} ▾")
            self._update_live_status_text(f"⏹ {i18n.t('agent_status_stopped')}")
            self.btn_stop.hide()
            self.btn_send.show()

            main_win = self.window()
            workspace = getattr(main_win, "workspace", None)
            if workspace:
                workspace.editor_tabs.set_streaming_finished()

    def _add_message(self, role, text, font_size=None):
        bubble = MessageBubble(role, text, font_size=font_size)
        bubble.delete_requested.connect(self._delete_chat_widget)
        self.chat_items.append(bubble)
        self.messages_layout.addWidget(bubble)
        bubble.show()
        self._scroll_to_bottom(force=(role == "user"))
        self._save_chat_history()
        return bubble
