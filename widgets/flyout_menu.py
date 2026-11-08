from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QStackedWidget, QComboBox, QSlider, QCheckBox, QLineEdit,
    QTextEdit, QFrame, QGraphicsDropShadowEffect, QApplication, QScrollArea
)
from PyQt6.QtCore import Qt, pyqtSignal, QPropertyAnimation, QPoint, QEasingCurve, QEvent, QSize
from PyQt6.QtGui import QColor, QFont

from core.i18n import i18n
from core.settings_manager import settings, ModelScannerWorker
from ui.icons import get_svg_icon

class HoverMenuButton(QPushButton):
    hovered = pyqtSignal(int)

    def __init__(self, text, icon_name, index, parent=None):
        super().__init__(text, parent)
        self.index = index
        self.icon_name = icon_name
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setIcon(get_svg_icon(icon_name, color="#a1a1aa", size=16))
        self.setIconSize(QSize(16, 16))
        self.setStyleSheet("""
            QPushButton {
                text-align: left;
                padding: 12px 14px;
                border: none;
                border-left: 3px solid transparent;
                background: transparent;
                color: #a1a1aa;
                font-size: 13px;
                font-weight: 500;
            }
            QPushButton:hover {
                background: rgba(125, 125, 125, 0.15);
                color: #ffffff;
            }
            QPushButton:checked {
                background: rgba(56, 189, 248, 0.15);
                color: #38bdf8;
                border-left: 3px solid #38bdf8;
                font-weight: bold;
            }
        """)

    def enterEvent(self, event):
        self.hovered.emit(self.index)
        super().enterEvent(event)

