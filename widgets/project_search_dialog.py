import os
import re
from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLineEdit, QListWidget,
    QListWidgetItem, QLabel, QCheckBox
)
from PyQt6.QtCore import Qt, pyqtSignal, QTimer
from core.settings_manager import settings
from core.i18n import i18n

IGNORED_SEARCH_DIRS = {
    ".git", "venv", ".venv", "env", "node_modules", "__pycache__",
    ".snapshots", "dist", "build", "target", ".idea", ".vscode",
}
IGNORED_SEARCH_EXTS = {
    ".png", ".jpg", ".jpeg", ".gif", ".ico", ".webp",
    ".mp3", ".wav", ".ogg", ".mp4", ".zip", ".tar", ".gz",
    ".exe", ".bin", ".so", ".dll", ".pyc", ".pyo", ".ttf", ".woff", ".woff2",
    ".pdf", ".db", ".sqlite", ".sqlite3",
}


def search_in_project(project_dir, query, use_regex=False, case_sensitive=False, max_results=200):
    """Proje dosyalarında metin veya regex araması yapar; [(full_path, rel_path, line_no, snippet), ...] döndürür."""
    if not project_dir or not os.path.isdir(project_dir) or not query:
        return []

    flags = 0 if case_sensitive else re.IGNORECASE
    if use_regex:
        try:
            pattern = re.compile(query, flags)
        except re.error:
            return []
    else:
        q_cmp = query if case_sensitive else query.lower()
        pattern = None

    results = []
    for root, dirs, files in os.walk(project_dir):
        dirs[:] = sorted(d for d in dirs if d not in IGNORED_SEARCH_DIRS)
        for fname in sorted(files):
            _, ext = os.path.splitext(fname.lower())
            if ext in IGNORED_SEARCH_EXTS:
                continue
            full_path = os.path.join(root, fname)
            try:
                if os.path.getsize(full_path) > 1_500_000:
                    continue
                rel_path = os.path.relpath(full_path, project_dir)
                with open(full_path, "r", encoding="utf-8", errors="ignore") as f:
                    for line_no, line in enumerate(f, 1):
                        matched = bool(pattern.search(line)) if pattern else (
                            (q_cmp in line) if case_sensitive else (q_cmp in line.lower())
                        )
                        if matched:
                            snippet = line.strip()[:140]
                            results.append((full_path, rel_path, line_no, snippet))
                            if len(results) >= max_results:
                                return results
            except Exception:
                continue
    return results


