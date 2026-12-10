#!/usr/bin/env python3
"""Background job worker for Fluidflow PHP web frontend."""

from __future__ import annotations

import argparse
import json
import os
import signal
import sys
import threading
import time
from typing import Any

from fluidflow import (
    AnalysisData,
    CancelledError,
    DetectionOptions,
    DetectionOverrides,
    ExportOptions,
    analyze_clip,
    render_clip,
)


def _atomic_write_json(path: str, payload: dict[str, Any]) -> None:
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp = f"{path}.tmp.{os.getpid()}"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(payload, f)
    os.replace(tmp, path)


def _read_json(path: str) -> dict[str, Any]:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def main() -> int:
    parser = argparse.ArgumentParser(description="Fluidflow background job worker")
    parser.add_argument("--job-file", required=True)
    parser.add_argument("--action", choices=["analyze", "render"], required=True)
    parser.add_argument("--export-file", default=None)
    args = parser.parse_args()

    cancel_event = threading.Event()

    def _on_signal(_signum, _frame):
        cancel_event.set()

    signal.signal(signal.SIGTERM, _on_signal)
    signal.signal(signal.SIGINT, _on_signal)

    job_file = os.path.abspath(args.job_file)
    jobs_dir = os.path.dirname(job_file)
    job = _read_json(job_file)
    job_id = str(job["id"])

    status_file = os.path.join(jobs_dir, f"{job_id}.status.json")
    analysis_file = os.path.join(jobs_dir, f"{job_id}.analysis.json")
    verif_file = os.path.join(jobs_dir, f"{job_id}.verification.json")
    data_dir = os.path.dirname(jobs_dir)
    outputs_dir = os.path.join(data_dir, "outputs")
    os.makedirs(outputs_dir, exist_ok=True)

    def update_job(**fields: Any) -> None:
        current = _read_json(job_file)
        current.update(fields)
        current["updatedAt"] = time.time()
        _atomic_write_json(job_file, current)

    def make_cb(stage_default: str):
        def on_progress(progress: float, detail: str) -> None:
            stage = "finalizing" if (stage_default == "rendering" and progress >= 0.96) else stage_default
            _atomic_write_json(
                status_file,
                {
                    "stage": stage,
                    "progress": round(float(progress), 4),
                    "detail": detail,
                    "updatedAt": time.time(),
                },
            )

        return on_progress

    if args.action == "analyze":
        try:
            opts = DetectionOptions.from_dict(job.get("detectionOptions"))
            ovrs = DetectionOverrides.from_dict(job.get("overrides"))
            analysis = analyze_clip(
                str(job["path"]),
                opts,
                ovrs,
                on_progress=make_cb("analyzing"),
                cancel_event=cancel_event,
            )
            _atomic_write_json(analysis_file, analysis.to_dict())
            _atomic_write_json(
                status_file,
                {"stage": "analyzing", "progress": 1.0, "detail": "Ready", "updatedAt": time.time()},
            )
            update_job(
                status="ready",
                progress=1.0,
                progressDetail="Ready",
                pid=None,
                error=None,
            )
            return 0
        except CancelledError:
            update_job(status="cancelled", progress=0.0, progressDetail="Cancelled", pid=None)
            return 130
        except Exception as exc:
            update_job(status="error", progress=0.0, progressDetail="Error", pid=None, error=str(exc))
            return 1

    # action == "render"
    try:
        analysis = AnalysisData.from_dict(_read_json(analysis_file))
        exp_raw = _read_json(args.export_file) if args.export_file and os.path.isfile(args.export_file) else {}
        exp_opts = ExportOptions.from_dict(exp_raw)
        if job.get("source") == "upload" and not (exp_opts.outputDir or "").strip():
            exp_opts.outputDir = outputs_dir

        verification = render_clip(
            analysis,
            exp_opts,
            on_progress=make_cb("rendering"),
            cancel_event=cancel_event,
        )
        _atomic_write_json(verif_file, verification.to_dict())
        _atomic_write_json(
            status_file,
            {"stage": "finalizing", "progress": 1.0, "detail": "Done", "updatedAt": time.time()},
        )
        update_job(
            status="done",
            progress=1.0,
            progressDetail="Done",
            pid=None,
            error=None,
        )
        return 0
    except CancelledError:
        update_job(status="ready", progress=0.0, progressDetail="Cancelled", pid=None)
        return 130
    except Exception as exc:
        update_job(status="error", progress=0.0, progressDetail="Error", pid=None, error=str(exc))
        return 1


if __name__ == "__main__":
    sys.exit(main())
