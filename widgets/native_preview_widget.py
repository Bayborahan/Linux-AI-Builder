import os
import shutil
import subprocess
import threading
import time
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QStackedWidget, QPlainTextEdit, QSizePolicy
)
from PyQt6.QtGui import QGuiApplication, QPixmap
from PyQt6.QtCore import Qt, QThread, pyqtSignal, QTimer

from core.env_utils import clean_subprocess_env
from core.error_parser import UniversalErrorParser
from core.i18n import i18n
from core.native_preview import (
    build_gui_launch_env,
    build_native_project,
    choose_display_backend,
    find_free_x_display,
    terminate_process_group,
    wait_for_x_display,
)
from ui.icons import get_svg_icon


class _NativeBuildWorker(QThread):
    build_finished = pyqtSignal(int, bool, list, str)

    def __init__(self, run_id, project_dir, spec, parent=None):
        super().__init__(parent)
        self.run_id = run_id
        self.project_dir = project_dir
        self.spec = spec

    def run(self):
        try:
            ok, argv, out = build_native_project(self.project_dir, self.spec)
            self.build_finished.emit(self.run_id, ok, argv, out)
        except Exception as e:
            self.build_finished.emit(self.run_id, False, [], str(e))


class _XvfbMjpegWorker(QThread):
    frame_ready = pyqtSignal(bytes)

    def __init__(self, display_str, width, height, parent=None):
        super().__init__(parent)
        self.display_str = display_str
        self.width = max(320, int(width))
        self.height = max(240, int(height))
        self._stop = threading.Event()
        self._proc_lock = threading.Lock()
        self._proc = None

    def stop(self):
        self._stop.set()
        with self._proc_lock:
            proc = self._proc
        terminate_process_group(proc)

    def run(self):
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg or self._stop.is_set():
            return
        cmd = [
            ffmpeg,
            "-loglevel", "error",
            "-f", "x11grab",
            "-framerate", "15",
            "-video_size", f"{self.width}x{self.height}",
            "-i", f"{self.display_str}.0",
            "-f", "image2pipe",
            "-vcodec", "mjpeg",
            "-q:v", "6",
            "-",
        ]
        proc = None
        try:
            if self._stop.is_set():
                return
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                env=clean_subprocess_env(),
                start_new_session=True,
            )
            with self._proc_lock:
                self._proc = proc
            if self._stop.is_set():
                terminate_process_group(proc)
                return
            buf = bytearray()
            while not self._stop.is_set() and proc.poll() is None:
                chunk = proc.stdout.read(16384)
                if not chunk:
                    break
                buf.extend(chunk)
                while True:
                    soi = buf.find(b"\xff\xd8")
                    if soi == -1:
                        if len(buf) > 262144:
                            buf.clear()
                        break
                    eoi = buf.find(b"\xff\xd9", soi + 2)
                    if eoi == -1:
                        if soi > 0:
                            del buf[:soi]
                        break
                    frame = bytes(buf[soi:eoi + 2])
                    del buf[:eoi + 2]
                    self.frame_ready.emit(frame)
        except Exception:
            pass
        finally:
            if proc and proc.stdout:
                try:
                    proc.stdout.close()
                except Exception:
                    pass
            terminate_process_group(proc)
            with self._proc_lock:
                if self._proc is proc:
                    self._proc = None


