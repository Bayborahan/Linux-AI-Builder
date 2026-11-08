import os
import time
from PyQt6.QtCore import pyqtSignal, QThread
from core.settings_manager import settings
from core.tools import ToolRegistry
from core.llm_client import LLMClient
from core.code_parser import HybridCodeParser

class AutonomousAgentWorker(QThread):
    chunk_received = pyqtSignal(str)
    thought_received = pyqtSignal(str)
    thought_finished = pyqtSignal()
    stats_updated = pyqtSignal(int, float)
    file_creation_started = pyqtSignal(str)          # Dosya ağacında İLK SANİYEDE açılacak dosya
    action_started = pyqtSignal(str, str, str)       # tool_name, human_title, target_file
    action_finished = pyqtSignal(bool, str)         # success, result_message
    file_modified_signal = pyqtSignal(str)          # rel_path
    live_code_stream_signal = pyqtSignal(str, str)  # rel_path, partial_code (Canlı Editör Akışı)
    error_occurred = pyqtSignal(str)
    agent_finished = pyqtSignal()

    def __init__(self, prompt, workspace_dir=".", terminal_callback=None, attachments=None, history_messages=None):
        super().__init__()
        self.prompt = prompt
        self.workspace_dir = os.path.abspath(workspace_dir)
        self.terminal_callback = terminal_callback
        self.attachments = attachments or []
        self.history_messages = history_messages or []
        self.registry = ToolRegistry(workspace_dir=self.workspace_dir, terminal_callback=terminal_callback)
        self.is_aborted = False

    def abort(self):
        self.is_aborted = True

    def _collect_ide_telemetry(self):
        """Modelin o an ekranda ne olduğunu tam olarak bilmesini sağlayan telemetri."""
        main_win = QApplication.activeWindow()
        workspace = getattr(main_win, "workspace", None) if main_win else None
        if not workspace:
            return ""
        active_file = os.path.basename(workspace.editor_tabs.current_active_path or "")
        open_tabs = [os.path.basename(p) for p in workspace.editor_tabs.open_files.keys()]
        cursor_line = workspace.editor_tabs.editor.getCursorPosition()[0] + 1 if active_file else 0
        return f"""
[LIVE IDE RUNTIME TELEMETRY]
- Currently Active File in User View: "{active_file}" (Cursor Line: {cursor_line})
- Open Editor Tabs: {open_tabs}
- Live Preview Status: {"Active (Split View)" if workspace.is_split_view else "Available in Preview Tab"}
- Workspace Health: {workspace.total_errors} runtime console errors
"""

    def _collect_workspace_context(self):
        if not self.workspace_dir or not os.path.exists(self.workspace_dir):
            return ""

        file_tree = []
        code_snippets = []
        ignored_dirs = {".git", "venv", ".venv", "node_modules", "__pycache__", ".snapshots", "dist", "build"}
        valid_extensions = {".html", ".css", ".js", ".jsx", ".ts", ".tsx", ".py", ".php", ".json", ".md", ".c", ".cpp", ".h", ".rs", ".go"}

        for root, dirs, files in os.walk(self.workspace_dir):
            dirs[:] = [d for d in dirs if d not in ignored_dirs]
            for f in files:
                full_path = os.path.join(root, f)
                rel_path = os.path.relpath(full_path, self.workspace_dir)
                size_bytes = os.path.getsize(full_path)
                file_tree.append(f"- {rel_path} ({size_bytes} bytes)")

                _, ext = os.path.splitext(f)
                # Token tasarrufu: Sadece 15KB altındaki geçerli kod dosyalarını bağlama ver
                if ext.lower() in valid_extensions and 0 < size_bytes < 15000:
                    try:
                        with open(full_path, "r", encoding="utf-8", errors="replace") as content_file:
                            content = content_file.read()
                            code_snippets.append(f"### DOSYA: {rel_path} ###\n```{ext.lstrip('.')}\n{content}\n```")
                    except Exception:
                        pass

        proj_name = os.path.basename(self.workspace_dir)
        tree_text = "\n".join(file_tree) if file_tree else "(Dizin henüz boş - İlk dosyayı create_file ile oluşturacaksın)"
        snippets_text = "\n\n".join(code_snippets) if code_snippets else "(Henüz kod dosyası yok)"

        return f"""

### AKTİF AÇIK PROJE BİLGİSİ ###
- Proje Adı: {proj_name}
- Proje Kök Dizini: {self.workspace_dir}

[MEVCUT DOSYA AĞACI]:
{tree_text}

[PROJE DOSYALARININ MEVCUT KOD İÇERİKLERİ]:
{snippets_text}
"""

    def _format_action_title(self, tool_name, args):
        fpath = args.get("file_path") or args.get("target_path") or ""
        fname = os.path.basename(fpath) if fpath else ""
        if tool_name == "create_file":
            return f"✍️ `{fname}` dosyası yazılıyor...", fpath
        elif tool_name == "edit_file":
            return f"⚡ `{fname}` kodu düzenleniyor...", fpath
        elif tool_name == "read_file":
            return f"📖 `{fname}` okunuyor...", fpath
        elif tool_name == "execute_command":
            return f"⚡ Komut: `{args.get('command', '')[:50]}`", ""
        return f"🛠️ {tool_name} çalışıyor...", fpath

    def _is_premature_announcement(self, text, files_created_count):
        if files_created_count > 0:
            return False
        lower = text.lower()
        intent_keywords = [
            "oluşturuyorum", "yazıyorum", "başlıyorum", "hazırlıyorum",
            "oluşturalım", "ekliyorum", "i will create", "let's create",
            "index.html", "main.py", "styles.css", "script.js"
        ]
        return any(k in lower for k in intent_keywords)

    def run(self):
        messages = []
        for h_msg in self.history_messages[-8:]:
            role = h_msg.get("role")
            content = h_msg.get("content", "").strip()
            if role in ("user", "assistant") and content:
                messages.append({"role": role, "content": content})

        if not messages or messages[-1].get("content") != self.prompt:
            messages.append({"role": "user", "content": self.prompt})

        max_turns = 10
        current_turn = 0
        thought_emitted = False
        premature_retry_count = 0
        files_created_in_session = 0

        while current_turn < max_turns and not self.is_aborted:
            current_turn += 1
            accumulated_response = ""
            emitted_clean_text = ""
            live_streaming_file = None
            last_live_emit_time = 0

            base_system_prompt = settings.get_grounded_system_prompt(self.workspace_dir)
            workspace_context = self._collect_workspace_context()
            system_prompt = base_system_prompt + self._collect_ide_telemetry() + workspace_context

            stream = LLMClient.stream_chat(
                messages,
                system_prompt=system_prompt,
                attachments=self.attachments if current_turn == 1 else None
            )

            for event_type, payload in stream:
                if self.is_aborted:
                    break

                if event_type == "thought":
                    thought_emitted = True
                    self.thought_received.emit(payload)

                elif event_type == "stats":
                    t_count, tps = payload
                    self.stats_updated.emit(t_count, tps)

                elif event_type == "chunk":
                    if thought_emitted:
                        self.thought_finished.emit()
                        thought_emitted = False

                    accumulated_response += payload

                    # 1. ANINDA DOSYA AÇMA & CANLI KOD AKIŞI (Yalnızca GEÇERLİ tam dosya adlarında!)
                    streaming_fp, partial_code = HybridCodeParser.extract_live_streaming_file(accumulated_response)
                    if streaming_fp:
                        now = time.time()
                        if streaming_fp != live_streaming_file:
                            live_streaming_file = streaming_fp
                            self.file_creation_started.emit(streaming_fp)
                            h_title, _ = self._format_action_title("create_file", {"file_path": streaming_fp})
                            self.action_started.emit("create_file", h_title + " (Canlı Akıyor...)", streaming_fp)

                        if now - last_live_emit_time > 0.08:
                            last_live_emit_time = now
                            self.live_code_stream_signal.emit(streaming_fp, partial_code)

                    # 2. SOHBET KORUMA KALKANI (İndeks kaymasını önleyen tam metin senkronizasyonu)
                    clean_chat = HybridCodeParser.strip_tools_and_code_for_chat(accumulated_response)
                    if clean_chat != emitted_clean_text:
                        emitted_clean_text = clean_chat
                        self.chunk_received.emit("__FULL_REPLACE__:" + clean_chat)

                elif event_type == "error":
                    if thought_emitted:
                        self.thought_finished.emit()
                    self.error_occurred.emit(payload)
                    self.agent_finished.emit()
                    return

            if thought_emitted:
                self.thought_finished.emit()
                thought_emitted = False

            if self.is_aborted or not accumulated_response.strip():
                break

            tool_calls = HybridCodeParser.parse_all_actions(accumulated_response)

            if not tool_calls:
                if premature_retry_count < 2 and self._is_premature_announcement(accumulated_response, files_created_in_session):
                    premature_retry_count += 1
                    messages.append({"role": "assistant", "content": accumulated_response})
                    messages.append({
                        "role": "user",
                        "content": (
                            "⚠️ [SİSTEM UYARISI]: Dosyayı oluşturacağını belirttin fakat kodu yazmadın! "
                            "Kullanıcıdan onay bekleme. DERHAL [TOOL: create_file]{\"file_path\": \"...\", \"content\": \"...\"}[/TOOL] "
                            "ile dosyanın tüm kodlarını eksiksiz yaz!"
                        )
                    })
                    continue
                break

            # TOKEN TASARRUFU: Bir önceki turun binlerce satırlık kodunu geçmişte sıkıştır
            compressed_for_history = HybridCodeParser.compress_assistant_response_for_history(accumulated_response)
            messages.append({"role": "assistant", "content": compressed_for_history})

            tool_results_summary = []
            for tool_name, args in tool_calls:
                if self.is_aborted:
                    break

                human_title, target_file = self._format_action_title(tool_name, args)
                if target_file != live_streaming_file:
                    self.action_started.emit(tool_name, human_title, target_file)

                result = self._execute_tool(tool_name, args)
                success = not str(result).startswith("Hata:")

                self.action_finished.emit(success, str(result)[:200])

                if success and tool_name in ("create_file", "edit_file", "delete_file", "execute_command"):
                    files_created_in_session += 1
                    fpath = args.get("file_path", "")
                    self.file_modified_signal.emit(fpath)

                tool_results_summary.append(f"[{tool_name} ({target_file})]: {result}")

            joined_results = "\n".join(tool_results_summary)
            messages.append({
                "role": "user",
                "content": (
                    f"[TOOL RESULTS]:\n{joined_results}\n\n"
                    "Projede oluşturulması gereken sıradaki dosyayı HİÇ DURAKSAMADAN "
                    "`create_file` ile oluştur. Tümü bittiyse 1 cümleyle açıkla ve bitir."
                )
            })

        self.agent_finished.emit()

    def _execute_tool(self, name, args):
        if not hasattr(self.registry, name):
            return f"Hata: '{name}' adında bir araç bulunamadı."
        try:
            method = getattr(self.registry, name)
            return method(**args)
        except Exception as e:
            return f"Hata ({name}): {str(e)}"
