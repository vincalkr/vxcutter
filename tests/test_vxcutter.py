#!/usr/bin/env python3
"""Tests for vxcutter: time helpers, keyframe snapping, stream-copy cut.

Run with:
    python3 -m unittest discover -s tests -v
"""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import vxcutter


def make_test_video(path: str, duration: int = 6,
                    size: str = "160x120") -> None:
    """Generate a small H.264 test video with a keyframe every second."""
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error",
         "-f", "lavfi", "-i",
         f"testsrc2=duration={duration}:size={size}:rate=25",
         "-c:v", "libx264", "-preset", "ultrafast", "-g", "25",
         path],
        check=True, capture_output=True)


def make_vfr_test_video(path: str, duration: int = 6) -> None:
    """Generate a variable-frame-rate H.264 test video (like a screen
    recording): frame intervals jitter around 40 ms."""
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error",
         "-f", "lavfi", "-i",
         f"testsrc2=duration={duration}:size=160x120:rate=25",
         "-vf", "setpts=PTS+0.004*sin(2*PI*N/7)",
         "-fps_mode", "passthrough",
         "-c:v", "libx264", "-preset", "ultrafast", "-g", "25",
         path],
        check=True, capture_output=True)


def count_frames(path: str, start: float, end: float) -> int:
    """Count video frames with pts in [start, end).

    Full pts dump + filter: ffprobe -read_intervals seeks inaccurately
    (documented), so it cannot be trusted on variable-frame-rate files.
    """
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0",
         "-show_entries", "frame=pts_time", "-of", "csv=p=0", path],
        check=True, capture_output=True, text=True)
    n = 0
    for line in out.stdout.splitlines():
        fields = line.strip().split(",")
        if not fields or not fields[0]:
            continue
        try:
            t = float(fields[0])
        except ValueError:
            continue
        if start <= t < end:
            n += 1
    return n


def probe_duration(path: str) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "csv=p=0", path],
        check=True, capture_output=True, text=True)
    return float(out.stdout.strip())


def probe_codec(path: str) -> str:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0",
         "-show_entries", "stream=codec_name", "-of", "csv=p=0", path],
        check=True, capture_output=True, text=True)
    return out.stdout.strip()


def probe_fps(path: str) -> str:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0",
         "-show_entries", "stream=r_frame_rate", "-of", "csv=p=0", path],
        check=True, capture_output=True, text=True)
    return out.stdout.strip()


class TestTimeParsing(unittest.TestCase):
    def test_seconds(self):
        self.assertAlmostEqual(vxcutter.parse_time("5"), 5.0)
        self.assertAlmostEqual(vxcutter.parse_time("5.25"), 5.25)
        self.assertAlmostEqual(vxcutter.parse_time("5,25"), 5.25)

    def test_minutes_seconds(self):
        self.assertAlmostEqual(vxcutter.parse_time("1:20"), 80.0)
        self.assertAlmostEqual(vxcutter.parse_time("0:05"), 5.0)

    def test_hours(self):
        self.assertAlmostEqual(vxcutter.parse_time("0:01:30"), 90.0)
        self.assertAlmostEqual(vxcutter.parse_time("1:00:00"), 3600.0)
        self.assertAlmostEqual(vxcutter.parse_time("0:01:30.500"), 90.5)

    def test_invalid(self):
        for bad in ("", "abc", "1:2:3:4", ":"):
            with self.assertRaises(ValueError, msg=bad):
                vxcutter.parse_time(bad)

    def test_format_roundtrip(self):
        for t in (0.0, 5.0, 80.25, 3661.5):
            self.assertAlmostEqual(
                vxcutter.parse_time(vxcutter.fmt_time(t)), t, places=3)

    def test_format_shape(self):
        self.assertEqual(vxcutter.fmt_time(0.0), "0:00:00.000")
        self.assertEqual(vxcutter.fmt_time(90.5), "0:01:30.500")


