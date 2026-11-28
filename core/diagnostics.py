import os
import re
import ast
import json
import subprocess
import shutil

class ProjectDiagnosticsEngine:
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
            if shutil.which("php"):
                try:
                    res = subprocess.run(["php", "-l", full_path], capture_output=True, text=True, timeout=5)
                    if res.returncode != 0:
                        err_line = 1
                        m = re.search(r'on line (\d+)', res.stderr or res.stdout)
                        if m: err_line = int(m.group(1))
                        issues.append({
                            "level": "error",
                            "category": "syntax",
                            "file": filename,
                            "line": err_line,
                            "message": f"PHP Sentaks Hatası: {(res.stderr or res.stdout).strip().splitlines()[0]}"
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
            compiler = "gcc" if ext in ("c", "h") else "g++"
            if shutil.which(compiler):
                try:
                    res = subprocess.run([compiler, "-fsyntax-only", full_path], capture_output=True, text=True, timeout=5)
                    if res.returncode != 0:
                        lines = (res.stderr or "").splitlines()
                        for line in lines[:2]:
                            issues.append({
                                "level": "error",
                                "category": "syntax",
                                "file": filename,
                                "line": 1,
                                "message": f"C/C++ Derleme Uyarısı: {line}"
                            })
                except Exception:
                    pass

        # 4.5 JAVASCRIPT: node --check ile gerçek V8 sentaks kontrolü
        elif ext in ("js", "mjs") and shutil.which("node"):
            try:
                res = subprocess.run(["node", "--check", full_path], capture_output=True, text=True, timeout=5)
                if res.returncode != 0:
                    err_out = (res.stderr or res.stdout or "").strip()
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

        if ext in ("js", "ts", "jsx", "tsx", "c", "cpp", "ino", "rs", "go", "java"):
            try:
                with open(full_path, "r", encoding="utf-8", errors="ignore") as f:
                    content = f.read()
                stack = []
                pairs = {')': '(', '}': '{', ']': '['}
                line_no = 1
                for ch in content:
                    if ch == '\n':
                        line_no += 1
                    elif ch in "({[":
                        stack.append((ch, line_no))
                    elif ch in ")}]":
                        if not stack or stack[-1][0] != pairs[ch]:
                            issues.append({
                                "level": "error",
                                "category": "syntax",
                                "file": filename,
                                "line": line_no,
                                "message": f"Eşleşmeyen '{ch}' parantez kapatması."
                            })
                            break
                        stack.pop()
                if stack:
                    last_unclosed = stack[-1]
                    issues.append({
                        "level": "error",
                        "category": "syntax",
                        "file": filename,
                        "line": last_unclosed[1],
                        "message": f"Kapatılmamış '{last_unclosed[0]}' parantezi tespit edildi."
                    })
            except Exception:
                pass

        return issues

    @staticmethod
    def audit_entire_project(project_dir):
        if not project_dir or not os.path.exists(project_dir):
            return []

        all_issues = []
        ignored_dirs = {".git", "venv", ".venv", "node_modules", "__pycache__", ".snapshots", "dist", "build"}
        valid_exts = {".py", ".php", ".json", ".c", ".cpp", ".ino", ".h", ".hpp", ".js", ".ts", ".jsx", ".tsx"}

        for root, dirs, files in os.walk(project_dir):
            dirs[:] = [d for d in dirs if d not in ignored_dirs]
            for f in files:
                _, ext = os.path.splitext(f)
                if ext.lower() in valid_exts:
                    full_p = os.path.join(root, f)
                    file_issues = ProjectDiagnosticsEngine.audit_file(full_p)
                    all_issues.extend(file_issues)

        return all_issues
