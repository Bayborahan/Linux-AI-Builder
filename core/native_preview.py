import hashlib
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from core.env_utils import clean_subprocess_env

IGNORED_DIRS = {
    "venv", ".venv", "env", ".git", "node_modules", "__pycache__",
    "dist", "build", "target", ".snapshots", ".idea", ".vscode",
}

PYTHON_GUI_RE = re.compile(
    r'(?:^|\n)\s*(?:'
    r'import\s+[^\n#]*\b(?:PyQt6|PyQt5|PySide6|PySide2|tkinter|Tkinter|customtkinter|pygame|kivy|wx|dearpygui|flet|panda3d|direct\.showbase|ursina|arcade|pyglet|moderngl|moderngl_window|OpenGL|glfw|sdl2|pyray|raylib|vispy|turtle|webview)\b'
    r'|from\s+(?:PyQt6|PyQt5|PySide6|PySide2|tkinter|Tkinter|customtkinter|pygame|kivy|wx|dearpygui|flet|panda3d|direct|ursina|arcade|pyglet|moderngl|moderngl_window|OpenGL|glfw|sdl2|pyray|raylib|vispy|turtle|webview)(?:\.[A-Za-z0-9_]+)*\s+import\b'
    r'|from\s+gi\.repository\s+import\s+[^\n#]*\bGtk\b'
    r')'
    r'|\bcv2\.imshow\s*\(',
)

PYTHON_GUI_REQ_RE = re.compile(
    r'(?:^|\n)\s*(?:panda3d|ursina|pygame(?:-ce)?|arcade|pyglet|pyqt6|pyqt5|pyside6|pyside2|customtkinter|kivy|wxpython|dearpygui|flet|raylib|moderngl-window|pyopengl|pywebview)\b',
    re.IGNORECASE,
)

RUST_GUI_CRATES = (
    "eframe", "egui", "iced", "slint", "gtk4", "gtk", "sdl2",
    "winit", "bevy", "fltk", "druid", "gpui", "macroquad", "relm4",
    "ggez", "minifb", "pixels", "piston", "tao", "glutin",
)

CPP_GUI_RE = re.compile(
    r'#\s*include\s*[<"](?:'
    r'QApplication|QtWidgets|QtGui|QMainWindow'
    r'|gtk/gtk\.h|gtkmm\.h'
    r'|SDL2?/SDL\.h'
    r'|raylib\.h'
    r'|GLFW/glfw3\.h'
    r'|GL/(?:glut|freeglut|glew)\.h'
    r'|glad/glad\.h'
    r'|imgui\.h'
    r'|FL/Fl\.H'
    r'|wx/wx\.h'
    r'|SFML/Graphics\.hpp'
    r'|allegro5/allegro\.h'
    r'|X11/Xlib\.h'
    r')',
)


def find_free_x_display(start=90, end=199):
    """Kullanılmayan bir X11 ekran numarası (örn. ':90') bulur."""
    for num in range(start, end + 1):
        sock = f"/tmp/.X11-unix/X{num}"
        lock = f"/tmp/.X{num}-lock"
        if not os.path.exists(sock) and not os.path.exists(lock):
            return f":{num}"
    return ":99"


def wait_for_x_display(display_str, timeout=3.5):
    """Xephyr veya Xvfb soketi hazır olana kadar bekler."""
    num = str(display_str).lstrip(":").split(".")[0]
    sock = f"/tmp/.X11-unix/X{num}"
    deadline = time.time() + timeout
    while time.time() < deadline:
        if os.path.exists(sock):
            return True
        time.sleep(0.05)
    return False


def choose_display_backend(platform_name="xcb"):
    """
    Oturum türüne (X11 vs Wayland) ve kurulu araçlara göre en güvenli ekran arka ucunu seçer:
    - 'embedded_xephyr': X11 üzerinde QWidget içine gömülü gerçek 60 FPS Xephyr
    - 'xvfb_stream': Wayland üzerinde QWidget içine canlı akış (Xvfb + ffmpeg)
    - 'standalone_xephyr': Wayland/XWayland üzerinde izole Xephyr penceresi
    - 'direct': Araç yoksa doğrudan sistem masaüstünde başlatma
    """
    plat = (platform_name or "").lower()
    has_xephyr = bool(shutil.which("Xephyr"))
    has_xvfb = bool(shutil.which("Xvfb"))
    has_ffmpeg = bool(shutil.which("ffmpeg"))

    if plat == "xcb":
        if has_xephyr:
            return "embedded_xephyr"
        if has_xvfb and has_ffmpeg:
            return "xvfb_stream"
        return "direct"

    # Wayland veya diğer platformlar: -parent XID uyuşmazlığı riskine asla girme
    if has_xvfb and has_ffmpeg:
        return "xvfb_stream"
    if has_xephyr:
        return "standalone_xephyr"
    return "direct"


