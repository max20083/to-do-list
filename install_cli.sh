#!/usr/bin/env bash
# Install `todo` CLI + build Rust GUI into ~/.local/bin
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
BIN_DIR="${XDG_BIN_HOME:-$HOME/.local/bin}"
TARGET="$BIN_DIR/todo"
SRC="$ROOT/todo"
GUI_SRC="$ROOT/native/todo-gui"
GUI_OUT="$ROOT/native/bin/todo-gui"

mkdir -p "$BIN_DIR" "$ROOT/native/bin"

echo "==> build todo-gui (Rust)"
if command -v cargo >/dev/null; then
  (
    cd "$GUI_SRC"
    export CARGO_TARGET_DIR="$GUI_SRC/target"
    cargo build --release
  )
  install -m 755 "$GUI_SRC/target/release/todo-gui" "$GUI_OUT"
  install -m 755 "$GUI_OUT" "$BIN_DIR/todo-gui"
  echo "OK: $GUI_OUT"
else
  echo "ERROR: cargo not found (sudo pacman -S rust)" >&2
  exit 1
fi

# also build whisper helper if present
if [[ -f "$ROOT/native/todo-stt/Cargo.toml" ]]; then
  (
    cd "$ROOT/native/todo-stt"
    export CARGO_TARGET_DIR="$ROOT/native/todo-stt/target"
    cargo build --release 2>/dev/null || true
    [[ -f target/release/todo-stt ]] && install -m 755 target/release/todo-stt "$ROOT/native/bin/todo-stt" || true
  )
fi

cat > "$TARGET" <<EOF
#!/usr/bin/env bash
export TODO_ROOT="$ROOT"
exec bash "$SRC" "\$@"
EOF
chmod +x "$TARGET" "$SRC"

echo "OK: $TARGET"
echo "Run:  todo"
"$TARGET" --help
