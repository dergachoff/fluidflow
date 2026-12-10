"""Video metadata probing via ffprobe, matching Fluidflow 2.1.2's probe.ts."""

from __future__ import annotations

import json
import math
import os
import re
import subprocess
from typing import Optional

from .binaries import resolve_ffprobe_path
from .types import ClipInfo, ColorMetadata, js_round


def parse_fraction(rate: Optional[str]) -> tuple[int, int, float]:
    if not rate or rate == "0/0":
        return 30, 1, 30.0
    parts = rate.split("/")
    if len(parts) == 2:
        try:
            num = float(parts[0])
            den = float(parts[1])
            if math.isfinite(num) and math.isfinite(den) and den > 0 and num > 0:
                return int(num), int(den), num / den
        except ValueError:
            pass
    try:
        v = float(rate)
        if math.isfinite(v) and v > 0:
            return js_round(v * 1000), 1000, v
    except ValueError:
        pass
    return 30, 1, 30.0


def detect_bit_depth(pix_fmt: str, bits_per_raw_sample: Optional[str] = None) -> int:
    if bits_per_raw_sample is not None:
        try:
            parsed = int(bits_per_raw_sample)
            if parsed >= 8:
                return parsed
        except (ValueError, TypeError):
            pass
    if re.search(r"12(le|be)?|p12", pix_fmt, re.IGNORECASE):
        return 12
    if re.search(r"10(le|be)?|p10|x420|p420", pix_fmt, re.IGNORECASE):
        return 10
    return 8


def probe_clip(file_path: str) -> ClipInfo:
    ffprobe = resolve_ffprobe_path()
    if not ffprobe:
        raise RuntimeError("ffprobe was not found. Please check your FFmpeg installation.")

    res = subprocess.run(
        [
            ffprobe,
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            file_path,
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        check=False,
    )
    if res.returncode != 0:
        raise RuntimeError(f"ffprobe failed ({res.returncode}): {res.stderr.strip() or 'Unknown error'}")

    data = json.loads(res.stdout)
    streams: list[dict] = data.get("streams") or []
    fmt: dict = data.get("format") or {}

    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    if video is None:
        raise RuntimeError("No video track found in this file.")

    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    avg_rate = video.get("avg_frame_rate")
    raw_rate = avg_rate if (avg_rate and avg_rate != "0/0") else video.get("r_frame_rate")
    fps_num, fps_den, fps_val = parse_fraction(raw_rate)

    duration = 0.0
    for cand in (video.get("duration"), fmt.get("duration")):
        if cand is not None:
            try:
                val = float(cand)
                if val > 0:
                    duration = val
                    break
            except (ValueError, TypeError):
                pass

    frame_count = 0
    if video.get("nb_frames") is not None:
        try:
            frame_count = int(video["nb_frames"])
        except (ValueError, TypeError):
            frame_count = 0
    if not frame_count and duration > 0 and fps_val > 0:
        frame_count = js_round(duration * fps_val)

    rotation = 0
    tags = video.get("tags") or {}
    if tags.get("rotate") is not None:
        try:
            rotation = int(float(tags["rotate"]))
        except (ValueError, TypeError):
            rotation = 0
    elif isinstance(video.get("side_data_list"), list):
        for sd in video["side_data_list"]:
            if isinstance(sd, dict) and isinstance(sd.get("rotation"), (int, float)):
                rotation = int(sd["rotation"])
                break

    pix_fmt = str(video.get("pix_fmt") or "yuv420p")
    bit_depth = detect_bit_depth(pix_fmt, video.get("bits_per_raw_sample"))
    color_transfer = video.get("color_transfer") or None
    color_primaries = video.get("color_primaries") or None
    color_space = video.get("color_space") or None
    color_range = video.get("color_range") or None
    is_hdr = bit_depth >= 10 and (
        color_transfer in ("smpte2084", "arib-std-b67") or color_primaries == "bt2020"
    )

    color = ColorMetadata(
        colorPrimaries=color_primaries,
        colorTransfer=color_transfer,
        colorSpace=color_space,
        colorRange=color_range,
        pixFmt=pix_fmt,
        bitDepth=bit_depth,
        isHDR=is_hdr,
    )

    bit_rate = 0
    for cand in (video.get("bit_rate"), fmt.get("bit_rate")):
        if cand is not None:
            try:
                val = int(float(cand))
                if val > 0:
                    bit_rate = val
                    break
            except (ValueError, TypeError):
                pass

    return ClipInfo(
        path=file_path,
        fileName=os.path.basename(file_path),
        frameCount=frame_count,
        fps=fps_val,
        fpsNum=fps_num,
        fpsDen=fps_den,
        duration=duration,
        width=int(video.get("width") or 0),
        height=int(video.get("height") or 0),
        codecName=str(video.get("codec_name") or "unknown"),
        bitRate=bit_rate,
        hasAudio=audio is not None,
        audioCodec=str(audio.get("codec_name") or "aac") if audio else None,
        rotation=rotation,
        color=color,
    )
