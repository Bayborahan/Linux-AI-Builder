import os
import re
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QScrollArea, QSizePolicy,
    QTabWidget, QApplication, QStackedWidget, QSplitter, QLineEdit, QComboBox, QMenu
)
from PyQt6.QtGui import QKeySequence, QShortcut, QColor
from PyQt6.QtCore import pyqtSignal, QTimer, Qt, QEvent
from PyQt6.Qsci import QsciScintilla
from core.settings_manager import settings
from core.i18n import i18n
from core.code_parser import HybridCodeParser
from core.diagnostics import ProjectDiagnosticsEngine
from ui.icons import get_svg_icon, get_app_logo_pixmap
from widgets.editor.scintilla_editor import QScintillaEditor, compute_intraline_diff_ranges
from widgets.editor.minimap import CodeMinimap
from widgets.editor.inline_prompt import InlineAIPromptBar
from widgets.editor.themes import EDITOR_THEMES

IDLE_RETURN_TIMEOUT_MS = 5000


def read_git_branch(start_dir):
    """Subprocess çalıştırmadan .git/HEAD dosyasından aktif dal adını okur."""
    if not start_dir:
        return ""
    cur = os.path.abspath(start_dir)
    if os.path.isfile(cur):
        cur = os.path.dirname(cur)
    for _ in range(12):
        git_entry = os.path.join(cur, ".git")
        head_path = None
        if os.path.isdir(git_entry):
            head_path = os.path.join(git_entry, "HEAD")
        elif os.path.isfile(git_entry):
            try:
                with open(git_entry, "r", encoding="utf-8", errors="replace") as gf:
                    line = gf.read().strip()
                if line.startswith("gitdir:"):
                    gdir = line.split(":", 1)[1].strip()
                    if not os.path.isabs(gdir):
                        gdir = os.path.join(cur, gdir)
                    head_path = os.path.join(gdir, "HEAD")
            except Exception:
                pass
        if head_path and os.path.isfile(head_path):
            try:
                with open(head_path, "r", encoding="utf-8", errors="replace") as hf:
                    content = hf.read().strip()
                if content.startswith("ref:"):
                    ref = content.split(":", 1)[1].strip()
                    if ref.startswith("refs/heads/"):
                        return ref[len("refs/heads/"):]
                    return ref.split("/")[-1]
                return content[:7] if content else ""
            except Exception:
                return ""
        parent = os.path.dirname(cur)
        if parent == cur:
            break
        cur = parent
    return ""


def extract_diff_hunk_anchors(red_lines, green_lines):
    """Bitişik değişen satırları bloklara (hunk) ayırır ve her bloğun başlangıç satırını döndürür."""
    all_lines = sorted(set(red_lines or []) | set(green_lines or []))
    if not all_lines:
        return []
    anchors = [all_lines[0]]
    prev_ln = all_lines[0]
    for ln in all_lines[1:]:
        if ln - prev_ln > 1:
            anchors.append(ln)
        prev_ln = ln
    return anchors

