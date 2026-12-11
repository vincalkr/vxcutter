# AGENTS.md — guidance for AI coding agents working on this repository

## Project

**vxcutter** — cut videos *without re-encoding* (ffmpeg stream copy), with a
GTK4 GUI and a CLI. Also offers a "frame-accurate" mode that re-encodes the
selected range keeping the source codec, fps/VFR timing, resolution and
audio codec.

- Author: Vincenzo Calendini
- License: MIT — every copy or substantial portion distributed **must keep**
  the copyright notice `(c) Vincenzo Calendini` (see LICENSE).

## Layout

| Path                  | Purpose                                          |
|-----------------------|--------------------------------------------------|
| `vxcutter.py`         | the whole app: GUI, CLI, ffmpeg/ffprobe helpers  |
| `tests/test_vxcutter.py` | unittest suite (stdlib only)                  |
| `setup.sh`            | menu-driven: deps, build, install, uninstall     |
| `release.sh`          | automated release: tests, bump, build, tag, publish |
| `icons/`              | `vxcutter.svg` + PNG 16→512                       |
| `vxcutter.desktop`    | GNOME launcher template                          |
| `CHANGELOG.md`        | release history (see below)                      |

## Commands

```sh
python3 -m unittest discover -s tests -v   # run the test suite (must pass)
./setup.sh                                 # interactive menu: deps/build/install/uninstall
./release.sh --dry-run X.Y.Z               # preview a release
./release.sh X.Y.Z                         # full release
```

## Conventions

- **All documentation, code comments, CLI help and GUI strings are in
  English.** Keep it that way.
- Never drop or alter the MIT copyright attribution.
- Stream-copy cuts snap the start to a keyframe; frame-accurate cuts
  re-encode. Do not "fix" the snapping: it is inherent to `-c copy`.
- Keep VFR (variable frame rate) sources intact when re-encoding:
  `-fps_mode passthrough -enc_time_base -1` are required (screen recordings
  lose frames without them).
- `ffprobe -read_intervals` seeks inaccurately: never use it to count
  frames; dump all pts and filter instead (see tests).

## Release process — MANDATORY changelog

1. Add a new `## [X.Y.Z] - YYYY-MM-DD` section to **CHANGELOG.md**
   (Keep-a-Changelog style: Added / Fixed / Changed).
2. Run `./release.sh X.Y.Z`. It bumps `__version__`, builds, tags and
   **embeds the changelog section of that version into the GitHub release
   notes**.
3. **Every GitHub release must include the changelog.** Never publish a
   release without it. If a release was published without one, fix it with
   `gh release edit vX.Y.Z --notes ...` including the changelog.