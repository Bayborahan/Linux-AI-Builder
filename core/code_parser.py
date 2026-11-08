import re
import json

class HybridCodeParser:
    @staticmethod
    def normalize_path(path_str):
        if not path_str:
            return ""
        clean = str(path_str).strip().strip("'\"`“”«»*")
        clean = clean.replace("\\", "/")
        clean = re.sub(r'^(\./|/)+', '', clean)
        clean = re.sub(r'^active-project/', '', clean, flags=re.IGNORECASE)
        return clean.strip()

    @staticmethod
    def is_valid_completed_filename(fname):
        if not fname or len(fname) < 4:
            return False
        return bool(re.search(r'\.[a-zA-Z0-9_-]{1,8}$', fname))

    @staticmethod
    def extract_partial_json_string(raw_str, key):
        pattern = rf'"{re.escape(key)}"\s*:\s*"'
        match = re.search(pattern, raw_str)
        if not match:
            return None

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
                    else: result.append(nxt)
                    i += 2
                    continue
                else:
                    break
            elif ch == '"':
                rest = raw_str[i + 1:].lstrip()
                if not rest or rest.startswith(('}', ',', '[/TOOL]', '</tool_call>')):
                    break
                result.append('"')
                i += 1
            else:
                result.append(ch)
                i += 1

        return "".join(result)

    @staticmethod
    def extract_live_streaming_file(raw_response):
        last_tool_pos = max(
            raw_response.rfind("[TOOL:"),
            raw_response.rfind("<tool_call>"),
            raw_response.rfind('"tool"')
        )
        if last_tool_pos != -1:
            sub = raw_response[last_tool_pos:]
            if "[/TOOL]" not in sub and "</tool_call>" not in sub:
                fpath = (
                    HybridCodeParser.extract_partial_json_string(sub, "file_path")
                    or HybridCodeParser.extract_partial_json_string(sub, "path")
                    or HybridCodeParser.extract_partial_json_string(sub, "filename")
                )
                content = (
                    HybridCodeParser.extract_partial_json_string(sub, "content")
                    or HybridCodeParser.extract_partial_json_string(sub, "code")
                    or HybridCodeParser.extract_partial_json_string(sub, "replace_string")
                )
                if fpath:
                    norm = HybridCodeParser.normalize_path(fpath)
                    if HybridCodeParser.is_valid_completed_filename(norm):
                        return norm, (content if content is not None else "")

        fence_matches = list(re.finditer(r'```(\w+)?(?:[ \t]+([^\n`]+))?\n', raw_response))
        if fence_matches:
            last_m = fence_matches[-1]
            after_fence = raw_response[last_m.end():]
            if "```" not in after_fence:
                lang = (last_m.group(1) or "").lower()
                if lang != "json":
                    header_path = (last_m.group(2) or "").strip()
                    if not header_path:
                        before_text = raw_response[:last_m.start()]
                        header_path = HybridCodeParser._find_filename_before_block(before_text, lang)
                    if header_path:
                        norm = HybridCodeParser.normalize_path(header_path)
                        if HybridCodeParser.is_valid_completed_filename(norm):
                            return norm, after_fence

        return None, None

    @staticmethod
    def _find_filename_before_block(before_text, lang):
        lines = [l.strip() for l in before_text.splitlines() if l.strip()][-4:]
        for line in reversed(lines):
            m = re.search(r'(?:[\*`#]+|\b(?:DOSYA|FILE|File|Dosya):\s*)([a-zA-Z0-9_\-\./]+\.[a-zA-Z0-9]+)', line)
            if m:
                return m.group(1)
        default_map = {
            "html": "index.html", "css": "styles.css", "js": "script.js",
            "javascript": "script.js", "python": "main.py", "py": "main.py"
        }
        return default_map.get(lang, "")

    @staticmethod
    def compress_assistant_response_for_history(text):
        def replace_content(match):
            prefix = match.group(1)
            suffix = match.group(2)
            return f'{prefix}"(bu dosyanın kodları başarıyla diske yazıldı)"{suffix}'

        compressed = re.sub(
            r'("content"\s*:\s*")(?:[^"\\]|\\.)*(")',
            replace_content,
            text,
            flags=re.DOTALL
        )
        return compressed

    @staticmethod
    def parse_all_actions(text):
        calls = []
        seen_files = set()

        def add_call(t_name, args_dict):
            if not t_name or not isinstance(args_dict, dict):
                return
            if t_name == "create_file":
                fp = HybridCodeParser.normalize_path(
                    args_dict.get("file_path") or args_dict.get("path") or args_dict.get("filename") or ""
                )
                cnt = args_dict.get("content") if "content" in args_dict else args_dict.get("code", "")
                if fp and isinstance(cnt, str) and HybridCodeParser.is_valid_completed_filename(fp):
                    seen_files.add(fp)
                    calls.append(("create_file", {"file_path": fp, "content": cnt}))
                    return
            calls.append((t_name, args_dict))

        tag_pattern = re.compile(r'\[TOOL:\s*(\w+)\](.*?)(?:\[/TOOL\]|(?=\[TOOL:)|$)', re.DOTALL)
        for m in tag_pattern.finditer(text):
            t_name = m.group(1).strip()
            raw_json = m.group(2).strip()
            parsed = HybridCodeParser._robust_json_parse(t_name, raw_json)
            if parsed:
                add_call(t_name, parsed)

        tc_pattern = re.compile(r'<tool_call>(.*?)(?:</tool_call>|$)', re.DOTALL)
        for m in tc_pattern.finditer(text):
            raw_json = m.group(1).strip()
            try:
                d = json.loads(raw_json)
                t_name = d.get("name") or d.get("tool")
                args = d.get("arguments") or d.get("parameters") or d
                if isinstance(args, str):
                    args = json.loads(args)
                add_call(t_name, args)
            except Exception:
                t_name = HybridCodeParser.extract_partial_json_string(raw_json, "name") or HybridCodeParser.extract_partial_json_string(raw_json, "tool")
                if t_name:
                    parsed = HybridCodeParser._robust_json_parse(t_name, raw_json)
                    if parsed:
                        add_call(t_name, parsed)

        json_blocks = re.findall(r'```(?:json)?\s*(\{.*?\})\s*```', text, re.DOTALL)
        for jb in json_blocks:
            if '"tool"' in jb or '"name"' in jb or '"file_path"' in jb:
                try:
                    d = json.loads(jb)
                    t_name = d.get("tool") or d.get("name") or ("create_file" if "content" in d else "")
                    args = d.get("arguments") or d.get("parameters") or d
                    add_call(t_name, args)
                except Exception:
                    t_name = HybridCodeParser.extract_partial_json_string(jb, "tool") or "create_file"
                    parsed = HybridCodeParser._robust_json_parse(t_name, jb)
                    if parsed:
                        add_call(t_name, parsed)

        clean_for_md = re.sub(r'\[TOOL:\s*\w+\].*?(?:\[/TOOL\]|$)', '', text, flags=re.DOTALL)
        clean_for_md = re.sub(r'<tool_call>.*?(?:</tool_call>|$)', '', clean_for_md, flags=re.DOTALL)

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
            if norm_p and norm_p not in seen_files and HybridCodeParser.is_valid_completed_filename(norm_p) and len(code_body.strip()) > 10:
                add_call("create_file", {"file_path": norm_p, "content": code_body})

        return calls

    @staticmethod
    def _robust_json_parse(tool_name, raw_json):
        try:
            d = json.loads(raw_json)
            if isinstance(d, dict):
                if "arguments" in d and isinstance(d["arguments"], dict):
                    return d["arguments"]
                return d
        except Exception:
            pass

        extracted = {}
        for key in ("file_path", "path", "filename", "content", "code", "search_string", "replace_string", "command", "query"):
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
        """
        Sohbet balonundan hem tamamlanmış hem de o an yazılmakta olan yarım [TOOL:...
        veya <tool_call> bloklarını tamamen temizler! Asla sızıntı yapmaz.
        """
        # 1. Tamamlanmış veya devam eden [TOOL:... bloklarını sil
        s = re.sub(r'\[TOOL:.*?(?:\[/TOOL\]|$)', '', text, flags=re.DOTALL)
        # 2. Henüz yazılmakta olan yarım '[', '[T', '[TOO', '[TOOL' kuyruklarını gizle
        s = re.sub(r'\[(?:T(?:O(?:O(?:L)?)?)?)?$', '', s)
        # 3. <tool_call> bloklarını sil
        s = re.sub(r'<tool_call>.*?(?:</tool_call>|$)', '', s, flags=re.DOTALL)
        s = re.sub(r'<(?:t(?:o(?:o(?:l(?:_(?:c(?:a(?:l(?:l)?)?)?)?)?)?)?)?)?$', '', s)
        # 4. JSON tool bloklarını ve büyük kod bloklarını sil
        s = re.sub(r'```(?:json)?\s*\{\s*"(?:tool|name)".*?(?:```|$)', '', s, flags=re.DOTALL)
        def replace_large_code(m):
            return "" if len(m.group(0).splitlines()) > 5 else m.group(0)
        s = re.sub(r'```\w*.*?```', replace_large_code, s, flags=re.DOTALL)
        s = re.sub(r'```\w*[^\n]*\n.*$', '', s, flags=re.DOTALL)
        return s.strip()
