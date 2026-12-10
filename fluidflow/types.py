"""Data models and constants matching Fluidflow 2.1.2's TypeScript schema."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Literal, Optional


class CancelledError(Exception):
    """Raised when an analysis or render operation is cancelled."""


def js_round(x: float) -> int:
    """Match JavaScript Math.round(x) (round half toward +infinity for non-negative)."""
    return int(math.floor(x + 0.5))


EnginePreference = Literal["auto", "videotoolbox", "ffmpeg-mci", "rife"]
VideoCodecChoice = Literal["auto", "h264", "hevc", "prores"]
BitrateQualityMode = Literal["auto", "high", "balanced", "lossless-like"]
AudioMode = Literal["passthrough", "aac", "none"]


@dataclass
class DetectionOptions:
    exactDupThreshold: float = 0.5
    cutThreshold: float = 50.0
    colorCutThreshold: float = 0.25
    colorCutJump: float = 2.5
    residualCutThreshold: float = 20.0
    residualCutJump: float = 4.0
    taktWindow: int = 8
    taktCleanThreshold: float = 0.25
    snapThreshold: float = 0.25
    freezeLength: int = 3
    protectFreezes: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "exactDupThreshold": float(self.exactDupThreshold),
            "cutThreshold": float(self.cutThreshold),
            "colorCutThreshold": float(self.colorCutThreshold),
            "colorCutJump": float(self.colorCutJump),
            "residualCutThreshold": float(self.residualCutThreshold),
            "residualCutJump": float(self.residualCutJump),
            "taktWindow": int(self.taktWindow),
            "taktCleanThreshold": float(self.taktCleanThreshold),
            "snapThreshold": float(self.snapThreshold),
            "freezeLength": int(self.freezeLength),
            "protectFreezes": bool(self.protectFreezes),
        }

    @classmethod
    def from_dict(cls, data: Optional[dict[str, Any]]) -> DetectionOptions:
        if not data:
            return cls()
        d = cls()
        return cls(
            exactDupThreshold=float(data.get("exactDupThreshold", d.exactDupThreshold)),
            cutThreshold=float(data.get("cutThreshold", d.cutThreshold)),
            colorCutThreshold=float(data.get("colorCutThreshold", d.colorCutThreshold)),
            colorCutJump=float(data.get("colorCutJump", d.colorCutJump)),
            residualCutThreshold=float(data.get("residualCutThreshold", d.residualCutThreshold)),
            residualCutJump=float(data.get("residualCutJump", d.residualCutJump)),
            taktWindow=int(data.get("taktWindow", d.taktWindow)),
            taktCleanThreshold=float(data.get("taktCleanThreshold", d.taktCleanThreshold)),
            snapThreshold=float(data.get("snapThreshold", d.snapThreshold)),
            freezeLength=int(data.get("freezeLength", d.freezeLength)),
            protectFreezes=bool(data.get("protectFreezes", d.protectFreezes)),
        )


DEFAULT_DETECTION_OPTIONS = DetectionOptions()


@dataclass
class DetectionOverrides:
    disabledShotIds: list[int] = field(default_factory=list)
    disabledFrameIndices: list[int] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "disabledShotIds": [int(x) for x in self.disabledShotIds],
            "disabledFrameIndices": [int(x) for x in self.disabledFrameIndices],
        }

    @classmethod
    def from_dict(cls, data: Optional[dict[str, Any]]) -> DetectionOverrides:
        if not data:
            return cls()
        return cls(
            disabledShotIds=[int(x) for x in data.get("disabledShotIds", [])],
            disabledFrameIndices=[int(x) for x in data.get("disabledFrameIndices", [])],
        )


EMPTY_OVERRIDES = DetectionOverrides()


@dataclass
class ExportOptions:
    engine: EnginePreference = "auto"
    codec: VideoCodecChoice = "auto"
    quality: BitrateQualityMode = "auto"
    preserve10Bit: bool = True
    audioMode: AudioMode = "passthrough"
    suffix: str = "_flow"
    outputDir: Optional[str] = None
    rifePath: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "engine": self.engine,
            "codec": self.codec,
            "quality": self.quality,
            "preserve10Bit": bool(self.preserve10Bit),
            "audioMode": self.audioMode,
            "suffix": self.suffix,
            "outputDir": self.outputDir,
            "rifePath": self.rifePath,
        }

    @classmethod
    def from_dict(cls, data: Optional[dict[str, Any]]) -> ExportOptions:
        if not data:
            return cls()
        d = cls()
        return cls(
            engine=data.get("engine", d.engine),
            codec=data.get("codec", d.codec),
            quality=data.get("quality", d.quality),
            preserve10Bit=bool(data.get("preserve10Bit", d.preserve10Bit)),
            audioMode=data.get("audioMode", d.audioMode),
            suffix=str(data.get("suffix", d.suffix) if data.get("suffix") is not None else d.suffix),
            outputDir=data.get("outputDir", d.outputDir),
            rifePath=data.get("rifePath", d.rifePath),
        )


DEFAULT_EXPORT_OPTIONS = ExportOptions()


@dataclass
class ColorMetadata:
    colorPrimaries: Optional[str]
    colorTransfer: Optional[str]
    colorSpace: Optional[str]
    colorRange: Optional[str]
    pixFmt: str
    bitDepth: int
    isHDR: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "colorPrimaries": self.colorPrimaries,
            "colorTransfer": self.colorTransfer,
            "colorSpace": self.colorSpace,
            "colorRange": self.colorRange,
            "pixFmt": self.pixFmt,
            "bitDepth": int(self.bitDepth),
            "isHDR": bool(self.isHDR),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ColorMetadata:
        return cls(
            colorPrimaries=data.get("colorPrimaries"),
            colorTransfer=data.get("colorTransfer"),
            colorSpace=data.get("colorSpace"),
            colorRange=data.get("colorRange"),
            pixFmt=str(data.get("pixFmt", "yuv420p")),
            bitDepth=int(data.get("bitDepth", 8)),
            isHDR=bool(data.get("isHDR", False)),
        )


@dataclass
class ClipInfo:
    path: str
    fileName: str
    frameCount: int
    fps: float
    fpsNum: int
    fpsDen: int
    duration: float
    width: int
    height: int
    codecName: str
    bitRate: int
    hasAudio: bool
    audioCodec: Optional[str]
    rotation: int
    color: ColorMetadata

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "fileName": self.fileName,
            "frameCount": int(self.frameCount),
            "fps": float(self.fps),
            "fpsNum": int(self.fpsNum),
            "fpsDen": int(self.fpsDen),
            "duration": float(self.duration),
            "width": int(self.width),
            "height": int(self.height),
            "codecName": self.codecName,
            "bitRate": int(self.bitRate),
            "hasAudio": bool(self.hasAudio),
            "audioCodec": self.audioCodec,
            "rotation": int(self.rotation),
            "color": self.color.to_dict(),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ClipInfo:
        return cls(
            path=str(data["path"]),
            fileName=str(data["fileName"]),
            frameCount=int(data["frameCount"]),
            fps=float(data["fps"]),
            fpsNum=int(data["fpsNum"]),
            fpsDen=int(data["fpsDen"]),
            duration=float(data["duration"]),
            width=int(data["width"]),
            height=int(data["height"]),
            codecName=str(data["codecName"]),
            bitRate=int(data["bitRate"]),
            hasAudio=bool(data["hasAudio"]),
            audioCodec=data.get("audioCodec"),
            rotation=int(data.get("rotation", 0)),
            color=ColorMetadata.from_dict(data["color"]),
        )


@dataclass
class FramePlanEntry:
    outIndex: int
    shotId: int
    kind: Literal["copy", "mix"]
    srcIndex: Optional[int] = None
    a: Optional[int] = None
    b: Optional[int] = None
    phase: Optional[float] = None
    enabled: Optional[bool] = None

    def to_dict(self) -> dict[str, Any]:
        if self.kind == "copy":
            return {
                "outIndex": int(self.outIndex),
                "shotId": int(self.shotId),
                "kind": "copy",
                "srcIndex": int(self.srcIndex if self.srcIndex is not None else self.outIndex),
            }
        return {
            "outIndex": int(self.outIndex),
            "shotId": int(self.shotId),
            "kind": "mix",
            "a": int(self.a or 0),
            "b": int(self.b or 0),
            "phase": float(self.phase or 0.5),
            "enabled": bool(True if self.enabled is None else self.enabled),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> FramePlanEntry:
        kind = data["kind"]
        if kind == "copy":
            return cls(
                outIndex=int(data["outIndex"]),
                shotId=int(data["shotId"]),
                kind="copy",
                srcIndex=int(data["srcIndex"]),
            )
        return cls(
            outIndex=int(data["outIndex"]),
            shotId=int(data["shotId"]),
            kind="mix",
            a=int(data["a"]),
            b=int(data["b"]),
            phase=float(data["phase"]),
            enabled=bool(data.get("enabled", True)),
        )


@dataclass
class MixMarker:
    outIndex: int
    shotId: int
    a: int
    b: int
    phase: float
    enabled: bool
    stepBefore: float
    diffAtFrame: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "outIndex": int(self.outIndex),
            "shotId": int(self.shotId),
            "a": int(self.a),
            "b": int(self.b),
            "phase": float(self.phase),
            "enabled": bool(self.enabled),
            "stepBefore": float(self.stepBefore),
            "diffAtFrame": float(self.diffAtFrame),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> MixMarker:
        return cls(
            outIndex=int(data["outIndex"]),
            shotId=int(data["shotId"]),
            a=int(data["a"]),
            b=int(data["b"]),
            phase=float(data["phase"]),
            enabled=bool(data["enabled"]),
            stepBefore=float(data["stepBefore"]),
            diffAtFrame=float(data["diffAtFrame"]),
        )


@dataclass
class ShotInfo:
    id: int
    start: int
    end: int
    isFreeze: bool
    enabled: bool
    taktProfile: Optional[list[float]]
    jitter: float
    hitchCount: int
    mixCount: int
    medianStep: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": int(self.id),
            "start": int(self.start),
            "end": int(self.end),
            "isFreeze": bool(self.isFreeze),
            "enabled": bool(self.enabled),
            "taktProfile": [float(x) for x in self.taktProfile] if self.taktProfile is not None else None,
            "jitter": float(self.jitter),
            "hitchCount": int(self.hitchCount),
            "mixCount": int(self.mixCount),
            "medianStep": float(self.medianStep),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ShotInfo:
        tp = data.get("taktProfile")
        return cls(
            id=int(data["id"]),
            start=int(data["start"]),
            end=int(data["end"]),
            isFreeze=bool(data["isFreeze"]),
            enabled=bool(data["enabled"]),
            taktProfile=[float(x) for x in tp] if tp is not None else None,
            jitter=float(data["jitter"]),
            hitchCount=int(data["hitchCount"]),
            mixCount=int(data["mixCount"]),
            medianStep=float(data["medianStep"]),
        )


@dataclass
class AnalysisData:
    info: ClipInfo
    diffs: list[float]
    steps: list[float]
    colorDiffs: list[float]
    residuals: list[float]
    cuts: list[int]
    hitchFrames: list[int]
    totalHitches: int
    boundaries: list[int]
    shots: list[ShotInfo]
    plan: list[FramePlanEntry]
    markers: list[MixMarker]
    targets: list[int]
    options: DetectionOptions
    overrides: DetectionOverrides
    analysisMs: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "info": self.info.to_dict(),
            "diffs": [float(x) for x in self.diffs],
            "steps": [float(x) for x in self.steps],
            "colorDiffs": [float(x) for x in self.colorDiffs],
            "residuals": [float(x) for x in self.residuals],
            "cuts": [int(x) for x in self.cuts],
            "hitchFrames": [int(x) for x in self.hitchFrames],
            "totalHitches": int(self.totalHitches),
            "boundaries": [int(x) for x in self.boundaries],
            "shots": [s.to_dict() for s in self.shots],
            "plan": [p.to_dict() for p in self.plan],
            "markers": [m.to_dict() for m in self.markers],
            "targets": [int(x) for x in self.targets],
            "options": self.options.to_dict(),
            "overrides": self.overrides.to_dict(),
            "analysisMs": int(self.analysisMs),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AnalysisData:
        return cls(
            info=ClipInfo.from_dict(data["info"]),
            diffs=[float(x) for x in data["diffs"]],
            steps=[float(x) for x in data["steps"]],
            colorDiffs=[float(x) for x in data["colorDiffs"]],
            residuals=[float(x) for x in data["residuals"]],
            cuts=[int(x) for x in data["cuts"]],
            hitchFrames=[int(x) for x in data["hitchFrames"]],
            totalHitches=int(data["totalHitches"]),
            boundaries=[int(x) for x in data["boundaries"]],
            shots=[ShotInfo.from_dict(s) for s in data["shots"]],
            plan=[FramePlanEntry.from_dict(p) for p in data["plan"]],
            markers=[MixMarker.from_dict(m) for m in data["markers"]],
            targets=[int(x) for x in data["targets"]],
            options=DetectionOptions.from_dict(data.get("options")),
            overrides=DetectionOverrides.from_dict(data.get("overrides")),
            analysisMs=int(data.get("analysisMs", 0)),
        )


@dataclass
class ShotVerification:
    shotId: int
    afterTaktProfile: Optional[list[float]]
    afterJitter: float
    afterHitches: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "shotId": int(self.shotId),
            "afterTaktProfile": (
                [float(x) for x in self.afterTaktProfile] if self.afterTaktProfile is not None else None
            ),
            "afterJitter": float(self.afterJitter),
            "afterHitches": int(self.afterHitches),
        }


@dataclass
class PostRenderVerification:
    outputPath: str
    afterSteps: list[float]
    hitchesBefore: int
    hitchesAfter: int
    jitterBefore: float
    jitterAfter: float
    shotStats: list[ShotVerification]
    replacedCount: int
    engineUsed: str
    renderMs: int
    outputSizeBytes: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "outputPath": self.outputPath,
            "afterSteps": [float(x) for x in self.afterSteps],
            "hitchesBefore": int(self.hitchesBefore),
            "hitchesAfter": int(self.hitchesAfter),
            "jitterBefore": float(self.jitterBefore),
            "jitterAfter": float(self.jitterAfter),
            "shotStats": [s.to_dict() for s in self.shotStats],
            "replacedCount": int(self.replacedCount),
            "engineUsed": self.engineUsed,
            "renderMs": int(self.renderMs),
            "outputSizeBytes": int(self.outputSizeBytes),
        }


@dataclass
class EngineCapabilities:
    platform: str
    arch: str
    ffmpegPath: Optional[str]
    ffprobePath: Optional[str]
    ffmpegVersion: Optional[str]
    hasVideoToolboxHelper: bool
    videoToolboxSupported: bool
    rifePath: Optional[str]
    hwEncoders: dict[str, list[str]]

    def to_dict(self) -> dict[str, Any]:
        return {
            "platform": self.platform,
            "arch": self.arch,
            "ffmpegPath": self.ffmpegPath,
            "ffprobePath": self.ffprobePath,
            "ffmpegVersion": self.ffmpegVersion,
            "hasVideoToolboxHelper": bool(self.hasVideoToolboxHelper),
            "videoToolboxSupported": bool(self.videoToolboxSupported),
            "rifePath": self.rifePath,
            "hwEncoders": {
                "h264": list(self.hwEncoders.get("h264", [])),
                "hevc": list(self.hwEncoders.get("hevc", [])),
            },
        }
