"""Built-in Streamable HTTP MCP server (`POST /mcp`) scoped to the caller's vault credentials."""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse, Response

from . import __version__
from .prompt_guides import PromptGuides
from .providers import strip_model_namespace

MCP_PROTOCOL_VERSION = "2025-03-26"

MCP_TOOLS: list[dict[str, Any]] = [
    {
        "name": "list_models",
        "description": (
            "List all AI video and image models available to the authenticated user, "
            "including supported tasks, parameters, and prompt guide slugs."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "provider": {
                    "type": "string",
                    "description": "Optional provider filter (modelark, google, kling, alibaba, meta, openai).",
                },
                "modality": {
                    "type": "string",
                    "enum": ["video", "image"],
                    "description": "Optional output modality filter.",
                },
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "get_prompt_guide",
        "description": (
            "Retrieve the Markdown prompting guide for a model ID or guide slug "
            "(e.g. 'happywan', 'kling-4.5-preview', 'muse-video-2.0', 'veo-3.1-generate-001'). "
            "Always read the guide before writing prompts for an unfamiliar model."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "model_or_guide": {
                    "type": "string",
                    "description": "Model ID or prompt guide slug.",
                },
            },
            "required": ["model_or_guide"],
            "additionalProperties": False,
        },
    },
    {
        "name": "create_video",
        "description": (
            "Start an asynchronous video generation job billed to the authenticated user's "
            "configured provider API key. Returns the job ID and initial status."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "model": {
                    "type": "string",
                    "description": "Target video model ID from list_models.",
                },
                "prompt": {
                    "type": "string",
                    "description": "Scene/motion prompt describing the desired video.",
                },
                "seconds": {
                    "type": "integer",
                    "description": "Clip duration in seconds (or -1 for model auto duration where supported).",
                },
                "resolution": {
                    "type": "string",
                    "description": "Resolution such as 480p, 720p, or 1080p.",
                },
                "aspect_ratio": {
                    "type": "string",
                    "description": "Aspect ratio such as 16:9, 9:16, 1:1, or adaptive.",
                },
                "generate_audio": {
                    "type": "boolean",
                    "description": "Generate synchronized audio where supported.",
                },
                "task": {
                    "type": "string",
                    "description": "Optional explicit task (text_to_video, image_to_video, first_last_frame, reference_to_video, edit, extend).",
                },
                "reference_urls": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional HTTPS image/video/audio reference URLs.",
                },
                "watermark": {
                    "type": "boolean",
                    "description": "Optional watermark toggle.",
                },
                "output_format": {
                    "type": "string",
                    "description": "Optional output container format (e.g. mp4, mov).",
                },
            },
            "required": ["model", "prompt"],
            "additionalProperties": True,
        },
    },
    {
        "name": "get_video_status",
        "description": "Fetch current status, progress, and download metadata for a video job.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "video_id": {
                    "type": "string",
                    "description": "Video job ID returned by create_video.",
                },
            },
            "required": ["video_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "list_videos",
        "description": "List recent video generation jobs visible to the authenticated user.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 100,
                    "default": 20,
                },
                "provider": {"type": "string"},
                "model": {"type": "string"},
                "status": {"type": "string"},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "delete_video",
        "description": "Delete or cancel a video job by ID.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "video_id": {"type": "string"},
            },
            "required": ["video_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "create_image",
        "description": (
            "Generate or edit an image using the authenticated user's configured provider key "
            "(Google Nano Banana, BytePlus Seedream, Meta Muse Image 2, Kling Image, or OpenAI GPT Image 2.6)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "model": {
                    "type": "string",
                    "description": "Image model ID from list_models(modality='image').",
                },
                "prompt": {
                    "type": "string",
                    "description": "Detailed description of the desired image or edit.",
                },
                "aspect_ratio": {
                    "type": "string",
                    "description": "Aspect ratio such as 1:1, 16:9, 9:16, 4:3, 3:4, or auto.",
                },
                "resolution": {
                    "type": "string",
                    "description": "Resolution tier such as 1K, 2K, or 4K.",
                },
                "output_format": {
                    "type": "string",
                    "description": "Output format (png, jpeg, webp, or svg/gif for GPT Image 2.6).",
                },
                "quality": {
                    "type": "string",
                    "description": "Optional quality tier for OpenAI GPT Image 2.6 (low, medium, high, xhigh, max).",
                },
                "background": {
                    "type": "string",
                    "description": "Optional background mode for OpenAI GPT Image 2.6 (auto, opaque, transparent).",
                },
                "n": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 4,
                    "description": "Number of image variants to generate (1-4).",
                },
                "reference_urls": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional reference image URLs or data URIs for editing / multi-reference composition.",
                },
            },
            "required": ["model", "prompt"],
            "additionalProperties": True,
        },
    },
    {
        "name": "list_images",
        "description": "List recent image generation jobs.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 20},
            },
            "additionalProperties": False,
        },
    },
]


def _jsonrpc_result(req_id: Any, result: dict[str, Any]) -> JSONResponse:
    return JSONResponse({"jsonrpc": "2.0", "id": req_id, "result": result})


def _jsonrpc_error(
    req_id: Any, code: int, message: str, *, status_code: int = 200
) -> JSONResponse:
    return JSONResponse(
        {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}},
        status_code=status_code,
    )


def _tool_result(payload: Any, *, is_error: bool = False) -> dict[str, Any]:
    text = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False, indent=2)
    return {
        "content": [{"type": "text", "text": text}],
        "isError": is_error,
    }