def _get_ide_venv_root():
    """IDE'nin kendi özel sanal ortam (venv) kök dizinini döndürür (varsa)."""
    if getattr(sys, "frozen", False):
        return ""
    if sys.prefix != sys.base_prefix:
        return os.path.realpath(sys.prefix)
    return ""


def _pick_python_executable(project_dir):
    """
    Hedef Python projesi için doğru yorumlayıcıyı seçer:
    1. Projenin kendi venv/.venv/env dizini (varsa)
    2. Sistem python3 (/usr/bin/python3 vb.) — IDE'nin kendi venv'i haricinde!
    3. Yedek: sys.executable
    """
    for cand in (
        os.path.join(project_dir, "venv", "bin", "python"),
        os.path.join(project_dir, "venv", "bin", "python3"),
        os.path.join(project_dir, ".venv", "bin", "python"),
        os.path.join(project_dir, ".venv", "bin", "python3"),
        os.path.join(project_dir, "env", "bin", "python"),
    ):
        if os.path.isfile(cand) and os.access(cand, os.X_OK):
            return cand

    ide_venv = _get_ide_venv_root()

    # PATH içinde IDE'nin kendi venv'ini atlayarak gerçek sistem python3'ünü bul
    for sys_cand in ("/usr/bin/python3", "/usr/local/bin/python3"):
        if os.path.isfile(sys_cand) and os.access(sys_cand, os.X_OK):
            return sys_cand

    path_parts = os.environ.get("PATH", "").split(os.pathsep)
    for d in path_parts:
        if not d:
            continue
        if ide_venv and os.path.realpath(d).startswith(ide_venv):
            continue
        cand = os.path.join(d, "python3")
        if os.path.isfile(cand) and os.access(cand, os.X_OK):
            return cand

    if not getattr(sys, "frozen", False) and sys.executable and os.path.exists(sys.executable):
        return sys.executable
    return shutil.which("python3") or "python3"


def _detect_pkg_config_flags(code_text):
    """C/C++ kaynak kodundaki #include'lara göre pkg-config bayraklarını otomatik toplar."""
    pkgs = []
    if re.search(r'gtk/gtk\.h', code_text):
        if shutil.which("pkg-config"):
            for cand in ("gtk4", "gtk+-3.0"):
                if subprocess.run(["pkg-config", "--exists", cand], capture_output=True).returncode == 0:
                    pkgs.append(cand)
                    break
    if re.search(r'SDL2/SDL\.h', code_text):
        pkgs.append("sdl2")
    elif re.search(r'SDL\.h', code_text):
        pkgs.append("sdl2")
    if re.search(r'raylib\.h', code_text):
        pkgs.append("raylib")
    if re.search(r'GLFW/glfw3\.h', code_text):
        pkgs.append("glfw3")
    if re.search(r'QApplication|QtWidgets', code_text):
        if shutil.which("pkg-config"):
            for cand in ("Qt6Widgets", "Qt5Widgets"):
                if subprocess.run(["pkg-config", "--exists", cand], capture_output=True).returncode == 0:
                    pkgs.append(cand)
                    break
    if re.search(r'SFML/Graphics\.hpp', code_text):
        pkgs.append("sfml-graphics")
    if re.search(r'X11/Xlib\.h', code_text):
        pkgs.append("x11")

    cflags, libs = [], []
    if pkgs and shutil.which("pkg-config"):
        for pkg in pkgs:
            res = subprocess.run(["pkg-config", "--cflags", "--libs", pkg], capture_output=True, text=True)
            if res.returncode == 0 and res.stdout.strip():
                tokens = shlex.split(res.stdout.strip())
                for tok in tokens:
                    if tok.startswith(("-l", "-L", "-Wl")):
                        libs.append(tok)
                    else:
                        cflags.append(tok)
    if re.search(r'raylib\.h', code_text) and "-lraylib" not in libs:
        libs.extend(["-lraylib", "-lGL", "-lm", "-lpthread", "-ldl", "-lrt", "-lX11"])
    if re.search(r'SDL2?/SDL\.h', code_text) and not any("SDL" in x for x in libs):
        libs.append("-lSDL2")
    if re.search(r'X11/Xlib\.h', code_text) and "-lX11" not in libs:
        libs.append("-lX11")
    return cflags, libs