class TestCutting(unittest.TestCase):
    """Integration tests: need ffmpeg/ffprobe and a generated video."""

    @classmethod
    def setUpClass(cls):
        if not (subprocess.run(["which", "ffmpeg"], capture_output=True).returncode == 0
                and subprocess.run(["which", "ffprobe"], capture_output=True).returncode == 0):
            raise unittest.SkipTest("ffmpeg/ffprobe not installed")
        cls.tmp = tempfile.TemporaryDirectory()
        cls.video = str(Path(cls.tmp.name) / "test.mp4")
        make_test_video(cls.video)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_duration(self):
        self.assertAlmostEqual(probe_duration(self.video), 6.0, delta=0.1)

    def test_keyframes_every_second(self):
        kfs = vxcutter.get_keyframes_near(self.video, 3.0)
        # with -g 25 @ 25fps the keyframes are ~1s apart
        self.assertIn(0.0, kfs)
        for a, b in zip(kfs, kfs[1:]):
            self.assertLess(b - a, 1.5)

    def test_snap_to_keyframe(self):
        # keyframes at 0,1,2,... so 2.5 must snap back to 2.0
        self.assertAlmostEqual(vxcutter.snap_to_keyframe(self.video, 2.5), 2.0,
                               delta=0.05)
        # before the first keyframe -> 0
        self.assertAlmostEqual(vxcutter.snap_to_keyframe(self.video, 0.4), 0.0)

    def test_run_cut_stream_copy(self):
        dst = str(Path(self.tmp.name) / "cut.mp4")
        rc = vxcutter.run_cut(self.video, 2.0, 4.0, dst)
        self.assertEqual(rc, 0)
        self.assertAlmostEqual(probe_duration(dst), 2.0, delta=0.15)
        # stream copy: codec must be unchanged
        self.assertEqual(probe_codec(dst), probe_codec(self.video))

    def test_run_cut_snapped_start(self):
        dst = str(Path(self.tmp.name) / "cut_snapped.mp4")
        start = vxcutter.snap_to_keyframe(self.video, 2.5)
        rc = vxcutter.run_cut(self.video, start, 5.0, dst)
        self.assertEqual(rc, 0)
        self.assertAlmostEqual(probe_duration(dst), 5.0 - start, delta=0.15)

    def test_run_cut_accurate(self):
        # re-encoded cut: exact points, no keyframe snapping
        dst = str(Path(self.tmp.name) / "cut_accurate.mp4")
        rc = vxcutter.run_cut(self.video, 2.3, 4.3, dst, accurate=True)
        self.assertEqual(rc, 0)
        # stream copy of 2.3->4.3 would snap to 2.0 and last 2.3s
        self.assertAlmostEqual(probe_duration(dst), 2.0, delta=0.15)
        # same codec and fps as the source
        self.assertEqual(probe_codec(dst), probe_codec(self.video))
        self.assertEqual(probe_fps(dst), probe_fps(self.video))

    def test_run_cut_accurate_keeps_vfr(self):
        # VFR source (screen recordings): no frame may be dropped
        vfr = str(Path(self.tmp.name) / "vfr.mp4")
        make_vfr_test_video(vfr)
        src_frames = count_frames(vfr, 2.3, 4.3)
        dst = str(Path(self.tmp.name) / "vfr_cut.mp4")
        rc = vxcutter.run_cut(vfr, 2.3, 4.3, dst, accurate=True)
        self.assertEqual(rc, 0)
        out_frames = count_frames(dst, 0.0, 2.0)
        self.assertLessEqual(abs(out_frames - src_frames), 1)

    def test_merge_stream_copy(self):
        v2 = str(Path(self.tmp.name) / "test2.mp4")
        make_test_video(v2)
        dst = str(Path(self.tmp.name) / "merged.mp4")
        rc, method = vxcutter.merge_videos([self.video, v2], dst)
        self.assertEqual(rc, 0)
        self.assertEqual(method, "stream copy")
        self.assertAlmostEqual(probe_duration(dst), 12.0, delta=0.3)
        self.assertEqual(probe_codec(dst), probe_codec(self.video))

    def test_merge_reencode_different_resolution(self):
        v2 = str(Path(self.tmp.name) / "test_big.mp4")
        make_test_video(v2, size="320x240")
        dst = str(Path(self.tmp.name) / "merged_re.mp4")
        rc, method = vxcutter.merge_videos([self.video, v2], dst)
        self.assertEqual(rc, 0)
        self.assertEqual(method, "re-encoded")
        self.assertAlmostEqual(probe_duration(dst), 12.0, delta=0.3)
        # scaled to the first input's resolution
        self.assertEqual(vxcutter.probe_params(dst)["width"], 160)
        self.assertEqual(vxcutter.probe_params(dst)["height"], 120)

    def test_merge_needs_two_inputs(self):
        with self.assertRaises(ValueError):
            vxcutter.merge_videos([self.video], "/tmp/x.mp4")

    def test_cli_main(self):
        dst = str(Path(self.tmp.name) / "cli_cut.mp4")
        rc = vxcutter.cli_main(
            ["--cli", self.video, "-s", "1", "-e", "3", dst])
        self.assertEqual(rc, 0)
        self.assertTrue(Path(dst).exists())
        self.assertAlmostEqual(probe_duration(dst), 2.0, delta=0.15)

    def test_cli_version(self):
        with self.assertRaises(SystemExit) as cm:
            vxcutter.cli_main(["--version"])
        self.assertEqual(cm.exception.code, 0)


if __name__ == "__main__":
    unittest.main()