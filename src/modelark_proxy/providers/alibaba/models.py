"""Alibaba Cloud Model Studio HappyWan catalogue and capabilities.

Facts come from tasks/research/alibaba.md (primary Alibaba Cloud Model Studio
docs + read-only live verification in eu-central-1 on 2026-12-15).
"""

from __future__ import annotations

from dataclasses import dataclass

from ...capabilities import (
    Constraint,
    GroupLimit,
    ModelCapabilities,
    Param,
    ReferenceSlot,
    TaskSpec,
)

RESOLUTIONS = ("480p", "720p", "1080p")
RATIOS = ("adaptive", "21:9", "16:9", "4:3", "1:1", "3:4", "9:16")
DURATIONS = ("auto", *range(2, 46))
OUTPUT_FORMATS = ("mp4", "mov")

IMAGE_FORMATS = (
    "image/jpeg",
    "image/png",
    "image/webp",
    "image/gif",
    "image/bmp",
    "image/tiff",
    "image/heic",
    "image/heif",
)
VIDEO_FORMATS = ("video/mp4", "video/quicktime")
AUDIO_FORMATS = ("audio/mpeg", "audio/wav")

MAX_IMAGE_BYTES = 30 * 1024 * 1024
MAX_VIDEO_BYTES = 200 * 1024 * 1024
MAX_AUDIO_BYTES = 15 * 1024 * 1024

MAX_IMAGES = 50
MAX_VIDEOS = 10
MAX_AUDIOS = 10
MAX_TOTAL_REFERENCES = MAX_IMAGES + MAX_VIDEOS + MAX_AUDIOS  # 70

MEDIA_TIMING = {
    "min_seconds": 2,
    "max_seconds": 45,
    "total_max_seconds": 45,
}


@dataclass(frozen=True)
class AlibabaModel:
    id: str
    label: str


MODELS: dict[str, AlibabaModel] = {
    model.id: model
    for model in (
        AlibabaModel("happywan", "HappyWan"),
        AlibabaModel("happywan-prime", "HappyWan Prime"),
    )
}


def canonical_model(model: str) -> str | None:
    name = model.strip()
    return name if name in MODELS else None


def alibaba_capabilities(model: str) -> ModelCapabilities:
    canonical = canonical_model(model)
    if canonical is None:
        raise KeyError(f"Unknown Alibaba model: {model}")

    first_frame = ReferenceSlot(
        "first_frame",
        ("image",),
        1,
        1,
        max_bytes=MAX_IMAGE_BYTES,
        formats=IMAGE_FORMATS,
    )
    last_frame = ReferenceSlot(
        "last_frame",
        ("image",),
        1,
        1,
        max_bytes=MAX_IMAGE_BYTES,
        formats=IMAGE_FORMATS,
    )
    base_video = ReferenceSlot(
        "base_video",
        ("video",),
        1,
        1,
        max_bytes=MAX_VIDEO_BYTES,
        formats=VIDEO_FORMATS,
        **MEDIA_TIMING,
    )
    all_kinds = ("image", "video", "audio")
    all_formats = IMAGE_FORMATS + VIDEO_FORMATS + AUDIO_FORMATS

    per_kind_limits = (
        GroupLimit(roles=("reference",), types=("image",), maximum=MAX_IMAGES),
        GroupLimit(
            roles=("base_video", "reference"), types=("video",), maximum=MAX_VIDEOS
        ),
        GroupLimit(roles=("reference",), types=("audio",), maximum=MAX_AUDIOS),
    )

    tasks: dict[str, TaskSpec] = {
        "text_to_video": TaskSpec(),
        "image_to_video": TaskSpec(references=(first_frame,), prompt_required=False),
        "first_last_frame": TaskSpec(
            references=(first_frame, last_frame), prompt_required=False
        ),
        "reference_to_video": TaskSpec(
            references=(
                ReferenceSlot(
                    "reference",
                    all_kinds,
                    1,
                    MAX_TOTAL_REFERENCES,
                    formats=all_formats,
                    **MEDIA_TIMING,
                ),
            ),
            limits=per_kind_limits,
            prompt_required=False,
        ),
        "edit": TaskSpec(
            references=(
                base_video,
                ReferenceSlot(
                    "reference",
                    all_kinds,
                    0,
                    MAX_TOTAL_REFERENCES - 1,
                    formats=all_formats,
                    **MEDIA_TIMING,
                ),
            ),
            limits=per_kind_limits,
        ),
        "extend": TaskSpec(references=(base_video,), prompt_required=False),
    }

    constraints = (
        Constraint(
            when={"task": ("edit",)},
            then={"aspect_ratio": ("adaptive",), "seconds": ("auto",)},
            message="Editing keeps the aspect ratio and duration of the input video",
        ),
        Constraint(
            when={"task": ("extend",)},
            then={"aspect_ratio": ("adaptive",)},
            message="Extending keeps the aspect ratio of the input video",
        ),
    )

    return ModelCapabilities(
        provider="alibaba",
        family=canonical,
        launch_stage="ga",
        prompt_max_chars=25_000,
        parameters={
            "seconds": Param(values=DURATIONS, default="auto"),
            "resolution": Param(values=RESOLUTIONS, default="720p"),
            "aspect_ratio": Param(values=RATIOS, default="adaptive"),
            "generate_audio": Param(default=True),
            "watermark": Param(default=False),
            "output_format": Param(values=OUTPUT_FORMATS, default="mp4"),
        },
        tasks=tasks,
        constraints=constraints,
        continuation="video_extension",
        features={
            "watermark": True,
        },
    )
