"""LLM-powered prompt optimization grounded in each model's Prompting Guide.

Reuses the authenticated user's existing OpenAI API key (default: latest Luna
model `gpt-6-luna`) or automatically falls back to their existing Google Gemini
API key (default: latest lightweight Gemini 4 model `gemini-4-hydrogen`).
"""

from __future__ import annotations

import json
import re
from typing import Any

import httpx

from .config import Settings
from .errors import ApiError, upstream_error
from .prompt_guides import PromptGuides
from .providers import strip_model_namespace

_MAX_GUIDE_CHARS = 24_000


def optimizer_status(settings: Settings) -> dict[str, Any]:
    if settings.openai_api_key.strip():
        return {
            "available": True,
            "provider": "openai",
            "model": settings.prompt_optimizer_openai_model,
        }
    if settings.gemini_api_key.strip():
        return {
            "available": True,
            "provider": "google",
            "model": settings.prompt_optimizer_google_model,
        }
    return {
        "available": False,
        "provider": None,
        "model": None,
    }


def _extract_json_object(raw_text: str) -> dict[str, Any]:
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", cleaned, re.DOTALL)
        if match:
            try:
                parsed = json.loads(match.group(0))
                if isinstance(parsed, dict):
                    return parsed
            except json.JSONDecodeError:
                pass
    return {"optimized_prompt": cleaned, "summary": ""}


def _build_messages(
    *,
    prompt: str,
    model: str,
    modality: str,
    task: str,
    target_language: str,
    guide_title: str | None,
    guide_markdown: str | None,
    context: dict[str, Any],
) -> tuple[str, str]:
    lang_instruction = (
        "Write the optimized prompt in natural, idiomatic English (preserve exact quoted on-screen text or spoken dialogue in its original language if the user explicitly requested specific wording)."
        if target_language == "en"
        else "Keep the exact same language as the user's input prompt (e.g. German input -> German optimized prompt; English input -> English optimized prompt)."
    )

    system_prompt = (
        "You are an expert prompt engineer for AI video and image generation models.\n"
        "Your job is to refine the user's draft prompt so it follows the target model's official Prompting Guide.\n\n"
        "STRICT RULES:\n"
        "1. Preserve the user's core intent, subject, action, mood, and specific details 100%. Do NOT invent unrelated plot twists, new characters, or contradictions.\n"
        "2. Restructure and clarify the prompt using the target model's recommended anatomy (subject, motion/composition, camera/lens, lighting, atmosphere, audio/continuity where relevant).\n"
        "3. If references are attached, use the exact reference-addressing syntax recommended in the target model's guide (e.g. Image 1 / Video 1 for HappyWan, @Image1 for Muse Image 2, <<<image_1>>> for Kling Omni).\n"
        f"4. {lang_instruction}\n"
        "5. Output ONLY a valid JSON object with exactly two string keys:\n"
        '   - "optimized_prompt": the final ready-to-use prompt text (no preamble, no markdown headings, no explanations).\n'
        '   - "summary": a single concise German sentence (max 110 chars) describing what was improved (e.g. "Kameraführung, Lichtstimmung und klare Szenenstruktur für HappyWan ergänzt.").\n'
    )

    guide_section = ""
    if guide_markdown:
        trimmed = guide_markdown[:_MAX_GUIDE_CHARS]
        guide_section = (
            f"\n\n--- TARGET MODEL PROMPTING GUIDE ({guide_title or model}) ---\n"
            f"{trimmed}\n"
            "--- END OF GUIDE ---\n"
        )

    context_lines = [
        f"Target model: {model}",
        f"Modality: {modality}",
        f"Task / workflow: {task}",
    ]
    if context.get("aspect_ratio"):
        context_lines.append(f"Aspect ratio: {context['aspect_ratio']}")
    if context.get("resolution"):
        context_lines.append(f"Resolution: {context['resolution']}")
    if context.get("seconds") is not None:
        context_lines.append(f"Duration: {context['seconds']}s")
    if context.get("generate_audio") is not None and modality == "video":
        context_lines.append(
            f"Native audio enabled: {'yes' if context['generate_audio'] else 'no'}"
        )
    refs = context.get("references") or []
    if refs:
        context_lines.append(f"Attached references: {', '.join(str(r) for r in refs)}")

    user_message = (
        "GENERATION CONTEXT:\n"
        + "\n".join(f"- {line}" for line in context_lines)
        + guide_section
        + "\nUSER DRAFT PROMPT:\n"
        + prompt.strip()
    )
    return system_prompt, user_message