class MCPHandler:
    """Executes Streamable HTTP MCP JSON-RPC calls against the proxy's user-scoped handlers."""

    def __init__(
        self,
        *,
        prompt_guides: PromptGuides,
        collect_models: Callable[[Request], Awaitable[list[dict[str, Any]]]],
        create_video: Callable[[Request, dict[str, Any]], Awaitable[Any]],
        get_video: Callable[[Request, str], Awaitable[Any]],
        list_videos: Callable[[Request, dict[str, Any]], Awaitable[Any]],
        delete_video: Callable[[Request, str], Awaitable[Any]],
        create_image: Callable[[Request, dict[str, Any]], Awaitable[Any]] | None = None,
        list_images: Callable[[Request, int], Any] | None = None,
    ) -> None:
        self.prompt_guides = prompt_guides
        self.collect_models = collect_models
        self.create_video = create_video
        self.get_video = get_video
        self.list_videos = list_videos
        self.delete_video = delete_video
        self.create_image = create_image
        self.list_images = list_images

    async def handle_post(self, request: Request) -> Response:
        try:
            body = await request.json()
        except Exception:
            return _jsonrpc_error(None, -32700, "Parse error", status_code=400)
        if not isinstance(body, dict) or body.get("jsonrpc") != "2.0":
            return _jsonrpc_error(None, -32600, "Invalid JSON-RPC 2.0 request", status_code=400)

        method = body.get("method")
        req_id = body.get("id")
        params = body.get("params") if isinstance(body.get("params"), dict) else {}

        # Notifications have no id and expect HTTP 202 Accepted
        if req_id is None and isinstance(method, str) and method.startswith("notifications/"):
            return Response(status_code=202)

        if method == "initialize":
            return _jsonrpc_result(
                req_id,
                {
                    "protocolVersion": MCP_PROTOCOL_VERSION,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {
                        "name": "modelark-ai-studio",
                        "version": __version__,
                    },
                },
            )
        if method == "ping":
            return _jsonrpc_result(req_id, {})
        if method == "tools/list":
            return _jsonrpc_result(req_id, {"tools": MCP_TOOLS})
        if method == "tools/call":
            name = params.get("name")
            arguments = params.get("arguments")
            if not isinstance(name, str):
                return _jsonrpc_error(req_id, -32602, "Tool name is required")
            args = arguments if isinstance(arguments, dict) else {}
            try:
                result = await self._call_tool(request, name, args)
            except Exception as exc:
                return _jsonrpc_result(
                    req_id,
                    _tool_result({"error": str(exc)}, is_error=True),
                )
            return _jsonrpc_result(req_id, result)

        return _jsonrpc_error(req_id, -32601, f"Method '{method}' not found")

    async def _call_tool(
        self, request: Request, name: str, args: dict[str, Any]
    ) -> dict[str, Any]:
        if name == "list_models":
            models = await self.collect_models(request)
            wanted_provider = args.get("provider")
            wanted_modality = args.get("modality")
            compact = []
            for m in models:
                caps = m.get("capabilities") or {}
                prov = caps.get("provider") or m.get("owned_by") or "modelark"
                modalities = caps.get("modalities") or ["video"]
                if wanted_provider and prov != wanted_provider:
                    continue
                if wanted_modality and wanted_modality not in modalities:
                    continue
                compact.append(
                    {
                        "id": m["id"],
                        "name": m.get("name") or m["id"],
                        "provider": prov,
                        "modalities": modalities,
                        "tasks": list((caps.get("tasks") or {}).keys()),
                        "prompt_guide": (m.get("links") or {}).get("prompt_guide"),
                    }
                )
            return _tool_result({"count": len(compact), "models": compact})

        if name == "get_prompt_guide":
            target = str(args.get("model_or_guide") or "").strip()
            if not target:
                return _tool_result({"error": "model_or_guide is required"}, is_error=True)
            guide = self.prompt_guides.get(target) or self.prompt_guides.for_model(
                strip_model_namespace(target)
            )
            if guide is None:
                available = [g.summary()["id"] for g in self.prompt_guides.all()]
                return _tool_result(
                    {"error": f"No prompt guide found for '{target}'", "available_guides": available},
                    is_error=True,
                )
            return _tool_result(guide.markdown())

        if name == "create_video":
            payload = dict(args)
            video = await self.create_video(request, payload)
            dumped = video.model_dump(mode="json") if hasattr(video, "model_dump") else video
            return _tool_result(dumped)

        if name == "get_video_status":
            video_id = str(args.get("video_id") or "").strip()
            if not video_id:
                return _tool_result({"error": "video_id is required"}, is_error=True)
            video = await self.get_video(request, video_id)
            dumped = video.model_dump(mode="json") if hasattr(video, "model_dump") else video
            return _tool_result(dumped)

        if name == "list_videos":
            query = {
                k: str(v)
                for k, v in args.items()
                if k in {"limit", "provider", "model", "status"} and v is not None
            }
            videos = await self.list_videos(request, query)
            dumped = videos.model_dump(mode="json") if hasattr(videos, "model_dump") else videos
            return _tool_result(dumped)

        if name == "delete_video":
            video_id = str(args.get("video_id") or "").strip()
            if not video_id:
                return _tool_result({"error": "video_id is required"}, is_error=True)
            video = await self.delete_video(request, video_id)
            dumped = video.model_dump(mode="json") if hasattr(video, "model_dump") else video
            return _tool_result(dumped)

        if name == "create_image":
            if self.create_image is None:
                return _tool_result({"error": "Image generation is not enabled"}, is_error=True)
            job = await self.create_image(request, dict(args))
            return _tool_result(job)

        if name == "list_images":
            if self.list_images is None:
                return _tool_result({"error": "Image listing is not enabled"}, is_error=True)
            limit = int(args.get("limit") or 20)
            return _tool_result({"data": self.list_images(request, limit)})

        return _tool_result({"error": f"Unknown tool '{name}'"}, is_error=True)
