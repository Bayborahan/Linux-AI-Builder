import os
import json
import shutil
from datetime import datetime
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QScrollArea, QFrame, QMessageBox, QSizePolicy
)
from PyQt6.QtCore import Qt, pyqtSignal
from core.i18n import i18n
from core.settings_manager import settings
from ui.icons import get_svg_icon


class SnapshotCard(QFrame):
    restore_requested = pyqtSignal(str, str)
    delete_requested = pyqtSignal(str)

    def __init__(self, milestone_num, snap_path, meta_info, parent=None):
        super().__init__(parent)
        self.snap_path = snap_path
        self.date_str = meta_info.get("timestamp", "")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        is_light = (settings.get_effective_theme() == "light")
        card_bg = "#ffffff" if is_light else "#18181b"
        card_hover = "#f8fafc" if is_light else "#1e1e24"
        card_bdr = "#cbd5e1" if is_light else "#27272a"
        title_fg = "#0f172a" if is_light else "#f1f5f9"
        date_fg = "#334155" if is_light else "#cbd5e1"
        sub_fg = "#64748b" if is_light else "#94a3b8"
        files_bg = "#f1f5f9" if is_light else "#27272a"
        files_fg = "#047857" if is_light else "#4ade80"
        files_bdr = "#cbd5e1" if is_light else "#3f3f46"
        accent = "#0284c7" if is_light else "#38bdf8"

        self.setStyleSheet(f"""
            SnapshotCard {{
                background: {card_bg};
                border: 1px solid {card_bdr};
                border-left: 3px solid {accent};
                border-radius: 8px;
                padding: 8px;
            }}
            SnapshotCard:hover {{ border-color: {accent}; background: {card_hover}; }}
        """)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(12)

        icon_lbl = QLabel()
        icon_lbl.setFixedSize(22, 22)
        icon_lbl.setPixmap(get_svg_icon("timeline", color=accent, size=18).pixmap(18, 18))
        icon_lbl.setStyleSheet("border:none; background:transparent;")
        layout.addWidget(icon_lbl, 0, Qt.AlignmentFlag.AlignTop)

        info_layout = QVBoxLayout()
        info_layout.setSpacing(4)

        top_row = QHBoxLayout()
        top_row.setSpacing(8)

        title_txt = i18n.t("timeline_card_title").replace("{num}", str(milestone_num))
        title_lbl = QLabel(title_txt)
        title_lbl.setStyleSheet(f"color: {title_fg}; font-size: 13px; font-weight: bold; border:none; background:transparent;")
        top_row.addWidget(title_lbl)

        reason_key = meta_info.get("reason_key", "timeline_reason_manual")
        reason_txt = i18n.t(reason_key)
        badge_reason = QLabel(f" {reason_txt} ")
        badge_reason.setStyleSheet(f"background: rgba(56, 189, 248, 0.15); color: {accent}; border: 1px solid rgba(56, 189, 248, 0.35); border-radius: 4px; padding: 1px 6px; font-size: 10px; font-weight: bold;")
        top_row.addWidget(badge_reason)

        file_count = meta_info.get("file_count", 0)
        size_kb = meta_info.get("size_kb", 0.0)
        files_badge_str = i18n.t("timeline_files_count").replace("{count}", str(file_count)).replace("{kb}", str(size_kb))
        badge_files = QLabel(f"📂 {files_badge_str}")
        badge_files.setStyleSheet(f"background: {files_bg}; color: {files_fg}; border: 1px solid {files_bdr}; border-radius: 4px; padding: 1px 6px; font-size: 10px; font-family: monospace;")
        top_row.addWidget(badge_files)
        top_row.addStretch()
        info_layout.addLayout(top_row)

        date_lbl = QLabel(f"📅 {self.date_str}")
        date_lbl.setStyleSheet(f"color: {date_fg}; font-size: 11px; font-family: monospace; font-weight: 600; border:none; background:transparent;")
        info_layout.addWidget(date_lbl)

        files_list = meta_info.get("files", [])
        files_preview = ", ".join(files_list[:10])
        if len(files_list) > 10:
            files_preview += f" (+{len(files_list) - 10})"
        note = meta_info.get("note", "")
        sub_text = f"📄 {files_preview}" if files_preview else ""
        if note:
            sub_text = f"💬 \"{note}\"  ·  {sub_text}" if sub_text else f"💬 \"{note}\""

        if sub_text:
            files_lbl = QLabel(sub_text)
            files_lbl.setWordWrap(True)
            files_lbl.setStyleSheet(f"color: {sub_fg}; font-size: 10.5px; font-family: monospace; border:none; background:transparent;")
            info_layout.addWidget(files_lbl)

        layout.addLayout(info_layout, 1)

        btn_box = QHBoxLayout()
        btn_box.setSpacing(6)

        btn_restore = QPushButton(f" {i18n.t('timeline_btn_restore')}")
        btn_restore.setIcon(get_svg_icon("undo", color=accent, size=13))
        btn_restore.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_restore.setStyleSheet(f"""
            QPushButton {{
                background: {'#e0f2fe' if is_light else '#1e293b'}; color: {accent}; border: 1px solid #0284c7;
                border-radius: 5px; padding: 5px 12px; font-size: 11px; font-weight: bold;
            }}
            QPushButton:hover {{ background: #0284c7; color: #fff; }}
        """)
        btn_restore.clicked.connect(lambda: self.restore_requested.emit(self.snap_path, self.date_str))
        btn_box.addWidget(btn_restore)

        btn_del = QPushButton()
        btn_del.setFixedSize(28, 28)
        btn_del.setToolTip(i18n.t("timeline_btn_delete"))
        btn_del.setIcon(get_svg_icon("trash", color="#ef4444", size=13))
        btn_del.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_del.setStyleSheet(f"""
            QPushButton {{ background: {files_bg}; border: 1px solid {files_bdr}; border-radius: 5px; }}
            QPushButton:hover {{ background: rgba(239, 68, 68, 0.2); border-color: #ef4444; }}
        """)
        btn_del.clicked.connect(lambda: self.delete_requested.emit(self.snap_path))
        btn_box.addWidget(btn_del)

        layout.addLayout(btn_box)


