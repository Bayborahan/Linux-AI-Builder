import os
import shutil
import zipfile
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QLineEdit, QTreeView, QMenu, QInputDialog, QMessageBox,
    QFileDialog, QApplication, QSizePolicy, QDialog, QPlainTextEdit
)
from PyQt6.QtGui import QFileSystemModel
from PyQt6.QtCore import Qt, QDir, pyqtSignal, QSize

from ui.icons import get_svg_icon
from core.archive_utils import (
    ARCHIVE_DIALOG_FILTER,
    EXPORT_ARCHIVE_FILTER,
    create_archive_from_paths,
    detect_embedded_archive_in_bin,
    extract_archive_as_project,
    extract_archive_into_dir,
    inspect_binary_file,
    is_archive_file,
    is_binary_container_file,
    strip_archive_extension,
)
from core.i18n import i18n
from core.settings_manager import settings
from core.sql_utils import execute_sql_query, inspect_sqlite_database, is_sqlite_file

class FileExplorerWidget(QWidget):
    file_opened = pyqtSignal(str)
    file_renamed = pyqtSignal(str, str)
    file_deleted = pyqtSignal(str)
    project_opened_signal = pyqtSignal(str)
    project_closed_signal = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumWidth(80)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        self.setAcceptDrops(True)
        
        last_proj = settings.get("last_project_path", "")
        self.current_project_dir = os.path.abspath(last_proj) if (last_proj and os.path.exists(last_proj)) else ""

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.header = QWidget()
        header = self.header
        header.setStyleSheet("background-color: #252526; border-bottom: 1px solid #333333;")
        header_vlayout = QVBoxLayout(header)
        header_vlayout.setContentsMargins(6, 6, 6, 6)
        header_vlayout.setSpacing(4)

        top_row = QHBoxLayout()
        top_row.setContentsMargins(0, 0, 0, 0)
        top_row.setSpacing(4)

        self.title_lbl = QLabel(i18n.t("workspace_title"))
        self.title_lbl.setStyleSheet("font-size: 11px; font-weight: bold; color: #38bdf8; letter-spacing: 0.5px;")
        top_row.addWidget(self.title_lbl, 1)
        header_vlayout.addLayout(top_row)

        tools_row = QHBoxLayout()
        tools_row.setContentsMargins(0, 0, 0, 0)
        tools_row.setSpacing(2)

        self.btn_new_file = self._create_tool_btn("file_plus", "tool_new_file", self.create_new_file)
        self.btn_new_folder = self._create_tool_btn("folder_plus", "tool_new_folder", self.create_new_folder)
        self.btn_open_project = self._create_tool_btn("folder_open", "tool_open_folder", self.open_project_folder)
        self.btn_open_archive = self._create_tool_btn("archive_open", "tool_open_archive", self.open_project_archive)
        self.btn_new_project = self._create_tool_btn("folder_new", "tool_new_project", self.new_project)
        self.btn_clean = self._create_tool_btn("sparkles", "tool_clean", self.clean_workspace)
        self.btn_zip = self._create_tool_btn("zip", "tool_zip", self.export_project_zip)
        self.btn_close_proj = self._create_tool_btn("x", "tool_close_proj", self.close_current_project)

        for btn in [self.btn_new_file, self.btn_new_folder, self.btn_open_project, self.btn_open_archive, self.btn_new_project, self.btn_clean, self.btn_zip, self.btn_close_proj]:
            tools_row.addWidget(btn)
        tools_row.addStretch()

        header_vlayout.addLayout(tools_row)
        layout.addWidget(header)

        self.filter_bar = QWidget()
        filter_bar = self.filter_bar
        filter_bar.setFixedHeight(30)
        filter_bar.setStyleSheet("background-color: #1e1e1e; border-bottom: 1px solid #2e2e30; padding: 2px 4px;")
        fb_layout = QHBoxLayout(filter_bar)
        fb_layout.setContentsMargins(4, 0, 4, 0)
        fb_layout.setSpacing(4)

        search_icon = QLabel()
        search_icon.setPixmap(get_svg_icon("search", color="#71717a", size=12).pixmap(12, 12))
        fb_layout.addWidget(search_icon)

        self.txt_filter = QLineEdit()
        self.txt_filter.setPlaceholderText(i18n.t("filter_files"))
        self.txt_filter.setStyleSheet("background: transparent; border: none; color: #e2e8f0; font-size: 11px;")
        self.txt_filter.textChanged.connect(self._on_filter_changed)
        fb_layout.addWidget(self.txt_filter, 1)
        layout.addWidget(filter_bar)

        self.file_model = QFileSystemModel(self)
        self.tree_view = QTreeView()
        self.tree_view.setHeaderHidden(True)
        self.tree_view.setMinimumWidth(60)
        self.tree_view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree_view.customContextMenuRequested.connect(self._show_context_menu)
        self.tree_view.clicked.connect(self._on_item_clicked)
        layout.addWidget(self.tree_view, 1)

        if self.current_project_dir:
            self.set_root_directory(self.current_project_dir, trigger_sync=True)
        else:
            self.tree_view.setModel(None)

        i18n.language_changed.connect(self.retranslate_ui)

    def update_ui_theme(self, theme_mode):
        is_light = (theme_mode == "light")
        h_bg = "#ffffff" if is_light else "#252526"
        f_bg = "#f8fafc" if is_light else "#1e1e1e"
        b_col = "#cbd5e1" if is_light else "#333333"
        t_col = "#0f172a" if is_light else "#e2e8f0"
        self.header.setStyleSheet(f"background-color: {h_bg}; border-bottom: 1px solid {b_col};")
        self.filter_bar.setStyleSheet(f"background-color: {f_bg}; border-bottom: 1px solid {b_col}; padding: 2px 4px;")
        self.txt_filter.setStyleSheet(f"background: transparent; border: none; color: {t_col}; font-size: 11px;")

    def retranslate_ui(self):
        if not self.current_project_dir:
            self.title_lbl.setText(i18n.t("workspace_title"))
        self.txt_filter.setPlaceholderText(i18n.t("filter_files"))
        self.btn_new_file.setToolTip(i18n.t("tool_new_file"))
        self.btn_new_folder.setToolTip(i18n.t("tool_new_folder"))
        self.btn_open_project.setToolTip(i18n.t("tool_open_folder"))
        self.btn_open_archive.setToolTip(i18n.t("tool_open_archive"))
        self.btn_new_project.setToolTip(i18n.t("tool_new_project"))
        self.btn_clean.setToolTip(i18n.t("tool_clean"))
        self.btn_zip.setToolTip(i18n.t("tool_zip"))
        self.btn_close_proj.setToolTip(i18n.t("tool_close_proj"))

    def _create_tool_btn(self, icon_name, tooltip_key, callback):
        btn = QPushButton()
        btn.setFixedSize(22, 22)
        btn.setIcon(get_svg_icon(icon_name, color="#a1a1aa", size=13))
        btn.setIconSize(QSize(13, 13))
        btn.setToolTip(i18n.t(tooltip_key))
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setStyleSheet("QPushButton { background: transparent; border: none; border-radius: 4px; } QPushButton:hover { background: #323233; }")
        btn.clicked.connect(callback)
        return btn

    def set_root_directory(self, dir_path, trigger_sync=True):
        if os.path.exists(dir_path) and os.path.isdir(dir_path):
            self.current_project_dir = os.path.abspath(dir_path)
            if self.tree_view.model() is not self.file_model:
                self.tree_view.setModel(self.file_model)
                self.tree_view.hideColumn(1)
                self.tree_view.hideColumn(2)
                self.tree_view.hideColumn(3)
            self.file_model.setRootPath(self.current_project_dir)
            self.tree_view.setRootIndex(self.file_model.index(self.current_project_dir))
            settings.set("last_project_path", self.current_project_dir)
            proj_name = os.path.basename(self.current_project_dir)
            self.title_lbl.setText(f"📁 {proj_name.upper()}")
            if trigger_sync:
                self.project_opened_signal.emit(self.current_project_dir)

    def refresh_tree(self):
        if self.current_project_dir:
            if self.tree_view.model() is not self.file_model:
                self.tree_view.setModel(self.file_model)
                self.tree_view.hideColumn(1)
                self.tree_view.hideColumn(2)
                self.tree_view.hideColumn(3)
            self.file_model.setRootPath("")
            self.file_model.setRootPath(self.current_project_dir)
            self.tree_view.setRootIndex(self.file_model.index(self.current_project_dir))

    def close_current_project(self):
        self.current_project_dir = ""
        settings.set("last_project_path", "")
        self.title_lbl.setText(i18n.t("workspace_title"))
        self.file_model.setRootPath("")
        self.tree_view.setModel(None)
        self.project_closed_signal.emit()

    def _on_item_clicked(self, index):
        path = self.file_model.filePath(index)
        if not self.file_model.isDir(index) and os.path.isfile(path):
            if is_archive_file(path):
                self._prompt_archive_action(path)
                return
            if is_binary_container_file(path):
                emb_kind, _ = detect_embedded_archive_in_bin(path)
                if emb_kind:
                    self._prompt_archive_action(path, allow_bin_inspect=True)
                else:
                    self._show_binary_inspector(path)
                return
            if is_sqlite_file(path):
                self._show_sqlite_inspector(path)
                return
            self.file_opened.emit(path)

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                local = url.toLocalFile()
                if local and (os.path.isdir(local) or is_archive_file(local) or is_binary_container_file(local)):
                    event.acceptProposedAction()
                    return
        super().dragEnterEvent(event)

    def dropEvent(self, event):
        if event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                local = url.toLocalFile()
                if not local:
                    continue
                if os.path.isdir(local):
                    self.set_root_directory(local, trigger_sync=True)
                    event.acceptProposedAction()
                    return
                if os.path.isfile(local) and is_archive_file(local):
                    self.open_archive_as_project(local)
                    event.acceptProposedAction()
                    return
                if os.path.isfile(local) and is_binary_container_file(local):
                    emb_kind, _ = detect_embedded_archive_in_bin(local)
                    if emb_kind:
                        self.open_archive_as_project(local)
                    else:
                        self._show_binary_inspector(local)
                    event.acceptProposedAction()
                    return
        super().dropEvent(event)

    def _on_filter_changed(self, text):
        if text.strip():
            self.file_model.setNameFilters([f"*{text.strip()}*"])
            self.file_model.setNameFilterDisables(False)
        else:
            self.file_model.setNameFilters([])

    def _show_context_menu(self, pos):
        if not self.current_project_dir:
            return
        index = self.tree_view.indexAt(pos)
        target_path = self.file_model.filePath(index) if index.isValid() else self.current_project_dir

        menu = QMenu(self)
        menu.setStyleSheet("QMenu { background-color: #252526; border: 1px solid #383838; padding: 4px; color: #e2e8f0; font-size: 12px; } QMenu::item:selected { background-color: #3b82f6; border-radius: 4px; }")

        act_new_file = menu.addAction(get_svg_icon("file_plus", color="#e2e8f0"), i18n.t("ctx_new_file"))
        act_new_folder = menu.addAction(get_svg_icon("folder_plus", color="#e2e8f0"), i18n.t("ctx_new_folder"))
        menu.addSeparator()

        act_archive_open = None
        act_archive_extract = None
        act_bin_inspect = None
        act_sql_inspect = None
        if index.isValid():
            if os.path.isfile(target_path) and is_archive_file(target_path):
                act_archive_open = menu.addAction(get_svg_icon("archive_open", color="#38bdf8"), i18n.t("ctx_archive_open_proj"))
                act_archive_extract = menu.addAction(get_svg_icon("folder_open", color="#4ade80"), i18n.t("ctx_archive_extract_here"))
                menu.addSeparator()
            elif os.path.isfile(target_path) and is_binary_container_file(target_path):
                emb_kind, _ = detect_embedded_archive_in_bin(target_path)
                if emb_kind:
                    act_archive_open = menu.addAction(get_svg_icon("archive_open", color="#38bdf8"), i18n.t("ctx_archive_open_proj"))
                    act_archive_extract = menu.addAction(get_svg_icon("folder_open", color="#4ade80"), i18n.t("ctx_archive_extract_here"))
                act_bin_inspect = menu.addAction(get_svg_icon("search", color="#c084fc"), i18n.t("ctx_inspect_binary"))
                menu.addSeparator()
            elif os.path.isfile(target_path) and is_sqlite_file(target_path):
                act_sql_inspect = menu.addAction(get_svg_icon("search", color="#38bdf8"), i18n.t("ctx_inspect_sqlite"))
                menu.addSeparator()
            act_rename = menu.addAction(get_svg_icon("edit", color="#e2e8f0"), i18n.t("ctx_rename"))
            act_copy_path = menu.addAction(get_svg_icon("copy", color="#e2e8f0"), i18n.t("ctx_copy_path"))
            menu.addSeparator()
            act_delete = menu.addAction(get_svg_icon("trash", color="#ef4444"), i18n.t("ctx_delete"))
        else:
            act_rename = act_copy_path = act_delete = None

        chosen = menu.exec(self.tree_view.viewport().mapToGlobal(pos))
        if not chosen:
            return

        target_dir = target_path if os.path.isdir(target_path) else os.path.dirname(target_path)

        if chosen == act_new_file:
            self._create_file_in_dir(target_dir)
        elif chosen == act_new_folder:
            self._create_folder_in_dir(target_dir)
        elif act_archive_open and chosen == act_archive_open:
            self.open_archive_as_project(target_path)
        elif act_archive_extract and chosen == act_archive_extract:
            self.extract_archive_here(target_path)
        elif act_bin_inspect and chosen == act_bin_inspect:
            self._show_binary_inspector(target_path)
        elif act_sql_inspect and chosen == act_sql_inspect:
            self._show_sqlite_inspector(target_path)
        elif chosen == act_rename and index.isValid():
            self._rename_path(target_path)
        elif chosen == act_copy_path and index.isValid():
            rel = os.path.relpath(target_path, self.current_project_dir)
            QApplication.clipboard().setText(rel)
        elif chosen == act_delete and index.isValid():
            self._delete_path(target_path)

    def create_new_file(self):
        if self.current_project_dir:
            self._create_file_in_dir(self.current_project_dir)

    def _create_file_in_dir(self, parent_dir):
        name, ok = QInputDialog.getText(self, i18n.t("dialog_new_file_title"), i18n.t("dialog_new_file_prompt"))
        if ok and name.strip():
            try:
                full_path = os.path.join(parent_dir, name.strip())
                os.makedirs(os.path.dirname(full_path), exist_ok=True)
                if not os.path.exists(full_path):
                    with open(full_path, "w", encoding="utf-8") as f:
                        f.write("")
                self.file_opened.emit(full_path)
            except OSError as e:
                QMessageBox.warning(self, i18n.t("dialog_new_file_title"), str(e))

    def create_new_folder(self):
        if self.current_project_dir:
            self._create_folder_in_dir(self.current_project_dir)

    def _create_folder_in_dir(self, parent_dir):
        name, ok = QInputDialog.getText(self, i18n.t("dialog_new_folder_title"), i18n.t("dialog_new_folder_prompt"))
        if ok and name.strip():
            try:
                os.makedirs(os.path.join(parent_dir, name.strip()), exist_ok=True)
            except OSError as e:
                QMessageBox.warning(self, i18n.t("dialog_new_folder_title"), str(e))

    def _rename_path(self, target_path):
        old_name = os.path.basename(target_path)
        new_name, ok = QInputDialog.getText(self, i18n.t("dialog_rename_title"), i18n.t("dialog_rename_prompt"), text=old_name)
        if ok and new_name.strip() and new_name.strip() != old_name:
            new_path = os.path.join(os.path.dirname(target_path), new_name.strip())
            if os.path.exists(new_path):
                QMessageBox.warning(self, i18n.t("dialog_rename_title"), f"'{new_name.strip()}' already exists.")
                return
            try:
                os.rename(target_path, new_path)
                self.file_renamed.emit(target_path, new_path)
            except OSError as e:
                QMessageBox.warning(self, i18n.t("dialog_rename_title"), str(e))

    def _delete_path(self, target_path):
        name = os.path.basename(target_path)
        msg = i18n.t("dialog_delete_msg").replace("{name}", name)
        reply = QMessageBox.question(self, i18n.t("dialog_delete_title"), msg, QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if reply == QMessageBox.StandardButton.Yes:
            try:
                if os.path.isdir(target_path):
                    shutil.rmtree(target_path)
                else:
                    os.remove(target_path)
                self.file_deleted.emit(target_path)
            except OSError as e:
                QMessageBox.warning(self, i18n.t("dialog_delete_title"), str(e))

    def open_project_folder(self):
        folder = QFileDialog.getExistingDirectory(self, i18n.t("dialog_open_proj_title"), self.current_project_dir or QDir.homePath())
        if folder:
            self.set_root_directory(folder, trigger_sync=True)

    def open_project_archive(self):
        start_dir = self.current_project_dir or QDir.homePath()
        archive_path, _ = QFileDialog.getOpenFileName(
            self,
            i18n.t("dialog_open_archive_title"),
            start_dir,
            ARCHIVE_DIALOG_FILTER,
        )
        if archive_path:
            self.open_archive_as_project(archive_path)

    def open_archive_as_project(self, archive_path):
        base_ws = os.path.expanduser(settings.get("default_workspace", "~/Documents/AI-Projects"))
        try:
            extracted_dir = extract_archive_as_project(archive_path, base_ws)
            self.set_root_directory(extracted_dir, trigger_sync=True)
            return extracted_dir
        except Exception as e:
            QMessageBox.warning(
                self,
                i18n.t("dialog_archive_click_title"),
                i18n.t("dialog_archive_error").replace("{err}", str(e)),
            )
            return ""

    def extract_archive_here(self, archive_path):
        parent_dir = os.path.dirname(os.path.abspath(archive_path))
        folder_name = strip_archive_extension(archive_path)
        dest_dir = os.path.join(parent_dir, folder_name)
        counter = 2
        while os.path.exists(dest_dir) and os.listdir(dest_dir):
            dest_dir = os.path.join(parent_dir, f"{folder_name}-{counter}")
            counter += 1
        try:
            extract_archive_into_dir(archive_path, dest_dir, flatten_single_root=True)
            self.refresh_tree()
            QMessageBox.information(
                self,
                i18n.t("dialog_archive_click_title"),
                i18n.t("dialog_archive_extract_ok").replace("{path}", dest_dir),
            )
            return dest_dir
        except Exception as e:
            QMessageBox.warning(
                self,
                i18n.t("dialog_archive_click_title"),
                i18n.t("dialog_archive_error").replace("{err}", str(e)),
            )
            return ""

    def _prompt_archive_action(self, archive_path, allow_bin_inspect=False):
        box = QMessageBox(self)
        box.setWindowTitle(i18n.t("dialog_archive_click_title"))
        box.setText(i18n.t("dialog_archive_click_msg").replace("{name}", os.path.basename(archive_path)))
        btn_open = box.addButton(f"📦 {i18n.t('dialog_archive_btn_open_proj')}", QMessageBox.ButtonRole.AcceptRole)
        btn_here = box.addButton(f"📂 {i18n.t('dialog_archive_btn_extract_here')}", QMessageBox.ButtonRole.ActionRole)
        btn_hex = None
        if allow_bin_inspect:
            btn_hex = box.addButton(f"🔍 {i18n.t('ctx_inspect_binary')}", QMessageBox.ButtonRole.ActionRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.exec()
        clicked = box.clickedButton()
        if clicked == btn_open:
            self.open_archive_as_project(archive_path)
        elif clicked == btn_here:
            self.extract_archive_here(archive_path)
        elif btn_hex and clicked == btn_hex:
            self._show_binary_inspector(archive_path)

    def _show_binary_inspector(self, bin_path):
        try:
            info = inspect_binary_file(bin_path)
        except Exception as e:
            QMessageBox.warning(self, i18n.t("dialog_bin_title"), str(e))
            return

        dlg = QDialog(self)
        dlg.setWindowTitle(f"{i18n.t('dialog_bin_title')} — {info['name']}")
        dlg.resize(680, 460)
        vlay = QVBoxLayout(dlg)
        vlay.setContentsMargins(14, 12, 14, 12)
        vlay.setSpacing(8)

        lbl_info = QLabel(
            i18n.t("dialog_bin_info")
            .replace("{kind}", info["kind"])
            .replace("{size}", f"{info['size_bytes']:,}")
        )
        lbl_info.setStyleSheet("font-weight: bold; color: #38bdf8; font-size: 12px;")
        vlay.addWidget(lbl_info)

        lbl_hex = QLabel(i18n.t("dialog_bin_hex"))
        lbl_hex.setStyleSheet("font-size: 11px; color: #94a3b8;")
        vlay.addWidget(lbl_hex)

        txt = QPlainTextEdit()
        txt.setReadOnly(True)
        body = info["hex_dump"]
        if info["strings"]:
            body += f"\n\n--- {i18n.t('dialog_bin_strings')} ---\n" + "\n".join(info["strings"])
        txt.setPlainText(body)
        txt.setStyleSheet("font-family: 'DejaVu Sans Mono', monospace; font-size: 11px;")
        vlay.addWidget(txt, 1)

        btn_close = QPushButton(i18n.t("dialog_bin_close"))
        btn_close.clicked.connect(dlg.accept)
        vlay.addWidget(btn_close, alignment=Qt.AlignmentFlag.AlignRight)
        dlg.exec()

    def _show_sqlite_inspector(self, db_path):
        try:
            info = inspect_sqlite_database(db_path, sample_rows=10)
        except Exception as e:
            QMessageBox.warning(self, i18n.t("dialog_sql_title"), str(e))
            return

        dlg = QDialog(self)
        dlg.setWindowTitle(f"{i18n.t('dialog_sql_title')} — {info['name']}")
        dlg.resize(740, 520)
        vlay = QVBoxLayout(dlg)
        vlay.setContentsMargins(14, 12, 14, 12)
        vlay.setSpacing(8)

        lbl_info = QLabel(
            i18n.t("dialog_sql_info")
            .replace("{ver}", info["sqlite_version"])
            .replace("{tables}", str(len(info["tables"])))
            .replace("{size}", f"{info['size_bytes']:,}")
        )
        lbl_info.setStyleSheet("font-weight: bold; color: #38bdf8; font-size: 12px;")
        vlay.addWidget(lbl_info)

        txt_out = QPlainTextEdit()
        txt_out.setReadOnly(True)
        txt_out.setStyleSheet("font-family: 'DejaVu Sans Mono', monospace; font-size: 11px;")

        def _render_schema():
            fresh = inspect_sqlite_database(db_path, sample_rows=10)
            if not fresh["tables"]:
                txt_out.setPlainText(i18n.t("dialog_sql_empty"))
                return
            blocks = []
            for tbl in fresh["tables"]:
                cols = ", ".join(f"{c['name']} {c['type']}{' PK' if c['pk'] else ''}".strip() for c in tbl["columns"])
                blocks.append(f"=== {tbl['name']} ({tbl['row_count']} rows) ===\nColumns: {cols}\n{tbl['sample_table']}")
            txt_out.setPlainText("\n\n".join(blocks))

        _render_schema()
        vlay.addWidget(txt_out, 1)

        q_row = QHBoxLayout()
        q_row.setSpacing(6)
        txt_sql = QLineEdit()
        txt_sql.setPlaceholderText(i18n.t("dialog_sql_placeholder"))
        txt_sql.setStyleSheet("font-family: 'DejaVu Sans Mono', monospace; font-size: 11.5px; padding: 5px 8px;")
        q_row.addWidget(txt_sql, 1)

        btn_run = QPushButton(f"▶ {i18n.t('dialog_sql_run')}")
        btn_run.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_run.setStyleSheet("background: #2563eb; color: #ffffff; border: none; border-radius: 5px; padding: 5px 12px; font-weight: bold;")

        def _exec_q():
            sql = txt_sql.text().strip()
            if not sql:
                _render_schema()
                return
            try:
                res = execute_sql_query(db_path, sql, max_rows=100)
                txt_out.setPlainText(res["formatted"])
            except Exception as err:
                txt_out.setPlainText(f"SQL Error: {err}")

        btn_run.clicked.connect(_exec_q)
        txt_sql.returnPressed.connect(_exec_q)
        q_row.addWidget(btn_run)
        vlay.addLayout(q_row)

        btn_close = QPushButton(i18n.t("dialog_bin_close"))
        btn_close.clicked.connect(dlg.accept)
        vlay.addWidget(btn_close, alignment=Qt.AlignmentFlag.AlignRight)
        dlg.exec()

    def new_project(self):
        folder = QFileDialog.getExistingDirectory(self, i18n.t("dialog_new_proj_dir"), self.current_project_dir or QDir.homePath())
        if folder:
            name, ok = QInputDialog.getText(self, i18n.t("dialog_new_proj_title"), i18n.t("dialog_new_proj_prompt"))
            if ok and name.strip():
                p_path = os.path.join(folder, name.strip())
                os.makedirs(p_path, exist_ok=True)
                self.set_root_directory(p_path, trigger_sync=True)

    def clean_workspace(self):
        if not self.current_project_dir:
            return
        cleaned = 0
        skip_dirs = {".git", "venv", ".venv", "env", "node_modules", ".snapshots", "target"}
        for root, dirs, files in os.walk(self.current_project_dir, topdown=True):
            to_remove = [d for d in dirs if d in ("__pycache__", ".pytest_cache", ".ruff_cache")]
            for d in to_remove:
                shutil.rmtree(os.path.join(root, d), ignore_errors=True)
                cleaned += 1
            dirs[:] = [d for d in dirs if d not in skip_dirs and d not in to_remove]
            for f in files:
                if f.endswith((".pyc", ".pyo", ".DS_Store")) or f.startswith(("temp_", "draft_")):
                    try:
                        os.remove(os.path.join(root, f))
                        cleaned += 1
                    except OSError:
                        pass
        msg = i18n.t("dialog_clean_msg").replace("{count}", str(cleaned))
        QMessageBox.information(self, i18n.t("dialog_clean_title"), msg)

    def export_project_zip(self):
        if not self.current_project_dir:
            return
        name = os.path.basename(self.current_project_dir)
        save_p, sel_filter = QFileDialog.getSaveFileName(
            self,
            i18n.t("dialog_zip_title"),
            f"{name}.zip",
            EXPORT_ARCHIVE_FILTER,
        )
        if save_p:
            # Seçilen filtreye göre uzantı eksikse otomatik tamamla
            ext_map = {
                "*.tar.gz": ".tar.gz",
                "*.tar.xz": ".tar.xz",
                "*.tar.bz2": ".tar.bz2",
                "*.7z": ".7z",
                "*.tar": ".tar",
                "*.zip": ".zip",
            }
            if not any(save_p.lower().endswith(e) for e in (".zip", ".tar.gz", ".tgz", ".tar.xz", ".tar.bz2", ".7z", ".tar")):
                chosen_ext = ".zip"
                for pat, ext in ext_map.items():
                    if pat in (sel_filter or ""):
                        chosen_ext = ext
                        break
                save_p += chosen_ext
            try:
                out_abs, _, _ = create_archive_from_paths(save_p, self.current_project_dir)
                msg = i18n.t("dialog_zip_msg").replace("{path}", out_abs)
                QMessageBox.information(self, i18n.t("dialog_zip_title"), msg)
            except Exception as e:
                QMessageBox.warning(self, i18n.t("dialog_zip_title"), str(e))
