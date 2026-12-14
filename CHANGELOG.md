# Changelog

All notable changes to this project are documented in this file.
The format follows [Keep a Changelog](https://keepachangelog.com/).

## [1.1.1] - 2026-12-11

### Fixed
- Merge window "Add files…": `Gtk.FileDialog.open_multiple_finish` returns
  a Gio.ListModel of GFile, not an object with `get_paths()`; the callback
  raised AttributeError and no files were added

## [1.1.0] - 2026-12-11

### Added
- Video merging: GUI "Merge…" window (add, reorder, remove) and CLI
  `--merge -o out in1 in2 ...`; stream-copy concat when all inputs share
  codec/resolution/audio codec, re-encode with the concat filter
  (scaled to the first input's resolution) otherwise

## [1.0.0] - 2026-12-11

First complete release.

### Added
- GTK4 GUI: frame preview, start/end markers, keyframe-snapped stream-copy
  cutting via ffmpeg (instant, zero quality loss)
- Live hint and confirmation dialog when the cut start snaps to a keyframe
- Frame-accurate (re-encode) mode: exact cuts keeping the source codec,
  fps/VFR timing, resolution and audio codec (H.264→x264, VP8/VP9→libvpx,
  HEVC→x265; `-fps_mode passthrough -enc_time_base -1` so variable frame
  rates lose no frames)
- CLI mode for scripts/tests (`--cli`, `-a/--accurate`, `--version`)
- Appears in the file manager's "Open with other application" list for
  video files (MimeType entries + `file://` URI arguments)
- `setup.sh`: menu-driven dependencies, PyInstaller build, install/uninstall
  to `~/.local` (binary, "vx" icon, GNOME launcher)
- `release.sh`: automated releases with changelog embedded in the notes
- unittest suite (time parsing, keyframe snapping, stream copy, frame-
  accurate cuts, VFR frame preservation)
- MIT license (c) Vincenzo Calendini