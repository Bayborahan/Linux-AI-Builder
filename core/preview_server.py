import os
import socket
import threading
import subprocess
import shutil
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from core.embedded_php import find_php_binary
from core.env_utils import clean_subprocess_env

PHP_ROUTER_SCRIPT = """<?php
ini_set('display_errors', 1);
ini_set('display_startup_errors', 1);
error_reporting(E_ALL);

$root = $_SERVER['DOCUMENT_ROOT'] ?? __DIR__;
$uri = parse_url($_SERVER['REQUEST_URI'], PHP_URL_PATH) ?: '/';
$path = realpath($root . $uri);

// Statik dosyaları (css, js, png, svg, font, vb.) doğrudan sun
if ($uri !== '/' && $path && strpos($path, realpath($root)) === 0 && file_exists($path) && !is_dir($path)) {
    return false;
}

// phpBB / benzeri kurulum akışı: config.php boşsa ve install/app.php varsa yükleme ekranına yönlendir
$has_empty_config = !file_exists($root . '/config.php') || filesize($root . '/config.php') === 0;
if (($uri === '/' || $uri === '/index.php') && $has_empty_config) {
    if (file_exists($root . '/install/app.php')) {
        header('Location: /install/app.php');
        exit;
    }
    if (file_exists($root . '/install/index.php')) {
        header('Location: /install/index.php');
        exit;
    }
}

// phpBB / Symfony front-controller alt yolları (/install/app.php/..., /app.php/...)
if (preg_match('#^(/install/app\\.php)(/.*)$#', $uri, $m) && file_exists($root . $m[1])) {
    $_SERVER['SCRIPT_NAME'] = $m[1];
    $_SERVER['SCRIPT_FILENAME'] = $root . $m[1];
    $_SERVER['PATH_INFO'] = $m[2];
    chdir(dirname($root . $m[1]));
    require $root . $m[1];
    exit;
}

if (preg_match('#^(/app\\.php)(/.*)$#', $uri, $m) && file_exists($root . $m[1])) {
    $_SERVER['SCRIPT_NAME'] = $m[1];
    $_SERVER['SCRIPT_FILENAME'] = $root . $m[1];
    $_SERVER['PATH_INFO'] = $m[2];
    chdir($root);
    require $root . $m[1];
    exit;
}

if (file_exists($root . '/index.php') || file_exists($root . '/index.html')) {
    return false;
}

if (file_exists($root . '/public/index.php')) {
    $_SERVER['SCRIPT_FILENAME'] = $root . '/public/index.php';
    chdir($root . '/public');
    require $root . '/public/index.php';
    exit;
}

return false;
"""

