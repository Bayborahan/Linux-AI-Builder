import os
import json
import re

DEEP_TELEMETRY_INJECTOR = """
<script>
(function() {
    // 1. Standart JS Çalışma Zamanı Hataları & Asenkron Çökmeler
    window.onerror = function(msg, url, line, col, err) {
        var cleanUrl = url ? url.split('/').pop() : 'inline';
        console.error("[JS_RUNTIME] " + msg + " (" + cleanUrl + ":" + line + ")");
        return false;
    };
    window.onunhandledrejection = function(e) {
        var reason = e.reason ? (e.reason.stack || e.reason.message || e.reason) : e;
        console.error("[ASYNC_REJECT] " + reason);
    };

    // 2. 404 Kaynak Avcısı (Bozuk resimler, scriptler, css ve fontlar)
    window.addEventListener('error', function(e) {
        var t = e.target;
        if (t && (t.tagName === 'IMG' || t.tagName === 'SCRIPT' || t.tagName === 'LINK' || t.tagName === 'VIDEO' || t.tagName === 'AUDIO')) {
            var src = t.src || t.href;
            if (src && !src.startsWith('data:')) {
                console.error("[RESOURCE_404] Kaynak yüklenemedi / bulunamadı (" + t.tagName + "): " + src);
            }
        }
    }, true);

    // 3. Ağ & API İstek Tuzağı (Fetch ve XHR Interceptor)
    var origFetch = window.fetch;
    if (origFetch) {
        window.fetch = function() {
            var reqUrl = arguments[0];
            return origFetch.apply(this, arguments).then(function(res) {
                if (!res.ok) {
                    console.warn("[NETWORK_ERROR] Fetch HTTP " + res.status + " (" + res.statusText + "): " + (res.url || reqUrl));
                }
                return res;
            }).catch(function(err) {
                console.error("[NETWORK_ERROR] Ağ isteği başarısız: " + (err.message || err));
                throw err;
            });
        };
    }

    // 4. Kullanıcı Deneyimi & UI Anomalileri Denetimi (Layout & DOM Audit)
    function auditUIAnomalies() {
        try {
            // a) İstenmeyen Yatay Taşma (Sayfa genişliğini bozan CSS hataları)
            var docW = document.documentElement.scrollWidth;
            var winW = window.innerWidth;
            if (docW > winW + 8) {
                console.warn("[UI_OVERFLOW] İstenmeyen yatay kaydırma çubuğu oluştu (" + docW + "px > " + winW + "px). Arayüz elemanlarından biri ekrandan taşıyor.");
            }

            // b) Boş / Erişilemeyen Butonlar
            var buttons = document.querySelectorAll('button, a.btn');
            buttons.forEach(function(b) {
                if (!b.innerText.trim() && !b.querySelector('svg, img, i') && !b.getAttribute('aria-label') && !b.title) {
                    console.warn("[UI_ANOMALY] İçi boş veya metinsiz buton: " + (b.outerHTML.substring(0, 100)));
                }
            });

            // c) src özniteliği boş kalmış <img> etiketleri
            var imgs = document.querySelectorAll('img');
            imgs.forEach(function(img) {
                var s = img.getAttribute('src');
                if (s === '' || s === '#') {
                    console.warn("[UI_ANOMALY] Görsel 'src' özniteliği boş bırakılmış: " + (img.outerHTML.substring(0, 100)));
                }
            });
        } catch(e) {}
    }

    window.addEventListener('load', function() {
        setTimeout(auditUIAnomalies, 500);
    });

    var mutationTimer = null;
    var observer = new MutationObserver(function() {
        if (mutationTimer) clearTimeout(mutationTimer);
        mutationTimer = setTimeout(auditUIAnomalies, 800);
    });
    document.addEventListener('DOMContentLoaded', function() {
        if (document.body) {
            observer.observe(document.body, { childList: true, subtree: true });
        }
    });
})();
</script>
"""

