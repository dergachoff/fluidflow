#!/usr/bin/env python3
"""Command-line interface and PHP backend bridge for Fluidflow 2.1.2 (Linux Python port)."""

from __future__ import annotations

import argparse
import json
import os
import signal
import sys
import threading
import time
from typing import Any, Optional

from fluidflow import (
    AnalysisData,
    CancelledError,
    DetectionOptions,
    DetectionOverrides,
    ExportOptions,
    analyze_clip,
    detect_capabilities,
    render_clip,
    run_detection,
)


def _atomic_write_json(path: str, payload: dict[str, Any]) -> None:
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp = f"{path}.tmp.{os.getpid()}"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(payload, f)
    os.replace(tmp, path)


def _load_json_arg(json_str: Optional[str], file_path: Optional[str]) -> Optional[dict[str, Any]]:
    if file_path:
        with open(file_path, "r", encoding="utf-8") as f:
            return json.load(f)
    if json_str:
        return json.loads(json_str)
    return None


def _make_progress_cb(
    stage_default: str,
    status_file: Optional[str],
    progress_jsonl: bool,
):
    def on_progress(progress: float, detail: str) -> None:
        stage = "finalizing" if (stage_default == "rendering" and progress >= 0.96) else stage_default
        evt = {
            "stage": stage,
            "progress": round(float(progress), 4),
            "detail": detail,
            "updatedAt": time.time(),
        }
        if status_file:
            _atomic_write_json(status_file, evt)
        if progress_jsonl:
            sys.stderr.write(json.dumps(evt) + "\n")
            sys.stderr.flush()

    return on_progress


def _setup_cancel_handler() -> threading.Event:
    cancel_event = threading.Event()

    def _handler(_signum, _frame):
        cancel_event.set()

    signal.signal(signal.SIGTERM, _handler)
    signal.signal(signal.SIGINT, _handler)
    return cancel_event


def cmd_capabilities(args: argparse.Namespace) -> int:
    caps = detect_capabilities(args.rife_path)
    print(json.dumps(caps.to_dict(), indent=2))
    return 0


def cmd_analyze(args: argparse.Namespace) -> int:
    cancel_event = _setup_cancel_handler()
    opts = DetectionOptions.from_dict(_load_json_arg(args.options_json, args.options_file))
    ovrs = DetectionOverrides.from_dict(_load_json_arg(args.overrides_json, args.overrides_file))
    cb = _make_progress_cb("analyzing", args.status_file, args.progress_jsonl)

    analysis = analyze_clip(args.input_path, opts, ovrs, on_progress=cb, cancel_event=cancel_event)
    data = analysis.to_dict()

    if args.out:
        _atomic_write_json(args.out, data)
    else:
        print(json.dumps(data))
    return 0


def cmd_recompute(args: argparse.Namespace) -> int:
    with open(args.analysis, "r", encoding="utf-8") as f:
        analysis = AnalysisData.from_dict(json.load(f))

    opts_raw = _load_json_arg(args.options_json, args.options_file)
    ovrs_raw = _load_json_arg(args.overrides_json, args.overrides_file)
    opts = DetectionOptions.from_dict(opts_raw) if opts_raw is not None else analysis.options
    ovrs = DetectionOverrides.from_dict(ovrs_raw) if ovrs_raw is not None else analysis.overrides

    updated = run_detection(
        analysis.info,
        analysis.diffs,
        analysis.steps,
        analysis.colorDiffs,
        analysis.residuals,
        opts,
        ovrs,
        analysis.analysisMs,
    )
    data = updated.to_dict()
    if args.out:
        _atomic_write_json(args.out, data)
    else:
        print(json.dumps(data))
    return 0


def cmd_render(args: argparse.Namespace) -> int:
    cancel_event = _setup_cancel_handler()
    with open(args.analysis, "r", encoding="utf-8") as f:
        analysis = AnalysisData.from_dict(json.load(f))

    exp_opts = ExportOptions.from_dict(_load_json_arg(args.export_json, args.export_file))
    cb = _make_progress_cb("rendering", args.status_file, args.progress_jsonl)

    verification = render_clip(analysis, exp_opts, on_progress=cb, cancel_event=cancel_event)
    data = verification.to_dict()
    if args.out:
        _atomic_write_json(args.out, data)
    else:
        print(json.dumps(data))
    return 0


