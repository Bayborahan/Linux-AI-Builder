#!/usr/bin/env bash
set -e

TIMESTAMP=$(date +"%Y-%m-%d %H:%M")
GIT_REV=$(git log -1 --format="%h (%ci)" 2>/dev/null || echo "Git deposu henüz başlatılmadı")

rm -f CONTEXT.md CONTEXT_*.md

OUT_1="CONTEXT_1_CORE.md"
OUT_2="CONTEXT_2_UI_LANG_ASSETS.md"
OUT_3="CONTEXT_3_EDITOR_CHAT.md"
OUT_4="CONTEXT_4_IDE_WIDGETS.md"

init_context_file() {
  local target="$1"
  local title="$2"
  cat << HEADER > "$target"
# AI BUILDER - $title
- **Tarih:** $TIMESTAMP
- **Git Commit:** $GIT_REV
- **Mimari:** Python 3 + PyQt6 + QScintilla + QWebEngine (Native Linux PTY Shell)

---
HEADER
}

append_file() {
  local target="$1"
  local filepath="$2"
  [ -f "$filepath" ] || return 0

  local clean_path="${filepath#./}"
  local ext="${clean_path##*.}"
  local lang_syntax="text"

  case "$ext" in
    py) lang_syntax="python" ;;
    sh) lang_syntax="bash" ;;
    json) lang_syntax="json" ;;
    yml|yaml) lang_syntax="yaml" ;;
    md) lang_syntax="markdown" ;;
    qss|css) lang_syntax="css" ;;
    svg|xml) lang_syntax="xml" ;;
    desktop|ini|txt|gitignore) lang_syntax="text" ;;
    *) lang_syntax="text" ;;
  esac

  {
    echo ""
    echo "### Dosya: $clean_path"
    echo "\`\`\`$lang_syntax"
    cat "$filepath"
    echo ""
    echo "\`\`\`"
  } >> "$target"
}

echo ">>> AI Builder (PyQt6) için modüler CONTEXT dosyaları oluşturuluyor ($TIMESTAMP)..."

# ==============================================================================
# 1. PARÇA: DİZİN AĞACI + KÖK YAPILANDIRMALAR + .github + core/
# ==============================================================================
init_context_file "$OUT_1" "BÖLÜM 1: MİMARİ, KÖK YAPILANDIRMALAR VE CORE MOTORU"

{
  echo ""
  echo "## 1. PROJE DİZİN AĞACI"
  echo '```text'
  find . \
    -not -path "*/.git/*" -not -name ".git" \
    -not -path "*/venv*" \
    -not -path "*/.venv*" \
    -not -path "*/__pycache__*" \
    -not -path "*/dist*" \
    -not -path "*/build*" \
    -not -path "*.egg-info*" \
    -not -name "*.pyc" \
    -not -name "*.pyo" \
    -not -name "CONTEXT*.md" \
    | sort
  echo '```'
  echo ""
  echo "## 2. KÖK DOSYALAR, CI/CD VE CORE MODÜLLERİ"
} >> "$OUT_1"

# Kök dizindeki kaynak ve yapılandırma dosyaları
find . -maxdepth 1 -type f \
  \( -name "*.py" -o -name "*.sh" -o -name "*.txt" -o -name "*.md" -o -name "*.yml" -o -name "*.yaml" -o -name ".gitignore" -o -name "*.desktop" \) \
  -not -name "CONTEXT*.md" \
  | sort | while read -r f; do
    append_file "$OUT_1" "$f"
done

# .github workflow dosyaları
if [ -d ".github" ]; then
  find .github -type f \( -name "*.yml" -o -name "*.yaml" \) | sort | while read -r f; do
    append_file "$OUT_1" "$f"
  done
fi

# core/ çekirdek modülleri
if [ -d "core" ]; then
  find core -type f -name "*.py" -not -path "*/__pycache__*" | sort | while read -r f; do
    append_file "$OUT_1" "$f"
  done
fi

# ==============================================================================
# 2. PARÇA: UI KATMANI + DİL DOSYALARI + ASSETS (SVG / LOGO)
# ==============================================================================
init_context_file "$OUT_2" "BÖLÜM 2: UI KATMANI, ÇEVİRİLER (LANG) VE VARLIKLAR (ASSETS)"

for dir in ui lang assets; do
  if [ -d "$dir" ]; then
    find "$dir" -type f \
      \( -name "*.py" -o -name "*.json" -o -name "*.qss" -o -name "*.svg" -o -name "*.desktop" \) \
      -not -path "*/__pycache__*" \
      | sort | while read -r f; do
        append_file "$OUT_2" "$f"
    done
  fi
done

# ==============================================================================
# 3. PARÇA: SOHBET PANELİ (widgets/chat) VE KOD EDİTÖRÜ (widgets/editor)
# ==============================================================================
init_context_file "$OUT_3" "BÖLÜM 3: SOHBET SİSTEMİ VE QSCINTILLA KOD EDİTÖRÜ"

append_file "$OUT_3" "widgets/chat_sidebar.py"
if [ -d "widgets/chat" ]; then
  find widgets/chat -type f -name "*.py" -not -path "*/__pycache__*" | sort | while read -r f; do
    append_file "$OUT_3" "$f"
  done
fi

append_file "$OUT_3" "widgets/code_editor.py"
if [ -d "widgets/editor" ]; then
  find widgets/editor -type f -name "*.py" -not -path "*/__pycache__*" | sort | while read -r f; do
    append_file "$OUT_3" "$f"
  done
fi

# ==============================================================================
# 4. PARÇA: DİĞER TÜM IDE BİLEŞENLERİ (flyout_menu, terminal, explorer, vb.)
# ==============================================================================
init_context_file "$OUT_4" "BÖLÜM 4: IDE BİLEŞENLERİ (AYARLAR, TERMİNAL, DOSYA GEZGİNİ, KONSOL, PLAN, ZAMAN ÇİZELGESİ)"

if [ -d "widgets" ]; then
  find widgets -type f -name "*.py" \
    -not -path "*/__pycache__*" \
    -not -path "widgets/chat/*" \
    -not -path "widgets/editor/*" \
    -not -path "widgets/chat_sidebar.py" \
    -not -path "widgets/code_editor.py" \
    | sort | while read -r f; do
      append_file "$OUT_4" "$f"
  done
fi

echo ""
echo "✅ Modüler CONTEXT dosyaları başarıyla oluşturuldu:"
wc -l -c "$OUT_1" "$OUT_2" "$OUT_3" "$OUT_4"
