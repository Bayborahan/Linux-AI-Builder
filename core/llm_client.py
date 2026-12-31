import os
import json
import time
import base64
import requests
from core.settings_manager import settings

AGENT_TOOLS_SCHEMA = [
    {
        "type": "function",
        "function": {
            "name": "initialize_project",
            "description": "Creates and initializes a dedicated, logically named project directory based on the project's type and subject (e.g., 'neon-tetris-arcade', 'ham-radio-transceiver', 'esp32-sensor-hub'). Call this FIRST when starting a new project or when the current folder has a generic/temporary name.",
            "parameters": {
                "type": "object",
                "properties": {
                    "project_name": {"type": "string", "description": "Clean, descriptive English kebab-case folder name (e.g., 'neon-tetris-arcade', 'amateur-radio-portal')"},
                    "project_type": {"type": "string", "enum": ["web", "react", "php", "python", "c_cpp", "arduino", "rust", "go"], "description": "Target technology/language category"},
                    "title": {"type": "string", "description": "Human-readable project title"}
                },
                "required": ["project_name", "project_type"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "create_file",
            "description": "Creates a new file or overwrites an existing file in the project directory. Always output file_path first, then content.",
            "parameters": {
                "type": "object",
                "properties": {
                    "file_path": {"type": "string", "description": "Relative file path (e.g., plan.md, index.html, css/style.css, js/main.js, main.py)"},
                    "content": {"type": "string", "description": "Complete and unabridged source code of the file"}
                },
                "required": ["file_path", "content"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "edit_file",
            "description": "Surgically replaces a specific code block in an existing file (Live Red/Green Diff).",
            "parameters": {
                "type": "object",
                "properties": {
                    "file_path": {"type": "string", "description": "Relative path of the file to edit"},
                    "search_string": {"type": "string", "description": "Exact existing code block to search for (without line numbers)"},
                    "replace_string": {"type": "string", "description": "New code block to replace it with"}
                },
                "required": ["file_path", "search_string", "replace_string"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "multi_edit_file",
            "description": "Applies multiple surgical search/replace edits to a single file atomically (all-or-nothing) in one tool call. Ideal for updating imports, constants, and functions in the same file without multiple turns.",
            "parameters": {
                "type": "object",
                "properties": {
                    "file_path": {"type": "string", "description": "Relative path of the file to edit"},
                    "edits": {
                        "type": "array",
                        "description": "Ordered list of {search_string, replace_string} replacements",
                        "items": {
                            "type": "object",
                            "properties": {
                                "search_string": {"type": "string", "description": "Exact existing code block to find"},
                                "replace_string": {"type": "string", "description": "Replacement code block"}
                            },
                            "required": ["search_string", "replace_string"]
                        }
                    }
                },
                "required": ["file_path", "edits"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Reads a file with line numbers (e.g. '42 | def update()'). Supports optional start_line and end_line to inspect exact sections of large files without bloating context.",
            "parameters": {
                "type": "object",
                "properties": {
                    "file_path": {"type": "string", "description": "File path to read"},
                    "start_line": {"type": "integer", "description": "Optional 1-based starting line number"},
                    "end_line": {"type": "integer", "description": "Optional 1-based ending line number (inclusive)"}
                },
                "required": ["file_path"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_code_outline",
            "description": "Returns a compact line-numbered structural map of all classes, methods, functions, structs, and interfaces across the project (or a single file). Use this to quickly locate symbols across multi-file projects.",
            "parameters": {
                "type": "object",
                "properties": {
                    "file_path": {"type": "string", "description": "Optional relative path to outline only one file; omit to outline the entire project"}
                }
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "inspect_media_file",
            "description": "Inspects an image (.png, .jpg, .webp, .svg), audio (.wav, .mp3), or video (.mp4, .webm) file in the project tree. Extracts resolution, dominant HEX color palette, audio frequency/duration, or video keyframes, and attaches the visual frames directly to your Vision input so you can see what the media looks like.",
            "parameters": {
                "type": "object",
                "properties": {
                    "file_path": {"type": "string", "description": "Relative path to the image, audio, or video file (e.g., 'assets/images/hero.jpg', 'assets/audio/morse.wav')"}
                },
                "required": ["file_path"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "delete_file",
            "description": "Deletes an obsolete or temporary file from the project.",
            "parameters": {
                "type": "object",
                "properties": {"file_path": {"type": "string", "description": "File path to delete"}},
                "required": ["file_path"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "rename_file",
            "description": "Renames or moves a file to a new path.",
            "parameters": {
                "type": "object",
                "properties": {
                    "old_path": {"type": "string", "description": "Current file path"},
                    "new_path": {"type": "string", "description": "New file path"}
                },
                "required": ["old_path", "new_path"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "copy_file",
            "description": "Copies a file to a new path.",
            "parameters": {
                "type": "object",
                "properties": {
                    "source_path": {"type": "string", "description": "Source file path"},
                    "dest_path": {"type": "string", "description": "Destination file path"}
                },
                "required": ["source_path", "dest_path"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "list_files",
            "description": "Lists all files and their byte sizes in the workspace.",
            "parameters": {
                "type": "object",
                "properties": {"sub_dir": {"type": "string", "description": "Subdirectory (default: '.')"}}
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "search_code",
            "description": "Searches for text or regex patterns across all project files.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Search text or regex pattern"},
                    "is_regex": {"type": "boolean", "description": "True if regex"}
                },
                "required": ["query"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "download_google_font",
            "description": "Downloads a Google Font (.woff2 and CSS) directly into the project tree (assets/fonts/) and links it in index.html.",
            "parameters": {
                "type": "object",
                "properties": {
                    "font_name": {"type": "string", "description": "Font family name (e.g., 'Orbitron', 'Rajdhani', 'Inter', 'Poppins', 'JetBrains Mono')"},
                    "weights": {"type": "string", "description": "Font weights (default: '400;500;600;700')"}
                },
                "required": ["font_name"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "search_and_download_image",
            "description": "Searches and downloads a relevant real image/photo from the internet directly into the project file tree (e.g., assets/images/hero.jpg) and attaches it to your Vision input.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Image search query (e.g., 'amateur radio transceiver', 'antenna tower', 'cyberpunk city')"},
                    "save_path": {"type": "string", "description": "Relative save path (e.g., 'assets/images/radio.jpg')"},
                    "width": {"type": "integer", "description": "Width (default: 800)"},
                    "height": {"type": "integer", "description": "Height (default: 500)"}
                },
                "required": ["query", "save_path"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "search_and_download_sound",
            "description": "Synthesizes or downloads a real .wav sound effect or signal directly into the project tree (e.g., assets/audio/morse.wav).",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Sound type ('morse_cq', 'radio_static', 'laser', 'success', 'alarm', 'click', 'sonar')"},
                    "save_path": {"type": "string", "description": "Relative save path (e.g., 'assets/audio/morse.wav')"},
                    "sound_type": {"type": "string", "description": "Category"},
                    "duration_sec": {"type": "number", "description": "Duration in seconds (e.g., 1.5)"}
                },
                "required": ["query", "save_path"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "download_file_from_url",
            "description": "Downloads any file (JS, CSS, JSON, SVG, PNG, Audio, Font) from an HTTP/HTTPS URL into the project tree.",
            "parameters": {
                "type": "object",
                "properties": {
                    "url": {"type": "string", "description": "Full HTTP/HTTPS URL"},
                    "save_path": {"type": "string", "description": "Target relative path in project"}
                },
                "required": ["url", "save_path"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "add_cdn_library",
            "description": "Injects popular CDN libraries (tailwind, three.js, gsap, anime.js, chart.js, font-awesome, lucide, howler, confetti, axios, leaflet, sweetalert2) into index.html.",
            "parameters": {
                "type": "object",
                "properties": {
                    "library_name": {"type": "string", "description": "Library name or CDN URL"}
                },
                "required": ["library_name"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "web_search",
            "description": "Searches the web (DuckDuckGo & CDNJS) for libraries, code snippets, or technical documentation.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Search query"},
                    "search_type": {"type": "string", "enum": ["general", "library", "code", "docs"]}
                },
                "required": ["query"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "fetch_web_doc",
            "description": "Fetches and reads a web page, API documentation, or raw source code from a URL.",
            "parameters": {
                "type": "object",
                "properties": {"url": {"type": "string", "description": "Target URL"}},
                "required": ["url"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "inspect_preview_dom",
            "description": "Audits the Live Preview DOM structure (buttons, inputs, images, canvas, and broken local links).",
            "parameters": {"type": "object", "properties": {}}
        }
    },
    {
        "type": "function",
        "function": {
            "name": "simulate_ui_interaction",
            "description": "Simulates user interaction (click, input, submit, inspect) on the Live Preview DOM.",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["click", "input", "submit", "inspect"]},
                    "selector": {"type": "string", "description": "CSS selector"},
                    "value": {"type": "string", "description": "Input value"}
                },
                "required": ["action", "selector"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "check_errors",
            "description": "Checks static syntax, broken local links, and any captured live preview console errors. NOTE: Static syntax checks do NOT detect logic, physics, rendering, or UI behavior bugs — when the user reports a bug, inspect the relevant source code directly and fix it with `edit_file`.",
            "parameters": {"type": "object", "properties": {}}
        }
    },
    {
        "type": "function",
        "function": {
            "name": "verify_project_completeness",
            "description": "Audits project completeness (0-100 score), checking entry points, broken links, empty files, and syntax.",
            "parameters": {"type": "object", "properties": {}}
        }
    },
    {
        "type": "function",
        "function": {
            "name": "resolve_missing_assets_and_icons",
            "description": "Scans and automatically repairs missing images and broken local media references.",
            "parameters": {
                "type": "object",
                "properties": {"action": {"type": "string", "enum": ["scan", "fix"]}},
                "required": ["action"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "audit_workspace_files",
            "description": "Cleans empty 0-byte ghost files and temporary scratchpad/draft files from the project tree.",
            "parameters": {
                "type": "object",
                "properties": {"action": {"type": "string", "enum": ["clean", "audit"]}}
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "execute_command",
            "description": "Executes a Bash command directly in the project root directory.",
            "parameters": {
                "type": "object",
                "properties": {"command": {"type": "string", "description": "Bash command to run"}},
                "required": ["command"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "install_package",
            "description": "Installs a package using pip, npm, cargo, or arduino-cli.",
            "parameters": {
                "type": "object",
                "properties": {
                    "package_name": {"type": "string", "description": "Package name"},
                    "manager": {"type": "string", "enum": ["pip", "npm", "cargo", "arduino"]}
                },
                "required": ["package_name"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "run_syntax_check",
            "description": "Runs static syntax and compiler verification on a file.",
            "parameters": {
                "type": "object",
                "properties": {"file_path": {"type": "string", "description": "File to check"}},
                "required": ["file_path"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "capture_preview_screenshot",
            "description": "Captures a live PNG screenshot of the currently active Web or Native Desktop GUI preview, attaches it to your Vision input, and warns if the screen is blank/black. Ideal for visually verifying 3D games, web layouts, and desktop apps.",
            "parameters": {
                "type": "object",
                "properties": {
                    "note": {"type": "string", "description": "Optional short label for what you are visually checking"}
                }
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "inspect_project_environment",
            "description": "Inspects the project runtime environment in one call: Python interpreter/venv, installed vs missing requirements.txt packages, package.json/node_modules status, installed compilers/tools, and X11/Wayland display state.",
            "parameters": {"type": "object", "properties": {}}
        }
    },
    {
        "type": "function",
        "function": {
            "name": "run_runtime_smoke_test",
            "description": "Runs the project (Python, C/C++, Rust, Go, CLI, or headless/Xvfb GUI game) for a few seconds in an isolated process and returns parsed runtime tracebacks, exit code, and stderr/stdout. Use this to verify real runtime behavior instead of relying only on static syntax checks.",
            "parameters": {
                "type": "object",
                "properties": {
                    "entry_command": {"type": "string", "description": "Optional custom run command; omit to auto-detect project entry point"},
                    "timeout_sec": {"type": "number", "description": "Seconds to run before stopping long-lived apps/games (2-15, default 5)"}
                }
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "create_archive",
            "description": "Packages the project (or selected files/folders) into a compressed archive (.zip, .tar, .tar.gz, .tar.bz2, .tar.xz, or .7z), automatically excluding venv, node_modules, .git, and cache folders.",
            "parameters": {
                "type": "object",
                "properties": {
                    "output_path": {"type": "string", "description": "Relative output archive path (e.g. 'dist/app-release.tar.gz', 'backup.zip', 'game.7z')"},
                    "source_paths": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Optional list of relative files/folders to include; omit to package the whole project"
                    },
                    "archive_format": {"type": "string", "enum": ["auto", "zip", "tar", "tar.gz", "tar.bz2", "tar.xz", "7z"]}
                },
                "required": ["output_path"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "extract_archive",
            "description": "Safely extracts a compressed archive (.zip, .tar, .tar.gz, .tgz, .tar.bz2, .tar.xz, .rar, .7z, or self-extracting .bin) into a target folder inside the workspace with Zip-Slip protection.",
            "parameters": {
                "type": "object",
                "properties": {
                    "archive_path": {"type": "string", "description": "Relative path of the archive file in the workspace"},
                    "dest_dir": {"type": "string", "description": "Target relative directory (default: '.')"}
                },
                "required": ["archive_path"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "run_sql_query",
            "description": "Runs SQL queries or inspects schema on a project SQLite database (.db, .sqlite, .sqlite3) using the built-in zero-dependency SQLite3 engine. Omit sql_query (or pass 'SCHEMA') to inspect tables, columns, and sample rows.",
            "parameters": {
                "type": "object",
                "properties": {
                    "db_path": {"type": "string", "description": "Relative path to SQLite database file (e.g. 'data/app.db', 'database.sqlite')"},
                    "sql_query": {"type": "string", "description": "SQL statement(s) to execute (CREATE TABLE, INSERT, SELECT, UPDATE, PRAGMA), or empty/'SCHEMA' to inspect tables"},
                    "max_rows": {"type": "integer", "description": "Maximum rows to return for SELECT (default 50)"}
                },
                "required": ["db_path"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_system_compilers",
            "description": "Lists installed system compilers (gcc, python3, rustc, arduino-cli, pio, ffmpeg) and connected USB/Serial hardware ports.",
            "parameters": {"type": "object", "properties": {}}
        }
    },
    {
        "type": "function",
        "function": {
            "name": "git_operation",
            "description": "Executes Git version control operations (init, status, diff, commit).",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["init", "status", "diff", "commit"]},
                    "message": {"type": "string", "description": "Commit message"}
                },
                "required": ["action"]
            }
        }
    }
]


class ThinkTagStreamParser:
    """SSE parçalarına bölünen <think>...</think> etiketlerini güvenli biçimde ayrıştırır."""

    OPEN_TAG = "<think>"
    CLOSE_TAG = "</think>"

    def __init__(self):
        self.in_think = False
        self._buf = ""

    def feed(self, text):
        if not text:
            return []
        self._buf += text
        events = []

        while self._buf:
            tag = self.CLOSE_TAG if self.in_think else self.OPEN_TAG
            kind = "thought" if self.in_think else "chunk"
            idx = self._buf.find(tag)
            if idx != -1:
                if idx > 0:
                    events.append((kind, self._buf[:idx]))
                self._buf = self._buf[idx + len(tag):]
                self.in_think = not self.in_think
                continue

            # Parça sonunda yarım kalmış etiket öneki var mı kontrol et (örn: "<thi" veya "</thin")
            keep = 0
            max_check = min(len(self._buf), len(tag) - 1)
            for k in range(max_check, 0, -1):
                if tag.startswith(self._buf[-k:]):
                    keep = k
                    break

            emit_len = len(self._buf) - keep
            if emit_len > 0:
                events.append((kind, self._buf[:emit_len]))
                self._buf = self._buf[emit_len:]
            break

        return events

    def flush(self):
        if not self._buf:
            return []
        kind = "thought" if self.in_think else "chunk"
        rem = self._buf
        self._buf = ""
        return [(kind, rem)]


class LLMClient:
    @staticmethod
    def _encode_image_to_base64_url(img_path, max_dim=1024):
        """QImage kullanarak görseli yeniden boyutlandırır ve OpenAI Vision uyumlu data:image/jpeg;base64 üretir."""
        try:
            from PyQt6.QtGui import QImage
            from PyQt6.QtCore import QByteArray, QBuffer, QIODevice, Qt
            img = QImage(img_path)
            if img.isNull():
                return None
            if img.width() > max_dim or img.height() > max_dim:
                img = img.scaled(max_dim, max_dim, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            ba = QByteArray()
            buf = QBuffer(ba)
            buf.open(QIODevice.OpenModeFlag.WriteOnly)
            img.save(buf, "JPEG", 85)
            b64 = bytes(ba.toBase64()).decode("ascii")
            return f"data:image/jpeg;base64,{b64}"
        except Exception:
            try:
                with open(img_path, "rb") as bf:
                    b64 = base64.b64encode(bf.read()).decode("ascii")
                return f"data:image/jpeg;base64,{b64}"
            except Exception:
                return None

    @staticmethod
    def _convert_to_hybrid_messages(messages_list):
        """Tool mesajlarını ardışık user mesajları oluşturmadan tek user bloğunda birleştirir."""
        out = []
        for m in messages_list:
            role = m.get("role")
            if role == "tool":
                tool_line = f"[TOOL RESULT ({m.get('name')})]: {m.get('content')}"
                if out and out[-1].get("role") == "user" and isinstance(out[-1].get("content"), str):
                    out[-1]["content"] = out[-1]["content"] + "\n\n" + tool_line
                else:
                    out.append({"role": "user", "content": tool_line})
            elif role == "assistant" and "tool_calls" in m:
                mc = dict(m)
                mc.pop("tool_calls", None)
                if not mc.get("content"):
                    mc["content"] = "Tool call executed."
                out.append(mc)
            else:
                mc = dict(m)
                if (
                    role == "user"
                    and out
                    and out[-1].get("role") == "user"
                    and isinstance(out[-1].get("content"), str)
                    and isinstance(mc.get("content"), str)
                ):
                    out[-1]["content"] = out[-1]["content"] + "\n\n" + mc["content"]
                else:
                    out.append(mc)
        return out

    @staticmethod
    def _inject_multimodal_attachments(full_messages, attachments):
        """Eklenen metin, görsel (.png/.jpg), ses (.wav) ve video karelerini OpenAI Vision formatında mesaja ekler."""
        import tempfile

        # Eğer son mesaj bir tool çıktısıysa (Turn 2+ görsel inceleme), eski Turn-1 mesajını
        # geriye dönük bozmak yerine sonuna yeni bir user Vision mesajı ekle.
        target_msg = None
        if full_messages and full_messages[-1].get("role") == "tool":
            target_msg = {"role": "user", "content": "Visual media retrieved by tool for inspection:"}
            full_messages.append(target_msg)
        else:
            for m in reversed(full_messages):
                if m.get("role") == "user":
                    target_msg = m
                    break
        if target_msg is None:
            return

        orig_text = str(target_msg.get("content", ""))
        text_supplements = []
        image_parts = []
        tmp_root = os.path.realpath(tempfile.gettempdir())

        for att_path in attachments:
            if not att_path or not os.path.exists(att_path):
                continue
            ext = os.path.splitext(att_path)[1].lower()
            fname = os.path.basename(att_path)

            if ext in (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"):
                data_url = LLMClient._encode_image_to_base64_url(att_path)
                if data_url:
                    image_parts.append({
                        "type": "image_url",
                        "image_url": {"url": data_url}
                    })
                    text_supplements.append(f"[👁️ Attached Visual Image for Vision Inspection: {fname}]")
                # inspect_media_file tarafından /tmp içine üretilen geçici video karelerini temizle
                try:
                    if fname.startswith("vid_frame_") and os.path.realpath(att_path).startswith(tmp_root + os.sep):
                        os.unlink(att_path)
                except OSError:
                    pass
            elif ext in (".wav", ".mp3", ".ogg"):
                text_supplements.append(f"[🎧 Attached Audio File: {fname} ({os.path.getsize(att_path)} bytes)]")
            else:
                try:
                    with open(att_path, "r", encoding="utf-8", errors="replace") as af:
                        text_supplements.append(f"\n--- [Attached File: {fname}] ---\n{af.read(8000)}\n")
                except Exception:
                    pass

        combined_text = orig_text + ("\n\n" + "\n".join(text_supplements) if text_supplements else "")
        if image_parts:
            target_msg["content"] = [{"type": "text", "text": combined_text}] + image_parts
        else:
            target_msg["content"] = combined_text

    @staticmethod
    def _flatten_multimodal_messages(messages_list):
        """Model Vision desteklemiyorsa (HTTP 400), içerik dizilerini düz metne çevirir."""
        flattened = []
        for m in messages_list:
            mc = dict(m)
            cnt = mc.get("content")
            if isinstance(cnt, list):
                txt_blocks = [p.get("text", "") for p in cnt if isinstance(p, dict) and p.get("type") == "text"]
                mc["content"] = "\n".join(txt_blocks)
            flattened.append(mc)
        return flattened

    @staticmethod
    def stream_chat(messages, system_prompt=None, attachments=None):
        endpoint = settings.get_active_endpoint().rstrip("/")
        model = settings.get_active_model()

        if not endpoint.endswith("/chat/completions"):
            if not endpoint.endswith("/v1"):
                endpoint += "/v1"
            endpoint += "/chat/completions"

        full_messages = []
        if system_prompt:
            full_messages.append({"role": "system", "content": system_prompt})

        for msg in messages:
            full_messages.append(dict(msg))

        if attachments and full_messages:
            LLMClient._inject_multimodal_attachments(full_messages, attachments)

        api_key = settings.get_api_key() or "sk-local"
        headers = {
            "Content-Type": "application/json; charset=utf-8",
            "Authorization": f"Bearer {api_key}"
        }

        tool_mode = settings.get("tool_call_mode", "native")
        if tool_mode == "hybrid":
            payload = {
                "model": model,
                "messages": LLMClient._convert_to_hybrid_messages(full_messages),
                "stream": True
            }
        else:
            payload = {
                "model": model,
                "messages": full_messages,
                "tools": AGENT_TOOLS_SCHEMA,
                "stream": True
            }

        if not settings.get("use_server_defaults", True):
            temp = settings.get("temperature")
            top_p = settings.get("top_p")
            max_tok = settings.get("max_tokens")
            if temp is not None:
                payload["temperature"] = float(temp)
            if top_p is not None:
                payload["top_p"] = float(top_p)
            if max_tok:
                payload["max_tokens"] = int(max_tok)

        start_time = time.time()
        token_count = 0
        think_parser = ThinkTagStreamParser()
        tool_call_states = {}

        yield ("status", "⏳ Model promptu okuyor & analiz ediyor...")

        response = None
        try:
            response = requests.post(
                endpoint,
                headers=headers,
                data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                stream=True,
                timeout=(10, 600)
            )

            if response.status_code == 400:
                has_multimodal = any(isinstance(m.get("content"), list) for m in payload.get("messages", []))
                if has_multimodal:
                    response.close()
                    payload["messages"] = LLMClient._flatten_multimodal_messages(payload["messages"])
                    response = requests.post(
                        endpoint,
                        headers=headers,
                        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                        stream=True,
                        timeout=(10, 600)
                    )
                if response.status_code == 400 and "tools" in payload:
                    response.close()
                    payload.pop("tools", None)
                    payload["messages"] = LLMClient._convert_to_hybrid_messages(
                        LLMClient._flatten_multimodal_messages(full_messages)
                    )
                    response = requests.post(
                        endpoint,
                        headers=headers,
                        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                        stream=True,
                        timeout=(10, 600)
                    )

            if response.status_code != 200:
                err_text = response.content.decode("utf-8", errors="replace")[:300]
                yield ("error", f"Sunucu Hatası (HTTP {response.status_code}):\n{err_text}")
                return

            for line_bytes in response.iter_lines():
                if not line_bytes:
                    continue

                line = line_bytes.decode("utf-8", errors="replace").strip()
                if line.startswith("data:"):
                    line = line[5:].lstrip()

                if line == "[DONE]":
                    break

                try:
                    data = json.loads(line)
                    choices = data.get("choices", [])
                    if not choices:
                        continue

                    delta = choices[0].get("delta", {})

                    reasoning = delta.get("reasoning_content") or delta.get("reasoning")
                    if reasoning:
                        token_count += 1
                        yield ("thought", reasoning)

                    tool_calls = delta.get("tool_calls")
                    if tool_calls and isinstance(tool_calls, list):
                        for tc in tool_calls:
                            tc_idx = tc.get("index", 0)
                            if tc_idx not in tool_call_states:
                                tool_call_states[tc_idx] = {
                                    "id": tc.get("id") or f"call_{tc_idx}_{int(time.time()*1000)%100000}",
                                    "name": "",
                                    "args": ""
                                }
                            if tc.get("id"):
                                tool_call_states[tc_idx]["id"] = tc.get("id")

                            fn = tc.get("function", {})
                            if fn.get("name"):
                                tool_call_states[tc_idx]["name"] = fn.get("name")
                            if fn.get("arguments"):
                                arg_chunk = fn.get("arguments")
                                tool_call_states[tc_idx]["args"] += arg_chunk
                                token_count += max(1, len(arg_chunk) // 4)
                                yield ("tool_delta", (
                                    tool_call_states[tc_idx]["name"],
                                    arg_chunk,
                                    tool_call_states[tc_idx]["args"],
                                    tc_idx
                                ))

                    content = delta.get("content")
                    if content:
                        token_count += 1
                        for ev_kind, ev_text in think_parser.feed(content):
                            yield (ev_kind, ev_text)

                    elapsed = time.time() - start_time
                    tps = round(token_count / elapsed, 1) if elapsed > 0 else 0
                    yield ("stats", (token_count, tps))

                except Exception:
                    continue

            for ev_kind, ev_text in think_parser.flush():
                yield (ev_kind, ev_text)

            for idx, tdata in sorted(tool_call_states.items()):
                if tdata.get("name"):
                    yield ("tool_call_completed", (tdata["id"], tdata["name"], tdata["args"], idx))

        except requests.exceptions.ConnectionError:
            yield ("error", f"❌ Sunucuya bağlanılamadı: {endpoint}\nModel sunucunuzun (LM Studio / Ollama / vLLM) çalıştığından emin olun.")
        except Exception as e:
            yield ("error", f"İletişim Hatası: {str(e)}")
        finally:
            if response is not None:
                try:
                    response.close()
                except Exception:
                    pass
