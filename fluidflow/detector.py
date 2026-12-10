"""4-beat Takt cadence detector, 3-signal cut detector, and retiming planner.

Exact 1:1 port of Fluidflow 2.1.2's electron/engine/detector.ts.
"""

from __future__ import annotations

import math
from typing import Optional, Sequence

from .types import (
    AnalysisData,
    ClipInfo,
    DetectionOptions,
    DetectionOverrides,
    FramePlanEntry,
    MixMarker,
    ShotInfo,
    ShotVerification,
)


def median(values: Sequence[float]) -> float:
    n = len(values)
    if n == 0:
        return 0.0
    s = sorted(values)
    mid = n >> 1
    return float(s[mid]) if (n % 2 == 1) else (float(s[mid - 1]) + float(s[mid])) * 0.5


def percentile(values: Sequence[float], p: float) -> float:
    n = len(values)
    if n == 0:
        return 0.0
    s = sorted(values)
    idx = min(n - 1, max(0, int(math.floor((n - 1) * p))))
    return float(s[idx])


def base_tempo(x: Sequence[float]) -> list[float]:
    """Centered 4-step moving average with reflected boundaries."""
    n = len(x)
    if n == 0:
        return []
    if n == 1:
        return [float(x[0]) + 1e-3]

    def at_reflected(i: int) -> float:
        idx = i
        while idx < 0 or idx >= n:
            if idx < 0:
                idx = -idx
            if idx >= n:
                idx = 2 * n - 2 - idx
        return float(x[idx])

    out = [0.0] * n
    for i in range(n):
        avg_a = (at_reflected(i - 2) + at_reflected(i - 1) + at_reflected(i) + at_reflected(i + 1)) * 0.25
        avg_b = (at_reflected(i - 1) + at_reflected(i) + at_reflected(i + 1) + at_reflected(i + 2)) * 0.25
        out[i] = 0.5 * (avg_a + avg_b) + 1e-3
    return out


def detect_cuts(
    diffs: Sequence[float],
    color_diffs: Sequence[float],
    residuals: Sequence[float],
    options: DetectionOptions,
) -> list[int]:
    """3-signal relative scene cut detection."""
    n = len(diffs)
    cuts: list[int] = []
    if n < 3:
        return cuts

    def neighbor_median(arr: Sequence[float], i: int) -> float:
        vals: list[float] = []
        lo = max(1, i - 4)
        hi = min(n - 1, i + 4)
        for j in range(lo, hi + 1):
            if j != i and diffs[j] >= options.exactDupThreshold:
                vals.append(float(arr[j]) if j < len(arr) else 0.0)
        return median(vals) if vals else 0.0

    for i in range(1, n):
        if diffs[i] < options.exactDupThreshold:
            continue

        c = float(color_diffs[i]) if i < len(color_diffs) else 0.0
        r = float(residuals[i]) if i < len(residuals) else 0.0

        is_hard_diff = diffs[i] > options.cutThreshold
        is_color_cut = (
            c > options.colorCutThreshold
            and c > options.colorCutJump * (neighbor_median(color_diffs, i) + 0.02)
        )
        is_residual_cut = (
            r > options.residualCutThreshold
            and r > options.residualCutJump * (neighbor_median(residuals, i) + 1.0)
        )

        if is_hard_diff or is_color_cut or is_residual_cut:
            cuts.append(i)

    return cuts


def detect_freeze_segments(
    diffs: Sequence[float],
    options: DetectionOptions,
) -> tuple[list[int], list[tuple[int, int]]]:
    """Isolate intentional freeze frames (>= freezeLength consecutive identical frames)."""
    if not options.protectFreezes:
        return [], []
    boundaries: list[int] = []
    freeze_ranges: list[tuple[int, int]] = []
    n = len(diffs)
    min_transitions = max(2, options.freezeLength - 1)

    i = 1
    while i < n:
        if diffs[i] < options.exactDupThreshold:
            j = i
            while j < n and diffs[j] < options.exactDupThreshold:
                j += 1
            if j - i >= min_transitions:
                boundaries.extend((i - 1, j))
                freeze_ranges.append((i - 1, j))
            i = j
        else:
            i += 1
    return boundaries, freeze_ranges


