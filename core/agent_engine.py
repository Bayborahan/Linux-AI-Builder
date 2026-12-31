import hashlib
import os
import time
import re
import json
import threading
from PyQt6.QtCore import pyqtSignal, QThread
from core.settings_manager import settings
from core.i18n import i18n
from core.tools import ToolRegistry
from core.llm_client import LLMClient
from core.code_parser import HybridCodeParser
from core.diagnostics import ProjectDiagnosticsEngine

ALLOWED_AGENT_TOOLS = frozenset({
    "initialize_project",
    "create_file",
    "read_file",
    "edit_file",
    "multi_edit_file",
    "get_code_outline",
    "delete_file",
    "rename_file",
    "copy_file",
    "list_files",
    "search_code",
    "check_internet_connection",
    "web_search",
    "fetch_web_doc",
    "download_file_from_url",
    "download_google_font",
    "inspect_media_file",
    "search_and_download_image",
    "search_and_download_sound",
    "add_cdn_library",
    "inspect_preview_dom",
    "simulate_ui_interaction",
    "capture_preview_screenshot",
    "check_errors",
    "verify_project_completeness",
    "resolve_missing_assets_and_icons",
    "audit_workspace_files",
    "get_system_compilers",
    "inspect_project_environment",
    "run_runtime_smoke_test",
    "create_archive",
    "extract_archive",
    "run_sql_query",
    "git_operation",
    "execute_command",
    "install_package",
    "run_syntax_check",
})


