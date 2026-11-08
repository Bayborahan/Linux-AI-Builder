#!/usr/bin/env bash
set -e

OUTPUT="CONTEXT.md"
TIMESTAMP=$(date +"%Y-%m-%d %H:%M")
GIT_REV=$(git log -1 --format="%h (%ci)" 2>/dev/null || echo "Git deposu henüz başlatılmadı")

echo ">>> AI Builder (PyQt6) için CONTEXT.md oluşturuluyor ($TIMESTAMP)..."

cat << CONTEXT_HEADER > "$OUTPUT"
# AI BUILDER - PROJE KAYNAK KOD VE MİMARİ DÖKÜMANI
- **Tarih:** $TIMESTAMP
- **Git Commit:** $GIT_REV
- **Mimari:** Python 3 + PyQt6 + QScintilla + QWebEngine (Native Linux PTY Shell)

---

## 1. PROJE DİZİN AĞACI
\`\`\`text
CONTEXT_HEADER

# 1. Dizin ağacını temizce listele (.git, venv ve önbellekler hariç)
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
  -not -name "$OUTPUT" \
  | sort >> "$OUTPUT"

echo '```' >> "$OUTPUT"
echo "" >> "$OUTPUT"
echo "## 2. ÇEKİRDEK KAYNAK KODLAR VE YAPILANDIRMALAR" >> "$OUTPUT"

# 2. Gerçek kaynak dosyaları dolaş ve markdown kod bloklarıyla içine yaz
find . -type f \
  \( \
     -name "*.py" -o -name "*.sh" -o -name "*.json" \
     -o -name "*.txt" -o -name "*.md" -o -name "*.yml" \
     -o -name "*.yaml" -o -name "*.qss" -o -name ".gitignore" \
  \) \
  -not -path "*/.git/*" \
  -not -path "*/venv*" \
  -not -path "*/.venv*" \
  -not -path "*/__pycache__*" \
  -not -path "*/dist*" \
  -not -path "*/build*" \
  -not -name "*.pyc" \
  -not -name "$OUTPUT" \
  | sort | while read -r filepath; do

    clean_path="${filepath#./}"
    ext="${clean_path##*.}"

    case "$ext" in
      py) lang_syntax="python" ;;
      sh) lang_syntax="bash" ;;
      json) lang_syntax="json" ;;
      yml|yaml) lang_syntax="yaml" ;;
      md) lang_syntax="markdown" ;;
      qss|css) lang_syntax="css" ;;
      txt) lang_syntax="text" ;;
      gitignore) lang_syntax="text" ;;
      *) lang_syntax="text" ;;
    esac

    echo "" >> "$OUTPUT"
    echo "### Dosya: $clean_path" >> "$OUTPUT"
    echo "\`\`\`$lang_syntax" >> "$OUTPUT"
    cat "$filepath" >> "$OUTPUT"
    echo "" >> "$OUTPUT"
    echo "\`\`\`" >> "$OUTPUT"
done

echo ""
echo "✅ CONTEXT.md başarıyla ve eksiksiz oluşturuldu! ($TIMESTAMP)"
