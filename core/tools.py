import ast
import difflib
import html
import os
import re
import sys
import time
import json
import math
import wave
import shlex
import struct
import shutil
import subprocess
import urllib.request
import urllib.parse
import glob
from core.archive_utils import (
    create_archive_from_paths,
    extract_archive_into_dir,
    inspect_binary_file,
    is_binary_container_file,
)
from core.code_parser import HybridCodeParser
from core.diagnostics import ProjectDiagnosticsEngine
from core.embedded_php import find_php_binary, is_embedded_php_path
from core.env_utils import clean_subprocess_env
from core.error_parser import UniversalErrorParser
from core.i18n import i18n
from core.settings_manager import settings
from core.sql_utils import execute_sql_query, inspect_sqlite_database

_WALK_IGNORED_DIRS = frozenset({
    "venv", ".venv", "env", ".git", "__pycache__", "node_modules", "target", "build", "dist", ".snapshots"
})
_WALK_IGNORED_DIRS_BASIC = frozenset({
    "venv", ".venv", "env", ".git", "__pycache__", "node_modules", ".snapshots"
})
_MAX_URL_DOWNLOAD_BYTES = 25 * 1024 * 1024  # 25 MB safety limit
_VALID_PKG_RE = re.compile(r'^[A-Za-z0-9@._/+:-]+(?:\[[A-Za-z0-9,._-]+\])?(?:(?:==|!=|>=|<=|~=|===|>|<)[A-Za-z0-9.*+_,-]+)*$')

DANGEROUS_COMMAND_PATTERNS = [
    r'\brm\s+-[a-zA-Z]*[rfR][a-zA-Z]*\s+/(?:\*|\s|$)',
    r'\brm\s+-[a-zA-Z]*[rfR][a-zA-Z]*\s+~(?:/|\s|$)',
    r'\bmkfs\b',
    r'\bdd\s+if=',
    r':\(\)\s*\{\s*:\|:&\s*\};:',
    r'\bchmod\s+-R\s+777\s+/(?:\s|$)',
    r'\bshutdown\b',
    r'\breboot\b',
    r'\b(?:curl|wget)\b[^|]*\|\s*(?:sudo\s+)?(?:ba)?sh\b',
    r'>\s*/dev/sd[a-z]',
]

SHELL_META_RE = re.compile(r'[;&|`$()\n\r]')

CDN_LIBRARY_CATALOG = {
    "tailwind": '<script src="https://cdn.tailwindcss.com"></script>',
    "three": '<script src="https://cdnjs.cloudflare.com/ajax/libs/three.js/r128/three.min.js"></script>',
    "three.js": '<script src="https://cdnjs.cloudflare.com/ajax/libs/three.js/r128/three.min.js"></script>',
    "gsap": '<script src="https://cdnjs.cloudflare.com/ajax/libs/gsap/3.12.5/gsap.min.js"></script>',
    "anime": '<script src="https://cdnjs.cloudflare.com/ajax/libs/animejs/3.2.2/anime.min.js"></script>',
    "anime.js": '<script src="https://cdnjs.cloudflare.com/ajax/libs/animejs/3.2.2/anime.min.js"></script>',
    "chart": '<script src="https://cdn.jsdelivr.net/npm/chart.js"></script>',
    "chart.js": '<script src="https://cdn.jsdelivr.net/npm/chart.js"></script>',
    "lucide": '<script src="https://unpkg.com/lucide@latest"></script>',
    "font-awesome": '<link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.5.1/css/all.min.css">',
    "fontawesome": '<link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.5.1/css/all.min.css">',
    "howler": '<script src="https://cdnjs.cloudflare.com/ajax/libs/howler/2.2.4/howler.min.js"></script>',
    "confetti": '<script src="https://cdn.jsdelivr.net/npm/canvas-confetti@1.9.2/dist/confetti.browser.min.js"></script>',
    "canvas-confetti": '<script src="https://cdn.jsdelivr.net/npm/canvas-confetti@1.9.2/dist/confetti.browser.min.js"></script>',
    "axios": '<script src="https://cdn.jsdelivr.net/npm/axios/dist/axios.min.js"></script>',
    "leaflet": '<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css" />\n<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>',
    "sweetalert2": '<script src="https://cdn.jsdelivr.net/npm/sweetalert2@11"></script>',
    "aos": '<link rel="stylesheet" href="https://unpkg.com/aos@2.3.4/dist/aos.css" />\n<script src="https://unpkg.com/aos@2.3.4/dist/aos.js"></script>',
    "marked": '<script src="https://cdn.jsdelivr.net/npm/marked/marked.min.js"></script>',
    "tone": '<script src="https://cdnjs.cloudflare.com/ajax/libs/tone/14.8.49/Tone.js"></script>',
    "p5": '<script src="https://cdnjs.cloudflare.com/ajax/libs/p5.js/1.9.0/p5.min.js"></script>',
    "bootstrap": '<link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/css/bootstrap.min.css" rel="stylesheet">\n<script src="https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/js/bootstrap.bundle.min.js"></script>'
}


