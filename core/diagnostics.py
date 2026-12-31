import os
import re
import ast
import json
import time
import subprocess
import shutil
from core.embedded_php import find_php_binary
from core.env_utils import clean_subprocess_env

class ProjectDiagnosticsEngine:
    @staticmethod
    def _check_balanced_brackets(content, filename, ext):
        """String, template literal, yorum ve JS regex bloklarını atlayarak parantez dengesini denetler."""
        issues = []
        stack = []
        pairs = {')': '(', '}': '{', ']': '['}
        line_no = 1
        i = 0
        n = len(content)
        is_js_like = ext in ("js", "mjs", "ts", "jsx", "tsx")
        is_rust = (ext == "rs")
        prev_sig = ""  # Son anlamlı boşluk dışı karakter (JS regex ayrımı için)
        template_expr_depths = []

        while i < n:
            ch = content[i]
            nxt = content[i + 1] if i + 1 < n else ""

            if ch == "\n":
                line_no += 1
                i += 1
                continue

            # Tek satırlık yorum: // ...
            if ch == "/" and nxt == "/":
                i += 2
                while i < n and content[i] != "\n":
                    i += 1
                continue

            # Çok satırlık yorum: /* ... */
            if ch == "/" and nxt == "*":
                i += 2
                while i < n:
                    if content[i] == "\n":
                        line_no += 1
                    elif content[i] == "*" and i + 1 < n and content[i + 1] == "/":
                        i += 2
                        break
                    i += 1
                continue

            # Çift tırnak veya tek tırnak string (Rust lifetime 'a ve '_ hariç)
            if ch == '"' or (ch == "'" and not (is_rust and (nxt.isalpha() or nxt == "_") and (i + 2 >= n or content[i + 2] != "'"))):
                quote = ch
                i += 1
                while i < n:
                    c2 = content[i]
                    if c2 == "\\":
                        if i + 1 < n and content[i + 1] == "\n":
                            line_no += 1
                        i += 2
                        continue
                    if c2 == "\n":
                        line_no += 1
                        if quote in ('"', "'"):
                            i += 1
                            break
                    if c2 == quote:
                        i += 1
                        break
                    i += 1
                prev_sig = quote
                continue

            # Backtick (JS/TS template literal veya Go raw string)
            if ch == "`":
                i += 1
                while i < n:
                    c2 = content[i]
                    if c2 == "\\" and is_js_like:
                        if i + 1 < n and content[i + 1] == "\n":
                            line_no += 1
                        i += 2
                        continue
                    if c2 == "\n":
                        line_no += 1
                        i += 1
                        continue
                    if is_js_like and c2 == "$" and i + 1 < n and content[i + 1] == "{":
                        stack.append(("{", line_no))
                        template_expr_depths.append(len(stack))
                        i += 2
                        prev_sig = "{"
                        break
                    if c2 == "`":
                        i += 1
                        prev_sig = "`"
                        break
                    i += 1
                continue

            # JS/TS regex literal sezgisel atlama: /pattern/flags
            if is_js_like and ch == "/" and nxt not in ("/", "*") and prev_sig in ("", "(", "[", "{", ",", ";", ":", "=", "!", "?", "&", "|", "^", "~", "+", "-", "*", "%", "\n"):
                j = i + 1
                in_class = False
                closed = False
                while j < n and content[j] != "\n":
                    cj = content[j]
                    if cj == "\\":
                        j += 2
                        continue
                    if cj == "[":
                        in_class = True
                    elif cj == "]":
                        in_class = False
                    elif cj == "/" and not in_class:
                        closed = True
                        j += 1
                        while j < n and content[j].isalpha():
                            j += 1
                        break
                    j += 1
                if closed:
                    i = j
                    prev_sig = "/"
                    continue

            if ch in "({[":
                stack.append((ch, line_no))
                prev_sig = ch
            elif ch in ")}]":
                if not stack or stack[-1][0] != pairs[ch]:
                    issues.append({
                        "level": "error",
                        "category": "syntax",
                        "file": filename,
                        "line": line_no,
                        "message": f"Eşleşmeyen '{ch}' parantez kapatması."
                    })
                    return issues
                cur_depth = len(stack)
                stack.pop()
                prev_sig = ch
                # Eğer JS template literal ${...} ifadesinden çıkıyorsak template'in kalanını tüket
                if ch == "}" and template_expr_depths and template_expr_depths[-1] == cur_depth:
                    template_expr_depths.pop()
                    i += 1
                    while i < n:
                        c2 = content[i]
                        if c2 == "\\":
                            if i + 1 < n and content[i + 1] == "\n":
                                line_no += 1
                            i += 2
                            continue
                        if c2 == "\n":
                            line_no += 1
                            i += 1
                            continue
                        if c2 == "$" and i + 1 < n and content[i + 1] == "{":
                            stack.append(("{", line_no))
                            template_expr_depths.append(len(stack))
                            i += 2
                            prev_sig = "{"
                            break
                        if c2 == "`":
                            i += 1
                            prev_sig = "`"
                            break
                        i += 1
                    continue
            elif not ch.isspace():
                prev_sig = ch

            i += 1

        if stack:
            last_unclosed = stack[-1]
            issues.append({
                "level": "error",
                "category": "syntax",
                "file": filename,
                "line": last_unclosed[1],
                "message": f"Kapatılmamış '{last_unclosed[0]}' parantezi tespit edildi."
            })
        return issues

    @staticmethod
    def audit_file(full_path):
        if not os.path.exists(full_path) or not os.path.isfile(full_path):
            return []

        filename = os.path.basename(full_path)
        ext = filename.split(".")[-1].lower() if "." in filename else ""
        issues = []

        if ext in ("py", "pyw"):
            try:
                with open(full_path, "r", encoding="utf-8", errors="replace") as f:
                    code = f.read()
                ast.parse(code, filename=filename)
            except SyntaxError as e:
                issues.append({
                    "level": "error",
                    "category": "syntax",
                    "file": filename,
                    "line": e.lineno or 1,
                    "message": f"Python Sentaks Hatası: {e.msg}"
                })
            except Exception as e:
                issues.append({
                    "level": "error",
                    "category": "syntax",
                    "file": filename,
                    "line": 1,
                    "message": f"Python Hata: {str(e)}"
                })

        elif ext == "php":
            php_bin = find_php_binary(prefer_embedded=True)
            if php_bin:
                try:
                    res = subprocess.run(
                        [php_bin, "-l", full_path],
                        capture_output=True, text=True, timeout=5,
                        env=clean_subprocess_env(),
                    )
                    if res.returncode != 0:
                        raw_out = (res.stderr or res.stdout or "").strip()
                        err_line = 1
                        m = re.search(r'on line (\d+)', raw_out)
                        if m:
                            err_line = int(m.group(1))
                        first_line = raw_out.splitlines()[0] if raw_out else "PHP syntax error"
                        issues.append({
                            "level": "error",
                            "category": "syntax",
                            "file": filename,
                            "line": err_line,
                            "message": f"PHP Sentaks Hatası: {first_line}"
                        })
                except Exception:
                    pass

        elif ext == "json":
            try:
                with open(full_path, "r", encoding="utf-8", errors="replace") as f:
                    json.load(f)
            except json.JSONDecodeError as e:
                issues.append({
                    "level": "error",
                    "category": "syntax",
                    "file": filename,
                    "line": e.lineno,
                    "message": f"JSON Ayrıştırma Hatası: {e.msg}"
                })

        elif ext in ("c", "cpp", "cc", "h", "hpp"):
            compiler = "gcc" if ext == "c" else "g++"
            if ext == "h":
                try:
                    with open(full_path, "r", encoding="utf-8", errors="ignore") as hf:
                        h_txt = hf.read(4096)
                    compiler = "g++" if re.search(r'\b(class|namespace|template|std::|nullptr|iostream|vector|string)\b', h_txt) else "gcc"
                except Exception:
                    compiler = "gcc"
            if shutil.which(compiler):
                try:
                    res = subprocess.run(
                        [compiler, "-fsyntax-only", full_path],
                        capture_output=True, text=True, timeout=5,
                        env=clean_subprocess_env(),
                    )
                    if res.returncode != 0:
                        lines = [l for l in (res.stderr or "").splitlines() if l.strip()]
                        for line in lines[:2]:
                            err_line = 1
                            lm = re.search(r':(\d+):(?:\d+:)?', line)
                            if lm:
                                err_line = int(lm.group(1))
                            issues.append({
                                "level": "error",
                                "category": "syntax",
                                "file": filename,
                                "line": err_line,
                                "message": f"C/C++ Derleme Uyarısı: {line}"
                            })
                except Exception:
                    pass

        # 4.5 JAVASCRIPT: node --check ile gerçek V8 sentaks kontrolü (ES module .js dosyaları destekli)
        elif ext in ("js", "mjs") and shutil.which("node"):
            try:
                node_env = clean_subprocess_env()
                res = subprocess.run(
                    ["node", "--check", full_path],
                    capture_output=True, text=True, timeout=5,
                    env=node_env,
                )
                if res.returncode != 0:
                    err_out = (res.stderr or res.stdout or "").strip()
                    # Tarayıcı ES modülleri (<script type="module">) için package.json'da "type":"module"
                    # yoksa node --check "Cannot use import statement outside a module" hatası verir;
                    # bu durumda ES module olarak yeniden doğrula!
                    if (
                        "Cannot use import statement outside a module" in err_out
                        or "Unexpected token 'export'" in err_out
                        or "MODULE_TYPELESS_PACKAGE_JSON" in err_out
                    ):
                        with open(full_path, "r", encoding="utf-8", errors="replace") as jsf:
                            js_src = jsf.read()
                        res_esm = subprocess.run(
                            ["node", "--input-type=module", "--check"],
                            input=js_src,
                            capture_output=True, text=True, timeout=5,
                            env=node_env,
                        )
                        if res_esm.returncode == 0:
                            err_out = ""
                        else:
                            err_out = (res_esm.stderr or res_esm.stdout or "").strip()

                    # PyInstaller/host shared-lib çakışması gibi sistem hatalarını JS sentaks hatası sanma
                    if err_out and "error while loading shared libraries" not in err_out:
                        err_line = 1
                        m = re.search(r':(\d+)\n', err_out)
                        if m:
                            err_line = int(m.group(1))
                        msg_lines = [l.strip() for l in err_out.splitlines() if "SyntaxError:" in l]
                        msg_txt = msg_lines[0] if msg_lines else (err_out.splitlines()[-1] if err_out else "JS Syntax Error")
                        issues.append({
                            "level": "error",
                            "category": "syntax",
                            "file": filename,
                            "line": err_line,
                            "message": f"JavaScript Sentaks Hatası: {msg_txt}"
                        })
            except Exception:
                pass

        elif ext in ("sh", "bash"):
            if shutil.which("bash"):
                try:
                    res = subprocess.run(
                        ["bash", "-n", full_path],
                        capture_output=True, text=True, timeout=5,
                        env=clean_subprocess_env(),
                    )
                    if res.returncode != 0:
                        raw_out = (res.stderr or res.stdout or "").strip()
                        if raw_out and "error while loading shared libraries" not in raw_out:
                            err_line = 1
                            m = re.search(r'line\s+(\d+)', raw_out)
                            if m:
                                err_line = int(m.group(1))
                            first_line = raw_out.splitlines()[0]
                            issues.append({
                                "level": "error",
                                "category": "syntax",
                                "file": filename,
                                "line": err_line,
                                "message": f"Shell Sentaks Hatası: {first_line}"
                            })
                except Exception:
                    pass

        elif ext == "go" and shutil.which("gofmt"):
            try:
                res = subprocess.run(
                    ["gofmt", "-e", full_path],
                    stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, timeout=5,
                    env=clean_subprocess_env(),
                )
                if res.returncode != 0:
                    raw_out = (res.stderr or "").strip()
                    for line in raw_out.splitlines()[:2]:
                        if not line.strip():
                            continue
                        err_line = 1
                        lm = re.search(r':(\d+):(?:\d+:)?', line)
                        if lm:
                            err_line = int(lm.group(1))
                        issues.append({
                            "level": "error",
                            "category": "syntax",
                            "file": filename,
                            "line": err_line,
                            "message": f"Go Sentaks Hatası: {line.strip()}"
                        })
            except Exception:
                pass

        elif ext == "rb" and shutil.which("ruby"):
            try:
                res = subprocess.run(
                    ["ruby", "-c", full_path],
                    capture_output=True, text=True, timeout=5,
                    env=clean_subprocess_env(),
                )
                if res.returncode != 0:
                    raw_out = (res.stderr or res.stdout or "").strip()
                    if raw_out and "error while loading shared libraries" not in raw_out:
                        err_line = 1
                        lm = re.search(r':(\d+):', raw_out)
                        if lm:
                            err_line = int(lm.group(1))
                        issues.append({
                            "level": "error",
                            "category": "syntax",
                            "file": filename,
                            "line": err_line,
                            "message": f"Ruby Sentaks Hatası: {raw_out.splitlines()[0]}"
                        })
            except Exception:
                pass

        elif ext in ("pl", "pm") and shutil.which("perl"):
            try:
                res = subprocess.run(
                    ["perl", "-c", full_path],
                    capture_output=True, text=True, timeout=5,
                    env=clean_subprocess_env(),
                )
                if res.returncode != 0:
                    raw_out = (res.stderr or res.stdout or "").strip()
                    if raw_out and "error while loading shared libraries" not in raw_out:
                        err_line = 1
                        lm = re.search(r'line\s+(\d+)', raw_out)
                        if lm:
                            err_line = int(lm.group(1))
                        issues.append({
                            "level": "error",
                            "category": "syntax",
                            "file": filename,
                            "line": err_line,
                            "message": f"Perl Sentaks Hatası: {raw_out.splitlines()[0]}"
                        })
            except Exception:
                pass

        if ext in ("js", "mjs", "ts", "jsx", "tsx", "c", "cpp", "cc", "ino", "rs", "go", "java", "cs", "kt", "swift", "dart") and not issues:
            try:
                with open(full_path, "r", encoding="utf-8", errors="ignore") as f:
                    content = f.read()
                issues.extend(ProjectDiagnosticsEngine._check_balanced_brackets(content, filename, ext))
            except Exception:
                pass

        return issues

    @staticmethod
    def audit_entire_project(project_dir, max_subprocess_files=40, max_seconds=2.0):
        if not project_dir or not os.path.exists(project_dir):
            return []

        all_issues = []
        ignored_dirs = {
            ".git", "venv", ".venv", "env", "node_modules", "__pycache__",
            ".snapshots", "dist", "build", "target", "vendor", "cache",
            "bower_components", "third_party", "logs", "var", "storage",
            "tmp", "temp", "coverage",
        }
        valid_exts = {
            ".py", ".pyw", ".php", ".json", ".c", ".cpp", ".cc", ".ino",
            ".h", ".hpp", ".js", ".mjs", ".ts", ".jsx", ".tsx",
            ".rs", ".go", ".java", ".cs", ".kt", ".swift", ".dart",
            ".sh", ".bash", ".rb", ".pl", ".pm",
        }
        subprocess_exts = {
            ".php", ".c", ".cpp", ".cc", ".h", ".hpp",
            ".js", ".mjs", ".sh", ".bash", ".go", ".rb", ".pl", ".pm",
        }

        candidates = []
        for root, dirs, files in os.walk(project_dir):
            dirs[:] = [d for d in dirs if d not in ignored_dirs]
            rel_root = os.path.relpath(root, project_dir)
            depth = 0 if rel_root == "." else rel_root.count(os.sep) + 1
            for f in files:
                _, ext = os.path.splitext(f)
                ext_l = ext.lower()
                if ext_l in valid_exts:
                    candidates.append((depth, os.path.join(root, f), ext_l))

        # Önce kök ve sığ kullanıcı dosyalarını denetle (büyük framework/CMS klasörlerinde takılmayı önler)
        candidates.sort(key=lambda item: (item[0], item[1]))

        started = time.monotonic()
        subproc_count = 0
        for _depth, full_p, ext_l in candidates:
            if (time.monotonic() - started) >= max_seconds:
                break
            if ext_l in subprocess_exts:
                if subproc_count >= max_subprocess_files:
                    continue
                subproc_count += 1
            file_issues = ProjectDiagnosticsEngine.audit_file(full_p)
            all_issues.extend(file_issues)

        return all_issues
