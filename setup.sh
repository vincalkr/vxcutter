#!/usr/bin/env bash
#
# setup.sh — vxcutter: prepare the environment, build, install, uninstall.
#
# Author: Vincenzo Calendini — MIT license.
#
set -u

HERE="$(cd "$(dirname "$0")" && pwd)"
VENV="$HERE/.venv"
BIN_DIR="$HOME/.local/bin"
ICON_DIR="$HOME/.local/share/icons/hicolor"
APP_DIR="$HOME/.local/share/applications"
ICON_SIZES="16 32 48 64 128 256 512"

# ------------------------------------------------------------------ banner

banner() {
    cat <<'EOF'
                  _   _
__ ____ ____ _  _| |_| |_ ___ _ _
\ V /\ \ / _| || |  _|  _/ -_) '_|
 \_/ /_\_\__|\_,_|\__\___|_|
     cut videos without re-encoding

     © Vincenzo Calendini · MIT license
EOF
    echo
}

# ------------------------------------------------------------------ steps

# 1. system dependencies (apt)
deps() {
    echo "== checking system dependencies"
    local missing=()
    command -v ffmpeg   >/dev/null || missing+=(ffmpeg)
    command -v ffprobe  >/dev/null || missing+=(ffprobe)
    command -v python3  >/dev/null || missing+=(python3)
    python3 -c "import gi" 2>/dev/null || missing+=(python3-gi)
    python3 - <<'EOF' 2>/dev/null || missing+=(gir1.2-gtk-4.0)
import gi
gi.require_version("Gtk", "4.0")
EOF

    if [ ${#missing[@]} -eq 0 ]; then
        echo "   all dependencies already installed"
        return 0
    fi
    echo "   missing: ${missing[*]}"
    echo "== installing with apt (sudo required)"
    sudo apt-get update
    sudo apt-get install -y "${missing[@]}"
    echo "== dependencies installed"
}

# 2. build the standalone executable with PyInstaller
build() {
    echo "== preparing the Python venv"
    if [ ! -x "$VENV/bin/python" ]; then
        # --system-site-packages: needed so the venv sees the system gi/GTK
        python3 -m venv --system-site-packages "$VENV"
    fi
    echo "== installing PyInstaller"
    "$VENV/bin/pip" install --quiet pyinstaller

    echo "== building dist/vxcutter (this takes a minute)"
    ( cd "$HERE" && "$VENV/bin/pyinstaller" --onefile --name vxcutter \
        --clean --noconfirm vxcutter.py )

    if [ -x "$HERE/dist/vxcutter" ]; then
        echo "== build OK: $(du -h "$HERE/dist/vxcutter" | cut -f1) in dist/vxcutter"
    else
        echo "!! build FAILED"
        return 1
    fi
}

# 3. install into ~/.local
do_install() {
    if [ ! -x "$HERE/dist/vxcutter" ]; then
        echo "!! dist/vxcutter not found: run the build first (option 2)"
        return 1
    fi
    echo "== creating directories"
    mkdir -p "$BIN_DIR" "$APP_DIR"

    echo "== installing the binary"
    install -m 755 "$HERE/dist/vxcutter" "$BIN_DIR/vxcutter"

    echo "== installing the icons"
    install -D -m 644 "$HERE/icons/vxcutter.svg" \
        "$ICON_DIR/scalable/apps/vxcutter.svg"
    local s
    for s in $ICON_SIZES; do
        install -D -m 644 "$HERE/icons/vxcutter-$s.png" \
            "$ICON_DIR/${s}x${s}/apps/vxcutter.png"
    done

    echo "== installing the .desktop launcher"
    sed "s|^Exec=.*|Exec=$BIN_DIR/vxcutter %U|" "$HERE/vxcutter.desktop" \
        > "$APP_DIR/vxcutter.desktop"
    chmod 644 "$APP_DIR/vxcutter.desktop"

    echo "== updating caches"
    command -v gtk-update-icon-cache >/dev/null && \
        gtk-update-icon-cache -q -f -t "$ICON_DIR" || true
    command -v update-desktop-database >/dev/null && \
        update-desktop-database "$APP_DIR" || true

    echo "== installed."
    echo "   binary:   $BIN_DIR/vxcutter"
    echo "   launcher: $APP_DIR/vxcutter.desktop"
    if ! echo "$PATH" | tr ':' '\n' | grep -qx "$BIN_DIR"; then
        echo "   note: $BIN_DIR is not in your PATH; add to ~/.bashrc:"
        echo '         export PATH="$HOME/.local/bin:$PATH"'
    fi
}

# 4. uninstall from ~/.local
do_uninstall() {
    echo "== removing the binary"
    rm -f "$BIN_DIR/vxcutter"

    echo "== removing the icons"
    rm -f "$ICON_DIR/scalable/apps/vxcutter.svg"
    local s
    for s in $ICON_SIZES; do
        rm -f "$ICON_DIR/${s}x${s}/apps/vxcutter.png"
        rmdir -p "$ICON_DIR/${s}x${s}/apps" 2>/dev/null || true
    done
    rmdir -p "$ICON_DIR/scalable/apps" 2>/dev/null || true

    echo "== removing the .desktop launcher"
    rm -f "$APP_DIR/vxcutter.desktop"

    echo "== updating caches"
    command -v gtk-update-icon-cache >/dev/null && \
        gtk-update-icon-cache -q -f -t "$ICON_DIR" || true
    command -v update-desktop-database >/dev/null && \
        update-desktop-database "$APP_DIR" || true

    echo "== vxcutter uninstalled"
}

# 5. everything: deps + build + install
do_full() {
    deps && build && do_install
}

# ------------------------------------------------------------------ menu

main() {
    banner
    while :; do
        echo "  1) install system dependencies (ffmpeg, python3-gi, GTK4)"
        echo "  2) build the standalone executable (PyInstaller)"
        echo "  3) install to ~/.local (binary, icon, menu launcher)"
        echo "  4) uninstall from ~/.local"
        echo "  5) full setup (dependencies + build + install)"
        echo "  0) exit"
        printf "choice: "
        if ! read -r choice; then
            echo
            echo "bye"
            exit 0
        fi
        case "$choice" in
            1) deps ;;
            2) build ;;
            3) do_install ;;
            4) do_uninstall ;;
            5) do_full ;;
            0) echo "bye"; exit 0 ;;
            *) echo "invalid choice" ;;
        esac
        echo
    done
}

main "$@"