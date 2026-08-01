#!/usr/bin/env bash
# Ставит команду `todo` в ~/.local/bin (доступна из любого каталога).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
BIN_DIR="${XDG_BIN_HOME:-$HOME/.local/bin}"
TARGET="$BIN_DIR/todo"
SRC="$ROOT/todo"

mkdir -p "$BIN_DIR"

# wrapper с зашитым ROOT (на случай копии, не symlink)
cat > "$TARGET" <<EOF
#!/usr/bin/env bash
export TODO_ROOT="$ROOT"
exec bash "$SRC" "\$@"
EOF
chmod +x "$TARGET" "$SRC"

# ensure PATH hint
if ! command -v todo >/dev/null 2>&1; then
  if [[ ":$PATH:" != *":$BIN_DIR:"* ]]; then
    echo "Добавь в PATH: export PATH=\"\$HOME/.local/bin:\$PATH\""
    echo "  (у тебя уже есть в .bashrc / fish — открой новый терминал)"
  fi
fi

echo "OK: $TARGET"
echo "Запуск из любого каталога:  todo"
"$TARGET" --help
