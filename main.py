import sys
import os

os.environ["QTWEBENGINE_DISABLE_SANDBOX"] = "1"
os.environ["QT_AUTO_SCREEN_SCALE_FACTOR"] = "1"
os.environ["QT_ENABLE_HIGHDPI_SCALING"] = "1"
os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = (
    "--disable-backgrounding-occluded-windows "
    "--enable-zero-copy "
    "--disable-features=CalculateNativeWinOcclusion "
    "--in-process-gpu"
)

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
