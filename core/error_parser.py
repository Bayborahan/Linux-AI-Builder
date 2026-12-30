import os
import re


# Herhangi bir programlama dilinin çıktı/stderr akışındaki hata, istisna,
# derleyici/bağlayıcı hatası, çökme sinyali ve dosya:satır bilgisini yakalar.
class UniversalErrorParser:
    # Bilinen çalışma zamanı / derleyici / sistem hata kalıpları (tüm diller)
    _ERROR_LINE_RE = re.compile(
        r"(?:"
        # Python
        r"Traceback \(most recent call last\):"
        r"|^\s*(?:[A-Za-z_][A-Za-z0-9_.]*(?:Error|Exception|Warning|Interrupt)|SystemExit|KeyboardInterrupt):\s*.*"
        # JS / TS / Node / Bun / Deno / Web
        r"|^\s*(?:Uncaught(?:\s+\(in promise\))?\s+)?(?:ReferenceError|TypeError|SyntaxError|RangeError|URIError|EvalError|AggregateError|InternalError)\b"
        r"|\bError\s*\[ERR_[A-Z0-9_]+\]:"
        r"|\bERR_[A-Z0-9_]{4,}\b"
        r"|\berror\s+TS\d{3,5}\s*:"
        r"|\bUnhandledPromiseRejection\b"
        # C / C++ / GCC / Clang / Linker / Sanitizers
        r"|:\d+(?::\d+)?:\s*(?:fatal\s+)?error\s*:"
        r"|\b(?:fatal\s+error|undefined\s+reference\s+to|multiple\s+definition\s+of)\b"
        r"|\bcollect2:\s*error:"
        r"|\bld\s+returned\s+\d+\s+exit\s+status\b"
        r"|\b(?:Segmentation\s+fault|Bus\s+error|Floating\s+point\s+exception|Aborted\s*\(core\s+dumped\)|Illegal\s+instruction)\b"
        r"|\b(?:AddressSanitizer|UndefinedBehaviorSanitizer|ThreadSanitizer|MemorySanitizer|LeakSanitizer)\b"
        r"|\b(?:double\s+free|free\(\):\s*invalid|corrupted\s+size|malloc\(\):\s*corrupted)\b"
        # Rust / Cargo
        r"|^\s*error(?:\[E\d{4}\])?\s*:"
        r"|\bthread\s+'[^']+'\s+panicked\s+at\b"
        # Go
        r"|^\s*panic:\s*"
        r"|\bruntime\s+error:\s*"
        r"|^\s*#?\s*\S+\.go:\d+(?::\d+)?:\s*"
        # Java / Kotlin / Scala / JVM
        r"|^\s*Exception\s+in\s+thread\s+\"[^\"]+\""
        r"|^\s*Caused\s+by:\s*"
        r"|\b[A-Za-z0-9_.$]+(?:Exception|Error)(?::\s*|$)"
        # PHP
        r"|\b(?:PHP\s+)?(?:Fatal\s+error|Parse\s+error|Uncaught\s+(?:Error|Exception))\s*:"
        # C# / .NET / MSVC
        r"|\berror\s+CS\d{4}\s*:"
        r"|\bUnhandled\s+exception\.\s*"
        # Ruby / Perl / Lua / Dart / Swift
        r"|\(NoMethodError\)|\(NameError\)|\(LoadError\)|\(SyntaxError\)|\(RuntimeError\)"
        r"|\bGlobal\s+symbol\s+\"[^\"]+\"\s+requires\s+explicit\s+package\s+name\b"
        r"|^\s*lua:\s+\S+:\d+:"
        r"|\bUnhandled\s+exception:\b"
        # Bash / Shell / Make / CMake / Linux OS
        r"|\bcommand\s+not\s+found\b"
        r"|\bsyntax\s+error\s+near\s+unexpected\s+token\b"
        r"|\bunexpected\s+EOF\s+while\s+looking\s+for\b"
        r"|\bNo\s+such\s+file\s+or\s+directory\b"
        r"|\bPermission\s+denied\b"
        r"|\bExec\s+format\s+error\b"
        r"|\berror\s+while\s+loading\s+shared\s+libraries\b"
        r"|\bCMake\s+Error\b"
        r"|^\s*make(?:\[\d+\])?:\s*\*\*\*.*Error\s+\d+"
        r"|\bFAILED:\s*"
        # Qt / GTK / X11 / EGL runtime failures
        r"|\bqt\.qpa\.(?:plugin|xcb|wayland):.*(?:Could\s+not|failed|cannot)\b"
        r"|\bQWidget:\s*Must\s+construct\s+a\s+QApplication\b"
        r"|\bGtk-CRITICAL\b|\bGLib-GObject-CRITICAL\b"
        r")",
        re.IGNORECASE,
    )

    _WARN_LINE_RE = re.compile(
        r"(?:"
        r":\d+(?::\d+)?:\s*warning\s*:"
        r"|^\s*warning(?:\[[^\]]+\])?\s*:"
        r"|\b(?:DeprecationWarning|FutureWarning|RuntimeWarning|UserWarning|SyntaxWarning|ResourceWarning)\s*:"
        r"|\bPHP\s+(?:Warning|Notice|Deprecated)\s*:"
        r"|\bCMake\s+Warning\b"
        r"|\bGtk-WARNING\b"
        r")",
        re.IGNORECASE,
    )

    # Terminal komut girişi veya AI önizleme yorumu gibi hatalı tetikleyicileri atla
    _IGNORE_LINE_RE = re.compile(
        r"(?:"
        r"^\s*#\s*\[AI\]:"
        r"|^\s*[\w.-]+@[\w.-]+:[^$#]*[$#]\s"
        r"|^\s*(?:0\s+errors?|no\s+errors?\s+found|✓\s*SIFIR\s+HATA|OK\b)"
        r")",
        re.IGNORECASE,
    )

    # Farklı dillerin dosya + satır numarası formatları
    _LOCATION_PATTERNS = (
        # Python: File "/path/app.py", line 42
        re.compile(r'File\s+"([^"]+)",\s*line\s+(\d+)'),
        # Rust: --> src/main.rs:42:10  veya  panicked at src/main.rs:42:10
        re.compile(r'(?:-->|panicked\s+at(?:\s+[^,\n]+,)?)\s+([^\s:\'"]+):(\d+)(?::\d+)?'),
        # PHP: in /path/index.php on line 42
        re.compile(r'\bin\s+([^\s\n]+?\.(?:php|phtml|inc))\s+on\s+line\s+(\d+)', re.IGNORECASE),
        # Java / Kotlin stack trace: (Main.java:42)
        re.compile(r'\(([A-Za-z0-9_.-]+\.(?:java|kt|kts|scala|groovy)):(\d+)\)'),
        # C# / MSVC: Program.cs(42,10):
        re.compile(r'([^\s"\'<>():]+\.(?:cs|vb|fs|cpp|c|h|hpp))\((\d+)(?:,\d+)?\)'),
        # Bash: script.sh: line 42:
        re.compile(r'([^\s:"\']+\.(?:sh|bash|zsh)):\s*line\s+(\d+):', re.IGNORECASE),
        # Genel derleyici / Node / Go / C / C++ / TS / Ruby / Lua / Dart / Swift: path/file.ext:42(:10)?
        re.compile(
            r'(?:file://)?([A-Za-z0-9_./\\-]+\.(?:'
            r'py|pyw|js|mjs|cjs|ts|tsx|jsx|c|cc|cpp|cxx|h|hpp|ino|rs|go|java|kt|php|rb|pl|pm|lua|sh|bash|cs|swift|dart|html|css|json|sql'
            r')):(\d+)(?::\d+)?',
            re.IGNORECASE,
        ),
    )

    @classmethod
    def classify_line(cls, line):
        """Tek satırı 'error', 'warn' veya 'info' olarak sınıflandırır."""
        stripped = (line or "").strip()
        if not stripped or cls._IGNORE_LINE_RE.search(stripped):
            return "info"
        # "Warning:" Python Exception regex'iyle çakışmasın diye önce warn kontrolü (Exception/Error hariç)
        if cls._WARN_LINE_RE.search(stripped) and not re.search(r'\b(?:fatal\s+error|SyntaxError|Parse\s+error|Fatal\s+error)\b', stripped, re.IGNORECASE):
            return "warn"
        if cls._ERROR_LINE_RE.search(stripped):
            return "error"
        return "info"

    @classmethod
    def is_error_or_warn(cls, text):
        """Metinde herhangi bir hata veya uyarı satırı olup olmadığını döner."""
        for line in (text or "").splitlines():
            if cls.classify_line(line) in ("error", "warn"):
                return True
        return False

    @classmethod
    def extract_file_and_line(cls, text, project_dir=""):
        """Hata metninden en anlamlı (file_path, line_no) çiftini çıkarır.

        Proje dizini içindeki dosyaları sistem/site-packages çerçevelerine tercih eder.
        """
        if not text:
            return "", 0

        proj_real = os.path.realpath(project_dir) if (project_dir and os.path.exists(project_dir)) else ""
        candidates = []

        for pat in cls._LOCATION_PATTERNS:
            for m in pat.finditer(text):
                raw_path = (m.group(1) or "").strip().strip("'\"`()")
                try:
                    line_no = int(m.group(2))
                except (ValueError, TypeError):
                    continue
                if not raw_path or line_no <= 0 or raw_path.startswith("<"):
                    continue

                is_in_project = False
                resolved_rel = raw_path
                if proj_real:
                    if os.path.isabs(raw_path):
                        real_cand = os.path.realpath(raw_path)
                        try:
                            if os.path.commonpath([proj_real, real_cand]) == proj_real and os.path.isfile(real_cand):
                                is_in_project = True
                                resolved_rel = os.path.relpath(real_cand, proj_real)
                        except ValueError:
                            pass
                    else:
                        cand = os.path.normpath(os.path.join(proj_real, raw_path.lstrip("./")))
                        if os.path.isfile(cand):
                            is_in_project = True
                            resolved_rel = os.path.relpath(cand, proj_real)
                        else:
                            # Java stack trace gibi sadece dosya adı geldiyse proje altında ara
                            base = os.path.basename(raw_path)
                            found = cls._find_basename_in_project(proj_real, base)
                            if found:
                                is_in_project = True
                                resolved_rel = found

                candidates.append((is_in_project, resolved_rel.replace("\\", "/"), line_no))

        if not candidates:
            return "", 0

        # Traceback'te en son proje çerçevesi (en içteki kullanıcı kodu) asıl hata satırıdır
        project_hits = [c for c in candidates if c[0]]
        if project_hits:
            return project_hits[-1][1], project_hits[-1][2]
        return candidates[-1][1], candidates[-1][2]

    @staticmethod
    def _find_basename_in_project(proj_real, basename):
        if not proj_real or not basename or "/" in basename or "\\" in basename:
            return ""
        ignored = {".git", "venv", ".venv", "env", "node_modules", "__pycache__", ".snapshots", "dist", "build", "target"}
        for root, dirs, files in os.walk(proj_real):
            dirs[:] = [d for d in dirs if d not in ignored]
            if basename in files:
                return os.path.relpath(os.path.join(root, basename), proj_real)
        return ""

    @classmethod
    def extract_errors_from_output(cls, text, project_dir="", source_tag="RUNTIME_ERROR"):
        """Ham çok satırlı çıktıdan gruplanmış yapısal hata kayıtları çıkarır.

        Dönüş: [{"level": "error"|"warn", "message": str, "file": str, "line": int}]
        """
        raw_lines = [l.rstrip("\r") for l in (text or "").splitlines()]
        lines = [l for l in raw_lines if l.strip()]
        if not lines:
            return []

        results = []
        i = 0
        n = len(lines)

        while i < n:
            line = lines[i]
            stripped = line.strip()

            if cls._IGNORE_LINE_RE.search(stripped):
                i += 1
                continue

            # 1. Python Traceback bloğunu tek kartta topla
            if "Traceback (most recent call last):" in stripped:
                block = [line]
                j = i + 1
                while j < n and len(block) < 28:
                    nxt = lines[j]
                    nxt_s = nxt.strip()
                    if cls._IGNORE_LINE_RE.search(nxt_s):
                        break
                    block.append(nxt)
                    j += 1
                    # Traceback'in son satırı (girintisiz Exception/Error satırı)
                    if not nxt.startswith((" ", "\t")) and re.match(
                        r"^[A-Za-z_][A-Za-z0-9_.]*(?:Error|Exception|Warning|Interrupt|Exit)(?::|\s|$)",
                        nxt_s,
                    ):
                        # Python 3.11+ ek notları varsa onları da al
                        while j < n and lines[j].strip().startswith(("During handling", "The above exception", "Note:")):
                            block.append(lines[j])
                            j += 1
                        break
                block_txt = "\n".join(block)
                fp, ln = cls.extract_file_and_line(block_txt, project_dir)
                results.append({
                    "level": "error",
                    "message": f"[{source_tag}] {block_txt}",
                    "file": fp,
                    "line": ln,
                })
                i = j
                continue

            # 2. Rust / Cargo çok satırlı hata bloğu (error[E...]: ... + --> src/main.rs:...)
            if re.match(r"^\s*(?:error(?:\[E\d{4}\])?|warning(?:\[[^\]]+\])?)\s*:", stripped):
                lvl = "warn" if stripped.lower().startswith("warning") else "error"
                block = [line]
                j = i + 1
                while j < n and len(block) < 12:
                    nxt = lines[j]
                    nxt_s = nxt.strip()
                    if not nxt_s or cls._IGNORE_LINE_RE.search(nxt_s):
                        break
                    if re.match(r"^(?:error(?:\[E\d{4}\])?|warning(?:\[[^\]]+\])?)\s*:", nxt_s):
                        break
                    if nxt_s.startswith(("-->", "|", "=", "help:", "note:")) or re.match(r"^\d+\s*\|", nxt_s):
                        block.append(nxt)
                        j += 1
                    else:
                        break
                block_txt = "\n".join(block)
                fp, ln = cls.extract_file_and_line(block_txt, project_dir)
                results.append({
                    "level": lvl,
                    "message": f"[{source_tag}] {block_txt}",
                    "file": fp,
                    "line": ln,
                })
                i = j
                continue

            # 3. Java / Node / Go çok satırlı stack trace bloğu
            if re.match(
                r"^(?:Exception\s+in\s+thread\s+|panic:\s*|(?:Uncaught\s+)?(?:ReferenceError|TypeError|SyntaxError|RangeError|Error)\b)",
                stripped,
            ):
                block = [line]
                j = i + 1
                while j < n and len(block) < 18:
                    nxt = lines[j]
                    nxt_s = nxt.strip()
                    if cls._IGNORE_LINE_RE.search(nxt_s):
                        break
                    if nxt.startswith((" ", "\t")) or nxt_s.startswith(("at ", "Caused by:", "goroutine ")):
                        block.append(nxt)
                        j += 1
                    else:
                        break
                block_txt = "\n".join(block)
                fp, ln = cls.extract_file_and_line(block_txt, project_dir)
                results.append({
                    "level": "error",
                    "message": f"[{source_tag}] {block_txt}",
                    "file": fp,
                    "line": ln,
                })
                i = j
                continue

            # 4. Tek satırlık derleyici / bağlayıcı / çalışma zamanı / kabuk hataları ve uyarıları
            lvl = cls.classify_line(line)
            if lvl in ("error", "warn"):
                # Varsa hemen sonraki 1-2 bağlam/işaret satırını (gcc/clang ^~~ veya python SyntaxError işaretçisi) ekle
                block = [line]
                j = i + 1
                while j < n and len(block) < 4:
                    nxt = lines[j]
                    nxt_s = nxt.strip()
                    if nxt_s and (set(nxt_s) <= {"^", "~", "-", " "} or nxt_s.startswith("note:")):
                        block.append(nxt)
                        j += 1
                    else:
                        break
                block_txt = "\n".join(block)
                fp, ln = cls.extract_file_and_line(block_txt, project_dir)
                results.append({
                    "level": lvl,
                    "message": f"[{source_tag}] {block_txt}",
                    "file": fp,
                    "line": ln,
                })
                i = j
                continue

            i += 1

        return results
