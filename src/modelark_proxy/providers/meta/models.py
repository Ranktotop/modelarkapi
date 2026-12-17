"""Meta Model API Muse Video 2 catalogue and capabilities.

Facts come from tasks/research/meta.md (primary dev.meta.ai docs + read-only
live verification against https://api.meta.ai/v1 on 2026-12-17).
"""

from __future__ import annotations

from dataclasses import dataclass

from ...capabilities import (
    GroupLimit,
    ModelCapabilities,
    Param,
    ReferenceSlot,
    TaskSpec,
)

RESOLUTIONS = ("720p",)
RATIOS = ("16:9", "9:16", "4:3", "3:4", "1:1", "21:9")
DURATIONS = tuple(range(4, 31))

IMAGE_FORMATS = (
    "image/jpeg",
    "image/png",
    "image/gif",
    "image/webp",
    "image/x-icon",
)
VIDEO_FORMATS = ("video/mp4", "video/quicktime")
AUDIO_FORMATS = (
    "audio/mpeg",
    "audio/wav",
    "audio/ogg",
    "audio/flac",
    "audio/mp4",
)

MAX_IMAGE_BYTES = 50_000_000
MAX_VIDEO_BYTES = 192 * 1024 * 1024
MAX_AUDIO_BYTES = 128 * 1024 * 1024

MAX_IMAGES = 20
MAX_VIDEOS = 5
MAX_AUDIOS = 5
MAX_TOTAL_REFERENCES = MAX_IMAGES + MAX_VIDEOS + MAX_AUDIOS  # 30

VIDEO_TIMING = {
    "min_seconds": 4,
    "max_seconds": 30,
    "total_max_seconds": 30,
}

PROVIDER_OPTIONS = ("safety_identifier", "moderation")


@dataclass(frozen=True)
class MetaModel:
    id: str
    label: str


MODELS: dict[str, MetaModel] = {
    model.id: model
    for model in (
        MetaModel("muse-video-2.0", "Muse Video 2"),
    )
}


def canonical_model(model: str) -> str | None:
    name = model.strip()
    return name if name in MODELS else None


def meta_capabilities(model: str) -> ModelCapabilities:
    canonical = canonical_model(model)
    if canonical is None:
        raise KeyError(f"Unknown Meta model: {model}")

    first_frame = ReferenceSlot(
        "first_frame",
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
        **VIDEO_TIMING,
    )
    all_kinds = ("image", "video", "audio")
    all_formats = IMAGE_FORMATS + VIDEO_FORMATS + AUDIO_FORMATS

    reference_limits = (
        GroupLimit(roles=("reference",), types=("image",), maximum=MAX_IMAGES),
        GroupLimit(roles=("reference",), types=("video",), maximum=MAX_VIDEOS),
        GroupLimit(roles=("reference",), types=("audio",), maximum=MAX_AUDIOS),
    )
    edit_limits = (
        GroupLimit(roles=("reference",), types=("image",), maximum=MAX_IMAGES),
        GroupLimit(
            roles=("base_video", "reference"), types=("video",), maximum=MAX_VIDEOS
        ),
        GroupLimit(roles=("reference",), types=("audio",), maximum=MAX_AUDIOS),
    )

    tasks: dict[str, TaskSpec] = {
        "text_to_video": TaskSpec(),
        "image_to_video": TaskSpec(references=(first_frame,)),
        "reference_to_video": TaskSpec(
            references=(
                ReferenceSlot(
                    "reference",
                    all_kinds,
                    1,
                    MAX_TOTAL_REFERENCES,
                    formats=all_formats,
                    **VIDEO_TIMING,
                ),
            ),
            limits=reference_limits,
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
                    **VIDEO_TIMING,
                ),
            ),
            limits=edit_limits,
        ),
        "extend": TaskSpec(
            references=(
                base_video,
                ReferenceSlot(
                    "reference",
                    all_kinds,
                    0,
                    MAX_TOTAL_REFERENCES,
                    formats=all_formats,
                    **VIDEO_TIMING,
                ),
            ),
            limits=reference_limits,
        ),
    }

    return ModelCapabilities(
        provider="meta",
        family=canonical,
        launch_stage="ga",
        prompt_max_chars=32_000,
        prompt_required=True,
        parameters={
            "seconds": Param(values=DURATIONS, default=10),
            "resolution": Param(values=RESOLUTIONS, default="720p"),
            "aspect_ratio": Param(values=RATIOS, default="16:9"),
        },
        tasks=tasks,
        continuation="video_extension",
        provider_options=PROVIDER_OPTIONS,
    )
