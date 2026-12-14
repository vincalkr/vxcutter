#!/usr/bin/env python3
"""
vxcutter — cut videos WITHOUT re-encoding (ffmpeg stream copy).

Author: Vincenzo Calendini
License: MIT (see the LICENSE file) — use is allowed as long as the
copyright (c) Vincenzo Calendini is preserved.

GTK4 GUI with frame preview, start/end markers and keyframe-snapped
cutting (required for re-encoding-free copying).

GUI usage:  python3 vxcutter.py [video]
CLI usage:  python3 vxcutter.py --cli input -s START -e END output

Times can be written as SS, MM:SS or HH:MM:SS(.mmm).
"""

__version__ = "1.1.0"

import argparse
import os
import re
import shutil
import subprocess
import sys
import threading
from pathlib import Path

# ---------------------------------------------------------------- time helpers

_TIME_RE = re.compile(r"^(?:(\d+):)?(\d+):(\d+(?:\.\d+)?)$|^\d+(?:\.\d+)?$")


def parse_time(text: str) -> float:
    """Convert 'SS' / 'MM:SS' / 'HH:MM:SS(.mmm)' to seconds."""
    text = text.strip().replace(",", ".")
    if not _TIME_RE.match(text):
        raise ValueError(f"invalid time: {text!r}")
    parts = text.split(":")
    secs = 0.0
    for p in parts:
        secs = secs * 60 + float(p)
    return secs