class EditorTabContainer(QWidget):
    file_saved_signal = pyqtSignal(str)
    inline_ai_prompt_submitted = pyqtSignal(str, str, str)
    open_folder_requested = pyqtSignal()
    open_archive_requested = pyqtSignal()
    new_project_requested = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.open_files = {}
        self.file_contents = {}
        self.disk_contents = {}
        self.dirty_files = set()
        self.turn_original_contents = {}
        self.file_diff_state = {}  # file_path -> (red_lines, green_lines)
        self._diff_hunk_anchors = []
        self._diff_hunk_cursor = -1
        self._last_diff_counts = (0, 0)
        self._last_streamed_text = {}
        self.active_edit_base_contents = {}
        self.current_active_path = ""
        self.current_workspace_root = ""
        self._syncing_diff_scroll = False
        self._is_light_theme = (settings.get_effective_theme() == "light")

        self.is_streaming = False
        self.streaming_file_path = ""
        self.streaming_target_line = -1
        self.user_is_scrolled_up = False
        self.user_preferred_single_view = True
        self._programmatic_editor_update = False
        self.countdown_seconds = 5

        self.idle_timer = QTimer(self)
        self.idle_timer.setInterval(IDLE_RETURN_TIMEOUT_MS)
        self.idle_timer.setSingleShot(True)
        self.idle_timer.timeout.connect(self._on_idle_return_timeout)

        self.countdown_timer = QTimer(self)
        self.countdown_timer.setInterval(1000)
        self.countdown_timer.timeout.connect(self._on_countdown_tick)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # 1. Sekmeler
        self.tab_bar = QTabWidget()
        self.tab_bar.setTabsClosable(False)
        self.tab_bar.tabBar().setMovable(True)
        self.tab_bar.tabBar().tabMoved.connect(self._on_tab_moved)
        self.tab_bar.tabBar().setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tab_bar.tabBar().customContextMenuRequested.connect(self._show_tab_context_menu)
        self.tab_bar.setStyleSheet("""
            QTabWidget::pane { border: none; background: #1e1e1e; }
            QTabBar { background: #18181b; border-bottom: 1px solid #27272a; }
            QTabBar::tab {
                background: #18181b; color: #94a3b8; padding: 6px 6px 6px 12px;
                margin-right: 1px; border: none; border-top: 2px solid transparent;
                font-size: 12px; font-family: 'Inter', sans-serif;
            }
            QTabBar::tab:selected {
                background: #1e1e1e; color: #38bdf8; border-top: 2px solid #38bdf8; font-weight: 600;
            }
            QTabBar::tab:hover:!selected { background: #202024; color: #e2e8f0; }
        """)
        self.tab_bar.currentChanged.connect(self._on_tab_changed)
        layout.addWidget(self.tab_bar)

        # 2. Üst Araç ve Sembol Çubuğu (Breadcrumb + Outline Jump)
        self.breadcrumb_bar = QWidget()
        self.breadcrumb_bar.setFixedHeight(30)
        self.breadcrumb_bar.setStyleSheet("background-color: #18181b; border-bottom: 1px solid #27272a; padding: 0 8px;")
        bc_layout = QHBoxLayout(self.breadcrumb_bar)
        bc_layout.setContentsMargins(8, 0, 8, 0)
        bc_layout.setSpacing(6)

        self.lbl_filepath = QLabel(i18n.t("no_file_selected"))
        self.lbl_filepath.setStyleSheet("color: #94a3b8; font-size: 11px; font-family: monospace;")
        bc_layout.addWidget(self.lbl_filepath)

        self.btn_jump_live = QPushButton()
        self.btn_jump_live.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_jump_live.setStyleSheet("""
            QPushButton { background: #2563eb; color: #fff; font-size: 10px; font-weight: bold; border-radius: 10px; padding: 2px 8px; border: 1px solid #38bdf8; }
            QPushButton:hover { background: #1d4ed8; }
        """)
        self.btn_jump_live.clicked.connect(self._force_return_to_live)
        self.btn_jump_live.hide()
        bc_layout.addWidget(self.btn_jump_live)

        bc_layout.addStretch()

        # Non-blocking Değişiklik Gezgini (▲ / ▼ + +add/-del özeti)
        self.diff_nav_box = QWidget()
        self.diff_nav_box.setStyleSheet("background: transparent; border: none;")
        dn_layout = QHBoxLayout(self.diff_nav_box)
        dn_layout.setContentsMargins(0, 0, 0, 0)
        dn_layout.setSpacing(3)

        self.lbl_diff_stats = QLabel("")
        self.lbl_diff_stats.setStyleSheet(
            "color: #4ade80; background: rgba(16, 185, 129, 0.14); border: 1px solid rgba(16, 185, 129, 0.35); "
            "border-radius: 4px; padding: 1px 6px; font-family: monospace; font-size: 10px; font-weight: bold;"
        )
        dn_layout.addWidget(self.lbl_diff_stats)

        self.btn_diff_prev = QPushButton("▲")
        self.btn_diff_prev.setFixedSize(20, 20)
        self.btn_diff_prev.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_diff_prev.setToolTip(i18n.t("diff_prev_change"))
        self.btn_diff_prev.setStyleSheet("QPushButton { background: #27272a; color: #e2e8f0; border: 1px solid #3f3f46; border-radius: 4px; font-size: 9px; } QPushButton:hover { background: #3f3f46; }")
        self.btn_diff_prev.clicked.connect(lambda: self.navigate_diff_hunk(-1))
        dn_layout.addWidget(self.btn_diff_prev)

        self.btn_diff_next = QPushButton("▼")
        self.btn_diff_next.setFixedSize(20, 20)
        self.btn_diff_next.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_diff_next.setToolTip(i18n.t("diff_next_change"))
        self.btn_diff_next.setStyleSheet("QPushButton { background: #27272a; color: #e2e8f0; border: 1px solid #3f3f46; border-radius: 4px; font-size: 9px; } QPushButton:hover { background: #3f3f46; }")
        self.btn_diff_next.clicked.connect(lambda: self.navigate_diff_hunk(1))
        dn_layout.addWidget(self.btn_diff_next)

        self.diff_nav_box.hide()
        bc_layout.addWidget(self.diff_nav_box)

        # Sembol / Fonksiyon Gezgini (Outline Jump)
        self.cb_symbols = QComboBox()
        self.cb_symbols.setFixedWidth(165)
        self.cb_symbols.setFixedHeight(22)
        self.cb_symbols.setToolTip("Dosyadaki Fonksiyon, Sınıf ve Bölümlere Hızlı Sıçra")
        self.cb_symbols.setStyleSheet("""
            QComboBox { background: #202024; color: #38bdf8; border: 1px solid #3f3f46; border-radius: 4px; padding: 1px 6px; font-size: 10.5px; font-family: monospace; }
            QComboBox::drop-down { border: none; }
        """)
        self.cb_symbols.addItem(get_svg_icon("zap", color="#38bdf8", size=12), i18n.t("symbol_jump"), -1)
        self.cb_symbols.activated.connect(self._on_symbol_selected)
        bc_layout.addWidget(self.cb_symbols)

        self.btn_find_bar = QPushButton()
        self.btn_find_bar.setIcon(get_svg_icon("search", color="#94a3b8", size=12))
        self.btn_find_bar.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_find_bar.setToolTip("Dosyada Ara / Değiştir (Ctrl+F)")
        self.btn_find_bar.setStyleSheet("background: transparent; color: #94a3b8; border: 1px solid #3f3f46; border-radius: 4px; padding: 1px 6px; font-size: 10px;")
        self.btn_find_bar.clicked.connect(self.toggle_find_bar)
        bc_layout.addWidget(self.btn_find_bar)

        self.btn_diff_mode = QPushButton()
        self.btn_diff_mode.setIcon(get_svg_icon("git_diff", color="#38bdf8", size=12))
        self.btn_diff_mode.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_diff_mode.setStyleSheet("background: transparent; color: #38bdf8; border: 1px solid #0284c7; border-radius: 4px; padding: 1px 8px; font-size: 10px;")
        self.btn_diff_mode.clicked.connect(self.toggle_diff_split_view)
        bc_layout.addWidget(self.btn_diff_mode)

        self.btn_minimap = QPushButton()
        self.btn_minimap.setIcon(get_svg_icon("minimap", color="#94a3b8", size=12))
        self.btn_minimap.setCheckable(True)
        self.btn_minimap.setChecked(True)
        self.btn_minimap.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_minimap.setStyleSheet("background: transparent; color: #94a3b8; border: 1px solid #3f3f46; border-radius: 4px; padding: 1px 6px; font-size: 10px;")
        self.btn_minimap.clicked.connect(self._toggle_minimap)
        bc_layout.addWidget(self.btn_minimap)

        self.btn_copy = QPushButton()
        self.btn_copy.setIcon(get_svg_icon("copy", color="#94a3b8", size=12))
        self.btn_copy.setStyleSheet("background: #252526; color: #eee; border: 1px solid #383838; border-radius: 4px; padding: 2px 8px; font-size: 10px;")
        self.btn_copy.clicked.connect(self._copy_code)
        bc_layout.addWidget(self.btn_copy)
        layout.addWidget(self.breadcrumb_bar)

        # 2.5 Bul & Değiştir ve Satıra Git Çubuğu (Ctrl+F / Ctrl+G)
        self.find_bar = QWidget()
        self.find_bar.setFixedHeight(32)
        self.find_bar.setStyleSheet("background: #141418; border-bottom: 1px solid #27272a; padding: 2px 8px;")
        fb_layout = QHBoxLayout(self.find_bar)
        fb_layout.setContentsMargins(8, 2, 8, 2)
        fb_layout.setSpacing(6)

        self.txt_find = QLineEdit()
        self.txt_find.setPlaceholderText("Kod içinde ara (Enter)...")
        self.txt_find.setFixedHeight(24)
        self.txt_find.setStyleSheet("background: #1e1e24; color: #fff; border: 1px solid #3f3f46; border-radius: 4px; padding: 2px 6px; font-size: 11px;")
        self.txt_find.returnPressed.connect(self.find_next)
        self.txt_find.textChanged.connect(self._on_find_text_changed)
        fb_layout.addWidget(self.txt_find, 1)

        self.btn_f_next = QPushButton(i18n.t("find_next"))
        self.btn_f_next.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_f_next.setStyleSheet("background: #27272a; color: #e2e8f0; border: 1px solid #3f3f46; border-radius: 4px; padding: 2px 8px; font-size: 10.5px;")
        self.btn_f_next.clicked.connect(self.find_next)
        fb_layout.addWidget(self.btn_f_next)

        self.txt_replace = QLineEdit()
        self.txt_replace.setPlaceholderText("Yeni metin...")
        self.txt_replace.setFixedHeight(24)
        self.txt_replace.setStyleSheet("background: #1e1e24; color: #fff; border: 1px solid #3f3f46; border-radius: 4px; padding: 2px 6px; font-size: 11px;")
        fb_layout.addWidget(self.txt_replace, 1)

        self.btn_rep_all = QPushButton(i18n.t("replace_all"))
        self.btn_rep_all.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_rep_all.setStyleSheet("background: #2563eb; color: #fff; border: none; border-radius: 4px; padding: 2px 8px; font-size: 10.5px; font-weight: bold;")
        self.btn_rep_all.clicked.connect(self.replace_all_in_editor)
        fb_layout.addWidget(self.btn_rep_all)

        self.txt_goto_line = QLineEdit()
        self.txt_goto_line.setPlaceholderText("Satır #")
        self.txt_goto_line.setFixedWidth(65)
        self.txt_goto_line.setFixedHeight(24)
        self.txt_goto_line.setStyleSheet("background: #1e1e24; color: #38bdf8; border: 1px solid #3f3f46; border-radius: 4px; padding: 2px 6px; font-size: 11px;")
        self.txt_goto_line.returnPressed.connect(self._on_goto_line_entered)
        fb_layout.addWidget(self.txt_goto_line)

        btn_f_close = QPushButton("✕")
        btn_f_close.setFixedSize(20, 20)
        btn_f_close.setStyleSheet("background: transparent; color: #94a3b8; border: none; font-weight: bold;")
        btn_f_close.clicked.connect(self.find_bar.hide)
        fb_layout.addWidget(btn_f_close)

        self.find_bar.hide()
        layout.addWidget(self.find_bar)

        # 3. Satır İçi AI Düzenleyici (Ctrl + K)
        self.inline_ai_bar = InlineAIPromptBar(self)
        self.inline_ai_bar.submit_prompt.connect(self._on_inline_prompt_submitted)
        layout.addWidget(self.inline_ai_bar)

        # 4. Diff Banner
        self.diff_banner = QWidget()
        self.diff_banner.setFixedHeight(34)
        self.diff_banner.setStyleSheet("background-color: #1a1625; border-bottom: 1px solid #7c3aed; padding: 2px 8px;")
        db_layout = QHBoxLayout(self.diff_banner)
        db_layout.setContentsMargins(8, 0, 8, 0)
        db_layout.setSpacing(8)

        self.lbl_diff_info = QLabel()
        self.lbl_diff_info.setStyleSheet("color: #d8b4fe; font-size: 11px; border:none; background:transparent;")
        db_layout.addWidget(self.lbl_diff_info)
        db_layout.addStretch()

        self.btn_split_diff_prev = QPushButton("▲")
        self.btn_split_diff_prev.setFixedSize(24, 22)
        self.btn_split_diff_prev.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_split_diff_prev.setToolTip(i18n.t("diff_prev_change"))
        self.btn_split_diff_prev.setStyleSheet("QPushButton { background: #27272a; color: #e2e8f0; border: 1px solid #3f3f46; border-radius: 4px; font-size: 10px; } QPushButton:hover { background: #3f3f46; }")
        self.btn_split_diff_prev.clicked.connect(lambda: self.navigate_diff_hunk(-1))
        db_layout.addWidget(self.btn_split_diff_prev)

        self.btn_split_diff_next = QPushButton("▼")
        self.btn_split_diff_next.setFixedSize(24, 22)
        self.btn_split_diff_next.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_split_diff_next.setToolTip(i18n.t("diff_next_change"))
        self.btn_split_diff_next.setStyleSheet("QPushButton { background: #27272a; color: #e2e8f0; border: 1px solid #3f3f46; border-radius: 4px; font-size: 10px; } QPushButton:hover { background: #3f3f46; }")
        self.btn_split_diff_next.clicked.connect(lambda: self.navigate_diff_hunk(1))
        db_layout.addWidget(self.btn_split_diff_next)

        self.btn_switch_single = QPushButton("✕ Tekil Görünüme Dön")
        self.btn_switch_single.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_switch_single.setStyleSheet("background: #27272a; color: #e2e8f0; font-size: 11px; border: 1px solid #3f3f46; border-radius: 4px; padding: 3px 8px;")
        self.btn_switch_single.clicked.connect(self._user_switch_to_single_view)
        db_layout.addWidget(self.btn_switch_single)

        self.btn_accept_diff = QPushButton()
        self.btn_accept_diff.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_accept_diff.setStyleSheet("background: #059669; color: #fff; font-size: 11px; font-weight: bold; border-radius: 4px; padding: 3px 10px; border:none;")
        self.btn_accept_diff.clicked.connect(self.accept_diff_view)
        db_layout.addWidget(self.btn_accept_diff)

        self.btn_reject_diff = QPushButton()
        self.btn_reject_diff.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_reject_diff.setStyleSheet("background: #dc2626; color: #fff; font-size: 11px; font-weight: bold; border-radius: 4px; padding: 3px 10px; border:none;")
        self.btn_reject_diff.clicked.connect(self.reject_diff_view)
        db_layout.addWidget(self.btn_reject_diff)

        self.diff_banner.hide()
        layout.addWidget(self.diff_banner)

        # 5. Editör Stack
        self.editor_stack = QStackedWidget()

        self.page_normal = QWidget()
        pn_layout = QHBoxLayout(self.page_normal)
        pn_layout.setContentsMargins(0, 0, 0, 0)
        pn_layout.setSpacing(0)

        self.editor = QScintillaEditor()
        self.editor.color_picked_signal.connect(self.save_current_file)
        self.editor.cursor_position_changed.connect(self._update_cursor_status)
        self.editor.textChanged.connect(self._on_editor_text_changed)
        self.editor.inline_ai_requested.connect(self.inline_ai_bar.show_prompt_bar)
        self.inline_ai_bar.close_requested.connect(self.editor.setFocus)
        self.editor.find_requested.connect(self.toggle_find_bar)
        self.editor.goto_line_requested.connect(self._focus_goto_line)
        pn_layout.addWidget(self.editor, 1)

        self.minimap = CodeMinimap(self.editor)
        pn_layout.addWidget(self.minimap)
        self.editor.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        self.editor_stack.addWidget(self.page_normal)

        self.diff_splitter = QSplitter(Qt.Orientation.Horizontal)
        self.diff_splitter.setChildrenCollapsible(False)

        left_box = QWidget()
        l_layout = QVBoxLayout(left_box)
        l_layout.setContentsMargins(0, 0, 0, 0)
        self.lbl_left_hdr = QLabel()
        self.lbl_left_hdr.setFixedHeight(22)
        self.lbl_left_hdr.setStyleSheet("background: #18181b; color: #f87171; font-size: 10px; font-weight: bold; border-bottom: 1px solid #27272a;")
        l_layout.addWidget(self.lbl_left_hdr)
        self.diff_editor_left = QScintillaEditor()
        self.diff_editor_left.setReadOnly(True)
        l_layout.addWidget(self.diff_editor_left, 1)
        self.diff_splitter.addWidget(left_box)

        right_box = QWidget()
        r_layout = QVBoxLayout(right_box)
        r_layout.setContentsMargins(0, 0, 0, 0)
        self.lbl_right_hdr = QLabel()
        self.lbl_right_hdr.setFixedHeight(22)
        self.lbl_right_hdr.setStyleSheet("background: #18181b; color: #4ade80; font-size: 10px; font-weight: bold; border-bottom: 1px solid #27272a;")
        r_layout.addWidget(self.lbl_right_hdr)
        self.diff_editor_right = QScintillaEditor()
        r_layout.addWidget(self.diff_editor_right, 1)
        self.diff_splitter.addWidget(right_box)

        self.diff_editor_left.verticalScrollBar().valueChanged.connect(self._on_diff_left_scrolled)
        self.diff_editor_right.verticalScrollBar().valueChanged.connect(self._on_diff_right_scrolled)

        self.editor_stack.addWidget(self.diff_splitter)
        self.page_welcome = self._build_welcome_page()
        self.editor_stack.addWidget(self.page_welcome)
        self.editor_stack.setCurrentWidget(self.page_welcome)
        layout.addWidget(self.editor_stack, 1)

        # 6. Alt Durum Çubuğu
        self.status_bar = QWidget()
        self.status_bar.setFixedHeight(22)
        self.status_bar.setStyleSheet("background: #18181b; border-top: 1px solid #27272a; padding: 0 8px;")
        sb_layout = QHBoxLayout(self.status_bar)
        sb_layout.setContentsMargins(8, 0, 8, 0)
        sb_layout.setSpacing(12)

        self.lbl_git_branch = QLabel("")
        self.lbl_git_branch.setStyleSheet(
            "color: #a78bfa; background: rgba(167, 139, 250, 0.12); border: 1px solid rgba(167, 139, 250, 0.3); "
            "border-radius: 3px; padding: 0px 6px; font-family: monospace; font-size: 10px; font-weight: bold;"
        )
        self.lbl_git_branch.hide()
        sb_layout.addWidget(self.lbl_git_branch)

        self.lbl_cursor_pos = QLabel("Ln 1, Col 1")
        self.lbl_cursor_pos.setStyleSheet("color: #a1a1aa; font-family: monospace; font-size: 10px;")
        sb_layout.addWidget(self.lbl_cursor_pos)

        self.lbl_encoding = QLabel("UTF-8")
        self.lbl_encoding.setStyleSheet("color: #71717a; font-family: monospace; font-size: 10px;")
        sb_layout.addWidget(self.lbl_encoding)

        self.lbl_spaces = QLabel(i18n.t("status_bar_shortcuts"))
        self.lbl_spaces.setStyleSheet("color: #71717a; font-family: monospace; font-size: 10px;")
        sb_layout.addWidget(self.lbl_spaces)

        sb_layout.addStretch()

        self.lbl_lang = QLabel("Plain Text")
        self.lbl_lang.setStyleSheet("color: #38bdf8; font-family: monospace; font-size: 10px; font-weight: bold;")
        sb_layout.addWidget(self.lbl_lang)

        layout.addWidget(self.status_bar)

        for w in (self.editor, self.diff_editor_left, self.diff_editor_right, self.tab_bar.tabBar()):
            w.installEventFilter(self)
            if hasattr(w, "viewport") and w.viewport() is not None:
                w.viewport().installEventFilter(self)

        settings.editor_theme_changed.connect(self.apply_theme_to_all)
        settings.font_sizes_changed.connect(self._on_font_sizes_changed)
        i18n.language_changed.connect(self.retranslate_ui)

        self.save_shortcut = QShortcut(QKeySequence("Ctrl+S"), self)
        self.save_shortcut.activated.connect(self.save_current_file)
        self.retranslate_ui()

    def _build_welcome_page(self):
        scroll = QScrollArea()
        scroll.setObjectName("editorWelcomePage")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        page = QWidget()
        page.setObjectName("editorWelcomePage")
        outer = QVBoxLayout(page)
        outer.setContentsMargins(24, 20, 24, 20)
        outer.addStretch(1)

        card = QWidget()
        card.setObjectName("editorWelcomeCard")
        card.setMinimumWidth(520)
        card.setMaximumWidth(640)
        card.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        c_layout = QVBoxLayout(card)
        c_layout.setContentsMargins(32, 26, 32, 26)
        c_layout.setSpacing(12)

        self.lbl_welcome_logo = QLabel()
        self.lbl_welcome_logo.setFixedSize(68, 68)
        self.lbl_welcome_logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_welcome_logo.setPixmap(get_app_logo_pixmap(64, color="#94a3b8"))
        self.lbl_welcome_logo.setStyleSheet("background: transparent; border: none;")
        c_layout.addWidget(self.lbl_welcome_logo, alignment=Qt.AlignmentFlag.AlignCenter)

        self.lbl_welcome_title = QLabel("Linux AI Builder")
        self.lbl_welcome_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_welcome_title.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.lbl_welcome_title.setStyleSheet("font-size: 19px; font-weight: bold; color: #38bdf8; background: transparent; border: none; padding: 2px 0;")
        c_layout.addWidget(self.lbl_welcome_title)

        self.lbl_welcome_sub = QLabel(i18n.t("welcome_subtitle"))
        self.lbl_welcome_sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_welcome_sub.setWordWrap(True)
        self.lbl_welcome_sub.setMinimumHeight(40)
        self.lbl_welcome_sub.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.lbl_welcome_sub.setStyleSheet("font-size: 12.5px; color: #94a3b8; background: transparent; border: none; padding: 4px 6px;")
        c_layout.addWidget(self.lbl_welcome_sub)

        c_layout.addSpacing(4)
        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)
        btn_row.addStretch()

        self.btn_welcome_new = QPushButton(f" {i18n.t('welcome_btn_new_project')}")
        self.btn_welcome_new.setIcon(get_svg_icon("folder_new", color="#ffffff", size=14))
        self.btn_welcome_new.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_welcome_new.setMinimumHeight(36)
        self.btn_welcome_new.setStyleSheet("QPushButton { background: #2563eb; color: #ffffff; border: none; border-radius: 7px; padding: 8px 16px; font-size: 12.5px; font-weight: bold; } QPushButton:hover { background: #1d4ed8; }")
        self.btn_welcome_new.clicked.connect(self.new_project_requested.emit)
        btn_row.addWidget(self.btn_welcome_new)

        self.btn_welcome_open = QPushButton(f" {i18n.t('welcome_btn_open_folder')}")
        self.btn_welcome_open.setIcon(get_svg_icon("folder_open", color="#38bdf8", size=14))
        self.btn_welcome_open.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_welcome_open.setMinimumHeight(36)
        self.btn_welcome_open.setStyleSheet("QPushButton { background: rgba(56, 189, 248, 0.12); color: #38bdf8; border: 1px solid rgba(56, 189, 248, 0.45); border-radius: 7px; padding: 8px 16px; font-size: 12.5px; font-weight: bold; } QPushButton:hover { background: rgba(56, 189, 248, 0.22); }")
        self.btn_welcome_open.clicked.connect(self.open_folder_requested.emit)
        btn_row.addWidget(self.btn_welcome_open)

        self.btn_welcome_archive = QPushButton(f" {i18n.t('welcome_btn_open_archive')}")
        self.btn_welcome_archive.setIcon(get_svg_icon("archive_open", color="#a78bfa", size=14))
        self.btn_welcome_archive.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_welcome_archive.setMinimumHeight(36)
        self.btn_welcome_archive.setStyleSheet("QPushButton { background: rgba(167, 139, 250, 0.12); color: #c4b5fd; border: 1px solid rgba(167, 139, 250, 0.45); border-radius: 7px; padding: 8px 16px; font-size: 12.5px; font-weight: bold; } QPushButton:hover { background: rgba(167, 139, 250, 0.22); }")
        self.btn_welcome_archive.clicked.connect(self.open_archive_requested.emit)
        btn_row.addWidget(self.btn_welcome_archive)

        btn_row.addStretch()
        c_layout.addLayout(btn_row)

        c_layout.addSpacing(8)
        self.lbl_welcome_shortcuts = QLabel()
        self.lbl_welcome_shortcuts.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_welcome_shortcuts.setWordWrap(False)
        self.lbl_welcome_shortcuts.setMinimumHeight(46)
        self.lbl_welcome_shortcuts.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.lbl_welcome_shortcuts.setStyleSheet("font-family: monospace; font-size: 11px; color: #71717a; background: transparent; border: none; padding: 4px 0;")
        c_layout.addWidget(self.lbl_welcome_shortcuts)
        self._update_welcome_shortcuts_text()

        outer.addWidget(card, alignment=Qt.AlignmentFlag.AlignCenter)
        outer.addStretch(1)
        scroll.setWidget(page)
        return scroll

    def _update_welcome_shortcuts_text(self):
        if hasattr(self, "lbl_welcome_shortcuts"):
            self.lbl_welcome_shortcuts.setText(
                f"Ctrl+P · {i18n.t('welcome_hint_quick_open')}   |   "
                f"Ctrl+Shift+F · {i18n.t('welcome_hint_global_search')}   |   "
                f"Ctrl+K · {i18n.t('welcome_hint_inline_ai')}\n"
                f"Ctrl+F · {i18n.t('welcome_hint_find')}   |   "
                f"Ctrl+D · {i18n.t('welcome_hint_multicursor')}   |   "
                f"Ctrl+S · {i18n.t('welcome_hint_save')}"
            )

    def update_ui_theme(self, theme_mode):
        is_light = (theme_mode == "light")
        self._is_light_theme = is_light
        bg_bar = "#f8fafc" if is_light else "#18181b"
        bg_tab = "#e2e8f0" if is_light else "#18181b"
        bg_tab_sel = "#ffffff" if is_light else "#1e1e1e"
        bg_input = "#ffffff" if is_light else "#1e1e24"
        bg_btn = "#e2e8f0" if is_light else "#27272a"
        border = "#cbd5e1" if is_light else "#27272a"
        border_ctrl = "#94a3b8" if is_light else "#3f3f46"
        txt_main = "#0f172a" if is_light else "#e2e8f0"
        txt_muted = "#475569" if is_light else "#94a3b8"
        accent = "#0284c7" if is_light else "#38bdf8"

        self.tab_bar.setStyleSheet(f"""
            QTabWidget::pane {{ border: none; background: {bg_tab_sel}; }}
            QTabBar {{ background: {bg_tab}; border-bottom: 1px solid {border}; }}
            QTabBar::tab {{
                background: {bg_tab}; color: {txt_muted}; padding: 6px 6px 6px 12px;
                margin-right: 1px; border: none; border-top: 2px solid transparent;
                font-size: 12px; font-family: 'Inter', sans-serif;
            }}
            QTabBar::tab:selected {{
                background: {bg_tab_sel}; color: {accent}; border-top: 2px solid {accent}; font-weight: 600;
            }}
            QTabBar::tab:hover:!selected {{ background: {"#f1f5f9" if is_light else "#202024"}; color: {txt_main}; }}
        """)
        self.breadcrumb_bar.setStyleSheet(f"background-color: {bg_bar}; border-bottom: 1px solid {border}; padding: 0 8px;")
        self.status_bar.setStyleSheet(f"background: {bg_bar}; border-top: 1px solid {border}; padding: 0 8px;")
        self.find_bar.setStyleSheet(f"background: {bg_bar}; border-bottom: 1px solid {border}; padding: 2px 8px;")
        self.lbl_filepath.setStyleSheet(f"color: {txt_muted}; font-size: 11px; font-family: monospace; border: none; background: transparent;")
        self.btn_copy.setStyleSheet(f"background: {bg_tab_sel}; color: {txt_main}; border: 1px solid {border}; border-radius: 4px; padding: 2px 8px; font-size: 10px;")
        self.cb_symbols.setStyleSheet(f"QComboBox {{ background: {bg_input}; color: {accent}; border: 1px solid {border_ctrl}; border-radius: 4px; padding: 1px 6px; font-size: 10.5px; font-family: monospace; }} QComboBox::drop-down {{ border: none; }}")
        self.btn_find_bar.setStyleSheet(f"background: transparent; color: {txt_muted}; border: 1px solid {border_ctrl}; border-radius: 4px; padding: 1px 6px; font-size: 10px;")
        self.btn_minimap.setStyleSheet(f"background: transparent; color: {txt_muted}; border: 1px solid {border_ctrl}; border-radius: 4px; padding: 1px 6px; font-size: 10px;")
        self.txt_find.setStyleSheet(f"background: {bg_input}; color: {txt_main}; border: 1px solid {border_ctrl}; border-radius: 4px; padding: 2px 6px; font-size: 11px;")
        self.txt_replace.setStyleSheet(f"background: {bg_input}; color: {txt_main}; border: 1px solid {border_ctrl}; border-radius: 4px; padding: 2px 6px; font-size: 11px;")
        self.txt_goto_line.setStyleSheet(f"background: {bg_input}; color: {accent}; border: 1px solid {border_ctrl}; border-radius: 4px; padding: 2px 6px; font-size: 11px;")
        self.btn_f_next.setStyleSheet(f"background: {bg_btn}; color: {txt_main}; border: 1px solid {border_ctrl}; border-radius: 4px; padding: 2px 8px; font-size: 10.5px;")

        diff_bg = "#f5f3ff" if is_light else "#1a1625"
        diff_txt = "#6d28d9" if is_light else "#d8b4fe"
        self.diff_banner.setStyleSheet(f"background-color: {diff_bg}; border-bottom: 1px solid #7c3aed; padding: 2px 8px;")
        self.lbl_diff_info.setStyleSheet(f"color: {diff_txt}; font-size: 11px; border: none; background: transparent;")
        self.lbl_left_hdr.setStyleSheet(f"background: {bg_bar}; color: {'#dc2626' if is_light else '#f87171'}; font-size: 10px; font-weight: bold; border-bottom: 1px solid {border};")
        self.lbl_right_hdr.setStyleSheet(f"background: {bg_bar}; color: {'#059669' if is_light else '#4ade80'}; font-size: 10px; font-weight: bold; border-bottom: 1px solid {border};")
        self.btn_switch_single.setStyleSheet(f"background: {bg_btn}; color: {txt_main}; font-size: 11px; border: 1px solid {border_ctrl}; border-radius: 4px; padding: 3px 8px;")

        nav_btn_css = f"QPushButton {{ background: {bg_btn}; color: {txt_main}; border: 1px solid {border_ctrl}; border-radius: 4px; font-size: 9px; }} QPushButton:hover {{ background: {border_ctrl}; }}"
        for b in (self.btn_diff_prev, self.btn_diff_next, self.btn_split_diff_prev, self.btn_split_diff_next):
            b.setStyleSheet(nav_btn_css)

        if hasattr(self, "lbl_welcome_logo"):
            self.lbl_welcome_logo.setPixmap(get_app_logo_pixmap(64, color="#475569" if is_light else "#94a3b8"))
            self.lbl_welcome_title.setStyleSheet(f"font-size: 19px; font-weight: bold; color: {accent}; background: transparent; border: none; padding: 2px 0;")
            self.lbl_welcome_sub.setStyleSheet(f"font-size: 12.5px; color: {txt_muted}; background: transparent; border: none; padding: 4px 6px;")
            self.lbl_welcome_shortcuts.setStyleSheet(f"font-family: monospace; font-size: 11px; color: {'#64748b' if is_light else '#71717a'}; background: transparent; border: none; padding: 4px 0;")

        # Açık sekmelerdeki kapatma (×) ikonlarını tema rengiyle güncelle
        close_col = "#475569" if is_light else "#e2e8f0"
        tb = self.tab_bar.tabBar()
        for i in range(tb.count()):
            btn = tb.tabButton(i, tb.ButtonPosition.RightSide)
            if isinstance(btn, QPushButton):
                btn.setIcon(get_svg_icon("x", color=close_col, size=10))

    def _on_diff_left_scrolled(self, val):
        if self._syncing_diff_scroll:
            return
        self._syncing_diff_scroll = True
        try:
            sb = self.diff_editor_right.verticalScrollBar()
            sb.setValue(min(val, sb.maximum()))
        finally:
            self._syncing_diff_scroll = False

    def _on_diff_right_scrolled(self, val):
        if self._syncing_diff_scroll:
            return
        self._syncing_diff_scroll = True
        try:
            sb = self.diff_editor_left.verticalScrollBar()
            sb.setValue(min(val, sb.maximum()))
        finally:
            self._syncing_diff_scroll = False

    def toggle_find_bar(self):
        if self.find_bar.isVisible():
            self.find_bar.hide()
        else:
            self.find_bar.show()
            sel = self.editor.selectedText().strip()
            if sel:
                self.txt_find.setText(sel)
            self.txt_find.setFocus()
            self.txt_find.selectAll()

    def _focus_goto_line(self):
        self.find_bar.show()
        self.txt_goto_line.setFocus()
        self.txt_goto_line.selectAll()

    def _on_goto_line_entered(self):
        val = self.txt_goto_line.text().strip()
        if val.isdigit():
            self.goto_line(self.current_active_path, int(val))

    def _on_find_text_changed(self, q):
        if not q:
            return
        if self.editor.hasSelectedText():
            l_from, c_from, _, _ = self.editor.getSelection()
            found = self.editor.findFirst(q, False, False, False, True, True, l_from, c_from)
        else:
            found = self.editor.findFirst(q, False, False, False, True, True)
        if not found:
            self.editor.findFirst(q, False, False, False, True, True, 0, 0)

    def find_next(self):
        q = self.txt_find.text()
        if not q:
            return
        found = self.editor.findFirst(q, False, False, False, True, True)
        if not found:
            self.editor.findFirst(q, False, False, False, True, True, 0, 0)

    def replace_all_in_editor(self):
        q = self.txt_find.text()
        rep = self.txt_replace.text()
        if not q:
            return
        cur_txt = self.editor.text()
        if q in cur_txt:
            first_vis = self.editor.firstVisibleLine()
            self.editor.beginUndoAction()
            self.editor.selectAll()
            self.editor.replaceSelectedText(cur_txt.replace(q, rep))
            self.editor.endUndoAction()
            self.editor.SendScintilla(QsciScintilla.SCI_SETFIRSTVISIBLELINE, first_vis)

    def _rebuild_symbol_outline(self, code_text):
        self.cb_symbols.blockSignals(True)
        self.cb_symbols.clear()
        self.cb_symbols.addItem(get_svg_icon("zap", color="#38bdf8", size=12), i18n.t("symbol_jump"), -1)
        if not code_text:
            self.cb_symbols.blockSignals(False)
            return

        symbol_regex = re.compile(
            r'^\s*(?:'
            r'(?:async\s+)?def\s+([a-zA-Z0-9_]+)|'
            r'class\s+([a-zA-Z0-9_]+)|'
            r'(?:export\s+)?(?:async\s+)?function\s+([a-zA-Z0-9_]+)|'
            r'(?:const|let|var)\s+([a-zA-Z0-9_]+)\s*=\s*(?:async\s*)?\(|'
            r'(?:void|int|bool|float|String)\s+([a-zA-Z0-9_]+)\s*\(|'
            r'<(?:section|header|footer|nav|main|div)\s+[^>]*id=[\'"]([^\'"]+)[\'"]'
            r')'
        )
        count = 0
        for idx, line in enumerate(code_text.splitlines()):
            m = symbol_regex.search(line)
            if m:
                sym_name = next((g for g in m.groups() if g), None)
                if sym_name:
                    self.cb_symbols.addItem(f"Ln {idx+1}: {sym_name}", idx + 1)
                    count += 1
                    if count >= 60:
                        break
        self.cb_symbols.blockSignals(False)

    def _on_symbol_selected(self, index):
        line_no = self.cb_symbols.itemData(index)
        if isinstance(line_no, int) and line_no > 0:
            self.goto_line(self.current_active_path, line_no)

    def _update_cursor_status(self, line, col):
        self.lbl_cursor_pos.setText(f"Ln {line}, Col {col}")

    def _on_editor_text_changed(self):
        if self._programmatic_editor_update or not self.current_active_path:
            return
        current_text = self.editor.text()
        self.file_contents[self.current_active_path] = current_text
        disk_content = self.disk_contents.get(self.current_active_path, "")
        fname = os.path.basename(self.current_active_path)

        if self.current_active_path in self.open_files:
            idx = self.open_files[self.current_active_path]
            if current_text != disk_content and not self.is_streaming:
                self.dirty_files.add(self.current_active_path)
                self.tab_bar.setTabText(idx, f"{fname} •")
            else:
                self.dirty_files.discard(self.current_active_path)
                self.tab_bar.setTabText(idx, fname)

    def _on_inline_prompt_submitted(self, prompt):
        selected = self.editor.selectedText()
        if not selected:
            line, _ = self.editor.getCursorPosition()
            selected = self.editor.text(line)
        self.inline_ai_prompt_submitted.emit(self.current_active_path, selected, prompt)

    def _on_font_sizes_changed(self):
        theme = settings.get("editor_theme", "vscode_dark")
        font_size = settings.get("font_size_editor", 11)
        self.apply_theme_to_all(theme, font_size)

    def retranslate_ui(self):
        if not self.current_active_path:
            self.lbl_filepath.setText(i18n.t("no_file_selected"))
        self.btn_jump_live.setText(i18n.t("btn_jump_live").replace("{sec}", str(self.countdown_seconds)))
        self.btn_find_bar.setText(f" {i18n.t('btn_find')}")
        self.btn_diff_mode.setText(f" {i18n.t('btn_diff_inspect')}")
        self.btn_minimap.setText(f" {i18n.t('btn_minimap')}")
        self.btn_copy.setText(f" {i18n.t('copy_code')}")
        self.lbl_diff_info.setText(i18n.t("diff_banner_info"))
        self.btn_switch_single.setText(i18n.t("btn_switch_single"))
        self.btn_accept_diff.setText(i18n.t("diff_btn_accept"))
        self.btn_reject_diff.setText(i18n.t("diff_btn_reject"))
        self.lbl_left_hdr.setText(i18n.t("diff_left_header"))
        self.lbl_right_hdr.setText(i18n.t("diff_right_header"))
        self.txt_find.setPlaceholderText(i18n.t("find_placeholder"))
        self.txt_replace.setPlaceholderText(i18n.t("replace_placeholder"))
        self.txt_goto_line.setPlaceholderText(i18n.t("goto_line_placeholder"))
        if hasattr(self, "btn_f_next"):
            self.btn_f_next.setText(i18n.t("find_next"))
        if hasattr(self, "btn_rep_all"):
            self.btn_rep_all.setText(i18n.t("replace_all"))
        if hasattr(self, "lbl_spaces"):
            self.lbl_spaces.setText(i18n.t("status_bar_shortcuts"))
        self.cb_symbols.setToolTip(i18n.t("symbol_jump_tooltip"))
        self.btn_find_bar.setToolTip(i18n.t("find_btn_tooltip"))
        self.btn_diff_prev.setToolTip(i18n.t("diff_prev_change"))
        self.btn_diff_next.setToolTip(i18n.t("diff_next_change"))
        self.btn_split_diff_prev.setToolTip(i18n.t("diff_prev_change"))
        self.btn_split_diff_next.setToolTip(i18n.t("diff_next_change"))
        if self.cb_symbols.count() > 0:
            self.cb_symbols.setItemText(0, i18n.t("symbol_jump"))
            self.cb_symbols.setItemIcon(0, get_svg_icon("zap", color="#38bdf8", size=12))
        if hasattr(self, "lbl_welcome_sub"):
            self.lbl_welcome_sub.setText(i18n.t("welcome_subtitle"))
            self.btn_welcome_new.setText(f" {i18n.t('welcome_btn_new_project')}")
            self.btn_welcome_open.setText(f" {i18n.t('welcome_btn_open_folder')}")
            if hasattr(self, "btn_welcome_archive"):
                self.btn_welcome_archive.setText(f" {i18n.t('welcome_btn_open_archive')}")
            self._update_welcome_shortcuts_text()

    def _copy_code(self):
        QApplication.clipboard().setText(self.editor.text())
        self.btn_copy.setText(f"✓ {i18n.t('copied')}")
        QTimer.singleShot(1400, lambda: self.btn_copy.setText(f" {i18n.t('copy_code')}"))

    def _get_file_type_icon(self, filename):
        ext = filename.split('.')[-1].lower() if '.' in filename else ''
        if ext in ("html", "htm"): return get_svg_icon("preview", color="#f97316", size=13)
        elif ext == "css": return get_svg_icon("code", color="#38bdf8", size=13)
        elif ext in ("js", "ts", "jsx", "tsx"): return get_svg_icon("code", color="#facc15", size=13)
        elif ext in ("py", "pyw"): return get_svg_icon("code", color="#4ade80", size=13)
        elif ext in ("php", "phtml"): return get_svg_icon("code", color="#c084fc", size=13)
        elif ext == "json": return get_svg_icon("code", color="#fbbf24", size=13)
        elif ext in ("c", "cpp", "h", "hpp", "ino"): return get_svg_icon("code", color="#60a5fa", size=13)
        elif ext == "rs": return get_svg_icon("code", color="#f87171", size=13)
        elif ext in ("md", "markdown"): return get_svg_icon("plan", color="#94a3b8", size=13)
        return get_svg_icon("code", color="#a1a1aa", size=13)

    # =========================================================================
    # 5 SANİYE SEKME VE KOD İNCELEME KURALI
    # =========================================================================
    def _pause_live_follow(self):
        """Kullanıcı canlı akış esnasında başka sekmeye geçtiğinde veya fare/klavye kullandığında sayacı başlatır."""
        if not self.is_streaming:
            return
        self.user_is_scrolled_up = True
        cfg_sec = int(settings.get("idle_return_seconds", 5))
        self.countdown_seconds = cfg_sec
        self.btn_jump_live.setText(i18n.t("btn_jump_live").replace("{sec}", str(self.countdown_seconds)))
        self.btn_jump_live.show()
        self.idle_timer.start(cfg_sec * 1000)
        if not self.countdown_timer.isActive():
            self.countdown_timer.start()

    def _on_countdown_tick(self):
        if not self.is_streaming or not self.user_is_scrolled_up:
            self.countdown_timer.stop()
            return
        self.countdown_seconds = max(1, self.countdown_seconds - 1)
        self.btn_jump_live.setText(i18n.t("btn_jump_live").replace("{sec}", str(self.countdown_seconds)))

    def eventFilter(self, watched, event):
        if watched is self.tab_bar.tabBar() and event.type() == QEvent.Type.MouseButtonRelease:
            if event.button() == Qt.MouseButton.MiddleButton:
                tab_idx = self.tab_bar.tabBar().tabAt(event.pos())
                if tab_idx >= 0:
                    path = self.tab_bar.tabBar().tabData(tab_idx)
                    if path:
                        self._close_tab_by_path(path)
                        return True
        if self.is_streaming:
            if event.type() in (QEvent.Type.Wheel, QEvent.Type.MouseButtonPress, QEvent.Type.KeyPress):
                self._pause_live_follow()
            elif event.type() == QEvent.Type.MouseMove and event.buttons() != Qt.MouseButton.NoButton:
                self._pause_live_follow()
        return super().eventFilter(watched, event)

    def _sync_open_files_from_tab_bar(self):
        new_map = {}
        tb = self.tab_bar.tabBar()
        for i in range(self.tab_bar.count()):
            p = tb.tabData(i)
            if p:
                new_map[p] = i
        self.open_files = new_map

    def _on_tab_moved(self, _from_idx, _to_idx):
        self._sync_open_files_from_tab_bar()

    def _show_tab_context_menu(self, pos):
        tb = self.tab_bar.tabBar()
        tab_idx = tb.tabAt(pos)
        if tab_idx < 0:
            return
        target_path = tb.tabData(tab_idx)
        if not target_path:
            return

        menu = QMenu(self)
        act_close = menu.addAction(i18n.t("tab_ctx_close"))
        act_close_others = menu.addAction(i18n.t("tab_ctx_close_others"))
        act_close_all = menu.addAction(i18n.t("tab_ctx_close_all"))
        menu.addSeparator()
        act_copy_path = menu.addAction(i18n.t("ctx_copy_path"))

        chosen = menu.exec(tb.mapToGlobal(pos))
        if chosen == act_close:
            self._close_tab_by_path(target_path)
        elif chosen == act_close_others:
            for p in list(self.open_files.keys()):
                if p != target_path:
                    self._close_tab_by_path(p)
        elif chosen == act_close_all:
            self.close_all_tabs()
        elif chosen == act_copy_path:
            rel = (
                os.path.relpath(target_path, self.current_workspace_root)
                if self.current_workspace_root and target_path.startswith(self.current_workspace_root)
                else target_path
            )
            QApplication.clipboard().setText(rel)

    def update_git_branch(self, project_dir=""):
        target = project_dir or self.current_workspace_root or self.current_active_path
        if project_dir:
            self.current_workspace_root = os.path.abspath(project_dir)
        branch = read_git_branch(target)
        if branch:
            self.lbl_git_branch.setText(f"⎇ {branch}")
            self.lbl_git_branch.show()
        else:
            self.lbl_git_branch.hide()

    def refresh_diagnostics_for_active_file(self):
        if not self.current_active_path or not os.path.isfile(self.current_active_path):
            self.editor.clear_diagnostics()
            return
        issues = ProjectDiagnosticsEngine.audit_file(self.current_active_path)
        self.editor.set_diagnostics(issues)

    def _update_diff_nav_ui(self, red_lines=None, green_lines=None):
        anchors = extract_diff_hunk_anchors(red_lines, green_lines)
        self._diff_hunk_anchors = anchors
        if not anchors:
            self._diff_hunk_cursor = -1
            self._last_diff_counts = (0, 0)
            self.diff_nav_box.hide()
            return
        if self._diff_hunk_cursor < 0 or self._diff_hunk_cursor >= len(anchors):
            self._diff_hunk_cursor = 0
        add_cnt = len(green_lines or [])
        del_cnt = len(red_lines or [])
        self._last_diff_counts = (add_cnt, del_cnt)
        self.lbl_diff_stats.setText(f"+{add_cnt} -{del_cnt} · {self._diff_hunk_cursor + 1}/{len(anchors)}")
        self.diff_nav_box.show()

    def navigate_diff_hunk(self, step):
        if not self._diff_hunk_anchors:
            return
        total = len(self._diff_hunk_anchors)
        self._diff_hunk_cursor = (self._diff_hunk_cursor + step) % total
        target_line = self._diff_hunk_anchors[self._diff_hunk_cursor]
        add_cnt, del_cnt = self._last_diff_counts
        self.lbl_diff_stats.setText(f"+{add_cnt} -{del_cnt} · {self._diff_hunk_cursor + 1}/{total}")
        if self.editor_stack.currentIndex() == 1:
            self.diff_editor_left.center_line(target_line)
            self.diff_editor_right.center_line(target_line)
        else:
            self.editor.center_line(target_line)

    def _on_idle_return_timeout(self):
        self._force_return_to_live()

    def _force_return_to_live(self):
        """5 saniye hareketsizlik sonunda düzenlenen dosyanın sekmesine döner ve değiştirilen satıra sıçrar."""
        self.user_is_scrolled_up = False
        self.countdown_timer.stop()
        self.idle_timer.stop()
        self.btn_jump_live.hide()

        if self.streaming_file_path and os.path.exists(self.streaming_file_path):
            if self.current_active_path != self.streaming_file_path:
                self.open_file(self.streaming_file_path, user_initiated=False)
            else:
                latest_code = self.file_contents.get(self.streaming_file_path, "")
                if latest_code and self.editor.text() != latest_code:
                    self._set_editor_text_safely(self.editor, latest_code)
                self._apply_saved_diff_markers(self.streaming_file_path)

        if self.streaming_target_line >= 0:
            if self.editor_stack.currentIndex() == 1:
                self.diff_editor_left.center_line(self.streaming_target_line)
                self.diff_editor_right.center_line(self.streaming_target_line)
            else:
                self.editor.center_line(self.streaming_target_line)

    def _set_editor_text_safely(self, editor_widget, text, preserve_scroll=False):
        self._programmatic_editor_update = True
        first_vis = editor_widget.firstVisibleLine() if preserve_scroll else 0
        line, col = editor_widget.getCursorPosition() if preserve_scroll else (0, 0)
        editor_widget.setText(text)
        if preserve_scroll:
            editor_widget.setCursorPosition(min(line, max(0, editor_widget.lines() - 1)), col)
            editor_widget.SendScintilla(QsciScintilla.SCI_SETFIRSTVISIBLELINE, first_vis)
        self._programmatic_editor_update = False

    def _apply_saved_diff_markers(self, file_path):
        self.editor.clear_diff_markers()
        if file_path in self.file_diff_state:
            red_lines, green_lines = self.file_diff_state[file_path]
            for l in red_lines:
                self.editor.mark_line_deleted(l)
            for l in green_lines:
                self.editor.mark_line_added(l)
            if not self.is_streaming:
                orig = self.turn_original_contents.get(file_path, "")
                cur = self.file_contents.get(file_path, self.editor.text())
                if orig and cur and orig != cur:
                    _left_r, right_r = compute_intraline_diff_ranges(orig, cur)
                    if right_r:
                        self.editor.highlight_word_diff_ranges(right_r, is_added=True)
            self._update_diff_nav_ui(red_lines, green_lines)
        else:
            self._update_diff_nav_ui([], [])
        self.minimap.update()

    def _toggle_minimap(self):
        is_open = self.btn_minimap.isChecked()
        self.minimap.setVisible(is_open)
        self.editor.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff if is_open else Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )

    def apply_theme_to_all(self, theme_name, font_size):
        self.editor.apply_theme(theme_name, font_size)
        self.diff_editor_left.apply_theme(theme_name, font_size)
        self.diff_editor_right.apply_theme(theme_name, font_size)
        self.minimap.update_theme(theme_name)

    def toggle_diff_split_view(self):
        if self.editor_stack.currentIndex() == 1:
            self._user_switch_to_single_view()
        else:
            if not self.current_active_path:
                return
            self.user_preferred_single_view = False
            orig = self.turn_original_contents.get(self.current_active_path, "")
            current_code = self.editor.text()
            if self.current_active_path not in self.turn_original_contents:
                orig = self.disk_contents.get(self.current_active_path, current_code)
            self.show_diff_split_view(self.current_active_path, orig, current_code)

    def clear_turn_baseline_for_new_run(self):
        """Yeni bir AI isteği başladığında önceki turun referans kodlarını güncel kodla eşitler."""
        for fp, content in list(self.file_contents.items()):
            self.turn_original_contents[fp] = content
        self.file_diff_state.clear()
        self._last_streamed_text.clear()
        self.active_edit_base_contents.clear()

    def _user_switch_to_single_view(self):
        self.user_preferred_single_view = True
        self.close_diff_view()

    def show_diff_split_view(self, file_path, original_code, new_code):
        self.current_active_path = file_path
        filename = os.path.basename(file_path)

        self.diff_editor_left.set_language_by_filename(filename)
        self.diff_editor_right.set_language_by_filename(filename)
        self._set_editor_text_safely(self.diff_editor_left, original_code)
        self._set_editor_text_safely(self.diff_editor_right, new_code)

        del_lines, add_lines = HybridCodeParser.extract_diff_line_ranges(original_code, new_code)

        self.diff_editor_left.clear_diff_markers()
        self.diff_editor_right.clear_diff_markers()

        for l in del_lines:
            self.diff_editor_left.mark_line_deleted(l)
        for l in add_lines:
            self.diff_editor_right.mark_line_added(l)

        left_word_ranges, right_word_ranges = compute_intraline_diff_ranges(original_code, new_code)
        if left_word_ranges:
            self.diff_editor_left.highlight_word_diff_ranges(left_word_ranges, is_added=False)
        if right_word_ranges:
            self.diff_editor_right.highlight_word_diff_ranges(right_word_ranges, is_added=True)
        self._update_diff_nav_ui(del_lines, add_lines)

        self.diff_banner.show()
        self.editor_stack.setCurrentIndex(1)
        self.diff_splitter.setSizes([max(200, self.width() // 2), max(200, self.width() // 2)])

        target = add_lines[-1] if add_lines else (del_lines[0] if del_lines else 0)
        if target >= 0 and not self.user_is_scrolled_up:
            self.diff_editor_left.center_line(target)
            self.diff_editor_right.center_line(target)

    def accept_diff_view(self):
        if not self.current_active_path:
            self.close_diff_view()
            return
        final_code = self.diff_editor_right.text()
        self._set_editor_text_safely(self.editor, final_code)
        self.close_diff_view()
        self.save_current_file()
        self.turn_original_contents[self.current_active_path] = final_code
        self.file_diff_state.pop(self.current_active_path, None)
        self.editor.clear_diff_markers()
        self._update_diff_nav_ui([], [])

    def reject_diff_view(self):
        if not self.current_active_path:
            self.close_diff_view()
            return
        if self.current_active_path in self.turn_original_contents:
            orig = self.turn_original_contents[self.current_active_path]
            self._set_editor_text_safely(self.editor, orig)
            self.close_diff_view()
            self.save_current_file()
        else:
            self.close_diff_view()
        self.file_diff_state.pop(self.current_active_path, None)
        self.editor.clear_diff_markers()
        self._update_diff_nav_ui([], [])

    def close_diff_view(self):
        self.diff_banner.hide()
        if self.current_active_path:
            self.editor_stack.setCurrentIndex(0)
        else:
            self.editor_stack.setCurrentWidget(self.page_welcome)

    def save_current_file(self):
        if self.current_active_path:
            if self.editor_stack.currentIndex() == 1:
                text = self.diff_editor_right.text()
                self._set_editor_text_safely(self.editor, text)
            else:
                text = self.editor.text()
            self.file_contents[self.current_active_path] = text
            try:
                with open(self.current_active_path, "w", encoding="utf-8") as f:
                    f.write(text)
                self.disk_contents[self.current_active_path] = text
                self.dirty_files.discard(self.current_active_path)
                self.file_saved_signal.emit(self.current_active_path)
                fname = os.path.basename(self.current_active_path)
                if self.current_active_path in self.open_files:
                    idx = self.open_files[self.current_active_path]
                    self.tab_bar.setTabText(idx, fname)
                self._rebuild_symbol_outline(text)
                self.refresh_diagnostics_for_active_file()
            except Exception as e:
                print("Dosya diske yazılamadı:", e)

    def reload_all_open_tabs_from_disk(self):
        for file_path in list(self.open_files.keys()):
            if os.path.exists(file_path):
                try:
                    with open(file_path, "r", encoding="utf-8", errors="replace") as f:
                        new_text = f.read()
                    self.file_contents[file_path] = new_text
                    self.disk_contents[file_path] = new_text
                    self.dirty_files.discard(file_path)
                    self.turn_original_contents[file_path] = new_text
                    self.file_diff_state.pop(file_path, None)
                    if file_path in self.open_files:
                        self.tab_bar.setTabText(self.open_files[file_path], os.path.basename(file_path))
                    if self.current_active_path == file_path:
                        self._set_editor_text_safely(self.editor, new_text)
                        self.editor.clear_diff_markers()
                        self._update_diff_nav_ui([], [])
                except Exception as e:
                    print("Geri yükleme sekme okuma hatası:", e)

    def _on_tab_close_btn_clicked(self):
        btn = self.sender()
        if not btn:
            return
        tb = self.tab_bar.tabBar()
        for i in range(tb.count()):
            if tb.tabButton(i, tb.ButtonPosition.RightSide) is btn:
                path = tb.tabData(i)
                if path:
                    self._close_tab_by_path(path)
                return

    def _register_tab_quietly(self, file_path):
        """Kullanıcı başka bir sekmeyi incelerken yeni oluşturulan dosyayı sekme çubuğuna odak çalmadan ekler."""
        file_path = os.path.abspath(file_path)
        if file_path in self.open_files:
            return
        filename = os.path.basename(file_path)
        self.tab_bar.blockSignals(True)
        idx = self.tab_bar.addTab(QWidget(), filename)
        self.tab_bar.setTabIcon(idx, self._get_file_type_icon(filename))

        close_btn = QPushButton()
        close_btn.setFixedSize(16, 16)
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_col = "#475569" if self._is_light_theme else "#e2e8f0"
        close_btn.setIcon(get_svg_icon("x", color=close_col, size=10))
        close_btn.setStyleSheet("""
            QPushButton { background: transparent; border: none; border-radius: 8px; margin-left: 4px; }
            QPushButton:hover { background-color: rgba(239, 68, 68, 0.45); }
        """)
        close_btn.clicked.connect(self._on_tab_close_btn_clicked)
        self.tab_bar.tabBar().setTabData(idx, file_path)
        self.tab_bar.tabBar().setTabButton(idx, self.tab_bar.tabBar().ButtonPosition.RightSide, close_btn)
        self.open_files[file_path] = idx
        self.tab_bar.blockSignals(False)

    def open_file(self, file_path, user_initiated=True):
        if not file_path:
            return
        file_path = os.path.abspath(file_path)
        filename = os.path.basename(file_path)

        if user_initiated and self.is_streaming and file_path != self.streaming_file_path:
            self._pause_live_follow()

        if self.current_active_path and self.current_active_path != file_path and not self.is_streaming:
            if self.editor_stack.currentIndex() == 1:
                # Diff görünümünden başka sekmeye geçerken değişiklikleri sessizce onaylayıp diske YAZMA!
                self.file_contents[self.current_active_path] = self.diff_editor_right.text()
                self.close_diff_view()
            else:
                self.file_contents[self.current_active_path] = self.editor.text()

        # Kaydedilmemiş (dirty) sekme düzenlemelerini koru; sadece temiz dosyalarda diskten tazele
        if os.path.exists(file_path) and os.path.isfile(file_path):
            try:
                with open(file_path, "r", encoding="utf-8", errors="replace") as f:
                    disk_text = f.read()
                self.disk_contents[file_path] = disk_text
                if file_path not in self.dirty_files:
                    if not self.is_streaming or file_path != self.streaming_file_path:
                        self.file_contents[file_path] = disk_text
                if file_path not in self.turn_original_contents:
                    self.turn_original_contents[file_path] = disk_text
            except Exception:
                pass

        content = self.file_contents.get(file_path, "")

        if file_path not in self.open_files:
            self._register_tab_quietly(file_path)

        idx = self.open_files[file_path]
        self.tab_bar.blockSignals(True)
        self.tab_bar.setCurrentIndex(idx)
        self.tab_bar.blockSignals(False)

        self.current_active_path = file_path
        if self.editor_stack.currentWidget() == self.page_welcome:
            self.editor_stack.setCurrentIndex(0)
        self.lbl_filepath.setText(file_path)

        ext = filename.split(".")[-1].upper() if "." in filename else "TEXT"
        self.lbl_lang.setText(ext)

        self.editor.set_language_by_filename(filename)
        self._set_editor_text_safely(self.editor, content)
        self._apply_saved_diff_markers(file_path)
        self.minimap.set_filename(filename)
        self._rebuild_symbol_outline(content)
        self.update_git_branch()
        if not self.is_streaming:
            self.refresh_diagnostics_for_active_file()

    def update_live_stream_content(self, file_path, partial_content):
        filename = os.path.basename(file_path)
        file_path = os.path.abspath(file_path)
        partial_content = (partial_content or "").replace("\r\n", "\n")

        if file_path not in self.turn_original_contents:
            orig_disk = ""
            if os.path.exists(file_path):
                try:
                    with open(file_path, "r", encoding="utf-8", errors="replace") as f:
                        orig_disk = f.read()
                except Exception:
                    pass
            self.turn_original_contents[file_path] = orig_disk

        self.file_contents[file_path] = partial_content
        self.is_streaming = True
        self.streaming_file_path = file_path
        self._register_tab_quietly(file_path)

        orig_code = self.turn_original_contents.get(file_path, "")
        line_cnt = partial_content.count("\n") + (1 if partial_content else 0)
        add_lines = list(range(max(0, line_cnt - 8), line_cnt))
        self.file_diff_state[file_path] = ([], add_lines)
        last_line = max(0, line_cnt - 1)
        self.streaming_target_line = last_line

        if self.user_is_scrolled_up and self.current_active_path != file_path:
            return

        self.editor.set_streaming_mode(True)
        self.minimap.set_streaming_mode(True)

        just_opened = False
        if self.current_active_path != file_path:
            self.open_file(file_path, user_initiated=False)
            just_opened = True

        self.lbl_filepath.setText(f"⚡ {filename} ({i18n.t('editor_live_writing')})")

        prev_text = self._last_streamed_text.get(file_path, "")
        if (
            not just_opened
            and not orig_code.strip()
            and partial_content.startswith(prev_text)
            and len(partial_content) > len(prev_text)
            and self.editor.length() == len(prev_text.encode("utf-8"))
        ):
            delta = partial_content[len(prev_text):]
            prev_line_idx = prev_text.count("\n")
            self._programmatic_editor_update = True
            self.editor.append_stream_text(delta)
            self._programmatic_editor_update = False
            for l_idx in range(max(0, prev_line_idx), line_cnt):
                self.editor.mark_line_added(l_idx)
        elif not just_opened:
            self._set_editor_text_safely(self.editor, partial_content, preserve_scroll=self.user_is_scrolled_up)
            self._apply_saved_diff_markers(file_path)
        else:
            self._apply_saved_diff_markers(file_path)

        self._last_streamed_text[file_path] = partial_content

        if not self.user_is_scrolled_up:
            self.editor.center_line(last_line)

    def on_live_edit_started(self, file_path, search_str):
        file_path = os.path.abspath(file_path)
        self._register_tab_quietly(file_path)

        current_disk = self.file_contents.get(file_path, "")
        if os.path.exists(file_path) and os.path.isfile(file_path):
            try:
                with open(file_path, "r", encoding="utf-8", errors="replace") as f:
                    current_disk = f.read()
            except Exception:
                pass

        if file_path not in self.turn_original_contents:
            self.turn_original_contents[file_path] = current_disk

        self.active_edit_base_contents[file_path] = current_disk
        self.file_contents[file_path] = current_disk
        self._last_streamed_text.pop(file_path, None)

        self.is_streaming = True
        self.streaming_file_path = file_path

        start_idx, end_idx = HybridCodeParser.find_search_block_range(current_disk, search_str)
        red_lines = list(range(start_idx, end_idx))
        self.file_diff_state[file_path] = (red_lines, [])
        self.streaming_target_line = start_idx

        if self.user_is_scrolled_up and self.current_active_path != file_path:
            return

        self.editor.set_streaming_mode(True)
        self.minimap.set_streaming_mode(True)

        if self.current_active_path != file_path:
            self.open_file(file_path, user_initiated=False)

        fname = os.path.basename(file_path)
        self.lbl_filepath.setText(f"⚡ {fname} ({i18n.t('editor_surgical_diff').replace('{line}', str(start_idx + 1))})")
        self._apply_saved_diff_markers(file_path)

        if not self.user_preferred_single_view:
            self.show_diff_split_view(file_path, current_disk, current_disk)
        elif not self.user_is_scrolled_up:
            self.editor.center_line(start_idx)

    def on_live_edit_stream(self, file_path, search_str, partial_replace):
        file_path = os.path.abspath(file_path)
        self._register_tab_quietly(file_path)
        orig_code = self.active_edit_base_contents.get(
            file_path,
            self.turn_original_contents.get(file_path, self.file_contents.get(file_path, ""))
        )

        single_preview, red_lines, green_lines, active_line = HybridCodeParser.build_live_single_view_diff(
            orig_code, search_str, partial_replace
        )
        simulated_code = (
            HybridCodeParser.smart_replace_code(orig_code, search_str, partial_replace)
            if partial_replace is not None else orig_code
        )

        self.file_contents[file_path] = single_preview
        self.file_diff_state[file_path] = (red_lines, green_lines)
        self.streaming_target_line = active_line

        if self.user_is_scrolled_up and self.current_active_path != file_path:
            return

        self.editor.set_streaming_mode(True)
        self.minimap.set_streaming_mode(True)

        if self.current_active_path != file_path:
            self.open_file(file_path, user_initiated=False)

        fname = os.path.basename(file_path)
        self.lbl_filepath.setText(f"⚡ {fname} ({i18n.t('editor_surgical_diff').replace('{line}', str(active_line + 1))})")

        self._set_editor_text_safely(self.editor, single_preview, preserve_scroll=self.user_is_scrolled_up)
        self._apply_saved_diff_markers(file_path)

        if not self.user_preferred_single_view and self.editor_stack.currentIndex() == 1:
            del_lines, add_lines = HybridCodeParser.estimate_edit_lines(orig_code, search_str, partial_replace or "")
            self._set_editor_text_safely(self.diff_editor_right, simulated_code, preserve_scroll=self.user_is_scrolled_up)
            self.diff_editor_left.clear_diff_markers()
            self.diff_editor_right.clear_diff_markers()
            for l in del_lines:
                self.diff_editor_left.mark_line_deleted(l)
            for l in add_lines:
                self.diff_editor_right.mark_line_added(l)
            if not self.user_is_scrolled_up:
                self.diff_editor_left.center_line(active_line)
                self.diff_editor_right.center_line(active_line)
        else:
            if not self.user_is_scrolled_up:
                self.editor.center_line(active_line)

    def on_disk_file_modified(self, file_path):
        """Araç diske dosyayı yazdığında son temiz kodu yükler ve diff işaretlerini korur."""
        if not file_path or not os.path.exists(file_path) or not os.path.isfile(file_path):
            return
        file_path = os.path.abspath(file_path)
        try:
            with open(file_path, "r", encoding="utf-8", errors="replace") as f:
                final_code = f.read()
        except Exception:
            return

        orig_code = self.turn_original_contents.get(file_path, "")
        self.file_contents[file_path] = final_code
        self.disk_contents[file_path] = final_code
        self.dirty_files.discard(file_path)
        self._last_streamed_text.pop(file_path, None)
        self.active_edit_base_contents.pop(file_path, None)
        if orig_code and orig_code != final_code:
            del_lines, add_lines = HybridCodeParser.extract_diff_line_ranges(orig_code, final_code)
            red_anchors = [min(l, max(0, len(final_code.splitlines()) - 1)) for l in del_lines if l not in add_lines]
            self.file_diff_state[file_path] = (red_anchors, add_lines)
            if add_lines:
                self.streaming_target_line = add_lines[0]
            elif red_anchors:
                self.streaming_target_line = red_anchors[0]

        self._register_tab_quietly(file_path)
        if self.user_is_scrolled_up and self.current_active_path != file_path:
            return

        if self.current_active_path == file_path or not self.user_is_scrolled_up:
            self.open_file(file_path, user_initiated=False)
            if self.editor_stack.currentIndex() == 1 and orig_code:
                self.show_diff_split_view(file_path, orig_code, final_code)
            elif self.streaming_target_line >= 0 and not self.user_is_scrolled_up:
                self.editor.center_line(self.streaming_target_line)

    def set_streaming_finished(self):
        was_mid_edit_paths = list(self.active_edit_base_contents.keys())
        self.is_streaming = False
        self.editor.set_streaming_mode(False)
        self.minimap.set_streaming_mode(False)
        self._last_streamed_text.clear()
        self.active_edit_base_contents.clear()
        self.user_is_scrolled_up = False
        self.idle_timer.stop()
        self.countdown_timer.stop()
        self.btn_jump_live.hide()

        # Akış yarıda kesildiyse önizleme metni yerine diskteki gerçek temiz dosyayı geri yükle
        for fp in was_mid_edit_paths:
            if fp and os.path.isfile(fp) and fp not in self.dirty_files:
                try:
                    with open(fp, "r", encoding="utf-8", errors="replace") as f:
                        disk_txt = f.read()
                    self.file_contents[fp] = disk_txt
                    self.disk_contents[fp] = disk_txt
                    if fp == self.current_active_path:
                        self._set_editor_text_safely(self.editor, disk_txt)
                except Exception:
                    pass

        if self.current_active_path:
            self.lbl_filepath.setText(self.current_active_path)
            self._apply_saved_diff_markers(self.current_active_path)
            self._rebuild_symbol_outline(self.editor.text())
            self.refresh_diagnostics_for_active_file()
        self.minimap.update()
        if self.editor_stack.currentIndex() == 1 and self.current_active_path:
            orig = self.turn_original_contents.get(self.current_active_path, '')
            cur = self.file_contents.get(self.current_active_path, self.editor.text())
            if orig:
                self.show_diff_split_view(self.current_active_path, orig, cur)

    def goto_line(self, file_path, line_number):
        if self.editor_stack.currentIndex() == 1:
            self.close_diff_view()
        if file_path and os.path.abspath(file_path) != self.current_active_path:
            self.open_file(file_path, user_initiated=True)
        if line_number > 0:
            target = line_number - 1
            self.editor.center_line(target)
            palette = EDITOR_THEMES.get(self.editor.current_theme, EDITOR_THEMES["vscode_dark"])
            orig_caret_bg = palette["caret_line"]
            flash_col = "#bae6fd" if self._is_light_theme else "#1e3a8a"
            self.editor.setCaretLineBackgroundColor(QColor(flash_col))
            QTimer.singleShot(
                1400,
                lambda c=orig_caret_bg: self.editor.setCaretLineBackgroundColor(QColor(c)),
            )
            self.editor.setFocus()

    def _on_tab_changed(self, index):
        if index < 0:
            return
        path = self.tab_bar.tabBar().tabData(index)
        if path:
            self.open_file(path, user_initiated=True)
            return
        for p, idx in self.open_files.items():
            if idx == index:
                self.open_file(p, user_initiated=True)
                break

    def _close_tab_by_path(self, target_path):
        self._sync_open_files_from_tab_bar()
        if target_path in self.open_files:
            idx = self.open_files[target_path]
            was_active = (target_path == self.current_active_path)
            del self.open_files[target_path]
            self.file_contents.pop(target_path, None)
            self.disk_contents.pop(target_path, None)
            self.dirty_files.discard(target_path)
            self.turn_original_contents.pop(target_path, None)
            self.file_diff_state.pop(target_path, None)
            self._last_streamed_text.pop(target_path, None)
            self.active_edit_base_contents.pop(target_path, None)

            if was_active:
                self.current_active_path = ""
                if self.editor_stack.currentIndex() == 1:
                    self.close_diff_view()

            self.tab_bar.blockSignals(True)
            self.tab_bar.removeTab(idx)
            self.tab_bar.blockSignals(False)
            self._sync_open_files_from_tab_bar()

            if self.tab_bar.count() == 0:
                self.close_all_tabs()
            elif was_active:
                new_idx = max(0, min(idx, self.tab_bar.count() - 1))
                self.tab_bar.blockSignals(True)
                self.tab_bar.setCurrentIndex(new_idx)
                self.tab_bar.blockSignals(False)
                self._on_tab_changed(new_idx)

    def handle_file_deleted(self, deleted_path):
        """Dosya gezgininden dosya veya klasör silindiğinde açık sekmeleri temizler."""
        if not deleted_path:
            return
        target = os.path.abspath(deleted_path)
        for p in list(self.open_files.keys()):
            if p == target or p.startswith(target + os.sep):
                self._close_tab_by_path(p)

    def handle_file_renamed(self, old_path, new_path):
        """Dosya gezgininden dosya veya klasör yeniden adlandırıldığında açık sekmeleri günceller."""
        if not old_path or not new_path or old_path == new_path:
            return
        old_abs = os.path.abspath(old_path)
        new_abs = os.path.abspath(new_path)
        if os.path.isdir(new_abs):
            self.remap_workspace_paths(old_abs, new_abs)
            return
        tb = self.tab_bar.tabBar()
        if old_abs in self.open_files:
            idx = self.open_files.pop(old_abs)
            self.open_files[new_abs] = idx
            tb.setTabData(idx, new_abs)
            new_name = os.path.basename(new_abs)
            suffix = " •" if old_abs in self.dirty_files else ""
            self.tab_bar.setTabText(idx, f"{new_name}{suffix}")
            self.tab_bar.setTabIcon(idx, self._get_file_type_icon(new_name))
            if old_abs in self.dirty_files:
                self.dirty_files.discard(old_abs)
                self.dirty_files.add(new_abs)
            for d in (
                self.file_contents, self.disk_contents, self.turn_original_contents,
                self.file_diff_state, self._last_streamed_text, self.active_edit_base_contents,
            ):
                if old_abs in d:
                    d[new_abs] = d.pop(old_abs)
            if self.current_active_path == old_abs:
                self.current_active_path = new_abs
                self.lbl_filepath.setText(new_abs)
                self.editor.set_language_by_filename(new_name)

    def remap_workspace_paths(self, old_dir, new_dir):
        """initialize_project ile proje klasörü yeniden adlandırıldığında açık sekmelerin yollarını günceller."""
        if not old_dir or not new_dir or old_dir == new_dir:
            return
        old_dir = os.path.abspath(old_dir)
        new_dir = os.path.abspath(new_dir)
        self.current_workspace_root = new_dir

        new_open = {}
        tb = self.tab_bar.tabBar()
        for p, idx in list(self.open_files.items()):
            if p.startswith(old_dir + os.sep):
                rel = os.path.relpath(p, old_dir)
                new_p = os.path.join(new_dir, rel)
                new_open[new_p] = idx
                tb.setTabData(idx, new_p)
            else:
                new_open[p] = idx
        self.open_files = new_open

        self.dirty_files = {
            os.path.join(new_dir, os.path.relpath(p, old_dir)) if p.startswith(old_dir + os.sep) else p
            for p in self.dirty_files
        }

        for state_dict in (
            self.file_contents, self.disk_contents, self.turn_original_contents,
            self.file_diff_state, self._last_streamed_text, self.active_edit_base_contents,
        ):
            updated = {}
            for p, val in list(state_dict.items()):
                if p.startswith(old_dir + os.sep):
                    rel = os.path.relpath(p, old_dir)
                    updated[os.path.join(new_dir, rel)] = val
                else:
                    updated[p] = val
            state_dict.clear()
            state_dict.update(updated)

        if self.current_active_path and self.current_active_path.startswith(old_dir + os.sep):
            rel = os.path.relpath(self.current_active_path, old_dir)
            self.current_active_path = os.path.join(new_dir, rel)
            self.lbl_filepath.setText(self.current_active_path)

        if self.streaming_file_path and self.streaming_file_path.startswith(old_dir + os.sep):
            rel = os.path.relpath(self.streaming_file_path, old_dir)
            self.streaming_file_path = os.path.join(new_dir, rel)

    def close_all_tabs(self):
        self.tab_bar.blockSignals(True)
        self.tab_bar.clear()
        self.tab_bar.blockSignals(False)
        self.open_files.clear()
        self.file_contents.clear()
        self.disk_contents.clear()
        self.dirty_files.clear()
        self.turn_original_contents.clear()
        self.file_diff_state.clear()
        self._last_streamed_text.clear()
        self.active_edit_base_contents.clear()
        self.editor.clear()
        self.editor.clear_diff_markers()
        self.editor.clear_diagnostics()
        self.current_active_path = ""
        self.lbl_filepath.setText(i18n.t("no_file_selected"))
        self.lbl_lang.setText("Plain Text")
        self._update_diff_nav_ui([], [])
        self._rebuild_symbol_outline("")
        self.close_diff_view()
