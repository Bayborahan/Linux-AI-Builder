import sys
import os
import traceback

os.environ.setdefault("QTWEBENGINE_DISABLE_SANDBOX", "1")
os.environ.setdefault("QT_AUTO_SCREEN_SCALE_FACTOR", "1")
os.environ.setdefault("QT_ENABLE_HIGHDPI_SCALING", "1")
os.environ.setdefault(
    "QTWEBENGINE_CHROMIUM_FLAGS",
    "--disable-backgrounding-occluded-windows "
    "--enable-zero-copy "
    "--disable-features=CalculateNativeWinOcclusion "
    "--in-process-gpu"
)

def _install_safe_excepthook():
    """PyQt6 slot/event içinde yakalanmayan Python hatalarının SIGABRT ile uygulamayı kapatmasını önler."""
    orig_hook = sys.excepthook

    def _safe_hook(exc_type, exc_value, exc_tb):
        if issubclass(exc_type, KeyboardInterrupt):
            orig_hook(exc_type, exc_value, exc_tb)
            return
        try:
            sys.stderr.write("[Linux AI Builder] Unhandled exception caught safely:\n")
            traceback.print_exception(exc_type, exc_value, exc_tb, file=sys.stderr)
            sys.stderr.flush()
        except Exception:
            pass

    sys.excepthook = _safe_hook


_install_safe_excepthook()

import PyQt6.QtWebEngineWidgets
from PyQt6.QtCore import Qt, QCoreApplication
try:
    QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts, True)
except Exception:
    pass

from PyQt6.QtWidgets import QApplication
from core.settings_manager import settings
from core.i18n import i18n
from core.autostart import APP_DESKTOP_ID, sync_desktop_launcher
from ui.icons import get_app_logo_icon
from ui.main_window import MainWindow
from ui.theme import generate_theme

def main():
    app = QApplication(sys.argv)
    app.setApplicationName("Linux AI Builder")
    app.setDesktopFileName(APP_DESKTOP_ID)
    app.setWindowIcon(get_app_logo_icon())

    # Uygulama menüsü ve başlatıcı simgesini SVG baykuş logosuyla senkronize et
    sync_desktop_launcher()

    i18n.set_language(settings.get_effective_language())
    theme_mode = settings.get_effective_theme()
    font_size = settings.get("font_size_ui", 12)
    app.setStyleSheet(generate_theme(theme_mode, font_size))

    window = MainWindow()
    window.show()

    sys.exit(app.exec())

if __name__ == "__main__":
    main()
