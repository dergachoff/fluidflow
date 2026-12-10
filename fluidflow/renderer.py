"""Render orchestration and output path builder.

Ported from Fluidflow 2.1.2's electron/engine/renderer.ts.
"""

from __future__ import annotations

import os
import threading
from pathlib import Path
from typing import Callable, Optional

from .binaries import detect_capabilities
from .interpolator import render_with_ffmpeg_engine
from .types import AnalysisData, ExportOptions, PostRenderVerification


def build_output_path(input_path: str, options: ExportOptions) -> str:
    in_path = Path(input_path)
    input_ext = in_path.suffix.lower()
    stem = in_path.stem
    suffix = (options.suffix or "_flow").strip() or "_flow"

    if options.codec == "prores":
        out_ext = ".mov"
    elif input_ext == ".mov":
        out_ext = ".mov"
    else:
        out_ext = ".mp4"

    raw_dir = (options.outputDir or "").strip() or str(in_path.parent)
    out_dir = raw_dir if os.access(raw_dir, os.W_OK) else str(in_path.parent)

    candidate = os.path.join(out_dir, f"{stem}{suffix}{out_ext}")
    n = 2
    while os.path.exists(candidate):
        candidate = os.path.join(out_dir, f"{stem}{suffix}_{n}{out_ext}")
        n += 1
    return candidate


def render_clip(
    analysis: AnalysisData,
    options: ExportOptions,
    on_progress: Optional[Callable[[float, str], None]] = None,
    cancel_event: Optional[threading.Event] = None,
) -> PostRenderVerification:
    if len(analysis.targets) == 0:
        raise RuntimeError("No active frames selected to retime.")

    output_path = build_output_path(analysis.info.path, options)
    caps = detect_capabilities(options.rifePath)

    if options.engine == "videotoolbox":
        raise RuntimeError("Apple VideoToolbox is not available on Linux.")
    elif options.engine == "rife":
        if not caps.rifePath:
            raise RuntimeError("rife-ncnn-vulkan was not found.")
        selected = "rife"
    elif options.engine == "ffmpeg-mci":
        selected = "ffmpeg-mci"
    else:
        selected = "rife" if caps.rifePath else "ffmpeg-mci"

    try:
        return render_with_ffmpeg_engine(
            analysis,
            output_path,
            options,
            selected == "rife",
            on_progress,
            cancel_event,
        )
    except Exception:
        if os.path.exists(output_path):
            try:
                os.unlink(output_path)
            except Exception:
                pass
        raise