def detect_native_gui_project(project_dir):
    """
    Proje dizinini tarar; Python, Rust veya C/C++ masaüstü GUI uygulamasıysa
    çalıştırma planını dict olarak döndürür, değilse None döndürür.
    """
    if not project_dir or not os.path.isdir(project_dir):
        return None

    # 1. Rust GUI projesi (Cargo.toml — yalnızca bağımlılık bölümlerini tara)
    cargo_toml = os.path.join(project_dir, "Cargo.toml")
    if os.path.isfile(cargo_toml):
        try:
            with open(cargo_toml, "r", encoding="utf-8", errors="replace") as cf:
                cargo_txt = cf.read()
            dep_lines = []
            in_deps = False
            for raw_l in cargo_txt.splitlines():
                s_l = raw_l.split("#", 1)[0].strip()
                if not s_l:
                    continue
                if s_l.startswith("[") and s_l.endswith("]"):
                    sec = s_l[1:-1].strip().lower()
                    in_deps = ("dependencies" in sec)
                    continue
                if in_deps:
                    dep_lines.append(s_l)
            deps_blob = "\n".join(dep_lines)
            if any(re.search(rf'^\s*{re.escape(c)}\s*=', deps_blob, re.MULTILINE) for c in RUST_GUI_CRATES):
                m_name = re.search(r'^\s*name\s*=\s*"([^"]+)"', cargo_txt, re.MULTILINE)
                bin_name = m_name.group(1) if m_name else os.path.basename(os.path.abspath(project_dir))
                return {
                    "kind": "rust_gui",
                    "label": "Rust GUI",
                    "entry": "Cargo.toml",
                    "bin_name": bin_name,
                    "needs_build": True,
                }
        except Exception:
            pass

    # 2. Python GUI projesi
    py_candidates = []
    for preferred in ("main.py", "app.py", "gui.py", "run.py"):
        p = os.path.join(project_dir, preferred)
        if os.path.isfile(p):
            py_candidates.append(p)
    for root, dirs, files in os.walk(project_dir):
        dirs[:] = [d for d in dirs if d not in IGNORED_DIRS]
        for f in sorted(files):
            if f.endswith((".py", ".pyw")):
                fp = os.path.join(root, f)
                if fp not in py_candidates:
                    py_candidates.append(fp)

    has_py_gui = False
    first_gui_py = None
    for py_p in py_candidates[:40]:
        try:
            with open(py_p, "r", encoding="utf-8", errors="replace") as pf:
                txt = pf.read(16000)
            if PYTHON_GUI_RE.search(txt):
                has_py_gui = True
                if first_gui_py is None:
                    first_gui_py = py_p
                break
        except Exception:
            continue

    if not has_py_gui and py_candidates:
        req_txt = os.path.join(project_dir, "requirements.txt")
        if os.path.isfile(req_txt):
            try:
                with open(req_txt, "r", encoding="utf-8", errors="replace") as rf:
                    if PYTHON_GUI_REQ_RE.search(rf.read(8000)):
                        has_py_gui = True
                        first_gui_py = py_candidates[0]
            except Exception:
                pass

    if has_py_gui:
        entry_py = py_candidates[0] if os.path.basename(py_candidates[0]) in ("main.py", "app.py", "gui.py", "run.py") else first_gui_py
        return {
            "kind": "python_gui",
            "label": "Python GUI",
            "entry": os.path.relpath(entry_py, project_dir),
            "entry_abs": entry_py,
            "python_bin": _pick_python_executable(project_dir),
            "needs_build": False,
        }

    # 3. C / C++ GUI projesi (başlık dosyaları da dahil)
    c_files = []
    cpp_files = []
    header_files = []
    for root, dirs, files in os.walk(project_dir):
        dirs[:] = [d for d in dirs if d not in IGNORED_DIRS]
        for f in sorted(files):
            fp = os.path.join(root, f)
            fl = f.lower()
            if fl.endswith(".c"):
                c_files.append(fp)
            elif fl.endswith((".cpp", ".cc", ".cxx")):
                cpp_files.append(fp)
            elif fl.endswith((".h", ".hpp", ".hh", ".hxx")):
                header_files.append(fp)

    all_native_srcs = cpp_files + c_files
    combined_head = ""
    for src in (all_native_srcs[:25] + header_files[:25]):
        try:
            with open(src, "r", encoding="utf-8", errors="replace") as sf:
                combined_head += sf.read(12000) + "\n"
        except Exception:
            continue

    if all_native_srcs and CPP_GUI_RE.search(combined_head):
        is_cpp = bool(cpp_files)
        return {
            "kind": "cpp_gui" if is_cpp else "c_gui",
            "label": "C++ GUI" if is_cpp else "C GUI",
            "entry": os.path.relpath(all_native_srcs[0], project_dir),
            "sources": all_native_srcs,
            "combined_head": combined_head,
            "needs_build": True,
        }

    return None


