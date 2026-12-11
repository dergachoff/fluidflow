#!/usr/bin/env python3
"""End-to-end verification for the Fluidflow command-line pipeline."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from fluidflow import (
    DEFAULT_DETECTION_OPTIONS,
    EMPTY_OVERRIDES,
    analyze_clip,
    probe_clip,
)
from fluidflow.binaries import resolve_ffmpeg_path
from fluidflow.interpolator import interpolate_phases_ffmpeg_mci, interpolate_phases_rife


def make_textured_frame(w: int, h: int, offset_x: float, scene: int) -> bytes:
    """Create a non-periodic rich textured RGB24 frame so block matching tracks true motion."""
    y = np.arange(h, dtype=np.float32)[:, None]
    x = np.arange(w, dtype=np.float32)[None, :] + float(offset_x)
    if scene == 0:
        # Incommensurate frequencies + radial envelope so pattern never repeats periodically
        r = 128.0 + 55.0 * np.sin(x * 0.031 + y * 0.017) + 45.0 * np.cos(x * 0.073 - y * 0.053)
        g = 120.0 + 55.0 * np.cos(x * 0.023 + y * 0.041) + 40.0 * np.sin(x * 0.061 + y * 0.089)
        b = 110.0 + 55.0 * np.sin(x * 0.043 - y * 0.029) + 40.0 * np.cos(x * 0.083 + y * 0.037)
    else:
        r = 35.0 + 45.0 * np.cos(x * 0.029 + y * 0.047) + 30.0 * np.sin(x * 0.071)
        g = 180.0 + 45.0 * np.sin(x * 0.037 - y * 0.059) + 30.0 * np.cos(y * 0.083)
        b = 195.0 + 40.0 * np.cos(x * 0.053 + y * 0.031) + 25.0 * np.sin(x * 0.067)
    rgb = np.stack([r, g, b], axis=-1).clip(0, 255).astype(np.uint8)
    return rgb.tobytes()


def generate_synthetic_clip(out_mp4: Path, w: int = 320, h: int = 180, fps: int = 24) -> None:
    """Generate 48-frame test clip with HappyWan 4-beat cadence, a scene cut, a clean shot, and a freeze."""
    frames: list[bytes] = []

    # Shot 0 (frames 0..23): 4-beat cadence [0, 1, 2, 4, 4, 5, 6, 8, 8, ...]
    # Every 4th frame is a duplicate and the frame before it jumps 2x!
    pan_speed = 6.0
    pos = 0.0
    for i in range(24):
        beat = i % 4
        if i > 0:
            if beat == 0:
                pos += 0.0  # duplicate!
            elif beat == 3:
                pos += 2.0 * pan_speed  # 2x jump!
            else:
                pos += pan_speed
        frames.append(make_textured_frame(w, h, pos, scene=0))

    # Shot 1 (frames 24..39): Scene cut + clean uniform motion
    pos = 0.0
    for i in range(16):
        if i > 0:
            pos += pan_speed
        frames.append(make_textured_frame(w, h, pos, scene=1))

    # Freeze segment (frames 40..47): 8 identical frames
    freeze_frame = make_textured_frame(w, h, pos, scene=1)
    for _ in range(8):
        frames.append(freeze_frame)

    assert len(frames) == 48
    raw_video = b"".join(frames)

    cmd = [
        "ffmpeg",
        "-v",
        "error",
        "-y",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s",
        f"{w}x{h}",
        "-r",
        str(fps),
        "-i",
        "pipe:0",
        "-f",
        "lavfi",
        "-i",
        "sine=frequency=440:duration=2.0",
        "-c:v",
        "libx264",
        "-crf",
        "14",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        "-shortest",
        str(out_mp4),
    ]
    res = subprocess.run(cmd, input=raw_video, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
    if res.returncode != 0:
        raise RuntimeError(f"Failed to generate synthetic clip: {res.stderr.decode('utf-8', errors='replace')}")


def main() -> int:
    print("1. Checking CLI capabilities...")
    cap_res = subprocess.run(
        [sys.executable, str(REPO_ROOT / "fluidflow_cli.py"), "capabilities"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        check=True,
    )
    caps = json.loads(cap_res.stdout)
    assert caps["ffmpegPath"] == "/usr/bin/ffmpeg", caps
    assert caps["ffprobePath"] == "/usr/bin/ffprobe", caps
    assert "libx264" in caps["hwEncoders"]["h264"], caps
    assert "libx265" in caps["hwEncoders"]["hevc"], caps
    print("   OK:", caps["ffmpegVersion"])

    with tempfile.TemporaryDirectory(prefix="fluidflow-test-") as tmp:
        tmp_dir = Path(tmp)
        clip_path = tmp_dir / "synthetic_happywan.mp4"

        print("2. Generating 48-frame synthetic HappyWan clip...")
        generate_synthetic_clip(clip_path)

        print("3. Running Python analyze_clip...")
        py_analysis = analyze_clip(str(clip_path), DEFAULT_DETECTION_OPTIONS, EMPTY_OVERRIDES)
        py = py_analysis.to_dict()

        assert py["totalHitches"] > 0, "Expected hitches in Shot 0"
        assert len(py["targets"]) > 0, "Expected retimed targets in Shot 0"
        assert any(s["isFreeze"] for s in py["shots"]), "Expected freeze shot to be detected"

        print("4. Testing CLI analyze + recompute + render...")
        analysis_json = tmp_dir / "analysis.json"
        status_json = tmp_dir / "status.json"
        subprocess.run(
            [
                sys.executable,
                str(REPO_ROOT / "fluidflow_cli.py"),
                "analyze",
                str(clip_path),
                "--out",
                str(analysis_json),
                "--status-file",
                str(status_json),
            ],
            check=True,
        )
        assert analysis_json.is_file() and status_json.is_file()

        recomputed_json = tmp_dir / "recomputed.json"
        subprocess.run(
            [
                sys.executable,
                str(REPO_ROOT / "fluidflow_cli.py"),
                "recompute",
                "--analysis",
                str(analysis_json),
                "--overrides-json",
                json.dumps({"disabledShotIds": [0], "disabledFrameIndices": []}),
                "--out",
                str(recomputed_json),
            ],
            check=True,
        )
        recomp = json.loads(recomputed_json.read_text())
        assert recomp["targets"] == [], f"Expected 0 targets when shot 0 disabled, got {recomp['targets']}"

        verif_json = tmp_dir / "verification.json"
        subprocess.run(
            [
                sys.executable,
                str(REPO_ROOT / "fluidflow_cli.py"),
                "render",
                "--analysis",
                str(analysis_json),
                "--out",
                str(verif_json),
                "--status-file",
                str(status_json),
            ],
            check=True,
        )
        verif = json.loads(verif_json.read_text())
        out_mp4 = Path(verif["outputPath"])
        assert out_mp4.is_file()
        assert verif["replacedCount"] == len(py["targets"])
        assert verif["hitchesBefore"] > 0
        assert verif["hitchesAfter"] == 0, f"Expected 0 hitches after render, got {verif['hitchesAfter']}"
        assert verif["jitterAfter"] < verif["jitterBefore"], (
            f"Expected jitter reduction: {verif['jitterBefore']} -> {verif['jitterAfter']}"
        )

        out_info = probe_clip(str(out_mp4))
        assert out_info.frameCount == 48
        assert out_info.width == 320 and out_info.height == 180
        assert out_info.hasAudio is True

        print(
            f"   Render OK: {verif['replacedCount']} frames interpolated, "
            f"hitches {verif['hitchesBefore']} -> {verif['hitchesAfter']}, "
            f"jitter {verif['jitterBefore']:.3f} -> {verif['jitterAfter']:.3f}"
        )

        print("5. Testing CLI one-shot `flow` command...")
        flow_res = subprocess.run(
            [
                sys.executable,
                str(REPO_ROOT / "fluidflow_cli.py"),
                "flow",
                str(clip_path),
                "--suffix",
                "_cli_test",
                "--json",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            check=True,
        )
        flow_payload = json.loads(flow_res.stdout)
        assert Path(flow_payload["verification"]["outputPath"]).is_file()
        assert flow_payload["verification"]["hitchesAfter"] == 0

        print("6. Testing RIFE calls with a fake rife-ncnn-vulkan...")
        rife_dir = tmp_dir / "rife"
        (rife_dir / "rife-v4.6").mkdir(parents=True)
        rife_log = tmp_dir / "rife_calls.jsonl"
        fake_rife = rife_dir / "rife-ncnn-vulkan"
        fake_rife.write_text(
            f"#!{sys.executable}\n"
            "import json, shutil, sys\n"
            f"open({str(rife_log)!r}, 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n"
            "a = sys.argv[1:]\n"
            "shutil.copyfile(a[a.index('-0') + 1], a[a.index('-o') + 1])\n"
        )
        fake_rife.chmod(0o755)
        ffmpeg = resolve_ffmpeg_path()
        w, h = 64, 48
        frame_a = make_textured_frame(w, h, 0.0, 0)
        frame_b = make_textured_frame(w, h, 8.0, 0)
        out = interpolate_phases_rife(ffmpeg, str(fake_rife), frame_a, frame_b, [0.3, 0.7], w, h, "rgb24", w * h * 3)
        calls = [json.loads(line) for line in rife_log.read_text().splitlines()]
        assert out == [frame_a, frame_a], "Expected one RIFE frame per phase"
        assert [c[c.index("-s") + 1] for c in calls] == ["0.300000", "0.700000"], calls
        assert all(c[c.index("-m") + 1] == str((rife_dir / "rife-v4.6").resolve()) for c in calls), calls

        (rife_dir / "rife-v4.6").rmdir()
        out = interpolate_phases_rife(ffmpeg, str(fake_rife), frame_a, frame_b, [0.3], w, h, "rgb24", w * h * 3)
        assert len(rife_log.read_text().splitlines()) == 2, "RIFE must not run without its v4 model"
        assert out == interpolate_phases_ffmpeg_mci(ffmpeg, frame_a, frame_b, [0.3], w, h, "rgb24", w * h * 3)
        print("   OK: one exact-timestep call per phase, minterpolate without the model")

    print("\nALL END-TO-END TESTS PASSED!")
    return 0


if __name__ == "__main__":
    sys.exit(main())
