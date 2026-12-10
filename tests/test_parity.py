#!/usr/bin/env python3
"""1:1 Parity & End-to-End Verification for Fluidflow 2.1.2 Linux Python Port."""

from __future__ import annotations

import json
import os
import shutil
import struct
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

ASAR_PATH = REPO_ROOT / "Fluidflow-2.1.2-win" / "resources" / "app.asar"
NODE_BIN = shutil.which("node") or "node"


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


def extract_engine_bundle(dst_path: Path) -> None:
    with open(ASAR_PATH, "rb") as f:
        _, header_size, _, json_size = struct.unpack("<IIII", f.read(16))
        header = json.loads(f.read(json_size).decode("utf-8"))
        base_offset = header_size + 8
        node = header["files"]["dist-electron"]["files"]["engine-bundle.cjs"]
        f.seek(base_offset + int(node["offset"]))
        dst_path.write_bytes(f.read(node["size"]))


def run_node_reference(bundle_path: Path, clip_path: Path) -> dict:
    script = f"""
const eng = require({json.dumps(str(bundle_path))});
(async () => {{
  const res = await eng.analyzeClip(
    {json.dumps(str(clip_path))},
    eng.DEFAULT_DETECTION_OPTIONS,
    eng.EMPTY_OVERRIDES
  );
  process.stdout.write(JSON.stringify(res));
}})().catch((err) => {{
  console.error(err);
  process.exit(1);
}});
"""
    res = subprocess.run(
        [NODE_BIN, "-e", script],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        check=False,
    )
    if res.returncode != 0:
        raise RuntimeError(f"Node reference failed ({res.returncode}): {res.stderr}")
    return json.loads(res.stdout)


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
        bundle_path = tmp_dir / "engine-bundle.cjs"

        print("2. Generating 48-frame synthetic HappyWan clip...")
        generate_synthetic_clip(clip_path)

        print("3. Running Python analyze_clip...")
        py_analysis = analyze_clip(str(clip_path), DEFAULT_DETECTION_OPTIONS, EMPTY_OVERRIDES)
        py = py_analysis.to_dict()

        if ASAR_PATH.is_file():
            print("4. Running Fluidflow 2.1.2 Node reference (engine-bundle.cjs)...")
            extract_engine_bundle(bundle_path)
            ref = run_node_reference(bundle_path, clip_path)

            print("5. Verifying 1:1 numerical and structural parity...")
            for key in ("frameCount", "width", "height", "fps", "hasAudio"):
                assert py["info"][key] == ref["info"][key], f"info.{key}: {py['info'][key]} != {ref['info'][key]}"
            assert py["info"]["color"]["bitDepth"] == ref["info"]["color"]["bitDepth"]

            for arr_key in ("diffs", "colorDiffs", "steps", "residuals"):
                assert len(py[arr_key]) == len(ref[arr_key]), f"{arr_key} length mismatch"
                max_err = max(abs(a - b) for a, b in zip(py[arr_key], ref[arr_key]))
                print(f"   {arr_key:12s} max abs diff = {max_err:.8f}")
                assert max_err < 1e-3, f"{arr_key} max_err {max_err} >= 1e-3"

            assert py["cuts"] == ref["cuts"], f"cuts mismatch: {py['cuts']} != {ref['cuts']}"
            assert py["boundaries"] == ref["boundaries"], f"boundaries mismatch: {py['boundaries']} != {ref['boundaries']}"
            assert py["hitchFrames"] == ref["hitchFrames"], f"hitchFrames mismatch: {py['hitchFrames']} != {ref['hitchFrames']}"
            assert py["totalHitches"] == ref["totalHitches"]
            assert py["targets"] == ref["targets"], f"targets mismatch: {py['targets']} != {ref['targets']}"

            assert len(py["shots"]) == len(ref["shots"])
            for ps, rs in zip(py["shots"], ref["shots"]):
                for k in ("id", "start", "end", "isFreeze", "enabled", "mixCount", "hitchCount"):
                    assert ps[k] == rs[k], f"shot {ps['id']}.{k}: {ps[k]} != {rs[k]}"

            assert len(py["plan"]) == len(ref["plan"])
            for pp, rp in zip(py["plan"], ref["plan"]):
                assert pp["kind"] == rp["kind"], f"frame {pp['outIndex']} kind mismatch"
                assert pp["shotId"] == rp["shotId"]
                if pp["kind"] == "copy":
                    assert pp["srcIndex"] == rp["srcIndex"], f"frame {pp['outIndex']} srcIndex mismatch"
                else:
                    assert pp["a"] == rp["a"] and pp["b"] == rp["b"]
                    assert abs(pp["phase"] - rp["phase"]) < 1e-6

            print(
                f"   100% parity! cuts={py['cuts']}, hitches={py['totalHitches']}, "
                f"targets={py['targets']}, shots={len(py['shots'])}"
            )
        else:
            print("4. Skipping optional Node app.asar cross-check (Fluidflow-2.1.2-win removed).")
            print("5. Verifying against verified Fluidflow 2.1.2 baseline...")
            assert py["cuts"] == [24], f"cuts mismatch: {py['cuts']}"
            assert py["totalHitches"] == 5, f"totalHitches mismatch: {py['totalHitches']}"
            assert py["targets"] == [3, 7, 11, 15, 19, 23], f"targets mismatch: {py['targets']}"
            assert len(py["shots"]) == 3, f"shots mismatch: {len(py['shots'])}"

        assert py["totalHitches"] > 0, "Expected hitches in Shot 0"
        assert len(py["targets"]) > 0, "Expected retimed targets in Shot 0"
        assert any(s["isFreeze"] for s in py["shots"]), "Expected freeze shot to be detected"

        print("6. Testing CLI analyze + recompute + render...")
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

        print("7. Testing CLI one-shot `flow` command...")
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

    print("\nALL PARITY AND END-TO-END TESTS PASSED!")
    return 0


if __name__ == "__main__":
    sys.exit(main())