def build_native_project(project_dir, spec):
    """
    C/C++ veya Rust GUI projesini proje klasörünü kirletmeden kullanıcıya özel önbellekte derler.
    Döndürür: (ok, run_argv, build_output)
    """
    kind = spec.get("kind")
    build_env = clean_subprocess_env(strip_ide_venv=True, project_dir=project_dir)

    if kind == "python_gui":
        py_bin = spec.get("python_bin") or _pick_python_executable(project_dir)
        entry_abs = spec.get("entry_abs") or os.path.join(project_dir, spec.get("entry", "main.py"))
        return True, [py_bin, "-u", entry_abs], ""

    if kind == "rust_gui":
        cargo = shutil.which("cargo")
        if not cargo:
            return False, [], "Hata: 'cargo' derleyicisi sistemde bulunamadı."
        res = subprocess.run(
            [cargo, "build", "--color=never"],
            cwd=project_dir,
            env=build_env,
            capture_output=True,
            text=True,
            timeout=300,
        )
        out = ((res.stdout or "") + "\n" + (res.stderr or "")).strip()
        if res.returncode != 0:
            return False, [], out[-3000:]
        bin_name = spec.get("bin_name", "")
        bin_path = os.path.join(project_dir, "target", "debug", bin_name)
        if not os.path.isfile(bin_path):
            dbg_dir = os.path.join(project_dir, "target", "debug")
            if os.path.isdir(dbg_dir):
                for item in os.listdir(dbg_dir):
                    cand = os.path.join(dbg_dir, item)
                    if os.path.isfile(cand) and os.access(cand, os.X_OK) and "." not in item:
                        bin_path = cand
                        break
        if not os.path.isfile(bin_path):
            return False, [], f"Derleme tamamlandı fakat çalıştırılabilir ikili bulunamadı: {bin_path}"
        return True, [bin_path], out

    if kind in ("c_gui", "cpp_gui"):
        compiler = shutil.which("g++" if kind == "cpp_gui" else "gcc")
        if not compiler:
            return False, [], f"Hata: '{'g++' if kind == 'cpp_gui' else 'gcc'}' derleyicisi bulunamadı."

        proj_hash = hashlib.sha1(os.path.abspath(project_dir).encode("utf-8")).hexdigest()[:12]
        cache_root = os.path.expanduser("~/.cache/linux-ai-builder/native-preview")
        os.makedirs(cache_root, mode=0o700, exist_ok=True)
        try:
            os.chmod(cache_root, 0o700)
        except OSError:
            pass
        out_dir = os.path.join(cache_root, proj_hash)
        os.makedirs(out_dir, mode=0o700, exist_ok=True)
        out_bin = os.path.join(out_dir, "app_preview")

        cflags, libs = _detect_pkg_config_flags(spec.get("combined_head", ""))
        cmd = [compiler]
        if kind == "cpp_gui":
            cmd.append("-std=c++17")
        cmd.extend(cflags)
        cmd.extend(spec.get("sources", []))
        cmd.extend(["-o", out_bin])
        cmd.extend(libs)

        res = subprocess.run(cmd, cwd=project_dir, env=build_env, capture_output=True, text=True, timeout=120)
        out = ((res.stdout or "") + "\n" + (res.stderr or "")).strip()
        if res.returncode != 0:
            return False, [], out[-3000:]
        return True, [out_bin], out

    return False, [], f"Desteklenmeyen native önizleme türü: {kind}"


def build_gui_launch_env(display_str=None, project_dir=None):
    """Hedef masaüstü uygulamasının sanal X11 ekranına temizce bağlanması için ortam değişkenlerini hazırlar."""
    env = clean_subprocess_env(strip_ide_venv=True, project_dir=project_dir)
    env["PYTHONUNBUFFERED"] = "1"

    if display_str:
        env["DISPLAY"] = display_str
        env["QT_QPA_PLATFORM"] = "xcb"
        env["GDK_BACKEND"] = "x11"
        env["SDL_VIDEODRIVER"] = "x11"
        env["WINIT_UNIX_BACKEND"] = "x11"
        env["XDG_SESSION_TYPE"] = "x11"
        env.pop("WAYLAND_DISPLAY", None)
    return env


def terminate_process_group(proc, timeout=1.2):
    """Alt süreci ve tüm alt işlemlerini zombi bırakmadan güvenle kapatır."""
    if not proc:
        return
    try:
        if proc.poll() is None:
            own_pgid = os.getpgrp()
            try:
                pgid = os.getpgid(proc.pid)
                if pgid != own_pgid:
                    os.killpg(pgid, signal.SIGTERM)
                else:
                    proc.terminate()
            except Exception:
                proc.terminate()
            try:
                proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                try:
                    pgid = os.getpgid(proc.pid)
                    if pgid != own_pgid:
                        os.killpg(pgid, signal.SIGKILL)
                    else:
                        proc.kill()
                except Exception:
                    proc.kill()
                try:
                    proc.wait(timeout=0.5)
                except Exception:
                    pass
    except Exception:
        pass