def fmt_time(secs: float) -> str:
    """Seconds -> HH:MM:SS.mmm"""
    h = int(secs // 3600)
    m = int(secs % 3600 // 60)
    s = secs % 60
    return f"{h:d}:{m:02d}:{s:06.3f}"


# ---------------------------------------------------------------- ffmpeg helpers

def ffprobe_json(args: list[str]) -> dict:
    cmd = ["ffprobe", "-v", "error"] + args + ["-print_format", "json"]
    out = subprocess.run(cmd, capture_output=True, text=True, check=True)
    import json
    return json.loads(out.stdout)


def get_duration(path: str) -> float:
    info = ffprobe_json(["-show_entries", "format=duration", path])
    return float(info["format"]["duration"])


def get_keyframes_near(path: str, t: float, window: float = 30.0) -> list[float]:
    """Video keyframe timestamps within [t-window, t+window]."""
    a = max(0.0, t - window)
    b = t + window
    cmd = [
        "ffprobe", "-v", "error",
        "-read_intervals", f"{a}%{b}",
        "-select_streams", "v:0",
        "-show_entries", "frame=key_frame,pts_time",
        "-of", "csv=p=0",
        path,
    ]
    out = subprocess.run(cmd, capture_output=True, text=True, check=True)
    kfs = []
    for line in out.stdout.splitlines():
        # lines look like "1,12.345" (keyframe) or "0,12.380";
        # some containers add a trailing comma -> tolerate extra fields
        parts = [p for p in line.strip().split(",") if p != ""]
        if len(parts) >= 2 and parts[0] == "1":
            try:
                kfs.append(float(parts[1]))
            except ValueError:
                pass
    return sorted(kfs)


def snap_to_keyframe(path: str, t: float) -> float:
    """Keyframe immediately <= t (a stream-copy cut must start there)."""
    kfs = get_keyframes_near(path, t)
    best = 0.0
    for kf in kfs:
        if kf <= t + 0.001:
            best = kf
        else:
            break
    return best


def get_video_codec(path: str) -> str:
    """Codec name of the first video stream (e.g. 'h264', 'vp9')."""
    info = ffprobe_json(["-select_streams", "v:0",
                         "-show_entries", "stream=codec_name", path])
    return info["streams"][0]["codec_name"]


# source codec -> encoder that produces the same codec (for accurate cuts)
_CODEC_ENCODERS = {
    "h264":       ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18"],
    "hevc":       ["-c:v", "libx265", "-preset", "veryfast", "-crf", "22"],
    "h265":       ["-c:v", "libx265", "-preset", "veryfast", "-crf", "22"],
    "vp8":        ["-c:v", "libvpx", "-deadline", "good", "-cpu-used", "2",
                   "-crf", "10", "-b:v", "0"],
    "vp9":        ["-c:v", "libvpx-vp9", "-deadline", "good", "-cpu-used", "4",
                   "-crf", "30", "-b:v", "0"],
    "mpeg4":      ["-c:v", "mpeg4", "-q:v", "4"],
    "mpeg2video": ["-c:v", "mpeg2video", "-q:v", "4"],
}


def reencode_args(src: str) -> list[str]:
    """Encoder args for frame-accurate cuts: same codec as the source.

    Fps and resolution are left untouched (ffmpeg keeps them by default);
    the audio stream is copied, so its codec is preserved too.
    """
    try:
        codec = get_video_codec(src)
    except Exception:
        codec = ""
    return _CODEC_ENCODERS.get(codec, _CODEC_ENCODERS["h264"])


def run_cut(src: str, start: float, end: float, dst: str,
            on_output=None, accurate: bool = False) -> int:
    """Cut [start, end] from src into dst.

    accurate=False: stream copy (instant, start snapped to a keyframe
    by the caller). accurate=True: re-encode, frame-accurate.
    Returns the exit code.
    """
    duration = max(0.0, end - start)
    cmd = [
        "ffmpeg", "-y", "-v", "error", "-stats",
        "-ss", f"{start:.3f}", "-i", src,
        "-t", f"{duration:.3f}",
    ]
    if accurate:
        # same video codec as the source, audio stream-copied;
        # passthrough + source timebase keep variable frame rates
        # (screen recordings) intact instead of resampling to CFR
        cmd += reencode_args(src) + ["-c:a", "copy",
                                     "-fps_mode", "passthrough",
                                     "-enc_time_base", "-1"]
    else:
        cmd += ["-c", "copy", "-avoid_negative_ts", "make_zero"]
    cmd.append(dst)
    return _run_ffmpeg(cmd, on_output)


def _run_ffmpeg(cmd: list[str], on_output=None) -> int:
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True)
    if on_output:
        for line in proc.stdout:
            on_output(line.rstrip())
    proc.wait()
    return proc.returncode


# ---------------------------------------------------------------- merging

def probe_params(path: str) -> dict:
    """Codec/resolution of the first video and audio streams."""
    info = ffprobe_json(["-show_entries",
                         "stream=codec_type,codec_name,width,height", path])
    v = a = None
    for s in info.get("streams", []):
        if s.get("codec_type") == "video" and v is None:
            v = s
        elif s.get("codec_type") == "audio" and a is None:
            a = s
    return {
        "vcodec": v.get("codec_name") if v else None,
        "width": v.get("width") if v else None,
        "height": v.get("height") if v else None,
        "acodec": a.get("codec_name") if a else None,
    }


def encoder_args_for_codec(codec: str) -> list[str]:
    return _CODEC_ENCODERS.get(codec, _CODEC_ENCODERS["h264"])


_AUDIO_CODEC_ENCODERS = {
    "opus":   ["-c:a", "libopus", "-b:a", "128k"],
    "vorbis": ["-c:a", "libvorbis", "-q:a", "5"],
    "aac":    ["-c:a", "aac", "-b:a", "160k"],
    "mp3":    ["-c:a", "libmp3lame", "-q:a", "4"],
    "flac":   ["-c:a", "flac"],
}


def audio_args_for_codec(codec: str) -> list[str]:
    return _AUDIO_CODEC_ENCODERS.get(codec, ["-c:a", "aac", "-b:a", "160k"])


def merge_videos(inputs: list[str], dst: str, on_output=None,
                 force_reencode: bool = False):
    """Merge two or more videos into dst.

    Uses the ffmpeg concat demuxer (stream copy, instant) when all inputs
    share codec, resolution and audio codec; otherwise re-encodes with the
    concat filter, scaling segments to the first input's resolution.
    Returns (exit_code, method).
    """
    if len(inputs) < 2:
        raise ValueError("at least two inputs are required")
    params = [probe_params(p) for p in inputs]
    if force_reencode or any(p != params[0] for p in params):
        rc = merge_reencode(inputs, dst, params[0], on_output)
        return rc, "re-encoded"

    import tempfile
    fd, listpath = tempfile.mkstemp(suffix=".txt")
    try:
        with os.fdopen(fd, "w") as f:
            for p in inputs:
                f.write("file '%s'\n" % p.replace("'", "'\\''"))
        cmd = ["ffmpeg", "-y", "-v", "error", "-stats",
               "-f", "concat", "-safe", "0", "-i", listpath,
               "-c", "copy", "-avoid_negative_ts", "make_zero", dst]
        return _run_ffmpeg(cmd, on_output), "stream copy"
    finally:
        os.unlink(listpath)


def merge_reencode(inputs: list[str], dst: str, first_params: dict,
                   on_output=None) -> int:
    """Re-encoding merge via the concat filter (handles differing inputs)."""
    n = len(inputs)
    w, h = first_params["width"], first_params["height"]
    has_audio = all(probe_params(p)["acodec"] for p in inputs)

    cmd = ["ffmpeg", "-y", "-v", "error", "-stats"]
    for p in inputs:
        cmd += ["-i", p]
    parts = [f"[{i}:v]scale={w}:{h}[v{i}]" for i in range(n)]
    if has_audio:
        parts += [f"[{i}:a]anull[a{i}]" for i in range(n)]
        seg = "".join(f"[v{i}][a{i}]" for i in range(n))
    else:
        seg = "".join(f"[v{i}]" for i in range(n))
    parts.append(f"{seg}concat=n={n}:v=1:a={1 if has_audio else 0}[ov]"
                 + ("[oa]" if has_audio else ""))
    cmd += ["-filter_complex", ";".join(parts), "-map", "[ov]"]
    if has_audio:
        cmd += ["-map", "[oa]"] + audio_args_for_codec(first_params["acodec"])
    cmd += encoder_args_for_codec(first_params["vcodec"])
    cmd += ["-fps_mode", "passthrough", "-enc_time_base", "-1", dst]
    return _run_ffmpeg(cmd, on_output)


# ---------------------------------------------------------------- CLI mode

def cli_main(argv: list[str]) -> int:
    if "--merge" in argv:
        ap = argparse.ArgumentParser(
            prog="vxcutter --merge",
            description="Merge videos (stream copy when all inputs share "
                        "codec/resolution, re-encode otherwise)")
        ap.add_argument("-o", "--output", required=True, help="merged output")
        ap.add_argument("inputs", nargs="+", help="videos to merge, in order")
        a = ap.parse_args([x for x in argv if x != "--merge"])
        rc, method = merge_videos(a.inputs, a.output)
        if rc == 0:
            print(f"Done ({method}): {a.output}")
        return rc

    ap = argparse.ArgumentParser(description="Cut videos without re-encoding")
    ap.add_argument("--cli", action="store_true", help="command-line mode")
    ap.add_argument("--version", action="version",
                    version=f"vxcutter {__version__}")
    ap.add_argument("input", help="source video")
    ap.add_argument("-s", "--start", required=True, help="start (SS, MM:SS, HH:MM:SS)")
    ap.add_argument("-e", "--end", required=True, help="end")
    ap.add_argument("-a", "--accurate", action="store_true",
                    help="frame-accurate cut (re-encode instead of stream "
                         "copy; slower but no keyframe snapping)")
    ap.add_argument("output", help="cut video")
    args = ap.parse_args(argv)

    start, end = parse_time(args.start), parse_time(args.end)
    if end <= start:
        ap.error("end must be after start")
    if args.accurate:
        snapped = start
    else:
        snapped = snap_to_keyframe(args.input, start)
        if abs(snapped - start) > 0.05:
            print(f"Note: start snapped to the nearest keyframe: "
                  f"{fmt_time(start)} -> {fmt_time(snapped)}")
    rc = run_cut(args.input, snapped, end, args.output,
                 accurate=args.accurate)
    if rc == 0:
        print(f"Done: {args.output}")
    return rc


# ---------------------------------------------------------------- GUI mode

def gui_main(initial: str | None) -> int:
    import gi
    gi.require_version("Gtk", "4.0")
    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import Gtk, Gdk, GdkPixbuf, Gio, GLib, Pango
    import warnings
    warnings.filterwarnings("ignore",
                            message="Gdk.Texture.new_for_pixbuf is deprecated")

    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        print("Error: ffmpeg/ffprobe not installed.", file=sys.stderr)
        return 1

    class VxCutter(Gtk.ApplicationWindow):
        def __init__(self, app):
            super().__init__(application=app, title="vxcutter")
            self.set_default_size(900, 640)
            try:
                self.set_icon_name("vxcutter")
            except Exception:
                pass
            self.path: str | None = None
            self.duration = 0.0
            self._preview_token = 0
            self._debounce_id = None
            self._snap_debounce = None
            self._snap_token = 0
            self._busy = False

            root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            root.set_margin_top(8); root.set_margin_bottom(8)
            root.set_margin_start(10); root.set_margin_end(10)
            self.set_child(root)

            # --- top bar: open + file info
            top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            btn_open = Gtk.Button(label="Open video…")
            btn_open.connect("clicked", self.on_open)
            btn_merge = Gtk.Button(label="Merge…")
            btn_merge.connect("clicked", self.on_merge)
            self.file_label = Gtk.Label(label="No video open", xalign=0)
            self.file_label.set_hexpand(True)
            top.append(btn_open)
            top.append(btn_merge)
            top.append(self.file_label)
            root.append(top)

            # --- preview
            self.picture = Gtk.Picture()
            self.picture.set_can_shrink(True)
            self.picture.set_content_fit(Gtk.ContentFit.CONTAIN)
            self.picture.set_vexpand(True)
            frame = Gtk.Frame()
            frame.set_child(self.picture)
            frame.set_vexpand(True)
            root.append(frame)

            # --- playhead
            ph = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            self.play_label = Gtk.Label(label="0:00.000", width_chars=12, xalign=0)
            self.slider = Gtk.Scale(orientation=Gtk.Orientation.HORIZONTAL)
            self.slider.set_hexpand(True)
            self.slider.set_draw_value(False)
            self.slider.set_range(0.0, 1.0)
            self.slider.set_value(0.0)
            self.slider.connect("value-changed", self.on_slider)
            ph.append(self.play_label)
            ph.append(self.slider)
            root.append(ph)

            # --- start/end markers
            mk = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            mk.set_margin_top(4)

            def make_marker(label_text, placeholder):
                box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
                box.append(Gtk.Label(label=label_text))
                entry = Gtk.Entry(placeholder_text=placeholder)
                entry.set_width_chars(12)
                box.append(entry)
                return box, entry

            b1, self.start_entry = make_marker("Start:", "e.g. 0:05")
            b2, self.end_entry = make_marker("End:", "e.g. 1:20")
            self.start_entry.connect("changed", self.on_start_changed)
            btn_s = Gtk.Button(label="◀ use position")
            btn_s.set_tooltip_text("Set the start point to the current position")
            btn_s.connect("clicked", lambda *_: self.use_playhead(self.start_entry))
            btn_e = Gtk.Button(label="use position ▶")
            btn_e.set_tooltip_text("Set the end point to the current position")
            btn_e.connect("clicked", lambda *_: self.use_playhead(self.end_entry))
            for w in (b1, btn_s, b2, btn_e):
                mk.append(w)
            root.append(mk)

            # --- action
            act = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            act.set_margin_top(4)
            self.snap_note = Gtk.Label(label="", xalign=0)
            self.accurate = Gtk.CheckButton(label="Frame-accurate (re-encode)")
            self.accurate.set_tooltip_text(
                "Cut exactly at the chosen points by re-encoding with the "
                "same codec, fps and resolution as the source "
                "(slower, no keyframe snapping)")
            self.cut_btn = Gtk.Button(label="✂  Cut")
            self.cut_btn.add_css_class("suggested-action")
            self.cut_btn.connect("clicked", self.on_cut)
            self.cut_btn.set_sensitive(False)
            act.append(self.accurate)
            act.append(self.cut_btn)
            act.append(self.snap_note)
            root.append(act)

            # --- status bar
            sb = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            self.status = Gtk.Label(label="Ready.", xalign=0)
            self.status.add_css_class("dim-label")
            self.status.set_hexpand(True)
            author = Gtk.Label(
                label=f"vxcutter {__version__} · © Vincenzo Calendini · MIT",
                xalign=1)
            author.add_css_class("dim-label")
            sb.append(self.status)
            sb.append(author)
            root.append(sb)

            if initial:
                self.load_video(initial)

        # ---------------- video loading

        def on_merge(self, _btn):
            """Open (or raise) the merge window."""
            if getattr(self, "_merge_win", None) is not None:
                self._merge_win.present()
                return
            win = MergeWindow(self.get_application(), self)
            win.connect("close-request",
                        lambda *_: setattr(self, "_merge_win", None))
            self._merge_win = win
            win.present()

        def on_open(self, _btn):
            dialog = Gtk.FileDialog(title="Open video")
            filters = Gio.ListStore.new(Gtk.FileFilter)
            allf = Gtk.FileFilter()
            allf.set_name("All videos")
            allf.add_mime_type("video/*")
            filters.append(allf)
            dialog.set_filters(filters)
            dialog.open(self.get_root(), None, self._opened)

        def _opened(self, dialog, result):
            try:
                f = dialog.open_finish(result)
            except Exception:
                return  # cancelled
            if f:
                self.load_video(f.get_path())

        def load_video(self, path: str):
            self.path = path
            try:
                self.duration = get_duration(path)
            except Exception as e:
                self.status.set_text(f"Error reading video: {e}")
                return
            self.file_label.set_text(f"{Path(path).name}  —  {fmt_time(self.duration)}")
            self.slider.set_range(0.0, self.duration)
            self.slider.set_value(0.0)
            self.start_entry.set_text("0:00")
            self.end_entry.set_text(fmt_time(self.duration).split(".")[0])
            self.cut_btn.set_sensitive(True)
            self.refresh_preview(0.0)
            self.status.set_text("Video loaded.")

        # ---------------- frame preview

        def on_slider(self, scale):
            t = scale.get_value()
            self.play_label.set_text(fmt_time(t))
            if self._debounce_id is not None:
                GLib.source_remove(self._debounce_id)
            self._debounce_id = GLib.timeout_add(250, lambda: (
                self.refresh_preview(scale.get_value()), None)[1])

        def use_playhead(self, entry):
            entry.set_text(fmt_time(self.slider.get_value()).split(".")[0])

        def on_start_changed(self, _entry):
            """Live hint: show where the start will snap (debounced)."""
            if self._snap_debounce is not None:
                GLib.source_remove(self._snap_debounce)
            self._snap_debounce = GLib.timeout_add(400, self._preview_snap)

        def _preview_snap(self):
            self._snap_debounce = None
            if not self.path:
                return False
            try:
                start = parse_time(self.start_entry.get_text())
            except ValueError:
                return False
            self._snap_token += 1
            token = self._snap_token

            def worker():
                try:
                    snapped = snap_to_keyframe(self.path, start)
                except Exception:
                    return
                def finish():
                    if token == self._snap_token:
                        if abs(snapped - start) > 0.05:
                            self.snap_note.set_text(
                                f"start will snap to keyframe "
                                f"{fmt_time(snapped)}")
                        else:
                            self.snap_note.set_text("")
                    return False
                GLib.idle_add(finish)

            threading.Thread(target=worker, daemon=True).start()
            return False

        def refresh_preview(self, t: float):
            if not self.path:
                return
            self._preview_token += 1
            token = self._preview_token

            def worker():
                try:
                    out = subprocess.run(
                        ["ffmpeg", "-v", "error", "-ss", f"{t:.3f}",
                         "-i", self.path, "-frames:v", "1",
                         "-vf", "scale=960:-2", "-f", "image2", "pipe:1"],
                        capture_output=True, check=True).stdout
                except Exception:
                    return
                if token != self._preview_token:
                    return
                def finish():
                    if token != self._preview_token:
                        return False
                    try:
                        loader = GdkPixbuf.Pixbuf.new_from_stream(
                            Gio.MemoryInputStream.new_from_bytes(
                                GLib.Bytes.new(out)), None)
                        self.picture.set_paintable(
                            Gdk.Texture.new_for_pixbuf(loader))
                    except Exception:
                        pass
                    return False
                GLib.idle_add(finish)

            threading.Thread(target=worker, daemon=True).start()

        # ---------------- cutting

        def on_cut(self, _btn):
            if self._busy or not self.path:
                return
            try:
                start = parse_time(self.start_entry.get_text())
                end = parse_time(self.end_entry.get_text())
            except ValueError as e:
                self.status.set_text(str(e))
                return
            if end <= start:
                self.status.set_text("Error: end must be after start.")
                return

            # frame-accurate mode: no keyframe snapping, go straight to save
            if self.accurate.get_active():
                self._start_save(start, end, accurate=True)
                return

            # check where the start will snap BEFORE asking for the output
            self._busy = True
            self.cut_btn.set_sensitive(False)
            self.status.set_text("Checking keyframes…")

            def worker():
                def fail(e):
                    def fix():
                        self._busy = False
                        self.cut_btn.set_sensitive(True)
                        self.status.set_text(f"Error: {e}")
                        return False
                    GLib.idle_add(fix)
                try:
                    try:
                        snapped = snap_to_keyframe(self.path, start)
                    except Exception:
                        snapped = start

                    def decide():
                        self._busy = False
                        self.cut_btn.set_sensitive(True)
                        self.status.set_text("Ready.")
                        try:
                            if abs(snapped - start) > 0.5:
                                dlg = Gtk.AlertDialog()
                                dlg.set_modal(True)
                                dlg.set_message("Start cannot be exact")
                                dlg.set_detail(
                                    f"Without re-encoding the cut must "
                                    f"begin at a keyframe: "
                                    f"{fmt_time(start)} -> "
                                    f"{fmt_time(snapped)}. The output "
                                    f"will include everything from "
                                    f"{fmt_time(snapped)}. Continue?")
                                dlg.set_buttons(["Cancel", "Continue"])

                                def chosen(d, result):
                                    if d.choose_finish(result) == 1:
                                        self._start_save(snapped, end)
                                dlg.choose(self, None, chosen)
                            else:
                                self._start_save(snapped, end)
                        except Exception as e:
                            self.status.set_text(f"Error: {e}")
                        return False

                    GLib.idle_add(decide)
                except Exception as e:
                    fail(e)

            threading.Thread(target=worker, daemon=True).start()

        def _start_save(self, start, end, accurate=False):
            suggested = (Path(self.path).stem + "_cut" +
                         Path(self.path).suffix)
            dialog = Gtk.FileDialog(title="Save cut video")
            dialog.set_initial_name(suggested)
            dialog.save(self.get_root(), None, self._save_chosen)
            # remember the chosen points
            self._pending = (start, end, accurate)

        def _save_chosen(self, dialog, result):
            try:
                f = dialog.save_finish(result)
            except Exception:
                return
            if not f:
                return
            dst = f.get_path()
            start, end, accurate = self._pending
            if Path(dst).resolve() == Path(self.path).resolve():
                self.status.set_text("Error: output is the same as the input.")
                return

            self._busy = True
            self.cut_btn.set_sensitive(False)
            self.status.set_text("Re-encoding…" if accurate else "Cutting…")

            def worker():
                if accurate:
                    snapped = start
                    GLib.idle_add(self.snap_note.set_text, "")
                else:
                    try:
                        snapped = snap_to_keyframe(self.path, start)
                    except Exception:
                        snapped = start
                    GLib.idle_add(lambda: self.snap_note.set_text(
                        f"Start snapped to keyframe: {fmt_time(snapped)}"
                        if abs(snapped - start) > 0.05 else ""))

                def output(line):
                    GLib.idle_add(self.status.set_text, line[-160:])

                rc = run_cut(self.path, snapped, end, dst,
                             on_output=output, accurate=accurate)

                def done():
                    self._busy = False
                    self.cut_btn.set_sensitive(True)
                    if rc == 0:
                        self.status.set_text(f"Saved: {dst}")
                    else:
                        self.status.set_text(f"ffmpeg error (code {rc}).")
                    return False
                GLib.idle_add(done)

            threading.Thread(target=worker, daemon=True).start()

    class MergeWindow(Gtk.ApplicationWindow):
        """Window to merge two or more videos, in order."""

        def __init__(self, app, parent):
            super().__init__(application=app, title="Merge videos")
            self.set_default_size(640, 420)
            self.set_transient_for(parent)
            self.paths: list[str] = []
            self._selected = -1
            self._busy = False

            root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            root.set_margin_top(8); root.set_margin_bottom(8)
            root.set_margin_start(10); root.set_margin_end(10)
            self.set_child(root)

            top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            self.btn_add = Gtk.Button(label="Add files…")
            self.btn_add.connect("clicked", self.on_add)
            self.btn_up = Gtk.Button(label="Up")
            self.btn_up.connect("clicked", lambda *_: self.move(-1))
            self.btn_down = Gtk.Button(label="Down")
            self.btn_down.connect("clicked", lambda *_: self.move(1))
            self.btn_rm = Gtk.Button(label="Remove")
            self.btn_rm.connect("clicked", self.on_remove)
            for w in (self.btn_add, self.btn_up, self.btn_down, self.btn_rm):
                top.append(w)
            root.append(top)

            scroll = Gtk.ScrolledWindow()
            scroll.set_vexpand(True)
            self.listbox = Gtk.ListBox()
            self.listbox.set_selection_mode(Gtk.SelectionMode.SINGLE)
            self.listbox.connect("row-selected", self.on_select)
            scroll.set_child(self.listbox)
            root.append(scroll)

            act = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            self.btn_merge = Gtk.Button(label="✂  Merge")
            self.btn_merge.add_css_class("suggested-action")
            self.btn_merge.connect("clicked", self.on_merge)
            act.append(self.btn_merge)
            root.append(act)

            self.status = Gtk.Label(label="Add at least two videos.", xalign=0)
            self.status.add_css_class("dim-label")
            root.append(self.status)

            self.refresh()

        # ---------------- list management

        def refresh(self):
            while (row := self.listbox.get_row_at_index(0)) is not None:
                self.listbox.remove(row)
            for i, p in enumerate(self.paths):
                row = Gtk.ListBoxRow()
                box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL,
                              spacing=8)
                lbl = Gtk.Label(label=f"{i + 1}. {Path(p).name}", xalign=0)
                lbl.set_hexpand(True)
                lbl.set_ellipsize(Pango.EllipsizeMode.END)
                box.append(lbl)
                row.set_child(box)
                self.listbox.append(row)
            self._update_buttons()

        def _update_buttons(self):
            n = len(self.paths)
            self.btn_merge.set_sensitive(n >= 2 and not self._busy)
            self.btn_up.set_sensitive(self._selected > 0 and not self._busy)
            self.btn_down.set_sensitive(
                0 <= self._selected < n - 1 and not self._busy)
            self.btn_rm.set_sensitive(
                self._selected >= 0 and not self._busy)

        def on_select(self, _listbox, row):
            self._selected = row.get_index() if row else -1
            self._update_buttons()

        def move(self, delta):
            i, j = self._selected, self._selected + delta
            if 0 <= i < len(self.paths) and 0 <= j < len(self.paths):
                self.paths[i], self.paths[j] = self.paths[j], self.paths[i]
                self._selected = j
                self.refresh()

        def on_remove(self, _btn):
            if 0 <= self._selected < len(self.paths):
                del self.paths[self._selected]
                self._selected = -1
                self.refresh()

        def on_add(self, _btn):
            dialog = Gtk.FileDialog(title="Add videos")
            filters = Gio.ListStore.new(Gtk.FileFilter)
            f = Gtk.FileFilter()
            f.set_name("All videos")
            f.add_mime_type("video/*")
            filters.append(f)
            dialog.set_filters(filters)
            dialog.open_multiple(self.get_root(), None, self._added)

        def _added(self, dialog, result):
            try:
                files = dialog.open_multiple_finish(result)
            except Exception:
                return  # cancelled
            # open_multiple_finish returns a Gio.ListModel of GFile
            for i in range(files.get_n_items()):
                gfile = files.get_item(i)
                path = gfile.get_path() if gfile else None
                if path:
                    self.paths.append(path)
            self.refresh()

        # ---------------- merging

        def on_merge(self, _btn):
            if self._busy or len(self.paths) < 2:
                return
            suggested = "merged" + Path(self.paths[0]).suffix
            dialog = Gtk.FileDialog(title="Save merged video")
            dialog.set_initial_name(suggested)
            dialog.save(self.get_root(), None, self._merged_chosen)

        def _merged_chosen(self, dialog, result):
            try:
                f = dialog.save_finish(result)
            except Exception:
                return
            if not f:
                return
            dst = f.get_path()
            inputs = list(self.paths)
            self._busy = True
            self._update_buttons()
            self.status.set_text("Merging…")

            def worker():
                try:
                    rc, method = merge_videos(inputs, dst)
                except Exception as e:
                    rc, method = 1, str(e)

                def done():
                    self._busy = False
                    self._update_buttons()
                    if rc == 0:
                        self.status.set_text(
                            f"Merged {len(inputs)} videos ({method}): {dst}")
                    else:
                        self.status.set_text(
                            f"Merge failed ({method}, code {rc}): {e}")
                    return False
                GLib.idle_add(done)

            threading.Thread(target=worker, daemon=True).start()

    class App(Gtk.Application):
        def __init__(self):
            super().__init__(application_id="it.vxcutter")

        def do_activate(self):
            win = VxCutter(self)
            win.present()

    app = App()
    return app.run(sys.argv[:1])


# ---------------------------------------------------------------- entry point

if __name__ == "__main__":
    if "--cli" in sys.argv or "--version" in sys.argv:
        sys.exit(cli_main(sys.argv[1:]))
    args = [a for a in sys.argv[1:] if not a.startswith("-")]
    initial = args[0] if args else None
    if initial and initial.startswith("file://"):
        # launched from a desktop file / "Open with": receives a URI
        from urllib.parse import urlparse, unquote
        initial = unquote(urlparse(initial).path)
    sys.exit(gui_main(initial))