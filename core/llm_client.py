import json
import time
import requests
from core.settings_manager import settings

class LLMClient:
    @staticmethod
    def stream_chat(messages, system_prompt=None, attachments=None):
        endpoint = settings.get_active_endpoint().rstrip("/")
        model = settings.get_active_model()
        temperature = float(settings.get("temperature", 0.7))

        if not endpoint.endswith("/chat/completions"):
            if not endpoint.endswith("/v1"):
                endpoint += "/v1"
            endpoint += "/chat/completions"

        full_messages = []
        if system_prompt:
            full_messages.append({"role": "system", "content": system_prompt})

        for msg in messages:
            full_messages.append(dict(msg))

        if attachments and full_messages and full_messages[-1]["role"] == "user":
            attached_context = "\n\n--- [Eklenen Dosyalar] ---\n"
            for att_path in attachments:
                try:
                    with open(att_path, "r", encoding="utf-8", errors="replace") as af:
                        attached_context += f"\nDosya: {att_path}\nİçerik:\n{af.read(4000)}\n"
                except Exception:
                    pass
            full_messages[-1]["content"] += attached_context

        headers = {
            "Content-Type": "application/json; charset=utf-8",
            "Authorization": "Bearer sk-local"
        }

        payload = {
            "model": model,
            "messages": full_messages,
            "temperature": temperature,
            "max_tokens": int(settings.get("max_tokens", 8192)),
            "stream": True
        }

        payload_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")

        start_time = time.time()
        token_count = 0
        in_think_block = False
        native_tool_name = None

        try:
            response = requests.post(
                endpoint,
                headers=headers,
                data=payload_bytes,
                stream=True,
                timeout=(10, 240)
            )

            if response.status_code != 200:
                err_text = response.content.decode("utf-8", errors="replace")[:300]
                yield ("error", f"Sunucu Hatası (HTTP {response.status_code}):\n{err_text}")
                return

            for line_bytes in response.iter_lines():
                if not line_bytes:
                    continue

                try:
                    line = line_bytes.decode("utf-8", errors="replace").strip()
                except Exception:
                    continue

                if line.startswith("data: "):
                    line = line[6:]

                if line == "[DONE]":
                    if native_tool_name:
                        yield ("chunk", "[/TOOL]")
                        native_tool_name = None
                    break

                try:
                    data = json.loads(line)
                    choices = data.get("choices", [])
                    if not choices:
                        continue

                    delta = choices[0].get("delta", {})

                    # 1. Reasoning / Düşünce içeriği
                    reasoning = delta.get("reasoning_content")
                    if reasoning:
                        token_count += 1
                        yield ("thought", reasoning)

                    # 2. OpenAI Native tool_calls desteği (LM Studio / Ollama native fonksiyon çağrısı)
                    tool_calls = delta.get("tool_calls")
                    if tool_calls and isinstance(tool_calls, list):
                        for tc in tool_calls:
                            fn = tc.get("function", {})
                            fn_name = fn.get("name")
                            fn_args = fn.get("arguments", "")
                            if fn_name and fn_name != native_tool_name:
                                if native_tool_name:
                                    yield ("chunk", "[/TOOL]\n")
                                native_tool_name = fn_name
                                yield ("chunk", f"\n[TOOL: {native_tool_name}]")
                            if fn_args:
                                token_count += 1
                                yield ("chunk", fn_args)

                    # 3. Normal içerik akışı
                    content = delta.get("content")
                    if content:
                        token_count += 1

                        if "<think>" in content:
                            in_think_block = True
                            parts = content.split("<think>")
                            if parts[0]:
                                yield ("chunk", parts[0])
                            if len(parts) > 1 and parts[1]:
                                yield ("thought", parts[1])
                            continue

                        if "</think>" in content:
                            in_think_block = False
                            parts = content.split("</think>")
                            if parts[0]:
                                yield ("thought", parts[0])
                            if len(parts) > 1 and parts[1]:
                                yield ("chunk", parts[1])
                            continue

                        if in_think_block:
                            yield ("thought", content)
                        else:
                            yield ("chunk", content)

                    elapsed = time.time() - start_time
                    tps = round(token_count / elapsed, 1) if elapsed > 0 else 0
                    yield ("stats", (token_count, tps))

                except Exception:
                    continue

        except requests.exceptions.ConnectionError:
            yield ("error", f"❌ Sunucuya bağlanılamadı: {endpoint}\nLütfen yerel model sunucunuzun açık olduğundan emin olun.")
        except Exception as e:
            yield ("error", f"İletişim Hatası: {str(e)}")
