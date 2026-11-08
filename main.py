import sys
import os

os.environ["QTWEBENGINE_DISABLE_SANDBOX"] = "1"
os.environ["QT_AUTO_SCREEN_SCALE_FACTOR"] = "1"
os.environ["QT_ENABLE_HIGHDPI_SCALING"] = "1"

# WebEngine ve OpenGL paylasim kalkanlari
import PyQt6.QtWebEngineWidgets
from PyQt6.QtCore import Qt, QCoreApplication
try:
    QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts, True)
except Exception:
    pass

from PyQt6.QtWidgets import QApplication
from ui.main_window import MainWindow
from ui.theme import generate_theme
from core.settings_manager import settings

def main():
    app = QApplication(sys.argv)

    theme_mode = settings.get_effective_theme()
    font_size = settings.get("font_size_ui", 12)
    app.setStyleSheet(generate_theme(theme_mode, font_size))

    window = MainWindow()
    window.show()

    sys.exit(app.exec())

if __name__ == "__main__":
    main()
