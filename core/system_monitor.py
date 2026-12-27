from PyQt6.QtCore import QObject, pyqtSignal, QTimer

try:
    import psutil
except ImportError:
    psutil = None

class SystemMonitor(QObject):
    stats_updated = pyqtSignal(float, float, float) # used_gb, total_gb, percent

    def __init__(self, interval_ms=2500, parent=None):
        super().__init__(parent)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._check_stats)
        self.timer.start(interval_ms)
        QTimer.singleShot(0, self._check_stats)

    def stop(self):
        if self.timer.isActive():
            self.timer.stop()

    def _check_stats(self):
        if psutil is not None:
            try:
                mem = psutil.virtual_memory()
                used_gb = round(mem.used / (1024 ** 3), 1)
                total_gb = round(mem.total / (1024 ** 3), 1)
                self.stats_updated.emit(used_gb, total_gb, mem.percent)
                return
            except Exception:
                pass

        try:
            mem_info = {}
            with open("/proc/meminfo", "r") as f:
                for line in f:
                    parts = line.split(":")
                    if len(parts) == 2:
                        key = parts[0].strip()
                        val = int(parts[1].strip().split()[0])
                        mem_info[key] = val

            total_kb = mem_info.get("MemTotal", 1)
            avail_kb = mem_info.get("MemAvailable", total_kb)
            used_kb = total_kb - avail_kb

            total_gb = round(total_kb / (1024 * 1024), 1)
            used_gb = round(used_kb / (1024 * 1024), 1)
            percent = round((used_kb / total_kb) * 100, 1)

            self.stats_updated.emit(used_gb, total_gb, percent)
        except Exception:
            self.stats_updated.emit(0.0, 0.0, 0.0)