def find_hitches_in_shot(steps: Sequence[float], s: int, e: int) -> list[int]:
    """Count hitches inside shot [s..e) with outlier capping."""
    length = e - (s + 1)
    if length < 8:
        return []

    raw = [float(steps[k]) for k in range(s + 1, e)]
    non_tiny = [v for v in raw if v > 0.05]
    med = median(non_tiny) if non_tiny else median(raw)
    cap = max(1.0, med * 3.0)
    capped = [min(v, cap) for v in raw]
    g = base_tempo(capped)

    hitches: list[int] = []
    for k in range(length):
        if g[k] > 0.3 and raw[k] < 0.2 * g[k]:
            hitches.append(s + 1 + k)
    return hitches


def compute_jitter(steps: Sequence[float], s: int, e: int) -> float:
    """Measure motion unevenness inside shot [s..e). 0 = perfectly uniform motion."""
    length = e - (s + 1)
    if length < 8:
        return 0.0
    x = [float(steps[k]) for k in range(s + 1, e)]
    mean_x = sum(x) / length
    if mean_x < 0.05:
        return 0.0
    g = base_tempo(x)
    sum_dev = 0.0
    for k in range(length):
        sum_dev += abs(x[k] / g[k] - 1.0)
    return sum_dev / length


def measure_shot_takt(
    steps: Sequence[float],
    s: int,
    e: int,
    options: DetectionOptions,
) -> tuple[list[float], Optional[list[float]], float, list[int], float]:
    """Measure local 4-beat cadence per step inside shot [s..e)."""
    length = e - (s + 1)
    if length <= 0:
        return [], None, 0.0, [], 0.0

    x = [float(steps[k]) for k in range(s + 1, e)]
    med_step = median(x)
    hitches = find_hitches_in_shot(steps, s, e)
    jitter = compute_jitter(steps, s, e)

    if length < 8 or med_step < 0.05:
        return [1.0] * length, None, med_step, hitches, jitter

    g = base_tempo(x)
    rel = [x[k] / g[k] for k in range(length)]
    durations = [1.0] * length
    measured_profiles: list[list[float]] = []
    win = max(4, int(options.taktWindow))

    for j in range(length):
        lo = max(0, j - win)
        hi = min(length - 1, j + win)
        buckets: list[list[float]] = [[], [], [], []]

        for k in range(lo, hi + 1):
            frame_idx = s + 1 + k
            buckets[frame_idx & 3].append(rel[k])

        prof = [
            median(buckets[0]) if buckets[0] else 1.0,
            median(buckets[1]) if buckets[1] else 1.0,
            median(buckets[2]) if buckets[2] else 1.0,
            median(buckets[3]) if buckets[3] else 1.0,
        ]
        mean_p = (prof[0] + prof[1] + prof[2] + prof[3]) * 0.25
        if mean_p > 1e-6:
            prof = [p / mean_p for p in prof]
        else:
            prof = [1.0, 1.0, 1.0, 1.0]

        measured_profiles.append(prof)
        max_dev = max(abs(prof[0] - 1.0), abs(prof[1] - 1.0), abs(prof[2] - 1.0), abs(prof[3] - 1.0))
        if max_dev >= options.taktCleanThreshold:
            frame_idx = s + 1 + j
            durations[j] = prof[frame_idx & 3]

    shot_profile = [
        median([p[0] for p in measured_profiles]),
        median([p[1] for p in measured_profiles]),
        median([p[2] for p in measured_profiles]),
        median([p[3] for p in measured_profiles]),
    ]
    shot_mean = (shot_profile[0] + shot_profile[1] + shot_profile[2] + shot_profile[3]) * 0.25
    if shot_mean > 1e-6:
        shot_profile = [p / shot_mean for p in shot_profile]

    shot_max_dev = max(
        abs(shot_profile[0] - 1.0),
        abs(shot_profile[1] - 1.0),
        abs(shot_profile[2] - 1.0),
        abs(shot_profile[3] - 1.0),
    )
    if shot_max_dev < options.taktCleanThreshold * 0.72 and len(hitches) == 0:
        return [1.0] * length, shot_profile, med_step, hitches, jitter

    return durations, shot_profile, med_step, hitches, jitter