class NativePreviewWidget(QWidget):
    runtime_log_signal = pyqtSignal(str, str, int)  # level, message, line
    console_error_detected = pyqtSignal(str, str, str, int)  # level, message, file_path, line
    app_crashed_signal = pyqtSignal(str)
    _append_log_signal = pyqtSignal(int, str)
    _show_crash_signal = pyqtSignal(int, str)
    _app_exited_signal = pyqtSignal(int, int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumWidth(0)
        self.current_project_dir = ""
        self.current_spec = None
        self.active_display = ""
        self._active_display_size = (800, 600)
        self.active_backend = ""
        self._run_counter = 0

        self._display_proc = None
        self._app_proc = None
        self._build_worker = None
        self._stream_worker = None
        self._retired_workers = []
        self._log_thread = None
        self._stop_log_ev = threading.Event()
        self._last_frame_pixmap = None

        self._append_log_signal.connect(self._on_append_runtime_log)
        self._show_crash_signal.connect(self._on_show_crash_panel)
        self._app_exited_signal.connect(self._on_app_exited)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Üst Native Durum Çubuğu
        self.status_bar = QWidget()
        self.status_bar.setFixedHeight(28)
        self.status_bar.setStyleSheet("background: #141418; border-bottom: 1px solid #27272a;")
        sb_layout = QHBoxLayout(self.status_bar)
        sb_layout.setContentsMargins(8, 0, 8, 0)
        sb_layout.setSpacing(6)

        self.lbl_status = QLabel(i18n.t("native_preview_idle"))
        self.lbl_status.setStyleSheet("color: #94a3b8; font-size: 10.5px; font-family: monospace; border: none; background: transparent;")
        sb_layout.addWidget(self.lbl_status, 1)

        self.btn_restart = QPushButton(f" {i18n.t('native_preview_restart')}")
        self.btn_restart.setIcon(get_svg_icon("refresh", color="#38bdf8", size=11))
        self.btn_restart.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_restart.setFixedHeight(20)
        self.btn_restart.setStyleSheet(
            "QPushButton { background: #1e293b; color: #38bdf8; border: 1px solid #0284c7; border-radius: 4px; padding: 0 7px; font-size: 10px; font-weight: bold; } "
            "QPushButton:hover { background: #0284c7; color: #fff; }"
        )
        self.btn_restart.clicked.connect(self.restart_preview)
        sb_layout.addWidget(self.btn_restart)

        self.btn_stop = QPushButton(f" {i18n.t('btn_stop')}")
        self.btn_stop.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_stop.setFixedHeight(20)
        self.btn_stop.setStyleSheet(
            "QPushButton { background: rgba(239, 68, 68, 0.16); color: #f87171; border: 1px solid rgba(239, 68, 68, 0.45); border-radius: 4px; padding: 0 7px; font-size: 10px; font-weight: bold; } "
            "QPushButton:hover { background: #dc2626; color: #fff; }"
        )
        self.btn_stop.clicked.connect(self.stop_preview)
        sb_layout.addWidget(self.btn_stop)
        layout.addWidget(self.status_bar)

        # Ana Yüzey Yığını (0: Xephyr Gömülü Canvas, 1: Wayland Xvfb Akışı, 2: Bilgi/Derleme Çıktısı)
        self.surface_stack = QStackedWidget()

        self.canvas_host = QWidget()
        self.canvas_host.setStyleSheet("background-color: #09090b;")
        self._canvas_layout = QVBoxLayout(self.canvas_host)
        self._canvas_layout.setContentsMargins(0, 0, 0, 0)
        self._canvas_layout.setSpacing(0)
        self._xephyr_embed_widget = None
        self.surface_stack.addWidget(self.canvas_host)

        self.stream_label = QLabel()
        self.stream_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.stream_label.setMinimumSize(1, 1)
        self.stream_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.stream_label.setStyleSheet("background-color: #09090b; color: #94a3b8; font-size: 12px;")
        self.surface_stack.addWidget(self.stream_label)

        self.info_panel = QWidget()
        self.info_panel.setStyleSheet("background-color: #0c0c0e;")
        ip_layout = QVBoxLayout(self.info_panel)
        ip_layout.setContentsMargins(16, 16, 16, 16)
        ip_layout.setSpacing(10)

        self.lbl_info_headline = QLabel("")
        self.lbl_info_headline.setWordWrap(True)
        self.lbl_info_headline.setStyleSheet("color: #38bdf8; font-size: 13px; font-weight: bold; border: none; background: transparent;")
        ip_layout.addWidget(self.lbl_info_headline)

        self.txt_build_log = QPlainTextEdit()
        self.txt_build_log.setReadOnly(True)
        self.txt_build_log.setStyleSheet(
            "QPlainTextEdit { background: #141418; color: #cbd5e1; border: 1px solid #27272a; border-radius: 6px; padding: 8px; font-family: 'DejaVu Sans Mono', monospace; font-size: 11px; }"
        )
        ip_layout.addWidget(self.txt_build_log, 1)
        self.surface_stack.addWidget(self.info_panel)

        self.surface_stack.setCurrentWidget(self.info_panel)
        layout.addWidget(self.surface_stack, 1)

        i18n.language_changed.connect(self.retranslate_ui)

    def retranslate_ui(self):
        self.btn_restart.setText(f" {i18n.t('native_preview_restart')}")
        self.btn_stop.setText(f" {i18n.t('btn_stop')}")
        if not self.active_display and self._app_proc is None:
            self.lbl_status.setText(i18n.t("native_preview_idle"))

    def update_ui_theme(self, theme_mode):
        is_light = (theme_mode == "light")
        bg_bar = "#f1f5f9" if is_light else "#141418"
        border = "#cbd5e1" if is_light else "#27272a"
        txt = "#0f172a" if is_light else "#cbd5e1"
        self.status_bar.setStyleSheet(f"background: {bg_bar}; border-bottom: 1px solid {border};")
        self.info_panel.setStyleSheet(f"background-color: {'#f8fafc' if is_light else '#0c0c0e'};")
        self.txt_build_log.setStyleSheet(
            f"QPlainTextEdit {{ background: {'#ffffff' if is_light else '#141418'}; color: {txt}; "
            f"border: 1px solid {border}; border-radius: 6px; padding: 8px; font-family: 'DejaVu Sans Mono', monospace; font-size: 11px; }}"
        )

    def launch_project(self, project_dir, spec):
        self.stop_preview()
        self.current_project_dir = os.path.abspath(project_dir)
        self.current_spec = dict(spec)
        self._run_counter += 1
        run_id = self._run_counter

        label = spec.get("label", "Native GUI")
        entry = spec.get("entry", "")
        self.txt_build_log.clear()

        if spec.get("needs_build"):
            self.lbl_status.setText(i18n.t("native_preview_building").replace("{lang}", label))
            self.lbl_status.setStyleSheet("color: #facc15; font-size: 10.5px; font-family: monospace; border: none; background: transparent;")
            self.lbl_info_headline.setText(f"⚙️ {i18n.t('native_preview_building').replace('{lang}', label)} ({entry})")
            self.surface_stack.setCurrentWidget(self.info_panel)
        else:
            self.lbl_status.setText(f"⏳ {label} ({entry})...")
            self.lbl_status.setStyleSheet("color: #38bdf8; font-size: 10.5px; font-family: monospace; border: none; background: transparent;")

        self._retire_worker(self._build_worker)
        worker = _NativeBuildWorker(run_id, self.current_project_dir, self.current_spec, parent=self)
        worker.build_finished.connect(self._on_build_finished)
        worker.finished.connect(lambda w=worker: self._cleanup_retired_worker(w))
        self._build_worker = worker
        worker.start()

    def _retire_worker(self, worker):
        if worker is None:
            return
        if worker.isRunning():
            if worker not in self._retired_workers:
                self._retired_workers.append(worker)
            try:
                worker.finished.connect(lambda w=worker: self._cleanup_retired_worker(w))
            except Exception:
                pass
        else:
            worker.deleteLater()

    def _cleanup_retired_worker(self, worker):
        if worker in self._retired_workers:
            self._retired_workers.remove(worker)
        if worker is not self._build_worker and worker is not self._stream_worker:
            worker.deleteLater()

    def restart_preview(self):
        if self.current_project_dir and self.current_spec:
            self.launch_project(self.current_project_dir, self.current_spec)

    def _on_build_finished(self, run_id, ok, argv, build_out):
        if run_id != self._run_counter:
            return

        if build_out:
            self.txt_build_log.appendPlainText(build_out)

        if not ok or not argv:
            self.lbl_status.setText(i18n.t("native_preview_build_failed"))
            self.lbl_status.setStyleSheet("color: #ef4444; font-size: 10.5px; font-family: monospace; font-weight: bold; border: none; background: transparent;")
            self.lbl_info_headline.setText(f"❌ {i18n.t('native_preview_build_failed')}")
            self.surface_stack.setCurrentWidget(self.info_panel)
            err_msg = build_out or "Native build failed"
            parsed_build = UniversalErrorParser.extract_errors_from_output(
                err_msg, project_dir=self.current_project_dir, source_tag="NATIVE_BUILD_ERROR"
            )
            if parsed_build:
                for item in parsed_build[:8]:
                    self.console_error_detected.emit(item["level"], item["message"], item["file"], item["line"])
            else:
                fp, ln = UniversalErrorParser.extract_file_and_line(err_msg, self.current_project_dir)
                self.console_error_detected.emit("error", f"[NATIVE_BUILD_ERROR] {err_msg[:600]}", fp, ln)
            self.app_crashed_signal.emit(err_msg)
            return

        QTimer.singleShot(40, lambda: self._start_runtime(run_id, argv))

    def _start_runtime(self, run_id, argv):
        if run_id != self._run_counter:
            return

        plat = (QGuiApplication.platformName() or "").lower()
        backend = choose_display_backend(plat)
        self.active_backend = backend

        w = max(520, self.surface_stack.width() or 800)
        h = max(380, self.surface_stack.height() or 600)
        self._active_display_size = (w, h)
        label = (self.current_spec or {}).get("label", "Native GUI")
        host_env = clean_subprocess_env()

        display_str = None
        if backend == "embedded_xephyr":
            display_str = find_free_x_display()
            self.surface_stack.setCurrentWidget(self.canvas_host)
            self._destroy_embed_surface()
            embed_w = QWidget(self.canvas_host)
            embed_w.setStyleSheet("background-color: #09090b;")
            embed_w.setAttribute(Qt.WidgetAttribute.WA_NativeWindow, True)
            self._canvas_layout.addWidget(embed_w)
            embed_w.show()
            self._xephyr_embed_widget = embed_w
            win_id = str(int(embed_w.winId()))
            xephyr_bin = shutil.which("Xephyr")
            self._display_proc = subprocess.Popen(
                [
                    xephyr_bin,
                    display_str,
                    "-parent", win_id,
                    "-screen", f"{w}x{h}",
                    "-resizeable",
                    "-no-host-grab",
                    "-ac",
                    "-br",
                    "-nolisten", "tcp",
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                env=host_env,
                start_new_session=True,
            )
            if not wait_for_x_display(display_str, timeout=3.5):
                terminate_process_group(self._display_proc)
                self._display_proc = None
                display_str = None
                backend = "direct"
                self.active_backend = backend
            else:
                self.active_display = display_str
                self.lbl_status.setText(f"● {label} · Xephyr ({display_str})")
                self.lbl_status.setStyleSheet("color: #4ade80; font-size: 10.5px; font-family: monospace; font-weight: bold; border: none; background: transparent;")

        elif backend == "xvfb_stream":
            display_str = find_free_x_display()
            xvfb_bin = shutil.which("Xvfb")
            self._display_proc = subprocess.Popen(
                [xvfb_bin, display_str, "-screen", "0", f"{w}x{h}x24", "-ac", "-nolisten", "tcp"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                env=host_env,
                start_new_session=True,
            )
            if wait_for_x_display(display_str, timeout=3.5):
                self.active_display = display_str
                self.surface_stack.setCurrentWidget(self.stream_label)
                self.lbl_status.setText(f"● {label} · Xvfb Stream ({display_str})")
                self.lbl_status.setStyleSheet("color: #4ade80; font-size: 10.5px; font-family: monospace; font-weight: bold; border: none; background: transparent;")
                self._stream_worker = _XvfbMjpegWorker(display_str, w, h, parent=self)
                self._stream_worker.frame_ready.connect(self._on_stream_frame)
                self._stream_worker.start()
            else:
                terminate_process_group(self._display_proc)
                self._display_proc = None
                display_str = None
                backend = "direct"
                self.active_backend = backend

        elif backend == "standalone_xephyr":
            display_str = find_free_x_display()
            xephyr_bin = shutil.which("Xephyr")
            sw, sh = min(1100, w), min(760, h)
            self._active_display_size = (sw, sh)
            self._display_proc = subprocess.Popen(
                [
                    xephyr_bin,
                    display_str,
                    "-screen", f"{sw}x{sh}",
                    "-resizeable",
                    "-ac",
                    "-br",
                    "-nolisten", "tcp",
                    "-title", f"Linux AI Builder — {label} Preview",
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                env=host_env,
                start_new_session=True,
            )
            if wait_for_x_display(display_str, timeout=3.5):
                self.active_display = display_str
                self.surface_stack.setCurrentWidget(self.info_panel)
                self.lbl_info_headline.setText(i18n.t("native_preview_wayland_xephyr").replace("{lang}", label).replace("{disp}", display_str))
                self.lbl_status.setText(f"● {label} · Wayland Xephyr ({display_str})")
                self.lbl_status.setStyleSheet("color: #4ade80; font-size: 10.5px; font-family: monospace; font-weight: bold; border: none; background: transparent;")
            else:
                terminate_process_group(self._display_proc)
                self._display_proc = None
                display_str = None
                backend = "direct"
                self.active_backend = backend

        if backend == "direct":
            self.active_display = ""
            self.surface_stack.setCurrentWidget(self.info_panel)
            self.lbl_info_headline.setText(i18n.t("native_preview_direct_info").replace("{lang}", label))
            self.lbl_status.setText(f"● {label} · Native Window")
            self.lbl_status.setStyleSheet("color: #38bdf8; font-size: 10.5px; font-family: monospace; font-weight: bold; border: none; background: transparent;")

        env = build_gui_launch_env(display_str=display_str, project_dir=self.current_project_dir)
        try:
            self._app_proc = subprocess.Popen(
                argv,
                cwd=self.current_project_dir,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
                start_new_session=True,
            )
        except Exception as e:
            self._cleanup_display_resources()
            self.lbl_status.setText(f"❌ {str(e)}")
            self.runtime_log_signal.emit("error", f"[NATIVE_LAUNCH_ERROR] {str(e)}", 1)
            return

        # Her çalıştırma için bağımsız durdurma olayı oluştur (eski thread yarış koşulunu önle)
        run_stop_ev = threading.Event()
        self._stop_log_ev = run_stop_ev
        proc_ref = self._app_proc
        cur_run_id = run_id
        proj_dir_ref = self.current_project_dir

        def _read_logs():
            all_lines = []
            err_lines = []
            pending_block = []
            emitted_error = False

            def _flush_pending():
                nonlocal emitted_error
                if not pending_block:
                    return
                block_txt = "\n".join(pending_block)
                pending_block.clear()
                parsed = UniversalErrorParser.extract_errors_from_output(
                    block_txt, project_dir=proj_dir_ref, source_tag="RUNTIME_ERROR"
                )
                if parsed:
                    for item in parsed[:8]:
                        if item["level"] == "error":
                            emitted_error = True
                        self.console_error_detected.emit(item["level"], item["message"], item["file"], item["line"])

            try:
                if proc_ref.stdout:
                    for raw_line in proc_ref.stdout:
                        if run_stop_ev.is_set():
                            break
                        line = raw_line.rstrip("\r\n")
                        if not line:
                            if pending_block:
                                _flush_pending()
                            continue
                        all_lines.append(line)
                        self._append_log_signal.emit(cur_run_id, line)

                        if pending_block:
                            pending_block.append(line)
                            # Traceback'in son exception satırı geldiyse bloğu hemen kapatıp gönder
                            if (
                                not line.startswith((" ", "\t"))
                                and UniversalErrorParser.classify_line(line) == "error"
                                and "Traceback (most recent call last):" not in line
                            ) or len(pending_block) >= 24:
                                err_lines.append(line)
                                _flush_pending()
                            continue

                        if "Traceback (most recent call last):" in line or line.lstrip().startswith(("Exception in thread ", "panic:", "error[E")):
                            pending_block.append(line)
                            err_lines.append(line)
                            continue

                        lvl = UniversalErrorParser.classify_line(line)
                        if lvl in ("error", "warn"):
                            err_lines.append(line)
                            fp, ln = UniversalErrorParser.extract_file_and_line(line, proj_dir_ref)
                            if lvl == "error":
                                emitted_error = True
                            self.console_error_detected.emit(lvl, f"[RUNTIME_ERROR] {line}", fp, ln)
                        else:
                            self.runtime_log_signal.emit("info", f"[NATIVE] {line}", 0)

                _flush_pending()
                rc = proc_ref.wait()
                if not run_stop_ev.is_set():
                    self._app_exited_signal.emit(cur_run_id, rc)
                    if rc not in (0, -15, -9, 143):
                        tail = "\n".join(all_lines[-25:]) if all_lines else f"Process exited with code {rc}"
                        summary = "\n".join(err_lines[-8:]) if err_lines else tail
                        if not emitted_error:
                            parsed_tail = UniversalErrorParser.extract_errors_from_output(
                                tail, project_dir=proj_dir_ref, source_tag="NATIVE_CRASH"
                            )
                            if parsed_tail:
                                for item in parsed_tail[:6]:
                                    self.console_error_detected.emit(item["level"], item["message"], item["file"], item["line"])
                            else:
                                fp, ln = UniversalErrorParser.extract_file_and_line(tail, proj_dir_ref)
                                self.console_error_detected.emit(
                                    "error", f"[NATIVE_CRASH] (exit {rc}) {summary[:500]}", fp, ln
                                )
                        self._show_crash_signal.emit(cur_run_id, tail)
                        self.app_crashed_signal.emit(summary)
            except Exception:
                pass
            finally:
                if proc_ref and proc_ref.stdout:
                    try:
                        proc_ref.stdout.close()
                    except Exception:
                        pass

        self._log_thread = threading.Thread(target=_read_logs, daemon=True)
        self._log_thread.start()

    def _on_append_runtime_log(self, run_id, line):
        if run_id != self._run_counter:
            return
        self.txt_build_log.appendPlainText(line)

    def _on_app_exited(self, run_id, rc):
        if run_id != self._run_counter:
            return
        # Uygulama kapandığında sanal ekranı ve ffmpeg akışını arka planda bırakma
        self._cleanup_display_resources()
        self._app_proc = None
        if rc == 0:
            self.lbl_status.setText(i18n.t("native_preview_idle"))
            self.lbl_status.setStyleSheet("color: #94a3b8; font-size: 10.5px; font-family: monospace; border: none; background: transparent;")

    def _on_show_crash_panel(self, run_id, detail_text):
        if run_id != self._run_counter:
            return
        is_en = (i18n.current_lang == "en")
        self.lbl_status.setText("❌ App exited with error" if is_en else "❌ Uygulama hata ile kapandı")
        self.lbl_status.setStyleSheet("color: #ef4444; font-size: 10.5px; font-family: monospace; font-weight: bold; border: none; background: transparent;")
        self.lbl_info_headline.setText(
            "❌ Native Application Failed / Crashed:" if is_en else "❌ Native Uygulama Başlatılamadı / Hata ile Kapandı:"
        )
        if detail_text and not self.txt_build_log.toPlainText().strip():
            self.txt_build_log.setPlainText(detail_text)
        self.surface_stack.setCurrentWidget(self.info_panel)

    def _on_stream_frame(self, jpeg_bytes):
        pix = QPixmap()
        if pix.loadFromData(jpeg_bytes, "JPG"):
            self._last_frame_pixmap = pix
            scaled = pix.scaled(
                self.stream_label.size(),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            self.stream_label.setPixmap(scaled)

    def capture_snapshot(self, save_path):
        """Native GUI önizlemesinin ekran görüntüsünü PNG olarak kaydeder (AI Vision için)."""
        if self._last_frame_pixmap and not self._last_frame_pixmap.isNull():
            return self._last_frame_pixmap.save(save_path, "PNG")

        if self.active_display and shutil.which("ffmpeg"):
            try:
                dw, dh = self._active_display_size
                res = subprocess.run(
                    [
                        "ffmpeg", "-y", "-loglevel", "error",
                        "-f", "x11grab", "-video_size", f"{dw}x{dh}",
                        "-i", f"{self.active_display}.0",
                        "-frames:v", "1", save_path,
                    ],
                    capture_output=True,
                    env=clean_subprocess_env(),
                    timeout=4,
                )
                if res.returncode == 0 and os.path.exists(save_path) and os.path.getsize(save_path) > 0:
                    return True
            except Exception:
                pass

        pix = self.surface_stack.grab()
        if not pix.isNull():
            return pix.save(save_path, "PNG")
        return False

    def _cleanup_display_resources(self):
        if self._stream_worker:
            sw = self._stream_worker
            self._stream_worker = None
            try:
                sw.stop()
                if not sw.wait(1200):
                    self._retire_worker(sw)
                else:
                    sw.deleteLater()
            except Exception:
                pass

        terminate_process_group(self._display_proc)
        self._display_proc = None
        self._destroy_embed_surface()
        self.active_display = ""

    def _destroy_embed_surface(self):
        if getattr(self, "_xephyr_embed_widget", None) is not None:
            try:
                self._canvas_layout.removeWidget(self._xephyr_embed_widget)
                self._xephyr_embed_widget.hide()
                self._xephyr_embed_widget.deleteLater()
            except Exception:
                pass
            self._xephyr_embed_widget = None

    def stop_preview(self):
        self._run_counter += 1
        self._stop_log_ev.set()

        if self._build_worker:
            bw = self._build_worker
            self._build_worker = None
            try:
                bw.build_finished.disconnect(self._on_build_finished)
            except Exception:
                pass
            self._retire_worker(bw)

        terminate_process_group(self._app_proc)
        self._app_proc = None

        self._cleanup_display_resources()
        self._last_frame_pixmap = None
        self.lbl_status.setText(i18n.t("native_preview_idle"))
        self.lbl_status.setStyleSheet("color: #94a3b8; font-size: 10.5px; font-family: monospace; border: none; background: transparent;")
