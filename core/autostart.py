import os
import sys
import shutil

APP_DESKTOP_ID = "linux-ai-builder"
AUTOSTART_DIR = os.path.expanduser("~/.config/autostart")
APPLICATIONS_DIR = os.path.expanduser("~/.local/share/applications")
ICONS_DIR = os.path.expanduser("~/.local/share/icons/hicolor/scalable/apps")

AUTOSTART_FILE = os.path.join(AUTOSTART_DIR, f"{APP_DESKTOP_ID}.desktop")
LAUNCHER_FILE = os.path.join(APPLICATIONS_DIR, f"{APP_DESKTOP_ID}.desktop")
USER_ICON_FILE = os.path.join(ICONS_DIR, f"{APP_DESKTOP_ID}.svg")


def get_base_dir():
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return sys._MEIPASS
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def get_resource_path(rel_path):
    return os.path.join(get_base_dir(), rel_path)


def sync_user_icon():
    """assets/logo.svg dosyasını ~/.local/share/icons altına kopyalar ve ikon yolunu döner."""
    src_logo = get_resource_path(os.path.join("assets", "logo.svg"))
    if os.path.exists(src_logo):
        try:
            os.makedirs(ICONS_DIR, exist_ok=True)
            shutil.copy2(src_logo, USER_ICON_FILE)
            return USER_ICON_FILE
        except Exception:
            return src_logo
    return APP_DESKTOP_ID


def _get_exec_and_workdir():
    if getattr(sys, "frozen", False):
        exe_path = os.path.abspath(sys.executable)
        return f'"{exe_path}"', os.path.dirname(exe_path)

    root_dir = get_base_dir()
    run_sh = os.path.join(root_dir, "run.sh")
    if os.path.exists(run_sh) and os.access(run_sh, os.X_OK):
        return f'"{run_sh}"', root_dir

    main_py = os.path.join(root_dir, "main.py")
    return f'"{sys.executable}" "{main_py}"', root_dir


def _build_desktop_content(is_autostart=False):
    exec_cmd, work_dir = _get_exec_and_workdir()
    icon_path = sync_user_icon()
    lines = [
        "[Desktop Entry]",
        "Type=Application",
        "Version=1.0",
        "Name=Linux AI Builder",
        "GenericName=Local AI Vibe Coding IDE",
        "Comment=Autonomous Local LLM Vibe Coding IDE for Linux",
        f"Exec={exec_cmd}",
        f"Path={work_dir}",
        f"Icon={icon_path}",
        "Terminal=false",
        "Categories=Development;IDE;",
        f"StartupWMClass={APP_DESKTOP_ID}",
    ]
    if is_autostart:
        lines.append("X-GNOME-Autostart-enabled=true")
    return "\n".join(lines) + "\n"


def is_autostart_enabled():
    return os.path.exists(AUTOSTART_FILE)


def set_autostart(enabled: bool):
    try:
        if enabled:
            os.makedirs(AUTOSTART_DIR, exist_ok=True)
            with open(AUTOSTART_FILE, "w", encoding="utf-8") as f:
                f.write(_build_desktop_content(is_autostart=True))
        else:
            if os.path.exists(AUTOSTART_FILE):
                os.remove(AUTOSTART_FILE)
        return True
    except Exception as e:
        print("Autostart yapılandırma hatası:", e)
        return False


SYSTEM_LAUNCHER_FILE = f"/usr/share/applications/{APP_DESKTOP_ID}.desktop"


def sync_desktop_launcher():
    """Linux uygulama menüsündeki başlatıcıyı ve simgesini yeni SVG baykuş logosuyla eşitler."""
    try:
        # .deb/.rpm paketi kuruluysa sistem başlatıcısı geçerlidir; eski yerel kopyayı temizle
        if getattr(sys, "frozen", False) and os.path.exists(SYSTEM_LAUNCHER_FILE):
            if os.path.exists(LAUNCHER_FILE):
                os.remove(LAUNCHER_FILE)
            return True

        os.makedirs(APPLICATIONS_DIR, exist_ok=True)
        with open(LAUNCHER_FILE, "w", encoding="utf-8") as f:
            f.write(_build_desktop_content(is_autostart=False))
        return True
    except Exception as e:
        print("Desktop launcher güncelleme hatası:", e)
        return False