def run_detection(
    info: ClipInfo,
    diffs: Sequence[float],
    steps: Sequence[float],
    color_diffs: Sequence[float],
    residuals: Sequence[float],
    options: DetectionOptions,
    overrides: DetectionOverrides,
    analysis_ms: int = 0,
) -> AnalysisData:
    """Full Takt-Retiming Planner."""
    n = len(diffs)
    cuts = detect_cuts(diffs, color_diffs, residuals, options)
    freeze_bounds, freeze_ranges = detect_freeze_segments(diffs, options)

    boundary_set = {0, n, *cuts, *freeze_bounds}
    boundaries = sorted(b for b in boundary_set if 0 <= b <= n)

    def is_range_freeze(s: int, e: int) -> bool:
        return any(s >= fs and e <= fe for fs, fe in freeze_ranges)

    disabled_shots = set(overrides.disabledShotIds)
    disabled_frames = set(overrides.disabledFrameIndices)

    shots: list[ShotInfo] = []
    plan: list[Optional[FramePlanEntry]] = [None] * n
    markers: list[MixMarker] = []
    hitch_frames: list[int] = []

    for shot_id in range(len(boundaries) - 1):
        s = boundaries[shot_id]
        e = boundaries[shot_id + 1]
        if e <= s:
            continue

        freeze = is_range_freeze(s, e)
        shot_enabled = (shot_id not in disabled_shots) and (not freeze)

        if freeze:
            durations = [1.0] * max(0, e - s - 1)
            profile: Optional[list[float]] = None
            median_step = 0.0
            hitches: list[int] = []
            jitter = 0.0
        else:
            durations, profile, median_step, hitches, jitter = measure_shot_takt(steps, s, e, options)
            hitch_frames.extend(hitches)

        shot_len = e - s
        source_time = [0.0] * shot_len
        for k in range(1, shot_len):
            d_val = durations[k - 1] if (k - 1) < len(durations) else 1.0
            source_time[k] = source_time[k - 1] + d_val

        offsets = [k - source_time[k] for k in range(shot_len)]
        align_shift = median(offsets)
        for k in range(shot_len):
            source_time[k] += align_shift

        active_mix_count = 0

        for j in range(s, e):
            if not shot_enabled:
                plan[j] = FramePlanEntry(outIndex=j, shotId=shot_id, kind="copy", srcIndex=j)
                continue

            t = float(j - s)
            if t <= source_time[0]:
                plan[j] = FramePlanEntry(outIndex=j, shotId=shot_id, kind="copy", srcIndex=s)
                continue
            if t >= source_time[shot_len - 1]:
                plan[j] = FramePlanEntry(outIndex=j, shotId=shot_id, kind="copy", srcIndex=e - 1)
                continue

            best_k = 0
            best_dist = math.inf
            for k in range(shot_len):
                d = abs(source_time[k] - t)
                if d < best_dist:
                    best_dist = d
                    best_k = k

            if best_dist < options.snapThreshold:
                plan[j] = FramePlanEntry(outIndex=j, shotId=shot_id, kind="copy", srcIndex=s + best_k)
                continue

            a = 0
            for k in range(shot_len):
                if source_time[k] <= t:
                    a = k
            b = shot_len - 1
            for k in range(shot_len):
                if source_time[k] > t:
                    b = k
                    break

            span = source_time[b] - source_time[a]
            if span <= 1e-6 or a == b:
                plan[j] = FramePlanEntry(outIndex=j, shotId=shot_id, kind="copy", srcIndex=s + a)
                continue

            raw_phase = (t - source_time[a]) / span
            phase = min(0.98, max(0.02, raw_phase))
            frame_enabled = j not in disabled_frames

            markers.append(
                MixMarker(
                    outIndex=j,
                    shotId=shot_id,
                    a=s + a,
                    b=s + b,
                    phase=phase,
                    enabled=frame_enabled,
                    stepBefore=float(steps[j]) if j < len(steps) else 0.0,
                    diffAtFrame=float(diffs[j]) if j < len(diffs) else 0.0,
                )
            )

            if frame_enabled:
                plan[j] = FramePlanEntry(
                    outIndex=j,
                    shotId=shot_id,
                    kind="mix",
                    a=s + a,
                    b=s + b,
                    phase=phase,
                    enabled=True,
                )
                active_mix_count += 1
            else:
                plan[j] = FramePlanEntry(outIndex=j, shotId=shot_id, kind="copy", srcIndex=j)

        shots.append(
            ShotInfo(
                id=shot_id,
                start=s,
                end=e,
                isFreeze=freeze,
                enabled=shot_enabled,
                taktProfile=profile,
                jitter=jitter,
                hitchCount=len(hitches),
                mixCount=active_mix_count,
                medianStep=median_step,
            )
        )

    final_plan: list[FramePlanEntry] = []
    for j in range(n):
        entry = plan[j]
        if entry is None:
            entry = FramePlanEntry(outIndex=j, shotId=0, kind="copy", srcIndex=j)
        final_plan.append(entry)

    targets = [p.outIndex for p in final_plan if p.kind == "mix" and p.enabled]

    info_copy = ClipInfo.from_dict(info.to_dict())
    info_copy.frameCount = n

    return AnalysisData(
        info=info_copy,
        diffs=[float(x) for x in diffs],
        steps=[float(x) for x in steps],
        colorDiffs=[float(x) for x in color_diffs],
        residuals=[float(x) for x in residuals],
        cuts=cuts,
        hitchFrames=hitch_frames,
        totalHitches=len(hitch_frames),
        boundaries=boundaries,
        shots=shots,
        plan=final_plan,
        markers=markers,
        targets=targets,
        options=options,
        overrides=overrides,
        analysisMs=int(analysis_ms),
    )