class FlyoutMenu(QWidget):
    closed = pyqtSignal()
    theme_changed_signal = pyqtSignal()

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
        self.anim.setDuration(200)
        self.anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        root_layout = QHBoxLayout(self)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        # 1. KADEME: Sol Menü
        left_stage = QWidget()
        left_stage.setFixedWidth(230)
        left_stage.setStyleSheet("background-color: #27272a; border-top-left-radius: 10px; border-bottom-left-radius: 10px;")
        ls_layout = QVBoxLayout(left_stage)
        ls_layout.setContentsMargins(10, 14, 10, 14)
        ls_layout.setSpacing(6)

        header_box = QHBoxLayout()
        header_lbl = QLabel("<b>Sistem Ayarları</b>")
        header_lbl.setStyleSheet("color: #f4f4f5; font-size: 13px;")
        header_box.addWidget(header_lbl)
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
        categories = [
            ("Arayüz & Görünüm", "globe", 0),
            ("Model ve Parametre", "cpu", 1),
            ("Ajan ve Araçlar", "tools", 2),
            ("Proje & Donanım", "folder", 3)
        ]
        for title, icon_name, idx in categories:
            btn = HoverMenuButton(title, icon_name, idx, left_stage)
            btn.hovered.connect(self._on_category_hover)
            self.buttons.append(btn)
            ls_layout.addWidget(btn)

        ls_layout.addStretch()
        root_layout.addWidget(left_stage)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.VLine)
        sep.setStyleSheet("background-color: #3f3f46;")
        root_layout.addWidget(sep)

        # 2. KADEME: Sağ Detay Paneli
        self.right_stack = QStackedWidget()
        self.right_stack.setObjectName("rightStackContainer")

        self.right_stack.addWidget(self._wrap_in_scroll(self._build_page_ui_appearance()))
        self.right_stack.addWidget(self._wrap_in_scroll(self._build_page_models()))
        self.right_stack.addWidget(self._wrap_in_scroll(self._build_page_agent_tools()))
        self.right_stack.addWidget(self._wrap_in_scroll(self._build_page_workspace()))

        root_layout.addWidget(self.right_stack)
        self.setFixedSize(760, 520)

        self.buttons[0].setChecked(True)
        self.right_stack.setCurrentIndex(0)

        qApp = QApplication.instance()
        if qApp:
            qApp.installEventFilter(self)

    def _wrap_in_scroll(self, content_widget):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("QScrollArea { border: none; background: transparent; }")
        scroll.setWidget(content_widget)
        return scroll

    def eventFilter(self, obj, event):
        if self.isVisible() and event.type() == QEvent.Type.MouseButtonPress:
            pos = event.globalPosition().toPoint() if hasattr(event, "globalPosition") else event.globalPos()
            if self.parentWidget() and not self.geometry().contains(self.parentWidget().mapFromGlobal(pos)):
                self.hide_menu()
                return False
        return super().eventFilter(obj, event)

    def _on_category_hover(self, index):
        for i, btn in enumerate(self.buttons):
            btn.setChecked(i == index)
            btn.setIcon(get_svg_icon(btn.icon_name, color="#38bdf8" if i == index else "#a1a1aa", size=16))
        self.right_stack.setCurrentIndex(index)

    def _build_page_ui_appearance(self):
        w = QWidget()
        layout = QVBoxLayout(w)
        layout.setContentsMargins(18, 14, 18, 14)
        layout.setSpacing(12)

        lbl = QLabel("Arayüz, Tema ve Yazı Boyutları")
        lbl.setStyleSheet("color: #38bdf8; font-size: 15px; font-weight: bold;")
        layout.addWidget(lbl)

        layout.addWidget(QLabel("Arayüz Teması:"))
        self.cb_theme = QComboBox()
        self.cb_theme.setFixedHeight(34)
        self.cb_theme.addItems(["Otomatik (Sistem Teması)", "Koyu Stüdyo (Dark)", "Aydınlık Stüdyo (Light)"])
        theme_map = {"auto": 0, "dark": 1, "light": 2}
        self.cb_theme.setCurrentIndex(theme_map.get(settings.get("theme_mode", "auto"), 0))
        self.cb_theme.currentIndexChanged.connect(self._on_theme_changed)
        layout.addWidget(self.cb_theme)

        layout.addWidget(QLabel("Uygulama Dili:"))
        self.cb_lang = QComboBox()
        self.cb_lang.setFixedHeight(34)
        self.cb_lang.addItems(["Otomatik (Sistem Dili)", "Türkçe (TR)", "English (EN)"])
        lang_map = {"auto": 0, "tr": 1, "en": 2}
        self.cb_lang.setCurrentIndex(lang_map.get(settings.get("language_mode", "auto"), 0))
        self.cb_lang.currentIndexChanged.connect(self._on_lang_changed)
        layout.addWidget(self.cb_lang)

        layout.addWidget(QLabel("Kod Editörü Renklendirme Teması:"))
        self.cb_editor_theme = QComboBox()
        self.cb_editor_theme.setFixedHeight(34)
        self.cb_editor_theme.addItems(["VS Code Dark+", "Monokai Pro", "One Dark (Atom)", "GitHub Light"])
        ed_map = {"vscode_dark": 0, "monokai": 1, "one_dark": 2, "github_light": 3}
        self.cb_editor_theme.setCurrentIndex(ed_map.get(settings.get("editor_theme", "vscode_dark"), 0))
        self.cb_editor_theme.currentIndexChanged.connect(self._on_editor_theme_changed)
        layout.addWidget(self.cb_editor_theme)

        layout.addSpacing(6)
        sec_lbl = QLabel("<b>Yazı Boyutları (Canlı Ölçekleme)</b>")
        sec_lbl.setStyleSheet("color: #e2e8f0; font-size: 13px;")
        layout.addWidget(sec_lbl)

        self.lbl_ui_font = QLabel(f"Arayüz Genel Yazı Boyutu: {settings.get('font_size_ui', 12)}px")
        layout.addWidget(self.lbl_ui_font)
        slider_ui = QSlider(Qt.Orientation.Horizontal)
        slider_ui.setRange(10, 18)
        slider_ui.setValue(settings.get("font_size_ui", 12))
        slider_ui.valueChanged.connect(self._on_ui_font_changed)
        layout.addWidget(slider_ui)

        self.lbl_editor_font = QLabel(f"Kod Editörü Yazı Boyutu: {settings.get('font_size_editor', 11)}px")
        layout.addWidget(self.lbl_editor_font)
        slider_ed = QSlider(Qt.Orientation.Horizontal)
        slider_ed.setRange(9, 26)
        slider_ed.setValue(settings.get("font_size_editor", 11))
        slider_ed.valueChanged.connect(self._on_editor_font_changed)
        layout.addWidget(slider_ed)

        self.lbl_term_font = QLabel(f"Terminal Yazı Boyutu: {settings.get('font_size_terminal', 10)}px")
        layout.addWidget(self.lbl_term_font)
        slider_term = QSlider(Qt.Orientation.Horizontal)
        slider_term.setRange(8, 22)
        slider_term.setValue(settings.get("font_size_terminal", 10))
        slider_term.valueChanged.connect(self._on_terminal_font_changed)
        layout.addWidget(slider_term)

        self.lbl_chat_font = QLabel(f"Sohbet Paneli Yazı Boyutu: {settings.get('font_size_chat', 13)}px")
        layout.addWidget(self.lbl_chat_font)
        slider_chat = QSlider(Qt.Orientation.Horizontal)
        slider_chat.setRange(10, 20)
        slider_chat.setValue(settings.get("font_size_chat", 13))
        slider_chat.valueChanged.connect(self._on_chat_font_changed)
        layout.addWidget(slider_chat)

        layout.addStretch()
        return w

    def _on_theme_changed(self, idx):
        modes = ["auto", "dark", "light"]
        settings.set("theme_mode", modes[idx])
        self.theme_changed_signal.emit()

    def _on_lang_changed(self, idx):
        modes = ["auto", "tr", "en"]
        settings.set("language_mode", modes[idx])
        i18n.set_language(settings.get_effective_language())

    def _on_editor_theme_changed(self, idx):
        themes = ["vscode_dark", "monokai", "one_dark", "github_light"]
        chosen = themes[idx]
        settings.set("editor_theme", chosen)
        settings.editor_theme_changed.emit(chosen, settings.get("font_size_editor", 11))

    def _on_ui_font_changed(self, val):
        self.lbl_ui_font.setText(f"Arayüz Genel Yazı Boyutu: {val}px")
        settings.set("font_size_ui", val)
        self.theme_changed_signal.emit()

    def _on_editor_font_changed(self, val):
        self.lbl_editor_font.setText(f"Kod Editörü Yazı Boyutu: {val}px")
        settings.set("font_size_editor", val)
        settings.editor_theme_changed.emit(settings.get("editor_theme", "vscode_dark"), val)

    def _on_terminal_font_changed(self, val):
        self.lbl_term_font.setText(f"Terminal Yazı Boyutu: {val}px")
        settings.set("font_size_terminal", val)
        settings.font_sizes_changed.emit()

    def _on_chat_font_changed(self, val):
        self.lbl_chat_font.setText(f"Sohbet Paneli Yazı Boyutu: {val}px")
        settings.set("font_size_chat", val)
        settings.font_sizes_changed.emit()

    def _build_page_models(self):
        w = QWidget()
        layout = QVBoxLayout(w)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(12)

        lbl = QLabel("Lokal LLM & Model Bağlantısı")
        lbl.setStyleSheet("color: #38bdf8; font-size: 15px; font-weight: bold;")
        layout.addWidget(lbl)

        layout.addWidget(QLabel("Bağlantı Sağlayıcısı:"))
        self.cb_provider = QComboBox()
        self.cb_provider.setFixedHeight(34)
        self.cb_provider.addItems(["Ollama (localhost:11434)", "LM Studio (localhost:1234)", "vLLM Server (localhost:8000)", "llama.cpp (localhost:8080)"])
        
        provider_keys = ["ollama", "lm_studio", "vllm", "llamacpp"]
        cur_p = settings.get("provider", "ollama")
        if cur_p in provider_keys:
            self.cb_provider.setCurrentIndex(provider_keys.index(cur_p))

        self.cb_provider.currentIndexChanged.connect(self._on_provider_changed)
        layout.addWidget(self.cb_provider)

        layout.addWidget(QLabel("Uç Nokta (Endpoint API):"))
        self.txt_endpoint = QLineEdit()
        self.txt_endpoint.setFixedHeight(34)
        cur_ep = settings.get("endpoints", {}).get(cur_p, "http://localhost:11434")
        self.txt_endpoint.setText(cur_ep)
        self.txt_endpoint.textChanged.connect(self._on_endpoint_text_changed)
        layout.addWidget(self.txt_endpoint)

        h_box = QHBoxLayout()
        self.btn_scan = QPushButton("🔍 Modelleri Tara")
        self.btn_scan.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_scan.setFixedHeight(34)
        self.btn_scan.setStyleSheet("background: #2563eb; color: #fff; font-weight: bold; border-radius: 6px; padding: 0 16px;")
        self.btn_scan.clicked.connect(self._scan_local_models)
        h_box.addWidget(self.btn_scan)

        self.lbl_status = QLabel("● Çevrimdışı")
        self.lbl_status.setStyleSheet("color: #ef4444; font-size: 12px; font-weight: 500;")
        h_box.addWidget(self.lbl_status)
        layout.addLayout(h_box)

        layout.addWidget(QLabel("Aktif / Çalışan Model:"))
        self.cb_models = QComboBox()
        self.cb_models.setFixedHeight(34)
        
        saved_m = settings.get("selected_model", "")
        if saved_m:
            self.cb_models.addItem(saved_m)
            self.lbl_status.setText(f"● Kayıtlı: {saved_m}")
            self.lbl_status.setStyleSheet("color: #38bdf8; font-size: 12px;")
        else:
            self.cb_models.addItem("Model taranmadı")

        self.cb_models.currentIndexChanged.connect(self._on_model_selected)
        layout.addWidget(self.cb_models)

        sp_header = QHBoxLayout()
        sp_title = QLabel("<b>Sistem Promptu (system_prompt.txt):</b>")
        sp_title.setStyleSheet("color: #e2e8f0; font-size: 12px;")
        sp_header.addWidget(sp_title)
        sp_header.addStretch()

        btn_reset_sp = QPushButton("Varsayılana Dön")
        btn_reset_sp.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_reset_sp.setStyleSheet("background: transparent; border: 1px solid #3f3f46; border-radius: 4px; padding: 2px 8px; font-size: 10px; color: #94a3b8;")
        btn_reset_sp.clicked.connect(self._reset_system_prompt)
        sp_header.addWidget(btn_reset_sp)
        layout.addLayout(sp_header)

        self.txt_system_prompt = QTextEdit()
        self.txt_system_prompt.setFixedHeight(140)
        self.txt_system_prompt.setFont(QFont("DejaVu Sans Mono", 10))
        self.txt_system_prompt.setPlainText(settings.load_system_prompt())
        self.txt_system_prompt.textChanged.connect(self._on_system_prompt_changed)
        layout.addWidget(self.txt_system_prompt)

        self.chk_reasoning = QCheckBox("Akıl Yürütme / Düşünce Süreci (<think> blokları) Göster")
        self.chk_reasoning.setChecked(settings.get("reasoning_enabled", True))
        self.chk_reasoning.toggled.connect(lambda v: settings.set("reasoning_enabled", v))
        layout.addWidget(self.chk_reasoning)

        layout.addStretch()
        return w

    def _on_endpoint_text_changed(self, text):
        provider_keys = ["ollama", "lm_studio", "vllm", "llamacpp"]
        p = provider_keys[self.cb_provider.currentIndex()]
        endpoints = settings.get("endpoints", {})
        endpoints[p] = text.strip()
        settings.set("endpoints", endpoints)

    def _on_model_selected(self, idx):
        model_name = self.cb_models.currentText()
        if model_name and "taranmadı" not in model_name and "kurulamadı" not in model_name:
            settings.set("selected_model", model_name)
            # Sol sohbet panelini haberdar et
            main_w = self.window()
            if hasattr(main_w, "chat_panel"):
                main_w.chat_panel.update_model_hud()

    def _on_system_prompt_changed(self):
        settings.save_system_prompt(self.txt_system_prompt.toPlainText())

    def _reset_system_prompt(self):
        default_sp = """You are an expert Autonomous Software Engineer operating inside the "AI Builder - Native Linux IDE".
You have full access to a native Linux 64-bit environment, a high-performance QScintilla code editor, a live Chromium-based (QWebEngine) preview sandbox, and a direct root-accessible PTY bash terminal.

### WORKSPACE & MULTI-LANGUAGE CAPABILITIES
1. Universal Language Target: Python, C/C++, Rust, Go, Arduino, Web/React, HTML5.
2. Mandatory Roadmap (plan.md): Create/update plan.md before starting implementation.
3. No Scratchpads: All reasoning and planning belongs inside <think>...</think> tags.
4. Autonomous Tools: create_file, edit_file, delete_file, rename_file, execute_command, run_syntax_check."""
        self.txt_system_prompt.setPlainText(default_sp)
        settings.save_system_prompt(default_sp)

    def _build_page_agent_tools(self):
        w = QWidget()
        layout = QVBoxLayout(w)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(14)

        lbl = QLabel("Ajan & Araç Güvenlik İzinleri")
        lbl.setStyleSheet("color: #38bdf8; font-size: 15px; font-weight: bold;")
        layout.addWidget(lbl)

        self.chk_auto_exec = QCheckBox("Terminal komutlarını onay sormadan otomatik koştur")
        self.chk_auto_exec.setChecked(settings.get("agent_auto_execute", True))
        self.chk_auto_exec.toggled.connect(lambda v: settings.set("agent_auto_execute", v))
        layout.addWidget(self.chk_auto_exec)

        self.chk_pip = QCheckBox("Eksik Linux ve Python paketlerini otomatik kur (pip/cargo)")
        self.chk_pip.setChecked(settings.get("agent_allow_pip", True))
        self.chk_pip.toggled.connect(lambda v: settings.set("agent_allow_pip", v))
        layout.addWidget(self.chk_pip)

        self.chk_heal = QCheckBox("Derleme hatası oluşursa ajanı otomatik düzeltmeye yönlendir")
        self.chk_heal.setChecked(settings.get("agent_auto_healing", True))
        self.chk_heal.toggled.connect(lambda v: settings.set("agent_auto_healing", v))
        layout.addWidget(self.chk_heal)

        layout.addStretch()
        return w

    def _build_page_workspace(self):
        w = QWidget()
        layout = QVBoxLayout(w)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(14)

        lbl = QLabel("Proje & Çalışma Alanı")
        lbl.setStyleSheet("color: #38bdf8; font-size: 15px; font-weight: bold;")
        layout.addWidget(lbl)

        layout.addWidget(QLabel("Varsayılan Proje Dizini:"))
        self.txt_ws = QLineEdit(settings.get("default_workspace"))
        self.txt_ws.setFixedHeight(34)
        self.txt_ws.textChanged.connect(lambda t: settings.set("default_workspace", t.strip()))
        layout.addWidget(self.txt_ws)

        hw_info = QLabel("⚙️ <b>Sistem:</b> Linux (Native 64-bit PTY)<br>🎮 <b>GPU / VRAM:</b> Açık (Hardware Acceleration)")
        hw_info.setStyleSheet("background: rgba(125, 125, 125, 0.1); border-radius: 6px; padding: 12px; font-size: 12px;")
        layout.addWidget(hw_info)

        layout.addStretch()
        return w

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
        self.btn_scan.setText("Aranıyor...")
        self.lbl_status.setText("● Bağlanıyor...")
        self.lbl_status.setStyleSheet("color: #facc15; font-size: 12px;")

        self.worker = ModelScannerWorker(p, ep)
        self.worker.scan_complete.connect(self._on_scan_result)
        self.worker.start()

    def _on_scan_result(self, provider, models, is_online):
        self.btn_scan.setEnabled(True)
        self.btn_scan.setText("🔍 Modelleri Tara")
        self.cb_models.clear()

        if is_online:
            self.lbl_status.setText(f"● Çevrimiçi ({len(models)} model)")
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
                self.cb_models.addItem("Sunucu açık fakat model yüklü değil")
        else:
            self.lbl_status.setText("● Sunucu Kapalı")
            self.lbl_status.setStyleSheet("color: #ef4444; font-size: 12px;")
            self.cb_models.addItem("Bağlantı kurulamadı")

    def toggle_menu(self, target_pos):
        if self.isVisible():
            self.hide_menu()
        else:
            self.show_menu(target_pos)

    def show_menu(self, target_pos):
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
