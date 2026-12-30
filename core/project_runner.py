import os
import shlex
import shutil

class ProjectRunner:
    @staticmethod
    def detect_run_action(project_dir):
        """
        Dizin içeriğine göre çalıştırma tipini belirler:
        Döndürür: ("terminal" | "preview", komut veya mesaj)
        """
        if not project_dir or not os.path.exists(project_dir):
            return "terminal", "echo '⚠️ Açık bir proje klasörü bulunamadı.'"

        files = sorted(os.listdir(project_dir))

        # 1. Arduino / ESP32 / PlatformIO Projeleri (platformio.ini veya .ino)
        if "platformio.ini" in files:
            if shutil.which("pio"):
                return "terminal", "pio run"
            return "terminal", "echo '⚠️ PlatformIO (pio) kurulu değil. Kurmak için: pip install platformio'"

        ino_files = [f for f in files if f.endswith(".ino")]
        if ino_files:
            sketch = ino_files[0]
            if shutil.which("arduino-cli"):
                return "terminal", f"arduino-cli compile --fqbn arduino:avr:uno {shlex.quote(project_dir)}"
            elif shutil.which("pio"):
                return "terminal", "pio run"
            return "terminal", f"echo '🔌 Arduino Sketch sentaks denetimi yapılıyor...' && g++ -x c++ -fsyntax-only {shlex.quote(sketch)}"

        # 2. Rust Projesi (Cargo.toml)
        if "Cargo.toml" in files:
            return "terminal", "cargo run"

        # 3. Go Projesi (go.mod veya main.go)
        if "go.mod" in files or "main.go" in files:
            return "terminal", "go run ."

        # 4. C / C++ Projesi (Makefile veya main.c / main.cpp)
        if "Makefile" in files:
            return "terminal", "make"
        if "main.cpp" in files:
            return "terminal", "g++ main.cpp -o app && ./app"
        if "main.c" in files:
            return "terminal", "gcc main.c -o app && ./app"

        # 5. Python Projesi (main.py, app.py — varsa projenin kendi venv'ini kullan)
        py_cmd = "python3"
        for rel_py in ("venv/bin/python", ".venv/bin/python", "env/bin/python"):
            cand_py = os.path.join(project_dir, rel_py)
            if os.path.isfile(cand_py) and os.access(cand_py, os.X_OK):
                py_cmd = f"./{rel_py}"
                break

        if "main.py" in files:
            return "terminal", f"{py_cmd} main.py"
        if "app.py" in files:
            return "terminal", f"{py_cmd} app.py"

        # 6. Node / npm Projesi (package.json)
        if "package.json" in files:
            return "preview", "__RELOAD_PREVIEW__"

        # 7. Web Projeleri (HTML / PHP / React)
        if any(f.endswith((".html", ".php", ".tsx", ".jsx")) for f in files):
            return "preview", "__RELOAD_PREVIEW__"

        # 8. Python / Ruby / Shell genel fallback
        py_files = [f for f in files if f.endswith(".py")]
        if py_files:
            return "terminal", f"{py_cmd} {shlex.quote(py_files[0])}"

        rb_files = [f for f in files if f.endswith(".rb")]
        if rb_files:
            return "terminal", f"ruby {shlex.quote(rb_files[0])}"

        sh_files = [f for f in files if f.endswith(".sh")]
        if sh_files:
            return "terminal", f"bash {shlex.quote(sh_files[0])}"

        return "terminal", "echo '⚡ Proje çalıştırıldı: ' && ls -la"
