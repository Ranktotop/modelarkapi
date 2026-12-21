"""Aggregator / proxy gateways (fal.ai, extensible for OpenRouter, etc.)."""

from .fal import (
    FAL_IMAGE_MODELS,
    FAL_KLING_VIDEO_MODELS,
    FalClient,
    FalVideoGateway,
    fal_kling_capabilities,
)

__all__ = [
    "FAL_IMAGE_MODELS",
    "FAL_KLING_VIDEO_MODELS",
    "FalClient",
    "FalVideoGateway",
    "fal_kling_capabilities",
]