DARK_404_TEMPLATE = """<!DOCTYPE html>
<html lang="tr">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>404 - Sayfa Bulunamadı</title>
    <style>
        body {
            background-color: #0c0c0e;
            color: #f1f5f9;
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
            display: flex;
            align-items: center;
            justify-content: center;
            height: 100vh;
            margin: 0;
            text-align: center;
        }
        .box {
            background: #18181b;
            border: 1px solid #27272a;
            border-top: 3px solid #ef4444;
            padding: 40px 30px;
            border-radius: 12px;
            max-width: 440px;
            box-shadow: 0 10px 30px rgba(0,0,0,0.6);
        }
        h1 {
            font-size: 52px;
            margin: 0 0 10px;
            color: #ef4444;
            font-weight: 800;
            letter-spacing: -1px;
        }
        h2 {
            font-size: 17px;
            margin: 0 0 12px;
            color: #e2e8f0;
            font-weight: 600;
        }
        p {
            font-size: 12px;
            color: #94a3b8;
            line-height: 1.6;
            margin: 0 0 24px;
        }
        .btn-home {
            display: inline-flex;
            align-items: center;
            gap: 8px;
            background: #2563eb;
            color: #ffffff !important;
            text-decoration: none;
            padding: 9px 18px;
            border-radius: 6px;
            font-size: 12.5px;
            font-weight: 600;
            transition: all 0.15s ease;
        }
        .btn-home:hover {
            background: #1d4ed8;
            transform: translateY(-1px);
        }
    </style>
</head>
<body>
    <div class="box">
        <h1>404</h1>
        <h2>Hedef Sayfa Bulunamadı</h2>
        <p>Tıkladığınız bağlantı projenizde henüz oluşturulmamış bir dosyaya işaret ediyor veya dosya yolu hatalı.</p>
        <a href="/" class="btn-home">🏠 Proje Anasayfasına Dön</a>
    </div>
</body>
</html>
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

    def send_error(self, code, message=None, explain=None):
        if code == 404:
            self.send_response(404, "Not Found")
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            if getattr(self, "command", "GET") != "HEAD":
                self.wfile.write(DARK_404_TEMPLATE.encode("utf-8"))
            return
        super().send_error(code, message, explain)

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
        self.php_docroot = ""
        self.php_missing = False
        self.last_php_error = ""
        self.dynamic_html = ""
        self.current_mode = "static"
        self.is_running = False

    @staticmethod
    def resolve_php_docroot(project_dir):
        """PHP projesinin gerçek web kök dizinini bulur (örn. kök, public/, phpBB3/, www/)."""
        base = os.path.abspath(project_dir)
        if os.path.isfile(os.path.join(base, "index.php")) or os.path.isfile(os.path.join(base, "install", "app.php")):
            return base
        for sub in ("public", "www", "htdocs", "web", "phpBB3", "forum", "app"):
            cand = os.path.join(base, sub)
            if os.path.isdir(cand) and (
                os.path.isfile(os.path.join(cand, "index.php"))
                or os.path.isfile(os.path.join(cand, "install", "app.php"))
            ):
                return cand
        # Tek bir alt klasör içinde index.php varsa onu kök al
        try:
            subdirs = [
                os.path.join(base, d) for d in sorted(os.listdir(base))
                if os.path.isdir(os.path.join(base, d)) and not d.startswith(".")
            ]
            for sd in subdirs:
                if os.path.isfile(os.path.join(sd, "index.php")) or os.path.isfile(os.path.join(sd, "install", "app.php")):
                    return sd
        except OSError:
            pass
        return base

    def _find_free_port(self):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(('127.0.0.1', 0))
            return s.getsockname()[1]

    def set_dynamic_html(self, html_content):
        self.dynamic_html = html_content

    def start_server(self, project_dir, mode="static"):
        target_dir = os.path.abspath(project_dir)

        if self.is_running and self.current_mode == mode:
            if self.project_dir == target_dir:
                return f"http://127.0.0.1:{self.port}"
            # Statik HTTP modunda soketi kapatıp açmadan hedef dizini anında değiştir (sıfır kesinti / yarış koşulu yok)
            if mode == "static" and self.httpd is not None:
                self.project_dir = target_dir
                return f"http://127.0.0.1:{self.port}"

        self.stop_server()
        self.project_dir = target_dir
        self.current_mode = mode
        self.php_missing = False
        self.last_php_error = ""

        if mode == "php":
            php_bin = find_php_binary(prefer_embedded=True)
            if php_bin:
                doc_root = self.resolve_php_docroot(self.project_dir)
                self.php_docroot = doc_root
                router_path = os.path.join(doc_root, ".ide_php_router.php")
                try:
                    with open(router_path, "w", encoding="utf-8") as rf:
                        rf.write(PHP_ROUTER_SCRIPT)

                    self.port = self._find_free_port()
                    self.php_process = subprocess.Popen(
                        [php_bin, "-S", f"127.0.0.1:{self.port}", "-t", doc_root, router_path],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        env=clean_subprocess_env(),
                    )
                    # PHP dahili sunucusu portu bağlayana kadar kısa süre bekle
                    ready = False
                    deadline = time.time() + 2.5
                    while time.time() < deadline:
                        if self.php_process.poll() is not None:
                            break
                        try:
                            with socket.create_connection(("127.0.0.1", self.port), timeout=0.15):
                                ready = True
                                break
                        except OSError:
                            time.sleep(0.05)

                    if ready and self.php_process.poll() is None:
                        self.is_running = True
                        return f"http://127.0.0.1:{self.port}"
                    self.last_php_error = "PHP built-in server exited unexpectedly."
                    self.stop_server()
                except Exception as e:
                    self.last_php_error = str(e)
                    print("PHP başlatılamadı:", e)
                    self.stop_server()
            else:
                self.php_missing = True
                self.last_php_error = "php binary not found in PATH"
                print("⚠️ Sistemde 'php' bulunamadı.")
            # PHP başlatılamazsa statik moda temiz geçiş
            self.current_mode = "static"

        server_instance = self

        class BoundHandler(CORSRequestHandler):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, directory=server_instance.project_dir, **kwargs)

            def do_GET(self):
                clean_path = self.path.split("?", 1)[0]
                if clean_path == "/__preview__.html":
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.end_headers()
                    self.wfile.write(server_instance.dynamic_html.encode("utf-8"))
                else:
                    super().do_GET()

        try:
            self.httpd = ThreadingHTTPServer(('127.0.0.1', self.port), BoundHandler)
        except OSError:
            self.port = self._find_free_port()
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
                if self.php_process.poll() is None:
                    self.php_process.terminate()
                    try:
                        self.php_process.wait(timeout=1.0)
                    except subprocess.TimeoutExpired:
                        self.php_process.kill()
                        try:
                            self.php_process.wait(timeout=0.5)
                        except Exception:
                            pass
            except Exception:
                pass
            self.php_process = None

        for base_d in (self.php_docroot, self.project_dir):
            if base_d:
                router_path = os.path.join(base_d, ".ide_php_router.php")
                if os.path.exists(router_path):
                    try:
                        os.remove(router_path)
                    except Exception:
                        pass
        self.php_docroot = ""

        self.is_running = False

preview_server = LivePreviewServer()