def cmd_flow(args: argparse.Namespace) -> int:
    cancel_event = _setup_cancel_handler()
    opts = DetectionOptions.from_dict(_load_json_arg(args.options_json, None))
    ovrs = DetectionOverrides()
    exp = ExportOptions(
        engine=args.engine,
        codec=args.codec,
        quality=args.quality,
        preserve10Bit=not args.no_10bit,
        audioMode=args.audio,
        suffix=args.suffix,
        outputDir=args.output_dir,
        rifePath=args.rife_path,
    )

    def on_analyze(p: float, detail: str) -> None:
        if not args.json:
            sys.stderr.write(f"\r[Analyze {int(p * 100):3d}%] {detail:<60}")
            sys.stderr.flush()

    def on_render(p: float, detail: str) -> None:
        if not args.json:
            sys.stderr.write(f"\r[Render  {int(p * 100):3d}%] {detail:<60}")
            sys.stderr.flush()

    analysis = analyze_clip(args.input_path, opts, ovrs, on_progress=on_analyze, cancel_event=cancel_event)
    if not args.json:
        sys.stderr.write("\n")

    if len(analysis.targets) == 0:
        if args.json:
            print(json.dumps({"analysis": analysis.to_dict(), "verification": None, "skipped": True}))
        else:
            print(
                f"No choppy frames detected in {analysis.info.fileName} "
                f"({analysis.info.frameCount} frames, {len(analysis.shots)} shots). Nothing to retime."
            )
        return 0

    verification = render_clip(analysis, exp, on_progress=on_render, cancel_event=cancel_event)
    if not args.json:
        sys.stderr.write("\n")

    if args.json:
        print(json.dumps({"analysis": analysis.to_dict(), "verification": verification.to_dict()}))
    else:
        print(f"Saved:   {verification.outputPath}")
        print(f"Engine:  {verification.engineUsed}")
        print(f"Frames:  {verification.replacedCount}/{analysis.info.frameCount} interpolated")
        print(f"Hitches: {verification.hitchesBefore} -> {verification.hitchesAfter}")
        print(f"Jitter:  {verification.jitterBefore:.3f} -> {verification.jitterAfter:.3f}")
        print(f"Time:    {(analysis.analysisMs + verification.renderMs) / 1000:.2f}s")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Fluidflow 2.1.2 Linux Python CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_cap = sub.add_parser("capabilities", help="Probe FFmpeg, encoders, and RIFE availability")
    p_cap.add_argument("--rife-path", default=None)
    p_cap.set_defaults(func=cmd_capabilities)

    p_an = sub.add_parser("analyze", help="Analyze a video clip and output AnalysisData JSON")
    p_an.add_argument("input_path")
    p_an.add_argument("--options-json", default=None)
    p_an.add_argument("--options-file", default=None)
    p_an.add_argument("--overrides-json", default=None)
    p_an.add_argument("--overrides-file", default=None)
    p_an.add_argument("--out", default=None)
    p_an.add_argument("--status-file", default=None)
    p_an.add_argument("--progress-jsonl", action="store_true")
    p_an.set_defaults(func=cmd_analyze)

    p_rec = sub.add_parser("recompute", help="Re-run cadence planner on existing AnalysisData JSON")
    p_rec.add_argument("--analysis", required=True)
    p_rec.add_argument("--options-json", default=None)
    p_rec.add_argument("--options-file", default=None)
    p_rec.add_argument("--overrides-json", default=None)
    p_rec.add_argument("--overrides-file", default=None)
    p_rec.add_argument("--out", default=None)
    p_rec.set_defaults(func=cmd_recompute)

    p_ren = sub.add_parser("render", help="Render retimed video from AnalysisData JSON")
    p_ren.add_argument("--analysis", required=True)
    p_ren.add_argument("--export-json", default=None)
    p_ren.add_argument("--export-file", default=None)
    p_ren.add_argument("--out", default=None)
    p_ren.add_argument("--status-file", default=None)
    p_ren.add_argument("--progress-jsonl", action="store_true")
    p_ren.set_defaults(func=cmd_render)

    p_flow = sub.add_parser("flow", help="Analyze and render a video clip in one command")
    p_flow.add_argument("input_path")
    p_flow.add_argument("--suffix", default="_flow")
    p_flow.add_argument("--output-dir", default=None)
    p_flow.add_argument("--codec", choices=["auto", "h264", "hevc", "prores"], default="auto")
    p_flow.add_argument(
        "--quality", choices=["auto", "high", "balanced", "lossless-like"], default="auto"
    )
    p_flow.add_argument("--engine", choices=["auto", "ffmpeg-mci", "rife"], default="auto")
    p_flow.add_argument("--audio", choices=["passthrough", "aac", "none"], default="passthrough")
    p_flow.add_argument("--no-10bit", action="store_true")
    p_flow.add_argument("--rife-path", default=None)
    p_flow.add_argument("--options-json", default=None)
    p_flow.add_argument("--json", action="store_true")
    p_flow.set_defaults(func=cmd_flow)

    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    try:
        return args.func(args)
    except CancelledError:
        sys.stderr.write("Cancelled\n")
        return 130
    except Exception as exc:
        sys.stderr.write(f"Error: {exc}\n")
        return 1


if __name__ == "__main__":
    sys.exit(main())