class PreviewBundler:
    _IGNORED_DIRS = {"venv", ".venv", ".git", "node_modules", "__pycache__", "dist", "build", ".snapshots", "target"}

    @staticmethod
    def _read_source_text(full_path):
        """
        Kaynak dosyayı BOM-farkında (UTF-8 / UTF-16) okur.
        Döndürür: (text, is_binary)
        Gerçek ikili / bozuk / şifreli dosyaları tespit edip Babel'e ham çöp gitmesini önler.
        """
        with open(full_path, "rb") as bf:
            raw = bf.read()
        if not raw:
            return "", False

        # UTF-16 BOM kontrolü
        if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
            try:
                return raw.decode("utf-16"), False
            except UnicodeDecodeError:
                return None, True

        # UTF-8 / UTF-8-SIG kontrolü: ham null baytı varsa ikili dosyadır
        if b"\x00" in raw:
            return None, True

        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("utf-8", errors="replace")
            sample = text[:2048]
            bad = sum(1 for ch in sample if ch == "\ufffd" or (ord(ch) < 32 and ch not in "\t\n\r"))
            if sample and (bad / len(sample)) > 0.12:
                return None, True
            return text, False

        sample = text[:2048]
        ctrl = sum(1 for ch in sample if ord(ch) < 32 and ch not in "\t\n\r")
        if sample and (ctrl / len(sample)) > 0.08:
            return None, True
        return text, False

    @staticmethod
    def _parse_index_html_hints(project_dir):
        """index.html içinden giriş script yolunu (<script type='module' src=...>), root id'sini ve dış font/link etiketlerini çıkarır."""
        hints = {"entry": "", "root_id": "root", "head_links": []}
        index_path = os.path.join(project_dir, "index.html")
        if not os.path.isfile(index_path):
            return hints
        try:
            html, is_bin = PreviewBundler._read_source_text(index_path)
            if is_bin or not html:
                return hints

            m_entry = re.search(
                r'<script[^>]*type=["\']module["\'][^>]*src=["\']([^"\']+)["\']',
                html,
                re.IGNORECASE,
            ) or re.search(
                r'<script[^>]*src=["\']([^"\']+\.(?:tsx?|jsx?))["\']',
                html,
                re.IGNORECASE,
            )
            if m_entry:
                src = m_entry.group(1).strip()
                if not src.startswith(("http://", "https://")):
                    src = re.sub(r'^(\./|/)+', '', src)
                    hints["entry"] = re.sub(r'\.(?:tsx?|jsx?)$', '', src)

            m_root = re.search(r'<div[^>]+id=["\'](root|app|mount)["\']', html, re.IGNORECASE)
            if m_root:
                hints["root_id"] = m_root.group(1)

            for lnk in re.findall(r'<link[^>]+href=["\']https?://[^"\']+["\'][^>]*>', html, re.IGNORECASE):
                hints["head_links"].append(lnk)
        except Exception:
            pass
        return hints

    @staticmethod
    def _strip_js_comments(text):
        """String literal'lar içindeki `https://` gibi ifadeleri bozmadan // ve /* */ yorumlarını temizler."""
        out = []
        i = 0
        n = len(text)
        while i < n:
            ch = text[i]
            nxt = text[i + 1] if i + 1 < n else ""
            if ch in ('"', "'", "`"):
                quote = ch
                out.append(ch)
                i += 1
                while i < n:
                    c2 = text[i]
                    out.append(c2)
                    if c2 == "\\" and i + 1 < n:
                        i += 1
                        out.append(text[i])
                    elif c2 == quote:
                        i += 1
                        break
                    i += 1
                continue
            if ch == "/" and nxt == "/":
                i += 2
                while i < n and text[i] != "\n":
                    i += 1
                continue
            if ch == "/" and nxt == "*":
                i += 2
                while i < n:
                    if text[i] == "*" and i + 1 < n and text[i + 1] == "/":
                        i += 2
                        break
                    if text[i] == "\n":
                        out.append("\n")
                    i += 1
                continue
            out.append(ch)
            i += 1
        return "".join(out)

    @staticmethod
    def _detect_path_aliases(project_dir):
        """tsconfig.json içindeki path alias'larını (örn. '@/*' -> './src/*' veya './*') okur."""
        aliases = {}
        tsconfig_path = os.path.join(project_dir, "tsconfig.json")
        if os.path.isfile(tsconfig_path):
            try:
                txt, is_bin = PreviewBundler._read_source_text(tsconfig_path)
                if not is_bin and txt:
                    # JSONC yorumlarını (string içindeki https:// URL'lerini bozmadan) ve trailing comma'ları temizle
                    clean = PreviewBundler._strip_js_comments(txt)
                    clean = re.sub(r',\s*([}\]])', r'\1', clean)
                    cfg = json.loads(clean)
                    paths = (cfg.get("compilerOptions") or {}).get("paths") or {}
                    for alias_pat, targets in paths.items():
                        if isinstance(targets, list) and targets:
                            prefix = alias_pat.rstrip("*")
                            target = str(targets[0]).rstrip("*").lstrip("./")
                            if prefix:
                                aliases[prefix] = target
            except Exception:
                pass
        if "@/" not in aliases:
            aliases["@/"] = "src/" if os.path.isdir(os.path.join(project_dir, "src")) else ""
        return aliases

    @staticmethod
    def find_vanilla_entry_html(project_dir):
        """Vanilla web projesindeki gerçek HTML giriş dosyasının göreli yolunu döndürür (örn. 'index.html' veya 'public/index.html')."""
        if not project_dir or not os.path.isdir(project_dir):
            return "index.html"
        for preferred in ("index.html", "index.htm", "public/index.html", "src/index.html"):
            cand = os.path.join(project_dir, preferred)
            if os.path.isfile(cand):
                return preferred
        for root, dirs, f_names in os.walk(project_dir):
            dirs[:] = sorted(d for d in dirs if d not in PreviewBundler._IGNORED_DIRS)
            for f in sorted(f_names):
                if f.lower().endswith((".html", ".htm")):
                    return os.path.relpath(os.path.join(root, f), project_dir).replace("\\", "/")
        return "index.html"

    @staticmethod
    def detect_project_type(project_dir):
        if not os.path.exists(project_dir):
            return "empty"

        files = []
        js_ts_paths = []
        for root, dirs, f_names in os.walk(project_dir):
            dirs[:] = [d for d in dirs if d not in PreviewBundler._IGNORED_DIRS]
            for f in f_names:
                fl = f.lower()
                files.append(fl)
                if fl.endswith((".js", ".ts")) and not fl.endswith(".d.ts"):
                    js_ts_paths.append(os.path.join(root, f))

        if any(f.endswith(".php") for f in files):
            return "php"

        if any(f.endswith((".tsx", ".jsx")) for f in files):
            return "react"

        # Kök index.html kendi importmap'ine sahipse veya saf HTML+JS (TS/JSX yok) ise Three.js içerse dahi vanilla olarak bırak
        root_index = os.path.join(project_dir, "index.html")
        has_root_importmap = False
        if os.path.isfile(root_index):
            try:
                idx_txt, idx_bin = PreviewBundler._read_source_text(root_index)
                if not idx_bin and idx_txt and 'type="importmap"' in idx_txt.lower().replace("'", '"'):
                    has_root_importmap = True
            except Exception:
                pass

        for full_p in js_ts_paths:
            try:
                c, is_bin = PreviewBundler._read_source_text(full_p)
                if not is_bin and c:
                    head = c[:1500]
                    if "from 'react'" in head or 'from "react"' in head:
                        return "react"
                    if not has_root_importmap and ("from 'three'" in head or 'from "three"' in head):
                        return "react"
            except Exception:
                pass

        if "index.html" in files or any(f.endswith(".html") for f in files):
            return "vanilla"

        return "generic"

    _CLASS_ATTR_RE = re.compile(r'class\s*=\s*["\']([^"\']+)["\']', re.IGNORECASE)
    _TAILWIND_TOKEN_RE = re.compile(
        r'^(?:'
        r'(?:sm|md|lg|xl|2xl|hover|focus|active|dark):[a-z0-9\[\]/_:-]+'
        r'|(?:bg|text|border|ring|from|via|to)-(?:slate|gray|zinc|neutral|stone|red|orange|amber|yellow|lime|green|emerald|teal|cyan|sky|blue|indigo|violet|purple|fuchsia|pink|rose|white|black)(?:-\d{2,3})?(?:/\d+)?'
        r'|(?:grid-cols-\d+|space-[xy]-\d+|gap-\d+|p[xytrbl]?-\d+|m[xytrbl]?-\d+|w-(?:\d+|full|screen)|h-(?:\d+|full|screen)|rounded-(?:sm|md|lg|xl|2xl|full)|shadow-(?:sm|md|lg|xl|2xl)|text-(?:xs|sm|base|lg|xl|2xl|3xl|4xl)|font-(?:medium|semibold|bold|extrabold)|items-center|justify-(?:between|center|around))'
        r')$',
        re.IGNORECASE,
    )

    @classmethod
    def _uses_tailwind_utilities(cls, html_content):
        if "cdn.tailwindcss.com" in html_content or "@tailwindcss" in html_content:
            return False
        tw_hits = 0
        for class_val in cls._CLASS_ATTR_RE.findall(html_content):
            for tok in class_val.split():
                if cls._TAILWIND_TOKEN_RE.match(tok):
                    tw_hits += 1
                    if tw_hits >= 2:
                        return True
        return False

    @staticmethod
    def bundle_workspace(project_dir):
        proj_type = PreviewBundler.detect_project_type(project_dir)

        if proj_type == "php":
            return "__PHP_MODE__"

        if proj_type == "vanilla":
            entry_rel = PreviewBundler.find_vanilla_entry_html(project_dir)
            index_path = os.path.join(project_dir, entry_rel)
            if os.path.exists(index_path):
                try:
                    with open(index_path, "r", encoding="utf-8", errors="replace") as f:
                        html_content = f.read()

                    if PreviewBundler._uses_tailwind_utilities(html_content):
                        tailwind_tag = '<script src="https://cdn.tailwindcss.com"></script>\n'
                    else:
                        tailwind_tag = ""

                    if "</head>" in html_content:
                        return html_content.replace("</head>", f"{tailwind_tag}{DEEP_TELEMETRY_INJECTOR}</head>")
                    return f"{tailwind_tag}{DEEP_TELEMETRY_INJECTOR}\n{html_content}"
                except Exception as e:
                    return f"<h3>{entry_rel} okunamadı: {str(e)}</h3>"

        code_files = []
        json_files = []
        binary_code_files = []
        combined_css = ""

        html_hints = PreviewBundler._parse_index_html_hints(project_dir)
        path_aliases = PreviewBundler._detect_path_aliases(project_dir)

        for root, dirs, files in os.walk(project_dir):
            dirs[:] = [d for d in dirs if d not in PreviewBundler._IGNORED_DIRS]
            for f in sorted(files):
                full_p = os.path.join(root, f)
                rel_p = os.path.relpath(full_p, project_dir).replace("\\", "/")
                f_low = f.lower()

                if (
                    ".config." in f_low
                    or f_low.startswith(("vite.", "tsconfig", "postcss.", "tailwind.", "eslint."))
                    or f_low.endswith((".lock", ".d.ts", ".test.ts", ".test.tsx", ".spec.ts", ".spec.tsx"))
                ):
                    continue

                ext = f_low.split(".")[-1] if "." in f_low else ""
                if ext not in ("js", "ts", "jsx", "tsx", "json", "css"):
                    continue
                try:
                    content, is_bin = PreviewBundler._read_source_text(full_p)
                    if is_bin:
                        if ext in ("js", "ts", "jsx", "tsx"):
                            binary_code_files.append(rel_p)
                        continue
                    if ext in ("js", "ts", "jsx", "tsx"):
                        code_files.append({"name": rel_p, "content": content})
                    elif ext == "json":
                        json_files.append({"name": rel_p, "content": content})
                    elif ext == "css":
                        combined_css += f"\n/* {rel_p} */\n" + content
                except Exception:
                    pass

        all_code_concat = "\n".join([f["content"] for f in code_files])

        imports_map = {
            "react": "https://esm.sh/react@18.2.0",
            "react-dom/client": "https://esm.sh/react-dom@18.2.0/client",
            "react-dom": "https://esm.sh/react-dom@18.2.0",
            "lucide-react": "https://esm.sh/lucide-react@0.294.0"
        }

        if "three" in all_code_concat or "THREE" in all_code_concat:
            imports_map["three"] = "https://esm.sh/three@0.160.0?bundle"

        ignored_packages = {"vite", "path", "fs", "url"}
        alias_prefixes = tuple(path_aliases.keys())
        for f in code_files:
            # Yorum satırlarını (string içindeki https:// URL'lerini bozmadan) ve 'import type' bildirimlerini ayıkla
            code_no_comments = PreviewBundler._strip_js_comments(f["content"])
            matches = re.findall(
                r'(?:^|;|\{|\}|\n)\s*(?:import(?!\s+type\b)|export(?!\s+type\b))\s+(?:(?:[\w*\s{},]+)\s+from\s+)?[\'"]([^\'"]+)[\'"]',
                code_no_comments,
            )
            for imp in matches:
                if imp.startswith(".") or imp.startswith("/") or imp.endswith((".css", ".svg", ".png", ".jpg", ".jpeg", ".webp", ".json")):
                    continue
                if alias_prefixes and imp.startswith(alias_prefixes):
                    continue
                if imp in ignored_packages or imp.startswith("node:") or imp.startswith("vite"):
                    continue
                if imp in imports_map:
                    continue

                ext_param = "&external=react,react-dom,three" if "three" in imp else "&external=react,react-dom"
                if imp == "three":
                    imports_map[imp] = "https://esm.sh/three@0.160.0?bundle"
                elif imp.startswith("three/"):
                    imports_map[imp] = "https://esm.sh/" + imp.replace("three/", "three@0.160.0/") + "?bundle" + ext_param
                elif imp == "@react-three/fiber":
                    imports_map[imp] = "https://esm.sh/@react-three/fiber@8.15.12?bundle" + ext_param
                elif imp.startswith("@react-three/fiber/"):
                    imports_map[imp] = "https://esm.sh/" + imp.replace("@react-three/fiber/", "@react-three/fiber@8.15.12/") + "?bundle" + ext_param
                elif imp == "@react-three/drei":
                    imports_map[imp] = "https://esm.sh/@react-three/drei@9.96.1?bundle" + ext_param
                elif imp.startswith("@react-three/drei/"):
                    imports_map[imp] = "https://esm.sh/" + imp.replace("@react-three/drei/", "@react-three/drei@9.96.1/") + "?bundle" + ext_param
                else:
                    imports_map[imp] = f"https://esm.sh/{imp}?bundle{ext_param}"

        import_promises = ",\n        ".join([
            f"import('{url}').then(m => {{ window.__externals['{name}'] = m; }}).catch(e => console.error('Modül Yüklenemedi: ' + '{name}', e))"
            for name, url in imports_map.items() if not name.endswith('/')
        ])

        safe_code_files = json.dumps(code_files).replace("<", "\\u003c")
        safe_json_files = json.dumps(json_files).replace("<", "\\u003c")
        safe_binary_files = json.dumps(binary_code_files).replace("<", "\\u003c")
        safe_aliases = json.dumps(path_aliases).replace("<", "\\u003c")
        preferred_entry_js = json.dumps(html_hints.get("entry") or "")
        root_id = html_hints.get("root_id") or "root"
        extra_head_links = "\n    ".join(html_hints.get("head_links") or [])
        import_map_literal = json.dumps({"imports": imports_map}, indent=4).replace("</", "<\\/")

        # CSS @import kurallarını stil bloğunun en başına taşı ve </style> kapanışını güvenle kaçır
        safe_css = re.sub(r'</style', '<\\/style', combined_css, flags=re.IGNORECASE)
        css_imports = re.findall(r'^\s*@import\s+[^;]+;\s*$', safe_css, flags=re.MULTILINE)
        css_body_only = re.sub(r'^\s*@import\s+[^;]+;\s*$', '', safe_css, flags=re.MULTILINE)
        hoisted_imports = "\n        ".join(imp.strip() for imp in css_imports)

        return f"""<!DOCTYPE html>
<html lang="tr">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Canlı Önizleme</title>

    <script src="https://unpkg.com/@babel/standalone/babel.min.js"></script>
    <script src="https://unpkg.com/@tailwindcss/browser@4"></script>
    {extra_head_links}

    <style type="text/tailwindcss">
        {hoisted_imports}
        html {{ color-scheme: dark; }}
        body {{ min-height: 100vh; margin: 0; background-color: #0c0c0e; color: #f8fafc; font-family: sans-serif; }}
        {css_body_only}
    </style>

    <script type="importmap">
{import_map_literal}
    </script>
    {DEEP_TELEMETRY_INJECTOR}
</head>
<body>
    <div id="{root_id}"></div>

    <script>
    window.__externals = {{}};
    window.__modules = {{}};
    window.__env = {{}};
    window.__codeFiles = {safe_code_files};
    window.__jsonFiles = {safe_json_files};
    window.__binaryFiles = {safe_binary_files};
    window.__pathAliases = {safe_aliases};
    window.__preferredEntry = {preferred_entry_js};
    window.__rootId = {json.dumps(root_id)};

    window.require = function(path, currentPath) {{
        if (path.endsWith('.css')) return {{}};
        if (path.endsWith('.svg') || path.endsWith('.png') || path.endsWith('.jpg') || path.endsWith('.jpeg')) return path;

        if (path === 'path' || path === 'node:path') {{
            return {{
                resolve: function() {{ return Array.from(arguments).join('/'); }},
                join: function() {{ return Array.from(arguments).join('/'); }},
                dirname: function(p) {{ return p.split('/').slice(0, -1).join('/') || '.'; }},
                basename: function(p) {{ return p.split('/').pop() || ''; }},
                extname: function(p) {{ const m = p.match(/\\.[^.]+$/); return m ? m[0] : ''; }},
                default: {{}}
            }};
        }}

        if (path === 'react-dom/client' || path === 'react-dom') {{
            const dom = window.__externals['react-dom/client'] || window.__externals['react-dom'];
            if (!dom) return {{}};
            const baseCreateRoot = dom.createRoot || (dom.default && dom.default.createRoot);
            return {{
                ...dom,
                default: dom.default || dom,
                createRoot: baseCreateRoot ? function(container, options) {{
                    const root = baseCreateRoot(container, options);
                    const originalRender = root.render.bind(root);
                    root.render = function(children) {{
                        originalRender(window.__externals['react'].createElement(window.__ErrorBoundary, null, children));
                    }};
                    return root;
                }} : undefined
            }};
        }}
        if (window.__externals[path]) return window.__externals[path];
        if (path === 'react') return window.__externals['react'];

        if (path === 'lucide-react') {{
            return new Proxy({{}}, {{
                get: function(target, prop) {{
                    if (prop === '__esModule') return true;
                    return window.__externals['react'].forwardRef(function(props, ref) {{
                        const {{ color = "currentColor", size = 24, ...rest }} = props;
                        return window.__externals['react'].createElement('svg', {{
                            ref,
                            xmlns: "http://www.w3.org/2000/svg",
                            width: size, height: size,
                            viewBox: "0 0 24 24", fill: "none", stroke: color,
                            strokeWidth: "2", strokeLinecap: "round", strokeLinejoin: "round",
                            ...rest
                        }}, window.__externals['react'].createElement('circle', {{ cx: "12", cy: "12", r: "10" }}));
                    }});
                }}
            }});
        }}

        if (path === 'clsx') return {{ clsx: function() {{ return Array.from(arguments).filter(Boolean).join(' '); }}, default: function() {{ return Array.from(arguments).filter(Boolean).join(' '); }} }};
        if (path === 'tailwind-merge') return {{ twMerge: function() {{ return Array.from(arguments).filter(Boolean).join(' '); }} }};

        let targetName = path.replace(/\\.(tsx?|jsx?|ts|js|json)$/, '');
        if (window.__pathAliases) {{
            for (const [prefix, repl] of Object.entries(window.__pathAliases)) {{
                if (targetName.startsWith(prefix)) {{
                    targetName = (repl + targetName.slice(prefix.length)).replace(/^\\/+/, '');
                    break;
                }}
            }}
        }}
        if (targetName.startsWith('/')) {{
            targetName = targetName.replace(/^\\/+/, '');
        }} else if (targetName.startsWith('.')) {{
            const currentDir = currentPath ? currentPath.split('/').slice(0, -1).join('/') : '';
            const parts = (currentDir ? (currentDir + '/' + targetName) : targetName).split('/');
            const resolved = [];
            for (let p of parts) {{
                if (p === '..') resolved.pop();
                else if (p !== '.' && p !== '') resolved.push(p);
            }}
            targetName = resolved.join('/');
        }}

        const modKeys = Object.keys(window.__modules);
        let moduleKey = modKeys.find(k => k === targetName || k === targetName + '/index');
        if (!moduleKey) {{
            moduleKey = modKeys.find(k => k.endsWith('/' + targetName) || k.endsWith('/' + targetName + '/index'));
        }}
        if (!moduleKey) {{
            moduleKey = modKeys.find(k => k.split('/').pop() === targetName.split('/').pop());
        }}

        if (!moduleKey && Array.isArray(window.__binaryFiles)) {{
            const binHit = window.__binaryFiles.find(bf => bf.replace(/\\.(tsx?|jsx?|ts|js)$/, '') === targetName || bf.replace(/\\.(tsx?|jsx?|ts|js)$/, '').endsWith('/' + targetName));
            if (binHit) {{
                throw new Error(
                    "İkili / Bozuk / Şifreli Kaynak Dosya: '" + binHit + "' metin (UTF-8 TypeScript) değil! " +
                    "Dosyayı Kod sekmesinde açıp içeriğinin bozuk veya şifreli olup olmadığını kontrol edin."
                );
            }}
        }}

        if (moduleKey && window.__modules[moduleKey]) {{
            if (!window.__modules[moduleKey].executed) {{
                window.__modules[moduleKey].executed = true;
                if (window.__modules[moduleKey].factory) {{
                    const localRequire = (reqPath) => window.require(reqPath, moduleKey);
                    try {{
                        window.__modules[moduleKey].factory(localRequire, window.__modules[moduleKey].exports, window.__modules[moduleKey]);
                    }} catch (err) {{
                        console.error("Modül yürütme hatası (" + moduleKey + "): ", err);
                        throw err;
                    }}
                }}
            }}
            return window.__modules[moduleKey].exports;
        }}

        return {{}};
    }};
    </script>

    <script type="module">
    Promise.all([
        {import_promises}
    ]).then(() => {{
        Object.keys(window.__externals).forEach(key => {{
            const pkg = window.__externals[key];
            if (pkg && pkg.default && Object.keys(pkg).length === 1) {{
                const defVal = pkg.default;
                if (defVal && (typeof defVal === 'object' || typeof defVal === 'function')) {{
                    window.__externals[key] = defVal;
                    try {{
                        if (Object.isExtensible(defVal) && !('default' in defVal)) {{
                            defVal.default = defVal;
                        }}
                    }} catch (_e) {{}}
                }}
            }}
        }});

        window.React = window.__externals['react'];
        window.THREE = window.__externals['three'];
        window.__env = {{}};

        window.__jsonFiles.forEach(file => {{
            const name = file.name.replace(/\\.(json)$/, '');
            try {{
                window.__modules[name] = {{ exports: JSON.parse(file.content), executed: true, factory: null }};
            }} catch(e) {{}}
        }});

        let compileErrors = [];
        window.__codeFiles.forEach(file => {{
            const name = file.name.replace(/\\.(tsx?|jsx?|ts|js)$/, '');
            try {{
                const contentToCompile = file.content
                    .replace(/import\\.meta\\.env/g, '(window.__env || {{}})')
                    .replace(/import\\.meta\\.url/g, '""');

                const compiled = Babel.transform(contentToCompile, {{
                    presets: [['env', {{ modules: 'commonjs' }}], ['react', {{ runtime: 'classic' }}], 'typescript'],
                    filename: file.name
                }}).code;

                window.__modules[name] = {{
                    exports: {{}},
                    executed: false,
                    factory: new Function('require', 'exports', 'module', compiled)
                }};
            }} catch (e) {{
                console.error("Syntax hatası (" + file.name + "): ", e);
                compileErrors.push({{ file: file.name, error: e }});
            }}
        }});

        if (Array.isArray(window.__binaryFiles) && window.__binaryFiles.length > 0) {{
            console.error("[BINARY_SOURCE] İkili/bozuk/şifreli kaynak dosyalar atlandı (" + window.__binaryFiles.length + "): " + window.__binaryFiles.join(", "));
        }}

        if (compileErrors.length > 0) {{
            const errorHtml = compileErrors.map(e => "<h3>" + e.file + "</h3><pre>" + e.error.message + "</pre>").join("");
            document.getElementById(window.__rootId).innerHTML = '<div style="padding: 20px; color: #f87171; background: #1a1a1c; font-family: monospace; border: 1px solid #dc2626; border-radius: 8px;"><h2>Compilation Errors</h2>' + errorHtml + '</div>';
        }} else {{
            try {{
                window.__ErrorBoundary = class ErrorBoundary extends window.__externals['react'].Component {{
                    constructor(props) {{ super(props); this.state = {{ hasError: false, error: null }}; }}
                    static getDerivedStateFromError(error) {{ return {{ hasError: true, error }}; }}
                    componentDidCatch(error, errorInfo) {{
                        console.error("React Render Error:", error, errorInfo?.componentStack || "");
                    }}
                    render() {{
                        if (this.state.hasError) {{
                            return window.__externals['react'].createElement('div', {{ style: {{ padding: '20px', color: '#f87171', background: '#1a1a1c', fontFamily: 'monospace', border: '1px solid #dc2626', borderRadius: '8px' }} }},
                                window.__externals['react'].createElement('h2', null, 'Preview Error'),
                                window.__externals['react'].createElement('pre', {{ style: {{ whiteSpace: 'pre-wrap' }} }}, this.state.error && this.state.error.message ? this.state.error.message : String(this.state.error))
                            );
                        }}
                        return this.props.children;
                    }}
                }};

                const entryCandidates = [
                    window.__preferredEntry,
                    'src/main',
                    'main',
                    'src/index',
                    'index',
                ].filter(Boolean);
                const matchedEntry = entryCandidates.find(k => window.__modules[k]);

                if (matchedEntry) {{
                    window.require(matchedEntry);
                }} else if (window.__modules['App'] || window.__modules['src/App']) {{
                    const AppMap = window.require(window.__modules['src/App'] ? 'src/App' : 'App');
                    const AppComp = AppMap.default || AppMap.App || Object.values(AppMap)[0];
                    const rootElement = document.getElementById(window.__rootId);
                    const ReactDOM = window.__externals['react-dom/client'] || window.__externals['react-dom'];
                    if (rootElement && ReactDOM && ReactDOM.createRoot) {{
                        const root = ReactDOM.createRoot(rootElement);
                        root.render(window.__externals['react'].createElement(window.__ErrorBoundary, null, window.__externals['react'].createElement(AppComp)));
                    }}
                }}
            }} catch(e) {{
                console.error("Startup Runtime Error:", e);
                document.getElementById(window.__rootId).innerHTML = '<div style="padding: 20px; color: #f87171; background: #1a1a1c; font-family: monospace; border: 1px solid #dc2626; border-radius: 8px;"><h2>Runtime Error</h2><pre style="white-space: pre-wrap;">' + e.message + '</pre></div>';
            }}
        }}
    }}).catch(err => {{
        console.error("Harici modüller indirilemedi:", err);
    }});
    </script>
</body>
</html>"""
