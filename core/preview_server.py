import os
import socket
import threading
import subprocess
import shutil
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

# =========================================================================
# EVRENSEL VE GÜVENLİ PHP ROUTER (phpBB, Laravel, WordPress & Düz Scriptler)
# =========================================================================
PHP_ROUTER_SCRIPT = """<?php
// Hataları ekrana bas (HTTP 500 yerine neyin eksik olduğunu gösterir)
ini_set('display_errors', 1);
ini_set('display_startup_errors', 1);
error_reporting(E_ALL);

$root = $_SERVER['DOCUMENT_ROOT'] ?? __DIR__;
$uri = parse_url($_SERVER['REQUEST_URI'], PHP_URL_PATH);
$path = realpath($root . $uri);

// 1. Fiziksel dosya varsa (CSS, JS, resimler veya doğrudan çağrılan .php) yerel sunucuya bırak
if ($uri !== '/' && $path && file_exists($path) && !is_dir($path)) {
    return false;
}

// 2. Kök dizin veya klasör açılıyorsa; index.php veya index.html varsa PHP'nin doğal motoruna bırak
if (file_exists($root . '/index.php') || file_exists($root . '/index.html')) {
    return false;
}

// 3. phpBB3 Kurulum Kalkanı (index.php yoksa veya doğrudan install hedefleniyorsa)
if (file_exists($root . '/install/app.php')) {
    header('Location: /install/app.php');
    exit;
}

// 4. Modern Frameworkler (Laravel / Symfony public/index.php)
if (file_exists($root . '/public/index.php')) {
    $_SERVER['SCRIPT_FILENAME'] = $root . '/public/index.php';
    require $root . '/public/index.php';
    exit;
}

return false;
"""

class CORSRequestHandler(SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "*")
        self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
        super().end_headers()

    def do_OPTIONS(self):
        self.send_response(200)
        self.end_headers()

    def log_message(self, format, *args):
        pass

class LivePreviewServer:
    _instance = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super(LivePreviewServer, cls).__new__(cls)
            cls._instance._init()
        return cls._instance

    def _init(self):
        self.httpd = None
        self.php_process = None
        self.port = self._find_free_port()
        self.project_dir = os.path.abspath(".")
        self.dynamic_html = ""
        self.current_mode = "static"
        self.is_running = False

    def _find_free_port(self):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(('127.0.0.1', 0))
            return s.getsockname()[1]

    def set_dynamic_html(self, html_content):
        self.dynamic_html = html_content

    def start_server(self, project_dir, mode="static"):
        target_dir = os.path.abspath(project_dir)

        if self.is_running and self.project_dir == target_dir and self.current_mode == mode:
            return f"http://127.0.0.1:{self.port}"

        self.stop_server()
        self.project_dir = target_dir
        self.current_mode = mode

        # =====================================================================
        # PHP MODU
        # =====================================================================
        if mode == "php":
            if shutil.which("php"):
                try:
                    router_path = os.path.join(self.project_dir, ".ide_php_router.php")
                    with open(router_path, "w", encoding="utf-8") as rf:
                        rf.write(PHP_ROUTER_SCRIPT)

                    # Hataları gizlemeden terminale aktar
                    self.php_process = subprocess.Popen(
                        ["php", "-S", f"127.0.0.1:{self.port}", "-t", self.project_dir, router_path]
                    )
                    self.is_running = True
                    print(f"🐘 [PHP Sunucusu Aktif] http://127.0.0.1:{self.port} (Dizin: {self.project_dir})")
                    return f"http://127.0.0.1:{self.port}"
                except Exception as e:
                    print("PHP başlatılamadı:", e)
            else:
                print("⚠️ Sistemde 'php' bulunamadı.")

        # =====================================================================
        # STATİK / REACT MODU
        # =====================================================================
        server_instance = self

        class BoundHandler(CORSRequestHandler):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, directory=server_instance.project_dir, **kwargs)

            def do_GET(self):
                if self.path == "/__preview__.html":
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.end_headers()
                    self.wfile.write(server_instance.dynamic_html.encode("utf-8"))
                else:
                    super().do_GET()

        self.httpd = ThreadingHTTPServer(('127.0.0.1', self.port), BoundHandler)
        t = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        t.start()
        self.is_running = True
        return f"http://127.0.0.1:{self.port}"

    def stop_server(self):
        if self.httpd:
            try:
                self.httpd.shutdown()
                self.httpd.server_close()
            except Exception:
                pass
            self.httpd = None

        if self.php_process:
            try:
                self.php_process.terminate()
                self.php_process.wait(timeout=1)
            except Exception:
                pass
            self.php_process = None

        router_path = os.path.join(self.project_dir, ".ide_php_router.php")
        if os.path.exists(router_path):
            try:
                os.remove(router_path)
            except Exception:
                pass

        self.is_running = False

preview_server = LivePreviewServer()
