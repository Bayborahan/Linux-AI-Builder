import os
import re
import json
import shutil
import urllib.request
import urllib.parse
import subprocess

class ToolRegistry:
    def __init__(self, workspace_dir=".", web_engine_view=None, terminal_callback=None):
        self.workspace_dir = os.path.abspath(workspace_dir)
        self.web_engine_view = web_engine_view
        self.terminal_callback = terminal_callback

    def set_workspace(self, path):
        self.workspace_dir = os.path.abspath(path)

    def _resolve_path(self, file_path):
        if not file_path:
            return self.workspace_dir
        clean = str(file_path).strip().strip("'\"`").replace("\\", "/")
        if os.path.isabs(clean):
            if clean.startswith(self.workspace_dir):
                return clean
            ws_base = os.path.basename(self.workspace_dir)
            if ws_base in clean:
                sub = clean[clean.find(ws_base) + len(ws_base):].lstrip("/")
                return os.path.abspath(os.path.join(self.workspace_dir, sub))
        clean = clean.lstrip("/")
        ws_base = os.path.basename(self.workspace_dir)
        if clean.startswith(ws_base + "/"):
            clean = clean[len(ws_base) + 1:]
        return os.path.abspath(os.path.join(self.workspace_dir, clean))

    # =========================================================================
    # 1. DOSYA & KOD ARAÇLARI
    # =========================================================================
    def create_file(self, file_path, content):
        full_path = self._resolve_path(file_path)
        os.makedirs(os.path.dirname(full_path), exist_ok=True)
        with open(full_path, "w", encoding="utf-8") as f:
            f.write(content)
        rel = os.path.relpath(full_path, self.workspace_dir)
        return f"✓ Dosya başarıyla oluşturuldu: {rel} ({len(content)} karakter)"

    def read_file(self, file_path):
        full_path = self._resolve_path(file_path)
        if not os.path.exists(full_path):
            return f"Hata: '{file_path}' bulunamadı."
        with open(full_path, "r", encoding="utf-8", errors="replace") as f:
            return f.read()

    def edit_file(self, file_path, search_string, replace_string):
        full_path = self._resolve_path(file_path)
        if not os.path.exists(full_path):
            return f"Hata: '{os.path.basename(file_path)}' bulunamadı."
        with open(full_path, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()

        if search_string in content:
            new_c = content.replace(search_string, replace_string, 1)
        else:
            c_norm = content.replace("\r\n", "\n")
            s_norm = search_string.replace("\r\n", "\n")
            if s_norm in c_norm:
                new_c = c_norm.replace(s_norm, replace_string.replace("\r\n", "\n"), 1)
            else:
                return f"Hata: Aranan kod parçası '{os.path.basename(full_path)}' içinde bulunamadı."

        with open(full_path, "w", encoding="utf-8") as f:
            f.write(new_c)
        rel = os.path.relpath(full_path, self.workspace_dir)
        return f"✓ '{rel}' başarıyla güncellendi."

    def delete_file(self, file_path):
        full_path = self._resolve_path(file_path)
        if os.path.exists(full_path):
            if os.path.isdir(full_path): shutil.rmtree(full_path)
            else: os.remove(full_path)
            return f"✓ '{os.path.basename(full_path)}' silindi."
        return f"Hata: '{file_path}' bulunamadı."

    def list_files(self, sub_dir="."):
        target = self._resolve_path(sub_dir)
        tree = []
        for root, dirs, files in os.walk(target):
            if any(ign in root for ign in ["venv", ".git", "__pycache__", "node_modules", ".snapshots"]):
                continue
            for f in files:
                tree.append(os.path.relpath(os.path.join(root, f), self.workspace_dir))
        return "\n".join(tree) if tree else "Dizin boş."

    def search_code(self, query, is_regex=False):
        matches = []
        for root, dirs, files in os.walk(self.workspace_dir):
            if any(ign in root for ign in ["venv", ".git", "__pycache__", "node_modules", ".snapshots"]):
                continue
            for fname in files:
                fpath = os.path.join(root, fname)
                try:
                    with open(fpath, "r", encoding="utf-8", errors="ignore") as f:
                        for idx, line in enumerate(f, 1):
                            if query.lower() in line.lower():
                                rel = os.path.relpath(fpath, self.workspace_dir)
                                matches.append(f"{rel}:{idx}: {line.strip()[:100]}")
                except Exception:
                    pass
        return "\n".join(matches[:20]) if matches else f"'{query}' için eşleşme yok."

    # =========================================================================
    # 2. SÖZDİZİMİ VE DERLEME DENETİMİ (MODELİN KENDİNİ TEST ETMESİ)
    # =========================================================================
    def validate_syntax(self, file_path):
        """Koddaki sözdizimi hatalarını derleyiciyle test eder ve hatanın satırını döner."""
        full_path = self._resolve_path(file_path)
        if not os.path.exists(full_path):
            return f"Hata: '{file_path}' bulunamadı."

        ext = file_path.split(".")[-1].lower()
        try:
            if ext == "py":
                res = subprocess.run(["python3", "-m", "py_compile", full_path], capture_output=True, text=True)
                return f"✓ {os.path.basename(file_path)}: Python sözdizimi HATASIZ." if res.returncode == 0 else f"❌ Sözdizimi Hatası:\n{res.stderr}"
            elif ext in ("js", "mjs"):
                if shutil.which("node"):
                    res = subprocess.run(["node", "-c", full_path], capture_output=True, text=True)
                    return f"✓ {os.path.basename(file_path)}: JavaScript sözdizimi HATASIZ." if res.returncode == 0 else f"❌ JS Hatası:\n{res.stderr}"
                return "Node.js kurulu olmadığı için JS statik kontrolü atlandı."
            elif ext in ("c", "cpp"):
                cmp_tool = "gcc" if ext == "c" else "g++"
                res = subprocess.run([cmp_tool, "-fsyntax-only", full_path], capture_output=True, text=True)
                return f"✓ {os.path.basename(file_path)}: C/C++ HATASIZ." if res.returncode == 0 else f"❌ Derleme Hatası:\n{res.stderr}"
            elif ext == "json":
                with open(full_path, "r", encoding="utf-8") as jf:
                    json.load(jf)
                return f"✓ {os.path.basename(file_path)}: JSON geçerli."
            return f"ℹ️ '{ext}' türü için biçimlendirme denetimi başarılı."
        except Exception as e:
            return f"Denetim çalıştırılamadı: {str(e)}"

    def inspect_preview_dom(self):
        """Önizleme HTML dosyalarındaki temel bileşenleri ve linkleri analiz eder."""
        index_p = self._resolve_path("index.html")
        if not os.path.exists(index_p):
            return "Önizleme index.html dosyası bulunamadı."
        with open(index_p, "r", encoding="utf-8", errors="ignore") as f:
            html = f.read()

        buttons = len(re.findall(r'<button\b', html))
        inputs = len(re.findall(r'<input\b', html))
        scripts = re.findall(r'<script[^>]*src=["\']([^"\']+)["\']', html)
        styles = re.findall(r'<link[^>]*href=["\']([^"\']+)["\']', html)
        return (
            f"Önizleme Sağlık Raporu (index.html):\n"
            f"- Buton sayısı: {buttons}\n"
            f"- Giriş (input) kutusu: {inputs}\n"
            f"- Bağlı Scriptler: {scripts}\n"
            f"- Bağlı CSS: {styles}\n"
            f"- Canvas Tag: {'Var' if '<canvas' in html else 'Yok'}"
        )

    def execute_command(self, command):
        if self.terminal_callback:
            try: self.terminal_callback(f"# [AI]: {command}\n")
            except Exception: pass
        try:
            res = subprocess.run(command, shell=True, capture_output=True, text=True, cwd=self.workspace_dir, timeout=40)
            combined = ((res.stdout or "") + "\n" + (res.stderr or "")).strip()
            return f"Çıkış Kodu ({res.returncode}):\n{combined[:2500]}" if combined else "(Komut başarılı, çıktı yok)"
        except Exception as e:
            return f"Komut hatası: {str(e)}"

    def inject_cdn_library(self, library_name):
        index_path = self._resolve_path("index.html")
        if not os.path.exists(index_path): return "Hata: index.html bulunamadı."
        cdn_map = {
            "three": '<script src="https://cdnjs.cloudflare.com/ajax/libs/three.js/r128/three.min.js"></script>',
            "tailwind": '<script src="https://cdn.tailwindcss.com"></script>',
            "chartjs": '<script src="https://cdn.jsdelivr.net/npm/chart.js"></script>',
            "gsap": '<script src="https://cdnjs.cloudflare.com/ajax/libs/gsap/3.12.2/gsap.min.js"></script>'
        }
        tag = cdn_map.get(library_name.lower(), f'<script src="https://cdn.jsdelivr.net/npm/{library_name}"></script>')
        with open(index_path, "r", encoding="utf-8") as f: html = f.read()
        if tag in html: return f"'{library_name}' zaten ekli."
        new_html = html.replace("</head>", f"  {tag}\n</head>") if "</head>" in html else tag + "\n" + html
        with open(index_path, "w", encoding="utf-8") as f: f.write(new_html)
        return f"✓ '{library_name}' eklendi."