class ProjectSearchDialog(QDialog):
    match_selected = pyqtSignal(str, int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowFlags(Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        self.setFixedSize(640, 440)
        self.project_dir = ""

        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(120)
        self._debounce.timeout.connect(self._run_search)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(6)

        top_row = QHBoxLayout()
        top_row.setContentsMargins(0, 0, 0, 0)
        top_row.setSpacing(6)

        self.txt_query = QLineEdit()
        self.txt_query.setPlaceholderText(i18n.t("global_search_placeholder"))
        self.txt_query.textChanged.connect(lambda _: self._debounce.start())
        self.txt_query.returnPressed.connect(self._activate_current)
        top_row.addWidget(self.txt_query, 1)

        self.chk_case = QCheckBox("Aa")
        self.chk_case.setToolTip(i18n.t("global_search_case"))
        self.chk_case.toggled.connect(lambda _: self._run_search())
        top_row.addWidget(self.chk_case)

        self.chk_regex = QCheckBox(".*")
        self.chk_regex.setToolTip(i18n.t("global_search_regex"))
        self.chk_regex.toggled.connect(lambda _: self._run_search())
        top_row.addWidget(self.chk_regex)
        layout.addLayout(top_row)

        self.lbl_summary = QLabel("")
        self.lbl_summary.setStyleSheet("font-size: 10.5px; color: #94a3b8; border: none; background: transparent;")
        layout.addWidget(self.lbl_summary)

        self.list_results = QListWidget()
        self.list_results.itemClicked.connect(self._on_item_activated)
        self.list_results.itemActivated.connect(self._on_item_activated)
        layout.addWidget(self.list_results, 1)

        self._apply_theme()

    def _apply_theme(self):
        is_light = settings.get_effective_theme() == "light"
        bg = "#ffffff" if is_light else "#18181b"
        bg_in = "#f8fafc" if is_light else "#121216"
        border = "#cbd5e1" if is_light else "#3f3f46"
        txt = "#0f172a" if is_light else "#f1f5f9"
        accent = "#0284c7" if is_light else "#38bdf8"
        sel = "#dbeafe" if is_light else "#1e3a8a"

        self.setStyleSheet(f"""
            QDialog {{
                background: {bg};
                border: 1px solid {accent};
                border-radius: 10px;
            }}
            QLineEdit {{
                background: {bg_in};
                color: {txt};
                border: 1px solid {border};
                border-radius: 6px;
                padding: 6px 10px;
                font-size: 12.5px;
            }}
            QCheckBox {{
                color: {txt};
                font-family: monospace;
                font-size: 11px;
                font-weight: bold;
            }}
            QListWidget {{
                background: {bg_in};
                color: {txt};
                border: 1px solid {border};
                border-radius: 6px;
                font-family: 'DejaVu Sans Mono', monospace;
                font-size: 11px;
            }}
            QListWidget::item {{
                padding: 5px 8px;
                border-bottom: 1px solid {"#e2e8f0" if is_light else "#27272a"};
            }}
            QListWidget::item:selected {{
                background: {sel};
                color: {txt};
            }}
        """)

    def show_dialog(self, project_dir, parent_window, initial_query=""):
        prev_dir = self.project_dir
        self.project_dir = project_dir or ""
        self._apply_theme()
        self.txt_query.setPlaceholderText(i18n.t("global_search_placeholder"))
        self.chk_case.setToolTip(i18n.t("global_search_case"))
        self.chk_regex.setToolTip(i18n.t("global_search_regex"))
        self._debounce.stop()

        if initial_query:
            self.txt_query.blockSignals(True)
            self.txt_query.setText(initial_query)
            self.txt_query.blockSignals(False)
            self.txt_query.selectAll()
            self._run_search()
        else:
            if prev_dir != self.project_dir:
                self.list_results.clear()
            self.txt_query.selectAll()
            self._run_search()

        if parent_window:
            g = parent_window.geometry()
            self.move(g.x() + (g.width() - self.width()) // 2, g.y() + 85)

        self.show()
        self.txt_query.setFocus()

    def _run_search(self):
        self.list_results.clear()
        q = self.txt_query.text().strip()
        if not q or len(q) < 2:
            self.lbl_summary.setText(i18n.t("global_search_hint"))
            return

        matches = search_in_project(
            self.project_dir,
            q,
            use_regex=self.chk_regex.isChecked(),
            case_sensitive=self.chk_case.isChecked(),
        )
        for full_p, rel_p, line_no, snippet in matches:
            item = QListWidgetItem(f"{rel_p}:{line_no}   {snippet}")
            item.setData(Qt.ItemDataRole.UserRole, (full_p, line_no))
            self.list_results.addItem(item)

        if matches:
            self.list_results.setCurrentRow(0)
            self.lbl_summary.setText(i18n.t("global_search_count").replace("{count}", str(len(matches))))
        else:
            self.lbl_summary.setText(i18n.t("global_search_empty"))

    def _activate_current(self):
        item = self.list_results.currentItem()
        if item:
            self._on_item_activated(item)

    def _on_item_activated(self, item):
        if not self.isVisible():
            return
        data = item.data(Qt.ItemDataRole.UserRole)
        if data:
            full_path, line_no = data
            self.hide()
            self.match_selected.emit(full_path, line_no)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.hide()
            return
        if event.key() in (Qt.Key.Key_Down, Qt.Key.Key_Up) and self.list_results.count() > 0:
            row = self.list_results.currentRow()
            step = 1 if event.key() == Qt.Key.Key_Down else -1
            self.list_results.setCurrentRow(max(0, min(self.list_results.count() - 1, row + step)))
            return
        super().keyPressEvent(event)