class TimelineViewWidget(QWidget):
    project_restored_signal = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        last_proj = settings.get("last_project_path", "")
        self.current_project_dir = os.path.abspath(last_proj) if (last_proj and os.path.exists(last_proj)) else ""

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)

        header = QWidget()
        h_layout = QHBoxLayout(header)
        h_layout.setContentsMargins(0, 0, 0, 0)
        h_layout.setSpacing(8)

        icon_lbl = QLabel()
        icon_lbl.setPixmap(get_svg_icon("timeline", color="#38bdf8", size=16).pixmap(16, 16))
        icon_lbl.setStyleSheet("border:none; background:transparent;")
        h_layout.addWidget(icon_lbl)

        self.title_lbl = QLabel(i18n.t("timeline_title"))
        self.title_lbl.setStyleSheet("color: #38bdf8; font-size: 13px; font-weight: bold;")
        h_layout.addWidget(self.title_lbl)

        self.lbl_count_badge = QLabel("0")
        self.lbl_count_badge.setStyleSheet("background: #18181b; color: #94a3b8; border: 1px solid #3f3f46; border-radius: 10px; padding: 1px 8px; font-size: 11px; font-family: monospace;")
        h_layout.addWidget(self.lbl_count_badge)

        h_layout.addStretch()

        self.btn_take_snap = QPushButton(f" {i18n.t('timeline_btn_snapshot')}")
        self.btn_take_snap.setIcon(get_svg_icon("camera", color="#ffffff", size=13))
        self.btn_take_snap.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_take_snap.setStyleSheet("QPushButton { background: #2563eb; color: #fff; border-radius: 5px; padding: 5px 12px; font-size: 11px; font-weight: bold; } QPushButton:hover { background: #1d4ed8; }")
        self.btn_take_snap.clicked.connect(lambda: self.take_snapshot(reason_key="timeline_reason_manual"))
        h_layout.addWidget(self.btn_take_snap)

        self.btn_clear = QPushButton(f" {i18n.t('timeline_btn_clear')}")
        self.btn_clear.setIcon(get_svg_icon("trash", color="#ef4444", size=13))
        self.btn_clear.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_clear.setStyleSheet("QPushButton { background: #27272a; color: #ef4444; border: 1px solid #3f3f46; border-radius: 5px; padding: 5px 10px; font-size: 11px; } QPushButton:hover { background: rgba(239, 68, 68, 0.15); }")
        self.btn_clear.clicked.connect(self.clear_snapshots)
        h_layout.addWidget(self.btn_clear)

        layout.addWidget(header)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setStyleSheet("QScrollArea { border: 1px solid #27272a; border-radius: 8px; background: #0c0c0e; }")

        self.container = QWidget()
        self.list_layout = QVBoxLayout(self.container)
        self.list_layout.setContentsMargins(12, 12, 12, 12)
        self.list_layout.setSpacing(8)
        self.list_layout.addStretch()

        self.scroll.setWidget(self.container)
        layout.addWidget(self.scroll, 1)

        i18n.language_changed.connect(self.retranslate_ui)
        if self.current_project_dir:
            self.reload_snapshots()

    def update_ui_theme(self, theme_mode):
        is_light = (theme_mode == "light")
        accent = "#0284c7" if is_light else "#38bdf8"
        scroll_bg = "#f8fafc" if is_light else "#0c0c0e"
        bdr = "#cbd5e1" if is_light else "#27272a"
        badge_bg = "#e2e8f0" if is_light else "#18181b"
        badge_fg = "#475569" if is_light else "#94a3b8"
        clr_bg = "#f1f5f9" if is_light else "#27272a"
        self.title_lbl.setStyleSheet(f"color: {accent}; font-size: 13px; font-weight: bold;")
        self.lbl_count_badge.setStyleSheet(f"background: {badge_bg}; color: {badge_fg}; border: 1px solid {bdr}; border-radius: 10px; padding: 1px 8px; font-size: 11px; font-family: monospace;")
        self.btn_clear.setStyleSheet(f"QPushButton {{ background: {clr_bg}; color: #ef4444; border: 1px solid {bdr}; border-radius: 5px; padding: 5px 10px; font-size: 11px; }} QPushButton:hover {{ background: rgba(239, 68, 68, 0.15); }}")
        self.scroll.setStyleSheet(f"QScrollArea {{ border: 1px solid {bdr}; border-radius: 8px; background: {scroll_bg}; }}")
        self.container.setStyleSheet(f"background: {scroll_bg};")
        self.reload_snapshots()

    def retranslate_ui(self):
        self.title_lbl.setText(i18n.t("timeline_title"))
        self.btn_take_snap.setText(f" {i18n.t('timeline_btn_snapshot')}")
        self.btn_clear.setText(f" {i18n.t('timeline_btn_clear')}")
        self.reload_snapshots()

    def set_project_dir(self, p_dir):
        if p_dir and os.path.exists(p_dir):
            self.current_project_dir = os.path.abspath(p_dir)
        else:
            self.current_project_dir = ""
        self.reload_snapshots()

    def _ensure_project_dir(self):
        if not self.current_project_dir or not os.path.exists(self.current_project_dir):
            last_p = settings.get("last_project_path", "")
            if last_p and os.path.exists(last_p):
                self.current_project_dir = os.path.abspath(last_p)
        return self.current_project_dir

    def _get_snapshots_dir(self, create=False):
        p_dir = self._ensure_project_dir()
        if not p_dir or not os.path.exists(p_dir):
            return None
        s_dir = os.path.join(p_dir, ".snapshots")
        if create:
            os.makedirs(s_dir, exist_ok=True)
        return s_dir

    def take_snapshot(self, reason_key="timeline_reason_manual", note=""):
        s_dir = self._get_snapshots_dir(create=True)
        if not s_dir or not os.path.exists(self.current_project_dir):
            return

        now = datetime.now()
        timestamp_id = now.strftime("%Y%m%d_%H%M%S_%f")
        human_time = now.strftime("%d.%m.%Y %H:%M:%S")
        target_dir = os.path.join(s_dir, f"snap_{timestamp_id}")
        os.makedirs(target_dir, exist_ok=True)

        ignored = {".snapshots", ".git", "venv", ".venv", "node_modules", "__pycache__", "dist", "build", ".ide_php_router.php"}
        copied_files = []
        total_bytes = 0

        for root, dirs, files in os.walk(self.current_project_dir):
            dirs[:] = [d for d in dirs if d not in ignored]
            for f in sorted(files):
                if f in ignored or f.endswith((".pyc", ".pyo")):
                    continue
                s_path = os.path.join(root, f)
                rel_p = os.path.relpath(s_path, self.current_project_dir)
                d_path = os.path.join(target_dir, rel_p)
                try:
                    os.makedirs(os.path.dirname(d_path), exist_ok=True)
                    shutil.copy2(s_path, d_path)
                    copied_files.append(rel_p)
                    total_bytes += os.path.getsize(s_path)
                except Exception:
                    pass

        if not copied_files:
            shutil.rmtree(target_dir, ignore_errors=True)
            return

        meta = {
            "timestamp": human_time,
            "reason_key": reason_key,
            "note": note.strip()[:80] if note else "",
            "file_count": len(copied_files),
            "size_kb": round(total_bytes / 1024.0, 1),
            "files": copied_files
        }
        try:
            with open(os.path.join(target_dir, ".snap_meta.json"), "w", encoding="utf-8") as mf:
                json.dump(meta, mf, ensure_ascii=False, indent=2)
        except Exception:
            pass

        # En fazla son 25 sürümü tut (disk şişmesini önle)
        all_snaps = sorted([d for d in os.listdir(s_dir) if d.startswith("snap_")])
        while len(all_snaps) > 25:
            oldest = all_snaps.pop(0)
            shutil.rmtree(os.path.join(s_dir, oldest), ignore_errors=True)

        self.reload_snapshots()

    def _read_snapshot_meta(self, s_path, folder_name):
        meta_file = os.path.join(s_path, ".snap_meta.json")
        if os.path.exists(meta_file):
            try:
                with open(meta_file, "r", encoding="utf-8") as mf:
                    return json.load(mf)
            except Exception:
                pass

        time_raw = folder_name.replace("snap_", "")
        try:
            parts = time_raw.split("_")
            dt = datetime.strptime(f"{parts[0]}_{parts[1]}", "%Y%m%d_%H%M%S")
            date_fmt = dt.strftime("%d.%m.%Y %H:%M:%S")
        except Exception:
            date_fmt = time_raw

        files_list = []
        total_b = 0
        for root, _, files in os.walk(s_path):
            for f in sorted(files):
                if f == ".snap_meta.json":
                    continue
                fp = os.path.join(root, f)
                files_list.append(os.path.relpath(fp, s_path))
                total_b += os.path.getsize(fp)

        return {
            "timestamp": date_fmt,
            "reason_key": "timeline_reason_manual",
            "note": "",
            "file_count": len(files_list),
            "size_kb": round(total_b / 1024.0, 1),
            "files": files_list
        }

    def reload_snapshots(self):
        while self.list_layout.count() > 1:
            item = self.list_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        s_dir = self._get_snapshots_dir(create=False)
        if not s_dir or not os.path.exists(s_dir):
            self.lbl_count_badge.setText("0")
            lbl = QLabel(i18n.t("timeline_empty"))
            lbl.setWordWrap(True)
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl.setStyleSheet("color: #71717a; font-size: 12px; padding: 36px;")
            self.list_layout.insertWidget(0, lbl)
            return

        snaps = sorted(
            [d for d in os.listdir(s_dir) if d.startswith("snap_") and os.path.isdir(os.path.join(s_dir, d))],
            reverse=True
        )
        self.lbl_count_badge.setText(str(len(snaps)))

        if not snaps:
            lbl = QLabel(i18n.t("timeline_empty"))
            lbl.setWordWrap(True)
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl.setStyleSheet("color: #71717a; font-size: 12px; padding: 36px;")
            self.list_layout.insertWidget(0, lbl)
            return

        total = len(snaps)
        for idx, s in enumerate(snaps):
            s_path = os.path.join(s_dir, s)
            milestone_num = total - idx
            meta_info = self._read_snapshot_meta(s_path, s)
            card = SnapshotCard(milestone_num, s_path, meta_info)
            card.restore_requested.connect(self._restore_snapshot)
            card.delete_requested.connect(self._delete_single_snapshot)
            self.list_layout.insertWidget(self.list_layout.count() - 1, card)

    def _delete_single_snapshot(self, snap_path):
        if os.path.exists(snap_path):
            shutil.rmtree(snap_path, ignore_errors=True)
            self.reload_snapshots()

    def _restore_snapshot(self, snap_path, date_str=""):
        if not os.path.exists(snap_path):
            return
        p_dir = self._ensure_project_dir()
        if not p_dir or not os.path.isdir(p_dir):
            return
        msg = i18n.t("timeline_confirm_msg").replace("{date}", date_str or os.path.basename(snap_path))
        reply = QMessageBox.question(
            self, i18n.t("timeline_confirm_title"),
            msg,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        if reply == QMessageBox.StandardButton.Yes:
            preserved = {".snapshots", ".git", "venv", ".venv", "env", "node_modules", "dist", "build", "target"}
            try:
                for item in os.listdir(p_dir):
                    if item in preserved:
                        continue
                    full_p = os.path.join(p_dir, item)
                    if os.path.isdir(full_p):
                        shutil.rmtree(full_p, ignore_errors=True)
                    else:
                        try:
                            os.remove(full_p)
                        except OSError:
                            pass

                for item in os.listdir(snap_path):
                    if item == ".snap_meta.json":
                        continue
                    s = os.path.join(snap_path, item)
                    d = os.path.join(p_dir, item)
                    if os.path.isdir(s):
                        shutil.copytree(s, d, dirs_exist_ok=True)
                    else:
                        shutil.copy2(s, d)

                self.project_restored_signal.emit()
                QMessageBox.information(self, i18n.t("timeline_confirm_title"), i18n.t("timeline_restore_success"))
            except OSError as e:
                QMessageBox.warning(self, i18n.t("timeline_confirm_title"), str(e))

    def clear_snapshots(self):
        s_dir = self._get_snapshots_dir(create=False)
        if s_dir and os.path.exists(s_dir):
            msg = i18n.t("dialog_delete_msg").replace("{name}", i18n.t("timeline_title"))
            reply = QMessageBox.question(
                self, i18n.t("timeline_btn_clear"), msg,
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
            )
            if reply == QMessageBox.StandardButton.Yes:
                shutil.rmtree(s_dir, ignore_errors=True)
                self.reload_snapshots()
