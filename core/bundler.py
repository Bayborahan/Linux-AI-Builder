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
    @staticmethod
    def detect_project_type(project_dir):
        if not os.path.exists(project_dir):
            return "empty"

        files = []
        for root, _, f_names in os.walk(project_dir):
            if any(ign in root for ign in ["venv", ".git", "node_modules", "__pycache__"]):
                continue
            for f in f_names:
                files.append(f.lower())

        if any(f.endswith(".php") for f in files):
            return "php"

        if any(f.endswith((".tsx", ".jsx")) for f in files):
            return "react"

        for root, _, f_names in os.walk(project_dir):
            for f in f_names:
                if f.endswith((".js", ".ts")):
                    try:
                        with open(os.path.join(root, f), "r", encoding="utf-8", errors="ignore") as fo:
                            c = fo.read(1500)
                            if "from 'react'" in c or 'from "react"' in c or "from 'three'" in c or 'from "three"' in c:
                                return "react"
                    except Exception:
                        pass

        if "index.html" in files or any(f.endswith(".html") for f in files):
            return "vanilla"

        return "generic"

    @staticmethod
    def bundle_workspace(project_dir):
        proj_type = PreviewBundler.detect_project_type(project_dir)

        if proj_type == "php":
            return "__PHP_MODE__"

        if proj_type == "vanilla":
            index_path = os.path.join(project_dir, "index.html")
            if os.path.exists(index_path):
                try:
                    with open(index_path, "r", encoding="utf-8", errors="replace") as f:
                        html_content = f.read()

                    if "cdn.tailwindcss.com" not in html_content and "@tailwindcss" not in html_content:
                        tailwind_tag = '<script src="https://cdn.tailwindcss.com"></script>\n'
                    else:
                        tailwind_tag = ""

                    if "</head>" in html_content:
                        return html_content.replace("</head>", f"{tailwind_tag}{DEEP_TELEMETRY_INJECTOR}</head>")
                    return f"{tailwind_tag}{DEEP_TELEMETRY_INJECTOR}\n{html_content}"
                except Exception as e:
                    return f"<h3>index.html okunamadı: {str(e)}</h3>"

        raw_files = []
        code_files = []
        json_files = []
        combined_css = ""

        for root, dirs, files in os.walk(project_dir):
            if any(ign in root for ign in ["venv", ".git", "node_modules", "__pycache__", "dist", "build"]):
                continue
            for f in files:
                full_p = os.path.join(root, f)
                rel_p = os.path.relpath(full_p, project_dir).replace("\\", "/")
                
                if ".config." in f or f.startswith("vite.") or f.startswith("tsconfig") or f.endswith(".lock"):
                    continue

                ext = f.split(".")[-1].lower() if "." in f else ""
                try:
                    with open(full_p, "r", encoding="utf-8", errors="replace") as file_obj:
                        content = file_obj.read()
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
        for f in code_files:
            matches = re.findall(r'(?:^|;|\{|\}|\n)\s*(?:import|export)\s+(?:(?:[\w*\s{},]+)\s+from\s+)?[\'"]([^\'"]+)[\'"]', f["content"])
            for imp in matches:
                if imp.startswith(".") or imp.endswith(".css") or imp.endswith(".svg") or imp.endswith(".png"):
                    continue
                if imp in ignored_packages or imp.startswith("node:") or imp.startswith("vite"):
                    continue
                if imp in imports_map:
                    continue

                ext_param = "&external=react,react-dom,three" if "three" in imp else "&external=react,react-dom"
                if imp.startswith("three/"):
                    imports_map[imp] = "https://esm.sh/" + imp.replace("three/", "three@0.160.0/") + "?bundle" + ext_param
                elif imp.startswith("@react-three/fiber/"):
                    imports_map[imp] = "https://esm.sh/" + imp.replace("@react-three/fiber/", "@react-three/fiber@8.15.12/") + "?bundle" + ext_param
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
        import_map_literal = json.dumps({"imports": imports_map}, indent=4)

        return f"""<!DOCTYPE html>
<html lang="tr">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Canlı Önizleme</title>

    <script src="https://unpkg.com/@babel/standalone/babel.min.js"></script>
    <script src="https://unpkg.com/@tailwindcss/browser@4"></script>

    <style type="text/tailwindcss">
        html {{ color-scheme: dark; }}
        body {{ min-height: 100vh; margin: 0; background-color: #0c0c0e; color: #f8fafc; font-family: sans-serif; }}
        {combined_css}
    </style>

    <script type="importmap">
{import_map_literal}
    </script>
    {DEEP_TELEMETRY_INJECTOR}
</head>
<body>
    <div id="root"></div>

    <script>
    window.__externals = {{}};
    window.__modules = {{}};
    window.__env = {{}};
    window.__codeFiles = {safe_code_files};
    window.__jsonFiles = {safe_json_files};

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

        if (window.__externals[path]) return window.__externals[path];
        if (path === 'react') return window.__externals['react'];
        if (path === 'react-dom/client' || path === 'react-dom') {{
            const dom = window.__externals['react-dom/client'] || window.__externals['react-dom'];
            if (!dom) return {{}};
            return {{
                ...dom,
                default: dom.default || dom,
                createRoot: function(container, options) {{
                    const root = (dom.createRoot || (dom.default && dom.default.createRoot))(container, options);
                    const originalRender = root.render.bind(root);
                    root.render = function(children) {{
                        originalRender(window.__externals['react'].createElement(window.__ErrorBoundary, null, children));
                    }};
                    return root;
                }}
            }};
        }}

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
        if (targetName.startsWith('.')) {{
            const currentDir = currentPath ? currentPath.split('/').slice(0, -1).join('/') : 'src';
            const parts = (currentDir + '/' + targetName).split('/');
            const resolved = [];
            for (let p of parts) {{
                if (p === '..') resolved.pop();
                else if (p !== '.' && p !== '') resolved.push(p);
            }}
            targetName = resolved.join('/');
        }}

        let moduleKey = Object.keys(window.__modules).find(k => k === targetName || k.endsWith('/' + targetName));
        if (!moduleKey) {{
             moduleKey = Object.keys(window.__modules).find(k => k.split('/').pop() === targetName.split('/').pop());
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
                window.__externals[key] = pkg.default;
                window.__externals[key].default = pkg.default;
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

        if (compileErrors.length > 0) {{
            const errorHtml = compileErrors.map(e => "<h3>" + e.file + "</h3><pre>" + e.error.message + "</pre>").join("");
            document.getElementById('root').innerHTML = '<div style="padding: 20px; color: #f87171; background: #1a1a1c; font-family: monospace; border: 1px solid #dc2626; border-radius: 8px;"><h2>Compilation Errors</h2>' + errorHtml + '</div>';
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

                if (window.__modules['src/main']) {{
                    window.require('src/main');
                }} else if (window.__modules['main']) {{
                    window.require('main');
                }} else if (window.__modules['src/index']) {{
                    window.require('src/index');
                }} else if (window.__modules['index']) {{
                    window.require('index');
                }} else if (window.__modules['App'] || window.__modules['src/App']) {{
                    const AppMap = window.require(window.__modules['src/App'] ? 'src/App' : 'App');
                    const AppComp = AppMap.default || AppMap.App || Object.values(AppMap)[0];
                    const rootElement = document.getElementById('root');
                    const ReactDOM = window.__externals['react-dom/client'] || window.__externals['react-dom'];
                    if (rootElement && ReactDOM && ReactDOM.createRoot) {{
                        const root = ReactDOM.createRoot(rootElement);
                        root.render(window.__externals['react'].createElement(window.__ErrorBoundary, null, window.__externals['react'].createElement(AppComp)));
                    }}
                }}
            }} catch(e) {{
                console.error("Startup Runtime Error:", e);
                document.getElementById('root').innerHTML = '<div style="padding: 20px; color: #f87171; background: #1a1a1c; font-family: monospace; border: 1px solid #dc2626; border-radius: 8px;"><h2>Runtime Error</h2><pre>' + e.message + '</pre></div>';
            }}
        }}
    }}).catch(err => {{
        console.error("Harici modüller indirilemedi:", err);
    }});
    </script>
</body>
</html>"""
