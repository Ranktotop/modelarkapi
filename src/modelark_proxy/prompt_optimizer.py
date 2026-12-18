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
_GERMAN_MARKERS = frozenset({
    "ein", "eine", "einer", "einem", "einen", "der", "die", "das", "den", "dem", "des",
    "und", "oder", "mit", "auf", "für", "von", "aus", "bei", "nach", "über", "unter",
    "durch", "zwischen", "während", "im", "am", "zum", "zur", "steht", "wird", "sind",
    "zeigt", "sagt", "trägt", "blickt", "schaut", "fährt", "beleuchtung", "hintergrund",
    "vordergrund", "perspektive", "kamera", "stimmung", "typografie", "aufschrift",
})


def _looks_german_outside_quotes(text: str) -> bool:
    """Detect if the descriptive text (excluding verbatim quoted text/dialogue) is still German."""
    stripped = re.sub(r'["„“‚‘«»][^"„“‚‘«»]*["„“‚‘«»]', " ", text)
    words = re.findall(r"[a-zäöüß]+", stripped.lower())
    if len(words) < 6:
        return False
    hits = sum(1 for w in words if w in _GERMAN_MARKERS)
    umlaut_hits = sum(1 for w in words if any(ch in w for ch in "äöüß"))
    return hits >= 4 or (hits >= 2 and umlaut_hits >= 2)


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
    if target_language == "en":
        lang_instruction = (
            'MANDATORY OUTPUT LANGUAGE: Write the ENTIRE "optimized_prompt" in natural, idiomatic ENGLISH — '
            "even though the Prompting Guide and the user's draft are written in German! "
            "Translate ALL descriptive, visual, composition, camera, lighting, mood, and action instructions into English.\n"
            "   CRITICAL VERBATIM EXCEPTION (NEVER TRANSLATE): Any literal text meant to appear visibly inside the image/video "
            "(signs, posters, headlines, labels, logos, slogans, book covers, UI text) and any spoken dialogue, voiceover, or quoted speech "
            'MUST be preserved VERBATIM in its exact original language and spelling inside straight double quotes ("..."). '
            'Even if the user wrote the on-image text or quote without quotation marks (e.g. "mit der Aufschrift Frischer Kaffee"), '
            'keep that exact German text untranslated inside double quotes ("Frischer Kaffee"). '
            'For non-English spoken dialogue in video prompts, explicitly name the spoken language before the quote (e.g. she says in German: "Willkommen in meinem Studio").'
        )
        user_lang_footer = (
            "\n\nREQUIRED OUTPUT LANGUAGE FOR \"optimized_prompt\": ENGLISH.\n"
            "Translate all descriptive/visual/camera/style instructions into natural English, "
            "but NEVER translate literal text shown inside the image/video or spoken quotes/dialogue — "
            'keep those verbatim in their original language inside "...".'
        )
    else:
        lang_instruction = (
            "Keep the exact same language as the user's input prompt "
            "(e.g. German input -> German optimized prompt; English input -> English optimized prompt). "
            'Preserve any literal on-image text, signage, labels, or spoken dialogue/quotes verbatim in their original wording inside double quotes ("...").'
        )
        user_lang_footer = (
            "\n\nREQUIRED OUTPUT LANGUAGE FOR \"optimized_prompt\": SAME LANGUAGE AS THE USER DRAFT PROMPT.\n"
            'Preserve any literal on-image text or spoken quotes verbatim inside "...".'
        )

    system_prompt = (
        "You are an expert prompt engineer for AI video and image generation models.\n"
        "Your job is to refine the user's draft prompt so it follows the target model's official Prompting Guide.\n\n"
        "STRICT RULES:\n"
        f"1. {lang_instruction}\n"
        "2. Preserve the user's core intent, subject, action, mood, and specific details 100%. Do NOT invent unrelated plot twists, new characters, or contradictions.\n"
        "3. Restructure and clarify the prompt using the target model's recommended anatomy (subject, motion/composition, camera/lens, lighting, atmosphere, audio/continuity where relevant). Remember: the Prompting Guide below is written in German for reference only — do NOT let its language override Rule 1.\n"
        "4. If references are attached, use the exact reference-addressing syntax recommended in the target model's guide (e.g. Image 1 / Video 1 for HappyWan, @Image1 for Muse Image 2, <<<image_1>>> for Kling Omni).\n"
        "5. Output ONLY a valid JSON object with exactly two string keys:\n"
        '   - "optimized_prompt": the final ready-to-use prompt text in the required language from Rule 1 (no preamble, no markdown headings, no explanations).\n'
        '   - "summary": a single concise German sentence (max 110 chars) summarizing what was improved (e.g. "Kameraführung, Lichtstimmung und klare Szenenstruktur ergänzt.").\n'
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
        + user_lang_footer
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

        async def _run_llm(sys_p: str, usr_m: str) -> str:
            if provider == "openai":
                return await self._call_openai(settings, llm_model, sys_p, usr_m)
            return await self._call_gemini(settings, llm_model, sys_p, usr_m)

        raw_text = await _run_llm(system_prompt, user_message)

        parsed = _extract_json_object(raw_text)
        optimized = str(parsed.get("optimized_prompt") or "").strip()
        if not optimized:
            raise ApiError("LLM hat keinen optimierten Prompt zurückgegeben.", 502, "empty_optimizer_response")
        summary = str(parsed.get("summary") or "").strip()

        # Defensive check: if EN was requested but the model slipped into German
        # (due to the German Prompting Guide context), run a clean translation pass
        # that strictly preserves any verbatim in-image text or spoken quotes.
        if target_language == "en" and _looks_german_outside_quotes(optimized):
            fix_system = (
                "You translate AI image/video generation prompts into natural, idiomatic English.\n"
                "CRITICAL RULE: NEVER translate any literal text meant to appear visibly inside the image/video "
                "(signs, posters, headlines, labels, logos, slogans) or any spoken dialogue/quotes — "
                'preserve those VERBATIM in their exact original language and spelling inside straight double quotes ("..."). '
                "Translate ONLY the surrounding descriptive, visual, camera, lighting, and action instructions into English.\n"
                'Output ONLY valid JSON: {"optimized_prompt": "..."}'
            )
            fix_user = f"Translate this prompt to English (keep literal on-image text and quotes verbatim in their original language):\n\n{optimized}"
            fix_raw = await _run_llm(fix_system, fix_user)
            fix_parsed = _extract_json_object(fix_raw)
            fixed_opt = str(fix_parsed.get("optimized_prompt") or "").strip()
            if fixed_opt:
                optimized = fixed_opt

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
