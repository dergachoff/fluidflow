"""Binary discovery and Linux encoder capability probing."""

from __future__ import annotations

import math
import os
import platform
import re
import shutil
import subprocess
from pathlib import Path
from typing import Optional

from .types import EngineCapabilities

_cached_caps: Optional[EngineCapabilities] = None


def usable_cpu_count() -> int:
    """CPUs this process may use: the OS count, capped by any cgroup v2 CPU quota on its path."""
    count = (os.process_cpu_count() if hasattr(os, "process_cpu_count") else os.cpu_count()) or 1
    try:
        with open("/proc/self/cgroup") as f:
            path = next(line[3:].rstrip("\n") for line in f if line.startswith("0::"))
    except (OSError, ValueError, StopIteration):
        return count
    while True:
        try:
            with open(os.path.join("/sys/fs/cgroup", path.lstrip("/"), "cpu.max")) as f:
                quota, period = f.read().split()
            if quota != "max":
                count = min(count, max(1, math.ceil(int(quota) / int(period))))
        except (OSError, ValueError):
            pass
        if path in ("", "/"):
            return count
        path = os.path.dirname(path)


def _find_binary(name: str, env_var: str, custom_path: Optional[str] = None) -> Optional[str]:
    if custom_path and os.path.isfile(custom_path) and os.access(custom_path, os.X_OK):
        return custom_path

    env_val = os.environ.get(env_var)
    if env_val and os.path.isfile(env_val) and os.access(env_val, os.X_OK):
        return env_val

    repo_bin = Path(__file__).resolve().parent.parent / "bin" / name
    if repo_bin.is_file() and os.access(repo_bin, os.X_OK):
        return str(repo_bin)

    found = shutil.which(name)
    if found:
        return found

    for candidate in (f"/usr/local/bin/{name}", f"/usr/bin/{name}"):
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate

    return None


def resolve_ffmpeg_path(custom_path: Optional[str] = None) -> Optional[str]:
    return _find_binary("ffmpeg", "FLUIDFLOW_FFMPEG", custom_path)


def resolve_ffprobe_path(custom_path: Optional[str] = None) -> Optional[str]:
    return _find_binary("ffprobe", "FLUIDFLOW_FFPROBE", custom_path)


def resolve_rife_path(custom_path: Optional[str] = None) -> Optional[str]:
    return _find_binary("rife-ncnn-vulkan", "FLUIDFLOW_RIFE", custom_path)


def passthrough_fps_args(ffmpeg_path: str) -> tuple[str, ...]:
    # ffmpeg 5.1 added -fps_mode; ffmpeg 9.0 removed -vsync.
    try:
        res = subprocess.run(
            [ffmpeg_path, "-hide_banner", "-h", "long"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=5,
            check=False,
        )
        if "-fps_mode" in (res.stdout or ""):
            return ("-fps_mode", "passthrough")
    except Exception:
        pass
    return ("-vsync", "0")


def detect_capabilities(custom_rife_path: Optional[str] = None) -> EngineCapabilities:
    global _cached_caps
    if _cached_caps is not None and not custom_rife_path:
        return _cached_caps

    ffmpeg_path = resolve_ffmpeg_path()
    ffprobe_path = resolve_ffprobe_path()
    rife_path = resolve_rife_path(custom_rife_path)

    ffmpeg_version: Optional[str] = None
    h264_encoders: list[str] = []
    hevc_encoders: list[str] = []

    if ffmpeg_path:
        try:
            res = subprocess.run(
                [ffmpeg_path, "-version"],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                timeout=5,
                check=False,
            )
            if res.stdout:
                ffmpeg_version = res.stdout.splitlines()[0].strip()
        except Exception:
            pass

        try:
            res = subprocess.run(
                [ffmpeg_path, "-hide_banner", "-encoders"],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                timeout=5,
                check=False,
            )
            enc = res.stdout or ""

            def has_enc(name: str) -> bool:
                return re.search(rf"\b{re.escape(name)}\b", enc) is not None

            for c in ("h264_nvenc", "h264_qsv", "h264_vaapi"):
                if has_enc(c):
                    h264_encoders.append(c)
            if has_enc("libx264"):
                h264_encoders.append("libx264")

            for c in ("hevc_nvenc", "hevc_qsv", "hevc_vaapi"):
                if has_enc(c):
                    hevc_encoders.append(c)
            if has_enc("libx265"):
                hevc_encoders.append("libx265")
        except Exception:
            pass

    caps = EngineCapabilities(
        platform=os.name if platform.system() == "" else platform.system().lower(),
        arch=platform.machine(),
        ffmpegPath=ffmpeg_path,
        ffprobePath=ffprobe_path,
        ffmpegVersion=ffmpeg_version,
        hasVideoToolboxHelper=False,
        videoToolboxSupported=False,
        rifePath=rife_path,
        hwEncoders={
            "h264": h264_encoders,
            "hevc": hevc_encoders,
        },
    )

    if not custom_rife_path:
        _cached_caps = caps
    return caps