class PromptOptimizer:
    def __init__(self, prompt_guides: PromptGuides, http: httpx.AsyncClient) -> None:
        self.prompt_guides = prompt_guides
        self.http = http

    async def optimize(
        self, settings: Settings, data: dict[str, Any]
    ) -> dict[str, Any]:
        prompt = str(data.get("prompt") or "").strip()
        if not prompt:
            raise ApiError("Bitte gib zuerst einen Prompt ein.", 400, "invalid_request")
        model = strip_model_namespace(str(data.get("model") or "").strip())
        modality = str(data.get("modality") or "video").strip().lower()
        task = str(data.get("task") or ("text_to_image" if modality == "image" else "text_to_video")).strip()
        target_language = "en" if str(data.get("target_language") or "keep").lower() == "en" else "keep"

        status = optimizer_status(settings)
        if not status["available"]:
            raise ApiError(
                "Prompt-Optimierung benötigt einen OpenAI- oder Google-Gemini-API-Key unter Keys & Konto.",
                400,
                "optimizer_not_configured",
            )

        guide = self.prompt_guides.for_model(model) if model else None
        system_prompt, user_message = _build_messages(
            prompt=prompt,
            model=model or "generic",
            modality=modality,
            task=task,
            target_language=target_language,
            guide_title=guide.title if guide else None,
            guide_markdown=guide.markdown() if guide else None,
            context=data,
        )

        provider = str(status["provider"])
        llm_model = str(status["model"])
        if provider == "openai":
            raw_text = await self._call_openai(settings, llm_model, system_prompt, user_message)
        else:
            raw_text = await self._call_gemini(settings, llm_model, system_prompt, user_message)

        parsed = _extract_json_object(raw_text)
        optimized = str(parsed.get("optimized_prompt") or "").strip()
        if not optimized:
            raise ApiError("LLM hat keinen optimierten Prompt zurückgegeben.", 502, "empty_optimizer_response")
        summary = str(parsed.get("summary") or "").strip()
        return {
            "optimized_prompt": optimized,
            "summary": summary,
            "provider": provider,
            "llm_model": llm_model,
            "guide_id": guide.id if guide else None,
            "target_language": target_language,
        }

    async def _call_openai(
        self, settings: Settings, model: str, system_prompt: str, user_message: str
    ) -> str:
        url = f"{settings.openai_base_url.rstrip('/')}/chat/completions"
        headers = {"Authorization": f"Bearer {settings.openai_api_key.strip()}"}
        payload: dict[str, Any] = {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_message},
            ],
            "response_format": {"type": "json_object"},
            "reasoning_effort": "low",
        }
        resp = await self.http.post(url, json=payload, headers=headers, timeout=60.0)
        if resp.status_code == 400 and "reasoning_effort" in resp.text:
            payload.pop("reasoning_effort", None)
            resp = await self.http.post(url, json=payload, headers=headers, timeout=60.0)
        try:
            body = resp.json()
        except ValueError:
            body = {"message": resp.text}
        if resp.is_error:
            raise upstream_error("OpenAI", resp.status_code, body)
        choices = body.get("choices") or []
        content = (choices[0].get("message") or {}).get("content") if choices else ""
        if not isinstance(content, str) or not content.strip():
            raise ApiError("OpenAI returned an empty response", 502)
        return content

    async def _call_gemini(
        self, settings: Settings, model: str, system_prompt: str, user_message: str
    ) -> str:
        url = f"{settings.gemini_base_url.rstrip('/')}/models/{model}:generateContent"
        headers = {"x-goog-api-key": settings.gemini_api_key.strip()}
        payload: dict[str, Any] = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_message}]}],
            "generationConfig": {
                "responseMimeType": "application/json",
                "temperature": 0.4,
                "thinkingConfig": {"thinkingLevel": "LOW"},
            },
        }
        resp = await self.http.post(url, json=payload, headers=headers, timeout=60.0)
        if resp.status_code == 400 and "thinking" in resp.text.lower():
            payload["generationConfig"].pop("thinkingConfig", None)
            resp = await self.http.post(url, json=payload, headers=headers, timeout=60.0)
        try:
            body = resp.json()
        except ValueError:
            body = {"message": resp.text}
        if resp.is_error:
            raise upstream_error("Google", resp.status_code, body)
        candidates = body.get("candidates") or []
        parts = ((candidates[0].get("content") or {}).get("parts") or []) if candidates else []
        texts = [str(p.get("text")) for p in parts if isinstance(p, dict) and p.get("text")]
        if not texts:
            raise ApiError("Google Gemini returned an empty response", 502)
        return "".join(texts)
