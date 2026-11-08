import os

class ProjectRunner:
    @staticmethod
    def detect_run_action(project_dir):
        """
        Dizin içeriğine göre çalıştırma tipini belirler:
        Döndürür: ("terminal" | "preview", komut veya mesaj)
        """
        if not project_dir or not os.path.exists(project_dir):
            return "terminal", "echo '⚠️ Açık bir proje klasörü bulunamadı.'"

        files = os.listdir(project_dir)

        # 1. Rust Projesi (Cargo.toml)
        if "Cargo.toml" in files:
            return "terminal", "cargo run"

        # 2. C / C++ Projesi (Makefile veya main.c / main.cpp)
        if "Makefile" in files:
            return "terminal", "make && ./app"
        if "main.cpp" in files:
            return "terminal", "g++ main.cpp -o app && ./app"
        if "main.c" in files:
            return "terminal", "gcc main.c -o app && ./app"

        # 3. Python Projesi (main.py, app.py)
        if "main.py" in files:
            return "terminal", "python3 main.py"
        if "app.py" in files:
            return "terminal", "python3 app.py"

        # 4. Node / npm Projesi (package.json)
        if "package.json" in files:
            return "preview", "__RELOAD_PREVIEW__"

        # 5. Web Projeleri (HTML / PHP / React)
        if any(f.endswith((".html", ".php", ".tsx", ".jsx")) for f in files):
            return "preview", "__RELOAD_PREVIEW__"

        # Python genel fallback
        py_files = [f for f in files if f.endswith(".py")]
        if py_files:
            return "terminal", f"python3 {py_files[0]}"

        return "terminal", "echo '⚡ Proje çalıştırıldı: ' && ls -la"
