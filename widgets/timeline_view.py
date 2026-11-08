import os
import shutil
import time
from datetime import datetime
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QScrollArea, QFrame, QMessageBox, QSizePolicy
)
from PyQt6.QtCore import Qt, pyqtSignal

class SnapshotCard(QFrame):
    restore_requested = pyqtSignal(str) # snapshot_folder_path

    def __init__(self, snap_path, timestamp_str, file_count, parent=None):
        super().__init__(parent)
        self.snap_path = snap_path
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        self.setStyleSheet("""
            SnapshotCard {
                background: #18181b;
                border: 1px solid #27272a;
                border-radius: 8px;
                padding: 8px;
            }
            SnapshotCard:hover {
                border-color: #38bdf8;
            }
        """)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(10)

        icon_lbl = QLabel("📸")
        icon_lbl.setStyleSheet("font-size: 16px;")
        layout.addWidget(icon_lbl)

        info_layout = QVBoxLayout()
        info_layout.setSpacing(2)

        title_lbl = QLabel(f"Dönüm Noktası (Milestone)")
        title_lbl.setStyleSheet("color: #f1f5f9; font-size: 12px; font-weight: bold;")
        info_layout.addWidget(title_lbl)

        desc_lbl = QLabel(f"📅 {timestamp_str}  ·  📂 {file_count} kaynak dosya")
        desc_lbl.setStyleSheet("color: #94a3b8; font-size: 10px; font-family: monospace;")
        info_layout.addWidget(desc_lbl)

        layout.addLayout(info_layout, 1)

        btn_restore = QPushButton("↩️ Bu Versiyona Dön")
        btn_restore.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_restore.setStyleSheet("""
            QPushButton {
                background: #1e293b; color: #38bdf8; border: 1px solid #0284c7;
                border-radius: 4px; padding: 4px 10px; font-size: 11px; font-weight: bold;
            }
            QPushButton:hover { background: #0284c7; color: #fff; }
        """)
        btn_restore.clicked.connect(lambda: self.restore_requested.emit(self.snap_path))
        layout.addWidget(btn_restore)


class TimelineViewWidget(QWidget):
    project_restored_signal = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.current_project_dir = ""

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)

        # Üst Panel
        header = QWidget()
        h_layout = QHBoxLayout(header)
        h_layout.setContentsMargins(0, 0, 0, 0)

        title_lbl = QLabel("⏳ Proje Zaman Çizelgesi & Sürüm Noktaları (Timeline)")
        title_lbl.setStyleSheet("color: #38bdf8; font-size: 13px; font-weight: bold;")
        h_layout.addWidget(title_lbl)
        h_layout.addStretch()

        btn_take_snap = QPushButton("📸 Anlık Görüntü Al")
        btn_take_snap.setStyleSheet("background: #2563eb; color: #fff; border-radius: 4px; padding: 4px 10px; font-size: 11px; font-weight: bold;")
        btn_take_snap.clicked.connect(self.take_snapshot)
        h_layout.addWidget(btn_take_snap)

        btn_clear = QPushButton("Geçmişi Temizle")
        btn_clear.setStyleSheet("background: #27272a; color: #ef4444; border-radius: 4px; padding: 4px 8px; font-size: 11px;")
        btn_clear.clicked.connect(self.clear_snapshots)
        h_layout.addWidget(btn_clear)

        layout.addWidget(header)

        # Snapshots Listesi
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setStyleSheet("QScrollArea { border: 1px solid #27272a; border-radius: 8px; background: #0c0c0e; }")

        self.container = QWidget()
        self.list_layout = QVBoxLayout(self.container)
        self.list_layout.setContentsMargins(12, 12, 12, 12)
        self.list_layout.setSpacing(8)
        self.list_layout.addStretch()

        self.scroll.setWidget(self.container)
        layout.addWidget(self.scroll, 1)

    def set_project_dir(self, p_dir):
        self.current_project_dir = p_dir
        self.reload_snapshots()

    def _get_snapshots_dir(self):
        if not self.current_project_dir:
            return None
        s_dir = os.path.join(self.current_project_dir, ".snapshots")
        os.makedirs(s_dir, exist_ok=True)
        return s_dir

    def take_snapshot(self):
        s_dir = self._get_snapshots_dir()
        if not s_dir:
            return

        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        target_dir = os.path.join(s_dir, f"snap_{timestamp}")
        os.makedirs(target_dir, exist_ok=True)

        for item in os.listdir(self.current_project_dir):
            if item in (".snapshots", ".git", "venv", "node_modules", "__pycache__"):
                continue
            s_path = os.path.join(self.current_project_dir, item)
            d_path = os.path.join(target_dir, item)
            if os.path.isdir(s_path):
                shutil.copytree(s_path, d_path, dirs_exist_ok=True)
            else:
                shutil.copy2(s_path, d_path)

        self.reload_snapshots()

    def reload_snapshots(self):
        while self.list_layout.count() > 1:
            item = self.list_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        s_dir = self._get_snapshots_dir()
        if not s_dir or not os.path.exists(s_dir):
            return

        snaps = sorted(
            [d for d in os.listdir(s_dir) if d.startswith("snap_")],
            reverse=True
        )

        if not snaps:
            lbl = QLabel("📷 Henüz kaydedilmiş sürüm noktası yok.\nYukarıdaki 'Anlık Görüntü Al' butonuyla veya kod değiştikçe otomatik oluşacaktır.")
            lbl.setStyleSheet("color: #71717a; font-size: 12px; padding: 20px;")
            self.list_layout.insertWidget(0, lbl)
            return

        for s in snaps:
            s_path = os.path.join(s_dir, s)
            time_raw = s.replace("snap_", "")
            try:
                dt = datetime.strptime(time_raw, "%Y%m%d_%H%M%S")
                date_fmt = dt.strftime("%d.%m.%Y %H:%M:%S")
            except Exception:
                date_fmt = s

            file_count = sum(len(files) for _, _, files in os.walk(s_path))
            card = SnapshotCard(s_path, date_fmt, file_count)
            card.restore_requested.connect(self._restore_snapshot)
            self.list_layout.insertWidget(self.list_layout.count() - 1, card)

    def _restore_snapshot(self, snap_path):
        reply = QMessageBox.question(
            self, "Geri Yükleme Onayı",
            "Bu sürüm noktasına dönmek mevcut değiştirilmiş dosyaların üzerine yazacaktır. Devam edilsin mi?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        if reply == QMessageBox.StandardButton.Yes:
            for item in os.listdir(self.current_project_dir):
                if item in (".snapshots", ".git", "venv", "node_modules"):
                    continue
                full_p = os.path.join(self.current_project_dir, item)
                if os.path.isdir(full_p):
                    shutil.rmtree(full_p, ignore_errors=True)
                else:
                    os.remove(full_p)

            for item in os.listdir(snap_path):
                s = os.path.join(snap_path, item)
                d = os.path.join(self.current_project_dir, item)
                if os.path.isdir(s):
                    shutil.copytree(s, d, dirs_exist_ok=True)
                else:
                    shutil.copy2(s, d)

            self.project_restored_signal.emit()
            QMessageBox.information(self, "Başarılı", "✅ Proje başarıyla seçilen sürüme döndürüldü!")

    def clear_snapshots(self):
        s_dir = self._get_snapshots_dir()
        if s_dir and os.path.exists(s_dir):
            shutil.rmtree(s_dir, ignore_errors=True)
            self.reload_snapshots()