def evaluate_verification(
    analysis: AnalysisData,
    after_steps: Sequence[float],
) -> tuple[int, float, float, list[ShotVerification]]:
    """Evaluate post-render steps against the exact same shot boundaries."""
    hitches_after = 0
    j_before_sum = 0.0
    j_after_sum = 0.0
    j_count = 0
    shot_stats: list[ShotVerification] = []

    for shot in analysis.shots:
        if shot.isFreeze or (shot.end - shot.start) < 9:
            shot_stats.append(
                ShotVerification(
                    shotId=shot.id,
                    afterTaktProfile=None,
                    afterJitter=0.0,
                    afterHitches=0,
                )
            )
            continue

        e = min(shot.end, len(after_steps))
        _, after_profile, _, after_hitches_list, after_jitter = measure_shot_takt(
            after_steps, shot.start, e, analysis.options
        )
        hitches_after += len(after_hitches_list)

        if shot.medianStep >= 0.05:
            j_before_sum += shot.jitter
            j_after_sum += after_jitter
            j_count += 1

        shot_stats.append(
            ShotVerification(
                shotId=shot.id,
                afterTaktProfile=after_profile,
                afterJitter=after_jitter,
                afterHitches=len(after_hitches_list),
            )
        )

    jitter_before = (j_before_sum / j_count) if j_count > 0 else 0.0
    jitter_after = (j_after_sum / j_count) if j_count > 0 else 0.0
    return hitches_after, jitter_before, jitter_after, shot_stats