class AutonomousAgentWorker(QThread):
    chunk_received = pyqtSignal(str)
    turn_text_updated = pyqtSignal(int, str)
    thought_received = pyqtSignal(str)
    thought_finished = pyqtSignal()
    stats_updated = pyqtSignal(int, float)
    context_usage_updated = pyqtSignal(int, int)
    status_changed = pyqtSignal(str)
    stage_updated = pyqtSignal(str, str, str, str, str, str)

    project_dir_changed_signal = pyqtSignal(str, str)
    file_creation_started = pyqtSignal(str)
    live_code_stream_signal = pyqtSignal(str, str)
    live_edit_started_signal = pyqtSignal(str, str)
    live_edit_stream_signal = pyqtSignal(str, str, object)
    file_modified_signal = pyqtSignal(str)
    command_confirm_requested = pyqtSignal(str, str, str)
    preview_js_requested = pyqtSignal(str, str)
    preview_screenshot_requested = pyqtSignal(str)
    terminal_command_requested = pyqtSignal(str)
    error_occurred = pyqtSignal(str)
    agent_finished = pyqtSignal()

    def __init__(self, prompt, workspace_dir=".", terminal_callback=None, attachments=None, history_messages=None, active_editor_file="", enable_ui_bridges=True, preview_errors=None):
        super().__init__()
        self.prompt = prompt
        self.workspace_dir = os.path.abspath(workspace_dir)
        self.terminal_callback = terminal_callback
        self.attachments = attachments or []
        self.history_messages = history_messages or []
        self.active_editor_file = os.path.abspath(active_editor_file) if active_editor_file else ""
        self.preview_errors = [str(e).strip() for e in (preview_errors or []) if str(e).strip()]
        self._pending_lock = threading.Lock()
        self._confirm_events = {}
        self._confirm_results = {}
        self._preview_events = {}
        self._preview_results = {}
        self._screenshot_events = {}
        self._screenshot_results = {}
        effective_term_cb = terminal_callback if terminal_callback is not None else (
            self._emit_terminal_command if enable_ui_bridges else None
        )
        self.registry = ToolRegistry(
            workspace_dir=self.workspace_dir,
            terminal_callback=effective_term_cb,
            workspace_changed_callback=self._on_workspace_dir_changed,
            command_confirm_callback=self._request_command_confirmation if enable_ui_bridges else None,
            preview_js_callback=self._request_preview_js if enable_ui_bridges else None,
            runtime_errors=self.preview_errors,
            screenshot_callback=self._request_preview_screenshot if enable_ui_bridges else None,
        )
        self.is_aborted = False

    def _emit_terminal_command(self, cmd_str):
        self.terminal_command_requested.emit(str(cmd_str))

    def _on_workspace_dir_changed(self, old_dir, new_dir):
        self.workspace_dir = os.path.abspath(new_dir)
        self.project_dir_changed_signal.emit(old_dir, self.workspace_dir)
        # Arayüz iş parçacığının yeni klasöre geçişi tamamlaması için kısa senkronizasyon beklemesi
        time.sleep(0.12)

    def _request_command_confirmation(self, kind, detail):
        if self.is_aborted:
            return False
        req_id = f"cmd_{int(time.time() * 1000)}_{threading.get_ident()}"
        ev = threading.Event()
        with self._pending_lock:
            self._confirm_events[req_id] = ev
            self._confirm_results[req_id] = False
        self.command_confirm_requested.emit(req_id, str(kind), str(detail))
        ev.wait(timeout=120.0)
        with self._pending_lock:
            approved = self._confirm_results.pop(req_id, False)
            self._confirm_events.pop(req_id, None)
        return bool(approved) and not self.is_aborted

    def resolve_command_confirmation(self, req_id, approved):
        with self._pending_lock:
            self._confirm_results[req_id] = bool(approved)
            ev = self._confirm_events.get(req_id)
        if ev:
            ev.set()

    def _request_preview_js(self, js_code):
        if self.is_aborted:
            return None
        req_id = f"js_{int(time.time() * 1000)}_{threading.get_ident()}"
        ev = threading.Event()
        with self._pending_lock:
            self._preview_events[req_id] = ev
            self._preview_results[req_id] = None
        self.preview_js_requested.emit(req_id, str(js_code))
        ev.wait(timeout=4.0)
        with self._pending_lock:
            res = self._preview_results.pop(req_id, None)
            self._preview_events.pop(req_id, None)
        return res

    def resolve_preview_js(self, req_id, result):
        with self._pending_lock:
            self._preview_results[req_id] = result
            ev = self._preview_events.get(req_id)
        if ev:
            ev.set()

    def _request_preview_screenshot(self):
        if self.is_aborted:
            return None
        req_id = f"snap_{int(time.time() * 1000)}_{threading.get_ident()}"
        ev = threading.Event()
        with self._pending_lock:
            self._screenshot_events[req_id] = ev
            self._screenshot_results[req_id] = None
        self.preview_screenshot_requested.emit(req_id)
        ev.wait(timeout=6.0)
        with self._pending_lock:
            res = self._screenshot_results.pop(req_id, None)
            self._screenshot_events.pop(req_id, None)
        return res

    def resolve_preview_screenshot(self, req_id, path):
        with self._pending_lock:
            self._screenshot_results[req_id] = path
            ev = self._screenshot_events.get(req_id)
        if ev:
            ev.set()

    def abort(self):
        self.is_aborted = True
        with self._pending_lock:
            for ev in self._confirm_events.values():
                ev.set()
            for ev in self._preview_events.values():
                ev.set()
            for ev in self._screenshot_events.values():
                ev.set()

    def _collect_workspace_context(self, max_total_chars=None, max_file_chars=60000):
        if not self.workspace_dir or not os.path.exists(self.workspace_dir):
            return "", [], 0

        if max_total_chars is None:
            ctx_limit = int(settings.get("context_limit", 262144) or 262144)
            configured = settings.get("max_context_chars")
            if configured:
                max_total_chars = int(configured)
            else:
                max_total_chars = max(32000, min(280000, int(ctx_limit * 3.8 * 0.55)))

        file_tree = []
        code_snippets = []
        loaded_names = []
        omitted_names = []
        total_chars = 0
        active_file_snippet = ""

        ignored_dirs = {
            ".git", "venv", ".venv", "env", "node_modules", "__pycache__",
            ".snapshots", "dist", "build", "target", ".idea", ".vscode"
        }
        ignored_extensions = {
            ".png", ".jpg", ".jpeg", ".gif", ".ico", ".webp",
            ".mp3", ".wav", ".ogg", ".mp4", ".zip", ".tar", ".gz",
            ".exe", ".bin", ".so", ".dll", ".pyc", ".pyo", ".ttf", ".woff", ".woff2",
            ".pdf", ".db", ".sqlite", ".sqlite3", ".lock", ".map"
        }
        ignored_filenames = {
            "package-lock.json", "yarn.lock", "pnpm-lock.yaml",
            "cargo.lock", "poetry.lock", "composer.lock", "gemfile.lock"
        }

        candidates = []
        for root, dirs, files in os.walk(self.workspace_dir):
            dirs[:] = [d for d in dirs if d not in ignored_dirs]
            for f in sorted(files):
                full_path = os.path.join(root, f)
                rel_path = os.path.relpath(full_path, self.workspace_dir)
                try:
                    size_bytes = os.path.getsize(full_path)
                except OSError:
                    continue
                file_tree.append(f"- {rel_path} ({size_bytes} bytes)")

                f_lower = f.lower()
                _, ext = os.path.splitext(f_lower)
                is_minified = f_lower.endswith((".min.js", ".min.css"))
                if (
                    ext in ignored_extensions
                    or f_lower in ignored_filenames
                    or is_minified
                    or size_bytes == 0
                ):
                    continue

                is_active = bool(self.active_editor_file and os.path.abspath(full_path) == self.active_editor_file)
                priority = 0 if is_active else (
                    1 if f_lower in ("plan.md", "index.html", "main.py", "app.tsx", "app.jsx", "app.js", "package.json", "requirements.txt")
                    else 2
                )
                candidates.append((priority, size_bytes, full_path, rel_path, ext, is_active))

        candidates.sort(key=lambda item: (item[0], item[1], item[3]))

        for _prio, size_bytes, full_path, rel_path, ext, is_active in candidates:
            if total_chars >= max_total_chars and not is_active:
                omitted_names.append(f"{rel_path} ({size_bytes} bytes)")
                continue
            try:
                with open(full_path, "r", encoding="utf-8", errors="replace") as content_file:
                    raw_content = content_file.read(max_file_chars + 1)
                truncated = len(raw_content) > max_file_chars
                if truncated:
                    raw_content = raw_content[:max_file_chars]

                remaining_budget = max_total_chars - total_chars
                if not is_active and len(raw_content) > remaining_budget:
                    if remaining_budget < 2000:
                        omitted_names.append(f"{rel_path} ({size_bytes} bytes)")
                        continue
                    raw_content = raw_content[:remaining_budget]
                    truncated = True

                total_chars += len(raw_content)
                loaded_names.append(rel_path)
                numbered = "\n".join([f"{i+1} | {line}" for i, line in enumerate(raw_content.splitlines())])
                trunc_note = "\n... [TRUNCATED due to context budget — use `read_file` or `search_code` to inspect more]" if truncated else ""
                snippet = f"--- FILE: {rel_path} ({size_bytes} bytes) ---\n```{ext.lstrip('.')}\n{numbered}{trunc_note}\n```"

                if is_active:
                    active_file_snippet = f"\n[🔥 USER'S CURRENTLY ACTIVE FILE IN EDITOR: {rel_path}]\n{snippet}\n"
                else:
                    code_snippets.append(snippet)
            except Exception:
                pass

        proj_name = os.path.basename(self.workspace_dir)
        tree_text = "\n".join(file_tree) if file_tree else "(Directory is empty)"
        all_snippets = (active_file_snippet + "\n" + "\n\n".join(code_snippets)).strip()
        omitted_note = ""
        if omitted_names:
            sample_omitted = ", ".join(omitted_names[:15])
            extra_cnt = f" (+{len(omitted_names) - 15} more)" if len(omitted_names) > 15 else ""
            omitted_note = (
                f"\n[CONTEXT BUDGET NOTE]: {len(omitted_names)} additional file(s) were omitted from inline snippets "
                f"to keep prompt prefill fast: {sample_omitted}{extra_cnt}. Call `read_file(file_path=...)` when needed.\n"
            )
        has_plan = any(n.lower() == "plan.md" for n in loaded_names) or any(
            line.startswith("- plan.md ") for line in file_tree
        )
        proj_lower = proj_name.lower()
        needs_init_folder = any(proj_lower.startswith(p) for p in ("workspace-pending", "merhaba-", "selam-", "bana-", "new-project"))

        init_folder_directive = (
            "\n[MANDATORY STEP 0 — INITIALIZE PROJECT FOLDER NAME!]:\n"
            f"The current directory name (`{proj_name}`) is a temporary placeholder! "
            "Your VERY FIRST tool call MUST be `initialize_project(project_name=\"<meaningful-kebab-case-name>\", project_type=\"...\")` "
            "to give this project a logical folder name matching its topic, followed immediately by `create_file(file_path=\"plan.md\", ...)`!\n"
            if needs_init_folder else ""
        )

        plan_directive = (
            "[MANDATORY FIRST ACTION — CREATE plan.md FIRST!]:\n"
            "This project does NOT have a `plan.md` file yet! Your VERY FIRST tool call (after `initialize_project` if needed) MUST be "
            "`create_file(file_path=\"plan.md\", content=\"# Project Architecture & Roadmap\\n\\n- [ ] ...\")`. "
            "Immediately after creating `plan.md`, continue invoking `create_file` to build all project source files!"
            if not has_plan else
            "[ROADMAP SYNC DIRECTIVE]:\n"
            "`plan.md` exists in the workspace. Adhere to its architecture and update `- [ ]` tasks to `- [x]` via `edit_file` as you complete them."
        )

        preview_err_note = ""
        if self.preview_errors:
            unique_errs = list(dict.fromkeys(self.preview_errors))[:12]
            preview_err_note = (
                "\n[LIVE PREVIEW CONSOLE / RUNTIME ERRORS CURRENTLY ACTIVE]:\n"
                + "\n".join(f"- {err}" for err in unique_errs)
                + "\n"
            )

        context_text = f"""
### ACTIVE PROJECT FULL CODEBASE & FILES ###
- Project Name: {proj_name}
- Root Directory: {self.workspace_dir}
- Loaded Files Count: {len(loaded_names)}
- Total Code Volume: {total_chars} chars (~{int(total_chars / 3.8)} tokens)

[COMPLETE FILE TREE]:
{tree_text}

[COMPLETE SOURCE CODE CONTENTS (WITH LINE NUMBERS)]:
{all_snippets}
{omitted_note}{preview_err_note}{init_folder_directive}
{plan_directive}

[ARCHITECTURAL EXECUTION DIRECTIVE]:
All loaded project files are already shown above. Do NOT waste turns re-reading files already displayed above.
- Call `create_file` to create new files. Always output `"file_path"` FIRST, then `"content"`.
- Call `edit_file` to surgically update existing files. Always output `"file_path"` FIRST, then `"search_string"`, then `"replace_string"`.
- NEVER claim a bug is fixed or files were modified unless you actually invoked `edit_file`/`create_file` and received a `✓` confirmation in this run.
- When the user reports a runtime, logic, physics, rendering, or UI bug, do NOT dismiss it just because `check_errors` reports 0 syntax errors — inspect the relevant source code above and fix the root cause with `edit_file`.
- Proactively call `download_google_font`, `search_and_download_image`, `search_and_download_sound`, and `add_cdn_library` whenever external fonts, images, sounds, or libraries are needed!
"""
        return context_text, loaded_names, total_chars

    def _format_action_title(self, tool_name, args):
        fpath = (
            args.get("file_path")
            or args.get("path")
            or args.get("filename")
            or args.get("save_path")
            or args.get("target_path")
            or args.get("old_path")
            or args.get("source_path")
            or ""
        )
        fname = os.path.basename(fpath) if fpath else ""

        if tool_name == "initialize_project":
            p_slug = str(args.get("project_name") or args.get("title") or "project")
            p_type = str(args.get("project_type") or "app")
            return i18n.t("agent_action_init_proj").replace("{proj}", p_slug).replace("{ptype}", p_type), ""
        elif tool_name == "create_file":
            return i18n.t("agent_action_create").replace("{fname}", fname), fpath
        elif tool_name == "edit_file":
            return i18n.t("agent_action_edit").replace("{fname}", fname), fpath
        elif tool_name == "multi_edit_file":
            n_edits = len(args.get("edits") or []) if isinstance(args.get("edits"), list) else 0
            return i18n.t("agent_action_multi_edit").replace("{fname}", fname or "file").replace("{count}", str(n_edits)), fpath
        elif tool_name == "get_code_outline":
            if fname:
                return i18n.t("agent_action_outline_file").replace("{fname}", fname), fpath
            return i18n.t("agent_action_outline_proj"), ""
        elif tool_name == "capture_preview_screenshot":
            return i18n.t("agent_action_screenshot"), ""
        elif tool_name == "inspect_project_environment":
            return i18n.t("agent_action_env"), ""
        elif tool_name == "run_runtime_smoke_test":
            return i18n.t("agent_action_smoke_test"), ""
        elif tool_name == "create_archive":
            out_name = os.path.basename(str(args.get("output_path", "archive.zip")))
            return i18n.t("agent_action_create_archive").replace("{fname}", out_name), str(args.get("output_path", ""))
        elif tool_name == "extract_archive":
            arc_name = os.path.basename(str(args.get("archive_path", "archive")))
            return i18n.t("agent_action_extract_archive").replace("{fname}", arc_name), str(args.get("archive_path", ""))
        elif tool_name == "run_sql_query":
            db_name = os.path.basename(str(args.get("db_path", "database.sqlite")))
            return i18n.t("agent_action_sql").replace("{db}", db_name), str(args.get("db_path", ""))
        elif tool_name == "read_file":
            return i18n.t("agent_action_read").replace("{fname}", fname), fpath
        elif tool_name == "delete_file":
            return i18n.t("agent_action_delete").replace("{fname}", fname), fpath
        elif tool_name == "rename_file":
            new_p = os.path.basename(args.get("new_path", ""))
            return i18n.t("agent_action_rename").replace("{fname}", fname).replace("{new_p}", new_p), args.get("new_path", fpath)
        elif tool_name == "copy_file":
            dst_p = os.path.basename(args.get("dest_path", ""))
            return i18n.t("agent_action_copy").replace("{fname}", fname).replace("{dst_p}", dst_p), args.get("dest_path", fpath)
        elif tool_name == "list_files":
            return i18n.t("agent_action_list"), ""
        elif tool_name == "search_code":
            q = str(args.get("query", ""))[:30]
            return i18n.t("agent_action_search").replace("{q}", q), ""
        elif tool_name == "download_google_font":
            fn = str(args.get("font_name", "Font"))
            return i18n.t("agent_action_font").replace("{fn}", fn), ""
        elif tool_name == "search_and_download_image":
            q = str(args.get("query", ""))[:25]
            return i18n.t("agent_action_image").replace("{q}", q), fpath
        elif tool_name == "search_and_download_sound":
            q = str(args.get("query", ""))[:25]
            return i18n.t("agent_action_sound").replace("{q}", q), fpath
        elif tool_name == "inspect_media_file":
            return i18n.t("agent_action_inspect_media").replace("{fname}", fname), fpath
        elif tool_name == "download_file_from_url":
            return i18n.t("agent_action_download").replace("{fname}", fname), fpath
        elif tool_name == "add_cdn_library":
            lib = str(args.get("library_name", "CDN"))
            return i18n.t("agent_action_cdn").replace("{lib}", lib), "index.html"
        elif tool_name == "web_search":
            q = str(args.get("query", ""))[:30]
            return i18n.t("agent_action_web_search").replace("{q}", q), ""
        elif tool_name == "fetch_web_doc":
            u = str(args.get("url", ""))[:35]
            return i18n.t("agent_action_web_doc").replace("{u}", u), ""
        elif tool_name == "inspect_preview_dom":
            return i18n.t("agent_action_dom"), ""
        elif tool_name == "simulate_ui_interaction":
            act = f"{args.get('action', 'click')} ({args.get('selector', '')})"
            return i18n.t("agent_action_sim_ui").replace("{act}", act), ""
        elif tool_name == "check_errors":
            return i18n.t("agent_action_check_err"), ""
        elif tool_name == "verify_project_completeness":
            return i18n.t("agent_action_verify"), ""
        elif tool_name == "resolve_missing_assets_and_icons":
            return i18n.t("agent_action_assets"), ""
        elif tool_name == "audit_workspace_files":
            return i18n.t("agent_action_audit"), ""
        elif tool_name == "execute_command":
            cmd_sub = str(args.get('command', ''))[:36]
            return i18n.t("agent_action_command").replace("{cmd}", cmd_sub), ""
        elif tool_name == "install_package":
            pkg = str(args.get('package_name', ''))
            return i18n.t("agent_action_install").replace("{pkg}", pkg), ""
        elif tool_name == "run_syntax_check":
            return i18n.t("agent_action_syntax").replace("{fname}", fname), fpath
        elif tool_name == "get_system_compilers":
            return i18n.t("agent_action_compilers"), ""
        elif tool_name == "git_operation":
            act = str(args.get("action", "status"))
            return i18n.t("agent_action_git").replace("{act}", act), ""
        return i18n.t("agent_action_default").replace("{tool}", tool_name), fpath

    def _paced_stream_create_file(self, norm_fp, full_content, step_key, human_title, start_from_line=0):
        """
        Kodları editöre satır satır canlı olarak akıtır (SCI_APPENDTEXT ile sıfır takılma).
        Sunucu (LM Studio/Ollama) çıktıyı tamponlayıp tek pakette gönderse bile
        toplam ~0.4 - 1.0 saniyelik düşük gecikmeli pürüzsüz bir akış sunar.
        """
        if start_from_line <= 0:
            self.file_creation_started.emit(norm_fp)
            time.sleep(0.03)

        lines = full_content.replace("\r\n", "\n").splitlines()
        total_lines = len(lines)
        if total_lines <= 2:
            self.live_code_stream_signal.emit(norm_fp, full_content)
            time.sleep(0.03)
            return

        start_line = max(0, min(start_from_line, total_lines))
        remaining = total_lines - start_line
        if remaining <= 0:
            self.live_code_stream_signal.emit(norm_fp, full_content)
            return

        if remaining <= 35:
            chunk_size = 1
            sleep_sec = 0.018
        else:
            target_steps = min(44, max(20, remaining // 3))
            chunk_size = max(1, (remaining + target_steps - 1) // target_steps)
            sleep_sec = 0.022

        cur = start_line
        while cur < total_lines and not self.is_aborted:
            cur = min(total_lines, cur + chunk_size)
            partial_text = full_content if cur >= total_lines else "\n".join(lines[:cur])
            detail_txt = i18n.t("tool_live_writing").replace("{cur}", str(cur)).replace("{total}", str(total_lines))
            self.stage_updated.emit(step_key, "tool", human_title, detail_txt, "running", norm_fp)
            self.status_changed.emit(f"✍️ {norm_fp} ({cur}/{total_lines})")
            self.live_code_stream_signal.emit(norm_fp, partial_text)
            time.sleep(sleep_sec)

    def _paced_stream_edit_file(self, norm_fp, search_str, replace_str, step_key, human_title, start_from_line=0):
        """
        Cerrahi düzenlemede (edit_file) önce hedef satırlara sıçrayıp eski kodu KIRMIZI işaretler,
        ardından yeni satırları satır satır YEŞİL olarak yazar.
        """
        if start_from_line <= 0:
            self.live_edit_started_signal.emit(norm_fp, search_str)
            self.live_edit_stream_signal.emit(norm_fp, search_str, None)
            time.sleep(0.18)

        rep_lines = (replace_str or "").replace("\r\n", "\n").splitlines()
        total_rep = len(rep_lines)
        if total_rep <= 1:
            self.live_edit_stream_signal.emit(norm_fp, search_str, replace_str)
            time.sleep(0.08)
            return

        start_line = max(0, min(start_from_line, total_rep))
        remaining = total_rep - start_line
        if remaining <= 0:
            self.live_edit_stream_signal.emit(norm_fp, search_str, replace_str)
            return

        if remaining <= 25:
            chunk_size = 1
            sleep_sec = 0.022
        else:
            target_steps = min(34, max(12, remaining // 2))
            chunk_size = max(1, (remaining + target_steps - 1) // target_steps)
            sleep_sec = 0.024

        cur = start_line
        while cur < total_rep and not self.is_aborted:
            cur = min(total_rep, cur + chunk_size)
            partial_rep = replace_str if cur >= total_rep else "\n".join(rep_lines[:cur])
            detail_txt = i18n.t("tool_live_diff").replace("{cur}", str(cur)).replace("{total}", str(total_rep))
            self.stage_updated.emit(step_key, "tool", human_title, detail_txt, "running", norm_fp)
            self.status_changed.emit(f"⚡ {norm_fp} ({cur}/{total_rep})")
            self.live_edit_stream_signal.emit(norm_fp, search_str, partial_rep)
            time.sleep(sleep_sec)

    @staticmethod
    def _detect_unexecuted_claim(response_text, action_counter, file_write_count):
        """Araç çağırmadan aksiyon niyeti, sahte 'düzelttim' iddiası veya sohbete kod dökümünü yakalar.

        Dönüş: '' (sorun yok), 'intent', 'false_fix', veya 'code_dump'.
        """
        text = str(response_text or "")
        text_lower = text.lower()
        if not text_lower.strip():
            return ""

        if file_write_count == 0:
            # Sohbete doğrudan kod bloğu yazıp dosya aracını çağırmadıysa yakala
            if "```" in text and re.search(r'```[a-zA-Z0-9_+-]*\n[\s\S]{40,}```', text):
                return "code_dump"

            # Dosya yazmadan geçmiş zamanlı 'düzelttim / güncellendi / fixed' iddiası
            false_fix_patterns = [
                r'\bdüzeltti[mnk]?\b', r'\bdüzeltildi\b', r'\bdüzeltilmiştir\b',
                r'\bgüncelledi[mnk]?\b', r'\bgüncellendi\b', r'\bgüncellenmiştir\b',
                r'\bdeğiştirdi[mnk]?\b', r'\bdeğiştirildi\b',
                r'\bekledi[mnk]?\b', r'\beklendi\b',
                r'\buyguladı[mnk]?\b', r'\buygulandı\b',
                r'\bçözdü[mnk]?\b', r'\bçözüldü\b', r'\bonarıldı\b', r'\byeniden yazıldı\b',
                r'\b(?:i(?:\'ve| have)?\s+)?(?:fixed|resolved|updated|modified|patched|applied the fix|made the changes?)\b',
                r'\b(?:has|have)\s+been\s+(?:fixed|resolved|updated|modified|applied)\b',
            ]
            # "düzeltilmedi / değiştirilmedi / not fixed" gibi olumsuz cümleleri hariç tut
            negated = re.search(r'(?:düzeltilmedi|güncellenmedi|değiştirilmedi|uygulanmadı|not\s+fixed|haven\'t\s+modified|did\s+not\s+modify)', text_lower)
            if not negated and any(re.search(pat, text_lower) for pat in false_fix_patterns):
                return "false_fix"

        if action_counter == 0:
            intent_patterns = [
                r'edit_file', r'create_file', r'initialize_project',
                r'düzenleyece', r'değiştirece', r'güncelleyece',
                r'ekleyece', r'silece', r'yazacağı', r'oluşturaca', r'başlıyorum', r'indiriyor',
                r'\bi(?:\'ll| will)\s+(?:edit|update|fix|create|modify)\b',
            ]
            if any(re.search(pat, text_lower) for pat in intent_patterns):
                return "intent"

        return ""

    def run(self):
        start_wall_time = time.time()
        show_telemetry = settings.get("show_prompt_telemetry", True)
        context_strategy = settings.get("context_strategy", "batch_final_audit")
        cached_system_prompt = None
        final_audit_done = False
        failed_call_counts = {}
        loop_guard_tripped = False

        strategy_directives = {
            "batch_final_audit": (
                "\n[EXECUTION STRATEGY — BATCH GENERATION + FINAL AUDIT (KV-CACHE MODE)]:\n"
                "- After creating `plan.md`, generate all planned project source files smoothly across minimal turns without stopping to re-read files you just created.\n"
                "- Once you finish generating files, an automated full-project audit will verify completeness, links, and syntax.\n"
            ),
            "incremental_sync": (
                "\n[EXECUTION STRATEGY — INCREMENTAL KV-CACHE SYNC]:\n"
                "- Intermediate turns preserve your system prompt for fast KV-Cache reuse. Track your own edits and call `read_file` whenever you need to re-inspect an older file.\n"
            ),
            "full_rescan": ""
        }
        strategy_note = strategy_directives.get(context_strategy, "")

        # 1. STAGE: PROJECT CONTEXT
        self.stage_updated.emit("stage_context_1", "context", i18n.t("stage_ctx_scanning"), i18n.t("stage_ctx_scanning_detail"), "running", "")
        base_system_prompt = settings.get_grounded_system_prompt(self.workspace_dir)
        workspace_context, loaded_files, total_chars = self._collect_workspace_context()

        est_ctx_tokens = int((len(base_system_prompt) + total_chars) / 3.8)
        self.context_usage_updated.emit(est_ctx_tokens, len(loaded_files))

        file_summary = (
            i18n.t("stage_ctx_loaded")
            .replace("{files}", str(len(loaded_files)))
            .replace("{kb}", str(round(total_chars / 1024, 1)))
            .replace("{tok}", f"{est_ctx_tokens:,}")
            if loaded_files else i18n.t("stage_ctx_empty")
        )
        sample_names = ", ".join(loaded_files[:4])
        if len(loaded_files) > 4:
            sample_names += f" (+{len(loaded_files) - 4})"
        self.stage_updated.emit("stage_context_1", "context", file_summary, sample_names, "completed", "")

        # 2. STAGE: MEMORY
        self.stage_updated.emit("stage_memory", "memory", i18n.t("stage_mem_packing"), "", "running", "")
        messages = []
        for h_msg in self.history_messages[-6:]:
            role = h_msg.get("role")
            content = h_msg.get("content", "").strip()
            if role in ("user", "assistant") and content:
                messages.append({"role": role, "content": content})

        if not messages or messages[-1].get("content") != self.prompt:
            messages.append({"role": "user", "content": self.prompt})

        self.stage_updated.emit(
            "stage_memory", "memory",
            i18n.t("stage_mem_ready"),
            i18n.t("stage_mem_ready_detail").replace("{count}", str(len(messages))),
            "completed", ""
        )

        cur_model = settings.get_active_model() or "Model"
        max_turns = int(settings.get("max_agent_turns", 15))
        current_turn = 0
        nudge_attempts = 0
        action_counter = 0
        file_write_count = 0
        last_modified_files = []

        while current_turn < max_turns and not self.is_aborted:
            current_turn += 1
            turn_prefix = i18n.t("stage_turn_prefix").replace("{turn}", str(current_turn)) if current_turn > 1 else ""

            if current_turn == 1:
                cached_system_prompt = base_system_prompt + workspace_context + strategy_note
                system_prompt = cached_system_prompt
            elif context_strategy == "full_rescan":
                ctx_step_id = f"stage_context_{current_turn}"
                self.stage_updated.emit(
                    ctx_step_id, "context",
                    i18n.t("stage_ctx_refreshing").replace("{prefix}", turn_prefix),
                    i18n.t("stage_ctx_refreshing_detail"),
                    "running", ""
                )
                base_system_prompt = settings.get_grounded_system_prompt(self.workspace_dir)
                workspace_context, loaded_files, total_chars = self._collect_workspace_context()
                msg_chars = sum(len(str(m.get("content", ""))) for m in messages)
                est_ctx_tokens = int((len(base_system_prompt) + total_chars + msg_chars) / 3.8)
                self.context_usage_updated.emit(est_ctx_tokens, len(loaded_files))

                mod_info = (
                    i18n.t("stage_updated_files_prefix").replace("{files}", ", ".join(last_modified_files[-3:]))
                    if last_modified_files else ""
                )
                if show_telemetry:
                    self.stage_updated.emit(
                        ctx_step_id, "context",
                        i18n.t("stage_ctx_ready").replace("{prefix}", turn_prefix).replace("{files}", str(len(loaded_files))).replace("{tok}", f"{est_ctx_tokens:,}"),
                        i18n.t("stage_ctx_ready_detail").replace("{mod}", mod_info).replace("{kb}", str(round(total_chars / 1024, 1))),
                        "completed", ""
                    )
                system_prompt = base_system_prompt + workspace_context
            else:
                # KV Cache Koruması: system_prompt sabit kalır, GPU baştan prefill yapmaz
                system_prompt = cached_system_prompt
                if show_telemetry:
                    ctx_step_id = f"stage_context_{current_turn}"
                    mod_info = ", ".join(last_modified_files[-3:]) if last_modified_files else "workspace"
                    self.stage_updated.emit(
                        ctx_step_id, "context",
                        i18n.t("stage_kv_cache_preserved").replace("{prefix}", turn_prefix),
                        i18n.t("stage_kv_cache_detail").replace("{files}", mod_info),
                        "completed", ""
                    )
            msg_chars = sum(len(str(m.get("content", ""))) for m in messages)
            turn_prompt_tokens = int((len(system_prompt) + msg_chars) / 3.8)
            self.context_usage_updated.emit(turn_prompt_tokens, len(loaded_files))

            llm_step_id = f"stage_llm_{current_turn}"
            turn_first_token = False
            turn_thought_emitted = False
            prefill_start = time.time()

            self.stage_updated.emit(
                llm_step_id, "llm",
                i18n.t("stage_llm_reading").replace("{prefix}", turn_prefix).replace("{sec}", "0.0"),
                i18n.t("stage_llm_reading_detail").replace("{tok}", f"{turn_prompt_tokens:,}").replace("{files}", str(len(loaded_files))),
                "running", ""
            )
            self.status_changed.emit(
                i18n.t("status_reading_prompt").replace("{prefix}", turn_prefix).replace("{sec}", "0.0").replace("{tok}", f"{turn_prompt_tokens:,}")
            )

            stop_heartbeat = threading.Event()

            def _prefill_heartbeat(step_id=llm_step_id, t_pref=turn_prefix, p_tok=turn_prompt_tokens, f_cnt=len(loaded_files), p_start=prefill_start, ev=stop_heartbeat):
                while not ev.wait(0.4):
                    if self.is_aborted:
                        break
                    el = round(time.time() - p_start, 1)
                    self.stage_updated.emit(
                        step_id, "llm",
                        i18n.t("stage_llm_reading").replace("{prefix}", t_pref).replace("{sec}", str(el)),
                        i18n.t("stage_llm_reading_detail").replace("{tok}", f"{p_tok:,}").replace("{files}", str(f_cnt)),
                        "running", ""
                    )
                    self.status_changed.emit(
                        i18n.t("status_reading_prompt").replace("{prefix}", t_pref).replace("{sec}", str(el)).replace("{tok}", f"{p_tok:,}")
                    )

            hb_thread = threading.Thread(target=_prefill_heartbeat, daemon=True)
            hb_thread.start()

            accumulated_response = ""
            last_emitted_clean = ""
            live_streaming_file = None
            last_live_emit_time = 0
            completed_native_tool_calls = []
            focused_edit_file = None
            displayed_lines_per_file = {}
            stream_frames_per_file = {}
            pre_executed_init_results = {}
            thought_step_id = f"stage_thought_{current_turn}"

            turn_attachments = list(self.attachments) if current_turn == 1 else []
            if hasattr(self.registry, "pending_multimodal_files") and self.registry.pending_multimodal_files:
                for mf in self.registry.pending_multimodal_files:
                    if mf not in turn_attachments:
                        turn_attachments.append(mf)
                self.registry.pending_multimodal_files.clear()

            stream = LLMClient.stream_chat(
                messages,
                system_prompt=system_prompt,
                attachments=turn_attachments if turn_attachments else None
            )

            for event_type, payload in stream:
                if self.is_aborted:
                    stop_heartbeat.set()
                    break

                if not turn_first_token and event_type in ("thought", "chunk", "tool_delta", "tool_call_completed"):
                    turn_first_token = True
                    stop_heartbeat.set()
                    hb_thread.join(timeout=0.5)
                    ttft_sec = round(time.time() - prefill_start, 1)
                    self.stage_updated.emit(
                        llm_step_id, "llm",
                        i18n.t("stage_llm_done").replace("{prefix}", turn_prefix).replace("{sec}", str(ttft_sec)),
                        i18n.t("stage_llm_done_detail").replace("{tok}", f"{turn_prompt_tokens:,}").replace("{model}", cur_model),
                        "completed", ""
                    )
                    self.status_changed.emit(i18n.t("status_generating").replace("{prefix}", turn_prefix))

                if event_type == "status":
                    if turn_first_token:
                        self.status_changed.emit(payload)

                elif event_type == "thought":
                    if not turn_thought_emitted:
                        turn_thought_emitted = True
                        self.stage_updated.emit(
                            thought_step_id, "thought",
                            i18n.t("stage_thought_running").replace("{prefix}", turn_prefix),
                            i18n.t("stage_thought_running_detail"),
                            "running", ""
                        )
                    self.status_changed.emit(i18n.t("agent_status_reasoning"))
                    self.thought_received.emit(payload)

                elif event_type == "stats":
                    t_count, tps = payload
                    self.stats_updated.emit(t_count, tps)

                elif event_type == "tool_delta":
                    if turn_thought_emitted:
                        self.thought_finished.emit()
                        self.stage_updated.emit(thought_step_id, "thought", i18n.t("stage_thought_done").replace("{prefix}", turn_prefix), "", "completed", "")
                        turn_thought_emitted = False

                    tool_name, arg_chunk, full_args, tc_idx = payload

                    # Eğer initialize_project akıyorsa ve argümanları tamamlandıysa klasörü anında hazırla
                    if tool_name == "initialize_project" and tc_idx not in pre_executed_init_results:
                        p_name = HybridCodeParser.extract_partial_json_string(full_args, "project_name")
                        p_type = HybridCodeParser.extract_partial_json_string(full_args, "project_type")
                        p_title = HybridCodeParser.extract_partial_json_string(full_args, "title")
                        if p_name and p_type and full_args.rstrip().endswith("}"):
                            init_args = {"project_name": p_name, "project_type": p_type}
                            if p_title:
                                init_args["title"] = p_title
                            h_title, _ = self._format_action_title("initialize_project", init_args)
                            step_key = f"action_{current_turn}_initialize_project_{tc_idx}"
                            self.stage_updated.emit(step_key, "tool", h_title, i18n.t("tool_executing"), "running", "")
                            init_res = self._execute_tool("initialize_project", init_args)
                            pre_executed_init_results[tc_idx] = init_res
                            init_ok = not str(init_res).startswith(("Hata:", "Error:"))
                            self.stage_updated.emit(
                                step_key, "tool", h_title,
                                i18n.t("tool_init_proj_ok").replace("{path}", os.path.basename(self.workspace_dir)) if init_ok else str(init_res)[:80],
                                "completed" if init_ok else "failed", ""
                            )

                    target_fp = (
                        HybridCodeParser.extract_partial_json_string(full_args, "file_path")
                        or HybridCodeParser.extract_partial_json_string(full_args, "save_path")
                        or HybridCodeParser.extract_partial_json_string(full_args, "path")
                        or HybridCodeParser.extract_partial_json_string(full_args, "filename")
                    )

                    if not target_fp and tool_name in ("create_file", "edit_file"):
                        # JSON anahtarları alfabetik gelirse (content önce, file_path sonra) canlı satır sayacını göster
                        now = time.time()
                        if now - last_live_emit_time > 0.12:
                            partial_body = (
                                HybridCodeParser.extract_partial_json_string(full_args, "content")
                                or HybridCodeParser.extract_partial_json_string(full_args, "replace_string")
                            )
                            if partial_body:
                                last_live_emit_time = now
                                l_cnt = partial_body.count("\n") + 1
                                self.status_changed.emit(f"✍️ {tool_name} ({l_cnt} satır üretiliyor...)")

                    if target_fp:
                        norm_fp = HybridCodeParser.normalize_path(target_fp)
                        if HybridCodeParser.is_valid_completed_filename(norm_fp):
                            now = time.time()
                            step_key = f"action_{current_turn}_{tool_name}_{tc_idx}_{norm_fp}"
                            stream_key_create = f"create_{tc_idx}_{norm_fp}"
                            stream_key_edit = f"edit_{tc_idx}_{norm_fp}"

                            if tool_name == "create_file":
                                partial_code = (
                                    HybridCodeParser.extract_partial_json_string(full_args, "content")
                                    or HybridCodeParser.extract_partial_json_string(full_args, "code")
                                )
                                prev_l = displayed_lines_per_file.get(stream_key_create, 0)
                                total_l = (partial_code.count("\n") + (1 if partial_code else 0)) if partial_code is not None else 0

                                # Eğer content alfabetik sıradan dolayı file_path'ten önce gelip tek parça
                                # biriktiyse (prev_l == 0 ve total_l > 6), tek karede boşaltma;
                                # _paced_stream_create_file'ın satır satır canlı yazmasına bırak!
                                is_buffered_dump = (prev_l == 0 and total_l > 6) or (len(arg_chunk) >= 400)

                                if not is_buffered_dump:
                                    if (tc_idx, norm_fp) != live_streaming_file:
                                        live_streaming_file = (tc_idx, norm_fp)
                                        self.file_creation_started.emit(norm_fp)
                                        h_title, _ = self._format_action_title(tool_name, {"file_path": norm_fp})
                                        self.stage_updated.emit(step_key, "tool", h_title, i18n.t("editor_live_writing"), "running", norm_fp)
                                        self.status_changed.emit(i18n.t("status_writing_file").replace("{file}", norm_fp))

                                    if partial_code is not None and total_l >= prev_l and (now - last_live_emit_time >= 0.045):
                                        last_live_emit_time = now
                                        displayed_lines_per_file[stream_key_create] = total_l
                                        stream_frames_per_file[stream_key_create] = stream_frames_per_file.get(stream_key_create, 0) + 1
                                        h_title, _ = self._format_action_title(tool_name, {"file_path": norm_fp})
                                        self.stage_updated.emit(
                                            step_key, "tool", h_title,
                                            i18n.t("tool_live_writing").replace("{cur}", str(total_l)).replace("{total}", str(total_l)),
                                            "running", norm_fp
                                        )
                                        self.live_code_stream_signal.emit(norm_fp, partial_code)

                            elif tool_name == "edit_file":
                                search_str = HybridCodeParser.extract_partial_json_string(full_args, "search_string")
                                replace_str = HybridCodeParser.extract_partial_json_string(full_args, "replace_string")
                                h_title, _ = self._format_action_title(tool_name, {"file_path": norm_fp})
                                prev_r = displayed_lines_per_file.get(stream_key_edit, 0)
                                total_r = (replace_str.count("\n") + (1 if replace_str else 0)) if replace_str is not None else 0
                                is_buffered_edit = (prev_r == 0 and total_r > 5) or (len(arg_chunk) >= 350)

                                if not is_buffered_edit:
                                    if search_str and (tc_idx, norm_fp) != focused_edit_file:
                                        focused_edit_file = (tc_idx, norm_fp)
                                        live_streaming_file = (tc_idx, norm_fp)
                                        self.stage_updated.emit(step_key, "tool", h_title, i18n.t("editor_live_writing"), "running", norm_fp)
                                        self.status_changed.emit(i18n.t("status_editing_file").replace("{file}", norm_fp))
                                        self.live_edit_started_signal.emit(norm_fp, search_str)

                                    if search_str and replace_str is not None and total_r >= prev_r and (now - last_live_emit_time >= 0.045):
                                        last_live_emit_time = now
                                        displayed_lines_per_file[stream_key_edit] = total_r
                                        stream_frames_per_file[stream_key_edit] = stream_frames_per_file.get(stream_key_edit, 0) + 1
                                        self.stage_updated.emit(
                                            step_key, "tool", h_title,
                                            i18n.t("tool_live_diff").replace("{cur}", str(total_r)).replace("{total}", str(total_r)),
                                            "running", norm_fp
                                        )
                                        self.live_edit_stream_signal.emit(norm_fp, search_str, replace_str)

                elif event_type == "tool_call_completed":
                    tc_id, tool_name, full_args, tc_idx = payload
                    parsed_args = HybridCodeParser._robust_json_parse(full_args)
                    if parsed_args is None:
                        parsed_args = {}
                    completed_native_tool_calls.append((tc_id, tool_name, full_args, parsed_args, tc_idx))

                elif event_type == "chunk":
                    if turn_thought_emitted:
                        self.thought_finished.emit()
                        self.stage_updated.emit(thought_step_id, "thought", i18n.t("stage_thought_done").replace("{prefix}", turn_prefix), "", "completed", "")
                        turn_thought_emitted = False

                    accumulated_response += payload
                    t_type, norm_fp, t_data = HybridCodeParser.extract_live_streaming_tool(accumulated_response)

                    if norm_fp:
                        now = time.time()
                        step_key = f"action_{current_turn}_{t_type}_{norm_fp}"

                        if t_type == "edit_file":
                            search_str, replace_str = t_data
                            h_title, _ = self._format_action_title("edit_file", {"file_path": norm_fp})
                            edit_key = f"edit_{norm_fp}"
                            prev_r = displayed_lines_per_file.get(edit_key, 0)
                            cur_r = len((replace_str or "").splitlines()) if replace_str is not None else 0
                            if not (prev_r == 0 and cur_r > 5):
                                if search_str and focused_edit_file != norm_fp:
                                    focused_edit_file = norm_fp
                                    live_streaming_file = norm_fp
                                    self.stage_updated.emit(step_key, "tool", h_title, i18n.t("editor_live_writing"), "running", norm_fp)
                                    self.status_changed.emit(i18n.t("status_editing_file").replace("{file}", norm_fp))
                                    self.live_edit_started_signal.emit(norm_fp, search_str)

                                if search_str and now - last_live_emit_time > 0.04:
                                    last_live_emit_time = now
                                    if replace_str is not None:
                                        displayed_lines_per_file[edit_key] = cur_r
                                        stream_frames_per_file[edit_key] = stream_frames_per_file.get(edit_key, 0) + 1
                                    self.live_edit_stream_signal.emit(norm_fp, search_str, replace_str)

                        elif t_type == "create_file":
                            h_title, _ = self._format_action_title("create_file", {"file_path": norm_fp})
                            prev_l = displayed_lines_per_file.get(norm_fp, 0)
                            line_cnt = len((t_data or "").splitlines())
                            if not (prev_l == 0 and line_cnt > 6):
                                if norm_fp != live_streaming_file:
                                    live_streaming_file = norm_fp
                                    self.file_creation_started.emit(norm_fp)
                                    self.stage_updated.emit(step_key, "tool", h_title, i18n.t("editor_live_writing"), "running", norm_fp)
                                    self.status_changed.emit(i18n.t("status_writing_file").replace("{file}", norm_fp))

                                if now - last_live_emit_time > 0.04:
                                    last_live_emit_time = now
                                    displayed_lines_per_file[norm_fp] = line_cnt
                                    stream_frames_per_file[norm_fp] = stream_frames_per_file.get(norm_fp, 0) + 1
                                    self.stage_updated.emit(
                                        step_key, "tool", h_title,
                                        i18n.t("tool_live_writing").replace("{cur}", str(line_cnt)).replace("{total}", str(line_cnt)),
                                        "running", norm_fp
                                    )
                                    self.live_code_stream_signal.emit(norm_fp, t_data)

                    clean_chat = HybridCodeParser.strip_tools_and_code_for_chat(accumulated_response)
                    if clean_chat != last_emitted_clean:
                        last_emitted_clean = clean_chat
                        self.turn_text_updated.emit(current_turn, clean_chat)

                elif event_type == "error":
                    stop_heartbeat.set()
                    hb_thread.join(timeout=0.5)
                    if turn_thought_emitted:
                        self.thought_finished.emit()
                    self.stage_updated.emit("stage_error", "error", i18n.t("stage_comm_error"), str(payload), "failed", "")
                    self.error_occurred.emit(payload)
                    self.agent_finished.emit()
                    return

            stop_heartbeat.set()
            hb_thread.join(timeout=0.5)

            if turn_thought_emitted:
                self.thought_finished.emit()
                self.stage_updated.emit(thought_step_id, "thought", i18n.t("stage_thought_done").replace("{prefix}", turn_prefix), "", "completed", "")
                turn_thought_emitted = False

            if self.is_aborted:
                break

            text_tool_calls = HybridCodeParser.parse_all_actions(accumulated_response)
            all_turn_tools = []
            used_native_tools = len(completed_native_tool_calls) > 0

            if used_native_tools:
                for tc_id, t_name, raw_args_str, p_args, tc_idx in completed_native_tool_calls:
                    all_turn_tools.append((tc_id, t_name, raw_args_str, p_args, tc_idx))
            else:
                for idx_t, (t_name, p_args) in enumerate(text_tool_calls):
                    tc_id = f"call_hyb_{current_turn}_{idx_t}"
                    all_turn_tools.append((tc_id, t_name, json.dumps(p_args, ensure_ascii=False), p_args, idx_t))

            if not all_turn_tools:
                claim_kind = self._detect_unexecuted_claim(accumulated_response, action_counter, file_write_count)
                if claim_kind and nudge_attempts < 2:
                    nudge_attempts += 1
                    # Sahte 'düzelttim' veya yarım kalmış niyet metnini sohbet baloncuğundan temizle
                    if last_emitted_clean:
                        self.turn_text_updated.emit(current_turn, "")
                    messages.append({"role": "assistant", "content": accumulated_response or "Starting execution."})
                    if claim_kind == "false_fix":
                        nudge_prompt = (
                            "[SYSTEM VERIFICATION FAILURE — NO FILES WERE MODIFIED]: "
                            "You claimed the bug was fixed or files were updated, but ZERO write tools (`edit_file` / `create_file`) "
                            "were actually executed in this run! Reading or running `check_errors` does NOT modify files. "
                            "You MUST invoke `edit_file(file_path=..., search_string=..., replace_string=...)` or `create_file(...)` "
                            "RIGHT NOW to apply the real fix on disk."
                        )
                    elif claim_kind == "code_dump":
                        nudge_prompt = (
                            "[SYSTEM VERIFICATION FAILURE — CODE WRITTEN IN CHAT INSTEAD OF TOOL]: "
                            "You pasted a code block into chat without calling `edit_file` or `create_file`, so ZERO files were updated on disk! "
                            "Apply those exact changes right now using `edit_file` or `create_file`."
                        )
                    else:
                        nudge_prompt = (
                            "[SYSTEM REMINDER]: You stated an intention to perform an action but finished your turn without calling any tool! "
                            "Please invoke `initialize_project`, `create_file`, `edit_file`, or the appropriate tool IMMEDIATELY!"
                        )
                    messages.append({"role": "user", "content": nudge_prompt})
                    self.status_changed.emit(i18n.t("status_nudging"))
                    continue

                if context_strategy == "batch_final_audit" and not final_audit_done and action_counter > 0 and not loop_guard_tripped:
                    final_audit_done = True
                    self.stage_updated.emit(
                        "stage_final_audit", "diagnostics",
                        i18n.t("stage_final_audit_running"),
                        i18n.t("stage_final_audit_detail"),
                        "running", ""
                    )
                    fresh_ctx, loaded_files, total_chars = self._collect_workspace_context()
                    audit_issues = ProjectDiagnosticsEngine.audit_entire_project(self.workspace_dir)
                    comp_report = self.registry.verify_project_completeness()
                    has_critical = bool(audit_issues) or ("❌" in comp_report) or ("[KRİTİK EKSİKLER]" in comp_report)

                    if has_critical and current_turn < max_turns:
                        self.stage_updated.emit(
                            "stage_final_audit", "diagnostics",
                            i18n.t("stage_final_audit_fixing"),
                            comp_report.splitlines()[0][:80],
                            "running", ""
                        )
                        messages.append({"role": "assistant", "content": accumulated_response or "Initial generation complete."})
                        audit_prompt = (
                            "[FINAL FULL-PROJECT AUDIT — FIX REMAINING ISSUES]:\n"
                            "Below is the complete, up-to-date project codebase and the automated completeness/syntax report. "
                            "Fix all missing files, broken links, or syntax errors immediately using `create_file` / `edit_file`.\n\n"
                            f"{comp_report}\n\n{fresh_ctx}"
                        )
                        messages.append({"role": "user", "content": audit_prompt})
                        continue
                    else:
                        self.stage_updated.emit(
                            "stage_final_audit", "diagnostics",
                            i18n.t("stage_final_audit_ok"),
                            comp_report.splitlines()[0][:80],
                            "completed", ""
                        )
                break

            openai_tool_calls_list = []
            for tc_id, t_name, raw_args_str, p_args, _tc_idx in all_turn_tools:
                openai_tool_calls_list.append({
                    "id": tc_id,
                    "type": "function",
                    "function": {
                        "name": t_name,
                        "arguments": raw_args_str if isinstance(raw_args_str, str) and raw_args_str.strip() else json.dumps(p_args, ensure_ascii=False)
                    }
                })

            messages.append({
                "role": "assistant",
                "content": last_emitted_clean or "",
                "tool_calls": openai_tool_calls_list
            })

            has_error = False
            last_modified_files.clear()

            for tc_id, tool_name, raw_args_str, args, tc_idx in all_turn_tools:
                if self.is_aborted:
                    break

                action_counter += 1
                human_title, target_file = self._format_action_title(tool_name, args)
                norm_target = HybridCodeParser.normalize_path(target_file) if target_file else ""

                step_key = (
                    f"action_{current_turn}_{tool_name}_{tc_idx}_{norm_target}"
                    if (used_native_tools and norm_target)
                    else (
                        f"action_{current_turn}_{tool_name}_{norm_target}_{action_counter}"
                        if norm_target
                        else f"action_{current_turn}_{tool_name}_{tc_idx if tool_name == 'initialize_project' else action_counter}"
                    )
                )
                self.stage_updated.emit(step_key, "tool", human_title, i18n.t("tool_executing"), "running", norm_target)
                self.status_changed.emit(human_title.replace("`", ""))

                # CANLI KOD YAZMA VE CERRAHİ DIFF ANİMASYONU:
                # Eğer sunucu (LM Studio/Ollama) çıktıyı tamponladığı veya JSON anahtarlarını
                # alfabetik gönderdiği için satırlar henüz kademeli olarak akmadıysa,
                # dosyayı diske kaydetmeden önce kod penceresinde satır satır canlı olarak yaz!
                if tool_name == "create_file" and norm_target:
                    code_body = args.get("content") or args.get("code") or ""
                    total_l = len(code_body.splitlines())
                    c_key = f"create_{tc_idx}_{norm_target}"
                    already_shown = displayed_lines_per_file.get(c_key, displayed_lines_per_file.get(norm_target, 0))
                    frames_shown = stream_frames_per_file.get(c_key, stream_frames_per_file.get(norm_target, 0))
                    if len(code_body) > 15 and (already_shown < total_l - 1 or frames_shown < 2):
                        start_l = already_shown if frames_shown >= 2 else 0
                        self._paced_stream_create_file(
                            norm_target, code_body, step_key, human_title, start_from_line=start_l
                        )
                    else:
                        if already_shown <= 0:
                            self.file_creation_started.emit(norm_target)
                        self.live_code_stream_signal.emit(norm_target, code_body)

                elif tool_name == "edit_file" and norm_target:
                    s_str = args.get("search_string", "")
                    r_str = args.get("replace_string", "")
                    total_r = len((r_str or "").splitlines())
                    e_key = f"edit_{tc_idx}_{norm_target}"
                    already_shown_r = displayed_lines_per_file.get(e_key, displayed_lines_per_file.get(f"edit_{norm_target}", 0))
                    frames_shown_r = stream_frames_per_file.get(e_key, stream_frames_per_file.get(f"edit_{norm_target}", 0))
                    if s_str and (already_shown_r < max(1, total_r - 1) or frames_shown_r < 2):
                        start_r = already_shown_r if frames_shown_r >= 2 else 0
                        self._paced_stream_edit_file(
                            norm_target, s_str, r_str, step_key, human_title, start_from_line=start_r
                        )
                    else:
                        if already_shown_r <= 0:
                            self.live_edit_started_signal.emit(norm_target, s_str)
                        self.live_edit_stream_signal.emit(norm_target, s_str, r_str)

                if tool_name == "initialize_project" and tc_idx in pre_executed_init_results:
                    result = pre_executed_init_results[tc_idx]
                else:
                    result = self._execute_tool(tool_name, args)

                success = not str(result).startswith("Hata:") and not str(result).startswith("Error:")
                args_digest = hashlib.sha256(
                    json.dumps(args, sort_keys=True, ensure_ascii=False).encode("utf-8", errors="replace")
                ).hexdigest()
                exact_call_key = (tool_name, args_digest)
                if not success:
                    has_error = True
                    failed_call_counts[exact_call_key] = failed_call_counts.get(exact_call_key, 0) + 1
                    fail_n = failed_call_counts[exact_call_key]
                    if fail_n == 2:
                        result = (
                            f"{result}\n[LOOP GUARD WARNING]: This exact `{tool_name}` call failed twice in a row. "
                            "Do NOT repeat identical parameters. Call `read_file` to inspect the exact lines or use a different approach."
                        )
                    elif fail_n >= 3:
                        loop_guard_tripped = True
                        self.stage_updated.emit(
                            f"stage_loop_guard_{current_turn}", "error",
                            i18n.t("stage_loop_guard"),
                            i18n.t("stage_loop_guard_detail").replace("{tool}", tool_name),
                            "failed", norm_target
                        )
                        result = f"{result}\n[LOOP GUARD HALTED]: Repeated identical failures detected ({tool_name}). Stopping loop."
                else:
                    failed_call_counts.pop(exact_call_key, None)

                detail_msg = str(result).splitlines()[0][:80] if result else "✓ OK"
                if tool_name == "read_file" and success:
                    detail_msg = i18n.t("tool_file_read_ok").replace("{chars}", str(len(str(result))))
                elif tool_name == "initialize_project" and success:
                    detail_msg = i18n.t("tool_init_proj_ok").replace("{path}", os.path.basename(self.workspace_dir))

                self.stage_updated.emit(
                    step_key, "tool", human_title,
                    detail_msg,
                    "completed" if success else "failed",
                    norm_target
                )

                if success and tool_name in (
                    "initialize_project", "create_file", "edit_file", "multi_edit_file", "delete_file", "rename_file", "copy_file",
                    "download_google_font", "search_and_download_image", "search_and_download_sound",
                    "download_file_from_url", "add_cdn_library", "resolve_missing_assets_and_icons",
                    "audit_workspace_files", "execute_command", "install_package", "create_archive", "extract_archive", "run_sql_query"
                ):
                    file_write_count += 1
                    if norm_target:
                        last_modified_files.append(os.path.basename(norm_target))
                    self.file_modified_signal.emit(norm_target)

                tool_out_str = str(result)
                if context_strategy == "incremental_sync" and success and norm_target:
                    tool_out_str += f"\n[Incremental Sync]: Workspace updated ({norm_target})."

                messages.append({
                    "role": "tool",
                    "tool_call_id": tc_id,
                    "name": tool_name,
                    "content": tool_out_str
                })

                if loop_guard_tripped:
                    break

            if loop_guard_tripped:
                break

            if show_telemetry:
                fb_step_id = f"stage_feedback_{current_turn}"
                self.stage_updated.emit(
                    fb_step_id, "memory",
                    i18n.t("stage_feedback_sent").replace("{turn}", str(current_turn)),
                    i18n.t("stage_feedback_detail").replace("{count}", str(len(all_turn_tools))).replace("{files}", ", ".join(last_modified_files[:3]) or "system"),
                    "completed", ""
                )

        # 4. STAGE: DIAGNOSTICS & COMPLETION
        self.stage_updated.emit("stage_diag", "diagnostics", i18n.t("stage_diag_running"), i18n.t("stage_diag_running_detail"), "running", "")
        issues = ProjectDiagnosticsEngine.audit_entire_project(self.workspace_dir)
        total_time = round(time.time() - start_wall_time, 1)

        if issues:
            self.stage_updated.emit("stage_diag", "diagnostics", i18n.t("stage_diag_issues").replace("{count}", str(len(issues))), f"{issues[0]['file']}: {issues[0]['message'][:50]}", "failed", "")
        else:
            self.stage_updated.emit("stage_diag", "diagnostics", i18n.t("stage_diag_ok"), i18n.t("stage_diag_ok_detail").replace("{sec}", str(total_time)), "completed", "")

        self.stage_updated.emit("stage_done", "done", i18n.t("stage_all_done"), i18n.t("stage_all_done_detail").replace("{sec}", str(total_time)), "completed", "")
        self.status_changed.emit(i18n.t("chat_process_ready"))
        self.agent_finished.emit()

    def _execute_tool(self, name, args):
        if not name or name.startswith("_") or name not in ALLOWED_AGENT_TOOLS or not hasattr(self.registry, name):
            return f"Error: '{name}' tool is not permitted or not found."
        if not isinstance(args, dict):
            return f"Error ({name}): Tool arguments must be a JSON object."
        try:
            method = getattr(self.registry, name)
            return method(**args)
        except Exception as e:
            return f"Error ({name}): {str(e)}"
