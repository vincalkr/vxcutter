# vxcutter

**Developer:** Vincenzo Calendini
**License:** MIT — see the [LICENSE](LICENSE) file. In short: you may use,
modify and distribute the software, even commercially, as long as you keep
the copyright © Vincenzo Calendini.

Cut videos **without re-encoding** (stream copy via `ffmpeg`), designed for
Ubuntu screen-recording videos (`.webm` VP8/VP9) and, more generally, for any
file supported by ffmpeg.

## Requirements

- `ffmpeg` / `ffprobe` (`sudo apt install ffmpeg`)
- Python 3 with GTK4 (`sudo apt install python3-gi gir1.2-gtk-4.0`)

## Usage

```sh
python3 vxcutter.py [video]
```

1. **Open video…** and pick a file (e.g. `~/Video/Screencasts/*.webm`).
2. Drag the **slider** for the preview (frame at the current position).
3. Set **Start** and **End** by typing the time (`SS`, `MM:SS`,
   `HH:MM:SS`) or with the **use position** buttons at the current slider
   position.
4. **✂ Cut** → choose where to save: you get `name_cut.webm`.

The cut is a *stream copy* (instant, zero quality loss): by nature the start
is snapped to the **nearest preceding keyframe** (the program shows it to
you). The actual duration may therefore begin a few tenths of a second
earlier than requested.

For an **exact cut** at the chosen points, tick **Frame-accurate (re-encode)**:
the selected range is re-encoded keeping the **same codec, fps and
resolution** as the source (H.264→x264 CRF 18, VP8/VP9→libvpx, HEVC→x265;
the audio stream is copied as-is), so no keyframe snapping happens.
Slower, but precise.

### Command line (for scripts/tests)

```sh
python3 vxcutter.py --cli input.webm -s 0:05 -e 1:20 output.webm

# frame-accurate (re-encode, exact start/end, no keyframe snapping)
python3 vxcutter.py --cli -a input.webm -s 0:05 -e 1:20 output.webm
```

### Merging videos

GUI: the **Merge…** button (top bar) opens a window where you add files,
reorder them with Up/Down, remove them and press **Merge**.

```sh
python3 vxcutter.py --merge -o merged.webm part1.webm part2.webm
```

When all inputs share codec, resolution and audio codec the merge uses the
ffmpeg concat demuxer (**stream copy**: instant, zero quality loss);
otherwise it re-encodes with the concat filter, scaling each segment to the
first input's resolution.

### Tests

```sh
python3 -m unittest discover -s tests -v
```

The suite covers time parsing/formatting, keyframe detection/snapping and
the stream-copy cut itself (it generates a small test video with ffmpeg, so
`ffmpeg`/`ffprobe` must be installed).

### Making a release

```sh
./release.sh --dry-run X.Y.Z   # preview, changes nothing
./release.sh X.Y.Z             # tests -> version bump -> build -> tag -> GitHub release
```

The script bumps `__version__` in `vxcutter.py`, builds the standalone
binary, names the release asset `vxcutter-<version>-linux-<arch>`, commits,
tags `vX.Y.Z`, pushes and creates the GitHub release (requires `gh`
authenticated).

### One-command setup

`setup.sh` is a single menu-driven script that prepares the environment,
builds and installs/uninstalls the app (ascii-art banner included):

```sh
./setup.sh
```

Menu:

1. install system dependencies (`ffmpeg`, `python3-gi`, GTK4) via apt
2. build the standalone executable (PyInstaller → `dist/vxcutter`, ~96 MB)
3. install to `~/.local` (binary, icons, menu launcher)
4. uninstall from `~/.local`
5. full setup (dependencies + build + install)

Note: `ffmpeg`/`ffprobe` are **not** bundled in the binary (they are invoked
as external commands): option 1 takes care of them.

## What install/uninstall do

**Install** copies the binary to `~/.local/bin/vxcutter`, the icons
(`icons/vxcutter.svg` + PNG 16→512) to
`~/.local/share/icons/hicolor/` and the launcher to
`~/.local/share/applications/vxcutter.desktop`: the app then appears in the
GNOME application grid with the "vx" icon.

The launcher declares the video `MimeType`s, so vxcutter also shows up in
the file manager's **"Open with other application"** list for video files
(right-click a video → Open With… → vxcutter).

The icon is `icons/vxcutter.svg` (scissors, cut line and the **vx** initials
on a purple background); to regenerate the PNGs:

```sh
for s in 16 32 48 64 128 256 512; do
  inkscape icons/vxcutter.svg --export-type=png \
    --export-filename=icons/vxcutter-$s.png -w $s -h $s
done
```

## Known limitations

- Stream-copy cuts can only start at keyframes; for exact cuts use the
  frame-accurate (re-encode) option.
- Preview as a single frame (no video playback): GStreamer VP8/VP9 plugins
  are often not installed by default.