class ToolRegistry:
    def __init__(
        self,
        workspace_dir=".",
        web_engine_view=None,
        terminal_callback=None,
        workspace_changed_callback=None,
        command_confirm_callback=None,
        preview_js_callback=None,
        runtime_errors=None,
        screenshot_callback=None,
    ):
        self.workspace_dir = os.path.abspath(workspace_dir)
        self.web_engine_view = web_engine_view
        self.terminal_callback = terminal_callback
        self.workspace_changed_callback = workspace_changed_callback
        self.command_confirm_callback = command_confirm_callback
        self.preview_js_callback = preview_js_callback
        self.screenshot_callback = screenshot_callback
        self.runtime_errors = [str(e).strip() for e in (runtime_errors or []) if str(e).strip()]
        self.pending_multimodal_files = []

    def set_workspace(self, path):
        self.workspace_dir = os.path.abspath(path)

    _FORBIDDEN_ABS_PREFIXES = (
        "/etc/", "/home/", "/root/", "/usr/", "/var/", "/tmp/",
        "/opt/", "/proc/", "/sys/", "/dev/", "/boot/", "/lib/", "/sbin/", "/bin/",
    )

    def _resolve_path(self, file_path):
        if not file_path:
            return self.workspace_dir
        raw = str(file_path).strip().strip("'\"`“”«»*").replace("\\", "/")
        raw = re.sub(r'^active-project/', '', raw, flags=re.IGNORECASE)

        ws_real = os.path.realpath(self.workspace_dir)

        if os.path.isabs(raw):
            cand_real = os.path.realpath(raw)
            try:
                if os.path.commonpath([ws_real, cand_real]) == ws_real:
                    return cand_real
            except ValueError:
                pass

            if raw in ("/etc", "/home", "/root", "/usr", "/var", "/tmp", "/opt", "/proc", "/sys", "/dev") or raw.startswith(self._FORBIDDEN_ABS_PREFIXES):
                raise PermissionError(
                    f"Güvenlik Engeli: '{file_path}' proje dizini dışına erişmeye çalışıyor."
                )

            # Web-root style path from LLM (e.g. "/index.html" or "/src/App.tsx")
            clean = re.sub(r'^/+', '', raw)
            resolved = os.path.realpath(os.path.join(ws_real, clean))
        else:
            clean = re.sub(r'^\./+', '', raw)
            resolved = os.path.realpath(os.path.join(ws_real, clean))

        try:
            in_workspace = os.path.commonpath([ws_real, resolved]) == ws_real
        except ValueError:
            in_workspace = False

        if not in_workspace:
            raise PermissionError(
                f"Güvenlik Engeli: '{file_path}' proje dizini dışına erişmeye çalışıyor."
            )
        return resolved

    # =========================================================================
    # 1. PROJE KLASÖRÜ, DOSYA VE CERRAHİ KOD OPERASYON ARAÇLARI
    # =========================================================================
    def initialize_project(self, project_name, project_type="web", title=""):
        from core.settings_manager import settings
        raw_name = str(project_name or title or "ai-project").lower().strip()
        tr_map = str.maketrans("ğüşıöçĞÜŞİÖÇ", "gusiocgusioc")
        clean_slug = raw_name.translate(tr_map)
        clean_slug = re.sub(r'[^a-z0-9]+', '-', clean_slug).strip('-')
        stop_words = {"merhaba", "selam", "bana", "bir", "proje", "yapalim", "olsun", "lutfen", "please", "hello", "create", "make"}
        slug_parts = [p for p in clean_slug.split('-') if p and p not in stop_words]
        clean_slug = "-".join(slug_parts[:5]) if slug_parts else "ai-project"
        if len(clean_slug) < 3:
            clean_slug = f"{clean_slug}-app"

        base_ws = os.path.abspath(os.path.expanduser(settings.get("default_workspace", "~/Documents/AI-Projects")))
        os.makedirs(base_ws, exist_ok=True)

        old_dir = os.path.abspath(self.workspace_dir)
        old_base = os.path.basename(old_dir).lower()

        if old_base == clean_slug:
            return f"✓ Project workspace is already active at: {old_dir}"

        target_dir = os.path.join(base_ws, clean_slug)
        if os.path.exists(target_dir) and os.path.abspath(target_dir) != old_dir:
            existing_items = [x for x in os.listdir(target_dir) if x not in (".snapshots", ".git")]
            if existing_items:
                target_dir = os.path.join(base_ws, f"{clean_slug}-{int(time.time()) % 1000}")

        is_placeholder = any(old_base.startswith(p) for p in (
            "workspace-pending", "merhaba-", "selam-", "bana-", "new-project", "app-", "proje-"
        ))
        existing_source_files = []
        if os.path.exists(old_dir):
            for root, dirs, files in os.walk(old_dir):
                dirs[:] = [d for d in dirs if d not in (".snapshots", ".git", "__pycache__", "node_modules", "venv")]
                for f in files:
                    existing_source_files.append(f)

        try:
            if is_placeholder and os.path.exists(old_dir) and os.path.dirname(old_dir) == base_ws and len(existing_source_files) <= 2:
                os.makedirs(target_dir, exist_ok=True)
                for item in os.listdir(old_dir):
                    src_item = os.path.join(old_dir, item)
                    dst_item = os.path.join(target_dir, item)
                    if os.path.exists(dst_item):
                        if os.path.isdir(dst_item):
                            shutil.rmtree(dst_item, ignore_errors=True)
                        else:
                            os.remove(dst_item)
                    shutil.move(src_item, dst_item)
                shutil.rmtree(old_dir, ignore_errors=True)
            else:
                os.makedirs(target_dir, exist_ok=True)
                if len(existing_source_files) == 1 and existing_source_files[0].lower() == "plan.md":
                    old_plan = os.path.join(old_dir, "plan.md")
                    if os.path.exists(old_plan):
                        shutil.move(old_plan, os.path.join(target_dir, "plan.md"))
                if is_placeholder and os.path.exists(old_dir) and not os.listdir(old_dir):
                    shutil.rmtree(old_dir, ignore_errors=True)
        except Exception:
            os.makedirs(target_dir, exist_ok=True)

        self.workspace_dir = os.path.abspath(target_dir)
        settings.set("last_project_path", self.workspace_dir)
        if self.workspace_changed_callback:
            try:
                self.workspace_changed_callback(old_dir, self.workspace_dir)
            except Exception:
                pass

        return (
            f"✓ Project workspace initialized at '{self.workspace_dir}' (Type: {project_type}). "
            "Now immediately call `create_file(file_path='plan.md', content='...')` to write the project architecture plan, "
            "and then create all project source files!"
        )

    def create_file(self, file_path, content=""):
        full_path = self._resolve_path(file_path)
        os.makedirs(os.path.dirname(full_path), exist_ok=True)
        with open(full_path, "w", encoding="utf-8") as f:
            f.write(str(content))
        rel = os.path.relpath(full_path, self.workspace_dir)
        return f"✓ Dosya oluşturuldu: {rel} ({len(str(content))} karakter). Projedeki sıradaki dosyaya veya adıma geç."

    def read_file(self, file_path, start_line=None, end_line=None):
        full_path = self._resolve_path(file_path)
        if not os.path.exists(full_path):
            return f"Hata: '{file_path}' dosyası bulunamadı."
        try:
            with open(full_path, "r", encoding="utf-8", errors="replace") as f:
                raw = f.read()
            lines = raw.splitlines()
            total = len(lines)
            if total == 0:
                return f"--- FILE: {os.path.relpath(full_path, self.workspace_dir)} (0 satır, boş dosya) ---"

            s_idx = 1
            e_idx = total
            if start_line is not None:
                try:
                    s_idx = max(1, min(total, int(start_line)))
                except (ValueError, TypeError):
                    s_idx = 1
            if end_line is not None:
                try:
                    e_idx = max(s_idx, min(total, int(end_line)))
                except (ValueError, TypeError):
                    e_idx = total
            elif start_line is not None:
                e_idx = min(total, s_idx + 199)
            elif total > 600:
                e_idx = 600

            rel = os.path.relpath(full_path, self.workspace_dir)
            numbered = "\n".join(f"{i} | {lines[i - 1]}" for i in range(s_idx, e_idx + 1))
            trunc_hint = ""
            if e_idx < total:
                trunc_hint = f"\n... [{total - e_idx} satır daha var — devamı için read_file(file_path='{rel}', start_line={e_idx + 1}, end_line={min(total, e_idx + 200)}) çağır]"
            return f"--- FILE: {rel} (Satır {s_idx}-{e_idx} / {total}) ---\n{numbered}{trunc_hint}"
        except Exception as e:
            return f"Hata: {str(e)}"

    @staticmethod
    def _find_closest_snippet(content, search_string, window=10):
        """Eşleşmeyen edit_file çağrısında dosyadaki en yakın satır bloğunu numaralı olarak bulur."""
        lines = content.splitlines()
        if not lines:
            return ""
        clean_search = HybridCodeParser.strip_line_numbers(search_string or "").strip()
        if not clean_search:
            return ""
        probe = next((l.strip() for l in clean_search.splitlines() if l.strip()), "")
        if not probe:
            return ""

        best_idx = 0
        best_score = -1.0
        for i, line in enumerate(lines):
            cand = line.strip()
            if not cand:
                continue
            score = difflib.SequenceMatcher(None, probe, cand).ratio()
            if probe in cand or cand in probe:
                score += 0.25
            if score > best_score:
                best_score = score
                best_idx = i

        if best_score < 0.25:
            return ""
        start = max(0, best_idx - 2)
        end = min(len(lines), start + window)
        return "\n".join(f"{idx + 1} | {lines[idx]}" for idx in range(start, end))

    @staticmethod
    def _build_post_edit_preview(orig_content, new_content, max_lines=24):
        """KV-Cache dostu taze bağlam: değişen satır aralığının kısa numaralı önizlemesini döner."""
        old_l = orig_content.splitlines()
        new_l = new_content.splitlines()
        matcher = difflib.SequenceMatcher(None, old_l, new_l)
        changed_start = None
        changed_end = None
        for tag, _a1, _a2, b1, b2 in matcher.get_opcodes():
            if tag != "equal":
                if changed_start is None:
                    changed_start = b1
                changed_end = b2
        if changed_start is None or not new_l:
            return ""
        lo = max(0, changed_start - 2)
        hi = min(len(new_l), max(changed_end + 2, lo + 1))
        truncated = False
        if hi - lo > max_lines:
            hi = lo + max_lines
            truncated = True
        snippet = "\n".join(f"{idx + 1} | {new_l[idx]}" for idx in range(lo, hi))
        suffix = "\n... (devamı kesildi)" if truncated else ""
        return f"\n[Güncel Satırlar {lo + 1}-{hi}/{len(new_l)}]:\n{snippet}{suffix}"

    def edit_file(self, file_path, search_string="", replace_string=""):
        full_path = self._resolve_path(file_path)
        if not os.path.exists(full_path):
            return f"Hata: '{os.path.basename(file_path)}' dosyası bulunamadı. Yeni oluşturmak için create_file kullan."

        with open(full_path, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()

        new_content = HybridCodeParser.smart_replace_code(content, search_string, replace_string)
        if new_content == content and search_string.strip() != replace_string.strip():
            rel = os.path.relpath(full_path, self.workspace_dir)
            hint = self._find_closest_snippet(content, search_string)
            hint_block = f"\n\n[Dosyadaki En Yakın Satırlar ({rel})]:\n{hint}" if hint else ""
            return (
                f"Hata: Aranan kod bloğu '{os.path.basename(full_path)}' içinde eşleşmedi. "
                f"Lütfen aşağıdaki gerçek satırları kontrol edip `search_string`'i birebir yazarak tekrar dene.{hint_block}"
            )

        with open(full_path, "w", encoding="utf-8") as f:
            f.write(new_content)

        rel = os.path.relpath(full_path, self.workspace_dir)
        preview = self._build_post_edit_preview(content, new_content)
        return f"✓ '{rel}' dosyası cerrahi olarak güncellendi.{preview}"

    def multi_edit_file(self, file_path, edits=None):
        """Tek dosyada birden fazla search/replace bloğunu atomik (ya hep ya hiç) olarak uygular."""
        full_path = self._resolve_path(file_path)
        if not os.path.exists(full_path):
            return f"Hata: '{os.path.basename(file_path)}' dosyası bulunamadı."
        if not isinstance(edits, list) or not edits:
            return "Hata: 'edits' en az bir {'search_string': ..., 'replace_string': ...} öğesi içeren liste olmalıdır."

        with open(full_path, "r", encoding="utf-8", errors="replace") as f:
            orig_content = f.read()

        cur_content = orig_content
        applied = 0
        rel = os.path.relpath(full_path, self.workspace_dir)
        for idx, item in enumerate(edits, 1):
            if not isinstance(item, dict):
                return f"Hata: edits[{idx}] geçerli bir nesne değil. Hiçbir değişiklik diske yazılmadı."
            s_str = str(item.get("search_string", ""))
            r_str = str(item.get("replace_string", ""))
            if not s_str:
                return f"Hata: edits[{idx}] içinde 'search_string' boş. Hiçbir değişiklik diske yazılmadı."
            updated = HybridCodeParser.smart_replace_code(cur_content, s_str, r_str)
            if updated == cur_content and s_str.strip() != r_str.strip():
                hint = self._find_closest_snippet(cur_content, s_str)
                hint_block = f"\n\n[En Yakın Satırlar ({rel})]:\n{hint}" if hint else ""
                return (
                    f"Hata: edits[{idx}] bloğu '{rel}' içinde eşleşmedi (atomik geri alma: dosya değiştirilmedi).{hint_block}"
                )
            cur_content = updated
            applied += 1

        with open(full_path, "w", encoding="utf-8") as f:
            f.write(cur_content)

        preview = self._build_post_edit_preview(orig_content, cur_content)
        return f"✓ '{rel}' dosyasında {applied} adet cerrahi düzenleme atomik olarak uygulandı.{preview}"

    @staticmethod
    def _outline_single_file(full_path, rel_path):
        ext = os.path.splitext(full_path)[1].lower()
        try:
            with open(full_path, "r", encoding="utf-8", errors="replace") as f:
                src = f.read(120000)
        except Exception:
            return []

        entries = []
        if ext in (".py", ".pyw"):
            try:
                tree = ast.parse(src, filename=rel_path)
                for node in tree.body:
                    if isinstance(node, ast.ClassDef):
                        bases = [ast.unparse(b) for b in node.bases] if hasattr(ast, "unparse") else []
                        b_str = f"({', '.join(bases)})" if bases else ""
                        entries.append(f"  L{node.lineno}: class {node.name}{b_str}")
                        for sub in node.body:
                            if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)):
                                args = [a.arg for a in sub.args.args[:6]]
                                entries.append(f"    L{sub.lineno}: def {sub.name}({', '.join(args)})")
                    elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        args = [a.arg for a in node.args.args[:6]]
                        entries.append(f"  L{node.lineno}: def {node.name}({', '.join(args)})")
                if entries:
                    return entries
            except SyntaxError:
                pass
            for ln, line in enumerate(src.splitlines(), 1):
                m = re.match(r'^(\s*)(?:async\s+)?(class|def)\s+([A-Za-z_][A-Za-z0-9_]*)', line)
                if m:
                    indent = "    " if m.group(1) else "  "
                    entries.append(f"{indent}L{ln}: {m.group(2)} {m.group(3)}")
            return entries

        if ext in (".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx"):
            for ln, line in enumerate(src.splitlines(), 1):
                s = line.strip()
                m = (
                    re.match(r'^(?:export\s+(?:default\s+)?)?(?:async\s+)?function\s+([A-Za-z_$][A-Za-z0-9_$]*)', s)
                    or re.match(r'^(?:export\s+(?:default\s+)?)?class\s+([A-Za-z_$][A-Za-z0-9_$]*)', s)
                    or re.match(r'^(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][A-Za-z0-9_$]*)\s*=\s*(?:async\s*)?\([^)]*\)\s*=>', s)
                    or re.match(r'^(?:export\s+)?(?:interface|type)\s+([A-Za-z_$][A-Za-z0-9_$]*)', s)
                )
                if m:
                    entries.append(f"  L{ln}: {s[:90]}")
            return entries

        if ext in (".rs", ".go", ".c", ".cpp", ".cc", ".h", ".hpp", ".java", ".cs", ".php"):
            pat = re.compile(
                r'^\s*(?:'
                r'(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?(?:fn|struct|enum|trait|impl)\s+[A-Za-z_][A-Za-z0-9_<>:]*'
                r'|func\s+(?:\([^)]*\)\s*)?[A-Za-z_][A-Za-z0-9_]*'
                r'|type\s+[A-Za-z_][A-Za-z0-9_]*\s+(?:struct|interface)'
                r'|(?:public|private|protected|static|final|abstract|\s)*(?:class|interface|struct|enum|function)\s+[A-Za-z_][A-Za-z0-9_]*'
                r')'
            )
            for ln, line in enumerate(src.splitlines(), 1):
                if pat.match(line):
                    entries.append(f"  L{ln}: {line.strip()[:90]}")
            return entries

        return entries

    def get_code_outline(self, file_path="", max_files=30):
        """Projedeki (veya belirtilen dosyadaki) sınıf, fonksiyon ve sembollerin satır numaralı haritasını çıkarır."""
        supported = {
            ".py", ".pyw", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx",
            ".rs", ".go", ".c", ".cpp", ".cc", ".h", ".hpp", ".java", ".cs", ".php",
        }
        if file_path:
            full_p = self._resolve_path(file_path)
            if not os.path.isfile(full_p):
                return f"Hata: '{file_path}' dosyası bulunamadı."
            rel = os.path.relpath(full_p, self.workspace_dir)
            items = self._outline_single_file(full_p, rel)
            if not items:
                return f"ℹ️ '{rel}' içinde ayrıştırılabilir sınıf/fonksiyon sembolü bulunamadı."
            return f"🗺️ [Sembol Haritası — {rel}]:\n" + "\n".join(items[:120])

        out = []
        file_count = 0
        for root, dirs, files in os.walk(self.workspace_dir):
            dirs[:] = sorted(d for d in dirs if d not in _WALK_IGNORED_DIRS)
            for f in sorted(files):
                if os.path.splitext(f)[1].lower() not in supported:
                    continue
                if file_count >= max_files:
                    break
                fp = os.path.join(root, f)
                rel = os.path.relpath(fp, self.workspace_dir)
                items = self._outline_single_file(fp, rel)
                if items:
                    file_count += 1
                    out.append(f"📄 {rel}:\n" + "\n".join(items[:35]))
        if not out:
            return "ℹ️ Proje içinde sembol haritası çıkarılacak kaynak dosya bulunamadı."
        return f"🗺️ [Proje Sembol Haritası — {file_count} dosya]:\n" + "\n".join(out)

    def delete_file(self, file_path):
        full_path = self._resolve_path(file_path)
        if os.path.realpath(full_path) == os.path.realpath(self.workspace_dir):
            return "Hata (Güvenlik Engeli): Proje kök dizini silinemez."
        if os.path.exists(full_path):
            if os.path.isdir(full_path):
                shutil.rmtree(full_path)
            else:
                os.remove(full_path)
            return f"✓ '{os.path.basename(full_path)}' silindi."
        return f"Hata: '{file_path}' bulunamadı."

    def rename_file(self, old_path, new_path):
        old_full = self._resolve_path(old_path)
        new_full = self._resolve_path(new_path)
        if os.path.exists(old_full):
            os.makedirs(os.path.dirname(new_full), exist_ok=True)
            os.rename(old_full, new_full)
            return f"✓ '{old_path}' -> '{new_path}' olarak taşındı."
        return f"Hata: '{old_path}' bulunamadı."

    def copy_file(self, source_path, dest_path):
        src_full = self._resolve_path(source_path)
        dst_full = self._resolve_path(dest_path)
        if os.path.exists(src_full) and os.path.isfile(src_full):
            os.makedirs(os.path.dirname(dst_full), exist_ok=True)
            shutil.copy2(src_full, dst_full)
            return f"✓ '{source_path}' -> '{dest_path}' olarak kopyalandı."
        return f"Hata: Kaynak dosya '{source_path}' bulunamadı."

    def list_files(self, sub_dir="."):
        target = self._resolve_path(sub_dir)
        tree = []
        for root, dirs, files in os.walk(target):
            dirs[:] = sorted(d for d in dirs if d not in _WALK_IGNORED_DIRS)
            for f in sorted(files):
                fp = os.path.join(root, f)
                rel = os.path.relpath(fp, self.workspace_dir)
                try:
                    sz = os.path.getsize(fp)
                except OSError:
                    continue
                tree.append(f"{rel} ({sz} bytes)")
        return "\n".join(tree) if tree else "Dizin boş."

    def search_code(self, query, is_regex=False):
        matches = []
        pattern = re.compile(query, re.IGNORECASE) if is_regex else None
        for root, dirs, files in os.walk(self.workspace_dir):
            dirs[:] = sorted(d for d in dirs if d not in _WALK_IGNORED_DIRS_BASIC)
            for fname in files:
                fpath = os.path.join(root, fname)
                try:
                    with open(fpath, "r", encoding="utf-8", errors="ignore") as f:
                        for idx, line in enumerate(f, 1):
                            hit = pattern.search(line) if is_regex else (query.lower() in line.lower())
                            if hit:
                                rel = os.path.relpath(fpath, self.workspace_dir)
                                matches.append(f"{rel}:{idx}: {line.strip()[:120]}")
                except Exception:
                    pass
        return "\n".join(matches[:40]) if matches else f"'{query}' için eşleşme bulunamadı."

    # =========================================================================
    # 2. İNTERNET, FONT, GÖRSEL, SES, VİDEO ALGILAMA VE KÜTÜPHANE ARAÇLARI
    # =========================================================================
    def check_internet_connection(self):
        try:
            req = urllib.request.Request("https://1.1.1.1", method="HEAD")
            urllib.request.urlopen(req, timeout=3)
            return "✓ İnternet bağlantısı aktif (Online)."
        except Exception:
            return "⚠️ İnternet bağlantısı yok (Offline mod)."

    def web_search(self, query, search_type="general"):
        try:
            results = []
            if search_type == "library" or "cdn" in query.lower():
                api_url = f"https://api.cdnjs.com/libraries?search={urllib.parse.quote(query)}&fields=version,description,homepage&limit=6"
                req = urllib.request.Request(api_url, headers={"User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(req, timeout=6) as resp:
                    data = json.loads(resp.read().decode("utf-8", errors="replace"))
                    for item in data.get("results", []):
                        results.append(f"- {item.get('name')} (v{item.get('version')}): {item.get('latest')}\n  Açıklama: {item.get('description', '')}")
                if results:
                    return f"📦 CDNJS Kütüphane Sonuçları ('{query}'):\n" + "\n".join(results)

            ddg_url = f"https://html.duckduckgo.com/html/?q={urllib.parse.quote(query)}"
            req = urllib.request.Request(ddg_url, headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64)"})
            with urllib.request.urlopen(req, timeout=7) as resp:
                html = resp.read().decode("utf-8", errors="replace")
            titles = re.findall(r'<a[^>]*class="result__a"[^>]*>(.*?)</a>', html, re.DOTALL)
            snippets = re.findall(r'<a[^>]*class="result__snippet"[^>]*>(.*?)</a>', html, re.DOTALL)
            urls = re.findall(r'<a[^>]*class="result__url"[^>]*href="([^"]+)"', html, re.DOTALL)
            for i in range(min(5, len(titles))):
                t_clean = re.sub(r'<[^>]+>', '', titles[i]).strip()
                s_clean = re.sub(r'<[^>]+>', '', snippets[i]).strip() if i < len(snippets) else ""
                u_clean = urls[i].strip() if i < len(urls) else ""
                results.append(f"{i+1}. {t_clean}\n   URL: {u_clean}\n   Özet: {s_clean}")
            return "\n\n".join(results) if results else f"'{query}' için web sonucu bulunamadı."
        except Exception as e:
            return f"Web araması hatası: {str(e)}"

    @staticmethod
    def _validate_http_url(url):
        parsed = urllib.parse.urlparse(str(url or "").strip())
        if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
            raise ValueError(f"Sadece http:// ve https:// URL'lerine izin verilir (alınan şema: '{parsed.scheme or 'boş'}').")
        return parsed.geturl()

    def fetch_web_doc(self, url):
        try:
            safe_url = self._validate_http_url(url)
            req = urllib.request.Request(safe_url, headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64)"})
            with urllib.request.urlopen(req, timeout=10) as resp:
                raw = resp.read(2 * 1024 * 1024).decode("utf-8", errors="replace")
            if "<html" in raw.lower() or "<body" in raw.lower():
                raw = re.sub(r'<script.*?>.*?</script>', '', raw, flags=re.DOTALL | re.IGNORECASE)
                raw = re.sub(r'<style.*?>.*?</style>', '', raw, flags=re.DOTALL | re.IGNORECASE)
                raw = re.sub(r'<[^>]+>', ' ', raw)
                raw = re.sub(r'\s+', ' ', raw).strip()
            return f"✓ İçerik çekildi ({safe_url}):\n{raw[:6000]}"
        except Exception as e:
            return f"Hata ({url}): {str(e)}"

    def download_file_from_url(self, url, save_path):
        full_path = self._resolve_path(save_path)
        os.makedirs(os.path.dirname(full_path), exist_ok=True)
        try:
            safe_url = self._validate_http_url(url)
            req = urllib.request.Request(safe_url, headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64)"})
            with urllib.request.urlopen(req, timeout=15) as resp:
                data = resp.read(_MAX_URL_DOWNLOAD_BYTES + 1)
            if len(data) > _MAX_URL_DOWNLOAD_BYTES:
                return f"Hata: '{safe_url}' izin verilen maksimum dosya boyutunu (25 MB) aşıyor."
            with open(full_path, "wb") as f:
                f.write(data)
            rel = os.path.relpath(full_path, self.workspace_dir)
            return f"✓ Dosya indirildi ve proje ağacına eklendi: {rel} ({len(data)} bytes)"
        except Exception as e:
            return f"Hata: '{url}' indirilemedi ({str(e)})"

    def download_google_font(self, font_name, weights="400;500;600;700"):
        clean_font = font_name.strip().strip("'\"")
        slug = re.sub(r'[^a-z0-9]+', '-', clean_font.lower()).strip('-')
        fonts_dir = os.path.join(self.workspace_dir, "assets", "fonts")
        os.makedirs(fonts_dir, exist_ok=True)

        family_param = f"{clean_font.replace(' ', '+')}:wght@{weights}"
        css_url = f"https://fonts.googleapis.com/css2?family={family_param}&display=swap"
        headers = {
            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
        }

        downloaded_files = []
        try:
            req = urllib.request.Request(css_url, headers=headers)
            with urllib.request.urlopen(req, timeout=10) as resp:
                css_content = resp.read().decode("utf-8", errors="replace")

            font_urls = re.findall(r'url\((https://fonts\.gstatic\.com/[^\)]+)\)', css_content)
            local_css = css_content
            for idx, f_url in enumerate(font_urls[:6]):
                ext = ".woff2" if ".woff2" in f_url else ".ttf"
                local_fname = f"{slug}-{idx+1}{ext}"
                local_fpath = os.path.join(fonts_dir, local_fname)
                try:
                    f_req = urllib.request.Request(f_url, headers=headers)
                    with urllib.request.urlopen(f_req, timeout=10) as f_resp:
                        with open(local_fpath, "wb") as wf:
                            wf.write(f_resp.read())
                    local_css = local_css.replace(f_url, f"./{local_fname}")
                    downloaded_files.append(f"assets/fonts/{local_fname}")
                except Exception:
                    pass

            css_file_path = os.path.join(fonts_dir, f"{slug}.css")
            with open(css_file_path, "w", encoding="utf-8") as cf:
                cf.write(local_css)
            downloaded_files.append(f"assets/fonts/{slug}.css")

            index_path = os.path.join(self.workspace_dir, "index.html")
            link_tag = f'<link rel="stylesheet" href="assets/fonts/{slug}.css">'
            if os.path.exists(index_path):
                with open(index_path, "r", encoding="utf-8", errors="replace") as inf:
                    html = inf.read()
                if f"assets/fonts/{slug}.css" not in html and "</head>" in html:
                    html = html.replace("</head>", f"    {link_tag}\n</head>")
                    with open(index_path, "w", encoding="utf-8") as outf:
                        outf.write(html)

            return (
                f"✓ '{clean_font}' fontu indirildi ve proje ağacına eklendi ({len(downloaded_files)} dosya: {', '.join(downloaded_files[:3])}). "
                f"CSS içinde font-family: '{clean_font}', sans-serif; olarak kullanabilirsin."
            )
        except Exception as e:
            return f"Hata: Google Font '{clean_font}' indirilemedi ({str(e)})."

    def _analyze_image_file(self, full_path):
        """QImage kullanarak görselin boyutunu, parlaklığını ve baskın HEX renk paletini çıkarır."""
        try:
            from PyQt6.QtGui import QImage
            img = QImage(full_path)
            if img.isNull():
                return "Görsel meta verisi okunamadı."
            w, h = img.width(), img.height()
            small = img.scaled(32, 32)
            color_counts = {}
            total_lum = 0.0
            px_count = 0
            for y in range(small.height()):
                for x in range(small.width()):
                    c = small.pixelColor(x, y)
                    if c.alpha() < 40:
                        continue
                    r = (c.red() // 24) * 24
                    g = (c.green() // 24) * 24
                    b = (c.blue() // 24) * 24
                    hex_c = f"#{r:02x}{g:02x}{b:02x}"
                    color_counts[hex_c] = color_counts.get(hex_c, 0) + 1
                    total_lum += (0.299 * c.red() + 0.587 * c.green() + 0.114 * c.blue())
                    px_count += 1

            top_colors = [k for k, _ in sorted(color_counts.items(), key=lambda item: item[1], reverse=True)[:5]]
            avg_lum = int(total_lum / max(1, px_count))
            tone = "Koyu (Dark)" if avg_lum < 115 else ("Aydınlık (Light)" if avg_lum > 175 else "Dengeli (Medium)")
            return (
                f"📐 Çözünürlük: {w}x{h} px | Ton: {tone} (Parlaklık: {avg_lum}/255) | "
                f"🎨 Baskın Renk Paleti (CSS uyumu için): {', '.join(top_colors)}"
            )
        except Exception as e:
            return f"Görsel meta verisi okunamadı: {str(e)}"

    def _analyze_audio_file(self, full_path):
        """WAV/Ses dosyasının süresini, örnekleme hızını, genliğini ve baskın frekansını analiz eder."""
        ext = os.path.splitext(full_path)[1].lower()
        size_kb = round(os.path.getsize(full_path) / 1024.0, 1)
        if ext == ".wav":
            try:
                with wave.open(full_path, "r") as wf:
                    channels = wf.getnchannels()
                    rate = wf.getframerate()
                    frames = wf.getnframes()
                    sampwidth = wf.getsampwidth()
                    dur = round(frames / float(max(1, rate)), 2)
                    raw_bytes = wf.readframes(min(frames, rate * 3))

                peak = 0
                zero_crossings = 0
                if sampwidth == 2 and len(raw_bytes) >= 4:
                    count = len(raw_bytes) // 2
                    shorts = struct.unpack(f"<{count}h", raw_bytes[:count * 2])
                    peak = max(abs(s) for s in shorts) if shorts else 0
                    for i in range(1, len(shorts)):
                        if (shorts[i - 1] < 0 and shorts[i] >= 0) or (shorts[i - 1] >= 0 and shorts[i] < 0):
                            zero_crossings += 1
                    analyzed_sec = (len(shorts) / float(max(1, channels))) / float(max(1, rate))
                    est_freq = int((zero_crossings / 2.0) / max(0.05, analyzed_sec))
                else:
                    est_freq = 0

                peak_pct = round((peak / 32767.0) * 100, 1)
                return (
                    f"🔊 WAV Ses Analizi: Süre: {dur} sn | Örnekleme: {rate} Hz | Kanal: {channels} | "
                    f"Tepe Genlik: %{peak_pct} | Tahmini Baskın Frekans: ~{est_freq} Hz | Boyut: {size_kb} KB"
                )
            except Exception as e:
                return f"WAV okuma bilgisi ({size_kb} KB): {str(e)}"
        return f"🔊 Ses Dosyası ({ext}): Boyut {size_kb} KB."

    def inspect_media_file(self, file_path):
        """
        Proje dosya ağacındaki bir görsel (.png, .jpg, .webp, .svg), ses (.wav, .mp3, .ogg)
        veya video (.mp4, .webm, .mkv) dosyasını inceler; görseli ve video karelerini doğrudan
        modelin Vision (Görsel Algı) kanalına bağlar ve teknik/renk/akustik analizini döndürür.
        """
        full_path = self._resolve_path(file_path)
        if not os.path.exists(full_path):
            return f"Hata: '{file_path}' medya dosyası bulunamadı."

        rel = os.path.relpath(full_path, self.workspace_dir)
        ext = os.path.splitext(full_path)[1].lower()
        size_kb = round(os.path.getsize(full_path) / 1024.0, 1)

        if ext in (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"):
            info = self._analyze_image_file(full_path)
            if full_path not in self.pending_multimodal_files:
                self.pending_multimodal_files.append(full_path)
            return (
                f"👁️ [GÖRSEL İNCELENDİ VE VISION KANALINA EKLENDİ]: {rel} ({size_kb} KB)\n"
                f"{info}\n"
                "Not: Bu görsel doğrudan Vision (görsel) girişine eklendi; içeriğini görebilir ve CSS renklerini bu palete göre uyarlayabilirsin."
            )

        elif ext == ".svg":
            try:
                with open(full_path, "r", encoding="utf-8", errors="replace") as sf:
                    svg_txt = sf.read(3000)
                return f"👁️ [SVG VEKTÖR GÖRSELİ ({rel})]:\n```xml\n{svg_txt}\n```"
            except Exception as e:
                return f"Hata: {str(e)}"

        elif ext in (".wav", ".mp3", ".ogg", ".flac"):
            info = self._analyze_audio_file(full_path)
            if full_path not in self.pending_multimodal_files:
                self.pending_multimodal_files.append(full_path)
            return f"🎧 [SES DOSYASI İNCELENDİ]: {rel}\n{info}"

        elif ext in (".mp4", ".webm", ".mkv", ".mov", ".avi"):
            frames_extracted = []
            if shutil.which("ffmpeg"):
                import tempfile
                for idx, ts in enumerate(["00:00:00.500", "00:00:02.000", "00:00:04.000"]):
                    out_frame = os.path.join(tempfile.gettempdir(), f"vid_frame_{int(time.time())}_{idx}.jpg")
                    try:
                        subprocess.run(
                            ["ffmpeg", "-y", "-ss", ts, "-i", full_path, "-frames:v", "1", "-q:v", "4", out_frame],
                            capture_output=True, timeout=5, env=clean_subprocess_env()
                        )
                        if os.path.exists(out_frame) and os.path.getsize(out_frame) > 0:
                            frames_extracted.append(out_frame)
                            if out_frame not in self.pending_multimodal_files:
                                self.pending_multimodal_files.append(out_frame)
                    except Exception:
                        pass
            frame_note = (
                f"{len(frames_extracted)} adet video karesi yakalandı ve Vision kanalına eklendi."
                if frames_extracted else "Video meta verisi doğrulandı."
            )
            return f"🎬 [VİDEO DOSYASI İNCELENDİ]: {rel} ({size_kb} KB) — {frame_note}"

        return f"ℹ️ '{rel}' ({size_kb} KB) medya dosyası doğrulandı."

    def search_and_download_image(self, query, save_path="assets/images/image.jpg", width=800, height=500):
        full_path = self._resolve_path(save_path)
        os.makedirs(os.path.dirname(full_path), exist_ok=True)
        headers = {"User-Agent": "AIBuilderIDE/2.6 (Linux; Python)"}

        # 1. Wikimedia Commons API üzerinden gerçek görsel ara
        try:
            api_url = (
                "https://commons.wikimedia.org/w/api.php?action=query&generator=search"
                f"&gsrsearch={urllib.parse.quote('filetype:bitmap ' + query)}"
                "&gsrlimit=5&prop=imageinfo&iiprop=url&iiurlwidth=" + str(width) + "&format=json"
            )
            req = urllib.request.Request(api_url, headers=headers)
            with urllib.request.urlopen(req, timeout=8) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
            pages = data.get("query", {}).get("pages", {})
            img_url = None
            for _, pdata in pages.items():
                ii = pdata.get("imageinfo", [])
                if ii:
                    cand = ii[0].get("thumburl") or ii[0].get("url")
                    if cand and cand.lower().endswith((".jpg", ".jpeg", ".png", ".webp", ".svg")):
                        img_url = cand
                        break

            if img_url:
                img_req = urllib.request.Request(img_url, headers=headers)
                with urllib.request.urlopen(img_req, timeout=10) as img_resp:
                    img_bytes = img_resp.read()
                with open(full_path, "wb") as f:
                    f.write(img_bytes)
                rel = os.path.relpath(full_path, self.workspace_dir)
                if full_path not in self.pending_multimodal_files:
                    self.pending_multimodal_files.append(full_path)
                vis_info = self._analyze_image_file(full_path)
                return f"✓ '{query}' görseli indirildi ve Vision kanalına bağlandı: {rel} ({len(img_bytes)} bytes)\n{vis_info}"
        except Exception:
            pass

        # 2. Fallback: Picsum fotoğraf indir
        try:
            seed = re.sub(r'[^a-zA-Z0-9]', '', query) or "studio"
            pic_url = f"https://picsum.photos/seed/{seed}/{width}/{height}"
            req = urllib.request.Request(pic_url, headers=headers)
            with urllib.request.urlopen(req, timeout=8) as resp:
                img_bytes = resp.read()
            with open(full_path, "wb") as f:
                f.write(img_bytes)
            rel = os.path.relpath(full_path, self.workspace_dir)
            if full_path not in self.pending_multimodal_files:
                self.pending_multimodal_files.append(full_path)
            vis_info = self._analyze_image_file(full_path)
            return f"✓ '{query}' görseli indirildi ve Vision kanalına bağlandı: {rel} ({len(img_bytes)} bytes)\n{vis_info}"
        except Exception:
            pass

        # 3. Çevrimdışıysa vektörel SVG kapak üret (tarayıcı uyumu için .svg uzantısıyla kaydet)
        safe_label = html.escape(str(query or "")[:32])
        svg_code = f"""<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">
  <defs>
    <linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="#0f172a"/>
      <stop offset="50%" stop-color="#1e293b"/>
      <stop offset="100%" stop-color="#0284c7"/>
    </linearGradient>
  </defs>
  <rect width="100%" height="100%" fill="url(#bg)"/>
  <circle cx="{width//2}" cy="{height//2}" r="{min(width, height)//3}" fill="none" stroke="#38bdf8" stroke-width="2" stroke-opacity="0.35"/>
  <text x="50%" y="50%" dominant-baseline="middle" text-anchor="middle" fill="#e2e8f0" font-family="sans-serif" font-size="24" font-weight="bold">{safe_label}</text>
</svg>"""
        svg_path = full_path if full_path.lower().endswith(".svg") else (os.path.splitext(full_path)[0] + ".svg")
        with open(svg_path, "w", encoding="utf-8") as f:
            f.write(svg_code)
        rel = os.path.relpath(svg_path, self.workspace_dir)
        return f"✓ '{query}' için çevrimdışı vektörel SVG görsel oluşturuldu: {rel} (HTML/CSS içinde bu .svg yolunu kullanın)"

    def search_and_download_sound(self, query="beep", save_path="assets/audio/sound.wav", sound_type="auto", duration_sec=1.2):
        full_path = self._resolve_path(save_path)
        if not full_path.lower().endswith(".wav"):
            full_path = os.path.splitext(full_path)[0] + ".wav"
        os.makedirs(os.path.dirname(full_path), exist_ok=True)

        q_low = (query + " " + sound_type).lower()
        sample_rate = 44100
        dur = max(0.15, min(float(duration_sec or 1.2), 6.0))
        num_samples = int(sample_rate * dur)
        samples = []

        if "morse" in q_low or "cq" in q_low or "cw" in q_low:
            pattern = [1, 0, 1, 1, 1, 0, 1, 0, 1, 1, 1, 0, 0, 0, 1, 1, 1, 0, 1, 1, 1, 0, 1, 0, 1, 1, 1]
            unit_samples = int(sample_rate * 0.065)
            for bit in pattern:
                for i in range(unit_samples):
                    env = min(1.0, i / 120.0, (unit_samples - i) / 120.0)
                    val = math.sin(2.0 * math.pi * 700.0 * (i / sample_rate)) * env * 0.55 if bit else 0.0
                    samples.append(int(val * 32767))
        elif "static" in q_low or "noise" in q_low or "radio" in q_low:
            import random
            for i in range(num_samples):
                carrier = math.sin(2.0 * math.pi * 1000.0 * (i / sample_rate)) * 0.08
                noise = (random.random() * 2.0 - 1.0) * 0.25
                samples.append(int((carrier + noise) * 32767))
        elif "laser" in q_low or "zap" in q_low or "sci" in q_low:
            for i in range(num_samples):
                t = i / sample_rate
                freq = max(120.0, 1400.0 - (t / dur) * 1250.0)
                env = max(0.0, 1.0 - (t / dur))
                samples.append(int(math.sin(2.0 * math.pi * freq * t) * env * 0.5 * 32767))
        elif "success" in q_low or "win" in q_low or "chime" in q_low:
            notes = [523.25, 659.25, 783.99, 1046.50]
            seg = max(1, num_samples // len(notes))
            for _n_idx, freq in enumerate(notes):
                for i in range(seg):
                    t = i / sample_rate
                    env = max(0.0, 1.0 - (i / seg) * 0.7)
                    samples.append(int(math.sin(2.0 * math.pi * freq * t) * env * 0.45 * 32767))
        elif "alarm" in q_low or "error" in q_low or "alert" in q_low:
            for i in range(num_samples):
                t = i / sample_rate
                freq = 880.0 if int(t * 6) % 2 == 0 else 440.0
                samples.append(int(math.sin(2.0 * math.pi * freq * t) * 0.45 * 32767))
        else:
            for i in range(num_samples):
                t = i / sample_rate
                env = math.exp(-4.5 * t / dur)
                val = math.sin(2.0 * math.pi * 880.0 * t) * env * 0.5
                samples.append(int(val * 32767))

        with wave.open(full_path, "w") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sample_rate)
            wf.writeframes(b"".join(struct.pack("<h", max(-32768, min(32767, s))) for s in samples))

        rel = os.path.relpath(full_path, self.workspace_dir)
        audio_info = self._analyze_audio_file(full_path)
        return f"✓ Ses dosyası oluşturuldu ve proje ağacına eklendi: {rel}\n{audio_info}"

    def add_cdn_library(self, library_name):
        index_path = os.path.join(self.workspace_dir, "index.html")
        if not os.path.exists(index_path):
            return "Hata: index.html bulunamadı. Önce index.html dosyasını oluşturun."

        key = library_name.strip().lower()
        tag = CDN_LIBRARY_CATALOG.get(key)
        if not tag:
            try:
                api_url = f"https://api.cdnjs.com/libraries?search={urllib.parse.quote(key)}&limit=1"
                req = urllib.request.Request(api_url, headers={"User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(req, timeout=5) as resp:
                    data = json.loads(resp.read().decode("utf-8", errors="replace"))
                    results = data.get("results", [])
                    if results and results[0].get("latest"):
                        latest_url = results[0]["latest"]
                        tag = f'<link rel="stylesheet" href="{latest_url}">' if latest_url.endswith(".css") else f'<script src="{latest_url}"></script>'
            except Exception:
                pass

        if not tag:
            if key.startswith("http"):
                tag = f'<link rel="stylesheet" href="{library_name}">' if key.endswith(".css") else f'<script src="{library_name}"></script>'
            else:
                tag = f'<script src="https://cdn.jsdelivr.net/npm/{key}"></script>'

        with open(index_path, "r", encoding="utf-8", errors="replace") as f:
            html = f.read()

        if tag in html:
            return f"ℹ️ '{library_name}' zaten index.html içinde ekli."

        if "</head>" in html:
            html = html.replace("</head>", f"    {tag}\n</head>")
        else:
            html = f"{tag}\n{html}"

        with open(index_path, "w", encoding="utf-8") as f:
            f.write(html)

        return f"✓ '{library_name}' CDN kütüphanesi index.html dosyasına başarıyla eklendi:\n{tag}"

    # =========================================================================
    # 3. CANLI ÖNİZLEME DOM, KALİTE KONTROL VE OTONOM ONARIM ARAÇLARI
    # =========================================================================
    @staticmethod
    def _is_external_or_dynamic_link(lnk):
        s = (lnk or "").strip()
        if not s:
            return True
        if s.startswith(("//", "http:", "https:", "mailto:", "tel:", "data:", "javascript:", "blob:", "#")):
            return True
        if any(tok in s for tok in ("{{", "}}", "${", "<?", "%>", "<%")):
            return True
        return False

    def inspect_preview_dom(self):
        html_files = []
        for root, dirs, files in os.walk(self.workspace_dir):
            dirs[:] = sorted(d for d in dirs if d not in _WALK_IGNORED_DIRS_BASIC)
            for f in files:
                if f.endswith((".html", ".htm", ".tsx", ".jsx", ".php")):
                    html_files.append(os.path.join(root, f))

        if not html_files:
            return "Projede henüz HTML/JSX arayüz dosyası bulunmuyor."

        report = []
        missing_targets = []
        for hp in html_files:
            rel = os.path.relpath(hp, self.workspace_dir)
            try:
                with open(hp, "r", encoding="utf-8", errors="replace") as f:
                    c = f.read()
                btns = len(re.findall(r'<button\b|class=["\'][^"\']*btn', c, re.I))
                inputs = len(re.findall(r'<(?:input|textarea|select)\b', c, re.I))
                imgs = len(re.findall(r'<img\b', c, re.I))
                canvases = len(re.findall(r'<(?:canvas|svg)\b', c, re.I))
                links = re.findall(r'(?:href|src)=["\']([^"\'#?]+)["\']', c, re.I)
                for lnk in links:
                    if self._is_external_or_dynamic_link(lnk):
                        continue
                    # Uzantısız SPA yollarını (örn. /about, /dashboard) dosya eksikliği sanma
                    if "." not in os.path.basename(lnk.rstrip("/")):
                        continue
                    target_p = os.path.normpath(os.path.join(os.path.dirname(hp), lnk.lstrip("/")))
                    root_p = os.path.normpath(os.path.join(self.workspace_dir, lnk.lstrip("/")))
                    if not os.path.exists(target_p) and not os.path.exists(root_p):
                        missing_targets.append(f"{rel} -> '{lnk}' (Dosya mevcut değil!)")

                report.append(f"- {rel}: {btns} buton, {inputs} form alanı, {imgs} görsel, {canvases} canvas/svg")
            except Exception:
                pass

        out = "👁️ [DOM & Arayüz Yapısı Raporu]:\n" + "\n".join(report)
        if missing_targets:
            out += "\n\n❌ [KIRIK YEREL BAĞLANTILAR / EKSİK DOSYALAR]:\n" + "\n".join(missing_targets[:15])
        else:
            out += "\n\n✓ Tüm yerel sayfa, stil, script ve medya bağlantıları sağlam."

        if self.preview_js_callback:
            live_js = """
            (function() {
                try {
                    var btns = document.querySelectorAll('button, a.btn, [role="button"]').length;
                    var inputs = document.querySelectorAll('input, textarea, select').length;
                    var imgs = Array.from(document.querySelectorAll('img'));
                    var brokenImgs = imgs.filter(function(i) { return !i.complete || i.naturalWidth === 0; }).map(function(i) { return i.getAttribute('src') || '(empty)'; });
                    var overflowX = document.documentElement.scrollWidth > window.innerWidth + 8;
                    return JSON.stringify({
                        title: document.title || '',
                        url: window.location.href || '',
                        viewport: window.innerWidth + 'x' + window.innerHeight,
                        buttons: btns,
                        inputs: inputs,
                        images: imgs.length,
                        broken_images: brokenImgs.slice(0, 8),
                        overflow_x: overflowX,
                        body_text_len: (document.body && document.body.innerText) ? document.body.innerText.trim().length : 0
                    });
                } catch (e) {
                    return JSON.stringify({ error: String(e) });
                }
            })();
            """
            try:
                live_raw = self.preview_js_callback(live_js)
                if live_raw:
                    live_info = json.loads(live_raw) if isinstance(live_raw, str) else live_raw
                    if isinstance(live_info, dict) and not live_info.get("error"):
                        out += (
                            f"\n\n🌐 [CANLI ÖNİZLEME DOM DURUMU]:\n"
                            f"- Sayfa: {live_info.get('title') or live_info.get('url')} | Viewport: {live_info.get('viewport')}\n"
                            f"- Canlı Öğeler: {live_info.get('buttons', 0)} buton, {live_info.get('inputs', 0)} form alanı, "
                            f"{live_info.get('images', 0)} görsel, {live_info.get('body_text_len', 0)} karakter metin"
                        )
                        if live_info.get("overflow_x"):
                            out += "\n- ⚠️ Yatay taşma (horizontal overflow) tespit edildi!"
                        if live_info.get("broken_images"):
                            out += f"\n- ❌ Yüklenemeyen görseller: {', '.join(live_info['broken_images'])}"
            except Exception:
                pass
        return out

    def simulate_ui_interaction(self, action="inspect", selector="body", value=""):
        act = (action or "inspect").strip().lower()
        sel = str(selector or "body")
        val = str(value or "")

        if self.preview_js_callback:
            js_code = f"""
            (function() {{
                try {{
                    var act = {json.dumps(act)};
                    var sel = {json.dumps(sel)};
                    var val = {json.dumps(val)};
                    var el = document.querySelector(sel);
                    if (!el) {{
                        return JSON.stringify({{ ok: false, error: 'Selector not found: ' + sel }});
                    }}
                    var rect = el.getBoundingClientRect();
                    var beforeText = (el.innerText || el.value || '').trim().slice(0, 200);
                    if (act === 'click') {{
                        el.click();
                    }} else if (act === 'input') {{
                        el.focus();
                        el.value = val;
                        el.dispatchEvent(new Event('input', {{ bubbles: true }}));
                        el.dispatchEvent(new Event('change', {{ bubbles: true }}));
                    }} else if (act === 'submit') {{
                        if (el.tagName === 'FORM') {{
                            el.requestSubmit ? el.requestSubmit() : el.submit();
                        }} else {{
                            var form = el.closest('form');
                            if (form) {{ form.requestSubmit ? form.requestSubmit() : form.submit(); }}
                            else {{ el.click(); }}
                        }}
                    }}
                    var afterText = (el.innerText || el.value || '').trim().slice(0, 200);
                    return JSON.stringify({{
                        ok: true,
                        action: act,
                        selector: sel,
                        tag: el.tagName.toLowerCase(),
                        visible: rect.width > 0 && rect.height > 0,
                        size: Math.round(rect.width) + 'x' + Math.round(rect.height),
                        before: beforeText,
                        after: afterText,
                        html_snippet: (el.outerHTML || '').slice(0, 300)
                    }});
                }} catch (e) {{
                    return JSON.stringify({{ ok: false, error: String(e) }});
                }}
            }})();
            """
            try:
                raw = self.preview_js_callback(js_code)
                if raw:
                    res = json.loads(raw) if isinstance(raw, str) else raw
                    if isinstance(res, dict):
                        if not res.get("ok"):
                            return f"Hata (Canlı Önizleme UI): {res.get('error', 'Etkileşim başarısız')}"
                        return (
                            f"✓ Canlı UI Etkileşimi Başarılı ({res.get('action')} -> '{res.get('selector')}'):\n"
                            f"- Öğe: <{res.get('tag')}> | Görünür: {res.get('visible')} ({res.get('size')})\n"
                            f"- Önce: {res.get('before') or '(boş)'}\n"
                            f"- Sonra: {res.get('after') or '(boş)'}\n"
                            f"- HTML: {res.get('html_snippet')}"
                        )
            except Exception:
                pass

        return (
            f"✓ UI Etkileşim Simülasyonu (Statik Yedek: {act} -> '{sel}'): "
            f"{self.inspect_preview_dom()}"
        )

    def check_errors(self):
        issues = ProjectDiagnosticsEngine.audit_entire_project(self.workspace_dir)
        dom_rep = self.inspect_preview_dom()
        rt_errs = list(dict.fromkeys(self.runtime_errors or []))

        parts = []
        if issues:
            err_lines = [f"- {iss['file']} (Satır {iss['line']}): {iss['message']}" for iss in issues]
            parts.append(f"⚠️ Statik Sentaks Sorunları ({len(issues)} adet):\n" + "\n".join(err_lines))
        if rt_errs:
            rt_lines = [f"- {e}" for e in rt_errs[:15]]
            parts.append(f"🔴 Canlı Önizleme Konsol / Çalışma Zamanı Hataları ({len(rt_errs)} adet):\n" + "\n".join(rt_lines))

        if not parts and "KIRIK YEREL BAĞLANTILAR" not in dom_rep:
            return (
                "✓ Statik sentaks ve bağlantı denetiminde hata yok.\n"
                "ℹ️ Not: Bu araç yalnızca statik sözdizimi ve kırık yerel bağlantıları tarar; "
                "oyun/uygulama mantığı, fizik, 3D sahne/kamera veya görsel davranış hatalarını tespit ETMEZ. "
                "Kullanıcı bir hata bildirdiyse ilgili kodu inceleyip doğrudan `edit_file` ile düzelt.\n"
                f"{dom_rep}"
            )
        return "\n\n".join(parts + [dom_rep])

    def verify_project_completeness(self):
        score = 100
        issues = []
        warnings = []

        all_files = []
        for root, dirs, files in os.walk(self.workspace_dir):
            dirs[:] = sorted(d for d in dirs if d not in _WALK_IGNORED_DIRS_BASIC)
            for f in files:
                all_files.append(os.path.join(root, f))

        if not all_files:
            return "❌ Tamlık Puanı: 0/100 — Projede henüz hiçbir dosya oluşturulmamış!"

        diag_issues = ProjectDiagnosticsEngine.audit_entire_project(self.workspace_dir)
        for d in diag_issues:
            issues.append(f"Sentaks Hatası ({d['file']}:{d['line']}): {d['message']}")
            score -= 15

        for fp in all_files:
            rel = os.path.relpath(fp, self.workspace_dir)
            sz = os.path.getsize(fp)
            if sz == 0:
                issues.append(f"Boş Dosya: '{rel}' oluşturuldu fakat içi tamamen boş (0 byte)!")
                score -= 20
                continue

            if fp.endswith((".html", ".css", ".js", ".py", ".cpp", ".c", ".ino", ".tsx", ".ts", ".php")):
                try:
                    with open(fp, "r", encoding="utf-8", errors="replace") as f:
                        content = f.read()
                    if re.search(r'(?://|/\*|<!--|#)\s*(?:TODO|FIXME|rest of code|devamı gelecek)', content, re.I):
                        warnings.append(f"Eksik Kod Notu: '{rel}' içinde tamamlanmamış TODO/placeholder yorumu var.")
                        score -= 10

                    if fp.endswith((".html", ".htm", ".php")):
                        links = re.findall(r'(?:href|src)=["\']([^"\'#?]+)["\']', content, re.I)
                        for lnk in links:
                            if self._is_external_or_dynamic_link(lnk):
                                continue
                            if "." not in os.path.basename(lnk.rstrip("/")):
                                continue
                            t1 = os.path.normpath(os.path.join(os.path.dirname(fp), lnk.lstrip("/")))
                            t2 = os.path.normpath(os.path.join(self.workspace_dir, lnk.lstrip("/")))
                            if not os.path.exists(t1) and not os.path.exists(t2):
                                issues.append(f"Eksik Hedef Dosya: '{rel}' içinde '{lnk}' bağlantısı var fakat bu dosya henüz oluşturulmamış!")
                                score -= 15
                except Exception:
                    pass

        score = max(0, min(100, score))
        status = "✅ PROJE TAMAMLANDI" if (score >= 85 and not issues) else "⚠️ EKSİKLER VAR (Tamamlanması Gerekiyor)"
        out = [f"🛡️ Proje Tamlık ve Kalite Raporu: {score}/100 ({status}) — Toplam {len(all_files)} dosya"]
        if issues:
            out.append("\n[KRİTİK EKSİKLER]:\n" + "\n".join(f"  ❌ {x}" for x in issues[:12]))
        if warnings:
            out.append("\n[UYARILAR]:\n" + "\n".join(f"  ⚠️ {x}" for x in warnings[:8]))
        if not issues and not warnings:
            out.append("  ✓ Tüm sayfalar, bağlantılar ve kod blokları eksiksiz doğrulandı.")
        return "\n".join(out)

    def resolve_missing_assets_and_icons(self, action="fix"):
        repaired = []
        for root, dirs, files in os.walk(self.workspace_dir):
            dirs[:] = sorted(d for d in dirs if d not in _WALK_IGNORED_DIRS_BASIC)
            for f in files:
                if f.endswith((".html", ".htm", ".css")):
                    fp = os.path.join(root, f)
                    try:
                        with open(fp, "r", encoding="utf-8", errors="replace") as fo:
                            content = fo.read()
                        imgs = re.findall(r'<img[^>]+src=["\']([^"\'#?]+)', content, re.I)
                        for img_src in imgs:
                            if self._is_external_or_dynamic_link(img_src):
                                continue
                            target_img = os.path.normpath(os.path.join(os.path.dirname(fp), img_src.lstrip("/")))
                            if not os.path.exists(target_img):
                                if action == "fix":
                                    rel_img = os.path.relpath(target_img, self.workspace_dir)
                                    q_name = os.path.splitext(os.path.basename(img_src))[0].replace("-", " ").replace("_", " ")
                                    self.search_and_download_image(q_name, rel_img)
                                    repaired.append(rel_img)
                                else:
                                    repaired.append(f"Eksik görsel: {img_src}")
                    except Exception:
                        pass

        if not repaired:
            return "✓ Eksik görsel veya kırık medya kaynağı bulunamadı."
        return f"✓ Otomatik onarılan/indirilen kaynaklar ({len(repaired)} adet): {', '.join(repaired)}"

    def audit_workspace_files(self, action="clean"):
        removed = []
        for root, dirs, files in os.walk(self.workspace_dir):
            dirs[:] = sorted(d for d in dirs if d not in _WALK_IGNORED_DIRS_BASIC)
            for f in files:
                fp = os.path.join(root, f)
                rel = os.path.relpath(fp, self.workspace_dir)
                is_draft = any(k in f.lower() for k in ("scratchpad", "draft_", "temp_"))
                if is_draft or (os.path.getsize(fp) == 0 and "." not in f):
                    if action == "clean":
                        try:
                            os.remove(fp)
                            removed.append(rel)
                        except Exception:
                            pass
                    else:
                        removed.append(rel)
        return f"🧹 Temizlenen artık/taslak dosyalar: {', '.join(removed)}" if removed else "✨ Proje dosya ağacı tertemiz."

    # =========================================================================
    # 4. DERLEME, TERMİNAL, ARDUINO/DONANIM VE GİT ARAÇLARI
    # =========================================================================
    def get_system_compilers(self):
        tools_to_check = ["python3", "gcc", "g++", "node", "npm", "php", "rustc", "cargo", "go", "make", "arduino-cli", "pio", "git", "ffmpeg"]
        found = []
        for t in tools_to_check:
            p = find_php_binary() if t == "php" else shutil.which(t)
            if p:
                tag = " (embedded)" if (t == "php" and is_embedded_php_path(p)) else ""
                found.append(f"✓ {t}{tag}: {p}")
            else:
                found.append(f"✗ {t}: kurulu değil")

        serial_ports = glob.glob("/dev/ttyUSB*") + glob.glob("/dev/ttyACM*")
        ports_str = ", ".join(serial_ports) if serial_ports else "Bağlı USB/Seri cihaz algılanmadı"
        return "🛠️ [Sistem Derleyicileri]:\n" + "\n".join(found) + f"\n\n🔌 [Donanım / Seri Portlar]: {ports_str}"

    def _emit_terminal_preview(self, text):
        if self.terminal_callback:
            try:
                single_line_preview = " ".join(l.strip() for l in str(text).splitlines() if l.strip())
                if len(single_line_preview) > 110:
                    single_line_preview = single_line_preview[:107] + "..."
                self.terminal_callback(f"# [AI]: {single_line_preview}\n")
            except Exception:
                pass

    def _run_argv(self, argv, timeout=45):
        preview = " ".join(shlex.quote(str(a)) for a in argv)
        self._emit_terminal_preview(preview)
        try:
            res = subprocess.run(
                [str(a) for a in argv],
                shell=False,
                capture_output=True,
                text=True,
                cwd=self.workspace_dir,
                env=clean_subprocess_env(strip_ide_venv=True, project_dir=self.workspace_dir),
                timeout=timeout,
            )
            out = (res.stdout or "") + ("\n" + res.stderr if res.stderr else "")
            out = out.strip() or "(Komut tamamlandı, çıktı yok)"
            return f"Çıkış Kodu ({res.returncode}):\n{out[:3000]}"
        except FileNotFoundError:
            return f"Hata: '{argv[0]}' komutu sistemde bulunamadı."
        except subprocess.TimeoutExpired:
            return "Hata: Komut zaman aşımına uğradı."
        except Exception as e:
            return f"Komut hatası: {str(e)}"

    def git_operation(self, action="status", message="AI Builder checkpoint"):
        act = (action or "status").lower().strip()
        clean_msg = str(message or "AI Builder checkpoint").strip() or "AI Builder checkpoint"
        if act == "init":
            r1 = self._run_argv(["git", "init"])
            if "Hata:" in r1:
                return r1
            self._run_argv(["git", "add", "-A"])
            return self._run_argv(["git", "commit", "-m", "Initial commit"])
        elif act == "commit":
            self._run_argv(["git", "add", "-A"])
            return self._run_argv(["git", "commit", "-m", clean_msg])
        elif act == "diff":
            return self._run_argv(["git", "diff", "--stat"])
        return self._run_argv(["git", "status", "-s"])

    def execute_command(self, command):
        clean_cmd = re.sub(r'cd\s+["\']?active-project["\']?\s*(&&|;)\s*', '', str(command), flags=re.I)
        clean_cmd = re.sub(r'active-project/', '', clean_cmd).strip()

        for pattern in DANGEROUS_COMMAND_PATTERNS:
            if re.search(pattern, clean_cmd):
                return f"Hata (Güvenlik Kalkanı): Bu komut ('{clean_cmd}') sistem riski nedeniyle engellendi."

        if not settings.get("agent_auto_execute", True):
            if self.command_confirm_callback:
                approved = bool(self.command_confirm_callback("execute_command", clean_cmd))
                if not approved:
                    return f"Hata (Kullanıcı Reddi): '{clean_cmd}' komutunun çalıştırılması kullanıcı tarafından reddedildi."
            else:
                return (
                    f"Hata (İzin Gerekli): Otomatik komut çalıştırma kapalı (`agent_auto_execute=False`). "
                    f"Kullanıcıdan bu komutu onaylamasını veya terminalde çalıştırmasını isteyin: `{clean_cmd}`"
                )

        self._emit_terminal_preview(clean_cmd)

        is_bg = clean_cmd.rstrip().endswith("&")
        bg_inner = clean_cmd.rstrip()[:-1].rstrip() if is_bg else clean_cmd
        exec_cmd = f"nohup {bg_inner} >/dev/null 2>&1 &" if is_bg else clean_cmd

        try:
            res = subprocess.run(
                exec_cmd,
                shell=True,
                capture_output=not is_bg,
                text=True,
                cwd=self.workspace_dir,
                env=clean_subprocess_env(strip_ide_venv=True, project_dir=self.workspace_dir),
                timeout=10 if is_bg else 45
            )
            if is_bg:
                return f"✓ Komut arka planda başlatıldı: {clean_cmd}"
            out = (res.stdout or "") + ("\n" + res.stderr if res.stderr else "")
            out = out.strip() or "(Komut tamamlandı, çıktı yok)"
            return f"Çıkış Kodu ({res.returncode}):\n{out[:3000]}"
        except subprocess.TimeoutExpired:
            return "Hata: Komut zaman aşımına uğradı."
        except Exception as e:
            return f"Komut hatası: {str(e)}"

    def _pick_pip_argv(self):
        for cand in (
            os.path.join(self.workspace_dir, "venv", "bin", "python"),
            os.path.join(self.workspace_dir, ".venv", "bin", "python"),
            os.path.join(self.workspace_dir, "env", "bin", "python"),
        ):
            if os.path.isfile(cand) and os.access(cand, os.X_OK):
                return [cand, "-m", "pip", "install"]
        sys_py = shutil.which("python3")
        if sys_py:
            return [sys_py, "-m", "pip", "install"]
        return ["pip", "install"]

    def install_package(self, package_name, manager="pip"):
        pkg = str(package_name or "").strip()
        if (
            not pkg
            or pkg.startswith("-")
            or SHELL_META_RE.search(pkg)
            or not _VALID_PKG_RE.match(pkg)
        ):
            return f"Hata (Güvenlik Kalkanı): Geçersiz paket adı: '{package_name}'"

        mgr = (manager or "pip").lower().strip()
        if mgr == "pip":
            argv = self._pick_pip_argv() + [pkg]
        elif mgr == "npm":
            argv = ["npm", "install", pkg]
        elif mgr == "cargo":
            argv = ["cargo", "add", pkg]
        elif mgr == "arduino":
            argv = ["arduino-cli", "lib", "install", pkg]
        else:
            argv = self._pick_pip_argv() + [pkg]

        if not settings.get("agent_allow_pip", True):
            cmd_preview = " ".join(argv)
            if self.command_confirm_callback:
                approved = bool(self.command_confirm_callback("install_package", cmd_preview))
                if not approved:
                    return f"Hata (Kullanıcı Reddi): '{pkg}' paket kurulumu kullanıcı tarafından reddedildi."
            else:
                return (
                    f"Hata (İzin Gerekli): Otomatik paket kurulumu ayarlardan kapalı (`agent_allow_pip=False`). "
                    f"Kullanıcıdan paketi manuel kurmasını isteyin: `{cmd_preview}`"
                )

        return self._run_argv(argv, timeout=120)

    def run_syntax_check(self, file_path):
        full_path = self._resolve_path(file_path)
        if not os.path.exists(full_path):
            return f"Hata: '{file_path}' bulunamadı."

        issues = ProjectDiagnosticsEngine.audit_file(full_path)
        if not issues:
            return f"✓ {os.path.basename(file_path)}: Sentaks ve yapı denetimi HATASIZ."
        return "❌ Sentaks Sorunları:\n" + "\n".join(f"- Satır {i['line']}: {i['message']}" for i in issues)

    def inspect_project_environment(self):
        """Projenin çalışma ortamını, Python/Node bağımlılık durumunu, kurulu derleyicileri ve ekran/GPU bilgisini özetler."""
        from core.native_preview import _pick_python_executable, detect_native_gui_project

        lines = ["🔎 [Proje Ortamı & Bağımlılık Denetimi]:"]
        native_spec = detect_native_gui_project(self.workspace_dir)
        if native_spec:
            lines.append(f"- Algılanan Native GUI: {native_spec.get('label')} (giriş: {native_spec.get('entry')})")

        py_bin = _pick_python_executable(self.workspace_dir)
        env = clean_subprocess_env(strip_ide_venv=True, project_dir=self.workspace_dir)
        py_ver = ""
        try:
            r = subprocess.run([py_bin, "--version"], capture_output=True, text=True, timeout=4, env=env)
            py_ver = (r.stdout or r.stderr or "").strip()
        except Exception:
            pass
        has_local_venv = any(
            os.path.isfile(os.path.join(self.workspace_dir, p))
            for p in ("venv/bin/python", ".venv/bin/python", "env/bin/python")
        )
        lines.append(f"- Python: {py_bin} ({py_ver or 'bilinmiyor'}) | Proje venv: {'EVET' if has_local_venv else 'YOK (sistem Python)'}")

        # requirements.txt içindeki paketlerin kurulu/eksik kontrolü
        req_file = os.path.join(self.workspace_dir, "requirements.txt")
        if os.path.isfile(req_file):
            req_pkgs = []
            try:
                with open(req_file, "r", encoding="utf-8", errors="replace") as rf:
                    for raw_l in rf:
                        s = raw_l.split("#", 1)[0].strip()
                        if not s or s.startswith("-"):
                            continue
                        pkg_name = re.split(r'[<>=!~;\[\s]', s, maxsplit=1)[0].strip()
                        if pkg_name:
                            req_pkgs.append(pkg_name)
            except Exception:
                pass
            if req_pkgs:
                probe_code = (
                    "import importlib.metadata as m, json, sys\n"
                    "out = {}\n"
                    "for p in sys.argv[1:]:\n"
                    "    try: out[p] = m.version(p)\n"
                    "    except Exception: out[p] = None\n"
                    "print(json.dumps(out))\n"
                )
                try:
                    pr = subprocess.run(
                        [py_bin, "-c", probe_code] + req_pkgs[:30],
                        capture_output=True, text=True, timeout=6, env=env,
                    )
                    if pr.returncode == 0 and pr.stdout.strip():
                        status_map = json.loads(pr.stdout.strip())
                        ok_list = [f"{k}=={v}" for k, v in status_map.items() if v]
                        miss_list = [k for k, v in status_map.items() if not v]
                        if ok_list:
                            lines.append(f"- Kurulu Python paketleri: {', '.join(ok_list)}")
                        if miss_list:
                            lines.append(f"- ❌ EKSİK Python paketleri (requirements.txt): {', '.join(miss_list)}")
                except Exception:
                    lines.append(f"- requirements.txt paketleri: {', '.join(req_pkgs[:20])}")

        # Node.js / package.json kontrolü
        pkg_json = os.path.join(self.workspace_dir, "package.json")
        if os.path.isfile(pkg_json):
            has_nm = os.path.isdir(os.path.join(self.workspace_dir, "node_modules"))
            try:
                with open(pkg_json, "r", encoding="utf-8", errors="replace") as pf:
                    pj = json.load(pf)
                deps = list((pj.get("dependencies") or {}).keys())
                dev_deps = list((pj.get("devDependencies") or {}).keys())
                lines.append(
                    f"- package.json: {len(deps)} dep, {len(dev_deps)} devDep | node_modules: {'VAR' if has_nm else 'YOK'}"
                )
            except Exception:
                lines.append(f"- package.json mevcut | node_modules: {'VAR' if has_nm else 'YOK'}")

        # Kurulu araçlar & ekran arka ucu
        tools_avail = []
        for t in ("node", "npm", "gcc", "g++", "rustc", "cargo", "go", "php", "java", "javac", "xvfb-run", "Xvfb", "Xephyr", "ffmpeg"):
            p = find_php_binary() if t == "php" else shutil.which(t)
            if p:
                tools_avail.append(f"{t}(embedded)" if (t == "php" and is_embedded_php_path(p)) else t)
        import sqlite3 as _sq
        lines.append(f"- Gömülü SQLite3: v{_sq.sqlite_version}")
        lines.append(f"- Kurulu sistem araçları: {', '.join(tools_avail) or 'yok'}")
        disp = os.environ.get("DISPLAY") or ""
        wdisp = os.environ.get("WAYLAND_DISPLAY") or ""
        lines.append(f"- Ekran oturumu: DISPLAY={disp or '(yok)'}, WAYLAND={wdisp or '(yok)'}")
        return "\n".join(lines)

    def run_runtime_smoke_test(self, entry_command="", timeout_sec=5):
        """Projeyi izole ortamda (gerekirse Xvfb ile) kısa süreli çalıştırır, çökme/traceback/çıkış kodunu ayrıştırıp döner."""
        from core.native_preview import build_native_project, detect_native_gui_project, terminate_process_group
        from core.project_runner import ProjectRunner

        try:
            dur = max(2.0, min(float(timeout_sec or 5), 15.0))
        except (ValueError, TypeError):
            dur = 5.0

        clean_custom = str(entry_command or "").strip()
        if clean_custom:
            for pattern in DANGEROUS_COMMAND_PATTERNS:
                if re.search(pattern, clean_custom):
                    return f"Hata (Güvenlik Kalkanı): Bu smoke-test komutu ('{clean_custom}') güvenlik nedeniyle engellendi."

        if not settings.get("agent_auto_execute", True):
            label_cmd = clean_custom or "auto-detect smoke test"
            if self.command_confirm_callback:
                if not bool(self.command_confirm_callback("execute_command", f"[smoke-test] {label_cmd}")):
                    return "Hata (Kullanıcı Reddi): Çalıştırma testi kullanıcı tarafından reddedildi."
            else:
                return "Hata (İzin Gerekli): Otomatik komut çalıştırma kapalı (`agent_auto_execute=False`)."

        env = clean_subprocess_env(strip_ide_venv=True, project_dir=self.workspace_dir)
        argv = None
        use_shell = False
        is_gui = False
        cmd_desc = clean_custom

        if clean_custom:
            use_shell = True
        else:
            native_spec = detect_native_gui_project(self.workspace_dir)
            if native_spec:
                is_gui = True
                ok, built_argv, build_out = build_native_project(self.workspace_dir, native_spec)
                if not ok or not built_argv:
                    parsed_b = UniversalErrorParser.extract_errors_from_output(
                        build_out, project_dir=self.workspace_dir, source_tag="BUILD"
                    )
                    err_lines = "\n".join(f"- {e['file']}:{e['line']} {e['message']}" for e in parsed_b[:6]) or build_out[:1200]
                    return f"❌ Smoke Test Derleme Hatası:\n{err_lines}"
                argv = built_argv
                if shutil.which("xvfb-run"):
                    argv = ["xvfb-run", "-a", "-s", "-screen 0 800x600x24"] + argv
                cmd_desc = " ".join(argv)
            else:
                act_type, run_cmd = ProjectRunner.detect_run_action(self.workspace_dir)
                if act_type == "preview":
                    return (
                        "ℹ️ Bu proje statik/web önizleme projesi. Web projelerinde çalışma zamanı doğrulaması için "
                        "`check_errors()`, `inspect_preview_dom()`, `simulate_ui_interaction()` veya `capture_preview_screenshot()` kullan."
                    )
                clean_custom = run_cmd
                use_shell = True
                cmd_desc = run_cmd

        self._emit_terminal_preview(f"[smoke-test {dur:.0f}s] {cmd_desc}")
        proc = None
        timed_out = False
        stdout_txt = ""
        stderr_txt = ""
        rc = 0
        try:
            proc = subprocess.Popen(
                clean_custom if use_shell else argv,
                shell=use_shell,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                cwd=self.workspace_dir,
                env=env,
                start_new_session=True,
            )
            try:
                stdout_txt, stderr_txt = proc.communicate(timeout=dur)
                rc = proc.returncode
            except subprocess.TimeoutExpired:
                timed_out = True
                terminate_process_group(proc)
                try:
                    stdout_txt, stderr_txt = proc.communicate(timeout=1.5)
                except Exception:
                    stdout_txt, stderr_txt = "", ""
                rc = 0
        except FileNotFoundError as e:
            return f"Hata: Çalıştırılacak komut/yorumlayıcı bulunamadı: {str(e)}"
        except Exception as e:
            terminate_process_group(proc)
            return f"Hata (Smoke Test): {str(e)}"

        combined = "\n".join(x for x in (stdout_txt.strip(), stderr_txt.strip()) if x).strip()
        parsed = UniversalErrorParser.extract_errors_from_output(
            combined, project_dir=self.workspace_dir, source_tag="SMOKE_TEST"
        )
        err_items = [p for p in parsed if p["level"] == "error"]

        if rc != 0 or err_items:
            summary_lines = [f"❌ Smoke Test HATA TESPİT ETTİ (Çıkış Kodu: {rc}, Komut: `{cmd_desc}`):"]
            if err_items:
                for it in err_items[:6]:
                    loc = f"{it['file']}:{it['line']} — " if it["file"] else ""
                    summary_lines.append(f"- {loc}{it['message'][:450]}")
            elif combined:
                summary_lines.append(combined[-1500:])
            return "\n".join(summary_lines)

        if timed_out:
            note = "GUI/oyun döngüsü" if is_gui else "uzun süreli süreç"
            tail_out = f"\n[Çıktı Özeti]:\n{combined[:800]}" if combined else ""
            return f"✓ Smoke Test BAŞARILI: Uygulama ({note}) {dur:.1f} saniye boyunca çökmeden çalıştı (`{cmd_desc}`).{tail_out}"

        tail_out = f"\n[Çıktı]:\n{combined[:1200]}" if combined else "\n(Çıktı yok)"
        return f"✓ Smoke Test BAŞARILI: Çıkış Kodu 0 (`{cmd_desc}`).{tail_out}"

    def capture_preview_screenshot(self, note=""):
        """Canlı Web veya Native GUI önizlemesinin ekran görüntüsünü yakalar, siyah/boş ekran analizi yapar ve Vision kanalına ekler."""
        if not self.screenshot_callback:
            return "Hata: Canlı önizleme ekran görüntüsü köprüsü şu an kullanılamıyor (önizleme paneli kapalı olabilir)."
        try:
            snap_path = self.screenshot_callback()
        except Exception as e:
            return f"Hata: Önizleme ekran görüntüsü alınamadı: {str(e)}"

        if not snap_path or not os.path.isfile(snap_path) or os.path.getsize(snap_path) == 0:
            return (
                "Hata: Önizleme ekran görüntüsü yakalanamadı. Önizleme paneli henüz yüklenmemiş veya boş olabilir; "
                "önce projenin çalıştığından emin ol."
            )

        if snap_path not in self.pending_multimodal_files:
            self.pending_multimodal_files.append(snap_path)

        vis_info = self._analyze_image_file(snap_path)
        blank_warning = ""
        try:
            from PyQt6.QtGui import QImage
            qimg = QImage(snap_path)
            if not qimg.isNull():
                small = qimg.scaled(32, 32)
                dark_px = 0
                same_px = 0
                total_px = small.width() * small.height()
                first_rgb = small.pixelColor(0, 0)
                for y in range(small.height()):
                    for x in range(small.width()):
                        c = small.pixelColor(x, y)
                        if c.red() < 22 and c.green() < 22 and c.blue() < 22:
                            dark_px += 1
                        if abs(c.red() - first_rgb.red()) < 8 and abs(c.green() - first_rgb.green()) < 8 and abs(c.blue() - first_rgb.blue()) < 8:
                            same_px += 1
                if total_px > 0:
                    dark_ratio = dark_px / total_px
                    flat_ratio = same_px / total_px
                    if dark_ratio >= 0.94:
                        blank_warning = (
                            f"\n⚠️ GÖRSEL UYARI: Önizleme ekranının %{int(dark_ratio * 100)}'ü tamamen SİYAH görünüyor! "
                            "Muhtemel kamera/ışık/render/başlatma veya boş canvas sorunu var — kodu inceleyip düzelt."
                        )
                    elif flat_ratio >= 0.97:
                        blank_warning = (
                            f"\n⚠️ GÖRSEL UYARI: Önizleme ekranının %{int(flat_ratio * 100)}'ü tek düz renk (boş sahne) görünüyor."
                        )
        except Exception:
            pass

        note_txt = f" ({note})" if note else ""
        if i18n.current_lang == "en":
            warn_en = blank_warning.replace(
                "⚠️ GÖRSEL UYARI: Önizleme ekranının %", "⚠️ VISUAL WARNING: Preview screen is "
            ).replace(
                "'ü tamamen SİYAH görünüyor! Muhtemel kamera/ışık/render/başlatma veya boş canvas sorunu var — kodu inceleyip düzelt.",
                "% pitch BLACK! Likely camera/lighting/render/startup or empty canvas bug — inspect and fix the code."
            ).replace(
                "'ü tek düz renk (boş sahne) görünüyor.", "% uniform flat color (likely empty scene)."
            )
            return f"📸 Live preview screenshot captured and attached to Vision input{note_txt}.\n{vis_info}{warn_en}"
        return (
            f"📸 Canlı Önizleme ekran görüntüsü yakalandı ve Vision kanalına eklendi{note_txt}.\n"
            f"{vis_info}{blank_warning}"
        )

    def create_archive(self, output_path="project-release.zip", source_paths=None, archive_format="auto"):
        """Proje veya seçili dosyaları zip, tar, tar.gz, tar.bz2, tar.xz veya 7z formatında paketler."""
        is_en = (i18n.current_lang == "en")
        full_out = self._resolve_path(output_path)
        rel_sources = None
        if isinstance(source_paths, list) and source_paths:
            rel_sources = []
            for p in source_paths:
                resolved = self._resolve_path(p)
                rel_sources.append(os.path.relpath(resolved, self.workspace_dir))
        elif isinstance(source_paths, str) and source_paths.strip():
            resolved = self._resolve_path(source_paths.strip())
            rel_sources = [os.path.relpath(resolved, self.workspace_dir)]

        try:
            out_abs, count, sz = create_archive_from_paths(
                full_out,
                self.workspace_dir,
                rel_sources=rel_sources,
                archive_format=archive_format,
            )
            rel_out = os.path.relpath(out_abs, self.workspace_dir)
            size_kb = round(sz / 1024, 1)
            if is_en:
                return f"✓ Archive created: {rel_out} ({count} files, {size_kb} KB)."
            return f"✓ Arşiv paketi oluşturuldu: {rel_out} ({count} dosya, {size_kb} KB)."
        except Exception as e:
            return f"Error: {str(e)}" if is_en else f"Hata: {str(e)}"

    def extract_archive(self, archive_path, dest_dir="."):
        """Projedeki zip, tar, tar.gz, tar.bz2, tar.xz, rar, 7z veya gömülü arşivli .bin dosyasını güvenle çıkarır."""
        is_en = (i18n.current_lang == "en")
        full_arc = self._resolve_path(archive_path)
        if not os.path.isfile(full_arc):
            return f"Error: Archive '{archive_path}' not found." if is_en else f"Hata: '{archive_path}' arşivi bulunamadı."

        full_dest = self._resolve_path(dest_dir or ".")
        try:
            extract_archive_into_dir(full_arc, full_dest, flatten_single_root=False)
            rel_dest = os.path.relpath(full_dest, self.workspace_dir)
            if is_en:
                return f"✓ Archive '{os.path.basename(full_arc)}' extracted safely into '{rel_dest}'."
            return f"✓ '{os.path.basename(full_arc)}' arşivi güvenle '{rel_dest}' dizinine çıkarıldı."
        except Exception as e:
            if is_binary_container_file(full_arc):
                try:
                    info = inspect_binary_file(full_arc)
                    if is_en:
                        return (
                            f"ℹ️ '{info['name']}' is not an archive ({info['kind']}, {info['size_bytes']} bytes).\n"
                            f"Hex preview:\n{info['hex_dump']}"
                        )
                    return (
                        f"ℹ️ '{info['name']}' bir arşiv değil ({info['kind']}, {info['size_bytes']} bayt).\n"
                        f"Hex önizleme:\n{info['hex_dump']}"
                    )
                except Exception:
                    pass
            return f"Error: {str(e)}" if is_en else f"Hata: {str(e)}"

    def run_sql_query(self, db_path="database.sqlite", sql_query="", max_rows=50):
        """Yerleşik SQLite3 motoru ile veritabanı oluşturur, SQL sorguları çalıştırır veya mevcut şemayı inceler."""
        is_en = (i18n.current_lang == "en")
        full_db = self._resolve_path(db_path or "database.sqlite")
        rel_db = os.path.relpath(full_db, self.workspace_dir)
        q = str(sql_query or "").strip()

        try:
            if not q or q.upper() in ("SCHEMA", ".TABLES", "SHOW TABLES"):
                if not os.path.isfile(full_db):
                    return (
                        f"Error: SQLite database '{rel_db}' does not exist yet. Provide a CREATE TABLE query to create it."
                        if is_en else
                        f"Hata: '{rel_db}' SQLite veritabanı henüz mevcut değil. Oluşturmak için CREATE TABLE sorgusu gönder."
                    )
                info = inspect_sqlite_database(full_db, sample_rows=3)
                if not info["tables"]:
                    return f"🗄️ {rel_db} (SQLite {info['sqlite_version']}): 0 tables." if is_en else f"🗄️ {rel_db} (SQLite {info['sqlite_version']}): 0 tablo."
                parts = [f"🗄️ [{rel_db} — SQLite v{info['sqlite_version']}, {len(info['tables'])} tables]:"]
                for tbl in info["tables"]:
                    cols = ", ".join(f"{c['name']} {c['type']}{' PK' if c['pk'] else ''}".strip() for c in tbl["columns"])
                    parts.append(f"\n• {tbl['name']} ({tbl['row_count']} rows): {cols}\n{tbl['sample_table']}")
                return "\n".join(parts)

            res = execute_sql_query(full_db, q, max_rows=max(1, min(int(max_rows or 50), 200)))
            hdr = f"✓ SQLite ({rel_db}):" if is_en else f"✓ SQLite ({rel_db}):"
            return f"{hdr}\n{res['formatted']}"
        except Exception as e:
            return f"Error (SQLite): {str(e)}" if is_en else f"Hata (SQLite): {str(e)}"
