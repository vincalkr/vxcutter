#!/usr/bin/env bash
#
# release.sh — automate a vxcutter release:
#   tests -> version bump -> build -> commit/tag -> GitHub release.
#
# Usage:
#   ./release.sh X.Y.Z          # full release
#   ./release.sh --dry-run X.Y.Z # show what would be done, change nothing
#
# Requirements: git, python3, gh (authenticated), network.
#
# Author: Vincenzo Calendini — MIT license.
#
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
cd "$HERE"

# ------------------------------------------------------------------ arguments

DRY_RUN=0
if [ "${1:-}" = "--dry-run" ]; then
    DRY_RUN=1
    shift
fi

VERSION="${1:-}"
if ! echo "$VERSION" | grep -qE '^[0-9]+\.[0-9]+\.[0-9]+(-[A-Za-z0-9.]+)?$'; then
    echo "usage: $0 [--dry-run] X.Y.Z" >&2
    exit 1
fi

TAG="v$VERSION"
ARCH="$(uname -m)"
ASSET="vxcutter-$VERSION-linux-$ARCH"

# ------------------------------------------------------------------ helpers

run() {
    # run <description> <command...>: print, then execute (or not, in dry-run)
    local desc="$1"; shift
    echo "== $desc"
    if [ "$DRY_RUN" = "1" ]; then
        echo "   [dry-run] \$ $*"
    else
        "$@"
    fi
}

# ------------------------------------------------------------------ checks

echo "release: vxcutter $TAG  (asset: $ASSET)"

if ! command -v gh >/dev/null || ! gh auth status >/dev/null 2>&1; then
    echo "!! gh not installed or not authenticated" >&2
    exit 1
fi
if ! command -v git >/dev/null; then
    echo "!! git not installed" >&2
    exit 1
fi
if git rev-parse -q --verify "refs/tags/$TAG" >/dev/null; then
    echo "!! tag $TAG already exists" >&2
    exit 1
fi
if [ "$DRY_RUN" = "0" ] && [ -n "$(git status --porcelain)" ]; then
    echo "!! working tree not clean; commit or stash first" >&2
    exit 1
fi

# ------------------------------------------------------------------ steps

run "running tests" \
    python3 -m unittest discover -s tests

run "bumping __version__ to $VERSION" \
    sed -i "s/^__version__ = .*/__version__ = \"$VERSION\"/" vxcutter.py

run "installing PyInstaller in .venv" \
    bash -c '[ -x .venv/bin/python ] || python3 -m venv --system-site-packages .venv; .venv/bin/pip install --quiet pyinstaller'

run "building dist/vxcutter" \
    .venv/bin/pyinstaller --onefile --name vxcutter --clean --noconfirm vxcutter.py

if [ "$DRY_RUN" = "0" ]; then
    [ -x dist/vxcutter ] || { echo "!! build failed" >&2; exit 1; }
    cp dist/vxcutter "dist/$ASSET"
    echo "== asset ready: dist/$ASSET"
fi

run "committing the version bump" \
    git add vxcutter.py
if ! git diff --cached --quiet; then
    run "committing" \
        git commit -m "release $TAG"
fi
run "tagging $TAG" \
    git tag -a "$TAG" -m "vxcutter $VERSION"
run "pushing main and tags" \
    git push origin main --tags

NOTES="Release $TAG of **vxcutter** — cut videos without re-encoding.

### Assets
- \`$ASSET\` — standalone binary for **Linux $ARCH**
  (requires \`ffmpeg\`/\`ffprobe\` on the system: \`sudo apt install ffmpeg\`)

Prefer building from source? Clone the repo and run \`./setup.sh\` (option 5).
"

# The changelog section for this version is mandatory (see AGENTS.md):
# it must exist in CHANGELOG.md and is embedded in the release notes.
CHANGELOG_SECTION="$(awk -v ver="$VERSION" '
    index($0, "## [" ver "]") == 1 { flag = 1; next }
    flag && index($0, "## [") == 1 { flag = 0 }
    flag { print }
' CHANGELOG.md 2>/dev/null || true)"
if [ -z "$(echo "$CHANGELOG_SECTION" | tr -d '[:space:]')" ]; then
    echo "!! no '## [$VERSION]' section in CHANGELOG.md" >&2
    echo "   add it first (Keep a Changelog style) — releases must include" >&2
    echo "   the changelog (see AGENTS.md)" >&2
    exit 1
fi
NOTES="$NOTES
### Changelog
$CHANGELOG_SECTION
© Vincenzo Calendini — MIT license."

run "creating the GitHub release" \
    gh release create "$TAG" "dist/$ASSET" --title "vxcutter $TAG" --notes "$NOTES"

echo ""
if [ "$DRY_RUN" = "1" ]; then
    echo "dry-run complete: nothing was changed"
else
    echo "released: https://github.com/$(gh repo view --json nameWithOwner -q .nameWithOwner)/releases/tag/$TAG"
fi