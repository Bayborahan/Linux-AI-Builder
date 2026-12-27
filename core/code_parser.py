import re
import json
import difflib

class HybridCodeParser:
    @staticmethod
    def normalize_path(path_str):
        if not path_str:
            return ""
        clean = str(path_str).strip().strip("'\"`“”«»*").replace("\\", "/")
        clean = re.sub(r'^(\./|/)+', '', clean)
        clean = re.sub(r'^active-project/', '', clean, flags=re.IGNORECASE)
        return clean.strip()

    KNOWN_EXTENSIONLESS_FILES = {
        "makefile", "dockerfile", "containerfile", "license", "licence", "readme",
        "changelog", "procfile", "vagrantfile", "gemfile", "rakefile", "justfile",
        "cmakelists.txt", ".gitignore", ".gitattributes", ".env", ".env.example",
        ".editorconfig", ".htaccess", ".dockerignore", ".npmrc", ".eslintrc", ".prettierrc",
    }

    @staticmethod
    def is_valid_completed_filename(fname):
        if not fname or len(fname) < 2 or "\n" in fname or "\r" in fname:
            return False
        if " " in fname or fname.startswith("{") or fname.startswith("["):
            return False
        base = fname.rsplit("/", 1)[-1].lower()
        if base in HybridCodeParser.KNOWN_EXTENSIONLESS_FILES:
            return True
        if base.startswith(".") and len(base) >= 3 and re.match(r'^\.[a-zA-Z0-9._-]+$', base):
            return True
        return bool(re.search(r'\.[a-zA-Z0-9_-]{1,12}$', base))

    @staticmethod
    def strip_line_numbers(code_str):
        """Model yanlışlıkla '12 | ' satır numaralarını kopyalarsa otomatik temizler."""
        if not code_str:
            return code_str
        lines = code_str.splitlines()
        cleaned = []
        has_numbered = sum(1 for l in lines[:5] if re.match(r'^\s*\d+\s*\|\s?', l))
        if has_numbered >= 2 or (len(lines) == 1 and re.match(r'^\s*\d+\s*\|\s?', lines[0])):
            for l in lines:
                cleaned.append(re.sub(r'^\s*\d+\s*\|\s?', '', l))
            return "\n".join(cleaned)
        return code_str

    @staticmethod
    def smart_replace_code(content, search_str, replace_str):
        if not content or not search_str:
            return content

        search_str = HybridCodeParser.strip_line_numbers(search_str)
        replace_str = HybridCodeParser.strip_line_numbers(replace_str)

        if search_str in content:
            return content.replace(search_str, replace_str, 1)

        c_norm = content.replace("\r\n", "\n")
        s_norm = search_str.replace("\r\n", "\n")
        r_norm = replace_str.replace("\r\n", "\n")
        if s_norm in c_norm:
            return c_norm.replace(s_norm, r_norm, 1)

        s_stripped = s_norm.strip()
        if s_stripped and s_stripped in c_norm:
            return c_norm.replace(s_stripped, r_norm.strip(), 1)

        s_raw_lines = s_norm.splitlines()
        s_stripped_lines = [l.strip() for l in s_raw_lines]
        if not any(s_stripped_lines):
            return content

        c_lines = c_norm.splitlines()
        start_idx = -1
        end_idx = -1

        # 1. Birebir satır sayısıyla boşluk-duyarsız eşleşme (boş satırları korur)
        n_s = len(s_stripped_lines)
        for i in range(len(c_lines) - n_s + 1):
            if all(c_lines[i + j].strip() == s_stripped_lines[j] for j in range(n_s)):
                start_idx = i
                end_idx = i + n_s
                break

        # 2. Boş satır farklarını tolere eden boş olmayan satır dizisi eşleşmesi
        if start_idx == -1:
            non_empty_s = [l for l in s_stripped_lines if l]
            non_empty_c = [(idx, cl.strip()) for idx, cl in enumerate(c_lines) if cl.strip()]
            n_ne = len(non_empty_s)
            for pos in range(len(non_empty_c) - n_ne + 1):
                if all(non_empty_c[pos + j][1] == non_empty_s[j] for j in range(n_ne)):
                    start_idx = non_empty_c[pos][0]
                    end_idx = non_empty_c[pos + n_ne - 1][0] + 1
                    break

        # 3. Esnek blok yakalama: YALNIZCA ilk VE son boş olmayan satırlar makul aralıkta eşleşirse
        if start_idx == -1:
            non_empty_s = [l for l in s_stripped_lines if l]
            if len(non_empty_s) >= 2:
                first_s, last_s = non_empty_s[0], non_empty_s[-1]
                max_span = max(len(s_raw_lines) + 8, int(len(s_raw_lines) * 1.5))
                for i, cl in enumerate(c_lines):
                    if cl.strip() == first_s:
                        search_limit = min(len(c_lines), i + max_span)
                        for k in range(i + 1, search_limit):
                            if c_lines[k].strip() == last_s:
                                start_idx = i
                                end_idx = k + 1
                                break
                        if start_idx != -1:
                            break

        if start_idx != -1 and end_idx > start_idx:
            before = c_lines[:start_idx]
            after = c_lines[end_idx:]
            rep_lines = r_norm.splitlines()
            return "\n".join(before + rep_lines + after)

        return content

    @staticmethod
    def find_search_block_range(orig_code, search_str):
        """Orijinal kod içinde search_str bloğunun başlangıç ve bitiş satır indekslerini bulur."""
        if not orig_code or not search_str:
            return 0, 1
        search_str = HybridCodeParser.strip_line_numbers(search_str)
        c_lines = orig_code.replace("\r\n", "\n").splitlines()
        s_raw_lines = [l for l in search_str.replace("\r\n", "\n").splitlines() if l.strip()]
        if not s_raw_lines:
            return 0, 1

        first_clean = s_raw_lines[0].strip()
        start_idx = 0
        found = False
        for i, cl in enumerate(c_lines):
            if cl.strip() == first_clean:
                match = True
                for j in range(min(len(s_raw_lines), 3)):
                    if i + j >= len(c_lines) or s_raw_lines[j].strip() not in c_lines[i + j].strip():
                        match = False
                        break
                if match:
                    start_idx = i
                    found = True
                    break

        if not found:
            for i, cl in enumerate(c_lines):
                if first_clean in cl:
                    start_idx = i
                    break

        span = max(1, len(search_str.replace("\r\n", "\n").splitlines()))
        return start_idx, min(len(c_lines), start_idx + span)

    @staticmethod
    def build_live_single_view_diff(orig_code, search_str, partial_replace):
        """
        Tekil editör görünümünde canlı düzenleme yapılırken:
        - Yeni yazılan satırları (Yeşil) üstte,
        - Henüz değiştirilmekte olan eski satırları (Kırmızı) hemen altında tutar.
        Döndürür: (preview_code, red_line_indices, green_line_indices, active_cursor_line)
        """
        if not orig_code or not search_str:
            return orig_code, [], [], 0

        search_str = HybridCodeParser.strip_line_numbers(search_str)
        c_lines = orig_code.replace("\r\n", "\n").splitlines()
        start_idx, end_idx = HybridCodeParser.find_search_block_range(orig_code, search_str)
        old_block_lines = c_lines[start_idx:end_idx]

        if partial_replace is None:
            # Henüz sadece search_string akıyor: silinecek/değişecek satırları KIRMIZI işaretle
            red_lines = list(range(start_idx, end_idx))
            return orig_code, red_lines, [], max(0, end_idx - 1)

        partial_replace = HybridCodeParser.strip_line_numbers(partial_replace)
        rep_lines = partial_replace.replace("\r\n", "\n").splitlines()

        # Yeni satırlar (Yeşil) + kalan eski satırlar (Kırmızı) bir arada gösterilir
        green_count = len(rep_lines)
        remaining_old = old_block_lines[min(len(old_block_lines), green_count):]
        if not remaining_old and old_block_lines:
            # En az 1 satır eski kodu kırmızı referans olarak veya tamamlanan bloğu göster
            remaining_old = []

        combined = c_lines[:start_idx] + rep_lines + remaining_old + c_lines[end_idx:]
        green_lines = list(range(start_idx, start_idx + green_count))
        red_start = start_idx + green_count
        red_lines = list(range(red_start, red_start + len(remaining_old)))
        active_line = max(0, (start_idx + green_count - 1) if green_count > 0 else start_idx)
        return "\n".join(combined), red_lines, green_lines, active_line

    @staticmethod
    def extract_diff_line_ranges(orig_code, modified_code):
        orig_lines = orig_code.replace("\r\n", "\n").splitlines()
        mod_lines = modified_code.replace("\r\n", "\n").splitlines()
        matcher = difflib.SequenceMatcher(None, orig_lines, mod_lines)
        deleted_lines = []
        added_lines = []
        for tag, alo, ahi, blo, bhi in matcher.get_opcodes():
            if tag in ('replace', 'delete'):
                deleted_lines.extend(range(alo, ahi))
            if tag in ('replace', 'insert'):
                added_lines.extend(range(blo, bhi))
        return deleted_lines, added_lines

    @staticmethod
    def estimate_edit_lines(orig_code, search_str, partial_replace):
        if not orig_code or not search_str:
            return [0], [0]
        start_idx, end_idx = HybridCodeParser.find_search_block_range(orig_code, search_str)
        del_lines = list(range(start_idx, end_idx))
        if not partial_replace:
            return del_lines, []
        add_count = max(1, len(partial_replace.replace("\r\n", "\n").splitlines()))
        add_lines = list(range(start_idx, start_idx + add_count))
        return del_lines, add_lines

    @staticmethod
    def extract_xml_param(raw_str, param_name):
        pattern = rf'<(?:parameter|param|arg)[^>]*?(?:name=[\'"]?)?{re.escape(param_name)}[\'"]?>(?:\r?\n)?(.*?)(?:</(?:parameter|param|arg)>|</function>|</tool_call>|$)'
        m = re.search(pattern, raw_str, re.DOTALL | re.IGNORECASE)
        if m:
            return m.group(1)
        return None

    @staticmethod
    def extract_partial_json_string(raw_str, key):
        xml_val = HybridCodeParser.extract_xml_param(raw_str, key)
        if xml_val is not None:
            return xml_val

        pattern = rf'"{re.escape(key)}"\s*:\s*"'
        match = re.search(pattern, raw_str)
        if not match:
            return None

        is_code_field = key in ("content", "code", "replace_string", "search_string")
        start_idx = match.end()
        result = []
        i = start_idx
        n = len(raw_str)

        while i < n:
            ch = raw_str[i]
            if ch == '\\':
                if i + 1 < n:
                    nxt = raw_str[i + 1]
                    if nxt == 'n': result.append('\n')
                    elif nxt == 'r': result.append('\r')
                    elif nxt == 't': result.append('\t')
                    elif nxt == '"': result.append('"')
                    elif nxt == '\\': result.append('\\')
                    elif nxt == '/': result.append('/')
                    elif nxt == 'u' and i + 5 < n:
                        try:
                            result.append(chr(int(raw_str[i+2:i+6], 16)))
                            i += 6
                            continue
                        except Exception:
                            result.append(nxt)
                    else:
                        result.append(nxt)
                    i += 2
                    continue
                else:
                    break
            elif ch == '"':
                rest = raw_str[i + 1:].lstrip()
                if is_code_field:
                    if not rest:
                        break
                    if re.match(r'^,\s*"(?:file_path|path|filename|content|code|search_string|replace_string)"\s*:', rest):
                        break
                    if re.match(r'^\}\s*\}?\s*(?:\[/TOOL\]|</tool_call>|```|\[TOOL:|<tool_call>|$)', rest):
                        break
                    result.append('"')
                    i += 1
                else:
                    if not rest or rest.startswith(('}', ',', '[/TOOL]', '</tool_call>')):
                        break
                    result.append('"')
                    i += 1
            else:
                result.append(ch)
                i += 1

        return "".join(result)

    @staticmethod
    def extract_live_streaming_tool(raw_response):
        if "<CODE_EDIT>" in raw_response:
            last_edit = raw_response.rfind("<CODE_EDIT>")
            sub = raw_response[last_edit:]
            if "</CODE_EDIT>" not in sub:
                fp_m = re.search(r'<FILE_PATH>(.*?)(?:</FILE_PATH>|$)', sub, re.DOTALL)
                search_m = re.search(r'<SEARCH>(.*?)(?:</SEARCH>|$)', sub, re.DOTALL)
                replace_m = re.search(r'<REPLACE>(.*?)(?:</REPLACE>|$)', sub, re.DOTALL)
                if fp_m:
                    norm_fp = HybridCodeParser.normalize_path(fp_m.group(1))
                    if HybridCodeParser.is_valid_completed_filename(norm_fp):
                        s_str = search_m.group(1).strip("\r\n") if search_m else ""
                        r_str = replace_m.group(1).strip("\r\n") if replace_m else None
                        return "edit_file", norm_fp, (s_str, r_str)

        last_tool_pos = max(
            raw_response.rfind("[TOOL:"),
            raw_response.rfind("<tool_call>"),
            raw_response.rfind("<function=")
        )
        if last_tool_pos != -1:
            sub = raw_response[last_tool_pos:]
            if "[/TOOL]" not in sub and "</tool_call>" not in sub and "</function>" not in sub:
                is_edit = any(k in sub for k in (
                    "[TOOL: edit_file", '"name": "edit_file"', '"name":"edit_file"',
                    "<function=edit_file", '"tool": "edit_file"', '"search_string"'
                ))
                is_create = any(k in sub for k in (
                    "[TOOL: create_file", '"name": "create_file"', '"name":"create_file"',
                    "<function=create_file", '"tool": "create_file"', '"content"'
                )) and not is_edit

                fpath = (
                    HybridCodeParser.extract_partial_json_string(sub, "file_path")
                    or HybridCodeParser.extract_partial_json_string(sub, "path")
                    or HybridCodeParser.extract_partial_json_string(sub, "filename")
                )

                if fpath:
                    norm = HybridCodeParser.normalize_path(fpath)
                    if HybridCodeParser.is_valid_completed_filename(norm):
                        if is_edit:
                            s_str = HybridCodeParser.extract_partial_json_string(sub, "search_string") or ""
                            r_str = HybridCodeParser.extract_partial_json_string(sub, "replace_string")
                            return "edit_file", norm, (s_str, r_str)
                        elif is_create:
                            content = (
                                HybridCodeParser.extract_partial_json_string(sub, "content")
                                or HybridCodeParser.extract_partial_json_string(sub, "code")
                            )
                            return "create_file", norm, (content if content is not None else "")

        fence_matches = list(re.finditer(r'```(\w+)?(?:[ \t]+([^\n`]+))?\n', raw_response))
        if fence_matches:
            last_m = fence_matches[-1]
            after_fence = raw_response[last_m.end():]
            if "```" not in after_fence:
                lang = (last_m.group(1) or "").lower()
                if lang not in ("json", "bash", "sh", "shell", "text"):
                    header_path = (last_m.group(2) or "").strip()
                    if not header_path:
                        before_text = raw_response[:last_m.start()]
                        header_path = HybridCodeParser._find_filename_before_block(before_text, lang)
                    if header_path:
                        norm = HybridCodeParser.normalize_path(header_path)
                        if HybridCodeParser.is_valid_completed_filename(norm):
                            return "create_file", norm, after_fence

        return None, None, None

    @staticmethod
    def _find_filename_before_block(before_text, lang):
        lines = [l.strip() for l in before_text.splitlines() if l.strip()][-4:]
        for line in reversed(lines):
            m = re.search(r'(?:[\*`#\'"]+|\b(?:DOSYA|FILE|File|Dosya|Sayfa):\s*)([a-zA-Z0-9_\-\./]+\.[a-zA-Z0-9]+)', line)
            if m:
                return m.group(1)
        default_map = {
            "html": "index.html", "css": "styles.css", "js": "script.js",
            "javascript": "script.js", "python": "main.py", "py": "main.py",
            "cpp": "main.cpp", "c": "main.c", "ino": "sketch.ino"
        }
        return default_map.get(lang, "")

    @staticmethod
    def parse_all_actions(text):
        calls = []
        seen_create_files = set()

        def add_call(t_name, args_dict):
            if not t_name or not isinstance(args_dict, dict):
                return
            if t_name == "create_file":
                fp = HybridCodeParser.normalize_path(
                    args_dict.get("file_path") or args_dict.get("path") or args_dict.get("filename") or ""
                )
                cnt = args_dict.get("content") if "content" in args_dict else args_dict.get("code", "")
                if fp and isinstance(cnt, str) and HybridCodeParser.is_valid_completed_filename(fp):
                    seen_create_files.add(fp)
                    calls.append(("create_file", {"file_path": fp, "content": cnt}))
                    return
            elif t_name == "edit_file":
                fp = HybridCodeParser.normalize_path(
                    args_dict.get("file_path") or args_dict.get("path") or args_dict.get("filename") or ""
                )
                s_str = args_dict.get("search_string", "")
                r_str = args_dict.get("replace_string", "")
                if fp and s_str:
                    calls.append(("edit_file", {
                        "file_path": fp,
                        "search_string": HybridCodeParser.strip_line_numbers(s_str),
                        "replace_string": HybridCodeParser.strip_line_numbers(r_str)
                    }))
                    return
            calls.append((t_name, args_dict))

        edit_pattern = re.compile(
            r'<CODE_EDIT>\s*<FILE_PATH>(.*?)</FILE_PATH>\s*<SEARCH>(.*?)</SEARCH>\s*<REPLACE>(.*?)</REPLACE>\s*</CODE_EDIT>',
            re.DOTALL
        )
        for m in edit_pattern.finditer(text):
            fp = HybridCodeParser.normalize_path(m.group(1))
            search_str = m.group(2).strip("\n\r")
            replace_str = m.group(3).strip("\n\r")
            if fp and search_str:
                add_call("edit_file", {
                    "file_path": fp,
                    "search_string": search_str,
                    "replace_string": replace_str
                })

        tag_pattern = re.compile(r'\[TOOL:\s*(\w+)\](.*?)(?:\[/TOOL\]|(?=\[TOOL:)|$)', re.DOTALL)
        for m in tag_pattern.finditer(text):
            t_name = m.group(1).strip()
            raw_json = m.group(2).strip()
            parsed = HybridCodeParser._robust_json_parse(raw_json)
            if parsed:
                add_call(t_name, parsed)

        tc_pattern = re.compile(r'<tool_call>(.*?)(?:</tool_call>|$)', re.DOTALL)
        for m in tc_pattern.finditer(text):
            raw_body = m.group(1).strip()
            fn_xml = re.search(r'<function=(\w+)>(.*?)(?:</function>|$)', raw_body, re.DOTALL)
            if fn_xml:
                t_name = fn_xml.group(1).strip()
                parsed = HybridCodeParser._robust_json_parse(fn_xml.group(2))
                if parsed:
                    add_call(t_name, parsed)
                continue

            parsed = HybridCodeParser._robust_json_parse(raw_body)
            if parsed:
                t_name = parsed.get("name") or parsed.get("tool")
                args = parsed.get("arguments") or parsed.get("parameters") or parsed
                if isinstance(args, str):
                    args = HybridCodeParser._robust_json_parse(args) or {}
                if not t_name:
                    if "search_string" in args: t_name = "edit_file"
                    elif "content" in args: t_name = "create_file"
                    elif "command" in args: t_name = "execute_command"
                add_call(t_name, args)

        clean_for_md = re.sub(r'\[TOOL:\s*\w+\].*?(?:\[/TOOL\]|$)', '', text, flags=re.DOTALL)
        clean_for_md = re.sub(r'<tool_call>.*?(?:</tool_call>|$)', '', clean_for_md, flags=re.DOTALL)
        clean_for_md = re.sub(r'<CODE_EDIT>.*?</CODE_EDIT>', '', clean_for_md, flags=re.DOTALL)

        md_pattern = re.compile(r'```(\w+)(?:[ \t]+([^\n`]+))?\n(.*?)```', re.DOTALL)
        for m in md_pattern.finditer(clean_for_md):
            lang = (m.group(1) or "").lower()
            if lang in ("json", "text", "bash", "sh", "shell"):
                continue
            header_path = (m.group(2) or "").strip()
            code_body = m.group(3)
            if not header_path:
                before_text = clean_for_md[:m.start()]
                header_path = HybridCodeParser._find_filename_before_block(before_text, lang)
            norm_p = HybridCodeParser.normalize_path(header_path)
            if norm_p and norm_p not in seen_create_files and HybridCodeParser.is_valid_completed_filename(norm_p) and len(code_body.strip()) > 10:
                add_call("create_file", {"file_path": norm_p, "content": code_body})

        return calls

    @staticmethod
    def _robust_json_parse(raw_json):
        try:
            d = json.loads(raw_json)
            if isinstance(d, dict):
                if "name" in d or "tool" in d:
                    return d
                return d.get("arguments", d)
        except Exception:
            pass

        extracted = {}
        fn_m = re.search(r'"(?:name|tool)"\s*:\s*"([^"]+)"', raw_json) or re.search(r'<function=(\w+)>', raw_json)
        if fn_m:
            extracted["name"] = fn_m.group(1)

        for key in (
            "project_name", "project_type", "title", "file_path", "save_path", "path", "filename",
            "old_path", "new_path", "source_path", "dest_path", "sub_dir", "content", "code",
            "search_string", "replace_string", "command", "query", "search_type", "package_name",
            "manager", "font_name", "weights", "sound_type", "url", "library_name", "action",
            "selector", "value", "message"
        ):
            val = HybridCodeParser.extract_partial_json_string(raw_json, key)
            if val is not None:
                extracted[key] = val

        if "file_path" not in extracted and ("path" in extracted or "filename" in extracted):
            extracted["file_path"] = extracted.get("path") or extracted.get("filename")
        if "content" not in extracted and "code" in extracted:
            extracted["content"] = extracted["code"]

        return extracted if extracted else None

    @staticmethod
    def strip_tools_and_code_for_chat(text):
        """Sohbet baloncuğuna hiçbir araç çağrısının veya kod bloğunun (akış esnasında bile) sızmamasını sağlar."""
        s = re.sub(r'\[TOOL\b.*?(?:\[/TOOL\]|$)', '', text, flags=re.DOTALL | re.IGNORECASE)
        s = re.sub(r'<tool_call\b.*?(?:</tool_call>|$)', '', s, flags=re.DOTALL | re.IGNORECASE)
        s = re.sub(r'<function\b.*?(?:</function>|$)', '', s, flags=re.DOTALL | re.IGNORECASE)
        s = re.sub(r'<CODE_EDIT\b.*?(?:</CODE_EDIT>|$)', '', s, flags=re.DOTALL | re.IGNORECASE)
        s = re.sub(r'```.*?(?:```|$)', '', s, flags=re.DOTALL)
        # Akış sonunda henüz tamamlanmamış kısmi etiket başlangıçlarını temizle
        # (Normal metin içindeki '< 10' gibi ifadeleri asla kesmez)
        s = re.sub(
            r'(?:'
            r'\[(?:T|TO|TOO|TOOL(?::[^\]]*)?)'
            r'|<(?:t|to|too|tool|tool_|tool_c|tool_ca|tool_cal|tool_call\b[^>]*)'
            r'|<(?:f|fu|fun|func|funct|functi|functio|function\b[^>]*)'
            r'|<(?:C|CO|COD|CODE|CODE_|CODE_E|CODE_ED|CODE_EDI|CODE_EDIT\b[^>]*)'
            r'|`{1,3}\w*'
            r')\s*$',
            '',
            s,
        )
        s = re.sub(r'\n{3,}', '\n\n', s)
        return s.strip()
